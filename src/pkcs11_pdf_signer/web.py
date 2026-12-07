"""Browser front end: upload a PDF, pick a certificate, draw the signature box, download the signed PDF.

Signing itself is sign.sign_pdf / sign.make_signer, the same code the CLI uses. The token is reached through a
``Backend``; ``MockBackend`` signs with throw-away software keys so the UI can be developed and tested without
hardware. The PIN lives only in the request that carries it: it is never logged, stored or echoed.
"""
from __future__ import annotations

import dataclasses
import ipaddress
import mimetypes
import os
import tempfile
import threading
from typing import Protocol
from urllib.parse import urlsplit

from .config import ConfigError, Settings, TokenError, first_line
from .sign import Box, read_certs, resolve_box, sign_pdf, token_errors

mimetypes.add_type("text/javascript", ".mjs")  # module scripts need a JS MIME type
MAX_UPLOAD = 100 * 1024 * 1024
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "webui")


class Backend(Protocol):
    def list_certs(self) -> list[dict]: ...

    def sign(self, s: Settings, data: bytes, out_path: str, label: str, pin: str, page: int,
             box: Box) -> None: ...


def cert_info(label: str, cert) -> dict:
    """JSON-friendly summary of an asn1crypto certificate."""
    def first(v):
        return v[0] if isinstance(v, list) else v

    subj, issuer = cert.subject.native, cert.issuer.native
    validity = cert["tbs_certificate"]["validity"].native
    return {
        "label": label,
        "subject": first(subj.get("common_name") or subj.get("organization_name") or label),
        "organization": first(subj.get("organization_name") or ""),
        "issuer": first(issuer.get("common_name") or issuer.get("organization_name") or ""),
        "serial": format(cert.serial_number, "x"),
        "not_before": validity["not_before"].date().isoformat(),
        "not_after": validity["not_after"].date().isoformat(),
        "is_ca": bool(cert.ca),
    }


class TokenBackend:
    """The real token. One session per request, one login attempt (wrong PINs lock tokens)."""

    def __init__(self, s: Settings):
        self.s = s

    def list_certs(self) -> list[dict]:
        from .sign import open_session
        with token_errors():
            sess = open_session(self.s, None)  # certificates are public objects: no PIN needed to list
        try:
            with token_errors():
                return [cert_info(k, c) for k, c in read_certs(sess).items()]
        finally:
            sess.close()

    def sign(self, s, data, out_path, label, pin, page, box) -> None:
        from .sign import make_signer, open_session
        with token_errors():
            sess = open_session(s, pin)
        try:
            with token_errors():
                certs = read_certs(sess)
            signer, name = make_signer(s, sess, certs, label)
            with token_errors():
                sign_pdf(s, signer, data, out_path, name, page, box)
        finally:
            sess.close()


class MockBackend:
    """Software-only stand-in: self-signed test certificates, PIN '1234'. Signatures are NOT trusted."""

    PIN = "1234"

    def __init__(self, names=("Test Signer One", "Test Signer Two (expired)")):
        self._keys = {n: self._make(n, expired=("expired" in n)) for n in names}

    @staticmethod
    def _make(name: str, expired: bool):
        import datetime as dt

        from cryptography import x509
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subj = x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Mock Org"),
                          x509.NameAttribute(NameOID.COMMON_NAME, name)])
        now = dt.datetime.now(dt.timezone.utc)
        start = now - dt.timedelta(days=800 if expired else 30)
        end = now - dt.timedelta(days=70) if expired else now + dt.timedelta(days=365)
        cert = (x509.CertificateBuilder().subject_name(subj).issuer_name(subj).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(start).not_valid_after(end)
                .sign(key, hashes.SHA256()))
        return key, cert

    def list_certs(self) -> list[dict]:
        from asn1crypto import x509 as ax
        from cryptography.hazmat.primitives.serialization import Encoding
        return [cert_info(n, ax.Certificate.load(c.public_bytes(Encoding.DER)))
                for n, (_, c) in self._keys.items()]

    def sign(self, s, data, out_path, label, pin, page, box) -> None:
        from asn1crypto import keys as ak
        from asn1crypto import x509 as ax
        from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
        from pyhanko.keys import load_cert_from_pemder  # noqa: F401  (ensures pyhanko keys import works)
        from pyhanko.sign import signers
        from pyhanko_certvalidator.registry import SimpleCertificateStore
        if pin != self.PIN:
            raise TokenError("wrong PIN. One attempt was used; the token locks after repeated failures")
        if label not in self._keys:
            raise ConfigError(f"unknown certificate label {label!r}")
        key, cert = self._keys[label]
        store = SimpleCertificateStore()
        acert = ax.Certificate.load(cert.public_bytes(Encoding.DER))
        store.register(acert)
        akey = ak.PrivateKeyInfo.load(key.private_bytes(Encoding.DER, PrivateFormat.PKCS8, NoEncryption()))
        signer = signers.SimpleSigner(signing_cert=acert, signing_key=akey, cert_registry=store)
        sign_pdf(s, signer, data, out_path, label, page, box)


def _float(form, name: str) -> float:
    try:
        v = float(form.get(name, ""))
    except ValueError:
        raise ConfigError(f"missing or invalid '{name}'") from None
    if v != v or v in (float("inf"), float("-inf")):
        raise ConfigError(f"missing or invalid '{name}'")
    return v


def create_app(s: Settings, backend: Backend, server_pin: str | None = None):
    from flask import Flask, Response, jsonify, request, send_from_directory

    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD
    lock = threading.Lock()  # one token operation at a time

    def err(msg: str, code: int):
        return jsonify(error=msg), code

    @app.after_request
    def headers(resp):
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @app.before_request
    def same_origin():  # blocks other web pages from driving the local token
        if request.method == "POST":
            origin = request.headers.get("Origin")
            if origin and urlsplit(origin).netloc != request.host:
                return err("cross-origin request refused", 403)

    @app.errorhandler(413)
    def too_big(_e):
        return err(f"PDF too large (limit {MAX_UPLOAD // 1048576} MB)", 413)

    @app.get("/")
    def index():
        return send_from_directory(STATIC_DIR, "index.html")

    @app.get("/static/<path:name>")
    def static_files(name):
        return send_from_directory(os.path.join(STATIC_DIR, "static"), name)

    @app.get("/api/info")
    def info():
        from . import __version__
        return jsonify(version=__version__, visible=s.visible, timezone=s.timezone, reason=s.reason,
                       location=s.location, cert_label=s.cert_label, pin_configured=bool(server_pin),
                       mock=isinstance(backend, MockBackend))

    @app.get("/api/certs")
    def certs():
        try:
            with lock:
                return jsonify(certs=backend.list_certs())
        except (ConfigError, TokenError) as e:
            return err(str(e), 400 if isinstance(e, ConfigError) else 502)

    @app.post("/api/sign")
    def sign():
        pin = request.form.get("pin") or server_pin
        try:
            f = request.files.get("pdf")
            if f is None:
                raise ConfigError("no PDF uploaded")
            data = f.read()
            if not data.startswith(b"%PDF"):
                raise ConfigError("the uploaded file is not a PDF")
            label = request.form.get("cert_label", "")
            if not label:
                raise ConfigError("choose a certificate")
            if not pin:
                raise ConfigError("enter the token PIN")
            visible = request.form.get("visible", "true") != "false"
            cfg = dataclasses.replace(s, reason=request.form.get("reason", "").strip(),
                                      location=request.form.get("location", "").strip(), visible=visible)
            page = int(_float(request.form, "page")) - 1  # the UI sends 1-based page numbers
            box = None
            if visible:
                x1, y1, x2, y2 = (_float(request.form, k) for k in ("x1", "y1", "x2", "y2"))
                box = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
            from io import BytesIO

            from pypdf import PdfReader
            try:
                reader = PdfReader(BytesIO(data))
                if reader.is_encrypted:
                    raise ConfigError("encrypted PDF not supported")
                if not 0 <= page < len(reader.pages):
                    raise ConfigError(f"page {page + 1} out of range ({len(reader.pages)} pages)")
                mb = reader.pages[page].mediabox
            except ConfigError:
                raise
            except Exception as e:
                raise ConfigError(f"not a readable PDF ({first_line(e)})") from None
            if box:
                if box[2] - box[0] < 10 or box[3] - box[1] < 10:
                    raise ConfigError("signature box is too small; draw a larger rectangle")
                rect = resolve_box((box[0], box[1], box[2] - box[0], box[3] - box[1]),
                                   float(mb.width), float(mb.height))
            else:
                rect = resolve_box(None, float(mb.width), float(mb.height))
            with tempfile.TemporaryDirectory(prefix="hyp-sign-") as tmp:  # removed on exit, success or not
                out = os.path.join(tmp, "signed.pdf")
                with lock:
                    backend.sign(cfg, data, out, label, pin, page, rect)
                with open(out, "rb") as fh:
                    signed = fh.read()
        except (ConfigError, TokenError) as e:
            msg = str(e).replace(pin, "***") if pin else str(e)
            return err(msg, 400 if isinstance(e, ConfigError) else 502)
        except Exception as e:
            app.logger.error("internal error: %s", type(e).__name__)  # never the message: could hold the PIN
            return err(f"internal error: {type(e).__name__}", 500)
        name = os.path.splitext(os.path.basename(f.filename or "document.pdf"))[0] or "document"
        name = "".join(c for c in name if c.isalnum() or c in " ._-") or "document"
        return Response(signed, mimetype="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{name}-signed.pdf"'})

    return app


def run(s: Settings, host: str, port: int, mock: bool, server_pin: str | None) -> int:
    import logging
    import sys
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == "localhost"
    if not loopback:
        print("warning: listening on a non-loopback address. There is no authentication and the PIN travels "
              "unencrypted; use an SSH tunnel or a TLS reverse proxy with access control.", file=sys.stderr)
    backend: Backend = MockBackend() if mock else TokenBackend(s)
    if mock:
        print("MOCK token: software test keys, PIN 1234, signatures are not trusted", file=sys.stderr)
    app = create_app(s, backend, server_pin)
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    print(f"serving on http://{host}:{port}/  (Ctrl+C to stop)", file=sys.stderr)
    app.run(host=host, port=port, threaded=True, debug=False)
    return 0
