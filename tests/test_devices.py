"""Tests de la couche V4L2 / USB : formats, cadences, choix du mode optimal, sysfs."""
import os
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hdmicast import devices  # noqa: E402
from hdmicast.devices import (  # noqa: E402
    Fps,
    FormatCaps,
    ModeChoice,
    SizeCaps,
    VideoDevice,
    choose_optimal_mode,
    find_matching_device,
    format_preference,
    fourcc_info,
    fourcc_str,
    read_usb_info,
    usb_speed_label,
)


def fmt(fourcc: str, *sizes) -> FormatCaps:
    """sizes : (largeur, hauteur, [(num, den), ...]) en intervalles V4L2."""
    info = fourcc_info(fourcc)
    sc = [SizeCaps(w, h, [Fps(n, d) for n, d in fps]) for w, h, fps in sizes]
    return FormatCaps(
        fourcc=fourcc,
        label=info.label if info else fourcc,
        description=info.description if info else "",
        supported=info is not None,
        compressed=bool(info and info.compressed),
        sizes=sc,
    )


def device(*formats, speed_mbps=480.0, **kw) -> VideoDevice:
    return VideoDevice(
        path=kw.pop("path", "/dev/video0"),
        name=kw.pop("name", "Dongle HDMI"),
        index=0,
        usb_vendor="1d6b",
        usb_product="0102",
        usb_speed_mbps=speed_mbps,
        formats=list(formats),
        **kw,
    )


class TestFourcc(unittest.TestCase):
    def test_fourcc_str(self):
        self.assertEqual(fourcc_str(int.from_bytes(b"MJPG", "little")), "MJPG")
        self.assertEqual(fourcc_str(int.from_bytes(b"YUYV", "little")), "YUYV")
        self.assertEqual(fourcc_str(0), "????")
        self.assertEqual(fourcc_str(int.from_bytes(b"AB\x00C", "little")), "AB?C")
        self.assertEqual(fourcc_str(int.from_bytes(b"\x01\x02\x03\x04", "little")), "????")

    def test_table(self):
        self.assertTrue(fourcc_info("MJPG").compressed)
        self.assertEqual(fourcc_info("MJPG").gst_caps, "image/jpeg")
        self.assertEqual(fourcc_info("mjpg").fourcc, "MJPG")
        self.assertEqual(fourcc_info("YUYV").gst_format, "YUY2")
        self.assertEqual(fourcc_info("YUYV").gst_caps, "video/x-raw,format=YUY2")
        self.assertEqual(fourcc_info("NV12").gst_caps, "video/x-raw,format=NV12")
        self.assertEqual(fourcc_info("YU12").gst_format, "I420")
        self.assertIsNone(fourcc_info("H264"))
        self.assertIsNone(fourcc_info(""))

    def test_caps_inconnues_non_supportees(self):
        f = FormatCaps("H264", "H.264", "flux compressé", supported=False)
        d = device(f)
        self.assertEqual(d.supported_formats(), [])
        self.assertIsNone(choose_optimal_mode(d))


class TestFps(unittest.TestCase):
    def test_intervalle_v4l2(self):
        f = Fps(1, 30)
        self.assertEqual(f.value, 30.0)
        self.assertEqual(f.fraction, "1/30")
        self.assertEqual(f.label, "30 i/s")
        self.assertEqual(f.to_dict(), {"num": 1, "den": 30})

    def test_ntsc(self):
        f = Fps(1001, 30000)
        self.assertAlmostEqual(f.value, 29.970, places=2)
        self.assertEqual(f.label, "29,97 i/s")
        f60 = Fps(1001, 60000)
        self.assertEqual(f60.label, "59,94 i/s")

    def test_fps_nul(self):
        self.assertEqual(Fps(0, 30).value, 0.0)


class TestUsb(unittest.TestCase):
    def test_libelles_debit(self):
        self.assertEqual(usb_speed_label(None), "débit inconnu")
        self.assertEqual(usb_speed_label(480.0), "USB 2.0 (480 Mb/s)")
        self.assertEqual(usb_speed_label(5000.0), "USB 3.0 (5 Gb/s)")
        self.assertEqual(usb_speed_label(10000.0), "USB 3.1 (10 Gb/s)")
        self.assertEqual(usb_speed_label(20000.0), "USB 3.2 (20 Gb/s)")
        self.assertEqual(usb_speed_label(1500.0), "USB 3.0 (5 Gb/s)")
        self.assertEqual(usb_speed_label(12.0), "USB 1.x (12 Mb/s)")

    def test_classification(self):
        self.assertTrue(device(speed_mbps=480.0).is_usb2)
        self.assertFalse(device(speed_mbps=480.0).is_usb3)
        self.assertTrue(device(speed_mbps=5000.0).is_usb3)
        self.assertFalse(device(speed_mbps=5000.0).is_usb2)
        self.assertFalse(device(speed_mbps=None).is_usb2)
        self.assertFalse(device(speed_mbps=None).is_usb3)

    def test_libelle_usb(self):
        d = device(speed_mbps=480.0)
        self.assertEqual(d.usb_label, "1d6b:0102")
        no_usb = VideoDevice(path="/dev/video0", name="Interne", index=0)
        self.assertEqual(no_usb.usb_label, "V4L2")
        self.assertEqual(no_usb.key, "v4l2:Interne:/dev/video0")

    def test_cle_stable(self):
        d1 = device(usb_serial="ABC123", usb_path="1-2.3")
        self.assertEqual(d1.key, "usb:1d6b:0102:ABC123")
        d2 = device(usb_serial="", usb_path="1-2.3")
        self.assertEqual(d2.key, "usb:1d6b:0102:1-2.3")
        d3 = device(usb_serial="", usb_path="")
        self.assertEqual(d3.key, "usb:1d6b:0102")
        # le chemin /dev/videoN ne change pas la clé (stabilité au rebranchement)
        d4 = device(usb_serial="ABC123", path="/dev/video4")
        self.assertEqual(d1.key, d4.key)

    def test_read_usb_info_sysfs_synthetique(self):
        with tempfile.TemporaryDirectory() as root:
            usbdev = os.path.join(root, "usb1")
            iface = os.path.join(usbdev, "1-2:1.0")
            video = os.path.join(iface, "video4linux", "video0")
            os.makedirs(video)
            for name, value in (("idVendor", "534d\n"), ("idProduct", "2109\n"), ("product", "USB Video\n"),
                                ("manufacturer", "MACROSILICON\n"), ("serial", "S123\n"), ("speed", "480\n")):
                with open(os.path.join(usbdev, name), "w") as fh:
                    fh.write(value)
            info = read_usb_info(video)
            self.assertEqual(info["usb_vendor"], "534d")
            self.assertEqual(info["usb_product"], "2109")
            self.assertEqual(info["usb_name"], "USB Video")
            self.assertEqual(info["usb_manufacturer"], "MACROSILICON")
            self.assertEqual(info["usb_serial"], "S123")
            self.assertEqual(info["usb_path"], "usb1")
            self.assertEqual(info["usb_speed_mbps"], 480.0)

    def test_read_usb_info_absent(self):
        with tempfile.TemporaryDirectory() as root:
            info = read_usb_info(os.path.join(root, "a", "b"))
            self.assertEqual(info["usb_vendor"], "")
            self.assertIsNone(info["usb_speed_mbps"])

    def test_read_usb_info_debit_invalide(self):
        with tempfile.TemporaryDirectory() as root:
            usbdev = os.path.join(root, "usb1")
            sub = os.path.join(usbdev, "sub")
            os.makedirs(sub)
            for name, value in (("idVendor", "1234"), ("idProduct", "5678"), ("speed", "beaucoup")):
                with open(os.path.join(usbdev, name), "w") as fh:
                    fh.write(value)
            info = read_usb_info(sub)
            self.assertEqual(info["usb_vendor"], "1234")
            self.assertIsNone(info["usb_speed_mbps"])


class TestPreferenceFormat(unittest.TestCase):
    def test_usb2_mjpeg_d_abord(self):
        pref = format_preference(device(speed_mbps=480.0))
        self.assertEqual(pref[:2], ("MJPG", "JPEG"))
        self.assertEqual(pref[-1], "GREY")
        self.assertIn("NV12", pref)

    def test_usb3_brut_d_abord(self):
        pref = format_preference(device(speed_mbps=5000.0))
        self.assertEqual(pref[0], "NV12")
        self.assertEqual(pref[1:3], ("YUYV", "YUY2"))
        self.assertLess(pref.index("NV12"), pref.index("MJPG"))

    def test_debit_inconnu_traite_comme_usb2(self):
        pref = format_preference(device(speed_mbps=None))
        self.assertEqual(pref[:2], ("MJPG", "JPEG"))


class TestModeOptimal(unittest.TestCase):
    def test_usb2_1080p60_mjpeg(self):
        d = device(fmt("YUYV", (1280, 720, [(1, 30)])),
                   fmt("MJPG", (1920, 1080, [(1, 30), (1, 60)]), (1280, 720, [(1, 60)])),
                   speed_mbps=480.0)
        m = choose_optimal_mode(d)
        self.assertEqual((m.fourcc, m.width, m.height, m.fps_num, m.fps_den), ("MJPG", 1920, 1080, 1, 60))
        self.assertEqual(m.gst_num, 60)
        self.assertEqual(m.gst_den, 1)
        self.assertIn("USB 2.0", m.reason)
        self.assertIn("MJPEG", m.label)
        self.assertIn("1920×1080", m.label)

    def test_usb3_brut_nv12_prioritaire(self):
        d = device(fmt("MJPG", (1920, 1080, [(1, 60)])),
                   fmt("NV12", (1920, 1080, [(1, 60)])),
                   speed_mbps=5000.0)
        m = choose_optimal_mode(d)
        self.assertEqual(m.fourcc, "NV12")
        self.assertEqual((m.width, m.height), (1920, 1080))
        self.assertIn("flux brut", m.reason)

    def test_usb3_mjpeg_seulement(self):
        d = device(fmt("MJPG", (1920, 1080, [(1, 30)])), speed_mbps=10000.0)
        m = choose_optimal_mode(d)
        self.assertEqual(m.fourcc, "MJPG")
        self.assertIn("aucun format brut", m.reason)

    def test_preference_1080p_sur_4k(self):
        d = device(fmt("MJPG", (3840, 2160, [(1, 30)]), (1920, 1080, [(1, 30)])), speed_mbps=480.0)
        m = choose_optimal_mode(d)
        self.assertEqual((m.width, m.height), (1920, 1080))

    def test_ordre_priorite(self):
        sizes = [(1280, 720, [(1, 30)]), (2560, 1440, [(1, 30)]), (1920, 1080, [(1, 30)]),
                 (3840, 2160, [(1, 30)]), (640, 360, [(1, 30)])]
        m = choose_optimal_mode(device(fmt("MJPG", *sizes), speed_mbps=480.0))
        self.assertEqual((m.width, m.height), (1920, 1080))
        # sans 1080p → 1440p avant 4K et 720p
        m = choose_optimal_mode(device(fmt("MJPG", sizes[0], sizes[1], sizes[3], sizes[4]), speed_mbps=480.0))
        self.assertEqual((m.width, m.height), (2560, 1440))
        # sans 1440p ni 4K → 720p
        m = choose_optimal_mode(device(fmt("MJPG", sizes[0], sizes[4]), speed_mbps=480.0))
        self.assertEqual((m.width, m.height), (1280, 720))

    def test_petites_resolutions_ecartees_si_possible(self):
        d = device(fmt("MJPG", (320, 240, [(1, 30)]), (640, 480, [(1, 30)]), (800, 600, [(1, 30)])), speed_mbps=480.0)
        m = choose_optimal_mode(d)
        self.assertEqual((m.width, m.height), (800, 600))  # 640×480 est « correct » (≥ 640×360) mais moins bon
        # aucune résolution « correcte » → on prend quand même la plus grande
        d = device(fmt("MJPG", (320, 240, [(1, 30)]), (352, 288, [(1, 30)])), speed_mbps=480.0)
        m = choose_optimal_mode(d)
        self.assertEqual((m.width, m.height), (352, 288))

    def test_cadence_preferee(self):
        # 30 l'emporte sur 25, 24, 15 ; 60 l'emporte sur 30
        d = device(fmt("MJPG", (1920, 1080, [(1, 15), (1, 24), (1, 25), (1, 30)])), speed_mbps=480.0)
        self.assertEqual(choose_optimal_mode(d).fps.value, 30.0)
        d = device(fmt("MJPG", (1920, 1080, [(1, 50), (1, 60)])), speed_mbps=480.0)
        self.assertEqual(choose_optimal_mode(d).fps.value, 60.0)
        d = device(fmt("MJPG", (1920, 1080, [(1, 50), (1, 30)])), speed_mbps=480.0)
        self.assertEqual(choose_optimal_mode(d).fps.value, 50.0)
        # NTSC : 59,94 est préféré à 59,00 (les deux à égalité d'écart à 60 → la plus rapide)
        d = device(fmt("MJPG", (1920, 1080, [(1, 59), (1001, 60000)])), speed_mbps=480.0)
        m = choose_optimal_mode(d)
        self.assertAlmostEqual(m.fps.value, 59.94, places=2)
        self.assertEqual(m.gst_num, 60000)
        self.assertEqual(m.gst_den, 1001)

    def test_cadences_excessives_ignorees(self):
        # 120 i/s hors plage 23,5–61 → on retombe sur 30
        d = device(fmt("MJPG", (1280, 720, [(1, 120), (1, 30)])), speed_mbps=480.0)
        self.assertEqual(choose_optimal_mode(d).fps.value, 30.0)
        # uniquement 15 i/s (≤ 61) → retenu faute de mieux
        d = device(fmt("MJPG", (1280, 720, [(1, 15)])), speed_mbps=480.0)
        self.assertEqual(choose_optimal_mode(d).fps.value, 15.0)
        # uniquement 120 i/s → aucun mode
        d = device(fmt("MJPG", (1280, 720, [(1, 120)])), speed_mbps=480.0)
        self.assertIsNone(choose_optimal_mode(d))

    def test_usb2_sans_mjpeg_garde_le_brut(self):
        d = device(fmt("YUYV", (1280, 720, [(1, 30)])), speed_mbps=480.0)
        m = choose_optimal_mode(d)
        self.assertEqual(m.fourcc, "YUYV")
        self.assertIn("mode brut", m.reason)

    def test_usb3_brut_prefere_a_resolution_superieure_mjpeg(self):
        # même résolution : NV12 passe devant MJPG ; résolution supérieure en MJPG reste prioritaire
        d = device(fmt("MJPG", (3840, 2160, [(1, 30)])), fmt("NV12", (1920, 1080, [(1, 60)])), speed_mbps=5000.0)
        m = choose_optimal_mode(d)
        self.assertEqual((m.width, m.height, m.fourcc), (1920, 1080, "NV12"))

    def test_aucun_format_ou_sans_cadence(self):
        self.assertIsNone(choose_optimal_mode(device()))
        self.assertIsNone(choose_optimal_mode(device(fmt("MJPG", (1920, 1080, [])))))
        self.assertIsNone(choose_optimal_mode(device(fmt("H264", (1920, 1080, [(1, 30)])))))

    def test_modechoice_proprietes(self):
        m = ModeChoice("MJPG", 1920, 1080, 1001, 30000, "test")
        self.assertEqual(m.fps, Fps(1001, 30000))
        self.assertEqual((m.gst_num, m.gst_den), (30000, 1001))
        self.assertIn("29,97 i/s", m.label)

    def test_debit_inconnu(self):
        d = device(fmt("NV12", (1280, 720, [(1, 30)])), speed_mbps=None)
        m = choose_optimal_mode(d)
        self.assertEqual(m.fourcc, "NV12")
        self.assertEqual(m.reason, "NV12 meilleur mode annoncé par le périphérique")


class TestRechercheAppareil(unittest.TestCase):
    def test_par_cle_puis_chemin(self):
        d1 = device(usb_serial="AAA", path="/dev/video0")
        d2 = device(usb_serial="BBB", path="/dev/video2")
        self.assertIs(find_matching_device([d1, d2], d2.key), d2)
        self.assertIs(find_matching_device([d1, d2], "", path="/dev/video2"), d2)
        self.assertIs(find_matching_device([d1, d2], "usb:inconnu", path="/dev/video2"), d2)
        self.assertIs(find_matching_device([d1, d2], "usb:inconnu"), None)
        self.assertIs(find_matching_device([d1, d2], "", path=None), None)
        self.assertIs(find_matching_device([], d1.key), None)

    def test_scan_et_signature_sans_materiel(self):
        # Ne doit pas lever même sans /dev/video* ni /sys/class/video4linux
        self.assertIsInstance(devices.scan_devices(), list)
        sig = devices.quick_signature()
        self.assertIsInstance(sig, tuple)
        self.assertEqual(sig, devices.quick_signature())

    def test_to_dict(self):
        d = device(fmt("MJPG", (1920, 1080, [(1, 60)]), (1280, 720, [(1, 30)])), speed_mbps=480.0)
        data = d.to_dict()
        self.assertEqual(data["path"], "/dev/video0")
        self.assertEqual(data["usb"], "1d6b:0102")
        self.assertIn("1920×1080@60 i/s", data["formats"]["MJPG"][0])

    def test_summary_format(self):
        f = fmt("MJPG", (1280, 720, [(1, 30)]), (1920, 1080, [(1, 30), (1, 60)]))
        self.assertIn("1920×1080 max", f.summary())
        self.assertIn("60 i/s", f.summary())
        empty = FormatCaps("MJPG", "MJPEG", "", True, True, [])
        self.assertEqual(empty.summary(), "aucune résolution annoncée")
        self.assertEqual(empty.size(1920, 1080), None)


class TestRepliSansEnumFramesizes(unittest.TestCase):
    """Dongles sans VIDIOC_ENUM_FRAMESIZES (ex. MS2109) : sondage S_FMT/G_FMT + S_PARM."""

    def _fmt_struct(self, w, h, pixel=0x47504A4D):
        f = devices.V4L2Format()
        f.type = 1
        f.u.pix.width, f.u.pix.height, f.u.pix.pixelformat = w, h, pixel
        return f

    def test_sondage_tailles_par_s_fmt(self):
        appels = []

        def faux_set(fd, pixel, w, h):
            appels.append((pixel, w, h))
            # le pilote ramène à la taille supportée la plus proche
            if w >= 1920 and h >= 1080:
                return self._fmt_struct(1920, 1080, pixel)
            return self._fmt_struct(w, h, pixel)

        original = self._fmt_struct(640, 480)
        with unittest.mock.patch.object(devices, "_set_format", side_effect=faux_set), \
             unittest.mock.patch.object(devices, "_get_format", return_value=original), \
             unittest.mock.patch.object(devices, "_probe_fps_by_parm", return_value=[Fps(1, 30)]):
            sizes = devices._probe_sizes_by_fmt(3, "MJPG")

        tailles = {(s.width, s.height) for s in sizes}
        self.assertIn((1920, 1080), tailles)     # requêtes 4K/1440p ramenées à 1080p
        self.assertIn((640, 480), tailles)
        self.assertNotIn((3840, 2160), tailles)
        # triées de la plus grande à la plus petite
        self.assertEqual(max(tailles), (1920, 1080))
        self.assertTrue(all(s.fps for s in sizes))
        # le format d'origine est restauré en dernier
        self.assertEqual(appels[-1], (original.u.pix.pixelformat, 640, 480))

    def test_sondage_fps_par_s_parm(self):
        def faux_ioctl(fd, req, st):
            # accepte 30 i/s maximum, quelle que soit la demande
            st.u.capture.timeperframe.numerator = 1
            st.u.capture.timeperframe.denominator = 30

        def faux_set(fd, pixel, w, h):
            return self._fmt_struct(w, h, pixel)

        with unittest.mock.patch.object(devices, "_set_format", side_effect=faux_set), \
             unittest.mock.patch.object(devices, "_ioctl", side_effect=faux_ioctl):
            fps = devices._probe_fps_by_parm(3, 0x47504A4D, 1920, 1080)
        self.assertEqual([f.value for f in fps], [30.0])

    def test_sondage_fps_s_parm_absent(self):
        def faux_ioctl(fd, req, st):
            raise OSError(25, "inappropriate ioctl")

        with unittest.mock.patch.object(devices, "_set_format", return_value=self._fmt_struct(1920, 1080)), \
             unittest.mock.patch.object(devices, "_ioctl", side_effect=faux_ioctl):
            fps = devices._probe_fps_by_parm(3, 0x47504A4D, 1920, 1080)
        # repli : 30 i/s annoncé par défaut
        self.assertEqual(len(fps), 1)
        self.assertAlmostEqual(fps[0].value, 30.0)

    def test_set_format_introuvable(self):
        def faux_ioctl(fd, req, st):
            raise OSError(5, "I/O")
        with unittest.mock.patch.object(devices, "_ioctl", side_effect=faux_ioctl):
            self.assertIsNone(devices._set_format(3, 0x47504A4D, 1920, 1080))
            self.assertIsNone(devices._get_format(3))


if __name__ == "__main__":
    unittest.main()
