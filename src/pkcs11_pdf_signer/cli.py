"""Command line: sign, verify, list-devices. Every failure ends in main(): message plus exit code."""
from __future__ import annotations

import argparse
import getpass
import logging
import os
import sys
import traceback
import warnings

from . import __version__
from .config import KEYS, ConfigError, TokenError, first_line, load, read_input

PROG = "pkcs11-pdf-signer"
EXIT_HELP = "exit codes: 0 ok, 1 internal error, 2 usage/config/input, 3 token/PIN/signing, 4 verify failed"


def redact(msg: str, pin: str | None) -> str:
    return msg.replace(pin, "***") if pin else msg


def get_pin(pin: str | None) -> str:
    """HYP_PIN from the environment or .env, else a prompt. There is deliberately no PIN flag."""
    if pin:
        return pin
    if not sys.stdin.isatty():
        raise ConfigError("no PIN: set HYP_PIN (environment or .env) or run in a terminal")
    try:
        pin = getpass.getpass("Token PIN: ")
    except EOFError:
        raise ConfigError("no PIN entered") from None
    if not pin:
        raise ConfigError("empty PIN")
    return pin


def web_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=PROG + " --web", allow_abbrev=False, parents=[_flags()],
                                description="Serve the browser signing UI.")
    p.add_argument("--web", action="store_true", required=True, help="start the web UI")
    p.add_argument("--host", default="127.0.0.1", help="listen address (default 127.0.0.1)")
    p.add_argument("--port", type=int, default=8080, help="listen port (default 8080)")
    p.add_argument("--mock-token", action="store_true", help="software test keys, PIN 1234")
    return p


def _flags() -> argparse.ArgumentParser:
    flags = argparse.ArgumentParser(add_help=False)  # one flag per setting: HYP_BOX -> --box
    for key in KEYS:
        if key != "HYP_VISIBLE":
            flags.add_argument("--" + key[4:].lower().replace("_", "-"), dest=key, metavar="VALUE",
                               help=f"overrides {key}")
    return flags


def build_parser() -> argparse.ArgumentParser:
    flags = _flags()
    p = argparse.ArgumentParser(prog=PROG, allow_abbrev=False, epilog=EXIT_HELP,
                                description="UNOFFICIAL Linux tool to sign PDFs with a Hypersecu token.")
    p.add_argument("--version", action="version", version=f"{PROG} {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("sign", parents=[flags], allow_abbrev=False, help="sign PDFs with the token")
    s.add_argument("inputs", nargs="+", metavar="INPUT.pdf")
    s.add_argument("-o", "--output", help="output file (one input only)")
    s.add_argument("--invisible", action="store_true", help="invisible signature (HYP_VISIBLE=false)")
    s.add_argument("--overwrite", action="store_true", help="replace existing output files")
    v = sub.add_parser("verify", parents=[flags], allow_abbrev=False, help="verify signed PDFs offline")
    v.add_argument("inputs", nargs="+", metavar="SIGNED.pdf")
    sub.add_parser("list-devices", parents=[flags], allow_abbrev=False, help="list USB devices")
    return p


def cmd_list_devices(s, a, ctx) -> int:
    from .devices import list_usb, name_matches
    for d in list_usb():
        mark = "*" if name_matches(s.device_name, *d.strings) else " "
        print(f"{mark} {d.vid}:{d.pid}  {d.manufacturer or '-'} | {d.product or '-'}"
              + (f" | serial {d.serial}" if d.serial else ""))
    return 0


def cmd_verify(s, a, ctx) -> int:
    from .verify import format_report, load_roots, verify_pdf
    roots, bad = load_roots(s.trust_roots), 0
    for path in a.inputs:
        try:
            reps = verify_pdf(read_input(path), roots)
        except ConfigError as e:
            raise ConfigError(f"{path}: {e}") from None
        print(format_report(path, reps))
        bad += (not reps) or any(not r.ok for r in reps)
    return 4 if bad else 0


def cmd_sign(s, a, ctx) -> int:
    from .sign import prepare, sign_files
    if a.output and len(a.inputs) != 1:
        raise ConfigError("-o/--output works with exactly one input")
    jobs = [prepare(s, i, a.output, a.overwrite) for i in a.inputs]  # all checks before the PIN
    ctx["pin"] = get_pin(ctx["pin"])
    errors = sign_files(s, jobs, ctx["pin"], print)
    for e in errors:
        print(f"{PROG}: {redact(e, ctx['pin'])}", file=sys.stderr)
    if errors:
        print(f"{PROG}: {len(errors)} of {len(jobs)} failed", file=sys.stderr)
    return 3 if errors else 0


def main(argv: list[str] | None = None) -> int:
    argv, ctx = sys.argv[1:] if argv is None else argv, {"pin": None}
    if not os.environ.get("HYP_DEBUG"):  # libraries log and warn on stderr; we print one clear message
        logging.disable(logging.CRITICAL)
        warnings.simplefilter("ignore")
    try:
        if any(x.startswith("--pin") for x in argv):
            raise ConfigError("no PIN option exists; use HYP_PIN (environment or .env) or the prompt")
        if "--web" in argv:
            w = web_parser().parse_args(argv)
            s, ctx["pin"] = load({k: v for k, v in vars(w).items() if k in KEYS and v is not None})
            from .web import run
            return run(s, w.host, w.port, w.mock_token, ctx["pin"])
        a = build_parser().parse_args(argv)
        cli = {k: v for k, v in vars(a).items() if k in KEYS and v is not None}
        if getattr(a, "invisible", False):
            cli["HYP_VISIBLE"] = "false"
        s, ctx["pin"] = load(cli)
        run = {"sign": cmd_sign, "verify": cmd_verify, "list-devices": cmd_list_devices}[a.command]
        return run(s, a, ctx)
    except KeyboardInterrupt:
        print(f"\n{PROG}: interrupted", file=sys.stderr)
        return 130
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except (ConfigError, TokenError) as e:
        print(f"{PROG}: error: {redact(str(e), ctx['pin'])}", file=sys.stderr)
        return 2 if isinstance(e, ConfigError) else 3
    except Exception as e:
        text = traceback.format_exc() if os.environ.get("HYP_DEBUG") else f"internal error: {first_line(e)}"
        print(f"{PROG}: {redact(text, ctx['pin'])}", file=sys.stderr)
        return 1
