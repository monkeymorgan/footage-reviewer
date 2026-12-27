"""The server, saving and binning, on generated videos and with a pretend Bin. The real Bin is never touched here."""
import json, os, shutil, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock
TMP = tempfile.TemporaryDirectory()
os.environ.update(FOOTAGE_DATA=TMP.name + "/data", FOOTAGE_EXPORTS=TMP.name + "/exports", PORT="8799")
sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
import av, numpy as np
import app, core, mac, video
from make import make


def corners(path, t=1):
    """The colours at the four corners of a saved picture, as names."""
    a = np.asarray(video.still(path, t, 320))
    h, w = a.shape[:2]
    name = lambda p: "white" if min(p) > 190 else ("red", "green", "blue")[int(np.argmax(p))] if max(p) - min(p) > 90 else "grey"
    return [name(a[y, x].astype(int)) for y, x in ((8, 8), (8, w - 9), (h - 9, w - 9), (h - 9, 8))]


class App(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=TMP.name)).resolve()
        self.trash = self.dir.with_name(self.dir.name + "-pretend-bin")
        self.trash.mkdir()
        self.c = app.app.test_client()
        app.jobs.clear()
        app.pending = None
        p = mock.patch.object(mac, "trash", self.pretend)
        p.start()
        self.addCleanup(p.stop)

    def pretend(self, path):
        to = self.trash / Path(path).name
        os.rename(path, to)
        return str(to)

    def head(self, **h):
        return {"Host": "127.0.0.1:8799", "X-Token": app.TOKEN, **h}

    def post(self, url, **body):
        return self.c.post(url, json=body, headers=self.head())

    def browse(self):
        r = self.post("/api/browse", path=str(self.dir))
        self.assertEqual(r.status_code, 200, r.data)
        return r.json["items"]

    def put(self, s, **change):
        r = self.c.put(f"/api/item/{s['id']}", json={"mark": s["mark"], "clips": s["clips"], **change}, headers=self.head())
        self.assertEqual(r.status_code, 200, r.data)
        return r.json

    def save(self, s, **kw):
        r = self.post(f"/api/save/{s['id']}", clip=1, **kw)
        self.assertEqual(r.status_code, 200, r.data)
        end = time.time() + 60
        while (j := next(j for j in app.jobs if j["id"] == r.json["id"]))["state"] in ("waiting", "running") and time.time() < end:
            time.sleep(.02)
        return j

    def one(self, name="GX010001.MP4", **kw):
        make(self.dir / name, **kw)
        return next(i for i in self.browse() if i["name"] == name)

    def test_trim_and_crop(self):
        s = self.one()
        s = self.put(s, clips=[dict(id=1, start=1, end=2.52, crop=dict(x=0, y=0, w=240, h=240, shape="1:1"))])
        j = self.save(s)
        self.assertIsNone(j["error"])
        i = video.probe(j["file"])
        self.assertEqual((i["width"], i["height"], i["codec"], i["audio"]), (240, 240, "h264", True))
        self.assertAlmostEqual(i["duration"], 1.52, delta=.05)
        self.assertEqual(corners(j["file"])[0], "red")
        self.assertNotIn("green", corners(j["file"]))
        v = self.browse()[0]
        self.assertTrue(v["saved"]["1"]["current"])
        v["clips"][0]["end"] = 3
        self.assertFalse(self.put(v)["saved"]["1"]["current"])

    def test_the_right_moment_is_saved(self):
        s = self.one(sound=False)
        s = self.put(s, clips=[dict(id=1, start=2, end=3, crop=None)])
        j = self.save(s)
        self.assertIsNone(j["error"])
        with av.open(j["file"]) as c:
            got = next(c.decode(video=0)).to_ndarray(format="rgb24")[240, 320].mean()
        self.assertAlmostEqual(got, 30 + 150 * .5, delta=5)

    def test_turned_footage(self):
        """Cameras held on their side note a turn in the file. The page, the pictures and the saves must all agree."""
        want = ["red", "green", "blue", "white"]
        for turn in (90, 180, 270):
            with self.subTest(turn=turn):
                s = self.one(f"turn{turn}.mp4", turn=turn)
                self.assertEqual((s["width"], s["height"]), (640, 480) if turn == 180 else (480, 640))
                k = turn // 90
                j = self.save(s)
                self.assertIsNone(j["error"])
                self.assertEqual(corners(s["path"]), want[-k:] + want[:-k])
                self.assertEqual(corners(j["file"]), want[-k:] + want[:-k])

    def test_full_range_and_ten_bit_and_older_colours_match(self):
        for name, kw in dict(full=dict(pix="yuvj420p", full=True), older=dict(matrix=6), ten=dict(codec="libx265", pix="yuv420p10le")).items():
            with self.subTest(name):
                s = self.one(name + ".mp4", **kw)
                j = self.save(s, full=True)
                self.assertIsNone(j["error"])
                a, b = (np.asarray(video.still(p, 0, 320)).astype(int) for p in (s["path"], j["file"]))
                self.assertLess(np.abs(a - b).mean(), 3)
                self.assertEqual(video.probe(j["file"])["codec"], "hevc")

    def test_camera_copy_only_when_it_is_the_same_recording(self):
        make(self.dir / "GL010001.LRV", w=320, h=240)
        make(self.dir / "GL010002.LRV", w=320, h=240, seconds=2)
        make(self.dir / "GX010002.MP4")
        self.assertTrue(self.one()["camera"])
        self.assertFalse(next(i for i in self.browse() if i["name"] == "GX010002.MP4")["camera"])

    def test_playing_supports_seeking(self):
        s = self.one()
        r = self.c.get(f"/video/{s['id']}/original", headers=self.head(Range="bytes=100-199"), buffered=True)
        self.assertEqual((r.status_code, r.data), (206, (self.dir / "GX010001.MP4").read_bytes()[100:200]))
        self.assertEqual(self.c.get(f"/still/{s['id']}/3", headers=self.head(), buffered=True).status_code, 200)

    def test_broken_file_is_listed_not_fatal(self):
        (self.dir / "bad.mp4").write_bytes(b"not a video" * 100)
        self.one()
        self.assertEqual([bool(i.get("error")) for i in sorted(self.browse(), key=lambda i: i["name"])], [False, True])

    def test_other_sites_are_refused(self):
        self.assertEqual(self.c.post("/api/browse", json=dict(path="/"), headers={"Host": "127.0.0.1:8799"}).status_code, 403)
        self.assertEqual(self.c.get("/", headers={"Host": "evil.example"}).status_code, 403)

    def plan(self, *items):
        return self.post("/api/bin/plan", ids=[i["id"] for i in items])

    def test_bin_and_put_back(self):
        make(self.dir / "GL010001.LRV", w=320, h=240)
        make(self.dir / "GX010002.MP4")
        s = self.put(self.one(), mark="bin")
        before = (self.dir / "GX010001.MP4").read_bytes()
        p = self.plan(s).json
        self.assertEqual([(f["name"], f["extra"], f["unsaved"]) for f in p["files"]], [("GX010001.MP4", ["GL010001.LRV"], 0)])
        self.assertEqual(len(os.listdir(self.dir)), 3)                 # asking moves nothing
        r = self.post("/api/bin/confirm", id=p["id"]).json
        self.assertEqual((len(r["done"]), r["failed"], os.listdir(self.dir)), (1, [], ["GX010002.MP4"]))
        self.assertEqual(self.post("/api/bin/confirm", id=p["id"]).status_code, 400)      # one yes, one try
        r = self.post("/api/bin/back", id=s["id"])
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.json["item"]["mark"], (self.dir / "GX010001.MP4").read_bytes() == before), (None, True))
        self.assertTrue((self.dir / "GL010001.LRV").exists())

    def test_only_marked_videos(self):
        self.assertIn("not marked", self.plan(self.one()).json["error"])

    def test_unsaved_edits_are_pointed_out(self):
        s = self.put(self.one(), mark="bin", clips=[dict(id=1, start=1, end=2, crop=None)])
        self.assertEqual(self.plan(s).json["files"][0]["unsaved"], 1)
        self.save(s)
        f = self.plan(s).json["files"][0]
        self.assertEqual((f["unsaved"], f["saves"]), (0, 1))

    def test_changes_after_the_question_stop_it(self):
        src = self.dir / "GX010001.MP4"
        for what in ("touched", "swapped", "unmarked", "save lost", "no"):
            with self.subTest(what):
                s = self.put(self.one(), mark="bin")
                saved = self.save(s)["file"]
                p = self.plan(s).json
                if what == "touched":
                    os.utime(src, (1, 1))
                elif what == "swapped":
                    shutil.copyfile(src, self.dir / "x")
                    os.replace(self.dir / "x", src)
                elif what == "unmarked":
                    self.put(s, mark="keep")
                elif what == "save lost":
                    os.remove(saved)
                else:
                    self.post("/api/bin/cancel")
                r = self.post("/api/bin/confirm", id=p["id"])
                self.assertTrue(r.status_code == 400 or len(r.json["failed"]) == 1 and not r.json["done"], r.data)
                self.assertTrue(src.exists())
                self.assertEqual(os.listdir(self.trash), [])

    def test_bin_failure_leaves_the_file(self):
        s = self.put(self.one(), mark="bin")
        p = self.plan(s).json
        with mock.patch.object(mac, "trash", side_effect=OSError("no Bin on this disk")):
            r = self.post("/api/bin/confirm", id=p["id"]).json
        self.assertIn("no Bin on this disk", r["failed"][0]["error"])
        self.assertTrue((self.dir / "GX010001.MP4").exists())

    def test_put_back_never_replaces(self):
        s = self.put(self.one(), mark="bin")
        self.post("/api/bin/confirm", id=self.plan(s).json["id"])
        with self.assertRaisesRegex(ValueError, "already a file"):
            (self.dir / "GX010001.MP4").write_bytes(b"new")
            mac.put_back(str(self.trash / "GX010001.MP4"), str(self.dir / "GX010001.MP4"))
        self.assertEqual((self.dir / "GX010001.MP4").read_bytes(), b"new")

    def test_new_footage_with_an_old_name_starts_fresh(self):
        self.put(self.one(), mark="bin")
        os.remove(self.dir / "GX010001.MP4")
        self.assertIsNone(self.one(seconds=3)["mark"])

    def test_failed_and_cancelled_saves_leave_nothing(self):
        s = self.one(seconds=4)
        job = app.load(s["id"])
        job["clips"][0].update(start=50, end=60)
        app.write_json(app.item_file(s["id"]), job)
        self.assertEqual(self.save(s)["state"], "failed")
        self.assertEqual([p for p in app.OUT.glob("*") if "part" in p.name], [])


if __name__ == "__main__":
    unittest.main()
