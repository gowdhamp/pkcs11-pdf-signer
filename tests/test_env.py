import os

import pytest

from pkcs11_pdf_signer import config
from pkcs11_pdf_signer.config import ConfigError


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    for k in [k for k in os.environ if k.startswith("HYP_")]:
        monkeypatch.delenv(k)
    monkeypatch.chdir(tmp_path)


def env_file(text, mode=0o600):
    with open(".env", "w") as f:
        f.write(text)
    os.chmod(".env", mode)


def test_defaults():
    s, pin = config.load({})
    assert s.device_name == "Hypersecu USB TOKEN" and s.page == "last" and s.box is None and s.visible
    assert pin is None and s.module.endswith("libcastle_v2.so.1.0.0")


def test_dotenv_parsing():
    env_file('# comment\n\nHYP_REASON = "quoted value"\nHYP_PAGE=2\nHYP_BOX=1,2,30,40\n')
    s, _ = config.load({})
    assert (s.reason, s.page, s.box) == ("quoted value", "2", (1, 2, 30, 40))


def test_precedence_cli_over_env_over_dotenv(monkeypatch):
    env_file("HYP_REASON=file\nHYP_PAGE=first\nHYP_LOCATION=file\n")
    monkeypatch.setenv("HYP_PAGE", "3")
    monkeypatch.setenv("HYP_LOCATION", "env")
    s, _ = config.load({"HYP_LOCATION": "cli"})
    assert (s.reason, s.page, s.location) == ("file", "3", "cli")


def test_pin_from_env_and_dotenv_never_in_settings(monkeypatch):
    env_file("HYP_PIN=from-file\n")
    s, pin = config.load({})
    assert pin == "from-file" and "from-file" not in repr(s)
    monkeypatch.setenv("HYP_PIN", "from-env")
    assert config.load({})[1] == "from-env"


@pytest.mark.parametrize("key,val", [("HYP_BOX", "1,2,3"), ("HYP_BOX", "1,2,0,5"), ("HYP_VISIBLE", "maybe")])
def test_bad_value(key, val):
    with pytest.raises(ConfigError, match=key):
        config.settings({key: val})


def test_warnings(capsys):
    env_file("HYP_TYPO=1\nHYP_PIN=1234\n", mode=0o644)
    config.load({})
    err = capsys.readouterr().err
    assert "HYP_TYPO" in err and "chmod 600" in err and "1234" not in err
