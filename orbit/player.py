"""Map MAIVERSE's authoritative note IDs and replay state to OrbitChart Canvas."""

import hashlib
import json
import math
import sys
from collections import Counter, OrderedDict
from functools import lru_cache
from pathlib import Path

from .chart import fields, level_keys, parse
from .engine import NAMES, Env
from .library import (
    artwork,
    catalog,
    catalog_media,
    extra_path,
    metadata,
    music,
    read_index,
    song_info,
    song_name,
    write_index,
)
from .palms import FAN_GRIP, FINGER_OFFSETS, OFFSETS
from .replay import Stream, demo
from .sensors import boundaries
from .zones import center

# A portable Windows build keeps code and immutable UI files in _internal.
# The user's library, settings and exports live beside MAIVERSE.exe.
RESOURCES = Path(__file__).resolve().parents[1]
ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else RESOURCES
OC = RESOURCES / "research" / "oc"
UI = RESOURCES / "player"
DEFAULT = ROOT / "charts" / "Pulse.txt"


@lru_cache(1)
def modules():
    for name, digest in json.loads((UI / "modules.json").read_text()).items():
        path = OC / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise RuntimeError(f"OrbitChart 模块未找到或版本不匹配 · {name}")
    sys.path.insert(0, str(OC))
    try:
        import slides

        slides.init()
    finally:
        sys.path.pop(0)
    return slides


@lru_cache(1024)
def geometry(shape):
    lib = modules()
    if "w" in shape:
        curves = lib.WifiInfo.get(shape).tri_path
    else:
        curves = [lib.SlideInfo.get(shape).path]
    paths = []
    for curve in curves:
        steps = max(10, min(130, round(curve.length() / 13)))
        points = [curve.point(i / steps) for i in range(steps + 1)]
        paths.append([[round(p.real, 2), round(p.imag, 2)] for p in points])
    return paths


@lru_cache(1024)
def rail_sections(shape):
    """Pair each checkpoint exit with the cumulative arrow count for that section."""
    lib = modules()
    if "w" in shape:
        info = lib.WifiInfo.get(shape)
        lanes = info.tri_judge_sequence
    else:
        info = lib.SlideInfo.get(shape)
        lanes = [info.judge_sequence]

    # Entering the next required sensor completes the current section. Ignore
    # incidental contacts and advance in order even when a loop revisits a pad.
    exits = []
    for lane in lanes:
        previous = 0
        times = []
        for pads in lane[1:]:
            previous = next(t for pad, t in info.pad_enter_time if t > previous and pad in pads)
            times.append(previous)
        exits.append([*times, 1.0])
    # A Wi-Fi rib spans all three lanes, so wait for the last one to pass.
    times = [max(group) for group in zip(*exits, strict=True)]
    return tuple(zip(times, info.arrow_segments[1:], strict=True))


def display_meters(text):
    """Optional visual meter map. Offsets count quarter notes from the chart origin."""
    if not text or len(text) > 4096:
        return []
    meters = []
    try:
        for item in text.split(","):
            start, _, signature = item.rpartition(":")
            beat = float(start) if start else 0
            count, unit = map(int, signature.split("/"))
            if not (0 <= beat <= 1e6 and 1 <= count <= 16 and unit in (1, 2, 4, 8, 16)):
                return []
            if (not meters and beat != 0) or (meters and beat <= meters[-1][0]):
                return []
            meters.append((beat, count, unit))
    except ValueError:
        return []
    return meters


def payload(env):
    lib = modules()
    chart = env.chart
    simultaneous = Counter(
        (bool(n.paths), round(n.start if n.paths else n.t, 2)) for n in chart.notes
    )
    paths = {}
    sections = {}
    rows = []
    fallback = []
    for n in chart.notes:
        key = 0 if n.zone == "C" else int(n.zone[1])
        each = simultaneous[bool(n.paths), round(n.start if n.paths else n.t, 2)] > 1
        kind = n.kind
        if n.star_dps is not None:
            kind = "star"
        r = {
            "t": n.t / 1000,
            "end": n.end / 1000,
            "kind": kind,
            "key": key,
            "hs": 1,
            "each": each,
            "br": n.br,
            "ex": n.ex,
            "pad": n.zone,
        }
        if n.star_dps is not None:
            r["headSpin"] = math.radians(n.star_dps)
        if n.paths:
            try:
                for shape in n.shapes:
                    if shape not in paths:
                        paths[shape] = geometry(shape)
                        sections[shape] = rail_sections(shape)
                r.update(shapes=n.shapes, lengths=[ms / 1000 for ms in n.spans])
            except (KeyError, ValueError, AttributeError, AssertionError):
                tag = f"approx-{len(rows)}"
                fallback.append(n.shapes)
                paths[tag] = [
                    [[v * 240 for v in center(z.split("|")[0])] for z in lane] for lane in n.paths
                ]
                r.update(shapes=[tag], lengths=[(n.end - n.start) / 1000], originalLegs=len(n.shapes))
            r.update(shoot=n.start / 1000, hide="!" in n.modifiers)
        else:
            p = lib.Pad[n.zone].vec
            r.update(xy=[round(p.real, 2), round(p.imag, 2)], firework="f" in n.modifiers)
        rows.append(r)
    return {
        "notes": rows,
        "palmOffsets": OFFSETS,
        "fingerOffsets": FINGER_OFFSETS,
        "fanGrip": FAN_GRIP,
        "paths": paths,
        "railSections": sections,
        "boundaries": boundaries(),
        "start": env.start / 1000,
        "duration": env.stop / 1000,
        "title": chart.title,
        "level": chart.difficulty,
        "bpm": chart.tempos,
        "approx": fallback,
        # The ceiling of the falling readout, before a tick reports the live value.
        "ceiling": 101 if env.breaks else 100,
    }


def ai_hit_times(chart, actions, *, skip=True):
    """Replay the planned contacts once on a private clock for Web Audio.

    Index by note ID. A missing attack or release is silent. The live
    judge, partial scores, replay log and visible hands stay at play time.
    """
    preview = Env(chart, skip=skip, record=False)
    Stream(actions).play(preview, preview.stop)
    times = [[None, None] for _ in preview.notes]
    for result in preview.results:
        i = result["id"]
        n, s = preview.notes[i], preview.states[i]
        hit = result["ms"] / 1000 if s.result < 7 else None
        if "hold" in n.kind:
            if s.head is not None and s.head < 7:
                times[i][0] = (n.t + s.dt) / 1000
        elif not n.paths:
            times[i][0] = hit
        times[i][1] = hit
    return times


class JudgeFeed:
    """Send new judgments, heads and slide checkpoints without advancing the environment."""

    def __init__(self):
        self.sent = {}
        self.heads = set()

    def packet(self, e, events):
        results = []
        for item in events:
            i = item["id"]
            s = e.states[i]
            n = e.notes[i]
            head = n.t + s.dt if "hold" in n.kind and s.dt is not None else item["ms"]
            results.append(
                [i, NAMES.index(item["grade"]), head / 1000, item["ms"] / 1000, item["delta"]]
            )
        starts = []
        for i in e.holds:
            st = e.states[i]
            if i not in self.heads and st.head is not None:
                self.heads.add(i)
                starts.append([i, st.head, (e.notes[i].t + (st.dt or 0)) / 1000])
        tracks = []
        for i in e.slides:
            st, n = e.states[i], e.notes[i]
            cursors = tuple(st.cursors)
            if cursors != self.sent.get(i):
                self.sent[i] = cursors
                tracks.append(
                    [
                        i,
                        [
                            k * len(n.shapes) / max(1, len(lane) - 1)
                            for lane, k in zip(n.paths, cursors)
                        ],
                    ]
                )
        return {
            "t": e.time / 1000,
            "events": results,
            "heads": starts,
            "tracks": tracks,
            "percent": e.achievement,
            "remaining": e.remaining,
            "best": e.best,
            "combo": e.combo,
            "down": sorted(e.down),
        }


class Session:
    def __init__(self, path=DEFAULT, level=None, *, video_hands=False):
        self.video_hands = video_hands
        self._recent_plans = OrderedDict()
        self.extras = []
        self.covers = {}
        self.index_root = ROOT
        self.entries = None
        cached = read_index(self.index_root)
        if cached is None:
            self.library = self.scan()
        else:
            self.library, self.entries, self.covers = cached
            self.library.append(DEFAULT)
        self.choose(path, level)

    def for_export(self):
        """Share immutable chart assets and cached plans, never the live judge."""
        from copy import copy

        session = copy(self)
        session.data = dict(self.data, initial="auto", wide=False)
        session.env = Env(self.env.chart, skip=self.env.skip, record=False)
        session._recent_plans = self._recent_plans.copy()
        session.replay = session.ai_plan = session.ai_hits = None
        session.reset("auto")
        return session

    def scan(self):
        paths = sorted((self.index_root / "charts").glob("*/maidata.txt")) + [DEFAULT]
        return list(dict.fromkeys(paths + [p for p in self.extras if p.is_file()]))

    def refresh_library(self, refresh=True):
        if refresh or self.entries is None:
            paths = self.scan()
            if refresh:
                metadata.cache_clear()
                catalog_media.cache_clear()
            entries, covers = catalog(paths)
            # The bundled practice chart and temporary F2 files stay out of the index.
            write_index(self.index_root, entries[: paths.index(DEFAULT)], covers)
            self.library, self.entries, self.covers = paths, entries, covers
        elif len(self.entries) < len(self.library):
            # Add the practice chart and newly opened files without walking the library.
            start = len(self.entries)
            extra, covers = catalog(self.library[start:])
            for i, entry in enumerate(extra, start):
                entry["id"] = i
                self.entries.append(entry)
            self.covers.update({str(start + int(i)): p for i, p in covers.items()})
        song = self.library.index(self.path) if self.path in self.library else -1
        self.data.update(library=[song_name(p) for p in self.library], song=song)
        return {"entries": self.entries, "song": song}

    def choose(self, path, level=None):
        path = Path(path).resolve()
        if path.is_dir():
            path = path / "maidata.txt"
        source = path.read_text(encoding="utf-8-sig")
        info, _ = song_info(path)
        selected = path
        if level is not None and str(level) not in level_keys(fields(source)):
            selected = extra_path(path) or path
            source = selected.read_text(encoding="utf-8-sig")
        chart = parse(source, level)
        env = Env(chart)
        data = payload(env)
        meta = fields(source)
        # One Web Audio source per beat. Reject malformed or unbounded counts.
        try:
            count = int(meta.get("clock_count", "4"))
        except ValueError:
            count = 4
        audio = music(selected)
        image = artwork(path)
        if path not in self.library:
            self.library.append(path)
            self.extras.append(path)
        self.audio, self.image = audio, image
        data.update(
            title=info["title"],
            clockCount=count if 0 <= count <= 1024 else 4,
            beatOrigin=float(meta.get("first") or 0),
            meters=display_meters(meta.get(f"meter_{chart.difficulty}") or meta.get("meter")),
            artist=info["artist"] or meta.get("artist", ""),
            des=meta.get("des_" + chart.difficulty) or meta.get("des", ""),
            levels=info["ratings"],
            library=[song_name(p) for p in self.library],
            song=self.library.index(path),
            audio=bool(self.audio),
            audioFormat=audio.suffix[1:].upper() if audio else "",
            cover=bool(self.image),
        )
        self.data, self.env, self.path = data, env, path
        self._chart_source = source
        self.replay = None
        self.ai_plan = None
        self.ai_hits = None
        self.jack_style = "auto"
        self.limit_motion = True
        self.reset("manual")

    def reset(self, mode, jack_style=None, limit_motion=None):
        if mode == "replay" and self.replay is None:
            raise ValueError("请先打开回放文件")
        if limit_motion is not None and type(limit_motion) is not bool:
            raise ValueError("动作限制需要开关值")
        limited = self.limit_motion if limit_motion is None else limit_motion
        if mode == "ai":
            from .hands import plan_hands

            # Keep the last few complete plans together with their original hit times.
            # Exact chart text catches edits, including a difficulty from a second file.
            # No disk cache, background planning or reuse of a previous judge's state.
            style = self.jack_style if jack_style is None else jack_style
            key = (self._chart_source, self.env.chart.difficulty, self.env.start, self.env.skip,
                   style, limited, self.video_hands)
            if key not in self._recent_plans:
                plan = plan_hands(self.env.chart, self.env.start, jack_style=style,
                                  video_hands=self.video_hands, limit_motion=limited)
                hits = ai_hit_times(self.env.chart, plan.actions, skip=self.env.skip)
                self._recent_plans[key] = plan, hits
                if len(self._recent_plans) > 4:
                    self._recent_plans.popitem(last=False)
            self._recent_plans.move_to_end(key)
            self.ai_plan, self.ai_hits = self._recent_plans[key]
            self.jack_style = style
            self.limit_motion = limited
        self.mode = mode
        self.env.reset()
        if mode == "ai":
            self.stream = Stream(self.ai_plan.actions)
        elif mode == "auto":
            self.stream = Stream(demo(self.env.chart))
        else:
            self.stream = Stream(self.replay if mode == "replay" else [])
        self.feed = JudgeFeed()

    def advance(self, ms, held=None):
        e = self.env
        ms = min(e.stop, max(e.time, ms))
        if self.mode == "manual":
            events = e.advance(ms, held)
        else:
            events = self.stream.play(e, ms)
        return self.feed.packet(e, events)

    def ai_payload(self):
        # Cache the sound timeline and the hand paths as one unit on seek.
        return dict(aiHands=self.ai_plan.tracks, aiHits=self.ai_hits,
                    jackStyle=self.jack_style, limitMotion=self.limit_motion)

    def info(self):
        data = {"chart": self.data, "mode": self.mode}
        if self.video_hands:
            data["videoHands"] = True
        if self.mode == "ai":
            data.update(self.ai_payload())
        return data

    def handle(self, msg):
        cmd = msg["op"]
        if cmd == "tick":
            return self.advance(float(msg["t"]) * 1000, msg.get("held"))
        if cmd == "seek" and self.mode == "manual":
            # Preserve inputs up to the target. Drop future inputs when rewinding,
            # and release held keys before skipping forward.
            env = self.env
            target = min(env.stop, max(env.start, float(msg["t"]) * 1000))
            history = [action for action in env.log if action[0] <= target]
            history.append((min(env.time, target), []))
            self.reset("manual")
            events = Stream(history).play(env, target)
            return dict(reset=True, mode=self.mode, **self.feed.packet(env, events))
        if cmd == "restart":
            old_plan = self.ai_plan
            self.reset(msg["mode"], msg.get("jackStyle"), msg.get("limitMotion"))
            data = dict(reset=True, mode=self.mode, **self.advance(float(msg["t"]) * 1000))
            if self.mode == "ai" and (old_plan is not self.ai_plan or not msg.get("reuseHands")):
                data.update(self.ai_payload())
            return data
        if cmd == "catalog":
            return self.refresh_library(refresh=bool(msg.get("refresh")))
        if cmd == "song":
            index = int(msg["id"])
            if not 0 <= index < len(self.library):
                raise ValueError("该谱面已不在曲库中")
            self.choose(self.library[index], msg.get("level"))
            return self.info()
        if cmd == "open":
            from tkinter import Tk, filedialog

            root = Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            try:
                path = filedialog.askopenfilename(
                    parent=root,
                    title="导入谱面",
                    initialdir=ROOT / "charts",
                    filetypes=[("Simai", "*.txt *.simai")],
                )
            finally:
                root.destroy()
            if not path:
                return {"cancel": True}
            self.choose(path)
            return self.info()
        raise ValueError("未知动作")
