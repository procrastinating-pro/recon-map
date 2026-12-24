#!/usr/bin/env bash
# Buduje dist/recon-map_<wersja>_all.deb. Wymaga: dpkg-deb, python3 z Pillow (ikona).
# Zależności (numpy, Pillow, pycryptodome) dociąga apt z repozytorium systemu.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
PY="${PYTHON:-python3}"
VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)"
OUT="dist/recon-map_${VERSION}_all.deb"

P="$(mktemp -d)"
trap 'rm -rf "$P"' EXIT
chmod 755 "$P"
umask 022

install -d "$P/DEBIAN" "$P/usr/lib/recon-map/wotmap/web" "$P/usr/share/doc/recon-map"
install -m644 wotmap/*.py "$P/usr/lib/recon-map/wotmap/"
install -m644 wotmap/web/* "$P/usr/lib/recon-map/wotmap/web/"
install -Dm755 packaging/recon-map.sh "$P/usr/bin/recon-map"
install -Dm644 packaging/recon-map.desktop "$P/usr/share/applications/recon-map.desktop"
install -d "$P/usr/share/icons/hicolor/256x256/apps"
"$PY" packaging/make_icon.py "$P/usr/share/icons/hicolor/256x256/apps/recon-map.png"
install -m644 LICENSE "$P/usr/share/doc/recon-map/copyright"
install -m644 README.md config.example.toml "$P/usr/share/doc/recon-map/"

cat > "$P/DEBIAN/control" <<CONTROL
Package: recon-map
Version: $VERSION
Architecture: all
Maintainer: recon-map <noreply@github.com>
Installed-Size: $(du -sk "$P/usr" | cut -f1)
Depends: python3 (>= 3.11), python3-numpy, python3-pil, python3-pycryptodome
Recommends: xdg-utils
Section: games
Priority: optional
Homepage: https://github.com/procrastinating-pro/recon-map
Description: heatmapy pozycji World of Tanks z replayów
 Pokazuje w przeglądarce, gdzie na danej mapie zwykle stoją i giną czołgi
 każdej klasy. Sam wykrywa trwającą bitwę. Nieoficjalne narzędzie fanowskie,
 niezwiązane z Wargaming.net.
CONTROL

cat > "$P/DEBIAN/postinst" <<'SH'
#!/bin/sh
set -e
if [ "$1" = configure ] && command -v py3compile >/dev/null; then
    py3compile -p recon-map /usr/lib/recon-map || true
fi
SH
cat > "$P/DEBIAN/prerm" <<'SH'
#!/bin/sh
set -e
find /usr/lib/recon-map -name __pycache__ -type d -prune -exec rm -rf {} +
SH
chmod 755 "$P/DEBIAN/postinst" "$P/DEBIAN/prerm"

mkdir -p dist
dpkg-deb --root-owner-group --build "$P" "$OUT"
