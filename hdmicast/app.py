"""Point d'entrée de HDMI Cast : options de ligne de commande et application GTK."""
from __future__ import annotations

import argparse
import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")

from gi.repository import Gdk, GLib, Gio, Gtk  # noqa: E402

from . import APP_ID, APP_NAME, __version__  # noqa: E402
from .config import load_config  # noqa: E402

TABS = ("source", "cadrage", "audio", "diagnostic")


from .i18n import resolve_language, set_language, tr  # noqa: E402


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hdmi-cast",
        description=tr("HDMI Cast — diffusez une clé HDMI (Firestick) branchée sur un dongle de capture USB, "
                       "avec cadrage, son et plein écran sur l'écran HDMI."),
    )
    p.add_argument("--version", action="version", version=f"HDMI Cast {__version__}")
    p.add_argument("--demo", action="store_true", help=tr("démarrer sur la source de démonstration (mire + tonalité)"))
    p.add_argument("--device", metavar=tr("CHEMIN|CLÉ"), help=tr("choisir le dongle de capture (ex. /dev/video0 ou clé USB)"))
    p.add_argument("--fullscreen", action="store_true", help=tr("ouvrir la fenêtre principale en plein écran"))
    p.add_argument("--projector", action="store_true", help=tr("ouvrir directement l'écran de diffusion plein écran"))
    p.add_argument("--autostart", action="store_true", help=tr("démarrer le flux dès l'ouverture"))
    p.add_argument("--tab", metavar=tr("ONGLET"), help=tr("onglet initial : source, cadrage, audio, diagnostic ou 0-3"))
    p.add_argument("--config", metavar=tr("FICHIER"), help=tr("utiliser un fichier de configuration alternatif"))
    p.add_argument("--diagnose", action="store_true", help=tr("afficher le diagnostic complet en texte et quitter"))
    p.add_argument("--list-devices", action="store_true", help=tr("lister les dongles de capture détectés et quitter"))
    p.add_argument("--snapshot", metavar=tr("CHEMIN"),
                   help=tr("capture PNG : un fichier .png (fenêtre) ou un dossier (série QA complète) puis quitter"))
    return p


def _parse_tab(value: str | None) -> int | None:
    if value is None:
        return None
    v = str(value).strip().lower()
    aliases = {"diag": "diagnostic", "0": "source", "1": "cadrage", "2": "audio", "3": "diagnostic"}
    v = aliases.get(v, v)
    return TABS.index(v) if v in TABS else 0


def _print_devices() -> int:
    from .audio import guess_capture_source, list_sinks, list_sources
    from .devices import choose_optimal_mode, scan_devices

    devs = scan_devices()
    if not devs:
        print(tr("Aucun dongle de capture V4L2 détecté."))
        print(tr("Branchez le dongle (HDMI → USB) puis relancez, ou utilisez --demo pour la mire de démonstration."))
        return 0
    sources = list_sources(include_monitors=False)
    for d in devs:
        print(tr("{} : {} — USB {} ({})").format(d.path, d.display_name, d.usb_label, d.speed_label))
        print(tr("  identité : {}").format(d.key))
        for f in d.supported_formats():
            print(tr("  format {} ({}) : {}").format(f.fourcc, f.label, f.summary()))
        best = choose_optimal_mode(d)
        if best:
            print(tr("  mode optimal : {} — {}").format(best.label, best.reason))
        guess = guess_capture_source(d, sources)
        if guess:
            print(tr("  source audio probable : {} ({})").format(guess.name, guess.description))
    return 0


def _install_css() -> None:
    provider = Gtk.CssProvider()
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "style.css")
    try:
        with open(path, "rb") as fh:
            data = fh.read()
        provider.load_from_data(data)
    except Exception as exc:  # pragma: no cover
        print(f"HDMI Cast : CSS non chargé ({exc})", file=sys.stderr)
        return
    display = Gdk.Display.get_default()
    if display is not None:
        Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def _schedule_qa(win, app, snapshot: str, want_projector: bool, demo: bool) -> None:
    """Série de captures automatiques pour la vérification visuelle."""
    from .mainwindow import capture_widget_png

    def quit_later(ms: int = 250) -> None:
        GLib.timeout_add(ms, lambda: (app.quit(), False)[1])

    def after(ms: int, fn):
        GLib.timeout_add(ms, lambda: (fn(), False)[1])

    if snapshot.lower().endswith(".png"):
        def done(ok: bool):
            print(("Capture enregistrée : " if ok else "ÉCHEC de la capture : ") + snapshot)
            quit_later()
        after(2400, lambda: win.snapshot_async(
            snapshot,
            widget=(win._projector.video if (want_projector and win._projector is not None) else None),
            quiet=True, on_done=done))
        return

    outdir = snapshot
    os.makedirs(outdir, exist_ok=True)
    win._qa_busy = True
    if not win._user_playing:
        win.start_stream()

    def shot(name: str, then, widget=None) -> None:
        path = os.path.join(outdir, name)

        def done(ok: bool):
            print(("Capture : " if ok else "ÉCHEC capture : ") + path)
            after(140, then)

        win.snapshot_async(path, widget=widget, quiet=True, on_done=done)

    def step_source():
        win.stack.set_visible_child_name("source")
        after(450, lambda: shot("01-source.png", step_cadrage))

    def step_cadrage():
        win.stack.set_visible_child_name("cadrage")
        win.btn_tool_move.set_active(True)
        after(500, lambda: shot("02-cadrage.png", step_crop)) 

    def step_crop():
        from .framing import ASPECT_PRESETS
        idx = [p[0] for p in ASPECT_PRESETS].index("4:3")
        win.dd_aspect.set_selected(idx)
        win._on_apply_aspect()
        win.btn_tool_crop.set_active(True)
        after(450, lambda: shot("02b-cadrage-recadrage.png", step_audio))

    def step_audio():
        from .framing import Framing
        win.btn_tool_move.set_active(True)
        win.framing_state.set(Framing())
        win.stack.set_visible_child_name("audio")
        after(950, lambda: shot("03-audio.png", step_diag))

    def step_diag():
        win.stack.set_visible_child_name("diagnostic")
        after(550, lambda: shot("04-diagnostic.png", step_projector))

    def step_projector():
        win.stack.set_visible_child_name("source")
        win.open_projector()
        after(1500, lambda: shot("05-projecteur.png", finish, widget=(win._projector.video if win._projector else None)))

    def finish():
        win.toggle_projector()
        win._qa_busy = False
        after(500, lambda: quit_later(200))

    after(2400, step_source)


class HDMICastApplication(Gtk.Application):
    def __init__(self, options):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.options = options
        self.win = None

    def do_activate(self) -> None:
        if self.win is None:
            from .mainwindow import MainWindow

            _install_css()
            win = MainWindow(self, self.options, os.path.dirname(os.path.abspath(__file__)))
            self.win = win
            win.present()
            if getattr(self.options, "fullscreen", False):
                win.fullscreen()
            if getattr(self.options, "projector", False):
                GLib.timeout_add(700, lambda: (win.open_projector(), False)[1])
            elif getattr(self.options, "autostart", False):
                GLib.timeout_add(500, lambda: (win.start_stream(), False)[1])
            snap = getattr(self.options, "snapshot", None)
            if snap:
                _schedule_qa(win, self, snap, bool(getattr(self.options, "projector", False)),
                             bool(getattr(self.options, "demo", False)))
        else:
            self.win.present()


def main(argv: list[str] | None = None) -> int:
    # langue : celle de la configuration si précisée, sinon langue du système
    try:
        from .config import load_config
        cfg_path = None
        if argv:
            for i, a in enumerate(argv):
                if a == "--config" and i + 1 < len(argv):
                    cfg_path = argv[i + 1]
                    break
        set_language(resolve_language(load_config(cfg_path).get("language")))
    except Exception:
        set_language(resolve_language("auto"))
    args = _build_parser().parse_args(argv)
    args.tab = _parse_tab(args.tab)

    if args.list_devices:
        return _print_devices()
    if args.diagnose:
        from .diagnose import text_report
        print(text_report())
        return 0

    app = HDMICastApplication(args)
    try:
        return int(app.run([sys.argv[0]]))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
