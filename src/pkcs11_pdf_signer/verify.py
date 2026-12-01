"""Verify signed PDFs offline with pyHanko against CA certificates (no token needed)."""
from __future__ import annotations

import glob
import io
import os
from dataclasses import dataclass, field

from .config import ConfigError, first_line, load_certs, vendor_path

CERT_EXT = (".cer", ".crt", ".pem", ".der")


@dataclass
class SigReport:
    field_name: str
    signer: str = ""
    issuer: str = ""
    intact: bool = False   # digest and signature are valid
    trusted: bool = False  # chain reaches a trust root
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.intact and self.trusted


def load_roots(extra=(), vendor: bool = True) -> list:
    """Trust roots: vendor/certs plus extra files or directories (DER or PEM)."""
    files: list[str] = []
    for p in ([vendor_path("certs")] if vendor else []) + [os.path.expanduser(x) for x in extra]:
        if os.path.isdir(p):
            files += [f for e in CERT_EXT for f in sorted(glob.glob(os.path.join(p, "*" + e)))]
        elif os.path.isfile(p):
            files.append(p)
        else:
            raise ConfigError(f"trust root not found: {p}")
    roots = []
    for fn in files:
        try:
            roots += load_certs(fn)
        except Exception as e:
            raise ConfigError(f"cannot load certificate {fn}: {e}") from None
    if not roots:
        raise ConfigError("no trust roots found (set HYP_TRUST_ROOTS or --trust-roots)")
    return roots


def verify_pdf(data: bytes, roots: list) -> list[SigReport]:
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext
    try:
        sigs = list(PdfFileReader(io.BytesIO(data)).embedded_signatures)
    except Exception as e:
        raise ConfigError(f"not a readable PDF ({first_line(e)})") from None
    reports = []
    for s in sigs:
        rep = SigReport(s.field_name)
        if s.signer_cert is not None:
            rep.signer, rep.issuer = s.signer_cert.subject.human_friendly, s.signer_cert.issuer.human_friendly
        vc = ValidationContext(trust_roots=roots, allow_fetching=False,
                               other_certs=list(s.other_embedded_certs or []))
        try:
            st = validate_pdf_signature(s, signer_validation_context=vc)
        except Exception as e:
            rep.problems.append(f"validation error: {type(e).__name__}: {e}")
            reports.append(rep)
            continue
        rep.intact, rep.trusted = bool(st.intact and st.valid), bool(st.trusted)
        if not rep.intact:
            rep.problems.append("document/signature integrity check FAILED")
        elif not rep.trusted:
            rep.problems.append("chain does not reach a trusted root")
        reports.append(rep)
    return reports


def format_report(path: str, reps: list[SigReport]) -> str:
    if not reps:
        return f"{path}: no signatures found"
    lines = [f"{path}: {len(reps)} signature(s)"]
    for i, r in enumerate(reps, 1):
        lines += [f"  [{i}] {r.field_name!r}: " + ("OK" if r.ok else "NOT OK"),
                  f"      signer   : {r.signer}", f"      issuer   : {r.issuer}",
                  f"      integrity: {'ok' if r.intact else 'FAILED'}",
                  f"      trust    : {'trusted' if r.trusted else 'NOT trusted'}",
                  "      revocation: not checked (offline)"]
        lines += [f"      problem  : {p}" for p in r.problems]
    return "\n".join(lines)
