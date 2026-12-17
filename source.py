"""Read local Ren'Py 6 checkpoint data without importing game code."""

import base64
import io
import pickle
import pickletools
import re
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass
from difflib import SequenceMatcher

LIMIT = 16 * 1024 * 1024


class Record:
    def __new__(cls, *args):
        return object.__new__(cls)

    def __init__(self, *args):
        pass

    def __setstate__(self, data):
        if isinstance(data, tuple) and len(data) == 2 and data[0] is None:
            data = data[1]
        if isinstance(data, dict):
            self.__dict__.update(data)


class Items(list):
    __setstate__ = Record.__setstate__


class Mapping(dict):
    __setstate__ = Record.__setstate__


class Expression(str):
    def __new__(cls, value, *args):
        return str.__new__(cls, value)


class Reader(pickle.Unpickler):
    def find_class(self, module, name):
        if module not in ("renpy", "store", "__builtin__") and not module.startswith(
            ("renpy.", "store.")
        ):
            raise ValueError("Unexpected pickle global")
        return {
            "set": set,
            "PyExpr": Expression,
            "RevertableList": Items,
            "TracedExpressionsList": Items,
            "RevertableDict": Mapping,
            "RevertableSet": Mapping,
        }.get(name, Record)


def decode(data, binary=False):
    if len(data) > LIMIT:
        raise ValueError("Oversized save")
    for op, _, _ in pickletools.genops(data):
        if op.proto > 2 or op.name.startswith("EXT") or "PERSID" in op.name:
            raise ValueError("Unsupported pickle format")
    return Reader(
        io.BytesIO(data), encoding="bytes" if binary else "utf8", errors="replace"
    ).load()


def normalize(text):
    text = re.sub(r"\{[^}]*\}|<[^>]*>", "", text)
    return "".join(
        ch
        for ch in unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
        if ch.isalnum()
    )[:600]


@dataclass(frozen=True)
class Line:
    block: str
    line: int
    id: int
    tag: str
    text: str


def index(path):
    for row in path.read_text(encoding="utf-8-sig").splitlines():
        block, line, ident, tag, data = row.split("\t")
        yield Line(block, int(line), int(ident), tag, base64.b64decode(data).decode())


def match(lines, label, speaker, text, history):
    needle = normalize(text)
    previous = [normalize(x) for x in history[-5:]]
    candidates = []
    context = []
    for item in lines:
        if item.block != label:
            continue
        key = normalize(item.text)
        if item.tag == speaker:
            similarity = SequenceMatcher(None, key, needle, autojunk=False).ratio()
            if key == needle or (len(needle) >= 12 and similarity >= 0.60):
                nearby = [
                    SequenceMatcher(None, x, y).ratio()
                    for x, y in zip(reversed(context), reversed(previous))
                ]
                support = sum(nearby) / max(1, len(nearby))
                if (
                    key == needle
                    or (similarity >= 0.86 and support >= 0.36)
                    or (similarity >= 0.80 and support >= 0.45)
                    or (support >= 0.56 and len(nearby) >= 4)
                ):
                    candidates.append(
                        (similarity + 0.32 * support, item, key == needle)
                    )
        context.append(key)
    candidates.sort(key=lambda c: -c[0])
    if not candidates or (
        len(candidates) > 1 and candidates[0][0] - candidates[1][0] < 0.09
    ):
        raise ValueError(
            "No unambiguous dialogue match. Check language or try a nearby manual save."
        )
    return candidates[0][1:]


def label_of(identifier):
    if isinstance(identifier, str):
        m = re.fullmatch(r"(\w+)_[0-9a-f]{8}(?:_\d+)?", identifier)
        if m:
            return m[1]
    return None


def extract(path):
    with zipfile.ZipFile(path) as archive:
        if archive.getinfo("log").file_size > LIMIT:
            raise ValueError("Oversized save")
        store, rollback = decode(archive.read("log"))
    persistent = path.with_name("persistent")
    if persistent.stat().st_size > LIMIT:
        raise ValueError("Oversized persistent")
    profile = decode(
        zlib.decompressobj().decompress(persistent.read_bytes(), LIMIT + 1)
    )
    current = rollback.current.context
    identifier = getattr(current, "translate_identifier", None)
    choice = None
    if not identifier:
        choice = getattr(current, "current", None)
        identifier = next(
            (
                x.context.translate_identifier
                for x in reversed(rollback.log[-5:])
                if getattr(x.context, "translate_identifier", None)
            ),
            None,
        )
        if not isinstance(choice, tuple) or not identifier:
            raise ValueError("No matching dialogue or choice checkpoint")
    label = label_of(identifier)
    if not label:
        raise ValueError("Unrecognized checkpoint label")
    s = {
        k[6:]: v
        for k, v in store.items()
        if isinstance(k, str) and k.startswith("store.")
    }
    if s.get("anticheat") != profile.anticheat:
        raise ValueError("Save and persistent belong to different runs")
    act, chapter = int(profile.playthrough), int(s["chapter"])
    values = {}
    for key in (
        "player",
        "ch1_choice",
        "ch2_winner",
        "ch4_scene",
        "nextscene",
        "poemopinion",
    ):
        if isinstance(s.get(key), str):
            values[key] = s[key]
    if not values.get("player"):
        raise ValueError("Missing player name")
    names = {c[0].lower() + "_name": c for c in ("Natsuki", "Sayori", "Yuri", "Monika")}
    for k, english in names.items():
        local = s.get(k)
        if chapter > 0 and act == 0:
            values[k] = english
        if local and s.get("unfairto") == local:
            values["unfairto"] = english
    if values.get("ch4_scene") in ("natsuki", "yuri"):
        values["ch4_name"] = values["ch4_scene"].capitalize()
    for k in (
        "chapter",
        "sayori_confess",
        "n_exclusivewatched",
        "y_exclusivewatched",
        "y_gave",
        "y_ranaway",
        "poemsread",
        "currentpos",
        "allow_skipping",
        "quick_menu",
        "help_sayori",
        "help_monika",
        "natsuki_23",
        "skip_poem",
        "poemgame_glitch",
        "n_read3",
        "y_read3",
        "n_poemearly",
    ):
        if isinstance(s.get(k), (float, int)):
            values[k] = str(float(s[k]))
    for c in "nsym":
        for suffix in ("_appeal", "_readpoem"):
            k = c + suffix
            if k in s:
                values[k] = str(float(s[k]))
    for k in ["poemwinner"] + [c + "_poemappeal" for c in "nsym"]:
        v = s.get(k)
        if v is None:
            continue
        allowed = (
            ("natsuki", "sayori", "yuri", "monika") if k == "poemwinner" else (-1, 0, 1)
        )
        if len(v) != 3 or not all(x in allowed for x in v):
            raise ValueError("Unexpected poem data")
        values[k] = ",".join(map(str, v))
    if act == 0 and chapter >= 4:
        for c in "ny":
            if "ch3_" + c + "_end" in profile._seen_ever:
                values[c + "_read3"] = "1"
    job = dict(
        chapter=chapter,
        act=act,
        values=[dict(key=k, value=v) for k, v in values.items()],
    )
    job.update(
        identifier=identifier,
        choice=choice,
        seen=set(getattr(profile, "_seen_translates", ())),
        clear=[int(bool(x)) for x in (getattr(profile, "clear", None) or [])],
        first_load=bool(getattr(profile, "first_load", False)),
        first_poem=bool(getattr(profile, "first_poem", False)),
    )
    query = (
        label,
        s.get("_last_say_who") or "",
        s["_last_say_what"],
        [x.what for x in s.get("_history_list", [])][-5:],
    )
    return job, query


def write_job(folder, job, line, baseline, slot, guided):
    rows = [
        "\t".join(
            map(
                str,
                (
                    baseline,
                    slot,
                    job["act"],
                    job["chapter"],
                    line.line,
                    line.id,
                    line.block,
                    int(guided),
                    int(bool(job.get("choice"))),
                ),
            )
        )
    ]
    for pair in job["values"]:
        rows.append(
            pair["key"] + "\t" + base64.b64encode(pair["value"].encode()).decode()
        )
    tmp = folder / "job.tmp"
    tmp.write_text("\n".join(rows), encoding="utf8")
    tmp.replace(folder / "job.tsv")
