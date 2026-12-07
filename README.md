# pkcs11-pdf-signer

> **UNOFFICIAL.** An independent Linux implementation for signing PDFs with Hypersecu HyperPKI (HYP2003) USB
> tokens. It is not affiliated with, endorsed by or supported by Hypersecu, Feitian or any Certifying Authority.
> "Hypersecu", "HyperPKI", "HYP2003", "ePass2003" and "FEITIAN" are trademarks of their owners, used only to
> name compatible hardware. The vendor files in `vendor/` are redistributed unmodified; rights holders who want
> them removed can open an issue and they will be removed. You are responsible for the validity of your signatures.

Adds a visible PAdES signature (SHA-256) to a PDF using the certificate and key on the token, through the vendor's
PKCS#11 library. Built on [pyHanko](https://github.com/MatthiasValvekens/pyHanko).

## Install

Prebuilt single-file binary (x86-64 Linux, built on Ubuntu 22.04; works on Ubuntu 22.04+ and Debian 12+):

```sh
curl -LO https://github.com/gowdhamp/pkcs11-pdf-signer/releases/download/v1.0.0/pkcs11-pdf-signer-ubuntu2204-x86_64
curl -LO https://github.com/gowdhamp/pkcs11-pdf-signer/releases/download/v1.0.0/SHA256SUMS
sha256sum -c --ignore-missing SHA256SUMS
sudo install -m755 pkcs11-pdf-signer-ubuntu2204-x86_64 /usr/local/bin/pkcs11-pdf-signer
pkcs11-pdf-signer --help
```

`/tmp` must not be mounted `noexec` (or set `TMPDIR`). From source (Python 3.11+):
`pip install .`. You also need USB access to the token (a udev rule for its vid:pid; `list-devices` shows it) and
`pcscd` stopped if it holds the token.

## Usage

    pkcs11-pdf-signer list-devices                  # USB devices; the configured token is marked *
    pkcs11-pdf-signer sign invoice.pdf              # prompts for the PIN, writes invoice-signed.pdf
    pkcs11-pdf-signer sign --page 1 --box 36,36,180,50 --reason Approved invoice.pdf
    pkcs11-pdf-signer verify invoice-signed.pdf     # offline, against the vendor CA (+ --trust-roots)

Settings come from, in order of precedence: command-line flags, real environment variables (`export HYP_...`),
a `.env` file in the current directory, defaults. Copy [`.env.example`](.env.example) to `.env`; every key is
documented there and has a flag of the same name (`HYP_BOX` and `--box`). Fonts: Helvetica only.

**PIN.** Only `HYP_PIN` in the environment, `HYP_PIN` in `.env`, or the interactive prompt. There is no PIN flag
(command lines are visible in `ps` and shell history). The PIN is never logged and is redacted from error output.
If it is stored in `.env`, run `chmod 600 .env` (a warning is printed otherwise). One login attempt is made per run,
because repeated wrong PINs lock the token.

Exit codes: 0 ok, 1 internal error, 2 usage/config/input error, 3 token, PIN or signing failure, 4 verification
failed, 130 interrupted. Errors are single-line messages; `HYP_DEBUG=1` adds a traceback for internal errors.

## Web UI

    pkcs11-pdf-signer --web [--host 127.0.0.1] [--port 8080]   # then open http://127.0.0.1:8080/

Upload a PDF in the browser, pick the certificate read from the token, fill in reason and location, drag a rectangle
on the page for the signature (the page and rectangle are also shown as ready-to-paste `HYP_PAGE=` / `HYP_BOX=` lines for `.env`, for headless signing), enter the PIN, sign and download the result. It uses the same signing code, and the
same settings (`.env`, `HYP_*`, `--device-name`, `--module`, `--timezone`, `--text`, ...), as the CLI. Run it on the
machine the token is plugged into. All assets (including pdf.js) are served locally, so no internet is needed.

The PIN is typed in the page, used for that one request and never logged or stored (a server-side `HYP_PIN` is used
only if the field is left empty). Uploads are held in memory and the temporary output directory is removed after each
request. There is no authentication and no TLS: keep the default loopback address and reach it through an SSH tunnel
(`ssh -L 8080:127.0.0.1:8080 server`); a warning is printed for any non-loopback `--host`. Cross-origin POSTs are
refused. `--mock-token` serves software test keys (PIN `1234`) for trying the UI without a token; its signatures are
not trusted.

## Build

    ./build.sh [ubuntu:22.04 | debian:12 | ubuntu:24.04]     # Docker -> dist/<image>/pkcs11-pdf-signer

Builds a PyInstaller binary with `vendor/` embedded; a binary needs glibc at least as new as its build image.
Development: `pip install -e ".[dev]"`, `ruff check .`, `pytest`. CI runs both, builds the `ubuntu:22.04` binary on
pushes to `main` and tags, and publishes it with `SHA256SUMS` on `v*` tags.

## Vendor files

[`vendor/`](vendor/) holds files from the Hypersecu Linux package, unmodified (`vendor/SHA256SUMS`): the PKCS#11
library, the vendor readme and the public CCA India 2022 root certificate. They belong to Hypersecu and their
licensors; see [`vendor/NOTICE`](vendor/NOTICE).
