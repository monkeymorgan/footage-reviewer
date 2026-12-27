import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import core


class Core(unittest.TestCase):
    def test_companions(self):
        names = ["GX010123.MP4", "GL010123.LRV", "GX010123.THM", "GL010124.LRV", "GX020123.THM", "DJI_1.MP4", "DJI_1.LRF", "VID_a_1.mp4", "LRV_a_1.lrv", "LRV_a_2.lrv"]
        self.assertEqual(core.companions("/x/GX010123.MP4", names), ["GL010123.LRV", "GX010123.THM"])
        self.assertEqual(core.companions("/x/DJI_1.MP4", names), ["DJI_1.LRF"])
        self.assertEqual(core.companions("/x/VID_a_1.mp4", names), ["LRV_a_1.lrv"])
        self.assertEqual(core.companions("/x/holiday.mp4", names), [])

    def test_crop_stays_inside_even_and_in_shape(self):
        for W, H in ((3840, 2160), (5312, 4648), (1080, 1920), (640, 480)):
            for shape in [*core.SHAPES, "original", "free"]:
                for x, y, w, h in ((-50, -50, 300, 200), (W - 10, H - 10, 9000, 9000), (101, 33, 501, 77), (0, 0, 1, 1)):
                    c = core.clean_crop(dict(x=x, y=y, w=w, h=h, shape=shape), W, H)
                    if not c:
                        continue
                    self.assertFalse(any(c[k] % 2 for k in "xywh"), c)
                    self.assertTrue(c["x"] >= 0 and c["y"] >= 0 and c["x"] + c["w"] <= W and c["y"] + c["h"] <= H, c)
                    if shape != "free":
                        a, b = core.SHAPES.get(shape) or (W, H)
                        self.assertAlmostEqual(c["w"] / c["h"], a / b, delta=.04 * a / b)

    def test_whole_picture_is_no_crop(self):
        self.assertIsNone(core.clean_crop(dict(x=0, y=0, w=3840, h=2160, shape="16:9"), 3840, 2160))

    def test_bad_input_is_refused(self):
        for c in (dict(x=float("nan"), y=0, w=100, h=100), dict(x=0, y=0, w=100, h=100, shape="star")):
            with self.assertRaises(ValueError):
                core.clean_crop(c, 640, 480)
        for clips in ([], [dict(id=1, start=0, end=1), dict(id=1, start=0, end=1)], [dict(id=1, start=float("inf"), end=1)]):
            with self.assertRaises(ValueError):
                core.clean_clips(clips, 10, 640, 480)

    def test_output(self):
        self.assertEqual(core.output(None, 3840, 2160, 30)[:2], (1920, 1080))
        self.assertEqual(core.output(None, 3840, 2160, 30, True)[:2], (3840, 2160))
        self.assertEqual(core.output(dict(w=1080, h=1920), 3840, 2160, 30)[:2], (1080, 1920))
        self.assertEqual(core.output(dict(w=400, h=300), 3840, 2160, 30)[:2], (400, 300))       # never enlarged


if __name__ == "__main__":
    unittest.main()
