"""verify: throwaway CA + leaf, signed with pyHanko."""
import datetime
import io

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from pyhanko.sign import signers

from pkcs11_pdf_signer import cli, sign, verify
from pkcs11_pdf_signer.config import settings


def _blank_pdf() -> bytes:
    from pypdf import PdfWriter
    w, buf = PdfWriter(), io.BytesIO()
    w.add_blank_page(595, 842)
    w.write(buf)
    return buf.getvalue()


PDF = _blank_pdf()


def _name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _pem(c):
    return c.public_bytes(serialization.Encoding.PEM)


def _issue(cn, issuer, issuer_key, key, ca=False):
    now = datetime.datetime.now(datetime.timezone.utc)
    day = datetime.timedelta(days=1)
    b = (x509.CertificateBuilder().subject_name(_name(cn))
         .issuer_name(issuer.subject if issuer else _name(cn))
         .public_key(key.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(now - day).not_valid_after(now + 30 * day)
         .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
    if not ca:
        b = b.add_extension(x509.KeyUsage(True, True, False, False, False, False, False, False, False),
                            critical=True)
    return b.sign(issuer_key or key, hashes.SHA256())


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    d = tmp_path_factory.mktemp("pki")
    ck, lk, ok = (rsa.generate_private_key(65537, 2048) for _ in range(3))
    ca = _issue("Test Root CA", None, None, ck, ca=True)
    (d / "ca.pem").write_bytes(_pem(ca))
    (d / "leaf.pem").write_bytes(_pem(_issue("Test Signer", ca, ck, lk)))
    (d / "leaf.key").write_bytes(lk.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    (d / "other.pem").write_bytes(_pem(_issue("Unrelated CA", None, None, ok, ca=True)))
    return d


@pytest.fixture
def signed(pki, tmp_path):
    """A PDF signed through the real sign_pdf() (visible stamp) with a file-based signer."""
    s = signers.SimpleSigner.load(str(pki / "leaf.key"), str(pki / "leaf.pem"),
                                  ca_chain_files=[str(pki / "ca.pem")])
    cfg, src, out = settings({}), tmp_path / "in.pdf", tmp_path / "s.pdf"
    src.write_bytes(PDF)
    _, _, page, box = sign.prepare(cfg, str(src), str(out), False)
    sign.sign_pdf(cfg, s, PDF, str(out), "Test Signer", page, box)
    return out


def test_verify_trusted(signed, pki):
    (r,) = verify.verify_pdf(signed.read_bytes(), verify.load_roots([str(pki / "ca.pem")], vendor=False))
    assert r.ok and "Test Signer" in r.signer
    assert "OK" in verify.format_report("x.pdf", [r])


def test_verify_untrusted_root(signed, pki):
    (r,) = verify.verify_pdf(signed.read_bytes(), verify.load_roots([str(pki / "other.pem")], vendor=False))
    assert r.intact and not r.trusted and not r.ok


def test_verify_tampered(signed, pki):
    data = bytearray(signed.read_bytes())
    data[data.index(b"/Type")] ^= 1  # inside the signed byte range
    (r,) = verify.verify_pdf(bytes(data), verify.load_roots([str(pki / "ca.pem")], vendor=False))
    assert not r.intact and not r.ok



def test_cli_verify_exit_codes(signed, pki, monkeypatch):
    monkeypatch.chdir(signed.parent)
    base = ["verify", str(signed), "--trust-roots"]
    assert cli.main(base + [str(pki / "ca.pem")]) == 0
    assert cli.main(base + [str(pki / "other.pem")]) == 4
    assert cli.main(["verify", "nope.pdf"]) == 2
