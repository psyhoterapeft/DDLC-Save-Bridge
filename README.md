# DDLC Save Bridge

Experimental desktop tool for transferring dialogue saves and supported choice checkpoints from the original **Doki Doki Literature Club!** to the Steam edition of **DDLC Plus!**. Runs locally with your own installation. The app creates a new manual slot and asks for approval before changing your Plus profile.

**Alpha.** A transfer can fail if the two editions disagree about a script label, translation, scene order or available choices. Coverage varies by scene. Keep your original saves.

## Compatibility

| Component | Support |
| --- | --- |
| Source | Ren’Py 6.99, dialogue save or supported choice autosave with its matching `persistent` |
| Destination | Steam Windows build 10766092, Unity 2019.4.20f1. Two managed assembly hashes must match. |
| Linux | Local testing with native Steam, CachyOS Proton and Russian dialogue |
| Windows | Native launcher and profile discovery implemented. Full game testing pending. |
| Routes | Automatic chapter entry during the initial playthrough. Guided replay from an earlier Plus save in the same chapter for other paths. |
| Exclusions | Side stories, ambiguous menus, minigames, modded builds, changing the profile’s playthrough |

The app transfers the slot name, mapped story choices, poem winners, appeal values and the reconstructed dialogue position. It keeps the destination’s global player name. By default it leaves shared flags and read history alone. It does not import achievements or collections. Global story state can therefore differ from the original. It does not import Ren’Py rollback history or every selected poem word.

### What has been tested

In a temporary copy under Proton, three Russian-language original checkpoints matched in different chapters. Two matches required comparing translations. The runner also reached and reloaded test positions for the Natsuki, Sayori and Yuri branches using real or synthetic state. These checks cover individual checkpoints only. A choice autosave also reopened with its menu visible and no answer selected. Full playthroughs and later chapters remain unverified. The Windows CI job checks Python, the GUI and the C# preparation project without launching a game.

## Run from source

Use Python 3.12 and the .NET 10 **SDK**. Allow space for a temporary Plus installation and, on Linux, a copy of the Proton prefix. Initial package installation and NuGet restore require internet access. Start Plus through Steam once, make a dialogue save, and exit. Use the same language as the original.

### Quick start in any shell

Run these commands **one line at a time**. If you already downloaded the ZIP, extract it, open a terminal in the folder containing `bridge.py` and skip the first two lines.

```text
git clone https://github.com/psyhoterapeft/DDLC-Save-Bridge.git
cd DDLC-Save-Bridge
```

With [uv](https://docs.astral.sh/uv/getting-started/installation/) installed, the same command starts Bridge on Linux and Windows. It also works on subsequent launches. No environment activation is needed.

```text
uv run --python 3.12 --with-requirements requirements.txt bridge.py
```

| Terminal shell | Which command to use |
| --- | --- |
| Linux Bash, Fish, Zsh, sh, Dash, Ksh, Tcsh | The `uv` command above or the Bash launcher below |
| Linux Nushell or PowerShell | The same `uv` command or the Bash launcher |
| Windows PowerShell, PowerShell 7 or Command Prompt (cmd.exe) | The same `uv` command or the Windows setup below |
| Windows Git Bash or Nushell | The same `uv` command with native Windows uv |

For a native Windows Steam installation, run Bridge on Windows. The Linux instructions target Steam with Proton.

### Linux launcher, including Fish

From the repository folder, run this single command. It uses the repository’s `.venv` if present or falls back to `uv`. Bash must be installed.

```text
bash ./Start-DDLC-Save-Bridge.sh
```

From another directory, quote the full path, especially if it contains spaces. Replace the example path with yours.

```text
bash "/path/to/DDLC-Save-Bridge/Start-DDLC-Save-Bridge.sh"
```

**Fish reports “Unsupported use of '='”** when it tries to interpret Bash assignments. Press Ctrl+C to cancel unfinished input, then run the single `bash` command above. Do not paste the script contents or use `source`. Your default shell can stay unchanged.

### Windows setup without uv

Run in PowerShell or Command Prompt from the repository folder. The first two commands prepare the environment. Repeat only the last line to launch again.

```text
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe bridge.py
```

In Git Bash with the Windows Python launcher, use `py -3.12 -m venv .venv` and replace `.\.venv\Scripts\python.exe` with `./.venv/Scripts/python.exe` in both commands.

### Linux setup without uv

Run from the repository folder. If your Python 3.12 executable is called `python3`, use that name in the first command. Repeat only the last line to launch again.

```text
python3.12 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
./.venv/bin/python bridge.py
```

The Qt interface requires EGL, OpenGL and libxkbcommon (on Ubuntu, install `libegl1 libgl1 libxkbcommon0 libdbus-1-3`). Use a desktop session with working Vulkan and a Proton runtime that can launch its Wine binary outside Steam. Flatpak and custom containers may require manual path selection or may fail.

## Transfer

1. Close both games. Wait for Steam Cloud to finish. Avoid playing on another device during migration.
2. Select an original save, the directory containing the Plus executable, and the Plus profile containing `save_launcher.sav`. If auto-detection fails, use Browse.
3. Pick a Plus dialogue save as the baseline and an empty destination cell. Automatic mode works best with an early baseline from the same playthrough. For guided mode choose an earlier save on the same path in the same chapter.
4. Click **Back up and prepare transfer**. In the temporary game, open DDLC from the in-game desktop and wait at the main menu. If the translations differ, compare the two lines in Bridge before approving. Repeat the original choices if the game stops at a choice.
5. The runner checks the block, line offset and text ID or unselected menu, then saves and reloads the slot. Leave the target menu unanswered and do not overwrite the new slot during preview. Check the scene and quit the temporary game normally. Approve installation in Bridge only if the scene is correct.
6. Start the regular game through Steam and verify the new cell. If Steam reports a conflict, compare the timestamps and keep your backup until you know which copy to use.

A mismatch aborts the transfer. Try a nearby manual save, or use guided mode. Replay can display dialogue on the wrong path before a mismatch is detected.

### Choice saves and optional profile data · 0.3.0

Select the original game’s local `game/scripts.rpa` for choice saves, read history or additional translation matching. It is optional for ordinary dialogue. The bridge checks the menu’s original script node, preceding dialogue, block and number of options. A unique structural match can still be wrong. Check the visible options before installing.

**Merge profile data** starts with both boxes off. Leave them off to limit installation to the new slot, screenshot and catalogue. These settings affect **every slot** and can include progress made after the selected save.

- **Matched read history** adds a subset of previously read lines to skip history. Matching uses unique text and speaker pairs within a block or aligned speaker sequences with no conflicting text anchors. Translation differences can cause missed or incorrect matches.
- **Earlier scene and tutorial flags** merges the first nine scene markers and two tutorial flags on compatible initial profiles. It never advances the playthrough counter. Shared flags can affect later game behavior.

The preview process exports these changes before replay. If either option is enabled, review the installation summary carefully. Restore the entire backup to undo shared changes.

## Files and recovery

Backups are stored under `%LOCALAPPDATA%\DDLC-Save-Bridge\backups` or `$XDG_DATA_HOME/DDLC-Save-Bridge/backups` (normally `~/.local/share/DDLC-Save-Bridge/backups`). Each timestamped folder contains the selected source and persistent plus a copy of the destination's `save_*` files.

To undo a transfer, wait for synchronization and exit Steam. Move **all current** Plus `save_*` files outside the profile for safekeeping. Copy the backup's `plus/save_*` files into the profile. This restores the whole earlier snapshot, including its slot catalogue. Retain the newer snapshot if you have played since the transfer.

## Implementation and privacy

Python maps old pickle classes to local records and compares dialogue within a matching script label using the speaker and recent context. Only use trusted personal saves and an unmodified local game. The format readers and the game’s own deserializer are not a security sandbox.

The C# preparation step instruments disposable copies of local managed assemblies using Mono.Cecil. Save I/O goes to a scratch profile, Steam callbacks are disabled in that process, and the game generates its own save and thumbnail. The installer checks the profile fingerprint, creates two new files exclusively and atomically replaces the launcher catalogue. It leaves Steam metadata alone. Scratch data under `sessions` may remain after a crash. Remove it only when the temporary game has exited.

No game files, scripts, dialogue tables or player saves are bundled. Never attach these to public issues. Share only OS, game build, transfer mode, and a redacted error.

## Development

Run `python -m unittest -v` and `dotnet build engine -c Release`. CI uses synthetic fixtures. The in-game runner compiles separately against a local installation. A successful CI job does not establish in-game compatibility.

Unofficial community project. MIT license for the original bridge code only.

### Recovery and Cloud checks · 0.2.0

Choose **Profile backups → Restore…** to review how many files would be restored or removed. Each managed snapshot is bound to the profile path and Steam account marker. The app verifies SHA-256 checksums, takes a fresh undo snapshot before restoring, and refuses a changed profile. Earlier snapshots without a manifest require the manual recovery procedure above.

The Cloud indicator reads local Steam indexes only. It cannot see another computer's unsynced work. Close the game and let Steam finish syncing. Changes to the local index during a transfer abort installation. The app never edits Steam metadata. Transactions publish the catalogue last and attempt rollback on write errors. A power loss can still require manual recovery.
