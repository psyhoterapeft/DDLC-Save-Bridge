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
import cloud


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


def backup(folder, source=None):
    """Always make a verified pre-write snapshot, even for a restore."""
    closed()
    cloud_state = cloud.stamp(folder)
    snapshot = fingerprint(folder)
    require("save_launcher.sav" in snapshot, "Choose an initialized Plus profile")
    base = data_dir() / "backups" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    (base / "plus").mkdir(parents=True, mode=0o700)
    for name in snapshot:
        shutil.copy2(folder / name, base / "plus" / name)
    if source is not None:
        (base / "original").mkdir()
        for f in (source, source.with_name("persistent")):
            shutil.copy2(f, base / "original" / f.name)
            require(
                f.read_bytes() == (base / "original" / f.name).read_bytes(),
                "Source backup mismatch",
            )
    require(
        fingerprint(base / "plus") == snapshot == fingerprint(folder),
        "Backup verification failed",
    )
    require(cloud_state == cloud.stamp(folder), "Steam changed during backup")
    manifest = dict(
        profile=str(folder.resolve()),
        cloud=cloud_state,
        files=snapshot,
        purpose="transfer" if source else "restore",
    )
    (base / "manifest.json").write_text(json.dumps(manifest), encoding="utf8")
    return base


def verified(base, folder):
    require(
        not base.is_symlink() and not (base / "plus").is_symlink(),
        "Invalid snapshot path",
    )
    meta = json.loads((base / "manifest.json").read_text(encoding="utf8"))
    require(
        meta["profile"] == str(folder.resolve())
        and meta["cloud"]["owner"] == cloud.owner(folder),
        "This snapshot belongs to another profile",
    )
    require(
        "save_launcher.sav" in meta["files"]
        and fingerprint(base / "plus") == meta["files"],
        "Backup checksum mismatch",
    )
    return meta


def snapshots(folder):
    for base in sorted((data_dir() / "backups").glob("*/manifest.json"), reverse=True):
        try:
            meta = json.loads(base.read_text(encoding="utf8"))
            if meta["profile"] == str(folder.resolve()) and meta["cloud"][
                "owner"
            ] == cloud.owner(folder):
                yield base.parent
        except (OSError, ValueError, TypeError, KeyError):
            continue


def commit(folder, before, changes, cloud_state):
    """Write the catalogue last. Undo only files still at our own written version."""
    current = fingerprint(before)
    expected = current.copy()
    written = []
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        pending = Path(tmp)
        for name, data in changes.items():
            require(
                name.startswith("save_") and Path(name).name == name, "Invalid filename"
            )
            if data is not None:
                with (pending / name).open("xb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())

        def check():
            closed()
            require(
                cloud.stamp(folder) == cloud_state,
                "Steam Cloud index changed. Start over.",
            )
            require(fingerprint(folder) == expected, "Profile changed. Start over.")

        try:
            check()
            for name in sorted(changes, key=lambda n: n == "save_launcher.sav"):
                check()
                target = folder / name
                if changes[name] is None:
                    os.replace(target, pending / name)
                    del expected[name]
                else:
                    if name in current:
                        os.replace(pending / name, target)
                    else:
                        os.link(pending / name, target)
                    expected[name] = sha256(changes[name]).hexdigest()
                written.append(name)
            check()
        except BaseException:
            for name in reversed(written):
                target = folder / name
                if fingerprint(folder).get(name) != expected.get(name):
                    continue
                if name in current:
                    shutil.copyfile(before / name, pending / name)
                    os.replace(pending / name, target)
                else:
                    target.unlink(missing_ok=True)
            raise


def restore(folder, base, expected):
    require(
        base.parent.resolve() == (data_dir() / "backups").resolve(),
        "Select a managed backup",
    )
    meta = verified(base, folder)
    require(
        expected == (fingerprint(folder), cloud.stamp(folder)),
        "Profile changed since confirmation",
    )
    undo = backup(folder)
    guard = verified(undo, folder)
    require(
        expected == (guard["files"], guard["cloud"]), "Profile changed during restore"
    )
    changes = {}
    for name in set(meta["files"]) | set(guard["files"]):
        if meta["files"].get(name) == guard["files"].get(name):
            continue
        if name in meta["files"]:
            data = (base / "plus" / name).read_bytes()
            require(
                sha256(data).hexdigest() == meta["files"][name],
                "Backup changed during restore",
            )
            changes[name] = data
        else:
            changes[name] = None
    commit(folder, undo / "plus", changes, guard["cloud"])
    return undo


def install(folder, staged, slot, before, additions=None):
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
    guard = verified(before.parent, folder)
    changes = {
        sav: (staged / sav).read_bytes(),
        png: (staged / png).read_bytes(),
        launcher: merged,
    }
    for key, blob in (additions or {}).items():
        require(
            key in ("save_persistent.sav", "save_text.sav"), "Unexpected profile export"
        )
        require(
            blob.startswith(b"\x00\x01\x00\x00") and len(blob) < 16 * 1024 * 1024,
            "Invalid profile export",
        )
        changes[key] = blob
    commit(folder, before, changes, guard["cloud"])
