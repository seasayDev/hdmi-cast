"""Tests du rendu vidéo : transform GSK des cadrages (compatible GTK 4.18 / cairo)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Graphene  # noqa: E402

from hdmicast.framing import Framing  # noqa: E402
from hdmicast.video_widget import _BG, _gsk_transform  # noqa: E402

CATEGORIES_2D = ("2d", "2d-affine", "2d-translate", "identity")


class TestGskTransform(unittest.TestCase):
    CROPS = [
        "standard",
        "rotation 90",
        "rotation 180",
        "rotation 270",
        "rotation 90 + miroir H",
        "rotation 270 + miroirs H/V",
        "étirement + zoom + décalage + rotation 180 + miroir V",
        "recadrage + rotation 90 + zoom",
        "contain + rotation 180 + miroirs H/V",
    ]

    def cases(self):
        return [
            Framing(),
            Framing(rotation=90),
            Framing(rotation=180),
            Framing(rotation=270),
            Framing(rotation=90, flip_h=True),
            Framing(rotation=270, flip_v=True, flip_h=True),
            Framing(zoom=1.7, offset_x=12.5, offset_y=-7.0, fit="stretch", rotation=180, flip_v=True),
            Framing(crop_l=100, crop_t=20, crop_r=40, crop_b=60, rotation=90, zoom=2.2),
            Framing(rotation=180, flip_h=True, flip_v=True, fit="contain", zoom=0.8),
        ]

    def test_equivalence_matrice_de_mise_en_page(self):
        # La transform GSK doit reproduire exactement la matrice du layout, avec une
        # catégorie 2D (sinon le renderer cairo de GTK 4.18 peint un aplat rose).
        for label, fr in zip(self.CROPS, self.cases()):
            lay = fr.layout(1280, 720, 920.0, 517.5)
            tr = _gsk_transform(lay.matrix)
            with self.subTest(cas=label):
                self.assertIn(tr.get_category().value_nick, CATEGORIES_2D)
                for x, y in ((0, 0), (1, 1), (640, 360), (1280, 720), (-15, 44)):
                    pt = Graphene.Point()
                    pt.init(float(x), float(y))
                    got = tr.transform_point(pt)
                    ex, ey = lay.matrix.apply(x, y)
                    self.assertAlmostEqual(got.x, ex, places=2)
                    self.assertAlmostEqual(got.y, ey, places=2)

    def test_fond_du_rendu_opaque(self):
        # Gdk.RGBA(...) avec arguments est ignoré par PyGObject récent : la
        # couleur de fond du canevas doit être construite champ par champ.
        self.assertEqual(_BG.alpha, 1.0)
        self.assertAlmostEqual(_BG.red, 0.043, places=4)
        self.assertAlmostEqual(_BG.green, 0.051, places=4)
        self.assertAlmostEqual(_BG.blue, 0.063, places=4)

    def test_translation_seule(self):
        from hdmicast.framing import Affine

        tr = _gsk_transform(Affine(1.0, 0.0, 0.0, 1.0, 12.0, -30.0))
        pt = Graphene.Point()
        pt.init(5.0, 7.0)
        got = tr.transform_point(pt)
        self.assertAlmostEqual(got.x, 17.0, places=3)
        self.assertAlmostEqual(got.y, -23.0, places=3)
        self.assertIn(tr.get_category().value_nick, CATEGORIES_2D)


if __name__ == "__main__":
    unittest.main()
