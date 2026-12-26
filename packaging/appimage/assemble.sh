#!/usr/bin/env bash
# Assemblage de l'AppDir HDMI Cast (exécuté dans le conteneur Debian 13).
# Usage : assemble.sh /src /build
set -euo pipefail

SRC="${1:-/src}"
BUILD="${2:-/build}"
APP="$BUILD/AppDir"
MULTI="$APP/usr/lib/x86_64-linux-gnu"
PYVER="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"

echo "[assemble] Python $PYVER, construction de $APP"
rm -rf "$APP"
mkdir -p "$APP/usr/bin" "$MULTI" "$APP/usr/lib"

# ================================================================ 1. application
echo "[assemble] application HDMI Cast"
mkdir -p "$APP/usr/lib/hdmi-cast"
cp -a "$SRC/hdmi-cast" "$APP/usr/lib/hdmi-cast/hdmi-cast"
cp -a "$SRC/hdmicast" "$APP/usr/lib/hdmi-cast/hdmicast"
chmod 0755 "$APP/usr/lib/hdmi-cast/hdmi-cast"
find "$APP/usr/lib/hdmi-cast" -name '__pycache__' -type d -prune -exec rm -rf {} +
python3 -m compileall -q "$APP/usr/lib/hdmi-cast" >/dev/null

# ================================================================ 2. Python embarqué
echo "[assemble] Python et PyGObject"
cp -L "/usr/bin/python$PYVER" "$APP/usr/bin/python$PYVER"
ln -sf "python$PYVER" "$APP/usr/bin/python3"
cp -a "/usr/lib/python$PYVER" "$APP/usr/lib/"
# allègement de la bibliothèque standard (inutile pour une application GTK)
rm -rf "$APP/usr/lib/python$PYVER"/{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3,pydoc_data} \
       "$APP/usr/lib/python$PYVER"/turtle.py \
       "$APP/usr/lib/python$PYVER"/site-packages
find "$APP/usr/lib/python$PYVER" -name '__pycache__' -type d -prune -exec rm -rf {} +
mkdir -p "$APP/usr/lib/python3"
cp -a /usr/lib/python3/dist-packages "$APP/usr/lib/python3/dist-packages"
find "$APP/usr/lib/python3/dist-packages" -name '__pycache__' -type d -prune -exec rm -rf {} +

# ================================================================ 3. outils
echo "[assemble] pactl, gst-inspect, gst-launch"
cp -L /usr/bin/pactl "$APP/usr/bin/pactl"
cp -L /usr/bin/gst-inspect-1.0 "$APP/usr/bin/gst-inspect-1.0"
cp -L /usr/bin/gst-launch-1.0 "$APP/usr/bin/gst-launch-1.0"

# ================================================================ 4. GStreamer (plugins utiles uniquement)
echo "[assemble] plugins GStreamer"
GST_DST="$MULTI/gstreamer-1.0"
mkdir -p "$GST_DST" "$MULTI/gstreamer1.0/gstreamer-1.0"
GST_PLUGINS=(
    libgstcoreelements.so
    libgstvideo4linux2.so
    libgstjpeg.so
    libgstpulseaudio.so
    libgstaudiotestsrc.so
    libgstvideotestsrc.so
    libgstvideoconvertscale.so
    libgstaudioconvert.so
    libgstaudioresample.so
    libgstvolume.so
    libgstlevel.so
    libgstpango.so
    libgstgtk4.so
    libgstmatroska.so
    libgstvorbis.so
)
for p in "${GST_PLUGINS[@]}"; do
    if [ ! -f "/usr/lib/x86_64-linux-gnu/gstreamer-1.0/$p" ]; then
        echo "ERREUR : plugin GStreamer manquant : $p" >&2
        exit 1
    fi
    cp -L "/usr/lib/x86_64-linux-gnu/gstreamer-1.0/$p" "$GST_DST/$p"
done
cp -L /usr/lib/x86_64-linux-gnu/gstreamer1.0/gstreamer-1.0/gst-plugin-scanner \
      "$MULTI/gstreamer1.0/gstreamer-1.0/gst-plugin-scanner"

# ================================================================ 5. typelibs GObject Introspection
echo "[assemble] typelibs GI"
mkdir -p "$MULTI/girepository-1.0"
cp -a /usr/lib/x86_64-linux-gnu/girepository-1.0/. "$MULTI/girepository-1.0/"

# ================================================================ 6. gdk-pixbuf (chargeur SVG)
echo "[assemble] gdk-pixbuf"
PIX_DST="$MULTI/gdk-pixbuf-2.0/2.10.0/loaders"
mkdir -p "$PIX_DST" "$MULTI/gdk-pixbuf-2.0"
cp -L /usr/lib/x86_64-linux-gnu/gdk-pixbuf-2.0/2.10.0/loaders/libpixbufloader_svg.so "$PIX_DST/"
cp -L /usr/lib/x86_64-linux-gnu/gdk-pixbuf-2.0/gdk-pixbuf-query-loaders \
      "$MULTI/gdk-pixbuf-2.0/gdk-pixbuf-query-loaders"
# cache généré avec des chemins symboliques, réécrit par AppRun (@APPDIR@)
LD_LIBRARY_PATH="$MULTI" /usr/lib/x86_64-linux-gnu/gdk-pixbuf-2.0/gdk-pixbuf-query-loaders \
    "$PIX_DST/libpixbufloader_svg.so" 2>/dev/null \
    | sed "s|$APP/|@APPDIR@/|g" > "$MULTI/gdk-pixbuf-2.0/loaders.cache.template"

# ================================================================ 7. données de support
echo "[assemble] schémas GSettings, icônes, mime, xkb"
mkdir -p "$APP/usr/share/glib-2.0/schemas" "$APP/usr/share/icons" "$APP/usr/share"
cp -a /usr/share/glib-2.0/schemas/*.xml "$APP/usr/share/glib-2.0/schemas/" 2>/dev/null || true
cp -a /usr/share/glib-2.0/schemas/*.override "$APP/usr/share/glib-2.0/schemas/" 2>/dev/null || true
glib-compile-schemas "$APP/usr/share/glib-2.0/schemas"

cp -a /usr/share/icons/Adwaita "$APP/usr/share/icons/"
cp -a /usr/share/icons/hicolor "$APP/usr/share/icons/"
mkdir -p "$APP/usr/share/icons/hicolor/256x256/apps" \
         "$APP/usr/share/icons/hicolor/128x128/apps" \
         "$APP/usr/share/icons/hicolor/scalable/apps"
cp "$SRC/packaging/appimage/fr.seasay.hdmicast.png" \
   "$APP/usr/share/icons/hicolor/256x256/apps/fr.seasay.hdmicast.png"
cp "$SRC/packaging/appimage/fr.seasay.hdmicast-128.png" \
   "$APP/usr/share/icons/hicolor/128x128/apps/fr.seasay.hdmicast.png"
cp "$SRC/hdmicast.svg" "$APP/usr/share/icons/hicolor/scalable/apps/fr.seasay.hdmicast.svg"

cp -a /usr/share/mime "$APP/usr/share/"
mkdir -p "$APP/usr/share/X11"
cp -a /usr/share/X11/xkb "$APP/usr/share/X11/"

# ================================================================ 8. fermeture des dépendances ELF
echo "[assemble] résolution des bibliothèques (ldd)"
QUEUE="$BUILD/ldd-queue.txt"
SEEN="$BUILD/ldd-seen.txt"
: > "$QUEUE"
: > "$SEEN"

seed() {
    local f="$1"
    [ -f "$f" ] && printf '%s\n' "$f" >> "$QUEUE"
}
seed_tree() {
    local d="$1"
    [ -d "$d" ] || return 0
    find "$d" -type f \( -name '*.so' -o -name '*.so.*' -o -perm -u+x \) -print0 \
        | while IFS= read -r -d '' f; do
            if head -c 4 "$f" 2>/dev/null | grep -q $'\x7fELF'; then
                printf '%s\n' "$f" >> "$QUEUE"
            fi
        done
}

# binaires et modules natifs déjà copiés dans l'AppDir
for f in "$APP"/usr/bin/*; do
    [ -f "$f" ] && [ ! -L "$f" ] && seed "$f"
done
seed_tree "$GST_DST"
seed_tree "$MULTI/gstreamer1.0"
seed_tree "$MULTI/girepository-1.0"
seed_tree "$PIX_DST"
seed "$MULTI/gdk-pixbuf-2.0/gdk-pixbuf-query-loaders"
seed_tree "$APP/usr/lib/python$PYVER/lib-dynload"
seed_tree "$APP/usr/lib/python3/dist-packages"
# bibliothèques chargées dynamiquement par GObject Introspection / GStreamer
for f in /usr/lib/x86_64-linux-gnu/libgirepository-1.0.so.1 \
         /usr/lib/x86_64-linux-gnu/libgtk-4.so.1 \
         /usr/lib/x86_64-linux-gnu/libgdk_pixbuf-2.0.so.0 \
         /usr/lib/x86_64-linux-gnu/libgst*.so.0; do
    seed "$f"
done

is_excluded() {
    case "$1" in
        # glibc et composants fournis par le système (jamais embarqués)
        libc.so.*|libm.so.*|libmvec.so.*|libpthread.so.*|libdl.so.*|librt.so.*|libresolv.so.*)
            return 0 ;;
        libutil.so.*|libanl.so.*|libBrokenLocale.so.*|libthread_db.so.*|libnss_*.so.*)
            return 0 ;;
        ld-linux*.so.*|libSegFault.so|libpcprofile.so|libc_malloc_debug.so.*|libc_memusage.so)
            return 0 ;;
        # pilotes graphiques, GL/EGL/Vulkan : ceux de la machine hôte
        libGL.so.*|libGLX*.so.*|libGLdispatch.so.*|libOpenGL.so.*|libEGL*.so.*|libGLESv2.so.*)
            return 0 ;;
        libGLESv1_CM.so.*|libGLU.so.*|libglapi.so.*|libdrm.so.*|libgbm.so.*|libvulkan.so.*)
            return 0 ;;
        libLLVM*.so.*|libnvidia*.so.*|libcuda.so.*)
            return 0 ;;
        # fontconfig/freetype : versions et configuration des polices de la machine hôte
        libfontconfig.so.*|libfreetype.so.*)
            return 0 ;;
        # Wayland : le client système doit être partagé avec Mesa/EGL (un client
        # embarqué plus ancien fait échouer la création du display EGL et force
        # le renderer cairo, beaucoup plus lent).
        libwayland-client.so.*|libwayland-egl.so.*|libwayland-server.so.*|libwayland-cursor.so.*)
            return 0 ;;
        # bibliothèques de base toujours fournies par le système (les drivers
        # graphiques de l'hôte peuvent exiger des symboles plus récents)
        libstdc++.so.*|libgcc_s.so.*)
            return 0 ;;
    esac
    return 1
}

while [ -s "$QUEUE" ]; do
    BATCH="$BUILD/ldd-batch.txt"
    mv "$QUEUE" "$BATCH"
    : > "$QUEUE"
    while IFS= read -r elf; do
        [ -f "$elf" ] || continue
        real="$(readlink -f "$elf" 2>/dev/null || echo "$elf")"
        if grep -Fxq "$real" "$SEEN" 2>/dev/null; then
            continue
        fi
        printf '%s\n' "$real" >> "$SEEN"
        deps="$(ldd "$elf" 2>/dev/null | awk '/=> \// {print $3} /^[[:space:]]*\// {print $1}' | sort -u || true)"
        while IFS= read -r lib; do
            [ -n "$lib" ] || continue
            base="$(basename "$lib")"
            case "$base" in
                # Le client Wayland du système doit être partagé avec Mesa/EGL : un
                # client embarqué plus ancien fait échouer la création du display
                # EGL et force le renderer cairo (lent). On garde néanmoins une
                # copie de secours, utilisée par AppRun seulement si le système
                # n'en fournit aucune (GTK 4 la référence directement).
                libwayland-client.so.*|libwayland-egl.so.*|libwayland-cursor.so.*)
                    mkdir -p "$APP/usr/lib/wayland"
                    if [ ! -e "$APP/usr/lib/wayland/$base" ]; then
                        cp -L "$lib" "$APP/usr/lib/wayland/$base"
                        chmod 0644 "$APP/usr/lib/wayland/$base"
                    fi
                    continue ;;
            esac
            if is_excluded "$base"; then
                continue
            fi
            if [ ! -e "$MULTI/$base" ]; then
                cp -L "$lib" "$MULTI/$base"
                chmod 0644 "$MULTI/$base"
            fi
            printf '%s\n' "$lib" >> "$QUEUE"
        done <<< "$deps"
    done < "$BATCH"
    rm -f "$BATCH"
done

# ================================================================ 9. AppDir : racine, lanceur, icône
echo "[assemble] AppRun, .desktop, icônes"
cp "$SRC/packaging/appimage/AppRun" "$APP/AppRun"
chmod 0755 "$APP/AppRun"
cp "$SRC/packaging/appimage/fr.seasay.hdmicast.desktop" "$APP/fr.seasay.hdmicast.desktop"
chmod 0644 "$APP/fr.seasay.hdmicast.desktop"
cp "$SRC/packaging/appimage/fr.seasay.hdmicast.png" "$APP/fr.seasay.hdmicast.png"
cp "$SRC/hdmicast.svg" "$APP/fr.seasay.hdmicast.svg"

# ================================================================ 10. contrôles
echo "[assemble] contrôles"
for f in "$MULTI"/libc.so.* "$MULTI"/ld-linux* "$MULTI"/libGL.so.* "$MULTI"/libEGL.so.*; do
    if [ -e "$f" ]; then
        echo "ERREUR : bibliothèque système embarquée par erreur : $f" >&2
        exit 1
    fi
done
MISSING=0
while IFS= read -r -d '' f; do
    if head -c 4 "$f" 2>/dev/null | grep -q $'\x7fELF'; then
        if LD_LIBRARY_PATH="$MULTI:$APP/usr/lib/wayland" ldd "$f" 2>/dev/null | grep -q 'not found'; then
            echo "  dépendance introuvable pour $f :" >&2
            LD_LIBRARY_PATH="$MULTI:$APP/usr/lib/wayland" ldd "$f" 2>/dev/null | grep 'not found' >&2 || true
            MISSING=1
        fi
    fi
done < <(find "$APP/usr/lib" "$APP/usr/bin" -type f -print0)

echo "[assemble] contenu : $(find "$APP" -type f | wc -l) fichiers, $(du -sh "$APP" | cut -f1)"
if [ "$MISSING" -ne 0 ]; then
    echo "ERREUR : des dépendances manquent (voir ci-dessus)." >&2
    exit 1
fi
echo "[assemble] terminé : $APP"
