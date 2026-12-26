"""Tests du moteur GStreamer : construction des pipelines, caps, parse_launch, lecture démo."""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hdmicast.engine import (  # noqa: E402
    DEMO_SOURCE,
    MAX_VOLUME,
    REQUIRED_ELEMENTS,
    Engine,
    Gst,
    StreamSpec,
    build_audio_chain,
    build_pipeline_description,
    build_video_chain,
    default_record_path,
    missing_elements,
    missing_record_elements,
    parse_video_caps,
    video_caps,
)


def demo_spec(**kw) -> StreamSpec:
    base = dict(demo=True, width=1280, height=720, fps_num=30, fps_den=1)
    base.update(kw)
    return StreamSpec(**base)


def raw_spec(**kw) -> StreamSpec:
    base = dict(demo=False, device_path="/dev/video0", fourcc="NV12", width=1920, height=1080,
                fps_num=60, fps_den=1)
    base.update(kw)
    return StreamSpec(**base)


class TestStreamSpec(unittest.TestCase):
    def test_fps_fraction_gstreamer(self):
        self.assertEqual(StreamSpec(fps_num=30, fps_den=1).fps, 30.0)
        self.assertAlmostEqual(StreamSpec(fps_num=30000, fps_den=1001).fps, 29.970, places=2)
        self.assertAlmostEqual(StreamSpec(fps_num=60000, fps_den=1001).fps, 59.940, places=2)
        self.assertEqual(StreamSpec(fps_num=0, fps_den=1).fps, 0.0)

    def test_has_audio(self):
        self.assertFalse(StreamSpec(audio_source=None).has_audio)
        self.assertTrue(StreamSpec(audio_source=DEMO_SOURCE).has_audio)
        self.assertTrue(StreamSpec(audio_source="alsa_input.usb").has_audio)

    def test_sanitized(self):
        s = StreamSpec(width=1, height=1, fps_num=0, fps_den=0, volume=9.0,
                       audio_delay_ms=99999, audio_source=DEMO_SOURCE).sanitized()
        self.assertEqual((s.width, s.height), (64, 64))
        self.assertEqual((s.fps_num, s.fps_den), (30, 1))
        self.assertEqual(s.volume, MAX_VOLUME)
        self.assertEqual(s.audio_delay_ms, 2000)
        s = StreamSpec(volume=-1.0, audio_delay_ms=-50000, audio_source=DEMO_SOURCE).sanitized()
        self.assertEqual(s.volume, 0.0)
        self.assertEqual(s.audio_delay_ms, -2000)
        # l'original n'est pas modifié
        orig = StreamSpec(width=10, height=10)
        orig.sanitized()
        self.assertEqual((orig.width, orig.height), (10, 10))


class TestCaps(unittest.TestCase):
    def test_demo(self):
        self.assertEqual(video_caps(demo_spec()), "video/x-raw,width=1280,height=720,framerate=30/1")
        self.assertEqual(video_caps(demo_spec(fps_num=60000, fps_den=1001)),
                         "video/x-raw,width=1280,height=720,framerate=60000/1001")

    def test_mjpeg(self):
        self.assertEqual(video_caps(raw_spec(fourcc="MJPG")), "image/jpeg,width=1920,height=1080,framerate=60/1")
        self.assertEqual(video_caps(raw_spec(fourcc="JPEG", fps_num=30000, fps_den=1001)),
                         "image/jpeg,width=1920,height=1080,framerate=30000/1001")

    def test_brut(self):
        self.assertEqual(video_caps(raw_spec(fourcc="YUYV")),
                         "video/x-raw,format=YUY2,width=1920,height=1080,framerate=60/1")
        self.assertEqual(video_caps(raw_spec(fourcc="NV12", width=2560, height=1440, fps_num=30, fps_den=1)),
                         "video/x-raw,format=NV12,width=2560,height=1440,framerate=30/1")
        self.assertEqual(video_caps(raw_spec(fourcc="yu12")),
                         "video/x-raw,format=I420,width=1920,height=1080,framerate=60/1")

    def test_format_invalide(self):
        with self.assertRaises(ValueError):
            video_caps(raw_spec(fourcc=None))
        with self.assertRaises(ValueError):
            video_caps(raw_spec(fourcc="H264"))


class TestChaineVideo(unittest.TestCase):
    def test_demo(self):
        chain = build_video_chain(demo_spec())
        self.assertTrue(chain.startswith("videotestsrc is-live=true pattern=smpte"))
        self.assertIn("video/x-raw,width=1280,height=720,framerate=30/1", chain)
        self.assertIn("DÉMO Firestick · 1280×720 @ 30 i/s", chain)
        self.assertIn("timeoverlay", chain)
        self.assertIn("videoconvert ! queue leaky=downstream max-size-buffers=2", chain)
        self.assertNotIn("video/x-raw,format=NV12", chain)
        self.assertTrue(chain.endswith("gtk4paintablesink name=video_sink sync=false max-lateness=-1 qos=false"))
        self.assertNotIn("v4l2src", chain)

    def test_demo_cadence_decimale(self):
        chain = build_video_chain(demo_spec(fps_num=60000, fps_den=1001))
        self.assertIn("@ 59,94 i/s", chain)

    def test_v4l2_mjpeg(self):
        chain = build_video_chain(raw_spec(fourcc="MJPG"))
        self.assertTrue(chain.startswith("v4l2src device=/dev/video0 do-timestamp=true ! image/jpeg,"))
        self.assertIn(" ! jpegdec ! videoconvert ! queue leaky=downstream", chain)
        self.assertEqual(chain.count("jpegdec"), 1)

    def test_v4l2_brut_sans_jpegdec(self):
        chain = build_video_chain(raw_spec(fourcc="NV12"))
        self.assertIn("v4l2src device=/dev/video0 do-timestamp=true ! video/x-raw,format=NV12,width=1920,height=1080,framerate=60/1 ! videoconvert", chain)
        self.assertNotIn("jpegdec", chain)

    def test_chemin_avec_espaces_echappe(self):
        chain = build_video_chain(raw_spec(device_path="/dev/vidéo 0"))
        self.assertIn("device='/dev/vidéo 0'", chain)

    def test_sans_peripherique(self):
        with self.assertRaises(ValueError):
            build_video_chain(StreamSpec(demo=False, device_path=None, fourcc="MJPG"))


class TestChaineAudio(unittest.TestCase):
    def test_aucun_audio(self):
        self.assertIsNone(build_audio_chain(demo_spec(audio_source=None)))
        self.assertNotIn("pulsesink", build_pipeline_description(demo_spec()))
        self.assertNotIn("audio_level", build_pipeline_description(demo_spec()))

    def test_demo_tintement(self):
        spec = demo_spec(audio_source=DEMO_SOURCE, audio_sink="alsa_output.test", audio_monitor=True,
                         volume=0.5, audio_delay_ms=0, low_latency=True)
        chain = build_audio_chain(spec)
        self.assertTrue(chain.startswith("audiotestsrc is-live=true wave=sine freq=330 volume=0.06"))
        self.assertIn("audio/x-raw,format=F32LE,rate=48000,channels=2", chain)
        self.assertIn("level name=audio_level post-messages=true interval=50000000", chain)
        self.assertIn("identity name=audio_delay silent=true ts-offset=0", chain)
        self.assertIn("volume name=audio_volume volume=0.500 mute=false", chain)
        self.assertIn("queue leaky=downstream max-size-buffers=24", chain)
        self.assertTrue(chain.endswith("pulsesink name=audio_sink device=alsa_output.test sync=true buffer-time=200000 latency-time=20000"))

    def test_source_pulse(self):
        spec = raw_spec(audio_source="alsa_input.usb-MACROSILICON_USB_Video-01.analog-stereo",
                        audio_sink=None, audio_monitor=False, volume=1.0, audio_delay_ms=40, low_latency=False)
        chain = build_audio_chain(spec)
        self.assertIn("pulsesrc device=alsa_input.usb-MACROSILICON_USB_Video-01.analog-stereo ! audioconvert", chain)
        self.assertIn("audioresample ! level", chain)
        self.assertIn("ts-offset=40000000", chain)
        self.assertIn("volume name=audio_volume volume=1.000 mute=true", chain)
        self.assertNotIn("buffer-time", chain)
        self.assertNotIn("latency-time", chain)
        self.assertTrue(chain.endswith("pulsesink name=audio_sink sync=true"))
        # sans nom de sortie : pas de propriété device
        self.assertNotIn("audio_sink device=", chain)

    def test_delai_negatif(self):
        chain = build_audio_chain(demo_spec(audio_source=DEMO_SOURCE, audio_delay_ms=-35))
        self.assertIn("ts-offset=-35000000", chain)

    def test_volume_formate(self):
        chain = build_audio_chain(demo_spec(audio_source=DEMO_SOURCE, volume=1.25))
        self.assertIn("volume=1.250", chain)
        chain = build_audio_chain(demo_spec(audio_source=DEMO_SOURCE, volume=9.0))
        self.assertIn("volume=6.000", chain)  # volume borné à MAX_VOLUME

    def test_source_avec_espaces(self):
        chain = build_audio_chain(demo_spec(audio_source="Mon Source", audio_sink="Ma Sortie"))
        self.assertIn("pulsesrc device='Mon Source'", chain)
        self.assertIn("pulsesink name=audio_sink device='Ma Sortie'", chain)


class TestPipeline(unittest.TestCase):
    def test_description_complete(self):
        spec = raw_spec(fourcc="MJPG", audio_source="alsa_input.usb", audio_sink="alsa_output.hdmi",
                        audio_monitor=True, volume=0.8, audio_delay_ms=20)
        desc = build_pipeline_description(spec)
        self.assertIn(" ! ", desc)
        self.assertIn("qos=false pulsesrc device=alsa_input.usb buffer-time=200000 latency-time=20000 ! audioconvert", desc)
        self.assertIn("pulsesink name=audio_sink device=alsa_output.hdmi", desc)

    def test_parse_launch_demo_audio(self):
        spec = demo_spec(audio_source=DEMO_SOURCE, audio_sink="alsa_output.test", audio_delay_ms=40, volume=0.8)
        desc = build_pipeline_description(spec)
        pipeline = Gst.parse_launch(desc)
        self.assertIsNotNone(pipeline)
        self.assertIsNotNone(pipeline.get_by_name("video_sink"))
        self.assertIsNotNone(pipeline.get_by_name("audio_level"))
        self.assertIsNotNone(pipeline.get_by_name("audio_volume"))
        self.assertIsNotNone(pipeline.get_by_name("audio_delay"))
        self.assertIsNotNone(pipeline.get_by_name("audio_sink"))
        self.assertAlmostEqual(pipeline.get_by_name("audio_volume").get_property("volume"), 0.8, places=3)
        self.assertEqual(pipeline.get_by_name("audio_delay").get_property("ts-offset"), 40_000_000)
        self.assertEqual(pipeline.get_by_name("audio_volume").get_property("mute"), False)
        pipeline.set_state(Gst.State.NULL)

    def test_parse_launch_v4l2(self):
        for fourcc in ("MJPG", "NV12", "YUYV", "UYVY"):
            spec = raw_spec(fourcc=fourcc, audio_source=None)
            pipeline = Gst.parse_launch(build_pipeline_description(spec))
            self.assertIsNotNone(pipeline, fourcc)
            self.assertIsNotNone(pipeline.get_by_name("video_sink"))
            self.assertIsNone(pipeline.get_by_name("audio_volume"))
            pipeline.set_state(Gst.State.NULL)

    def test_parse_launch_pulse(self):
        spec = raw_spec(audio_source="alsa_input.usb-Test.analog-stereo", audio_sink="alsa_output.test",
                        audio_monitor=False, volume=0.3, audio_delay_ms=-15, low_latency=True)
        pipeline = Gst.parse_launch(build_pipeline_description(spec))
        self.assertIsNotNone(pipeline)
        self.assertEqual(pipeline.get_by_name("audio_volume").get_property("mute"), True)
        self.assertEqual(pipeline.get_by_name("audio_delay").get_property("ts-offset"), -15_000_000)
        self.assertAlmostEqual(pipeline.get_by_name("audio_volume").get_property("volume"), 0.3, places=3)
        pipeline.set_state(Gst.State.NULL)

    def test_elements_requis(self):
        self.assertEqual(missing_elements(), [], f"éléments manquants : {missing_elements()}")
        self.assertIn("gtk4paintablesink", REQUIRED_ELEMENTS)
        self.assertEqual(len(REQUIRED_ELEMENTS), len(set(REQUIRED_ELEMENTS)))


class TestParseCaps(unittest.TestCase):
    def test_caps_nv12_ntsc(self):
        caps = Gst.Caps.from_string("video/x-raw,format=NV12,width=1920,height=1080,framerate=60000/1001")
        parsed = parse_video_caps(caps)
        self.assertEqual(parsed["width"], 1920)
        self.assertEqual(parsed["height"], 1080)
        self.assertEqual(parsed["format"], "NV12")
        self.assertAlmostEqual(parsed["fps"], 59.94, places=2)
        self.assertEqual(parsed["fps_text"], "59.94")

    def test_caps_entiere(self):
        caps = Gst.Caps.from_string("video/x-raw,format=NV12,width=1280,height=720,framerate=30/1")
        parsed = parse_video_caps(caps)
        self.assertEqual(parsed["fps"], 30.0)
        self.assertEqual(parsed["fps_text"], "30")

    def test_caps_absente_ou_vide(self):
        self.assertEqual(parse_video_caps(None)["width"], 0)
        self.assertEqual(parse_video_caps(Gst.Caps.new_empty())["format"], "")

    def test_caps_sans_champs(self):
        caps = Gst.Caps.from_string("video/x-raw")
        parsed = parse_video_caps(caps)
        self.assertEqual((parsed["width"], parsed["height"], parsed["fps"]), (0, 0, 0.0))


@unittest.skipUnless(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"),
                     "session graphique requise pour gtk4paintablesink")
class TestEngineDemo(unittest.TestCase):
    """Test d'intégration : lecture réelle de la mire de démonstration (sans son)."""

    def test_lecture_demo_video_seule(self):
        from gi.repository import GLib

        eng = Engine()
        spec = demo_spec(audio_source=None)
        self.assertTrue(eng.start(spec))
        loop = GLib.MainLoop()
        GLib.timeout_add(1800, lambda: (loop.quit(), False)[1])
        loop.run()
        try:
            self.assertGreater(eng.frames, 5, "aucune image reçue du pipeline de démonstration")
            self.assertEqual(eng.state, "playing")
            self.assertEqual((eng.caps["width"], eng.caps["height"]), (1280, 720))
            # Y444 apparaît quand la branche d'enregistrement (jpegenc) participe
            # à la négociation : chroma entière, sans impact sur la cadence
            self.assertIn(eng.caps["format"], ("NV12", "NV21", "YV12", "I420", "BGRA", "RGBA", "BGRx",
                                              "RGBx", "xRGB", "xBGR", "ARGB", "ABGR", "BGR", "RGB", "YUY2",
                                              "Y444", "Y42B", "Y41B"))
            self.assertIsNotNone(eng.paintable)
            self.assertGreater(eng.paintable.get_intrinsic_width(), 0)
            self.assertLess(eng.frame_age, 2.0)
        finally:
            eng.stop()
        self.assertFalse(eng.running)
        self.assertEqual(eng.state, "idle")

    def test_lecture_demo_avec_tonalite_et_niveaux(self):
        from gi.repository import GLib

        levels = []
        errors = []
        stats = []
        eng = Engine(on_level=lambda r, p: levels.append((r, p)),
                     on_error=lambda scope, msg: errors.append((scope, msg)),
                     on_stats=lambda s: stats.append(s))
        spec = demo_spec(audio_source=DEMO_SOURCE, audio_sink=None, audio_monitor=False, volume=0.0)
        self.assertTrue(eng.start(spec))
        loop = GLib.MainLoop()
        GLib.timeout_add(1600, lambda: (loop.quit(), False)[1])
        loop.run()
        try:
            self.assertTrue(eng.audio_present)
            self.assertEqual(errors, [])
            self.assertTrue(levels, "aucun message de niveau audio reçu")
            rms, peak = levels[-1]
            self.assertGreaterEqual(len(rms), 1)
            # l'élément « level » publie des dBFS (valeurs négatives) : la tonalité à 6 % donne ~-27 dB
            self.assertTrue(all(-60.0 <= v <= 0.0 for v in rms + peak), (rms, peak))
            self.assertGreater(max(rms), -45.0)
            self.assertTrue(stats)
            self.assertIn("state", stats[-1])
        finally:
            eng.stop()


if __name__ == "__main__":
    unittest.main()


# ====================================================================== ENREGISTREMENT
class TestEnregistrementChaines(unittest.TestCase):
    """Branches tee/valve du pipeline d'enregistrement (MKV : JPEG + Vorbis)."""

    def test_elements_enregistrement_presents(self):
        # sur le poste de développement (et dans l'AppImage) tout doit être là
        self.assertEqual(missing_record_elements(), [])

    def test_sans_branche_par_defaut(self):
        self.assertNotIn("rec_vvalve", build_video_chain(demo_spec()))
        self.assertNotIn("rec_mux", build_pipeline_description(demo_spec()))

    def test_chaine_video_avec_branche(self):
        chain = build_video_chain(demo_spec(), record=True)
        self.assertIn("tee name=rec_vtee", chain)
        self.assertIn("valve name=rec_vvalve drop=true", chain)
        self.assertIn("jpegenc name=rec_venc quality=90", chain)
        self.assertIn("rec_mux.", chain)
        # la branche temps réel (sink GTK) est conservée
        self.assertIn("gtk4paintablesink name=video_sink", chain)
        # les branches du tee sont séparées par des espaces, pas par des « ! »
        self.assertNotIn("rec_vtee ! rec_vtee.", chain)

    def test_chaine_video_reelle_mjpeg_avec_branche(self):
        chain = build_video_chain(
            StreamSpec(demo=False, device_path="/dev/video0", fourcc="MJPG",
                       width=1920, height=1080, fps_num=30, fps_den=1),
            record=True)
        self.assertIn("jpegdec", chain)
        self.assertIn("rec_vvalve", chain)

    def test_chaine_audio_avec_branche(self):
        chain = build_audio_chain(demo_spec(audio_source=DEMO_SOURCE), record=True)
        self.assertIn("tee name=rec_atee", chain)
        self.assertIn("vorbisenc name=rec_aenc", chain)
        # le niveau et le volume restent sur la branche temps réel uniquement
        self.assertIn("rec_atee. ! level name=audio_level", chain)
        self.assertNotIn("rec_atee. ! queue name=rec_aqueue ! level", chain)

    def test_parse_pipeline_complet_avec_branche(self):
        desc = build_pipeline_description(demo_spec(audio_source=DEMO_SOURCE), record=True)
        self.assertIn("matroskamux name=rec_mux", desc)
        self.assertIn("filesink name=rec_filesink", desc)
        Gst.parse_launch(desc)  # ne doit pas lever

    def test_chemin_par_defaut(self):
        path = default_record_path()
        self.assertTrue(path.endswith(".mkv"))
        self.assertIn("hdmi-cast-", os.path.basename(path))
        self.assertTrue(os.path.isdir(os.path.dirname(path)))
        path2 = default_record_path(directory="/tmp")
        self.assertTrue(path2.startswith("/tmp/"))
        self.assertNotEqual(path, path2)


@unittest.skipUnless(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"),
                     "nécessite une session graphique")
class TestEnregistrementIntegration(unittest.TestCase):
    """Enregistre réellement pendant la lecture de la mire de démonstration."""

    def test_enregistrer_puis_arreter_sans_couper_le_flux(self):
        from gi.repository import GLib

        out = os.path.join(os.environ.get("TMPDIR", "/tmp"), "test-hdmicast-rec.mkv")
        if os.path.exists(out):
            os.remove(out)
        done = []
        errors = []
        eng = Engine(on_record_done=done.append, on_error=lambda s, m: errors.append((s, m)))
        spec = demo_spec(audio_source=None)
        self.assertTrue(eng.start(spec))
        loop = GLib.MainLoop()
        started = {}
        frames_at_start = [0]

        def at(ms, fn):
            GLib.timeout_add(ms, lambda: (fn(), False)[1])

        def rec_start():
            started["ok"] = eng.start_recording(out)
            frames_at_start[0] = eng.frames

        def rec_stop():
            started["path"] = eng.stop_recording()

        def finish():
            loop.quit()

        at(500, rec_start)
        at(1800, rec_stop)
        at(2200, finish)
        loop.run()
        try:
            self.assertTrue(started.get("ok"), "start_recording a échoué")
            self.assertEqual(started.get("path"), out)
            self.assertEqual(done, [out])
            self.assertGreater(eng.frames, frames_at_start[0],
                               "le flux ne doit pas s'interrompre pendant l'enregistrement")
            self.assertEqual(eng.state, "playing")
        finally:
            eng.stop()
        self.assertTrue(os.path.exists(out), "aucun fichier produit")
        size = os.path.getsize(out)
        self.assertGreater(size, 100_000, f"fichier trop petit ({size} octets)")
        with open(out, "rb") as fh:
            self.assertEqual(fh.read(4), b"\x1aE\xdf\xa3", "signature Matroska absente")
        self.assertEqual(errors, [], f"erreurs du pipeline : {errors}")


if __name__ == "__main__":
    unittest.main()
