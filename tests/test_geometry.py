import pytest

from pkcs11_pdf_signer.config import ConfigError, settings
from pkcs11_pdf_signer.sign import parse_page, resolve_box

A4 = (595.0, 842.0)


@pytest.mark.parametrize("spec,idx", [("first", 0), ("last", 4), ("1", 0), ("5", 4), ("-1", 4), ("-5", 0)])
def test_parse_page(spec, idx):
    assert parse_page(spec, 5) == idx


@pytest.mark.parametrize("spec", ["0", "6", "-6", "x"])
def test_parse_page_errors(spec):
    with pytest.raises(ConfigError, match="HYP_PAGE"):
        parse_page(spec, 5)


def test_default_box_is_bottom_right():
    assert resolve_box(None, *A4) == pytest.approx((595 - 36 - 180, 36, 595 - 36, 36 + 50))


def test_explicit_box():
    assert resolve_box(settings({"HYP_BOX": "72, 144, 144, 72"}).box, *A4) == (72, 144, 216, 216)


def test_outside_page():
    with pytest.raises(ConfigError, match="outside"):
        resolve_box((500, 10, 180, 50), *A4)
