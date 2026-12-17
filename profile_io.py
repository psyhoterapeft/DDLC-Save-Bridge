"""Transactional installation of a freshly generated local slot."""

import gzip
import json
import os
import shutil
import tempfile
from datetime import datetime
from hashlib import sha256
from pathlib import Path

import psutil


def require(condition, message):
    if not condition:
        raise ValueError(message)


def varint(n):
    buf = bytearray()
    while n >= 128:
        buf.append(128 | n & 127)
        n >>= 7
    return bytes(buf + bytes([n]))


def catalogue(blob):
    start = blob.index(b'{"Entries":[')
    obj, end = json.JSONDecoder().raw_decode(
        blob[start:].decode("utf8", "surrogateescape")
    )
    data = blob[
        start : start
        + len(blob[start:].decode("utf8", "surrogateescape")[:end].encode())
    ]
    header = varint(len(data))
    require(
        blob[start - len(header) : start] == header and data.endswith(b"]}"),
        "Unknown launcher format",
    )
    return blob[: start - len(header)], data, blob[start + len(data) :], obj["Entries"]


def merge(original, staged, slot):
    require(1 <= slot < 54, "Invalid manual slot")
    name = f"save_{slot}.sav"
    pre, data, post, old = catalogue(original)
    entries = catalogue(staged)[3]
    require(not any(e["Path"] == name for e in old), "Slot already registered")
    added = [e for e in entries if e["Path"] == name and e["Visible"]]
    require(len(added) == 1, "Runner did not register a unique slot")
    item = json.dumps(added[0], separators=(",", ":"), ensure_ascii=False).encode()
    result = data[:-2] + (b"," if old else b"") + item + b"]}"
    require(
        json.loads(result)["Entries"] == old + added, "Catalogue verification failed"
    )
    return pre + varint(len(result)) + result + post


def closed():
    for process in psutil.process_iter(["name"]):
        if (process.info["name"] or "").lower().startswith("doki doki liter"):
            raise RuntimeError(
                "Close DDLC Plus and wait for Steam Cloud before continuing."
            )


def fingerprint(folder):
    result = {}
    for path in folder.glob("save_*"):
        require(path.is_file() and not path.is_symlink(), "Unsupported profile entry")
        result[path.name] = sha256(path.read_bytes()).hexdigest()
    return result


def free_slots(folder):
    registered = {
        e["Path"] for e in catalogue((folder / "save_launcher.sav").read_bytes())[3]
    }
    return [
        i
        for i in range(1, 54)
        if f"save_{i}.sav" not in registered
        and not (folder / f"save_{i}.sav").exists()
        and not (folder / f"save_screenshot_{i}.png").exists()
    ]


def data_dir():
    if os.name == "nt":
        root = Path(os.environ["LOCALAPPDATA"])
    else:
        root = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return root / "DDLC-Save-Bridge"


def backup(folder, source):
    closed()
    snapshot = fingerprint(folder)
    base = data_dir() / "backups" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    (base / "plus").mkdir(parents=True, mode=0o700)
    (base / "original").mkdir()
    for name in snapshot:
        shutil.copy2(folder / name, base / "plus" / name)
    require(fingerprint(base / "plus") == snapshot, "Backup verification failed")
    for f in (source, source.with_name("persistent")):
        shutil.copy2(f, base / "original" / f.name)
        require(
            f.read_bytes() == (base / "original" / f.name).read_bytes(),
            "Source backup mismatch",
        )
    return base


def install(folder, staged, slot, before):
    closed()
    snapshot = fingerprint(before)
    require(
        fingerprint(folder) == snapshot and slot in free_slots(folder),
        "Profile changed. Start over.",
    )
    sav = f"save_{slot}.sav"
    png = f"save_screenshot_{slot}.png"
    launcher = "save_launcher.sav"
    with gzip.open(staged / sav) as archive:
        content = archive.read(32 * 1024 * 1024)
        require(
            content.startswith(b"\x00\x01\x00\x00") and not archive.read(1),
            "Invalid slot",
        )
    require(
        (staged / png).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"),
        "Invalid screenshot",
    )
    merged = merge(
        (before / launcher).read_bytes(), (staged / launcher).read_bytes(), slot
    )
    made = []
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        pending = Path(tmp) / launcher
        pending.write_bytes(merged)
        try:
            for name in (sav, png):
                with (folder / name).open("xb") as dest:
                    made.append(name)
                    dest.write((staged / name).read_bytes())
                    dest.flush()
                    os.fsync(dest.fileno())
                require(
                    (folder / name).read_bytes() == (staged / name).read_bytes(),
                    "Write verification failed",
                )
            closed()
            require(
                fingerprint(folder)
                == dict(
                    snapshot,
                    **{n: sha256((staged / n).read_bytes()).hexdigest() for n in made},
                ),
                "Concurrent profile change",
            )
            os.replace(pending, folder / launcher)
        except BaseException:
            for name in made:
                (folder / name).unlink(missing_ok=True)
            raise
