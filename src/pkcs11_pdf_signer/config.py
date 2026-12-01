"""Settings. Precedence: CLI flag > real environment (HYP_*) > ./.env file > defaults.

The PIN (HYP_PIN) is read from the environment or .env only; it is never part of Settings.
"""
from __future__ import annotations

import os
import stat
import sys
from dataclasses import dataclass

# key -> default; every key is optional and has a CLI flag (HYP_BOX -> --box)
KEYS = {
    "HYP_DEVICE_NAME": "Hypersecu USB TOKEN",  # matched against token and USB strings
    "HYP_MODULE": "",                          # PKCS#11 library; default: the bundled vendor one
    "HYP_CERT_LABEL": "",                      # certificate/key label; default: the only one on the token
    "HYP_PAGE": "last",                        # first | last | N | -N
    "HYP_REASON": "",
    "HYP_LOCATION": "",
    "HYP_BOX": "",                             # x,y,w,h in pt from the bottom-left; default bottom-right
    "HYP_VISIBLE": "true",
    "HYP_TEXT": "Digitally signed by {signer}\nDate: {date}",
    "HYP_TIMEZONE": "UTC",                     # IANA name or "local"
    "HYP_OUTPUT_DIR": "",                      # default: next to the input
    "HYP_TRUST_ROOTS": "",                     # extra CA files/directories, ':'-separated
}
OTHER_KEYS = {"HYP_PIN", "HYP_DEBUG"}  # valid in the environment, never CLI flags


class ConfigError(Exception):
    """Bad usage, configuration or input (exit 2)."""


class TokenError(Exception):
    """Token, PIN or signing failure (exit 3)."""


@dataclass(frozen=True)
class Settings:
    device_name: str
    module: str
    cert_label: str
    page: str
    reason: str
    location: str
    box: tuple[float, float, float, float] | None
    visible: bool
    text: str
    timezone: str
    output_dir: str
    trust_roots: tuple[str, ...]


def first_line(e: BaseException) -> str:
    """'Type: first line of the message', for errors from libraries."""
    line = (str(e).splitlines() or [""])[0]
    return f"{type(e).__name__}: {line}" if line else type(e).__name__


def vendor_path(*parts: str) -> str:
    """Path inside vendor/: in the PyInstaller bundle, else next to the source tree."""
    root = getattr(sys, "_MEIPASS", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
    return os.path.normpath(os.path.join(root, "vendor", *parts))


def load_env(path: str = ".env") -> dict[str, str]:
    """Parse KEY=VALUE lines ('#' comments, optional quotes). A missing file is fine."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        mode = os.stat(path).st_mode
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as e:
        raise ConfigError(f"cannot read {path}: {getattr(e, 'strerror', None) or 'not UTF-8 text'}") from None
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        print(f"warning: {path} is readable by other users; run: chmod 600 {path}", file=sys.stderr)
    out = {}
    for n, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, val = line.partition("=")
        key, val = key.strip(), val.strip()
        if not sep or not key:
            raise ConfigError(f"{path} line {n}: expected KEY=VALUE")
        if len(val) > 1 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        if key.startswith("HYP_") and key not in KEYS and key not in OTHER_KEYS:
            print(f"warning: {path} line {n}: unknown key {key} ignored", file=sys.stderr)
        out[key] = val
    return out


def _bool(key: str, v: str) -> bool:
    low = v.strip().lower()
    if low not in ("1", "true", "yes", "on", "0", "false", "no", "off"):
        raise ConfigError(f"{key}: expected true or false, got '{v}'")
    return low in ("1", "true", "yes", "on")


def _box(v: str) -> tuple[float, float, float, float] | None:
    if not v:
        return None
    try:
        x, y, w, h = (float(p) for p in v.split(","))
    except ValueError:
        raise ConfigError(f"HYP_BOX: expected x,y,w,h numbers, got '{v}'") from None
    if w <= 0 or h <= 0:
        raise ConfigError("HYP_BOX: width and height must be positive")
    return x, y, w, h


def settings(values: dict[str, str]) -> Settings:
    """Settings from a flat HYP_* mapping; missing keys take their defaults."""
    v = {**KEYS, **{k: x for k, x in values.items() if x != ""}}
    return Settings(
        device_name=v["HYP_DEVICE_NAME"], cert_label=v["HYP_CERT_LABEL"], page=v["HYP_PAGE"],
        module=v["HYP_MODULE"] or vendor_path("lib", "libcastle_v2.so.1.0.0"),
        reason=v["HYP_REASON"], location=v["HYP_LOCATION"],
        box=_box(v["HYP_BOX"]), visible=_bool("HYP_VISIBLE", v["HYP_VISIBLE"]), text=v["HYP_TEXT"],
        timezone=v["HYP_TIMEZONE"], output_dir=os.path.expanduser(v["HYP_OUTPUT_DIR"]),
        trust_roots=tuple(p for p in v["HYP_TRUST_ROOTS"].split(os.pathsep) if p))


def load(cli: dict[str, str]) -> tuple[Settings, str | None]:
    """Merge .env, the real environment and CLI values; returns (settings, PIN or None)."""
    env = {k: x for k, x in os.environ.items() if k.startswith("HYP_")}
    merged = {k: x for k, x in {**load_env(), **env, **cli}.items() if x != ""}
    return settings(merged), merged.get("HYP_PIN")


def read_input(path: str) -> bytes:
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError as e:
        raise ConfigError(f"cannot read input {path}: {e.strerror}") from None


def load_certs(path: str) -> list:
    """Certificates (asn1crypto) from a DER or PEM file."""
    from asn1crypto import pem
    from asn1crypto import x509 as ax
    with open(path, "rb") as f:
        raw = f.read()
    if pem.detect(raw):
        return [ax.Certificate.load(der) for _, _, der in pem.unarmor(raw, multiple=True)]
    return [ax.Certificate.load(raw)]
