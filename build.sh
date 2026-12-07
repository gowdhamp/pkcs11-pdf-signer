#!/usr/bin/env bash
# Build a single-file binary inside a Docker image.
# The binary needs a glibc at least as new as the build image's, so the oldest image is the most portable.
#
#   ./build.sh [image]     ubuntu:22.04 (default) | debian:12 | ubuntu:24.04
#   Output: dist/<image with ':' replaced by '-'>/pkcs11-pdf-signer
set -euo pipefail
cd "$(dirname "$0")"

IMAGE=${1:-ubuntu:22.04}
OUT=dist/${IMAGE//[:\/]/-}

# Refuse to bundle modified vendor files.
(cd vendor && sha256sum -c --quiet SHA256SUMS)

mkdir -p "$OUT"

docker run --rm \
  -e HOST_UID="$(id -u)" \
  -e HOST_GID="$(id -g)" \
  -e OUT="$OUT" \
  -v "$PWD:/src:ro" \
  -v "$PWD/dist:/src/dist" \
  -w /work \
  "$IMAGE" bash -euc '
    export DEBIAN_FRONTEND=noninteractive

    # Tools: binutils for PyInstaller, curl for uv (uv provides Python 3.12 on any image).
    apt-get update -qq
    apt-get install -y -qq --no-install-recommends binutils curl ca-certificates >/dev/null
    curl -LsSf https://astral.sh/uv/0.5.31/install.sh | env UV_UNMANAGED_INSTALL=/usr/local/bin sh >/dev/null

    # Build in a scratch copy; /src is read-only.
    cp -r /src/pyproject.toml /src/README.md /src/src /src/vendor .
    uv venv -q --python 3.12 .venv
    uv pip install -q --python .venv/bin/python ".[build]"

    # No --strip: the bundled vendor library must stay byte-identical.
    .venv/bin/pyinstaller --noconfirm --clean --log-level WARN --onefile \
      --name pkcs11-pdf-signer \
      --paths src \
      --add-binary vendor/lib/libcastle_v2.so.1.0.0:vendor/lib \
      --add-data src/pkcs11_pdf_signer/webui:pkcs11_pdf_signer/webui \
      --add-data vendor/certs:vendor/certs \
      --add-data vendor/NOTICE:vendor \
      --add-data vendor/SHA256SUMS:vendor \
      --add-data vendor/readme:vendor \
      --collect-all pyhanko \
      --collect-all pyhanko_certvalidator \
      --collect-all pkcs11 \
      --collect-all tzdata \
      --collect-all oscrypto \
      --collect-submodules cryptography \
      --exclude-module tkinter \
      --exclude-module reportlab \
      src/pkcs11_pdf_signer/__main__.py

    install -o "$HOST_UID" -g "$HOST_GID" -m 755 \
      dist/pkcs11-pdf-signer "/src/$OUT/pkcs11-pdf-signer"
'

echo "built $OUT/pkcs11-pdf-signer"
