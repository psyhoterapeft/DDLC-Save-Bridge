"""Read-only local Steam AutoCloud signals. Never write Steam's cache."""

import os
import re
import hashlib
from hashlib import sha256
from pathlib import Path


def roots():
    home = Path.home()
    if os.name == "nt":
        import winreg

        paths = [
            Path(os.getenv("PROGRAMFILES(X86)", "C:/Program Files (x86)")) / "Steam"
        ]
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"
            ) as key:
                paths.insert(0, Path(winreg.QueryValueEx(key, "SteamPath")[0]))
        except OSError:
            pass
        return paths
    return [
        home / ".steam/steam",
        home / ".local/share/Steam",
        home / ".var/app/com.valvesoftware.Steam/data/Steam",
    ]


def owner(folder):
    marker = folder / "steam_autocloud.vdf"
    if not marker.exists():
        return ""
    match = re.search(
        r'"accountid"\s+"(\d+)"', marker.read_text(errors="replace"), re.I
    )
    if not match:
        raise ValueError("Unrecognized Steam account marker.")
    return match[1]


def stamp(folder):
    """Fingerprint all applicable local indexes. Missing indexes are valid offline."""
    account = owner(folder)
    result = {"owner": account}
    if account:
        for root in roots():
            cache = root / "userdata" / account / "1388880/remotecache.vdf"
            if cache.is_file():
                result[str(cache.resolve())] = sha256(cache.read_bytes()).hexdigest()
    return result


def status(folder):
    state = stamp(folder)
    indexes = [Path(name) for name in state if name != "owner"]
    if not indexes:
        return "Cloud index unavailable. Check Steam sync manually."
    for cache in indexes:
        entries = re.findall(
            r'"[^"]*/(save_[^"/]+)"\s*\{([^{}]+)\}', cache.read_text(errors="replace")
        )
        if not entries:
            return "No cached Cloud entries. Check Steam sync manually."
        for name, block in entries:
            fields = dict(re.findall(r'"([^"]+)"\s+"([^"]*)"', block))
            if fields.get("syncstate") != "1":
                return "Steam reports pending changes. Wait for synchronization."
            if not (folder / name).is_file() or hashlib.sha1(
                (folder / name).read_bytes()
            ).hexdigest() != fields.get("sha"):
                return "Cloud index differs from local files. Check Steam before continuing."
    return "Local Steam index available. Remote state is not queried."
