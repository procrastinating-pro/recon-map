#!/usr/bin/env bash
# Buduje na Linuksie dist/recon-map-<wersja>-setup.exe: osadzony Python z python.org,
# koła Windows z PyPI, kod programu i instalator NSIS.
# Wymaga: makensis (apt install nsis), curl, unzip, python3 z pip i Pillow (ikona).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
PY="${PYTHON:-python3}"
PY_VERSION=3.13.17
PY_SHA256=9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38
VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)"
TAG="$(cut -d. -f1,2 <<< "$PY_VERSION" | tr -d .)"

B="$(mktemp -d)"
trap 'rm -rf "$B"' EXIT
mkdir -p "$B/python" "$B/app/wotmap" dist

curl -fsSL -o "$B/python.zip" "https://www.python.org/ftp/python/$PY_VERSION/python-$PY_VERSION-embed-amd64.zip"
echo "$PY_SHA256  $B/python.zip" | sha256sum -c --quiet
unzip -q "$B/python.zip" -d "$B/python"
# plik ._pth ustala całe sys.path: bieżący katalog i PYTHONPATH użytkownika nie mają wpływu
printf '%s\r\n' "python$TAG.zip" . '..\site-packages' '..\app' > "$B/python/python$TAG._pth"

"$PY" -m pip install -q --disable-pip-version-check --no-deps --only-binary=:all: --platform win_amd64 \
    --python-version "$TAG" --implementation cp --target "$B/site-packages" -r packaging/requirements-windows.txt
rm -rf "$B/site-packages/bin"
find "$B/site-packages" -type d \( -name tests -o -name SelfTest -o -name __pycache__ \) -prune -exec rm -rf {} +

cp wotmap/*.py "$B/app/wotmap/"
cp -r wotmap/web "$B/app/wotmap/"
cp LICENSE README.md config.example.toml packaging/recon-map.cmd "$B/"
sed -i 's/\r*$/\r/' "$B/recon-map.cmd"
"$PY" packaging/make_icon.py "$B/recon-map.ico"

makensis -V2 -INPUTCHARSET UTF8 -DVERSION="$VERSION" -DSRC="$B" \
    -DOUT="$PWD/dist/recon-map-$VERSION-setup.exe" packaging/installer.nsi
ls -lh "dist/recon-map-$VERSION-setup.exe"
