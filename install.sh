#!/usr/bin/env bash
# Installer for pkcs11-pdf-signer (unofficial Linux wrapper for Hypersecu HyperPKI tokens).
#
#   curl -fsSL https://raw.githubusercontent.com/gowdhamp/pkcs11-pdf-signer/v1.2.0/install.sh | sudo bash
#   curl -fsSL https://raw.githubusercontent.com/gowdhamp/pkcs11-pdf-signer/v1.2.0/install.sh | sudo bash -s -- --web --yes
#
# Run it with --help for all options. Re-running upgrades; --uninstall removes everything it installed.
set -euo pipefail

# ----------------------------------------------------------------------------- settings
DEFAULT_VERSION="1.2.0"
REPO="gowdhamp/pkcs11-pdf-signer"
NAME="pkcs11-pdf-signer"
ASSET="pkcs11-pdf-signer-ubuntu2204-x86_64"
SERVICE="pkcs11-pdf-signer-web"

VERSION="${PKCS11_SIGNER_VERSION:-$DEFAULT_VERSION}"
HOST="${PKCS11_SIGNER_HOST:-}"
PORT="${PKCS11_SIGNER_PORT:-}"
USB_ID="${PKCS11_SIGNER_USB_ID:-}"
# Test/packaging hooks: DESTDIR stages every path under a directory and skips system changes.
PREFIX="${PREFIX:-/usr/local}"
DESTDIR="${DESTDIR:-}"
BASE_URL="${PKCS11_SIGNER_BASE_URL:-}"    # override the release download URL (mirror / testing)
SCRIPT_URL="${PKCS11_SIGNER_SCRIPT_URL:-}"

ASSUME_YES=0
WANT_WEB=""        # "" = ask, 1 = yes, 0 = no
WANT_ENABLE=""     # "" = ask
WANT_START=""
STOP_PCSCD=""
UNINSTALL=0

# ----------------------------------------------------------------------------- helpers
if [ -t 2 ]; then B=$'\033[1m'; R=$'\033[31m'; Y=$'\033[33m'; G=$'\033[32m'; N=$'\033[0m'; else B=""; R=""; Y=""; G=""; N=""; fi
info() { printf '%s==>%s %s\n' "$B" "$N" "$*" >&2; }
ok()   { printf '%s ok%s %s\n' "$G" "$N" "$*" >&2; }
warn() { printf '%swarning:%s %s\n' "$Y" "$N" "$*" >&2; }
die()  { printf '%serror:%s %s\n' "$R" "$N" "$*" >&2; exit 1; }

usage() {
  cat <<EOF
Usage: install.sh [options]

  --version X.Y.Z    release to install (default: $DEFAULT_VERSION)
  --web              set up the web UI as a systemd service (no question asked)
  --no-service       do not set up a service (no question asked)
  --host ADDR        web UI listen address (default 127.0.0.1)
  --port N           web UI listen port (default 8080)
  --enable           enable the service at boot (no question asked)
  --start            start the service now (no question asked)
  --usb-id VID:PID   token USB id for the udev rule (default: autodetect, else vendor ids 2ccf and 096e)
  --stop-pcscd       stop and disable pcscd (it can hold the token)
  -y, --yes          never prompt; take defaults (service only with --web; then enable + start)
  --uninstall        remove the binary, service and udev rule
  -h, --help         show this help

Environment: PKCS11_SIGNER_VERSION, _HOST, _PORT, _USB_ID, _BASE_URL; PREFIX (default /usr/local).
Without a terminal (and without --yes) every question takes its default answer.
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --version)    [ $# -ge 2 ] || die "--version needs a value"; VERSION="$2"; shift 2 ;;
    --version=*)  VERSION="${1#*=}"; shift ;;
    --web)        WANT_WEB=1; shift ;;
    --no-service) WANT_WEB=0; shift ;;
    --host)       [ $# -ge 2 ] || die "--host needs a value"; HOST="$2"; shift 2 ;;
    --host=*)     HOST="${1#*=}"; shift ;;
    --port)       [ $# -ge 2 ] || die "--port needs a value"; PORT="$2"; shift 2 ;;
    --port=*)     PORT="${1#*=}"; shift ;;
    --enable)     WANT_ENABLE=1; shift ;;
    --start)      WANT_START=1; shift ;;
    --usb-id)     [ $# -ge 2 ] || die "--usb-id needs a value"; USB_ID="$2"; shift 2 ;;
    --usb-id=*)   USB_ID="${1#*=}"; shift ;;
    --stop-pcscd) STOP_PCSCD=1; shift ;;
    -y|--yes)     ASSUME_YES=1; shift ;;
    --uninstall)  UNINSTALL=1; shift ;;
    -h|--help)    usage; exit 0 ;;
    *)            usage >&2; die "unknown option: $1" ;;
  esac
done

VERSION="${VERSION#v}"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+([.-][0-9A-Za-z.-]+)?$ ]] || die "invalid version: $VERSION"
[ -z "$HOST" ] || [[ "$HOST" =~ ^[A-Za-z0-9.:_-]+$ ]] || die "invalid host: $HOST"
if [ -n "$PORT" ]; then
  [[ "$PORT" =~ ^[0-9]+$ ]] && [ "$PORT" -ge 1 ] && [ "$PORT" -le 65535 ] || die "invalid port: $PORT"
fi
if [ -n "$USB_ID" ]; then
  [[ "$USB_ID" =~ ^[0-9a-fA-F]{4}:[0-9a-fA-F]{4}$ ]] || die "--usb-id must look like 096e:0850"
  USB_ID="$(printf '%s' "$USB_ID" | tr 'A-F' 'a-f')"
fi
[ -n "$BASE_URL" ] || BASE_URL="https://github.com/$REPO/releases/download/v$VERSION"
[ -n "$SCRIPT_URL" ] || SCRIPT_URL="https://raw.githubusercontent.com/$REPO/v$VERSION/install.sh"

# ----------------------------------------------------------------------------- privileges
if [ -z "$DESTDIR" ] && [ "$(id -u)" -ne 0 ]; then
  command -v sudo >/dev/null 2>&1 || die "run as root (sudo is not installed)"
  info "root is needed; re-running with sudo"
  src="${BASH_SOURCE[0]:-}"
  if [ -n "$src" ] && [ -f "$src" ] && [ -r "$src" ]; then
    exec sudo -E bash "$src" "$@"
  fi
  # Piped from curl: stdin was the script, so fetch a copy and run that.
  tmp_self="$(mktemp)"
  trap 'rm -f "$tmp_self"' EXIT
  curl -fsSL "$SCRIPT_URL" -o "$tmp_self" || die "cannot download $SCRIPT_URL"
  sudo -E bash "$tmp_self" "$@"
  exit $?
fi

# ----------------------------------------------------------------------------- terminal
# Prompts read /dev/tty so they work under `curl | bash`.
TTY_OK=0
if [ "$ASSUME_YES" -eq 0 ] && { : </dev/tty; } 2>/dev/null; then TTY_OK=1; fi

# ask "question" default(y|n) -> returns 0 for yes
ask() {
  local q="$1" def="$2" hint ans
  [ "$def" = y ] && hint="[Y/n]" || hint="[y/N]"
  if [ "$TTY_OK" -eq 1 ]; then
    printf '%s %s ' "$q" "$hint" >/dev/tty
    IFS= read -r ans </dev/tty || ans=""
    ans="${ans:-$def}"
  else
    ans="$def"
  fi
  [[ "$ans" =~ ^[Yy] ]]
}

# ask_value "question" default -> prints the answer
ask_value() {
  local q="$1" def="$2" ans=""
  if [ "$TTY_OK" -eq 1 ]; then
    printf '%s [%s] ' "$q" "$def" >/dev/tty
    IFS= read -r ans </dev/tty || ans=""
  fi
  printf '%s' "${ans:-$def}"
}

# ----------------------------------------------------------------------------- paths
BIN_DIR="$DESTDIR$PREFIX/bin"
BIN="$BIN_DIR/$NAME"
UNIT_DIR="$DESTDIR/etc/systemd/system"
UNIT="$UNIT_DIR/$SERVICE.service"
UDEV_RULE="$DESTDIR/etc/udev/rules.d/70-$NAME.rules"
CONF_DIR="$DESTDIR/etc/$NAME"
ENV_FILE="$CONF_DIR/web.env"
REAL_BIN="$PREFIX/bin/$NAME"      # path written into the unit (never includes DESTDIR)

HAVE_SYSTEMD=0
if [ -z "$DESTDIR" ] && command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then HAVE_SYSTEMD=1; fi
if [ -n "$DESTDIR" ]; then info "staging into DESTDIR=$DESTDIR (no system changes)"; fi

sysctl_do() { if [ "$HAVE_SYSTEMD" -eq 1 ]; then systemctl "$@"; fi; }

# ----------------------------------------------------------------------------- uninstall
if [ "$UNINSTALL" -eq 1 ]; then
  info "uninstalling $NAME"
  if [ "$HAVE_SYSTEMD" -eq 1 ] && [ -f "$UNIT" ]; then
    systemctl disable --now "$SERVICE.service" >/dev/null 2>&1 || true
  fi
  rm -f "$UNIT" "$BIN" "$UDEV_RULE"
  sysctl_do daemon-reload
  if [ -z "$DESTDIR" ] && command -v udevadm >/dev/null 2>&1; then udevadm control --reload-rules || true; fi
  if [ -d "$CONF_DIR" ]; then warn "kept $CONF_DIR (your settings); remove it by hand if unwanted"; fi
  ok "removed $BIN, $UNIT and $UDEV_RULE where present"
  exit 0
fi

# ----------------------------------------------------------------------------- checks
[ "$(uname -s)" = Linux ] || die "Linux only"
case "$(uname -m)" in
  x86_64|amd64) ;;
  *) die "the prebuilt binary is x86-64 only (this machine: $(uname -m)); build from source, see the README" ;;
esac
if command -v ldd >/dev/null 2>&1; then
  glibc="$(ldd --version 2>&1 | head -n1 | grep -Eo '[0-9]+\.[0-9]+$' || true)"
  if [ -n "$glibc" ] && [ "$(printf '%s\n2.35\n' "$glibc" | sort -V | head -n1)" != "2.35" ]; then
    warn "glibc $glibc is older than 2.35 (Ubuntu 22.04 / Debian 12); the binary may not start"
  fi
fi

# ----------------------------------------------------------------------------- dependencies
pkg_install() {
  [ -z "$DESTDIR" ] || { warn "staging mode: not installing packages ($*)"; return 0; }
  if command -v apt-get >/dev/null 2>&1; then
    DEBIAN_FRONTEND=noninteractive apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$@"
  elif command -v dnf >/dev/null 2>&1; then dnf install -y -q "$@"
  elif command -v yum >/dev/null 2>&1; then yum install -y -q "$@"
  elif command -v zypper >/dev/null 2>&1; then zypper --non-interactive install "$@"
  elif command -v pacman >/dev/null 2>&1; then pacman -S --noconfirm --needed "$@"
  elif command -v apk >/dev/null 2>&1; then apk add "$@"
  else return 1
  fi
}
# Package names differ per family.
pkg_name() {
  case "$1" in
    stdcpp) if command -v apt-get >/dev/null 2>&1; then echo libstdc++6
            elif command -v pacman >/dev/null 2>&1; then echo gcc-libs
            else echo libstdc++; fi ;;
    certs)  if command -v apt-get >/dev/null 2>&1 || command -v apk >/dev/null 2>&1; then echo ca-certificates
            elif command -v pacman >/dev/null 2>&1; then echo ca-certificates; else echo ca-certificates; fi ;;
  esac
}

need=()
command -v curl >/dev/null 2>&1 || need+=(curl)
command -v sha256sum >/dev/null 2>&1 || need+=(coreutils)
if ! { command -v ldconfig >/dev/null 2>&1 && ldconfig -p 2>/dev/null | grep 'libstdc++\.so\.6' >/dev/null; }; then
  need+=("$(pkg_name stdcpp)")
fi
if [ "${#need[@]}" -gt 0 ]; then
  info "installing missing dependencies: ${need[*]}"
  pkg_install "${need[@]}" || die "no supported package manager; install manually: ${need[*]}"
fi

# ----------------------------------------------------------------------------- download + verify
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
info "downloading $NAME v$VERSION"
curl -fsSL --retry 3 -o "$work/$ASSET" "$BASE_URL/$ASSET" \
  || die "cannot download $BASE_URL/$ASSET (does release v$VERSION exist and include the binary?)"
curl -fsSL --retry 3 -o "$work/SHA256SUMS" "$BASE_URL/SHA256SUMS" \
  || die "cannot download $BASE_URL/SHA256SUMS; refusing to install an unverified binary"
expected="$(awk -v f="$ASSET" '$2 == f || $2 == "*" f {print $1}' "$work/SHA256SUMS" | head -n1)"
[ -n "$expected" ] || die "SHA256SUMS has no entry for $ASSET"
actual="$(sha256sum "$work/$ASSET" | awk '{print $1}')"
[ "$expected" = "$actual" ] || die "checksum mismatch for $ASSET (expected $expected, got $actual)"
ok "sha256 verified"

# ----------------------------------------------------------------------------- install binary
old_version=""
[ ! -x "$BIN" ] || old_version="$("$BIN" --version 2>/dev/null || true)"
mkdir -p "$BIN_DIR"
install -m 0755 "$work/$ASSET" "$BIN.new"
mv -f "$BIN.new" "$BIN"      # atomic: safe while the service is running
if [ -n "$old_version" ]; then ok "upgraded ($old_version -> v$VERSION) at $BIN"; else ok "installed $BIN"; fi
if [ -z "$DESTDIR" ]; then
  "$BIN" --version >/dev/null 2>&1 \
    || warn "the binary did not start; check that /tmp is not mounted noexec (or set TMPDIR) and your glibc is recent enough"
fi

# ----------------------------------------------------------------------------- udev rule
detect_usb_id() {
  local d vid pid text
  for d in /sys/bus/usb/devices/*; do
    [ -r "$d/idVendor" ] || continue
    vid="$(cat "$d/idVendor")"; pid="$(cat "$d/idProduct" 2>/dev/null || true)"
    text="$(cat "$d/manufacturer" "$d/product" 2>/dev/null | tr '\n' ' ' || true)"
    if grep -iE 'hypersecu|hyperpki|hyp2003|feitian|epass' >/dev/null <<<"$text"; then
      printf '%s:%s' "$vid" "$pid"; return 0
    fi
  done
  return 1
}

info "configuring USB access for the token"
rule_ids=()
if [ -n "$USB_ID" ]; then rule_ids+=("$USB_ID")
elif found="$(detect_usb_id)"; then ok "found token $found"; rule_ids+=("$found")
else
  warn "no token is plugged in; allowing the Hypersecu (2ccf) and Feitian (096e) vendor ids (re-run with --usb-id VID:PID to be exact; see 'pkcs11-pdf-signer list-devices')"
  rule_ids+=("2ccf:*" "096e:*")
fi
group_line='MODE="0660", TAG+="uaccess"'
if getent group plugdev >/dev/null 2>&1; then group_line='MODE="0660", GROUP="plugdev", TAG+="uaccess"'; fi
mkdir -p "$(dirname "$UDEV_RULE")"
{
  echo "# Written by the $NAME installer: lets non-root users open the token."
  for id in "${rule_ids[@]}"; do
    pid="${id#*:}"; pid_match=""
    [ "$pid" = "*" ] || pid_match=", ATTR{idProduct}==\"$pid\""
    echo "SUBSYSTEM==\"usb\", ATTR{idVendor}==\"${id%%:*}\"$pid_match, $group_line"
  done
} >"$UDEV_RULE"
chmod 0644 "$UDEV_RULE"
if [ -z "$DESTDIR" ] && command -v udevadm >/dev/null 2>&1; then
  udevadm control --reload-rules && udevadm trigger --subsystem-match=usb --action=change || true
fi
ok "udev rule: $UDEV_RULE (unplug and re-plug the token once)"
if getent group plugdev >/dev/null 2>&1; then
  echo "    non-root users outside a desktop session must be in group plugdev: sudo usermod -aG plugdev USER" >&2
fi

# ----------------------------------------------------------------------------- pcscd
if [ "$HAVE_SYSTEMD" -eq 1 ] && systemctl is-active --quiet pcscd.service pcscd.socket 2>/dev/null; then
  warn "pcscd is running and can hold the token, which makes signing fail"
  if [ -n "$STOP_PCSCD" ] || ask "Stop and disable pcscd (smart-card daemon)?" n; then
    systemctl disable --now pcscd.socket pcscd.service >/dev/null 2>&1 || true
    ok "pcscd stopped and disabled (undo: systemctl enable --now pcscd.socket)"
  else
    echo "    if signing fails, run: sudo systemctl disable --now pcscd.socket pcscd.service" >&2
  fi
fi

# ----------------------------------------------------------------------------- web service
service_done=0
url=""
if [ "$HAVE_SYSTEMD" -eq 0 ] && [ -z "$DESTDIR" ]; then
  if [ "$WANT_WEB" = 1 ]; then warn "systemd is not available; skipping the web UI service. Run it by hand: $NAME --web"; fi
else
  existing=0; [ -f "$UNIT" ] && existing=1
  if [ -z "$WANT_WEB" ]; then
    if [ "$ASSUME_YES" -eq 1 ]; then WANT_WEB=0
    elif [ "$existing" -eq 1 ]; then
      if ask "The web UI service already exists. Rewrite its unit file?" n; then WANT_WEB=1; else WANT_WEB=0; fi
    elif ask "Set up the web UI as a systemd service?" n; then WANT_WEB=1; else WANT_WEB=0; fi
  fi
  if [ "$WANT_WEB" = 1 ]; then
    if [ -z "$HOST" ]; then HOST="$(ask_value "Listen address" 127.0.0.1)"; fi
    if [ -z "$PORT" ]; then PORT="$(ask_value "Listen port" 8080)"; fi
    [[ "$HOST" =~ ^[A-Za-z0-9.:_-]+$ ]] || die "invalid host: $HOST"
    [[ "$PORT" =~ ^[0-9]+$ ]] && [ "$PORT" -ge 1 ] && [ "$PORT" -le 65535 ] || die "invalid port: $PORT"
    case "$HOST" in
      127.*|localhost|::1) ;;
      *) warn "$HOST is not a loopback address: the web UI has NO authentication and NO TLS. Anyone who can reach $HOST:$PORT can use the token (with the PIN). Prefer 127.0.0.1 plus an SSH tunnel." ;;
    esac

    mkdir -p "$UNIT_DIR" "$CONF_DIR"
    if [ ! -f "$ENV_FILE" ]; then
      cat >"$ENV_FILE" <<'EOF'
# Optional HYP_* settings for the web UI service (see the README). One KEY=value per line.
# Do not put HYP_PIN here unless you accept that root can read it; the web page asks for the PIN.
# HYP_DEVICE_NAME=Hypersecu USB TOKEN
# HYP_TIMEZONE=UTC
EOF
      chmod 0640 "$ENV_FILE"
    fi
    supp=""
    if getent group plugdev >/dev/null 2>&1; then supp="SupplementaryGroups=plugdev"; fi
    cat >"$UNIT" <<EOF
[Unit]
Description=pkcs11-pdf-signer web UI (unofficial HyperPKI PDF signing)
Documentation=https://github.com/$REPO
After=network.target

[Service]
Type=simple
ExecStart=$REAL_BIN --web --host $HOST --port $PORT
EnvironmentFile=-/etc/$NAME/web.env
Restart=on-failure
RestartSec=3
DynamicUser=yes
$supp
# Hardening (USB access is needed, so PrivateDevices stays off).
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
CapabilityBoundingSet=
SystemCallArchitectures=native
UMask=0077

[Install]
WantedBy=multi-user.target
EOF
    chmod 0644 "$UNIT"
    sed -i '/^$/N;/^\n$/D' "$UNIT"
    ok "wrote $UNIT"
    sysctl_do daemon-reload
    service_done=1
    shown="$HOST"; case "$HOST" in 0.0.0.0|::|"[::]") shown="127.0.0.1" ;; esac
    case "$shown" in *:*) shown="[$shown]" ;; esac
    url="http://$shown:$PORT/"

    if [ "$HAVE_SYSTEMD" -eq 1 ]; then
      do_enable=0; do_start=0
      if [ -n "$WANT_ENABLE" ]; then do_enable=1
      elif [ "$ASSUME_YES" -eq 1 ]; then do_enable=1
      elif ask "Enable the service at boot?" y; then do_enable=1; fi
      if [ -n "$WANT_START" ]; then do_start=1
      elif [ "$ASSUME_YES" -eq 1 ]; then do_start=1
      elif ask "Start the service now?" y; then do_start=1; fi
      if [ "$do_enable" -eq 1 ]; then systemctl enable "$SERVICE.service" >/dev/null 2>&1 && ok "enabled at boot"; fi
      if [ "$do_start" -eq 1 ]; then
        if systemctl restart "$SERVICE.service"; then ok "started $SERVICE"
        else warn "the service did not start: journalctl -u $SERVICE -n 50"; fi
      fi
    fi
  elif [ "$existing" -eq 1 ] && systemctl is-active --quiet "$SERVICE.service" 2>/dev/null; then
    systemctl restart "$SERVICE.service" && ok "restarted $SERVICE with the new binary"
  fi
fi

# ----------------------------------------------------------------------------- summary
echo >&2
info "done: $NAME v$VERSION"
cat >&2 <<EOF
  try it:        $NAME --help
                 $NAME list-devices
                 $NAME --web                     (local web UI, no service)
EOF
if [ "$service_done" -eq 1 ]; then
  cat >&2 <<EOF
  web UI:        $url
  status:        systemctl status $SERVICE
  logs:          journalctl -u $SERVICE -f
  restart/stop:  sudo systemctl restart $SERVICE   |   sudo systemctl stop $SERVICE
  settings:      /etc/$NAME/web.env  (then restart the service)
EOF
fi
echo "  uninstall:     curl -fsSL $SCRIPT_URL | sudo bash -s -- --uninstall" >&2
