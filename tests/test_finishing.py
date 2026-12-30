import unittest

from PIL import Image, ImageFilter, ImageOps
from app.finishing import adjust
from app.qa import check_selection


class FinishingTests(unittest.TestCase):
    def test_smooth_ramp_keeps_highlights_and_shadows(self):
        ramp = Image.linear_gradient("L").convert("RGB")
        self.assertEqual(adjust(ramp).tobytes(), ramp.tobytes())
        out = adjust(ramp, 1.15, 1.15)
        values = [out.getpixel((0, i))[0] for i in range(256)]
        self.assertEqual(values, sorted(values))
        self.assertGreater(values[12], 0)
        self.assertLess(values[245], 255)
        self.assertGreater(len(set(values)), 185)

    def test_selection_blur_ignores_unedited_background(self):
        source = Image.frombytes("L", (128, 128), bytes([50, 200] * 8192)).convert("RGB")
        mask = Image.new("L", source.size, 0)
        mask.paste(255, (40, 40, 88, 88))
        blurred = Image.composite(source.filter(ImageFilter.GaussianBlur(3)), source, mask)
        for output, expected in [(source, False), (blurred, True)]:
            stats = dict(tips=[], suggestion="", changed_protected=0)
            check_selection(source, output, ImageOps.invert(mask), stats)
            self.assertEqual(bool(stats["tips"]), expected)

    def test_rank_excludes_rejects_and_detects_drift(self):
        from app.selection import rank
        rows = [dict(id=str(i), item="a", flags=[], rejected=i==2, tone=[v,30,0],
                     similarity=None, sharpness=200+i) for i,v in enumerate([100,100,100,180])]
        rank(rows,"0")
        self.assertTrue(rows[1]["best"])
        self.assertEqual(sum(bool(r.get("best")) for r in rows),1)
        self.assertIn("偏离组内色调",rows[3]["flags"])
