"""Optional local Ren'Py 6 RPC2 metadata for choice and read-history matching."""

from collections import defaultdict, Counter
from dataclasses import dataclass
import re
import struct
import zlib

from source import LIMIT, decode, normalize, label_of, Record


@dataclass(frozen=True)
class Speech:
    identifier: str
    speaker: str
    text: str


@dataclass
class Script:
    lines: dict
    menus: dict


def inflate(data):
    stream = zlib.decompressobj()
    raw = stream.decompress(data, LIMIT + 1)
    if len(raw) > LIMIT or not stream.eof:
        raise ValueError("Invalid compressed script")
    return raw


def blocks(path):
    """Read only script entries from the standard local archive. Never extract paths."""
    with path.open("rb") as file:
        magic, offset, key = file.readline(100).split()
        if magic != b"RPA-3.0" or path.stat().st_size > 64 * 1024 * 1024:
            raise ValueError("Unsupported script archive")
        file.seek(int(offset, 16))
        table = decode(inflate(file.read(LIMIT)), binary=True)
        budget = 128 * 1024 * 1024
        for name, spans in table.items():
            if not re.fullmatch(rb"script[\w-]*\.rpyc", name):
                continue
            if len(spans) != 1:
                continue
            pos, length, first = spans[0]
            file.seek(pos ^ int(key, 16))
            length ^= int(key, 16)
            if not 0 < length < LIMIT:
                raise ValueError("Invalid script size")
            data = first + file.read(length)
            if not data.startswith(b"RENPY RPC2"):
                continue
            for i in range(10, min(len(data) - 11, 130), 12):
                slot, off, size = struct.unpack_from("<III", data, i)
                if slot == 0:
                    break
                if slot == 2:
                    raw = inflate(data[off : off + size])
                    budget -= len(raw)
                    if budget < 0:
                        raise ValueError("Excessive script data")
                    yield decode(raw)[1]
                    break


def read_script(path):
    speech = defaultdict(list)
    choices = {}
    for tree in blocks(path):
        todo = list(reversed(tree))
        seen = set()
        while todo:
            node = todo.pop()
            if id(node) in seen:
                continue
            seen.add(id(node))
            if isinstance(node, (tuple, list)):
                todo.extend(reversed(node))
                continue
            if not isinstance(node, Record):
                continue
            info = vars(node)
            if info.get("identifier") and not info.get("language"):
                key = info["identifier"]
                label = label_of(key)
                for say in info.get("block", []):
                    if label and hasattr(say, "what"):
                        speech[label].append(
                            Speech(key, getattr(say, "who", None) or "", say.what)
                        )
            if isinstance(info.get("items"), list) and isinstance(
                info.get("name"), tuple
            ):
                options = [
                    item
                    for item in info["items"]
                    if len(item) == 3 and item[2] is not None
                ]
                if options:
                    choices[info["name"]] = len(options)
            for attr in ("block", "entries", "items"):
                if attr in info:
                    todo.append(info[attr])
    return Script(dict(speech), choices)


def mapping(script, lines):
    """Accept an aligned block or a unique exact text/speaker pair within it."""
    grouped = defaultdict(list)
    for line in lines:
        if line.tag != "@menu":
            grouped[line.block].append(line)
    found = {}
    for label, src in script.lines.items():
        dest = grouped.get(label, [])
        key = lambda tag, text: (tag, normalize(text))
        keys = [key(x.tag, x.text) for x in dest]
        unique = Counter(keys)
        lookup = dict(zip(keys, dest))
        older = Counter(key(x.speaker, x.text) for x in src)
        aligned = len(src) >= 5 and [x.speaker for x in src] == [x.tag for x in dest]
        if aligned:
            # One displaced exact anchor invalidates positional matching in this block.
            aligned = all(
                unique[pair] != 1 or older[pair] != 1 or lookup[pair] == dest[i]
                for i, say in enumerate(src)
                if (pair := key(say.speaker, say.text))[1]
            )
        for i, say in enumerate(src):
            pair = key(say.speaker, say.text)
            if pair[1] and unique[pair] == older[pair] == 1:
                found[say.identifier] = lookup[pair]
            elif aligned:
                found[say.identifier] = dest[i]
    return found


def resolve(lines, job, query, script=None):
    """Match an exact checkpoint or a structurally identified choice."""
    links = mapping(script, lines) if script else {}
    if job["choice"]:
        if not script or job["choice"] not in script.menus:
            raise ValueError(
                "Select the original scripts.rpa matching this choice save."
            )
        label = query[0]
        source = script.lines.get(label, [])
        offset = next(
            (i for i, x in enumerate(source) if x.identifier == job["identifier"]), None
        )
        candidates = []
        if offset is not None:
            prefix = [x.speaker for x in source[max(0, offset - 5) : offset + 1]]
            block = [x for x in lines if x.block == label]
            for i, menu in enumerate(block):
                if menu.tag != "@menu" or menu.id != script.menus[job["choice"]]:
                    continue
                # A menu caption in Ren'Py can be a separate Plus narration row.
                for skip in (0, 1):
                    end = i - skip
                    if end < 1 or (skip and block[end].tag != ""):
                        continue
                    anchor = links.get(job["identifier"])
                    if anchor is not None:
                        valid = block[end - 1] == anchor
                    else:
                        valid = len(prefix) >= 4 and prefix == [
                            x.tag for x in block[max(0, end - len(prefix)) : end]
                        ]
                    if valid:
                        candidates.append(menu)
                        break
        if len(candidates) != 1:
            raise ValueError("Choice layout differs. Use a nearby dialogue save.")
        return candidates[0], True, links
    from source import match

    try:
        target, exact = match((x for x in lines if x.tag != "@menu"), *query)
    except ValueError:
        target = links.get(job["identifier"])
        if not target or target.tag != query[1]:
            raise
        exact = False
    return target, exact, links


def extras(folder, job, links, flags, read):
    if flags:
        mask = job["clear"]
        if job["act"] != 0 or len(mask) != 10:
            raise ValueError("Shared flags require compatible initial profiles.")
        # Only the initial playthrough's ordinary scene markers can be merged.
        bits = mask[:9] + [0, int(job["first_poem"]), int(job["first_load"])]
        (folder / "flags").write_text("".join(map(str, bits)), encoding="ascii")
    keys = sorted(
        {
            f"{line.block}\t{line.line}"
            for key, line in links.items()
            if key in job["seen"]
        }
    )
    if read:
        if len(keys) < 5:
            raise ValueError(
                "Insufficient verified read history. Disable read-history transfer."
            )
        (folder / "read.tsv").write_text("\n".join(keys), encoding="utf8")
    return len(keys)
