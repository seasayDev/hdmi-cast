"""Tests des conseils de diagnostic, du rapport texte et des aides d'interface (sans affichage)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hdmicast.devices import Fps, FormatCaps, SizeCaps, VideoDevice  # noqa: E402
from hdmicast.diagnose import audio_advice, device_advice, text_report  # noqa: E402


def dev(speed, *formats) -> VideoDevice:
    return VideoDevice(path="/dev/video0", name="Dongle", index=0,
                       usb_vendor="534d", usb_product="2109", usb_speed_mbps=speed,
                       formats=list(formats))


def fmt(fourcc, w=1920, h=1080, fps=30, compressed=False):
    return FormatCaps(fourcc, fourcc, "", True, compressed,
                      [SizeCaps(w, h, [Fps(1, fps)])])


def mode(fourcc="MJPG", w=1920, h=1080, fps=30):
    return {"fourcc": fourcc, "width": w, "height": h, "fps_num": 1, "fps_den": fps}


def levels(tips):
    return [lvl for lvl, _ in tips]


def texts(tips):
    return " ".join(t for _, t in tips)


class TestConseilsVideo(unittest.TestCase):
    def test_demo(self):
        tips = device_advice(None, None, demo=True)
        self.assertEqual(levels(tips), ["info", "info"])
        self.assertIn("démonstration", texts(tips).lower())

    def test_sans_peripherique(self):
        tips = device_advice(None, None, demo=False)
        self.assertIn("warn", levels(tips))
        self.assertIn("Aucun dongle", texts(tips))

    def test_usb2_mjpeg_1080p60(self):
        d = dev(480.0, fmt("MJPG", 1920, 1080, 60, True))
        tips = device_advice(d, mode("MJPG", 1920, 1080, 60))
        self.assertIn("good", levels(tips))
        self.assertIn("MJPEG est le bon choix", texts(tips))
        self.assertIn("1080p60", texts(tips))
        self.assertIn("HDCP", texts(tips))

    def test_usb2_brut_avertissement(self):
        d = dev(480.0, fmt("YUYV", 1920, 1080, 30, False))
        tips = device_advice(d, mode("YUYV", 1920, 1080, 30))
        self.assertIn("warn", levels(tips))
        self.assertIn("sature", texts(tips))
        self.assertIn("Mode optimal", texts(tips))

    def test_usb2_mjpeg_720p(self):
        d = dev(480.0, fmt("MJPG", 1280, 720, 30, True))
        tips = device_advice(d, mode("MJPG", 1280, 720, 30))
        self.assertIn("720p est le maximum", texts(tips))

    def test_usb2_brut_720p_conseil_port(self):
        d = dev(480.0, fmt("YUYV", 1280, 720, 30, False))
        tips = device_advice(d, mode("YUYV", 1280, 720, 30))
        self.assertIn("port arrière", texts(tips))
        self.assertIn("concentrateurs", texts(tips))

    def test_usb3_brut(self):
        d = dev(5000.0, fmt("NV12", 1920, 1080, 60, False))
        tips = device_advice(d, mode("NV12", 1920, 1080, 60))
        self.assertIn("flux brut NV12 privilégié", texts(tips))
        self.assertEqual(levels(tips)[0], "good")

    def test_usb3_mjpeg(self):
        d = dev(10000.0, fmt("MJPG", 1920, 1080, 30, True))
        tips = device_advice(d, mode("MJPG", 1920, 1080, 30))
        self.assertIn("MJPEG retenu", texts(tips))
        self.assertIn("câble USB 3", texts(tips))

    def test_4k_avertissement(self):
        d = dev(5000.0, fmt("NV12", 3840, 2160, 30, False))
        tips = device_advice(d, mode("NV12", 3840, 2160, 30))
        self.assertIn("4K (2160p)", texts(tips))
        self.assertIn("warn", levels(tips))

    def test_debit_inconnu(self):
        d = dev(None, fmt("NV12", 1280, 720, 30, False))
        tips = device_advice(d, mode("NV12", 1280, 720, 30))
        self.assertIn("Débit USB inconnu", texts(tips))

    def test_mode_absent(self):
        d = dev(480.0, fmt("MJPG"))
        tips = device_advice(d, None)
        # ne doit pas lever et donne au moins le conseil HDCP
        self.assertIn("HDCP", texts(tips))


class TestConseilsAudio(unittest.TestCase):
    def test_desactive(self):
        tips = audio_advice(False, False, "usb", "USB Audio", "Sortie", True, 0)
        self.assertEqual(len(tips), 1)
        self.assertIn("Son désactivé", texts(tips))

    def test_demo(self):
        tips = audio_advice(True, True, "", "", "Sortie", True, 0)
        self.assertIn("tonalité 330 Hz", texts(tips))
        self.assertIn("Monitor and Output", texts(tips))

    def test_sans_source(self):
        tips = audio_advice(True, False, "", "", "Sortie", True, 0)
        self.assertIn("Aucune source audio", texts(tips))
        self.assertIn("warn", levels(tips))

    def test_source_usb(self):
        tips = audio_advice(True, False, "alsa_input.usb-X", "USB Video Analog Stereo", "Casque", True, 0)
        self.assertIn("Source USB détectée", texts(tips))
        self.assertIn("Écoute active", texts(tips))
        self.assertIn("Casque", texts(tips))
        self.assertIn("Délai A/V à 0 ms", texts(tips))

    def test_muet(self):
        tips = audio_advice(True, False, "alsa_input.usb-X", "USB", "Casque", False, 0)
        self.assertIn("Mode muet", texts(tips))
        self.assertNotIn("Écoute active", texts(tips))

    def test_delai_positif_et_negatif(self):
        tips = audio_advice(True, False, "alsa_input.usb-X", "USB", "Casque", True, 40)
        self.assertIn("+40 ms", texts(tips))
        self.assertIn("retarde l'audio", texts(tips))
        tips = audio_advice(True, False, "alsa_input.usb-X", "USB", "Casque", True, -20)
        self.assertIn("-20 ms", texts(tips))
        self.assertIn("avance l'audio", texts(tips))

    def test_sortie_par_defaut_sans_nom(self):
        tips = audio_advice(True, True, "", "", "", True, 0)
        self.assertIn("sortie par défaut", texts(tips))


class TestRapportTexte(unittest.TestCase):
    def test_rapport_complet(self):
        rep = text_report()
        for attendu in ("HDMI Cast — diagnostic", "GTK", "GStreamer", "éléments requis",
                        "Périphériques de capture", "Audio (PulseAudio / PipeWire via pactl)",
                        "Configuration actuelle", "pactl"):
            self.assertIn(attendu, rep)
        self.assertNotIn("Manquants", rep)

    def test_complement(self):
        rep = text_report({"Test": "valeur"})
        self.assertIn("Complément", rep)
        self.assertIn("Test : valeur", rep)


class TestAidesUi(unittest.TestCase):
    """Tests unitaires des fonctions pures de l'interface (import sans affichage)."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GSK_RENDERER", "cairo")
        cls._prev = os.environ.get("DISPLAY")

    def test_db_to_fraction(self):
        from hdmicast.ui_widgets import DB_MAX, DB_MIN, db_to_fraction

        self.assertEqual(db_to_fraction(DB_MIN), 0.0)
        self.assertEqual(db_to_fraction(DB_MIN - 10), 0.0)
        self.assertEqual(db_to_fraction(DB_MAX), 1.0)
        self.assertEqual(db_to_fraction(6.0), 1.0)
        self.assertAlmostEqual(db_to_fraction(-30.0), 0.5)
        self.assertTrue(0.0 <= db_to_fraction(-45.5) <= 1.0)

    def test_vu_metre_db_et_bornes(self):
        import gi

        gi.require_version("Gtk", "4.0")
        from hdmicast.ui_widgets import DB_MIN, LevelMeter

        m = LevelMeter(2)
        m.set_level([-27.447, -12.0], [-24.437, -3.0])
        rms, peak = m.levels_db
        self.assertAlmostEqual(rms[0], -27.447, places=3)
        self.assertAlmostEqual(peak[1], -3.0, places=3)
        # les valeurs hors plage sont bornées ; NaN → silence
        m.set_level([5.0, float("nan")], [1.0, -200.0])
        rms, peak = m.levels_db
        self.assertEqual(rms[0], 0.0)
        self.assertEqual(rms[1], DB_MIN)
        self.assertEqual(peak[1], DB_MIN)
        # changement du nombre de canaux
        m.set_level([-10.0, -20.0, -30.0], [-5.0, -15.0, -25.0])
        self.assertEqual(len(m.levels_db[0]), 3)
        # liste vide ignorée, reset
        m.set_level([], [])
        self.assertEqual(len(m.levels_db[0]), 3)
        self.assertEqual(m.levels_db[1][2], -25.0)
        m.reset()
        self.assertEqual(m.levels_db[0], [DB_MIN] * 3)
        m.set_channels(999)
        self.assertEqual(len(m.levels_db[0]), 8)  # borné à 8 canaux
        m.set_channels(0)
        self.assertEqual(len(m.levels_db[0]), 1)

    def test_format_fr_et_db(self):
        import gi

        gi.require_version("Gtk", "4.0")
        from hdmicast.mainwindow import _db_label, _fr

        self.assertEqual(_fr(29.97, 2), "29,97")
        self.assertEqual(_fr(1.5), "1,5")
        self.assertEqual(_db_label(1.0), "+0,0 dB")
        self.assertEqual(_db_label(0.5), "-6,0 dB")
        self.assertEqual(_db_label(0.0), "−∞ dB")
        self.assertEqual(_db_label(0.0001), "−∞ dB")

    def test_parse_tab(self):
        import gi

        gi.require_version("Gtk", "4.0")
        from hdmicast.app import _parse_tab

        self.assertIsNone(_parse_tab(None))
        self.assertEqual(_parse_tab("source"), 0)
        self.assertEqual(_parse_tab("cadrage"), 1)
        self.assertEqual(_parse_tab("audio"), 2)
        self.assertEqual(_parse_tab("diag"), 3)
        self.assertEqual(_parse_tab("3"), 3)
        self.assertEqual(_parse_tab("0"), 0)
        self.assertEqual(_parse_tab("inconnu"), 0)
        self.assertEqual(_parse_tab(" AUDIO "), 2)


if __name__ == "__main__":
    unittest.main()
