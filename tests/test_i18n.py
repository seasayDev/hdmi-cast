"""Tests du module bilingue (tr, préfixes/fragments/suffixes, bascule en direct)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hdmicast.i18n import (  # noqa: E402
    get_language,
    resolve_language,
    set_language,
    system_language,
    tr,
)


class TestTr(unittest.TestCase):
    def setUp(self):
        set_language("fr")

    def tearDown(self):
        set_language("fr")

    def test_fr_ne_traduit_pas(self):
        set_language("fr")
        for text in ("Démarrer", "Mode optimal", "meilleur mode annoncé par le périphérique"):
            self.assertEqual(tr(text), text)

    def test_exact_en_puis_retour(self):
        set_language("en")
        self.assertEqual(tr("Démarrer"), "Start")
        self.assertEqual(tr("● Enregistrer"), "● Record")
        set_language("fr")
        self.assertEqual(tr("Start"), "Démarrer")
        self.assertEqual(tr("● Record"), "● Enregistrer")

    def test_inconnu_inchange(self):
        set_language("en")
        self.assertEqual(tr("ZZZ texte absent du dictionnaire"), "ZZZ texte absent du dictionnaire")

    def test_prefixe(self):
        set_language("en")
        self.assertEqual(tr("Mode optimal : MJPEG 1920×1080"), "Optimal mode: MJPEG 1920×1080")
        self.assertEqual(tr("Capture enregistrée : /tmp/a.png"), "Screenshot saved: /tmp/a.png")

    def test_suffixe(self):
        set_language("en")
        self.assertEqual(tr("2 périphérique(s) de capture détecté(s)."), "2 capture device(s) detected.")

    def test_fragment_unites(self):
        set_language("en")
        self.assertIn("MB", tr("Enregistrement terminé : /x.mkv (12.3 Mo)."))
        self.assertIn("fps", tr("Mire de démonstration · 1280×720 · 30 i/s"))

    def test_sous_chaine_mode(self):
        set_language("en")
        out = tr("Mode optimal : MJPEG 1920×1080 — dongle USB 2.0 : MJPEG recommandé pour la Full HD (le flux brut saturerait le bus)")
        self.assertIn("USB 2.0 dongle: MJPEG recommended for Full HD", out)
        # et le retour en français
        set_language("fr")
        back = tr(out)
        self.assertIn("dongle USB 2.0 : MJPEG recommandé pour la Full HD", back)

    def test_gabarit(self):
        set_language("en")
        self.assertEqual(tr("  identité : {}").format("usb:1234"), "  identity: usb:1234")

    def test_vide(self):
        set_language("en")
        self.assertEqual(tr(""), "")


class TestResolution(unittest.TestCase):
    def test_reglages(self):
        self.assertEqual(resolve_language("fr"), "fr")
        self.assertEqual(resolve_language("EN"), "en")
        self.assertIn(resolve_language(None), ("fr", "en"))  # auto : dépend du système, ne lève pas

    def test_auto_suit_le_systeme(self):
        # LANG imposé : fr_* → fr, sinon en
        old = os.environ.get("LANG")
        try:
            os.environ["LANG"] = "fr_FR.UTF-8"
            set_language(resolve_language("auto"))
            self.assertEqual(get_language(), "fr")
            os.environ["LANG"] = "en_CA.UTF-8"
            set_language(resolve_language("auto"))
            self.assertEqual(get_language(), "en")
            os.environ["LANG"] = "fr_CA.UTF-8"
            self.assertEqual(system_language(), "fr")
        finally:
            if old is None:
                os.environ.pop("LANG", None)
            else:
                os.environ["LANG"] = old
            set_language("fr")


if __name__ == "__main__":
    unittest.main()
