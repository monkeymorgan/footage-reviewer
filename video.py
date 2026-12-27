"""Video work. Opens sources read-only. The slow parts run as a separate process and print one JSON line per update.
  python video.py save job.json     python video.py small source out.mp4"""
import fcntl, json, os, signal, sys, time
from fractions import Fraction
import av, numpy as np
from av.codec.hwaccel import HWAccel
import core

RATE = 48000


def say(**k):
    print(json.dumps(k), flush=True)


def turn(f):
    """Quarter turns counter-clockwise that a player applies to show this frame upright."""
    return round((getattr(f, "rotation", 0) or 0) / 90) % 4


def full_range(f):
    return f.format.name.startswith("yuvj") or int(f.color_range) == 2


def probe(path):
    """What the page needs to know. Width and height are as shown, after any rotation the camera noted."""
    with av.open(str(path)) as c:
        if not c.streams.video:
            raise ValueError("no video in this file")
        v = c.streams.video[0]
        dur = float(v.duration * v.time_base) if v.duration else (c.duration or 0) / 1e6
        f = next(c.decode(v))
        k = turn(f)
        w, h = (f.height, f.width) if k % 2 else (f.width, f.height)
        return dict(duration=round(dur, 3), width=w, height=h, turn=k, fps=round(float(v.average_rate or v.guessed_rate or 30), 3),
                    codec=v.codec_context.name, hdr=int(f.color_trc) in (16, 18), audio=bool(c.streams.audio))


def open_video(path):
    try:
        c = av.open(path, hwaccel=HWAccel("videotoolbox"))
    except Exception:
        c = av.open(path)
    v = c.streams.video[0]
    v.thread_type = "AUTO"
    return c, v


def still(path, t, width):
    """One upright picture near t seconds, as a PIL image."""
    with av.open(str(path)) as c:
        v = c.streams.video[0]
        c.seek(int(max(0, t) / v.time_base), stream=v)
        f = next(c.decode(v))
        k = turn(f)
        w = width if k % 2 == 0 else round(width * f.width / f.height)
        img = f.reformat(width=core.even(w), height=core.even(w * f.height / f.width), format="rgb24").to_image()
        return img.rotate(90 * k, expand=True) if k else img


def picture(f, box, k, W, H):
    """Turn upright, crop, then scale one frame. NV12 in the normal video colour range that players expect."""
    r = 2 if full_range(f) else 1
    a = f.to_ndarray() if f.format.name == "nv12" else f.reformat(format="nv12", src_color_range=r, dst_color_range=r).to_ndarray()
    h, w = f.height, f.width
    Y, C = a[:h], a[h:].reshape(h // 2, w // 2, 2)
    if k:
        Y, C = np.rot90(Y, k), np.rot90(C, k)
    x, y, bw, bh = (box[n] for n in "xywh") if box else (0, 0, Y.shape[1] // 2 * 2, Y.shape[0] // 2 * 2)
    Y, C = Y[y:y + bh, x:x + bw], C[y // 2:(y + bh) // 2, x // 2:(x + bw) // 2]
    g = av.VideoFrame.from_ndarray(np.ascontiguousarray(np.vstack([Y, C.reshape(bh // 2, bw)])), format="nv12")
    if (bw, bh) != (W, H) or r == 2:
        g = g.reformat(width=W, height=H, format="nv12", src_color_range=r, dst_color_range=1, interpolation="AREA" if bw > W else "BICUBIC")
    return g


def read_audio(ca, a, start, need):
    """Exactly `need` stereo samples from `start` seconds, silence where the source has none."""
    out = np.zeros((2, need), np.float32)
    ca.seek(int(max(0, start - .2) / a.time_base), stream=a)
    rs = av.AudioResampler(format="fltp", layout="stereo", rate=RATE)
    s0 = round(start * RATE)
    for f in ca.decode(a):
        for g in rs.resample(f):
            at = round(g.time * RATE) - s0
            if at >= need:
                return out
            p = g.to_ndarray()
            lo, hi = max(0, -at), min(p.shape[1], need - at)
            if hi > lo:
                out[:, at + lo:at + hi] = p[:, lo:hi]
    return out


def export(src, out, start, end, box, k, W, H, mbps, codec="h264", sound=True):
    """Write one stretch of src, cropped and scaled, as one file at the source's frame rate."""
    c, v = open_video(src)
    fps = Fraction(v.average_rate or v.guessed_rate).limit_denominator(1001)
    ca = av.open(src)
    a = ca.streams.audio[0] if sound and ca.streams.audio else None
    o = av.open(out, "w", options={"movflags": "+faststart"})
    try:
        ov = o.add_stream(codec + "_videotoolbox", rate=fps, options={"profile": "high" if codec == "h264" else "main"})
        ov.width, ov.height, ov.pix_fmt, ov.bit_rate = W, H, "nv12", int(mbps * 1e6)
        ov.codec_context.time_base, ov.codec_context.gop_size = 1 / fps, max(1, round(fps))
        if codec == "hevc":
            ov.codec_context.codec_tag = "hvc1"          # QuickTime and Photos want this name
        for n in ("color_primaries", "color_trc", "colorspace", "color_range"):
            setattr(ov.codec_context, n, 1)
        cs = int(v.codec_context.colorspace)
        cs = ov.codec_context.colorspace = cs if cs in (5, 6, 9) else 1        # pixels are not converted, so keep the source's label
        if a:
            oa = o.add_stream("aac", rate=RATE, layout="stereo")
            oa.bit_rate = 192000
        first, n, said, peak = None, 0, time.time(), 0.0
        c.seek(int(start / v.time_base), stream=v)
        for f in c.decode(v):
            if f.time is None or f.time < start - .001:
                continue
            if f.time >= end - .001:
                break
            if first is None:
                first = f.time
            times = core.frame_step(round((f.time - first) * fps), n)
            if times:
                g = picture(f, box, k, W, H)
            for _ in range(times):
                g.pts, g.time_base, g.color_range, g.colorspace = n, 1 / fps, 1, cs
                for p in ov.encode(g):
                    o.mux(p)
                n += 1
            if time.time() - said > .4:
                said = time.time()
                say(progress=min(.99, float(n / fps) / (end - start)))
        if first is None:
            raise RuntimeError(f"no picture found at {start:.1f} s")
        if a:
            need, at = round(n * RATE / fps), 0
            while at < need:                          # half a minute at a time, so a long clip does not fill memory
                size = min(RATE * 30, need - at)
                pcm = read_audio(ca, a, first + at / RATE, size)
                peak = max(peak, float(np.abs(pcm).max(initial=0)))
                for j in range(0, size, 1024):
                    q = av.AudioFrame.from_ndarray(np.ascontiguousarray(pcm[:, j:j + 1024]), format="fltp", layout="stereo")
                    q.sample_rate, q.pts, q.time_base = RATE, at + j, Fraction(1, RATE)
                    for p in oa.encode(q):
                        o.mux(p)
                at += size
        for st in (ov, oa) if a else (ov,):
            for p in st.encode(None):
                o.mux(p)
    finally:
        o.close(); c.close(); ca.close()
    return dict(frames=n, fps=float(fps), peak=round(peak, 5), sound=bool(a))


def finish(part, final):
    """Push the bytes to the disk itself, then give the file its real name in one step."""
    with open(part, "rb+") as f:
        f.flush()
        os.fsync(f.fileno())
        try:
            fcntl.fcntl(f, fcntl.F_FULLFSYNC)
        except OSError:
            pass                       # not offered by every kind of disk; fsync has been done
    os.rename(part, final)


def verify(path, w, h, seconds, made):
    """Play a saved file from start to end and compare it with what was asked for. Raises ValueError if anything is off."""
    def need(ok, why):
        if not ok:
            raise ValueError(f"The saved file failed its check: {why}")
    try:
        with av.open(path, options={"err_detect": "explode"}) as c:
            v = c.streams.video[0]
            need((v.width, v.height) == (w, h), f"the picture is {v.width}x{v.height}, not {w}x{h}")
            v.thread_type = "AUTO"
            v.codec_context.options = {"err_detect": "explode"}
            n, last = 0, -1
            for g in c.decode(v):
                need(g.time > last and not g.is_corrupt, "damaged or out of order pictures")
                last, n = g.time, n + 1
            need(n == made["frames"], f"{n} pictures can be played, not {made['frames']}")
            need(abs(n / made["fps"] - seconds) <= 2 / made["fps"] + .15, f"it lasts {n / made['fps']:.1f} s, not {seconds:.1f} s")
        with av.open(path, options={"err_detect": "explode"}) as c:
            need(bool(c.streams.audio) == made["sound"], "the sound is missing")
            if made["sound"]:
                samples, peak = 0, 0.0
                for g in c.decode(c.streams.audio[0]):
                    samples += g.samples
                    peak = max(peak, float(np.abs(g.to_ndarray()).max(initial=0)))
                need(abs(samples / RATE - n / made["fps"]) < .1, "the sound has the wrong length")
                need(peak > 0 or made["peak"] < .002, "the sound is silent")
    except (av.FFmpegError, IndexError, OSError) as e:
        raise ValueError(f"The saved file failed its check: it can't be played all the way through ({e})")


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("Cancelled"))      # so a cancel removes the partial file
    if sys.argv[1] == "save":
        with open(sys.argv[2]) as f:
            j = json.load(f)
        out = j["out"]
    else:
        src, out = sys.argv[2:4]
        i = probe(src)
        k = min(1, 720 / min(i["width"], i["height"]))
        j = dict(source=src, start=0, end=i["duration"], crop=None, turn=i["turn"], w=core.even(i["width"] * k), h=core.even(i["height"] * k), mbps=5, codec="h264")
    part = out + ".part.mp4"
    try:
        made = export(j["source"], part, j["start"], j["end"], j["crop"], j["turn"], j["w"], j["h"], j["mbps"], j["codec"])
        if sys.argv[1] == "save":
            say(progress=.99, text="Checking")
            verify(part, j["w"], j["h"], j["end"] - j["start"], made)
        final = core.free_path(out)
        finish(part, final)
    except (ValueError, RuntimeError, av.FFmpegError, OSError) as e:
        sys.exit(str(e))
    finally:
        if os.path.exists(part):
            os.remove(part)
    say(file=str(final), bytes=os.path.getsize(final), width=j["w"], height=j["h"])


if __name__ == "__main__":
    main()
