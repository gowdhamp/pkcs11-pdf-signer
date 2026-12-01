"""Failures end as one clear message and the right exit code: no traceback, no PIN in the output."""

import pytest
from pkcs11.exceptions import PinIncorrect
from pypdf import PdfWriter

from pkcs11_pdf_signer import cli, sign
from pkcs11_pdf_signer.config import settings

PIN = "s3cretPIN"


@pytest.fixture
def pdf(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HYP_PIN", raising=False)
    w = PdfWriter()
    w.add_blank_page(595, 842)
    w.write(tmp_path / "in.pdf")
    return tmp_path / "in.pdf"


def run(capsys, *args):
    code = cli.main(list(args))
    out, err = capsys.readouterr()
    assert "Traceback" not in out + err and PIN not in out + err
    return code, err


def test_missing_input(pdf, capsys):
    code, err = run(capsys, "sign", "nope.pdf")
    assert code == 2 and "cannot read input nope.pdf" in err


def test_not_a_pdf(pdf, capsys):
    pdf.write_text("hello")
    assert run(capsys, "sign", str(pdf))[0] == 2


def test_no_pin_without_terminal(pdf, capsys):
    code, err = run(capsys, "sign", str(pdf))
    assert code == 2 and "no PIN" in err


def test_no_pin_option_exists(pdf, capsys):
    code, err = run(capsys, "sign", "--pin", PIN, str(pdf))
    assert code == 2 and "no PIN option" in err


def test_output_exists(pdf, capsys, monkeypatch):
    monkeypatch.setenv("HYP_PIN", PIN)
    (pdf.parent / "in-signed.pdf").write_text("old")
    code, err = run(capsys, "sign", str(pdf))
    assert code == 2 and "--overwrite" in err


def test_bad_box(pdf, capsys, monkeypatch):
    monkeypatch.setenv("HYP_BOX", "1,2")
    assert run(capsys, "sign", str(pdf))[0] == 2


@pytest.mark.parametrize("exc,text", [(PinIncorrect(PIN), "wrong PIN"), (RuntimeError(f"bad {PIN}"), "***")])
def test_token_failure(pdf, capsys, monkeypatch, exc, text):
    def fail(*a):
        raise exc
    monkeypatch.setenv("HYP_PIN", PIN)
    monkeypatch.setattr(sign, "open_session", fail)
    code, err = run(capsys, "sign", str(pdf))
    assert code == 3 and text in err


def test_failed_sign_leaves_no_part_file(pdf, tmp_path):
    out = tmp_path / "out.pdf"
    with pytest.raises(Exception):  # noqa: B017 - any signer failure
        sign.sign_pdf(settings({}), object(), pdf.read_bytes(), str(out), "x", 0, (0, 0, 10, 10))
    assert not out.exists() and not (tmp_path / "out.pdf.part").exists()
