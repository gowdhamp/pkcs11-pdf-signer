"""USB device listing (sysfs) and token selection by device name."""
from __future__ import annotations

import os
import re
from typing import NamedTuple

from .config import ConfigError, TokenError

SYSFS_USB = "/sys/bus/usb/devices"


class UsbDevice(NamedTuple):
    vid: str
    pid: str
    manufacturer: str = ""
    product: str = ""
    serial: str = ""

    @property
    def strings(self) -> list[str]:
        return [f"{self.manufacturer} {self.product}", self.manufacturer, self.product]


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def list_usb(sysfs: str = SYSFS_USB) -> list[UsbDevice]:
    """Connected USB devices (hubs included) from /sys/bus/usb/devices."""
    try:
        names = sorted(os.listdir(sysfs))
    except OSError:
        return []
    out = []
    for n in names:
        d = os.path.join(sysfs, n)
        vid, pid = _read(d + "/idVendor"), _read(d + "/idProduct")
        if vid and pid:  # interface entries such as 1-3:1.0 have no idVendor
            out.append(UsbDevice(vid, pid, _read(d + "/manufacturer"), _read(d + "/product"),
                                 _read(d + "/serial")))
    return out


def _norm(s: str) -> str:
    return re.sub(r"[^0-9a-z]", "", s.lower())


def name_matches(name: str, *strings: str) -> bool:
    """True if the device name occurs (case/punctuation-insensitive) in any of the strings."""
    n = _norm(name)
    return bool(n) and any(n in _norm(s) for s in strings if s)


def token_strings(tok) -> list[str]:
    mfr, model = str(tok.manufacturer_id or "").strip(" \0"), str(tok.model or "").strip(" \0")
    return [f"{mfr} {model}", mfr, model, str(tok.label or "").strip(" \0")]


def pick_slot(slots, name: str, usb: list[UsbDevice]):
    """Select the slot of the token called ``name``.

    A token whose own manufacturer/model/label matches the name wins. Otherwise, if a USB device
    with that name is plugged in and exactly one token is present, that token is used.
    """
    present = [(s, s.get_token()) for s in slots]
    hits = [s for s, t in present if name_matches(name, *token_strings(t))]
    if not hits and len(present) == 1 and any(name_matches(name, *d.strings) for d in usb):
        hits = [present[0][0]]
    if not hits:
        raise TokenError(f"no token matching '{name}'; check USB and udev, stop pcscd, see list-devices")
    if len(hits) > 1:
        raise ConfigError(f"several tokens match '{name}'; make HYP_DEVICE_NAME more specific")
    return hits[0]
