"""Tests de l'énumération audio (pactl JSON) : sources, sorties, devinette de la source du dongle."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hdmicast.audio import (  # noqa: E402
    AudioEndpoint,
    default_sink,
    find_pactl,
    guess_capture_source,
    parse_sinks,
    parse_sources,
)
from hdmicast.devices import VideoDevice  # noqa: E402

SOURCES = [
    {
        "name": "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor",
        "description": "Monitor of Built-in Audio Analog Stereo",
        "driver": "PipeWire",
        "state": "RUNNING",
        "properties": {"device.bus": "pci", "device.class": "monitor"},
    },
    {
        "name": "alsa_input.pci-0000_00_1f.3.analog-stereo",
        "description": "Built-in Audio Analog Stereo",
        "driver": "PipeWire",
        "state": "SUSPENDED",
        "properties": {"device.bus": "pci", "device.form_factor": "internal"},
    },
    {
        "name": "alsa_input.usb-MACROSILICON_USB_Video_123456-02.analog-stereo",
        "description": "USB Video Analog Stereo",
        "driver": "PipeWire",
        "state": "SUSPENDED",
        "properties": {"device.bus": "usb", "device.form_factor": "microphone"},
    },
    {
        "name": "easyeffects_source",
        "description": "Easy Effects Source",
        "driver": "PipeWire",
        "state": "RUNNING",
        "properties": {},
    },
]

SINKS = [
    {"name": "alsa_output.pci-0000_00_1f.3.analog-stereo", "description": "Built-in Audio Analog Stereo",
     "driver": "PipeWire", "state": "RUNNING", "properties": {"device.bus": "pci"}},
    {"name": "alsa_output.usb-Samsung_Soundbar-00.iec958-stereo", "description": "Samsung Soundbar",
     "driver": "PipeWire", "state": "SUSPENDED", "properties": {"device.bus": "usb"}},
    {"name": "raop_sink.Sonos.local.7000", "description": "Operatory 5", "driver": "PipeWire",
     "state": "SUSPENDED", "properties": {}},
]


class TestParseSources(unittest.TestCase):
    def test_sources_et_moniteurs(self):
        eps = parse_sources(SOURCES)
        self.assertEqual(len(eps), 4)
        self.assertEqual([e.is_monitor for e in eps], [True, False, False, False])
        self.assertTrue(all(e.kind == "source" for e in eps))
        usb = eps[2]
        self.assertEqual(usb.bus, "usb")
        self.assertEqual(usb.form_factor, "microphone")
        self.assertEqual(usb.driver, "PipeWire")
        self.assertEqual(usb.state, "SUSPENDED")

    def test_detection_moniteur_par_nom_ou_description(self):
        eps = parse_sources([
            {"name": "foo.monitor", "description": "Foo", "properties": {}},
            {"name": "bar", "description": "Monitor of Bar", "properties": {}},
            {"name": "baz", "description": "Baz", "properties": {"device.class": "monitor"}},
            {"name": "qux", "description": "Qux", "properties": {"device.class": "sound"}},
        ])
        self.assertEqual([e.is_monitor for e in eps], [True, True, True, False])

    def test_champs_manquants(self):
        eps = parse_sources([{}, {"name": "seul"}])
        self.assertEqual(len(eps), 2)
        self.assertEqual(eps[0].name, "")
        self.assertEqual(eps[1].description, "seul")
        self.assertFalse(hasattr(eps[0], "properties"))

    def test_entree_invalide_ignoree(self):
        # une entrée non convertible en dict ne doit pas casser l'énumération
        eps = parse_sources([None, {"name": "ok", "description": "OK"}])  # type: ignore[list-item]
        self.assertEqual(len(eps), 1)
        self.assertEqual(eps[0].name, "ok")
        self.assertEqual(parse_sources([]), [])
        self.assertEqual(parse_sources(None), [])

    def test_libelles_et_icones(self):
        eps = parse_sources(SOURCES)
        self.assertEqual(eps[0].label(), "Monitor of Built-in Audio Analog Stereo (moniteur)")
        self.assertEqual(eps[1].label(), "Built-in Audio Analog Stereo")
        self.assertEqual(eps[0].icon, "audio-card-symbolic")
        self.assertEqual(eps[2].icon, "audio-headset-symbolic")  # USB
        self.assertEqual(eps[1].icon, "audio-input-microphone-symbolic")
        self.assertEqual(eps[1].short_name, "analog-stereo")


class TestParseSinks(unittest.TestCase):
    def test_sorties(self):
        eps = parse_sinks(SINKS)
        self.assertEqual(len(eps), 3)
        self.assertTrue(all(e.kind == "sink" for e in eps))
        self.assertFalse(any(e.is_monitor for e in eps))
        self.assertEqual(eps[1].description, "Samsung Soundbar")
        self.assertEqual(eps[1].bus, "usb")
        self.assertEqual(eps[0].icon, "audio-speakers-symbolic")
        self.assertEqual(eps[1].icon, "audio-headset-symbolic")
        self.assertEqual(parse_sinks([]), [])

    def test_sortie_hdmi(self):
        ep = parse_sinks([{"name": "hdmi", "description": "HDMI / DisplayPort", "properties": {}}])[0]
        self.assertEqual(ep.icon, "video-display-symbolic")

    def test_to_dict(self):
        ep = parse_sinks(SINKS)[1]
        self.assertEqual(ep.to_dict(), {
            "name": "alsa_output.usb-Samsung_Soundbar-00.iec958-stereo",
            "description": "Samsung Soundbar", "kind": "sink", "monitor": False, "bus": "usb",
        })


class TestDevinetteSource(unittest.TestCase):
    def setUp(self):
        self.sources = parse_sources(SOURCES)
        self.usb_dev = VideoDevice(path="/dev/video0", name="USB Video", index=0,
                                   usb_vendor="534d", usb_product="2109", usb_speed_mbps=480.0)

    def test_source_usb_du_dongle(self):
        ep = guess_capture_source(self.usb_dev, self.sources)
        self.assertIsNotNone(ep)
        self.assertIn("usb-MACROSILICON", ep.name)
        self.assertFalse(ep.is_monitor)

    def test_aucune_source_adaptee(self):
        only_builtin = [s for s in self.sources if "usb" not in s.name.lower()]
        self.assertIsNone(guess_capture_source(self.usb_dev, only_builtin))
        self.assertIsNone(guess_capture_source(self.usb_dev, []))
        self.assertIsNone(guess_capture_source(self.usb_dev, [s for s in self.sources if s.is_monitor]))

    def test_moniteur_jamais_retenu(self):
        monitor = parse_sources([{
            "name": "alsa_output.usb-Capture.monitor", "description": "Monitor of USB Capture HDMI",
            "properties": {"device.bus": "usb", "device.class": "monitor"},
        }])
        self.assertIsNone(guess_capture_source(self.usb_dev, monitor))

    def test_source_hdmi_capture(self):
        srcs = parse_sources([
            {"name": "alsa_input.pci-micro", "description": "Micro interne", "properties": {"device.bus": "pci"}},
            {"name": "alsa_input.capture", "description": "HDMI Capture USB", "properties": {"device.bus": "pci"}},
        ])
        ep = guess_capture_source(VideoDevice(path="/dev/video0", name="Dongle", index=0), srcs)
        self.assertIsNotNone(ep)
        self.assertEqual(ep.name, "alsa_input.capture")

    def test_source_pci_sans_indice_usb_ecartee(self):
        # sans lien USB ni mention « usb », le score reste sous le seuil de 25 : pas de devinette hasardeuse
        srcs = parse_sources([
            {"name": "alsa_input.pci-micro", "description": "Micro interne", "properties": {"device.bus": "pci"}},
            {"name": "alsa_input.pci-hdmi", "description": "HDMI Capture", "properties": {"device.bus": "pci"}},
        ])
        self.assertIsNone(guess_capture_source(VideoDevice(path="/dev/video0", name="Dongle", index=0), srcs))

    def test_pertinence_nom_peripherique(self):
        dev = VideoDevice(path="/dev/video0", name="UVC Camera", index=0)
        srcs = parse_sources([
            {"name": "a", "description": "USB Audio", "properties": {}},
            {"name": "b", "description": "USB UVC Audio", "properties": {}},
        ])
        # les deux dépassent 25 grâce à « usb » ; « uvc » (nom du dongle) départage
        ep = guess_capture_source(dev, srcs)
        self.assertEqual(ep.name, "b")


class TestSortieParDefaut(unittest.TestCase):
    def test_running_preferee(self):
        sinks = parse_sinks(SINKS)
        self.assertEqual(default_sink(sinks).name, "alsa_output.pci-0000_00_1f.3.analog-stereo")
        self.assertEqual(default_sink(parse_sinks(SINKS[1:])).name, "alsa_output.usb-Samsung_Soundbar-00.iec958-stereo")

    def test_vide(self):
        self.assertIsNone(default_sink([]))

    def test_pactl_present(self):
        p = find_pactl()
        if p is not None:
            self.assertTrue(os.access(p, os.X_OK))
            self.assertEqual(os.path.basename(p), "pactl")

    def test_hdmic_pactl_prioritaire(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, "pactl")
            with open(fake, "w") as fh:
                fh.write("#!/bin/sh\nexit 0\n")
            os.chmod(fake, 0o755)
            old = os.environ.get("HDMIC_PACTL")
            os.environ["HDMIC_PACTL"] = fake
            try:
                self.assertEqual(find_pactl(), fake)
                # une valeur inexistante ou non exécutable est ignorée
                os.environ["HDMIC_PACTL"] = os.path.join(d, "absent")
                p = find_pactl()
                self.assertNotEqual(p, os.path.join(d, "absent"))
                os.chmod(fake, 0o644)
                os.environ["HDMIC_PACTL"] = fake
                self.assertNotEqual(find_pactl(), fake)
            finally:
                if old is None:
                    os.environ.pop("HDMIC_PACTL", None)
                else:
                    os.environ["HDMIC_PACTL"] = old


if __name__ == "__main__":
    unittest.main()
