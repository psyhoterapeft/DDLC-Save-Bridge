"""Prepare and run an isolated migration session on a local Steam installation."""

from hashlib import sha256
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from profile_io import backup, install, require, free_slots, data_dir
import cloud
from source import extract, index, write_job
from scripts import read_script, resolve, extras

ROOT = Path(__file__).resolve().parent
TITLE = "Doki Doki Literature Club Plus"
SAVE_ID = "DDLC-1454445547"
APP = "1388880"


def locations():
    home = Path.home()
    bases = cloud.roots()
    if os.name == "nt":
        original = [Path(os.environ["APPDATA"]) / "RenPy" / SAVE_ID]
        profile = (
            Path(os.environ["LOCALAPPDATA"]).parent
            / "LocalLow"
            / "Team Salvato"
            / TITLE
        )
    else:
        original = [home / ".renpy" / SAVE_ID]
        profile = None
    libraries = list(bases)
    for base in bases:
        vdf = base / "steamapps/libraryfolders.vdf"
        if vdf.is_file():
            for value in re.findall(
                r'"path"\s+"([^"]+)"', vdf.read_text(errors="replace")
            ):
                libraries.append(Path(value.replace("\\\\", "\\")))
    game = None
    for library in libraries:
        apps = library / "steamapps"
        if (apps / "common" / TITLE / (TITLE + ".exe")).is_file():
            game = apps / "common" / TITLE
        original.extend(
            [
                apps / "common" / "Doki Doki Literature Club" / "game/saves",
                apps
                / "compatdata/698780/pfx/drive_c/users/steamuser/AppData/Roaming/RenPy"
                / SAVE_ID,
            ]
        )
        path = (
            apps
            / "compatdata"
            / APP
            / "pfx/drive_c/users/steamuser/AppData/LocalLow/Team Salvato"
            / TITLE
        )
        if os.name != "nt" and (path / "save_launcher.sav").is_file():
            profile = path
    saves = {f.resolve() for d in original for f in d.glob("*.save")}
    return sorted(saves, key=lambda f: f.stat().st_mtime, reverse=True), game, profile


def build(game, folder):
    require(
        (game / (TITLE + ".exe")).is_file(), "Select the Plus folder containing the EXE"
    )
    require(not folder.is_relative_to(game.resolve()), "Invalid scratch location")
    require(shutil.which("dotnet"), "Install .NET 10 SDK")
    sdk = subprocess.check_output(["dotnet", "--list-sdks"], text=True)
    found = re.findall(r"^(10\.\S+) \[(.+?)\]", sdk, re.MULTILINE)
    require(found, "Install .NET 10 SDK")
    ver, base = found[-1]
    compiler = Path(base) / ver / "Roslyn/bincore/csc.dll"
    data = TITLE + "_Data"
    folder.mkdir()
    (folder / ".bridge-copy").touch()
    for part in ("UnityPlayer.dll", TITLE + ".exe", "UnityCrashHandler64.exe"):
        if (game / part).exists():
            shutil.copyfile(game / part, folder / part)
    for part in ("MonoBleedingEdge", data):
        shutil.copytree(game / part, folder / part, copy_function=shutil.copyfile)
    managed = folder / data / "Managed"
    refs = "mscorlib netstandard System System.Core UnityEngine.CoreModule UnityEngine UnityEngine.UI UnityPS DDLC SimpleExpressionEngine"
    subprocess.run(
        [
            "dotnet",
            str(compiler),
            "-nologo",
            "-nostdlib",
            "-target:library",
            "-out:" + str(managed / "BridgeRunner.dll"),
            *["-r:" + str(managed / (f + ".dll")) for f in refs.split()],
            str(ROOT / "engine/BridgeRunner.cs"),
        ],
        check=True,
    )
    subprocess.run(
        [
            "dotnet",
            "run",
            "--project",
            str(ROOT / "engine"),
            "-c",
            "Release",
            "--",
            str(folder),
        ],
        check=True,
    )


def launch(folder, profile):
    env = os.environ.copy()
    exe = folder / (TITLE + ".exe")
    args = [
        str(exe),
        "-screen-fullscreen",
        "0",
        "-screen-width",
        "1152",
        "-screen-height",
        "648",
        "-logFile",
        "bridge.log",
    ]
    if os.name != "nt":
        prefix = next((x for x in profile.resolve().parents if x.name == "pfx"), None)
        require(
            prefix and (prefix / "system.reg").exists(),
            "Choose a Proton profile in compatdata",
        )
        config = (
            (prefix.parent / "config_info").read_text(errors="replace").splitlines()
        )
        bins = [
            Path(x.split("/files/")[0]) / "files/bin" for x in config if "/files/" in x
        ]
        wine = next(
            (d / n for d in bins for n in ("wine64", "wine") if (d / n).is_file()), None
        )
        require(wine, "Cannot find the Proton runtime in config_info")
        clone = folder.parent / "prefix"
        shutil.copytree(prefix, clone, symlinks=True, copy_function=shutil.copyfile)
        env.update(
            WINEPREFIX=str(clone),
            WINEDEBUG="-all",
            WINEDLLOVERRIDES="winemenubuilder.exe=d;d3d11,dxgi=n,b",
        )
        args = [str(wine), exe.name, *args[1:]]
    return subprocess.Popen(args, cwd=folder, env=env)


def find_archive(game):
    if game:
        path = Path(game).parent / "Doki Doki Literature Club" / "game" / "scripts.rpa"
        if path.is_file():
            return path
    return None


def slot_digest(staged, slot):
    return tuple(
        sha256((staged / name).read_bytes()).digest()
        for name in (f"save_{slot}.sav", f"save_screenshot_{slot}.png")
    )


def convert(
    source, game, profile, baseline, slot, guided, archive, flags, read, notify, confirm
):
    job, query = extract(source)
    if cloud.status(profile).startswith("Steam reports"):
        raise ValueError(cloud.status(profile))
    if job["act"] != 0 and not guided:
        raise ValueError("Select guided replay and a matching Plus baseline.")
    require(slot in free_slots(profile), "Select an empty slot")
    require(
        baseline != slot and (profile / f"save_{baseline}.sav").is_file(),
        "Choose an existing Plus baseline",
    )
    require(1 <= slot < 54, "Choose a free manual slot")
    if read or job["choice"]:
        require(archive and archive.is_file(), "Select the original scripts.rpa")
    if flags:
        require(
            job["act"] == 0 and len(job["clear"]) == 10,
            "Shared flags need an initial profile.",
        )
    script = read_script(archive) if archive and archive.is_file() else None
    base = backup(profile, source)
    job, query = extract(base / "original" / source.name)
    notify("Backup • " + str(base))
    scratch = data_dir() / "sessions"
    scratch.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="session-", dir=scratch, ignore_cleanup_errors=True
    ) as tmp:
        folder = Path(tmp).resolve() / "session"
        notify("Preparing local copy…")
        build(game, folder)
        staged = folder / "profile"
        shutil.copytree(base / "plus", staged)
        notify(
            "In the copy, sign in to the in-game desktop and open DDLC. Wait at its main menu."
        )
        proc = launch(folder, profile)
        sent = False
        last = ""
        verified_slot = None
        try:
            while proc.poll() is None:
                time.sleep(0.35)
                report = folder / "status"
                if not report.exists():
                    continue
                try:
                    state = report.read_text(encoding="utf-8-sig").strip()
                except PermissionError:
                    continue
                if not state or state == last:
                    continue
                last = state
                if state.startswith("failed"):
                    raise ValueError(state.splitlines()[0])
                if state == "indexed" and not sent:
                    target, exact, links = resolve(
                        list(index(folder / "index")), job, query, script
                    )
                    count = extras(folder, job, links, flags, read)
                    if not exact and not confirm(
                        "Translation differs. Does this match the saved line?\n\n"
                        + query[2]
                        + "\n\n"
                        + target.text
                    ):
                        raise ValueError("Match declined")
                    write_job(folder, job, target, baseline, slot, guided)
                    sent = True
                elif state == "complete":
                    verified_slot = slot_digest(staged, slot)
                    notify(
                        "Slot created. Check the scene, then quit the copy normally to continue."
                    )
                elif state == "replaying":
                    notify(
                        "Replaying. Repeat your original choices if the game stops at a menu."
                    )
                else:
                    notify(state)
            require(
                sent and verified_slot,
                "Session closed before a verified match. Live profile unchanged.",
            )
            require(
                verified_slot == slot_digest(staged, slot),
                "Verified slot changed during preview. Start over.",
            )
            additions = {}
            summary = ""
            if flags:
                additions["save_persistent.sav"] = (folder / "flags.sav").read_bytes()
                summary += "\nMerge earlier scene and tutorial flags across the original profile."
            if read:
                additions["save_text.sav"] = (folder / "read.sav").read_bytes()
                summary += f"\nMerge {count} matched lines from the original profile’s read history."
            if additions:
                summary += "\nThese changes affect all slots and can include progress beyond the selected save."
            if confirm(
                f"Install the staged save on page {slot // 6 + 1}, cell {slot % 6 + 1}"
                + "?"
                + summary
                + "\nBackup: "
                + str(base)
            ):
                install(profile, staged, slot, base / "plus", additions)
                notify("Installed. Backup • " + str(base))
            else:
                notify("Cancelled. No changes.")
        except Exception as exc:
            if proc.poll() is None:
                notify(f"{exc} • Close the temporary game to finish. No live changes.")
                proc.wait()
            raise
