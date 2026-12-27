"""Local review page for action cam footage. Listens on 127.0.0.1 only and never writes beside the footage."""
import atexit, hashlib, hmac, io, json, logging, os, re, secrets, shutil, signal, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import av
from flask import Flask, abort, jsonify, request, send_file
import core, mac, video

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("FOOTAGE_DATA", HERE / "data")).expanduser()
OUT = Path(os.environ.get("FOOTAGE_EXPORTS", HERE / "exports")).expanduser()
PORT = int(os.environ.get("PORT", 8780))
MAX_FILES, STILLS = 1000, 12
app = Flask(__name__, static_folder=str(HERE / "static"), static_url_path="/static")
lock = threading.RLock()
TOKEN = secrets.token_urlsafe(32)       # new each start; only our own page is given it
pending = None                          # the exact files a person has been asked about, waiting for their yes
jobs, wake, proc = [], threading.Condition(lock), None
still_slots = threading.Semaphore(3)


@app.before_request
def only_this_page():
    """Refuse other websites: a wrong Host name, or an action without this session's token."""
    if request.host not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
        abort(403)
    if request.method not in ("GET", "HEAD") and not hmac.compare_digest(request.headers.get("X-Token", "").encode(), TOKEN.encode()):
        return jsonify(error="The tool was restarted. Reload this page."), 403


@app.errorhandler(ValueError)
@app.errorhandler(KeyError)
@app.errorhandler(TypeError)
def bad(e):
    return jsonify(error=str(e)), 400


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{secrets.token_hex(4)}.tmp")
    tmp.write_text(json.dumps(value, indent=1))
    os.replace(tmp, path)


def read_json(path, default):
    return json.loads(path.read_text()) if path.exists() else default


# --- Videos. An id covers the path, size and time, because cards reuse names such as GX010001 for new footage.

def item_id(path, st):
    return hashlib.sha1(f"{path}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16]


def item_file(i):
    if not re.fullmatch(r"[0-9a-f]{16}", i):
        abort(404)
    return DATA / "items" / f"{i}.json"


def load(i):
    p = item_file(i)
    if not p.exists():
        abort(404)
    return json.loads(p.read_text())


def small_path(i):
    return DATA / "small" / f"{i}.mp4"


def describe(path, names):
    """The saved review of a video, or a new one. A file that can't be read is listed with the reason."""
    st = path.stat()
    i = item_id(path, st)
    p = item_file(i)
    if p.exists():
        s = json.loads(p.read_text())
    else:
        s = dict(id=i, path=str(path), name=path.name, size=st.st_size, taken=st.st_mtime, mark=None, saved={})
        try:
            s.update(video.probe(path))
            if s["duration"] <= 0:
                raise ValueError("it has no length, so the recording may be unfinished")
            s["clips"] = [dict(id=1, start=0, end=s["duration"], crop=None)]
        except (av.FFmpegError, ValueError, OSError, StopIteration) as e:
            return dict(s, error=f"Can't be read ({e})", clips=[], duration=0, companions=[])
        write_json(p, s)
    s["companions"] = [str(path.parent / n) for n in core.companions(path, names)]
    return s


def view(s):
    """A review as the page needs it, with each saved clip compared with its current trim and crop."""
    saved = {}
    for c in s["clips"]:
        e = s["saved"].get(str(c["id"]))
        if e and os.path.exists(e["file"]):
            saved[c["id"]] = dict(e, current=e["recipe"] == core.recipe(c, e["recipe"]["full"]))
    return dict(s, saved=saved, small=small_path(s["id"]).exists(), camera=bool(camera_copy(s)))


def camera_copy(s):
    """The camera's own small copy, if it is there and is the same recording."""
    for n in s.get("companions", []):
        if n.lower().endswith((".lrv", ".lrf")) and os.path.exists(n):
            if n not in copies:
                try:
                    i = video.probe(n)
                    copies[n] = abs(i["duration"] - s["duration"]) < 1 and abs(i["width"] / i["height"] - s["width"] / s["height"]) < .02
                except (av.FFmpegError, ValueError, OSError, StopIteration):
                    copies[n] = False
            if copies[n]:
                return n
    return None


copies = {}


def walk(top):
    """Videos in a folder and the folders inside it, skipping hidden ones, app libraries and our own saves."""
    out = []
    for d, dirs, names in os.walk(top):
        dirs[:] = sorted(n for n in dirs if not n.startswith(".") and not n.endswith(("library", ".app", ".theater")) and n not in ("node_modules", "__pycache__") and Path(d, n).resolve() not in (OUT.resolve(), DATA.resolve()))
        if len(Path(d).relative_to(top).parts) >= 4:
            dirs[:] = []
        for n in sorted(names):
            p = Path(d, n)
            if p.suffix.lower() in core.VIDEO and not n.startswith(".") and not p.is_symlink() and p.is_file():
                out.append((p, names))
    return out


@app.get("/")
def index():
    page = (HERE / "static/index.html").read_text().replace("SESSION_TOKEN", TOKEN)
    return page, 200, {"Cache-Control": "no-store", "X-Frame-Options": "DENY"}


@app.get("/api/start")
def start():
    return jsonify(folder=read_json(DATA / "settings.json", {}).get("folder"), cards=mac.cards(), exports=str(OUT))


@app.post("/api/choose")
def choose():
    return jsonify(folder=mac.choose_folder())


@app.post("/api/browse")
def browse():
    top = Path(request.json["path"].strip().strip("'\"")).expanduser().resolve()
    if top.is_file():
        top = top.parent
    try:
        os.listdir(top)
    except PermissionError:
        raise ValueError(f"macOS did not allow access to {top}. Allow Terminal in System Settings, Privacy & Security, Files and Folders.")
    except OSError:
        raise ValueError(f"Can't open {top}")
    found = walk(top)
    with ThreadPoolExecutor(6) as pool:
        items = list(pool.map(lambda f: view(describe(*f)), found[:MAX_FILES]))
    write_json(DATA / "settings.json", dict(folder=str(top)))
    gone = [b for b in read_json(DATA / "binned.json", []) if Path(b["path"]).is_relative_to(top)]
    return jsonify(folder=str(top), items=items, left_out=max(0, len(found) - MAX_FILES), binned=gone)


@app.put("/api/item/<i>")
def put_item(i):
    with lock:
        s = load(i)
        r = request.json
        if r["mark"] not in (None, "keep", "bin"):
            raise ValueError("bad mark")
        s.update(mark=r["mark"], clips=core.clean_clips(r["clips"], s["duration"], s["width"], s["height"]))
        write_json(item_file(i), s)
        return jsonify(view(with_companions(s)))


def with_companions(s):
    p = Path(s["path"])
    try:
        s["companions"] = [str(p.parent / n) for n in core.companions(p, os.listdir(p.parent))]
    except OSError:
        s["companions"] = []
    return s


@app.get("/video/<i>/<which>")
def play(i, which):
    s = with_companions(load(i))
    p = dict(original=s["path"], camera=camera_copy(s), small=small_path(i)).get(which)
    if not p or not os.path.exists(p):
        abort(404)
    return send_file(p, mimetype="video/mp4", conditional=True)


@app.get("/still/<i>/<int:n>")
def still(i, n):
    """Picture n of a strip of STILLS spread over the video, kept in data/ after the first time."""
    s = with_companions(load(i))
    if n >= STILLS:
        abort(404)
    p = DATA / "stills" / i / f"{n}.jpg"
    if not p.exists():
        src = small_path(i) if small_path(i).exists() else camera_copy(s) or s["path"]
        try:
            with still_slots:
                img = video.still(src, s["duration"] * (n + .5) / STILLS, 240 if s["width"] >= s["height"] else 136)
        except (av.FFmpegError, OSError, StopIteration):
            abort(404)
        p.parent.mkdir(parents=True, exist_ok=True)
        b = io.BytesIO()
        img.save(b, "JPEG", quality=80)
        tmp = p.with_suffix(f".{secrets.token_hex(4)}.tmp")
        tmp.write_bytes(b.getvalue())
        os.replace(tmp, p)
    return send_file(p, max_age=86400)


# --- Saves run one at a time in the background, so reviewing can carry on.

def job_view(j):
    return {k: j[k] for k in ("id", "item", "clip", "kind", "name", "state", "progress", "text", "error", "file")}


def add_job(kind, s, clip, spec):
    with lock:
        j = dict(id=secrets.token_hex(6), item=s["id"], clip=clip, kind=kind, name=s["name"], state="waiting", progress=0, text="", error=None, file=None, spec=spec, cancel=False)
        jobs.append(j)
        del jobs[:-200]
        wake.notify()
    return jsonify(job_view(j))


def busy(i):
    return any(j["item"] == i and j["state"] in ("waiting", "running") for j in jobs)


def run_job(j):
    global proc
    d = DATA / "jobs"
    d.mkdir(parents=True, exist_ok=True)
    spec, log, result = j["spec"], d / "last.log", None
    if j["kind"] == "save":
        OUT.mkdir(parents=True, exist_ok=True)
        write_json(d / "job.json", spec["job"])
        cmd = ["save", d / "job.json"]
    else:
        Path(spec["out"]).parent.mkdir(parents=True, exist_ok=True)
        cmd = ["small", spec["source"], spec["out"]]
    with open(log, "w") as err:
        with lock:
            if j["cancel"]:
                raise RuntimeError("Cancelled")
            p = proc = subprocess.Popen([sys.executable, str(HERE / "video.py"), *map(str, cmd)], stdout=subprocess.PIPE, stderr=err, text=True, start_new_session=True)
        for line in p.stdout:
            m = json.loads(line)
            result = m if "file" in m else result
            j.update(progress=m.get("progress", j["progress"]), text=m.get("text", j["text"]))
        p.stdout.close()
        code = p.wait()
        proc = None
    if j["cancel"]:
        raise RuntimeError("Cancelled")
    if code or not result:
        tail = [l for l in log.read_text().splitlines() if l.strip()][-1:]
        raise RuntimeError(tail[0][:300] if tail else "The save stopped without saying why")
    if j["kind"] == "save":
        with lock:
            s = load(j["item"])
            s["saved"][str(j["clip"])] = dict(file=result["file"], bytes=result["bytes"], width=result["width"], height=result["height"], recipe=spec["recipe"])
            write_json(item_file(j["item"]), s)
    j["file"] = result["file"]


def worker():
    while True:
        with lock:
            while not (j := next((j for j in jobs if j["state"] == "waiting"), None)):
                wake.wait()
            j["state"] = "running"
        try:
            run_job(j)
            j.update(state="done", progress=1)
        except Exception as e:
            j.update(state="failed", error=str(e))


def stop_proc():
    p = proc
    if p and p.poll() is None:
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


atexit.register(stop_proc)


@app.post("/api/save/<i>")
def save(i):
    s, r = load(i), request.json
    c = next((c for c in s["clips"] if c["id"] == r["clip"]), None)
    if not c:
        raise ValueError("That clip is gone")
    if not os.path.exists(s["path"]):
        raise ValueError("The original is not in its folder. If it is on a card, connect the card first.")
    full = bool(r.get("full"))
    w, h, mbps, codec = core.output(c["crop"], s["width"], s["height"], s["fps"], full)
    OUT.mkdir(parents=True, exist_ok=True)
    need, free = int((mbps + .2) * 1e6 / 8 * (c["end"] - c["start"]) * 1.25) + 100_000_000, shutil.disk_usage(OUT).free
    if free < need:
        raise ValueError(f"Not enough free space: this save needs about {need / 1e9:.1f} GB and {free / 1e9:.1f} GB is free.")
    out = OUT / f"{core.safe_name(Path(s['name']).stem)}_{core.stamp(c['start'])}.mp4"
    spec = dict(source=s["path"], out=str(out), start=c["start"], end=c["end"], crop=c["crop"], turn=s["turn"], w=w, h=h, mbps=mbps, codec=codec)
    return add_job("save", s, c["id"], dict(job=spec, recipe=core.recipe(c, full)))


@app.post("/api/small/<i>")
def make_small(i):
    s = load(i)
    if busy(i):
        raise ValueError("This video is already being worked on")
    return add_job("small", s, None, dict(source=s["path"], out=str(small_path(i))))


@app.get("/api/jobs")
def get_jobs():
    with lock:
        return jsonify([job_view(j) for j in jobs])


@app.post("/api/cancel")
def cancel():
    with lock:
        for j in jobs:
            if j["id"] == request.json["id"]:
                j["cancel"] = True
                if j["state"] == "waiting":
                    j.update(state="failed", error="Cancelled")
                elif j["state"] == "running":
                    stop_proc()
    return jsonify(ok=True)


# --- The Bin. Footage is touched in one place only: mac.bin_exact, called from bin_confirm. Nothing is ever deleted for good.

@app.post("/api/bin/plan")
def bin_plan():
    """List exactly what would go. The yes that follows covers these files, unchanged, and no others."""
    global pending
    files = []
    with lock:
        for i in dict.fromkeys(request.json["ids"]):
            s = with_companions(load(i))
            if s["mark"] != "bin":
                raise ValueError(f"{s['name']} is not marked for the Bin")
            if busy(i):
                raise ValueError(f"{s['name']} is still being saved. Wait for that first.")
            if not os.path.exists(s["path"]) or item_id(s["path"], os.stat(s["path"])) != i:
                raise ValueError(f"{s['name']} has changed or is no longer in its folder. Open the folder again.")
            v = view(s)
            edited = [c for c in s["clips"] if c["crop"] or c["start"] > 0 or c["end"] < s["duration"]]
            extra = [n for n in s["companions"] if not n.lower().endswith((".lrv", ".lrf")) or camera_copy(s) == n]
            files.append(dict(id=i, name=s["name"], path=s["path"], size=s["size"], duration=s["duration"], identity=mac.identity(s["path"]), clips=s["clips"],
                              saves=[e["file"] for e in v["saved"].values()], unsaved=sum(not v["saved"].get(c["id"], {}).get("current") for c in edited),
                              extra=[dict(path=n, identity=mac.identity(n)) for n in extra]))
        if not files:
            raise ValueError("Mark a video for the Bin first")
        pending = dict(id=secrets.token_hex(8), files=files)
    frees = 0
    for f in files:
        for p, k in [(f["path"], f["identity"])] + [(x["path"], x["identity"]) for x in f["extra"]]:
            b = mac.private_bytes(p)
            frees += k["size"] if b is None else b
    return jsonify(id=pending["id"], frees=frees, files=[dict(name=f["name"], path=f["path"], size=f["size"], duration=f["duration"], saves=len(f["saves"]), unsaved=f["unsaved"],
                                                              extra=[Path(x["path"]).name for x in f["extra"]]) for f in files])


@app.post("/api/bin/cancel")
def bin_cancel():
    global pending
    with lock:
        pending = None
    return jsonify(ok=True)


@app.post("/api/bin/confirm")
def bin_confirm():
    """The only place that moves footage, and only the files listed in the question that was just answered."""
    global pending
    done, failed = [], []
    with lock:
        p = pending
        if not p or p["id"] != request.json["id"]:
            raise ValueError("There is nothing waiting to be binned. Try again.")
        pending = None                          # one yes, one try
        log = read_json(DATA / "binned.json", [])
        for f in p["files"]:
            try:
                s = load(f["id"])
                if s["mark"] != "bin" or s["clips"] != f["clips"] or busy(f["id"]):
                    raise ValueError("Its review changed after you were asked, so it was left alone.")
                if any(not os.path.exists(e) for e in f["saves"]):
                    raise ValueError("A clip you saved from it has gone, so it was left alone.")
                entry = dict(id=f["id"], name=f["name"], path=f["path"], size=f["size"], when=time.strftime("%Y-%m-%d %H:%M"), where=mac.bin_exact(f["path"], f["identity"]), extra=[])
                log.append(entry)
                write_json(DATA / "binned.json", log)      # before anything else, so a crash can't lose track of it
                for x in f["extra"]:
                    try:
                        entry["extra"].append(dict(path=x["path"], where=mac.bin_exact(x["path"], x["identity"])))
                    except ValueError as e:
                        failed.append(dict(name=Path(x["path"]).name, error=str(e)))
                write_json(DATA / "binned.json", log)
                done.append(entry)
            except ValueError as e:
                failed.append(dict(name=f["name"], error=str(e)))
    return jsonify(done=done, failed=failed)


@app.post("/api/bin/back")
def bin_back():
    """Undo: move a video from the Bin to its folder, and take off its mark."""
    with lock:
        log = read_json(DATA / "binned.json", [])
        entry = next((b for b in reversed(log) if b["id"] == request.json["id"]), None)
        if not entry:
            raise ValueError("That video is not in the list of binned videos")
        if not os.path.exists(entry["path"]):    # it may already be back, through Finder
            mac.put_back(entry["where"], entry["path"])
        notes = []
        for x in entry["extra"]:
            try:
                if not os.path.exists(x["path"]):
                    mac.put_back(x["where"], x["path"])
            except ValueError as e:
                notes.append(f"{Path(x['path']).name}: {e}")
        log.remove(entry)
        write_json(DATA / "binned.json", log)
        s = load(entry["id"])
        s["mark"] = None
        write_json(item_file(entry["id"]), s)
    return jsonify(item=view(with_companions(s)), notes=notes)


@app.post("/api/reveal")
def reveal():
    """Show a saved clip, or the folder of saves, in Finder."""
    p = Path(request.json.get("path") or OUT).resolve()
    if p != OUT.resolve() and OUT.resolve() not in p.parents or not p.exists():
        raise ValueError("That file is no longer in the exports folder")
    subprocess.run(["open", *([] if p.is_dir() else ["-R"]), str(p)], check=False)
    return jsonify(ok=True)


@app.post("/api/open-bin")
def open_bin():
    subprocess.run(["open", str(Path.home() / ".Trash")], check=False)
    return jsonify(ok=True)


threading.Thread(target=worker, daemon=True).start()

if __name__ == "__main__":
    DATA.mkdir(parents=True, exist_ok=True)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    print(f"\n  Footage reviewer: http://127.0.0.1:{PORT}\n  Ctrl+C to stop\n", flush=True)
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    app.run("127.0.0.1", PORT, threaded=True)
