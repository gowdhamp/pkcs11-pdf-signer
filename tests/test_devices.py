import pytest

from pkcs11_pdf_signer.config import ConfigError, TokenError
from pkcs11_pdf_signer.devices import UsbDevice, list_usb, name_matches, pick_slot

NAME = "Hypersecu USB TOKEN"


class Tok:
    def __init__(self, label="T", mfr="", model=""):
        self.label, self.manufacturer_id, self.model = label, mfr, model


class Slot:
    def __init__(self, tok):
        self.tok = tok

    def get_token(self):
        return self.tok


def test_name_matches_is_loose():
    assert name_matches(NAME, "Hypersecu USB TOKEN")
    assert name_matches(NAME, "hypersecu  usb-token (HYP2003)")
    assert not name_matches(NAME, "Logitech Mouse")
    assert not name_matches("", "anything")


def test_list_usb(tmp_path):
    d = tmp_path / "1-1"
    d.mkdir()
    files = dict(idVendor="096e", idProduct="0850", manufacturer="Hypersecu", product="USB TOKEN")
    for k, v in files.items():
        (d / k).write_text(v + "\n")
    (tmp_path / "1-1:1.0").mkdir()  # interface entry, ignored
    (dev,) = list_usb(str(tmp_path))
    assert (dev.vid, dev.pid) == ("096e", "0850") and name_matches(NAME, *dev.strings)


def test_pick_by_token_strings():
    a, b = Slot(Tok(mfr="Other")), Slot(Tok(mfr="Hypersecu", model="USB TOKEN"))
    assert pick_slot([a, b], NAME, []) is b


def test_pick_by_usb_name_when_single_token():
    s = Slot(Tok(mfr="", model="HYP2003"))
    usb = [UsbDevice("096e", "0850", "Hypersecu", "USB TOKEN")]
    assert pick_slot([s], NAME, usb) is s


def test_no_match_and_ambiguous():
    with pytest.raises(TokenError, match="no token"):
        pick_slot([Slot(Tok(mfr="Other"))], NAME, [UsbDevice("1", "2", "Acme", "Mouse")])
    with pytest.raises(ConfigError, match="several"):
        pick_slot([Slot(Tok(mfr="Hypersecu", model="USB TOKEN"))] * 2, NAME, [])
