"""Inhibition de la mise en veille / du verrouillage d'écran pendant la lecture.

Sans cela, GNOME verrouille la session après la période d'inactivité alors que
l'utilisateur regarde un flux plein écran sans toucher au clavier ni à la souris.

Deux API successives :
  1. ``org.freedesktop.ScreenSaver`` (standard freedesktop : KDE, XFCE…) ;
  2. ``org.gnome.SessionManager`` (GNOME, qui n'expose plus ``Inhibit`` côté
     freedesktop — il ne reste que ``Lock``/``SimulateUserActivity``).

L'inhibiteur est lié à la connexion D-Bus du processus appelant : si HDMI Cast
se ferme ou se plante, la session le libère automatiquement — pas de fuite.
"""
from __future__ import annotations

from gi.repository import Gio, GLib

# org.gnome.SessionManager : 8 = inhiber l'inactivité (mise en veille + verrouillage)
_FLAG_IDLE = 8

_APP_ID = "fr.seasay.hdmicast"


class IdleInhibitor:
    """Empêche la mise en veille de la session tant que la lecture est active."""

    def __init__(self, app_id: str = _APP_ID):
        self._app_id = app_id
        self._cookie = None
        self._via_session_manager = False

    @property
    def active(self) -> bool:
        return self._cookie is not None

    # ------------------------------------------------------------------ D-Bus
    @staticmethod
    def _call(dest: str, path: str, iface: str, method: str, params, reply: str):
        """Appel D-Bus synchrone sur le bus session ; lève une exception si absent."""
        proxy = Gio.DBusProxy.new_for_bus_sync(
            Gio.BusType.SESSION,
            Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES | Gio.DBusProxyFlags.DO_NOT_CONNECT_SIGNALS,
            None, dest, path, iface, None,
        )
        result = proxy.call_sync(method, params, Gio.DBusCallFlags.NONE, -1, None)
        return result.unpack()[0] if reply == "u" else None

    def activate(self, reason: str = "Lecture du flux HDMI en direct") -> bool:
        """Active l'inhibition ; sans effet si déjà active ou si le bus refuse."""
        if self._cookie is not None:
            return True
        # 1) API freedesktop standard (chemin historique, puis chemin « officiel »)
        for path in ("/ScreenSaver", "/org/freedesktop/ScreenSaver"):
            try:
                self._cookie = self._call(
                    "org.freedesktop.ScreenSaver", path, "org.freedesktop.ScreenSaver",
                    "Inhibit", GLib.Variant("(ss)", (self._app_id, reason)), "u")
                if self._cookie is not None:
                    self._via_session_manager = False
                    return True
            except Exception:
                continue
        # 2) GNOME : SessionManager (l'inactivité seule — pas la suspension manuelle)
        try:
            self._cookie = self._call(
                "org.gnome.SessionManager", "/org/gnome/SessionManager", "org.gnome.SessionManager",
                "Inhibit", GLib.Variant("(susu)", (self._app_id, 0, reason, _FLAG_IDLE)), "u")
            self._via_session_manager = True
            return self._cookie is not None
        except Exception:
            return False

    def deactivate(self) -> None:
        """Libère l'inhibition ; sans effet si inactive."""
        if self._cookie is None:
            return
        cookie, self._cookie = self._cookie, None
        try:
            if self._via_session_manager:
                self._call(
                    "org.gnome.SessionManager", "/org/gnome/SessionManager", "org.gnome.SessionManager",
                    "Uninhibit", GLib.Variant("(u)", (cookie,)), None)
            else:
                for path in ("/ScreenSaver", "/org/freedesktop/ScreenSaver"):
                    try:
                        self._call(
                            "org.freedesktop.ScreenSaver", path, "org.freedesktop.ScreenSaver",
                            "UnInhibit", GLib.Variant("(u)", (cookie,)), None)
                        break
                    except Exception:
                        continue
        except Exception:
            # connexion fermée ou cookie déjà libéré (fin de process) : rien à faire
            pass


__all__ = ["IdleInhibitor"]
