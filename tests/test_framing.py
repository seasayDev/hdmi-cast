"""Tests du modèle de cadrage (sans GTK) : recadrage, ajustement, zoom, rotation, miroir."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hdmicast.framing import (  # noqa: E402
    ASPECT_PRESETS,
    MAX_OFFSET,
    MAX_ZOOM,
    MIN_CROP_PX,
    MIN_ZOOM,
    Affine,
    Framing,
    FramingState,
    Layout,
)


class TestAffine(unittest.TestCase):
    def test_apply_translation_et_echelle(self):
        m = Affine(2.0, 0.0, 0.0, 0.5, 10.0, -4.0)
        self.assertEqual(m.apply(3.0, 8.0), (16.0, 0.0))

    def test_inverse_roundtrip(self):
        m = Affine(0.75, -0.25, 0.5, 1.25, 30.0, -12.0)
        inv = m.invert()
        for x, y in ((0, 0), (1920, 1080), (-5, 42.5)):
            x2, y2 = inv.apply(*m.apply(x, y))
            self.assertAlmostEqual(x2, x, places=6)
            self.assertAlmostEqual(y2, y, places=6)

    def test_inverse_matrice_singuliere(self):
        inv = Affine(0, 0, 0, 0, 5, 6).invert()
        self.assertEqual(inv, Affine(1.0, 0.0, 0.0, 1.0, 0.0, 0.0))


class TestClamp(unittest.TestCase):
    def test_zoom_et_offsets_borne(self):
        f = Framing(zoom=99.0, offset_x=-999.0, offset_y=999.0).clamp(1920, 1080)
        self.assertEqual(f.zoom, MAX_ZOOM)
        self.assertEqual(f.offset_x, -MAX_OFFSET)
        self.assertEqual(f.offset_y, MAX_OFFSET)
        f = Framing(zoom=0.001).clamp(1920, 1080)
        self.assertEqual(f.zoom, MIN_ZOOM)

    def test_recadrage_trop_grand_ramene_a_min_crop(self):
        f = Framing(crop_l=1500, crop_r=1500, crop_t=0, crop_b=0).clamp(1920, 1080)
        self.assertEqual(f.crop_l + f.crop_r, 1920 - MIN_CROP_PX)
        self.assertEqual(f.crop_l, 1500)
        self.assertEqual(f.crop_r, 1920 - MIN_CROP_PX - 1500)
        # bord gauche surdimensionné : le bord gauche est ramené pour laisser le minimum
        f = Framing(crop_l=5000, crop_r=0).clamp(1920, 1080)
        self.assertEqual((f.crop_l, f.crop_r), (1920 - MIN_CROP_PX, 0))
        f = Framing(crop_l=1200, crop_t=900, crop_r=1200, crop_b=900).clamp(1920, 1080)
        self.assertLessEqual(f.crop_l + f.crop_r, 1920 - MIN_CROP_PX)
        self.assertLessEqual(f.crop_t + f.crop_b, 1080 - MIN_CROP_PX)
        self.assertGreaterEqual(f.crop_l, 0)
        self.assertGreaterEqual(f.crop_t, 0)

    def test_petite_image_source(self):
        f = Framing(crop_l=50, crop_r=50).clamp(10, 8)
        self.assertEqual(f.crop_l + f.crop_r, 0)  # min_crop = 10 → toute l'image conservée

    def test_valeurs_invalides(self):
        f = Framing(fit="bizarre", rotation=93, zoom=float("nan")).clamp(1920, 1080)
        self.assertEqual(f.fit, "cover")
        self.assertEqual(f.rotation, 90)
        self.assertEqual(f.zoom, 1.0)  # NaN → valeur par défaut
        f2 = Framing(zoom=2.0, offset_x=float("inf"), offset_y=float("-inf")).clamp(1920, 1080)
        self.assertEqual((f2.zoom, f2.offset_x, f2.offset_y), (2.0, 0.0, 0.0))

    def test_rotation_normalisee(self):
        self.assertEqual(Framing(rotation=360).clamp(640, 480).rotation, 0)
        self.assertEqual(Framing(rotation=270).clamp(640, 480).rotation, 270)
        self.assertIn(Framing(rotation=-90).clamp(640, 480).rotation, (0, 90, 180, 270))


class TestLayout(unittest.TestCase):
    def test_cover_remplit_le_canevas(self):
        # 16:9 dans 16:9 : la matrice envoie tout le cadre source sur le canevas
        cw, ch = 1920.0, 1080.0
        lay = Framing(fit="cover").layout(1920, 1080, cw, ch)
        self.assertIsInstance(lay, Layout)
        self.assertEqual(lay.matrix.apply(0, 0), (0.0, 0.0))
        self.assertEqual(lay.matrix.apply(1920, 1080), (cw, ch))
        self.assertAlmostEqual(lay.scale_x, 1.0)
        self.assertAlmostEqual(lay.crop_canvas[0], 0.0)
        self.assertAlmostEqual(lay.crop_canvas[1], 0.0)
        self.assertAlmostEqual(lay.crop_canvas[2], cw)
        self.assertAlmostEqual(lay.crop_canvas[3], ch)

    def test_cover_recadre_si_rapports_differents(self):
        # source 4:3 dans canevas 16:9 → remplit en largeur, déborde en hauteur
        lay = Framing(fit="cover").layout(1280, 960, 1600, 900)
        self.assertAlmostEqual(lay.scale_x, 1600 / 1280)
        self.assertAlmostEqual(lay.scale_y, 1600 / 1280)
        x0, y0, w, h = lay.crop_canvas
        self.assertAlmostEqual(x0, 0.0)
        self.assertAlmostEqual(w, 1600.0)
        self.assertAlmostEqual(y0, -150.0)
        self.assertAlmostEqual(h, 1200.0)  # déborde de 300 px (150 en haut, 150 en bas)

    def test_contain_affiche_tout(self):
        # source 4:3 dans canevas 16:9 → bandes noires sur les côtés
        lay = Framing(fit="contain").layout(1280, 960, 1600, 900)
        self.assertAlmostEqual(lay.scale_x, 900 / 960)
        x0, y0, w, h = lay.crop_canvas
        self.assertAlmostEqual(y0, 0.0)
        self.assertAlmostEqual(h, 900.0)
        self.assertAlmostEqual(w, 1200.0)
        self.assertAlmostEqual(x0, 200.0)

    def test_stretch_deforme(self):
        lay = Framing(fit="stretch").layout(1920, 1080, 1000, 1000)
        self.assertAlmostEqual(lay.scale_x, 1000 / 1920)
        self.assertAlmostEqual(lay.scale_y, 1000 / 1080)
        self.assertNotAlmostEqual(lay.scale_x, lay.scale_y)
        x, y = lay.matrix.apply(1920, 1080)
        self.assertAlmostEqual(x, 1000.0)
        self.assertAlmostEqual(y, 1000.0)

    def test_zoom_et_offsets(self):
        base = Framing(fit="contain").layout(1920, 1080, 1920, 1080)
        zoomed = Framing(fit="contain", zoom=2.0).layout(1920, 1080, 1920, 1080)
        self.assertAlmostEqual(zoomed.scale_x, base.scale_x * 2.0)
        # le centre reste au centre : x=960,y=540 → (960,540)
        x, y = zoomed.matrix.apply(960, 540)
        self.assertAlmostEqual(x, 960.0)
        self.assertAlmostEqual(y, 540.0)
        # décalage de +10 % de la largeur du canevas
        shifted = Framing(fit="contain", offset_x=10.0, offset_y=-20.0).layout(1920, 1080, 1920, 1080)
        x, y = shifted.matrix.apply(0, 0)
        self.assertAlmostEqual(x, 192.0)
        self.assertAlmostEqual(y, -216.0)
        # un offset de 100 % amène le coin haut-gauche au coin bas-droit
        edge = Framing(fit="contain", offset_x=100.0, offset_y=100.0).layout(1920, 1080, 1920, 1080)
        x, y = edge.matrix.apply(0, 0)
        self.assertAlmostEqual(x, 1920.0)
        self.assertAlmostEqual(y, 1080.0)

    def test_recadrage_centre_la_fenetre(self):
        f = Framing(fit="contain", crop_l=240, crop_r=240, crop_t=0, crop_b=0)
        lay = f.layout(1920, 1080, 1440, 1080)
        # le contenu conservé (1440×1080) remplit le canevas 1440×1080
        self.assertEqual(lay.source_to_canvas(240, 0), (0.0, 0.0))
        self.assertEqual(lay.source_to_canvas(1680, 1080), (1440.0, 1080.0))
        self.assertEqual(lay.crop_window, (240, 0, 1440, 1080))

    def test_rotation_90_echange_largeur_hauteur(self):
        lay = Framing(fit="contain", rotation=90).layout(1920, 1080, 1080, 1920)
        self.assertEqual(lay.rotated_w, 1080)
        self.assertEqual(lay.rotated_h, 1920)
        self.assertAlmostEqual(lay.scale_x, 1.0)
        # sens horaire : (0,0) en haut-gauche → en haut-à-droite
        x, y = lay.source_to_canvas(0, 0)
        self.assertAlmostEqual(x, 1080.0)
        self.assertAlmostEqual(y, 0.0)
        x, y = lay.source_to_canvas(1920, 1080)
        self.assertAlmostEqual(x, 0.0)
        self.assertAlmostEqual(y, 1920.0)

    def test_rotation_180_et_270(self):
        lay180 = Framing(fit="contain", rotation=180).layout(160, 90, 160, 90)
        self.assertEqual(lay180.source_to_canvas(0, 0), (160.0, 90.0))
        lay270 = Framing(fit="contain", rotation=270).layout(1920, 1080, 1080, 1920)
        self.assertEqual(lay270.rotated_w, 1080)
        self.assertEqual(lay270.rotated_h, 1920)

    def test_miroirs(self):
        lay_h = Framing(fit="contain", flip_h=True).layout(1920, 1080, 1920, 1080)
        self.assertEqual(lay_h.source_to_canvas(0, 0), (1920.0, 0.0))
        self.assertEqual(lay_h.source_to_canvas(1920, 1080), (0.0, 1080.0))
        lay_v = Framing(fit="contain", flip_v=True).layout(1920, 1080, 1920, 1080)
        self.assertEqual(lay_v.source_to_canvas(0, 0), (0.0, 1080.0))
        lay_hv = Framing(fit="contain", flip_h=True, flip_v=True).layout(1920, 1080, 1920, 1080)
        self.assertEqual(lay_hv.source_to_canvas(0, 0), (1920.0, 1080.0))

    def test_aller_retour_source_canevas(self):
        lay = Framing(fit="cover", zoom=1.7, offset_x=12.5, offset_y=-8.0,
                      crop_l=100, crop_r=60, crop_t=20, crop_b=40,
                      rotation=90, flip_h=True).layout(1920, 1080, 1366, 768)
        x, y = lay.source_to_canvas(500.25, 300.75)
        x2, y2 = lay.canvas_to_source(x, y)
        self.assertAlmostEqual(x2, 500.25, places=6)
        self.assertAlmostEqual(y2, 300.75, places=6)

    def test_canevas_taille_minimale(self):
        lay = Framing().layout(1920, 1080, 0, -5)
        self.assertEqual(lay.cw, 1.0)
        self.assertEqual(lay.ch, 1.0)


class TestActions(unittest.TestCase):
    def test_center_crop_16_9_depuis_4_3(self):
        f = Framing().center_crop(1280, 1024, 16 / 9)
        self.assertEqual((f.crop_l, f.crop_r), (0, 0))
        self.assertEqual(f.crop_t + f.crop_b, 1024 - 720)
        self.assertLessEqual(abs(f.crop_t - f.crop_b), 1)
        self.assertEqual(f.crop_window(1280, 1024), (0, 152, 1280, 720))

    def test_center_crop_4_3_depuis_1080p(self):
        f = Framing().center_crop(1920, 1080, 4 / 3)
        self.assertEqual((f.crop_t, f.crop_b), (0, 0))
        self.assertEqual(f.crop_l + f.crop_r, 1920 - 1440)
        self.assertEqual(f.crop_l, 240)
        self.assertEqual(f.crop_r, 240)

    def test_center_crop_9_16(self):
        f = Framing(fit="cover", zoom=2.0, offset_x=50.0, offset_y=20.0).center_crop(1920, 1080, 9 / 16)
        self.assertEqual((f.crop_t, f.crop_b), (0, 0))
        cx, cy, cw, ch = f.crop_window(1920, 1080)
        self.assertAlmostEqual(cw / ch, 9 / 16, places=2)
        self.assertLessEqual(abs(f.crop_l - f.crop_r), 1)
        self.assertEqual((f.zoom, f.offset_x, f.offset_y), (1.0, 0.0, 0.0))
        self.assertGreater(f.crop_l, 0)

    def test_center_crop_sans_reset_view(self):
        f = Framing(zoom=1.5, offset_x=10.0).center_crop(1920, 1080, 1.0, reset_view=False)
        self.assertEqual(f.zoom, 1.5)
        self.assertEqual(f.offset_x, 10.0)

    def test_center_crop_aspect_extreme_borne(self):
        f = Framing().center_crop(1920, 1080, 0.0)
        self.assertGreaterEqual(f.crop_window(1920, 1080)[2], MIN_CROP_PX)

    def test_center_crop_presets(self):
        self.assertIsNone(ASPECT_PRESETS[0][1])
        self.assertIn("16:9", [p[0] for p in ASPECT_PRESETS])

    def test_deplacement_canevas(self):
        f = Framing().moved_by_canvas(100.0, -50.0, 1000.0, 500.0)
        self.assertAlmostEqual(f.offset_x, 10.0)
        self.assertAlmostEqual(f.offset_y, -10.0)
        f2 = f.moved_by_canvas(-99999.0, 99999.0, 1000.0, 500.0)
        self.assertEqual(f2.offset_x, -MAX_OFFSET)
        self.assertEqual(f2.offset_y, MAX_OFFSET)

    def test_zoomed_by_borne(self):
        self.assertAlmostEqual(Framing().zoomed_by(1.12).zoom, 1.12)
        self.assertEqual(Framing(zoom=7.9).zoomed_by(2.0).zoom, MAX_ZOOM)
        self.assertEqual(Framing(zoom=0.26).zoomed_by(0.5).zoom, MIN_ZOOM)

    def test_rotation_par_pas_de_90(self):
        f = Framing()
        for expected in (90, 180, 270, 0):
            f = f.rotated_by(90)
            self.assertEqual(f.rotation, expected)
        self.assertEqual(Framing(rotation=0).rotated_by(-90).rotation, 270)

    def test_reset_partiels(self):
        f = Framing(fit="contain", zoom=2.0, offset_x=15.0, offset_y=-3.0,
                    crop_l=10, crop_t=20, crop_r=30, crop_b=40, rotation=90, flip_h=True, flip_v=True)
        v = f.reset_view()
        self.assertEqual((v.zoom, v.offset_x, v.offset_y), (1.0, 0.0, 0.0))
        self.assertEqual((v.crop_l, v.rotation, v.flip_h), (10, 90, True))
        c = f.reset_crop()
        self.assertEqual((c.crop_l, c.crop_t, c.crop_r, c.crop_b), (0, 0, 0, 0))
        self.assertEqual(c.zoom, 2.0)
        a = f.reset_all()
        self.assertEqual((a.zoom, a.offset_x, a.offset_y), (1.0, 0.0, 0.0))
        self.assertEqual((a.crop_l, a.crop_t, a.crop_r, a.crop_b), (0, 0, 0, 0))
        self.assertEqual((a.rotation, a.flip_h, a.flip_v), (0, False, False))
        self.assertEqual(a.fit, "contain")  # le mode d'ajustement est conservé


class TestSerialisation(unittest.TestCase):
    def test_dict_roundtrip(self):
        f = Framing(fit="contain", zoom=1.6, offset_x=4.5, offset_y=-2.25,
                    crop_l=11, crop_t=22, crop_r=33, crop_b=44,
                    rotation=270, flip_h=True, flip_v=False, guides=False)
        self.assertEqual(Framing.from_dict(f.to_dict()), f)

    def test_from_dict_robuste(self):
        self.assertEqual(Framing.from_dict(None), Framing())
        self.assertEqual(Framing.from_dict("pas un dict"), Framing())
        self.assertEqual(Framing.from_dict({}), Framing())
        f = Framing.from_dict({"zoom": 2.0, "inconnu": 42})
        self.assertEqual(f.zoom, 2.0)
        self.assertEqual(f.fit, "cover")
        # une valeur invalide retombe sur les valeurs par défaut sans lever
        self.assertIsInstance(Framing.from_dict({"fit": 123, "rotation": "x"}), Framing)


class TestFramingState(unittest.TestCase):
    def test_notifications(self):
        st = FramingState()
        seen = []
        cb = lambda f: seen.append(f)  # noqa: E731
        st.subscribe(cb)
        st.subscribe(cb)  # pas de doublon
        self.assertEqual(st.value, Framing())
        st.update(zoom=2.0)
        self.assertEqual(st.value.zoom, 2.0)
        self.assertEqual(len(seen), 1)
        st.set(Framing(zoom=2.0))  # identique → pas de notification
        self.assertEqual(len(seen), 1)
        st.mutate(lambda f: f.rotated_by(90))
        self.assertEqual(st.value.rotation, 90)
        self.assertEqual(len(seen), 2)
        st.unsubscribe(cb)
        st.update(offset_x=5.0)
        self.assertEqual(len(seen), 2)

    def test_valeur_initiale(self):
        st = FramingState(Framing(fit="contain"))
        self.assertEqual(st.value.fit, "contain")


if __name__ == "__main__":
    unittest.main()
