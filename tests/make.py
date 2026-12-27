"""Small generated videos for tests. No real footage is ever used."""
import struct
from fractions import Fraction
import av, numpy as np


def make(path, seconds=4, w=640, h=480, fps=25, turn=0, sound=True, codec="libx264", pix="yuv420p", full=False, matrix=1):
    """Four coloured corners (red, green, blue, white from top left, clockwise) and a brightness that rises with time."""
    with av.open(str(path), "w", format="mp4") as c:
        v = c.add_stream(codec, rate=fps, width=w, height=h, pix_fmt=pix, options={"g": str(fps)} | ({"x265-params": "log-level=none"} if codec == "libx265" else {}))
        v.codec_context.colorspace, v.codec_context.color_range = matrix, 2 if full else 1
        if sound:
            a = c.add_stream("aac", rate=48000, layout="stereo")
        for n in range(int(seconds * fps)):
            img = np.full((h, w, 3), 30 + int(150 * n / (seconds * fps)), np.uint8)
            for (y, x), col in zip(((0, 0), (0, 1), (1, 1), (1, 0)), ((230, 20, 20), (20, 200, 20), (20, 20, 230), (250, 250, 250))):
                img[y * h * 3 // 4:(y * 3 + 1) * h // 4, x * w * 3 // 4:(x * 3 + 1) * w // 4] = col
            f = av.VideoFrame.from_ndarray(img, format="rgb24")
            f = f.reformat(format=pix, dst_colorspace=matrix, dst_color_range=2 if full else 1)
            f.pts, f.time_base = n, Fraction(1, fps)
            c.mux(v.encode(f))
        c.mux(v.encode())
        if sound:
            t = np.arange(int(seconds * 48000)) / 48000
            tone = (np.sin(t * 440 * 2 * np.pi) * .2).astype(np.float32)
            for i in range(0, len(tone), 1024):
                f = av.AudioFrame.from_ndarray(np.stack([tone[i:i + 1024]] * 2), format="fltp", layout="stereo")
                f.sample_rate, f.pts, f.time_base = 48000, i, Fraction(1, 48000)
                c.mux(a.encode(f))
            c.mux(a.encode())
    if turn:                                   # degrees clockwise a player must turn it, written as a camera would
        m = {90: (0, 1, -1, 0), 180: (-1, 0, 0, -1), 270: (0, -1, 1, 0)}[turn]
        tx, ty = {90: (h, 0), 180: (w, h), 270: (0, w)}[turn]
        b = bytearray(path.read_bytes())
        at = b.index(b"tkhd") + 4 + 40
        b[at:at + 36] = struct.pack(">9i", m[0] << 16, m[1] << 16, 0, m[2] << 16, m[3] << 16, 0, tx << 16, ty << 16, 1 << 30)
        path.write_bytes(b)
