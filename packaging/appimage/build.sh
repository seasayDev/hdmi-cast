#!/usr/bin/env bash
# Construit l'AppImage HDMI Cast dans dist/.
# Dépendances sur la machine de build : podman (ou docker), curl, une session graphique
# pour le test de fumée. L'assemblage se fait dans Debian 13 (glibc 2.41).
set -euo pipefail

HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
BUILD="${BUILD_DIR:-/tmp/opencode/hdmicast-appimage-build}"
DIST="$ROOT/dist"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/hdmicast/__init__.py")"
ARCH="x86_64"
OUT="$DIST/HDMI_Cast-${VERSION}-${ARCH}.AppImage"
IMAGE_NAME="localhost/hdmicast-appimage-builder:trixie"
TOOL_URL="https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"

RUNTIME=""
if command -v podman >/dev/null 2>&1; then
    RUNTIME="podman"
elif command -v docker >/dev/null 2>&1; then
    RUNTIME="docker"
else
    echo "ERREUR : podman ou docker est requis pour construire dans Debian 13." >&2
    exit 1
fi
echo "[build] moteur de conteneurs : $RUNTIME ; version $VERSION ; $BUILD"

mkdir -p "$BUILD" "$DIST"

# Image de build (mise en cache par podman ; rapide si déjà construite)
echo "[build] image de construction Debian 13"
$RUNTIME build -q -t "$IMAGE_NAME" "$HERE" >/dev/null

# Assemblage de l'AppDir dans le conteneur
echo "[build] assemblage de l'AppDir"
rm -rf "$BUILD/AppDir"
$RUNTIME run --rm --security-opt label=disable \
    -v "$ROOT":/src:ro -v "$BUILD":/build \
    "$IMAGE_NAME" bash /src/packaging/appimage/assemble.sh /src /build

# appimagetool (téléchargé une fois, mis en cache dans BUILD)
if [ ! -x "$BUILD/appimagetool-x86_64.AppImage" ]; then
    echo "[build] téléchargement d'appimagetool"
    curl -L --fail --silent --show-error -o "$BUILD/appimagetool-x86_64.AppImage" "$TOOL_URL"
    chmod +x "$BUILD/appimagetool-x86_64.AppImage"
fi

echo "[build] génération de l'AppImage"
rm -f "$OUT"
APPIMAGE_EXTRACT_AND_RUN=1 ARCH="$ARCH" \
    "$BUILD/appimagetool-x86_64.AppImage" --no-appstream \
    "$BUILD/AppDir" "$OUT" >/tmp/opencode/appimagetool.log 2>&1 || {
        cat /tmp/opencode/appimagetool.log >&2
        echo "ERREUR : appimagetool a échoué." >&2
        exit 1
    }
chmod 0755 "$OUT"
echo "[build] produit : $OUT ($(du -h "$OUT" | cut -f1))"
echo "sha256 : $(sha256sum "$OUT" | cut -d' ' -f1)"
