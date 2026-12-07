# pkcs11-pdf-signer

> **UNOFFICIAL.** An independent Linux implementation for signing PDFs with Hypersecu HyperPKI (HYP2003) USB
> tokens. It is not affiliated with, endorsed by or supported by Hypersecu, Feitian or any Certifying Authority.
> "Hypersecu", "HyperPKI", "HYP2003", "ePass2003" and "FEITIAN" are trademarks of their owners, used only to
> name compatible hardware. The vendor files in `vendor/` are redistributed unmodified; rights holders who want
> them removed can open an issue and they will be removed. You are responsible for the validity of your signatures.

Adds a visible PAdES signature (SHA-256) to a PDF using the certificate and key on your token, through the vendor's
PKCS#11 library. Built on [pyHanko](https://github.com/MatthiasValvekens/pyHanko). Use it from the command line or
from a small local web page.

- Single-file binary, nothing else to install (the vendor library is bundled).
- CLI for scripts and batch signing, web UI for placing the signature box with the mouse.
- Offline `verify` against the vendor CA.
- The PIN is never logged and never accepted as a command-line flag.

## Contents

[Quick install](#quick-install) · [Usage (CLI)](#usage-cli) · [Web UI](#web-ui) · [Configuration](#configuration) ·
[Web UI as a service](#web-ui-as-a-systemd-service) · [Upgrade](#upgrade) · [Uninstall](#uninstall) ·
[Troubleshooting](#troubleshooting) · [Build from source](#build-from-source) · [Vendor files](#vendor-files)

## Quick install

Requirements: x86-64 Linux with glibc 2.35 or newer (Ubuntu 22.04+, Debian 12+, or equivalent), `curl`, and `sudo`.

```sh
curl -fsSL https://raw.githubusercontent.com/gowdhamp/pkcs11-pdf-signer/v1.2.0/install.sh | sudo bash
```

The installer:

1. Downloads the release binary and verifies it against the published `SHA256SUMS` (it refuses to install on a mismatch).
2. Installs it as `/usr/local/bin/pkcs11-pdf-signer`.
3. Installs missing dependencies (`curl`, `libstdc++`) with `apt`, `dnf`, `yum`, `zypper`, `pacman` or `apk`.
4. Writes a udev rule (`/etc/udev/rules.d/70-pkcs11-pdf-signer.rules`) so you can use the token without root.
   It matches the plugged-in token, or the Hypersecu (`2ccf`) and Feitian (`096e`) vendor ids if none is found.
5. Offers to stop `pcscd`, which can hold the token and make signing fail.
6. Asks whether to run the web UI as a systemd service (see [below](#web-ui-as-a-systemd-service)).

Questions are read from the terminal even when the script is piped from `curl`. Re-running it is safe.
After installing, unplug and re-plug the token once, then check:

```sh
pkcs11-pdf-signer --version
pkcs11-pdf-signer list-devices
```

### Installer options

Pass options after `bash -s --`, for example
`curl -fsSL <url> | sudo bash -s -- --web --host 127.0.0.1 --port 8080 --yes`.

| Option | Meaning |
| --- | --- |
| `--version X.Y.Z` | Release to install (default: the version the script belongs to). |
| `--web` | Set up the web UI service without asking. |
| `--no-service` | Do not set up a service and do not ask. |
| `--host ADDR`, `--port N` | Web UI listen address (default `127.0.0.1`) and port (default `8080`). |
| `--enable`, `--start` | Enable at boot / start now without asking. |
| `--usb-id VID:PID` | Token USB id for the udev rule (see `list-devices`). |
| `--stop-pcscd` | Stop and disable `pcscd` without asking. |
| `-y`, `--yes` | Never prompt. A service is created only with `--web`; it is then enabled and started. |
| `--uninstall` | Remove what the installer added. |
| `-h`, `--help` | Show the options. |

Environment variables `PKCS11_SIGNER_VERSION`, `PKCS11_SIGNER_HOST`, `PKCS11_SIGNER_PORT`, `PKCS11_SIGNER_USB_ID` work
like the flags. Without a terminal and without `--yes`, every question takes its default answer (no service).

### Manual install

```sh
V=1.2.0
curl -LO https://github.com/gowdhamp/pkcs11-pdf-signer/releases/download/v$V/pkcs11-pdf-signer-ubuntu2204-x86_64
curl -LO https://github.com/gowdhamp/pkcs11-pdf-signer/releases/download/v$V/SHA256SUMS
sha256sum -c --ignore-missing SHA256SUMS
sudo install -m755 pkcs11-pdf-signer-ubuntu2204-x86_64 /usr/local/bin/pkcs11-pdf-signer
```

You then need USB access to the token yourself: a udev rule for its vid:pid (`list-devices` shows it), and `pcscd`
stopped if it holds the token. `/tmp` must not be mounted `noexec` (or set `TMPDIR`).

## Usage (CLI)

```sh
pkcs11-pdf-signer list-devices                  # USB devices; the configured token is marked *
pkcs11-pdf-signer sign invoice.pdf              # prompts for the PIN, writes invoice-signed.pdf
pkcs11-pdf-signer sign --page 1 --box 36,36,180,50 --reason Approved invoice.pdf
pkcs11-pdf-signer verify invoice-signed.pdf     # offline, against the vendor CA (+ --trust-roots)
```

Run `pkcs11-pdf-signer sign --help` for all flags. Fonts: Helvetica only.

**PIN.** Only `HYP_PIN` in the environment, `HYP_PIN` in `.env`, or the interactive prompt. There is no PIN flag
(command lines are visible in `ps` and shell history). The PIN is never logged and is redacted from error output.
If it is stored in `.env`, run `chmod 600 .env` (a warning is printed otherwise). One login attempt is made per run,
because repeated wrong PINs lock the token.

| Exit code | Meaning |
| --- | --- |
| 0 | OK |
| 1 | Internal error (`HYP_DEBUG=1` adds a traceback) |
| 2 | Usage, configuration or input error |
| 3 | Token, PIN or signing failure |
| 4 | Verification failed |
| 130 | Interrupted |

Errors are single-line messages.

## Web UI

```sh
pkcs11-pdf-signer --web [--host 127.0.0.1] [--port 8080]   # then open http://127.0.0.1:8080/
```

Run it on the machine the token is plugged into. Steps:

1. Upload a PDF.
2. Pick the certificate read from the token and fill in reason and location.
3. Drag a rectangle on the page where the signature should go.
4. Enter the PIN, sign, and download the result.

It uses the same signing code and the same settings (`.env`, `HYP_*`, `--device-name`, `--module`, `--timezone`,
`--text`, ...) as the CLI. All assets, including pdf.js, are served locally, so no internet is needed.

![Drawing the signature rectangle](docs/screenshots/03-rectangle-env-line.png)

### Headless signing: reuse the rectangle

After you draw a rectangle, the page shows the page number and box as ready-to-paste lines:

```sh
HYP_PAGE=1
HYP_BOX=36,36,180,50
```

Put them in `.env` (or export them) and the CLI places the signature in the same spot, which suits repeated or
automated signing of invoices with the same layout:

```sh
pkcs11-pdf-signer sign invoice.pdf
```

### Security

- The PIN is typed in the page, used for that one request and never logged or stored (a server-side `HYP_PIN` is used
  only if the field is left empty).
- Uploads are held in memory and the temporary output directory is removed after each request.
- There is **no authentication and no TLS**. Keep the default loopback address and reach it through an SSH tunnel:
  `ssh -L 8080:127.0.0.1:8080 server`. A warning is printed for any non-loopback `--host`.
- Cross-origin POSTs are refused.
- `--mock-token` serves software test keys (PIN `1234`) for trying the UI without a token; its signatures are not trusted.

## Configuration

Settings come from, in order of precedence: command-line flags, real environment variables (`export HYP_...`), a
`.env` file in the current directory, defaults. Copy [`.env.example`](.env.example) to `.env`; every key is optional
and has a flag of the same name (`HYP_BOX` is `--box`).

| Variable | Flag | Default | Meaning |
| --- | --- | --- | --- |
| `HYP_PIN` | none | prompt | Token PIN (environment or `.env` only). |
| `HYP_DEVICE_NAME` | `--device-name` | `Hypersecu USB TOKEN` | Token name, matched ignoring case and punctuation. |
| `HYP_MODULE` | `--module` | bundled vendor library | PKCS#11 library path. |
| `HYP_CERT_LABEL` | `--cert-label` | the only certificate | Certificate and key label on the token. |
| `HYP_PAGE` | `--page` | `last` | `first`, `last`, `N` (1-based) or `-N` (from the end). |
| `HYP_REASON` | `--reason` | empty | Signature reason. |
| `HYP_LOCATION` | `--location` | empty | Signature location. |
| `HYP_BOX` | `--box` | 180x50 bottom right, 36 pt margin | `x,y,w,h` in points, origin bottom-left. |
| `HYP_VISIBLE` | `--invisible` (sign) | `true` | `false` makes an invisible signature. |
| `HYP_TEXT` | `--text` | `Digitally signed by {signer}\nDate: {date}` | Stamp text; also `{reason}`, `{location}`; `\n` is a line break. |
| `HYP_TIMEZONE` | `--timezone` | `UTC` | IANA name or `local`, for the date on the stamp. |
| `HYP_OUTPUT_DIR` | `--output-dir` | next to the input | Output directory. |
| `HYP_TRUST_ROOTS` | `--trust-roots` | vendor CA only | Extra CA files or directories for `verify`, `:`-separated. |
| `HYP_DEBUG` | none | unset | `1` shows Python tracebacks for internal errors. |

## Web UI as a systemd service

The installer can create `/etc/systemd/system/pkcs11-pdf-signer-web.service`. It runs
`pkcs11-pdf-signer --web --host HOST --port PORT` as a dynamic unprivileged user with systemd hardening, restarts on
failure, and stores no PIN. It then asks whether to enable it at boot and whether to start it now.

Optional `HYP_*` settings for the service go in `/etc/pkcs11-pdf-signer/web.env` (one `KEY=value` per line, created
by the installer); restart the service after editing. Without systemd the installer skips the service; run
`pkcs11-pdf-signer --web` by hand.

```sh
systemctl status pkcs11-pdf-signer-web
journalctl -u pkcs11-pdf-signer-web -f
sudo systemctl restart pkcs11-pdf-signer-web
sudo systemctl disable --now pkcs11-pdf-signer-web
```

A non-loopback host exposes an unauthenticated signing page; the installer warns about it. Prefer `127.0.0.1` and an
SSH tunnel.

## Upgrade

Run the installer of the newer release; it replaces the binary atomically and restarts a running service:

```sh
curl -fsSL https://raw.githubusercontent.com/gowdhamp/pkcs11-pdf-signer/v1.2.0/install.sh | sudo bash
```

Use another tag in the URL (or `--version`) for a different release.

## Uninstall

```sh
curl -fsSL https://raw.githubusercontent.com/gowdhamp/pkcs11-pdf-signer/v1.2.0/install.sh | sudo bash -s -- --uninstall
```

This stops and removes the service, the binary and the udev rule. `/etc/pkcs11-pdf-signer/` (your settings) is kept.
If you stopped `pcscd`, re-enable it with `sudo systemctl enable --now pcscd.socket`.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `no token matching ...` | Check `pkcs11-pdf-signer list-devices`. Re-plug the token after install; set `HYP_DEVICE_NAME`; re-run the installer with `--usb-id VID:PID` if your token has another id. |
| `cannot load token driver` or the token is busy | `pcscd` may hold it: `sudo systemctl disable --now pcscd.socket pcscd.service`. |
| Permission denied on the USB device | Re-plug after install; outside a desktop session add yourself to `plugdev` (`sudo usermod -aG plugdev $USER`) and log in again. |
| Binary does not start | `/tmp` must not be `noexec` (or set `TMPDIR`); glibc must be 2.35 or newer. |
| Wrong PIN | One attempt is made per run, because repeated wrong PINs lock the token. |
| Service fails to start | `journalctl -u pkcs11-pdf-signer-web -n 50`; is the port already in use? |
| Installer: `cannot download` | The release tag must exist and include the binary and `SHA256SUMS`. |
| Anything else | Run with `HYP_DEBUG=1` for a traceback. |

## Build from source

```sh
./build.sh [ubuntu:22.04 | debian:12 | ubuntu:24.04]     # Docker -> dist/<image>/pkcs11-pdf-signer
```

Builds a PyInstaller binary with `vendor/` embedded; a binary needs glibc at least as new as its build image. To run
from Python 3.11+ instead: `pip install .` (you then handle USB access and `pcscd` yourself, as in
[Manual install](#manual-install)).

Development: `pip install -e ".[dev]"`, `ruff check .`, `pytest`. CI runs both, builds the `ubuntu:22.04` binary on
pushes to `main` and tags, and publishes it with `SHA256SUMS` on `v*` tags. The installer downloads that release asset.

## Vendor files

[`vendor/`](vendor/) holds files from the Hypersecu Linux package, unmodified (`vendor/SHA256SUMS`): the PKCS#11
library, the vendor readme and the public CCA India 2022 root certificate. They belong to Hypersecu and their
licensors; see [`vendor/NOTICE`](vendor/NOTICE).
