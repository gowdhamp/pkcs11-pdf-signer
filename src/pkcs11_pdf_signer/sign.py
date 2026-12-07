"""Signing: input checks, page and box math, PKCS#11 token access, PDF signature."""
from __future__ import annotations

import contextlib
import glob
import io
import os

from . import devices, stamp
from .config import ConfigError, Settings, TokenError, first_line, load_certs, read_input, vendor_path

Box = tuple[float, float, float, float]  # x1, y1, x2, y2 in points, origin bottom-left
DEFAULT_SIZE, MARGIN = (180.0, 50.0), 36.0


def parse_page(spec: str, n_pages: int) -> int:
    """0-based page index from first | last | N (1-based) | -N (from the end)."""
    s = str(spec).strip().lower()
    if s in ("first", "last"):
        idx = 0 if s == "first" else n_pages - 1
    else:
        try:
            n = int(s)
        except ValueError:
            raise ConfigError(f"HYP_PAGE: expected first, last or an integer, got '{spec}'") from None
        if n == 0:
            raise ConfigError("HYP_PAGE: pages are 1-based (0 is invalid)")
        idx = n - 1 if n > 0 else n_pages + n
    if not 0 <= idx < n_pages:
        raise ConfigError(f"HYP_PAGE: '{spec}' out of range (document has {n_pages} pages)")
    return idx


def resolve_box(box: tuple | None, page_w: float, page_h: float) -> Box:
    """Signature rectangle in points: the explicit x,y,w,h, else bottom-right with a 36 pt margin."""
    if box:
        x, y, w, h = box
    else:
        (w, h), x, y = DEFAULT_SIZE, page_w - MARGIN - DEFAULT_SIZE[0], MARGIN
    rect = (x, y, x + w, y + h)
    if rect[0] < 0 or rect[1] < 0 or rect[2] > page_w + 1e-6 or rect[3] > page_h + 1e-6:
        raise ConfigError("signature box (%.1f,%.1f)-(%.1f,%.1f) pt is outside the %.1f x %.1f pt page"
                          % (*rect, page_w, page_h))
    return rect


def prepare(s: Settings, inp: str, explicit_out: str | None, overwrite: bool) -> tuple[str, str, int, Box]:
    """Check everything that can be checked without the token; returns (input, output, page, box)."""
    from pypdf import PdfReader
    data = read_input(inp)
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ConfigError(f"{inp}: encrypted PDF not supported")
        pages = reader.pages
        if len(pages) == 0:
            raise ConfigError(f"{inp}: not a readable PDF (no pages)")
        page = parse_page(s.page, len(pages))
        mb = pages[page].mediabox
    except ConfigError:
        raise
    except Exception as e:
        raise ConfigError(f"{inp}: not a readable PDF ({first_line(e)})") from None
    box = resolve_box(s.box, float(mb.width), float(mb.height))
    if s.visible:  # fail on a bad timezone or template before the PIN is asked
        stamp.get_tz(s.timezone)
        stamp.fill(s.text, signer="", date="", reason="", location="")
    d, name = os.path.split(os.path.abspath(inp))
    out = explicit_out or os.path.join(s.output_dir or d, os.path.splitext(name)[0] + "-signed.pdf")
    if os.path.abspath(out) == os.path.abspath(inp):
        raise ConfigError("output must differ from input")
    if os.path.exists(out) and not overwrite:
        raise ConfigError(f"output exists (use --overwrite): {out}")
    out_dir = os.path.dirname(os.path.abspath(out))
    if not (os.path.isdir(out_dir) and os.access(out_dir, os.W_OK)):
        raise ConfigError(f"output directory not writable: {out_dir}")
    return inp, out, page, box


def sign_pdf(s: Settings, signer, data: bytes, out_path: str, signer_name: str, page: int, box: Box) -> None:
    """Sign ``data`` with a pyHanko Signer and write ``out_path`` atomically (via out_path.part)."""
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import fields, signers

    w = IncrementalPdfFileWriter(io.BytesIO(data))
    fields.append_signature_field(w, fields.SigFieldSpec(
        "Signature1", on_page=page, box=box if s.visible else None))
    meta = signers.PdfSignatureMetadata(
        field_name="Signature1", name=signer_name, reason=s.reason or None,
        location=s.location or None, md_algorithm="sha256")
    style = None
    if s.visible:
        style = stamp.make_style_class()(
            size=(box[2] - box[0], box[3] - box[1]), tz=stamp.get_tz(s.timezone), text=s.text,
            reason=s.reason, location=s.location)
    part = out_path + ".part"
    try:
        with open(part, "wb") as f:
            signers.PdfSigner(meta, signer=signer, stamp_style=style).sign_pdf(w, output=f)
        os.replace(part, out_path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(part)
        raise


# ---- token ------------------------------------------------------------------

def build_chain(cert, pool: list) -> list:
    """CA certificates from ``pool`` leading from ``cert`` to its root (issuer first)."""
    from cryptography import x509

    def issued_by(child, parent) -> bool:
        if child.issuer.dump() != parent.subject.dump():
            return False
        try:
            x509.load_der_x509_certificate(child.dump()).verify_directly_issued_by(
                x509.load_der_x509_certificate(parent.dump()))
            return True
        except Exception:
            return False

    chain, cur = [], cert
    while cur.issuer.dump() != cur.subject.dump():
        nxt = next((p for p in pool if p is not cur and issued_by(cur, p)), None)
        if nxt is None or nxt in chain:
            break
        chain.append(nxt)
        cur = nxt
    return chain


def read_certs(session) -> dict:
    """label -> certificate for every certificate object on the token."""
    from asn1crypto import x509 as ax
    from pkcs11 import Attribute, ObjectClass
    out = {}
    for o in session.get_objects({Attribute.CLASS: ObjectClass.CERTIFICATE}):
        try:
            out[o[Attribute.LABEL]] = ax.Certificate.load(bytes(o[Attribute.VALUE]))
        except Exception:
            continue
    return out


def describe(e: Exception) -> str:
    """One-line, user-facing text for a token or signing error."""
    import pkcs11.exceptions as px
    known = [
        (px.PinIncorrect, "wrong PIN. One attempt was used; the token locks after repeated failures"),
        (px.PinLocked, "PIN is locked; unlock it with the vendor tool"),
        (px.PinLenRange, "PIN length rejected by the token"),
        ((px.DeviceRemoved, px.TokenNotPresent, px.DeviceError), "token removed or not responding"),
        (px.NoSuchKey, "no private key matches the certificate"),
        (OSError, f"cannot write output: {getattr(e, 'strerror', None) or e}"),
    ]
    for kinds, text in known:
        if isinstance(e, kinds):
            return text
    return first_line(e)


@contextlib.contextmanager
def token_errors():
    """Turn any failure while talking to the token into a TokenError with a clear message."""
    try:
        yield
    except (ConfigError, TokenError):
        raise
    except Exception as e:
        raise TokenError(describe(e)) from None


def open_session(s: Settings, pin: str):
    """Log in to the selected token (one attempt, no retry: wrong PINs lock tokens)."""
    import pkcs11
    from pyhanko.sign.pkcs11 import open_pkcs11_session
    if not os.path.isfile(s.module):
        raise ConfigError(f"PKCS#11 module not found: {s.module} (set HYP_MODULE)")
    try:
        lib = pkcs11.lib(s.module)
        slots = lib.get_slots(token_present=True)
    except Exception as e:
        raise TokenError(f"cannot load token driver: {describe(e)}; check USB and pcscd") from None
    slot = devices.pick_slot(slots, s.device_name, devices.list_usb())
    # pyHanko's slot_no is an index into the slot list, not the PKCS#11 slot id
    return open_pkcs11_session(s.module, slot_no=slots.index(slot), user_pin=pin)


def make_signer(s: Settings, sess, certs: dict, label: str):
    """(pyHanko PKCS11Signer, signer name) for the certificate ``label`` (default: the only one)."""
    from pyhanko.sign.pkcs11 import PKCS11Signer
    if not label and len(certs) == 1:
        label = next(iter(certs))
    if label not in certs:
        raise ConfigError("set HYP_CERT_LABEL; certificate labels on the token: "
                          + (", ".join(repr(k) for k in certs) or "none"))
    cert = certs[label]
    vendor = [c for f in glob.glob(vendor_path("certs", "*")) for c in load_certs(f)]
    signer = PKCS11Signer(sess, cert_label=label, key_label=label,
                          ca_chain=build_chain(cert, list(certs.values()) + vendor))
    cn = cert.subject.native.get("common_name")
    return signer, (cn if isinstance(cn, str) else cn[0]) if cn else label


def sign_files(s: Settings, jobs: list[tuple[str, str, int, Box]], pin: str, report) -> list[str]:
    """Sign each (input, output, page, box) in one token session; returns one message per failure."""
    with token_errors():
        sess = open_session(s, pin)
    errors = []
    try:
        with token_errors():
            certs = read_certs(sess)
        signer, name = make_signer(s, sess, certs, s.cert_label)
        for inp, out, page, box in jobs:
            try:
                sign_pdf(s, signer, read_input(inp), out, name, page, box)
                report(out)
            except ConfigError as e:
                errors.append(str(e))
            except Exception as e:
                why = describe(e) if isinstance(e, OSError) else "signing failed: " + describe(e)
                errors.append(f"{inp}: {why}")
    finally:
        sess.close()
    return errors
