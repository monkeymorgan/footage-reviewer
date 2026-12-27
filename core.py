"""Names, trims, crops and sizes. No video libraries here, so it is quick to test."""
import math, re
from pathlib import Path

VIDEO = {".mp4", ".mov", ".m4v"}
MIN_CLIP = 0.2
MIN_SIDE = 64
SHAPES = {"16:9": (16, 9), "4:3": (4, 3), "1:1": (1, 1), "4:5": (4, 5), "9:16": (9, 16), "21:9": (21, 9)}


def companions(path, names):
    """The camera's own small copy and thumbnail for a video, picked by exact name from the names in its folder.
    GoPro: GX010123.MP4 -> GL010123.LRV, GX010123.THM.  DJI: DJI_1.MP4 -> DJI_1.LRF.  Insta360: VID_x.mp4 -> LRV_x.lrv."""
    stem = Path(path).stem.lower()
    stems = {stem}
    if re.fullmatch(r"g[xh]\d{6}", stem):
        stems.add("gl" + stem[2:])
    if stem.startswith("vid_"):
        stems.add("lrv_" + stem[4:])
    wanted = {s + ext for s in stems for ext in (".lrv", ".lrf")} | {stem + ".thm"}
    return sorted(n for n in names if n.lower() in wanted)


def even(v):
    return int(math.floor(v / 2 + .5)) * 2


def clean_crop(c, W, H):
    """A box inside the picture, on even pixels, in its shape. None means the whole picture."""
    if not c:
        return None
    shape = c.get("shape", "free")
    if shape not in SHAPES and shape not in ("original", "free"):
        raise ValueError("unknown crop shape")
    x, y, w, h = (float(c[k]) for k in "xywh")
    if not all(map(math.isfinite, (x, y, w, h))):
        raise ValueError("bad crop")
    top_w, top_h = W // 2 * 2, H // 2 * 2
    if shape == "free":
        w, h = (max(MIN_SIDE, min(v, top)) for v, top in ((w, top_w), (h, top_h)))
    else:
        a, b = SHAPES.get(shape) or (W, H)
        w = max(MIN_SIDE * max(1, a / b), min(w, top_w, top_h * a / b))
        h = w * b / a
    w, h = min(even(w), top_w), min(even(h), top_h)
    x, y = (max(0, min(even(v), top - side)) for v, top, side in ((x, top_w, w), (y, top_h, h)))
    if (w, h) == (top_w, top_h):
        return None
    return dict(x=x, y=y, w=w, h=h, shape=shape)


def clean_clips(clips, duration, W, H):
    """Check what the page sent and return only the fields it may set."""
    out, ids = [], set()
    for c in clips:
        i, s, e = int(c["id"]), float(c["start"]), float(c["end"])
        if not (math.isfinite(s) and math.isfinite(e)) or i in ids:
            raise ValueError("bad clip")
        ids.add(i)
        s = max(0.0, min(s, duration - MIN_CLIP))
        e = min(duration, max(s + MIN_CLIP, e))
        out.append(dict(id=i, start=round(s, 3), end=round(e, 3), crop=clean_crop(c.get("crop"), W, H)))
    if not out:
        raise ValueError("a video needs at least one clip")
    return out


def output(crop, W, H, fps, full=False):
    """(w, h, Mbit/s, codec) for a saved clip. The short side is 1080 at most, or every pixel of the crop when full. Never enlarged."""
    w, h = (crop["w"], crop["h"]) if crop else (W // 2 * 2, H // 2 * 2)
    if not full and min(w, h) > 1080:
        k = 1080 / min(w, h)
        w, h = even(w * k), even(h * k)
    mbps = 12 * w * h / (1920 * 1080) * max(1, fps / 30) ** .5
    return w, h, round(max(2, mbps), 2), "hevc" if full else "h264"


def recipe(clip, full):
    """Everything that decides what a saved clip contains, to tell when a save is out of date."""
    return dict(start=clip["start"], end=clip["end"], crop=clip["crop"], full=bool(full))


def frame_step(index, written):
    """How many output frames to write for a source frame at this position: 0 drops, 2+ fills a gap."""
    return max(0, index - written + 1)


def stamp(t):
    t = int(t)
    return (f"{t // 3600}h" if t >= 3600 else "") + f"{t % 3600 // 60:02d}m{t % 60:02d}s"


def safe_name(s):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-.") or "video"


def free_path(path):
    """Never overwrite an earlier save."""
    path, n = Path(path), 2
    out = path
    while out.exists():
        out = path.with_name(f"{path.stem}-{n}{path.suffix}")
        n += 1
    return out
