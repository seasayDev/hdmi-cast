"""Tests de la configuration JSON (~/.config/hdmicast/config.json)."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hdmicast import config as cfgmod  # noqa: E402
from hdmicast.config import (  # noqa: E402
    DEFAULTS,
    config_path,
    default_config,
    load_config,
    save_config,
)


class TestDefauts(unittest.TestCase):
    def test_default_config_est_une_copie(self):
        a = default_config()
        a["mode"]["width"] = 640
        a["volume"] = 0.1
        self.assertEqual(DEFAULTS["mode"]["width"], 1920)
        self.assertEqual(DEFAULTS["volume"], 1.0)
        self.assertEqual(default_config()["mode"]["width"], 1920)

    def test_cles_attendues(self):
        for key in ("demo", "device_key", "mode", "framing", "audio_enabled", "audio_source",
                    "audio_sink", "audio_monitor", "volume", "audio_delay_ms", "low_latency",
                    "auto_recovery", "monitor", "tab", "window_width", "window_height"):
            self.assertIn(key, DEFAULTS)
        self.assertEqual(set(DEFAULTS["mode"]), {"fourcc", "width", "height", "fps_num", "fps_den"})

    def test_chemin_xdg(self):
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "/tmp/opencode/xdg-test"}):
            self.assertEqual(cfgmod.config_dir(), "/tmp/opencode/xdg-test/hdmicast")
            self.assertEqual(config_path(), "/tmp/opencode/xdg-test/hdmicast/config.json")


class TestLecture(unittest.TestCase):
    def test_fichier_absent(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = load_config(os.path.join(d, "absent.json"))
            self.assertEqual(cfg, default_config())
            self.assertIsNot(cfg, DEFAULTS)

    def test_json_invalide(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json")
            for content in ("{ pas du json", "[]", "null", "\"texte\"", ""):
                with open(p, "w") as fh:
                    fh.write(content)
                self.assertEqual(load_config(p), default_config(), content)

    def test_fusion_partielle_et_profonde(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json")
            with open(p, "w") as fh:
                fh.write('{"demo": false, "volume": 0.4, "mode": {"width": 1280, "fourcc": "NV12"}, "framing": {"zoom": 1.5}}')
            cfg = load_config(p)
            self.assertFalse(cfg["demo"])
            self.assertEqual(cfg["volume"], 0.4)
            # fusion profonde : les clés non fournies du sous-objet sont conservées
            self.assertEqual(cfg["mode"]["width"], 1280)
            self.assertEqual(cfg["mode"]["fourcc"], "NV12")
            self.assertEqual(cfg["mode"]["height"], 1080)
            self.assertEqual(cfg["mode"]["fps_num"], 30)
            self.assertEqual(cfg["framing"], {"zoom": 1.5})
            self.assertTrue(cfg["audio_enabled"])


class TestEcriture(unittest.TestCase):
    def test_save_et_reload(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "sous", "dossier", "config.json")
            cfg = default_config()
            cfg["demo"] = False
            cfg["volume"] = 0.75
            cfg["mode"]["fourcc"] = "MJPG"
            cfg["framing"] = {"fit": "contain", "zoom": 2.0}
            self.assertTrue(save_config(cfg, p))
            self.assertTrue(os.path.isfile(p))
            self.assertFalse(os.path.exists(p + ".tmp"))
            self.assertEqual(load_config(p), cfg)

    def test_save_echoue_proprement(self):
        # chemin dont le parent est un fichier → impossible
        with tempfile.TemporaryDirectory() as d:
            blocker = os.path.join(d, "fichier")
            with open(blocker, "w") as fh:
                fh.write("x")
            self.assertFalse(save_config(default_config(), os.path.join(blocker, "config.json")))

    def test_reload_apres_ecrasement(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json")
            save_config({"volume": 0.2}, p)
            self.assertEqual(load_config(p)["volume"], 0.2)
            save_config({"volume": 0.9}, p)
            self.assertEqual(load_config(p)["volume"], 0.9)
            self.assertEqual(load_config(p)["mode"], DEFAULTS["mode"])


if __name__ == "__main__":
    unittest.main()
