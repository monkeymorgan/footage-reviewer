"""Small macOS jobs: identify a file, measure what binning it would free, move it to the Bin and put it back."""
import ctypes, json, os, struct, subprocess


def identity(path):
    s = os.stat(path)
    return dict(dev=s.st_dev, ino=s.st_ino, size=s.st_size, mtime=s.st_mtime_ns)


class _Attrs(ctypes.Structure):
    _fields_ = [("count", ctypes.c_ushort), ("pad", ctypes.c_ushort)] + [(n, ctypes.c_uint32) for n in ("common", "vol", "dir", "file", "fork")]


def private_bytes(path):
    """Bytes on disk used by this file alone, so not shared with a copy. None when macOS cannot say."""
    try:
        if os.stat(path).st_nlink > 1:
            return 0
        want, buf = _Attrs(5, 0, 0, 0, 0, 0, 0x8), ctypes.create_string_buffer(64)      # ATTR_CMNEXT_PRIVATESIZE
        if ctypes.CDLL(None).getattrlist(os.fsencode(path), ctypes.byref(want), buf, ctypes.c_size_t(64), ctypes.c_uint32(0x20)):
            return None
        length, size = struct.unpack_from("<Iq", buf.raw)
        return size if length == 12 and size >= 0 else None
    except (OSError, AttributeError):
        return None


TRASH = """ObjC.import('Foundation')
function run(a) {
  const u = $.NSURL.fileURLWithPath($(a[0])), o = $(), e = $()
  const ok = $.NSFileManager.defaultManager.trashItemAtURLResultingItemURLError(u, o, e)
  return JSON.stringify(ok ? { path: o.isNil() ? null : ObjC.unwrap(o.path) } : { error: ObjC.unwrap(e.localizedDescription) })
}"""


def trash(path):
    """Move one file to the Bin and return where it went. There is no fallback to deleting."""
    r = subprocess.run(["osascript", "-l", "JavaScript", "-e", TRASH, str(path)], capture_output=True, text=True, timeout=120)
    try:
        out = json.loads(r.stdout)
    except ValueError:
        raise OSError(r.stderr.strip()[:300] or "macOS gave no answer")
    if "error" in out:
        raise OSError(out["error"])
    return out["path"]


def same_file(now, expected):
    """Memory cards (exFAT, FAT) can give a file a new inode when it moves, so size and time also settle it."""
    return now["ino"] == expected["ino"] or (now["size"], now["mtime"]) == (expected["size"], expected["mtime"])


def bin_exact(path, expected, mover=None):
    """Bin the file only if it is still exactly the one expected; check that the right file went, or put it back."""
    path = str(path)
    try:
        changed = os.path.islink(path) or identity(path) != expected
    except OSError:
        raise ValueError("It is no longer in its folder. Nothing was moved.")
    if changed:
        raise ValueError("It changed after you were asked, so it was left alone.")
    try:
        where = (mover or trash)(path)
    except (OSError, subprocess.SubprocessError) as e:
        state = "It was left where it is." if os.path.exists(path) else "It is no longer in its folder: look in the Bin."
        raise ValueError(f"It could not be moved to the Bin ({e}). {state}")
    if os.path.exists(path):
        raise ValueError("macOS did not move it to the Bin. It is still in its folder.")
    try:
        same = where is None or same_file(identity(where), expected)
    except OSError:
        same = True                              # the Bin may not be readable from here
    if not same:
        os.rename(where, path)
        raise ValueError("The file changed at the last moment, so it was put back.")
    return where


def put_back(where, path):
    """Move a file from the Bin to where it was. Never replaces a file."""
    if os.path.lexists(path):
        raise ValueError(f"There is already a file at {path}, so nothing was moved.")
    if not os.path.isdir(os.path.dirname(path)):
        raise ValueError(f"The folder {os.path.dirname(path)} is not there. If it was on a card, connect the card first.")
    try:
        os.rename(where, path)
    except FileNotFoundError:
        raise ValueError("It is no longer in the Bin.")
    except (OSError, TypeError):
        raise ValueError("macOS did not let this tool take it out of the Bin. Open the Bin, right-click the file and choose Put Back.")


def choose_folder():
    """The normal macOS folder picker. None when cancelled."""
    r = subprocess.run(["osascript", "-e", "activate", "-e", 'POSIX path of (choose folder with prompt "Choose the folder with your footage")'],
                       capture_output=True, text=True)
    return r.stdout.strip() or None


def cards():
    """Connected cards and drives that have a camera folder."""
    out = []
    try:
        for n in sorted(os.listdir("/Volumes")):
            p = f"/Volumes/{n}/DCIM"
            if not os.path.islink(f"/Volumes/{n}") and os.path.isdir(p):
                out.append(dict(name=n, path=p))
    except OSError:
        pass
    return out
