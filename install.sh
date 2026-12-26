#!/usr/bin/env bash
# HDMI Cast — installation locale (menu GNOME, icône, autostart éventuel).
# Aucun droit root n'est requis : tout va dans ~/.local et ~/.config.
set -euo pipefail

APP_ID="fr.seasay.hdmicast"
APP_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
BIN="${APP_DIR}/hdmi-cast"
ICON_SRC="${APP_DIR}/hdmicast.svg"
DESKTOP_SRC="${APP_DIR}/fr.seasay.hdmicast.desktop"

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
APPS_DIR="${DATA_HOME}/applications"
ICONS_DIR="${DATA_HOME}/icons/hicolor/scalable/apps"
DESKTOP_DST="${APPS_DIR}/${APP_ID}.desktop"
AUTOSTART_DST="${CONFIG_HOME}/autostart/${APP_ID}.desktop"
ICON_DST="${ICONS_DIR}/${APP_ID}.svg"

AUTOSTART=0
UNINSTALL=0
for arg in "$@"; do
    case "$arg" in
        --autostart) AUTOSTART=1 ;;
        --uninstall) UNINSTALL=1 ;;
        -h|--help)
            cat <<EOF
Usage : ./install.sh [--autostart | --uninstall]

  (sans option)  installe le lanceur « HDMI Cast » dans le menu GNOME et l'icône
  --autostart    ajoute aussi HDMI Cast au démarrage de session (--autostart)
  --uninstall    retire le lanceur, l'icône et l'entrée de démarrage
EOF
            exit 0 ;;
        *) echo "Option inconnue : $arg (voir --help)" >&2; exit 2 ;;
    esac
done

refresh_caches() {
    if command -v update-desktop-database >/dev/null 2>&1 && [ -d "${APPS_DIR}" ]; then
        update-desktop-database "${APPS_DIR}" >/dev/null 2>&1 || true
    fi
    if command -v gtk-update-icon-cache >/dev/null 2>&1 && [ -d "${DATA_HOME}/icons/hicolor" ]; then
        gtk-update-icon-cache -q -t -f "${DATA_HOME}/icons/hicolor" >/dev/null 2>&1 || true
    fi
}

if [ "${UNINSTALL}" -eq 1 ]; then
    for f in "${DESKTOP_DST}" "${AUTOSTART_DST}" "${ICON_DST}"; do
        if [ -e "$f" ]; then
            rm -f "$f"
            echo "Supprimé : $f"
        fi
    done
    refresh_caches
    echo "HDMI Cast désinstallé (les fichiers du projet et la configuration ~/.config/hdmicast restent en place)."
    exit 0
fi

# ---------------------------------------------------------------- vérification
MISSING=0
check_cmd() {
    if ! command -v "$1" >/dev/null 2>&1; then
        echo "  ✗ $1 introuvable ($2)" >&2
        MISSING=1
    else
        echo "  ✓ $1"
    fi
}
check_py() {
    if /usr/bin/python3 - "$@" <<'EOF' 2>/dev/null
import sys, gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gst", "1.0")
from gi.repository import Gtk, Gst
Gst.init(None)
names = ["v4l2src", "videoconvert", "videotestsrc", "textoverlay", "jpegdec", "pulsesrc", "pulsesink",
         "audiotestsrc", "volume", "level", "identity", "queue", "audioconvert", "audioresample", "gtk4paintablesink"]
missing = [n for n in names if Gst.ElementFactory.find(n) is None]
if missing:
    print("Éléments GStreamer manquants : " + ", ".join(missing), file=sys.stderr)
    sys.exit(1)
EOF
    then
        echo "  ✓ /usr/bin/python3 + GTK 4 + GStreamer (15 éléments requis)"
    else
        echo "  ✗ /usr/bin/python3 : PyGObject, GTK 4 ou éléments GStreamer manquants" >&2
        MISSING=1
    fi
}

echo "Vérification des dépendances :"
check_py
check_cmd pactl "paquet pulseaudio-utils"
if [ ! -x "${BIN}" ]; then
    echo "  ✗ lanceur introuvable : ${BIN}" >&2
    MISSING=1
fi

if [ "${MISSING}" -ne 0 ]; then
    cat >&2 <<'EOF'

Dépendances manquantes. Sur Fedora :
  sudo dnf install python3-gobject-base gtk4 gstreamer1 gstreamer1-plugins-base \
      gstreamer1-plugins-good gstreamer1-plugin-gtk4 pulseaudio-utils
Relancez ensuite ./install.sh.
EOF
    exit 1
fi

# ---------------------------------------------------------------- installation
mkdir -p "${APPS_DIR}" "${ICONS_DIR}" "${CONFIG_HOME}/autostart"
chmod +x "${BIN}"

install -m 0644 "${ICON_SRC}" "${ICON_DST}"
echo "Icône installée : ${ICON_DST}"

# chemin absolu du projet substitué dans le modèle .desktop
sed "s|__APP_DIR__|${APP_DIR}|g" "${DESKTOP_SRC}" > "${DESKTOP_DST}.tmp"
chmod 0644 "${DESKTOP_DST}.tmp"
mv -f "${DESKTOP_DST}.tmp" "${DESKTOP_DST}"
echo "Lanceur installé : ${DESKTOP_DST}"

if command -v desktop-file-validate >/dev/null 2>&1; then
    if desktop-file-validate "${DESKTOP_DST}"; then
        echo "  ✓ desktop-file-validate : OK"
    else
        echo "  ⚠ desktop-file-validate a signalé des remarques (voir ci-dessus)" >&2
    fi
else
    echo "  (desktop-file-validate absent : validation ignorée)"
fi

if [ "${AUTOSTART}" -eq 1 ]; then
    cat > "${AUTOSTART_DST}" <<EOF
[Desktop Entry]
Type=Application
Name=HDMI Cast (démarrage)
Comment=Lance HDMI Cast au démarrage de la session
Exec=${BIN} --autostart
Icon=fr.seasay.hdmicast
Terminal=false
X-GNOME-Autostart-enabled=true
EOF
    echo "Démarrage automatique : ${AUTOSTART_DST}"
fi

refresh_caches
echo
echo "Installation terminée. Lancez « HDMI Cast » depuis les Activités, ou : ${BIN}"
