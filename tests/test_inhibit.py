"""Tests de l'inhibition de mise en veille (IdleInhibitor, bus D-Bus simulé)."""
import os
import sys
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hdmicast.inhibit import IdleInhibitor  # noqa: E402


class TestIdleInhibitor(unittest.TestCase):
    def _fake_call(self, calls, freedesktop_ok=True, session_ok=True, cookie=4242):
        def fake(dest, path, iface, method, params, reply):
            calls.append((dest, method, path))
            if method == "Inhibit":
                if dest == "org.freedesktop.ScreenSaver":
                    if not freedesktop_ok:
                        raise RuntimeError("pas d'Inhibit côté freedesktop (GNOME)")
                    return cookie
                if not session_ok:
                    raise RuntimeError("pas de SessionManager")
                return cookie
            return None
        return staticmethod(fake)

    def test_priorite_freedesktop_puis_release(self):
        calls = []
        inh = IdleInhibitor()
        with unittest.mock.patch.object(IdleInhibitor, "_call", self._fake_call(calls)):
            self.assertTrue(inh.activate())
            self.assertTrue(inh.active)
            self.assertEqual(inh._cookie, 4242)
            self.assertFalse(inh._via_session_manager)
            inh.deactivate()
        self.assertFalse(inh.active)
        # une seule requête Inhibit, puis UnInhibit sur la même API
        self.assertEqual([c[1] for c in calls].count("Inhibit"), 1)
        self.assertEqual([c[1] for c in calls].count("UnInhibit"), 1)
        self.assertEqual(calls[0][0], "org.freedesktop.ScreenSaver")
        self.assertEqual(calls[-1][0], "org.freedesktop.ScreenSaver")

    def test_repli_gnome_session_manager(self):
        # GNOME n'expose plus Inhibit sur org.freedesktop.ScreenSaver
        calls = []
        inh = IdleInhibitor()
        with unittest.mock.patch.object(IdleInhibitor, "_call", self._fake_call(calls, freedesktop_ok=False)):
            self.assertTrue(inh.activate())
            self.assertTrue(inh._via_session_manager)
            inh.deactivate()
        methods = [c[1] for c in calls]
        self.assertIn("Inhibit", methods)
        self.assertIn("Uninhibit", methods)  # nom GNOME, sans majuscule au milieu
        # l'Inhibit qui a abouti et le Uninhibit passent par SessionManager
        # (les tentatives freedesktop avortées peuvent figurer dans les appels)
        self.assertTrue(any(c[0] == "org.gnome.SessionManager" and c[1] == "Inhibit" for c in calls))
        self.assertTrue(all(c[0] == "org.gnome.SessionManager" for c in calls if c[1] == "Uninhibit"))

    def test_double_activation_sans_doublon(self):
        calls = []
        inh = IdleInhibitor()
        with unittest.mock.patch.object(IdleInhibitor, "_call", self._fake_call(calls)):
            self.assertTrue(inh.activate())
            self.assertTrue(inh.activate())  # no-op
        self.assertEqual([c[1] for c in calls].count("Inhibit"), 1)

    def test_bus_absent_ou_refus(self):
        def refuse(*_a, **_k):
            raise RuntimeError("pas de bus")
        inh = IdleInhibitor()
        with unittest.mock.patch.object(IdleInhibitor, "_call", staticmethod(refuse)):
            self.assertFalse(inh.activate())
            self.assertFalse(inh.active)
            inh.deactivate()  # ne doit pas lever

    def test_release_sans_activation(self):
        inh = IdleInhibitor()
        inh.deactivate()  # ne doit pas lever
        self.assertFalse(inh.active)


if __name__ == "__main__":
    unittest.main()
