"""Offline arm audit. Only charts and the same physical inputs as desktop AI are used."""
import argparse
import base64
import csv
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
import json
from pathlib import Path
import re
import zlib

import numpy as np

from arm_model import Body, frames, metrics, norm
from orbit.chart import fields, level_keys, parse
from orbit.engine import Env
from orbit.hands import plan_hands
from orbit.motion import ACCEL, SPEED, RIM_ACCEL, RIM_SPEED
from orbit.replay import Stream

ROOT = Path(__file__).resolve().parent


def pack(f):
    """A frame has one bitfield and two 16-value arm records. Distances in mm."""
    flag = sum(f[key].astype(int) << i for i, key in enumerate(
        ("both", "cross", "close", "arms", "hands", "stuck")))
    cols = [flag]
    for p, kind, tip in zip(f["poses"], f["kinds"], f["tips"]):
        cols.extend((kind, p["points"][1]*1000, p["points"][2]*1000, tip*1000,
                     p["flex"]*10, p["elevation"]*10, p["v"]*100, p["a"]*10,
                     p["reach"]*1000, p["ok"]))
    data = np.rint(np.column_stack(cols)).astype("<i2")
    assert data.shape == (len(f["time"]), 33)
    return base64.b64encode(zlib.compress(data.tobytes(), 5)).decode("ascii")


def assess(chart, limited, body, hz, render):
    e = Env(chart, record=False)
    plan = plan_hands(chart, e.start, limit_motion=limited)
    Stream(plan.actions).play(e, e.stop)
    assert e.done and not e.down and len(e.results) == len(chart.notes)
    f = frames(plan.tracks, body, hz)
    stats = metrics(plan.tracks, f, body, hz)
    stats.update(start=float(f["time"][0]), score=round(e.achievement, 8),
                 miss=e.counts["MISS"], good=e.counts["GOOD"], great=e.counts["GREAT"])
    # Geometric sensitivity only, using identical contacts at different stances.
    for depth, length, width, key in ((.45, .73, .365, "far"), (.35, .66, .35, "short"),
                                      (.45, .66, .35, "short_far")):
        out = ((k != 0) & (norm(tip-np.array([side*width/2, -body.height, depth])) > length)
               for tip, k, side in zip(f["tips"], f["kinds"], (-1, 1)))
        stats[key+"_s"] = round(int(np.logical_or(*out).sum())/hz, 4)
    if render:
        missed = (chart.notes[r["id"]] for r in e.results if r["rank"] == "MISS")
        stats['miss_times'] = sorted(round((n.target if n.paths else n.t)/1000, 4) for n in missed)
    return stats, pack(f) if render else None


def evaluate(job):
    index, path, level, rating, body, hz, dest = job
    chart = parse(path.read_text(encoding="utf-8-sig"), level)
    row = dict(id=path.parent.name.split()[0], title=chart.title, level=level, rating=rating,
               notes=len(chart.notes), clip=index)
    a, raw = assess(chart, False, body, hz, dest is not None)
    b, limited = assess(chart, True, body, hz, dest is not None)
    row.update(raw=a, limited=b)
    if dest is not None:
        script = 'window.armClip(' + str(index) + ',"' + raw + '","' + limited + '");'
        (dest/"clips"/f"{index}.js").write_text(script, encoding="ascii")
    return row


def save(rows, body, hz, out, render):
    flat = []
    for r in rows:
        item = {k: r[k] for k in ("id", "title", "level", "rating", "notes")}
        for mode in ("raw", "limited"):
            item.update({mode+"_"+k: v for k, v in r[mode].items() if k != "miss_times"})
        flat.append(item)
    with (out/"charts.csv").open("w", newline="", encoding="utf-8-sig") as file:
        w = csv.DictWriter(file, fieldnames=list(dict.fromkeys(k for r in flat for k in r)))
        w.writeheader()
        w.writerows(flat)
    meta = dict(body=asdict(body), hz=hz, speed=SPEED, accel=ACCEL,
                rim_speed=RIM_SPEED, rim_accel=RIM_ACCEL, rows=rows)
    text = json.dumps(meta, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    (out/"results.json").write_text(text, encoding="utf8")
    if render:
        template = (ROOT/"handstudy"/"arms.html").read_text(encoding="utf8")
        (out/"report.html").write_text(template.replace("/*DATA*/null", text.replace("<", r"\u003c")),
                                       encoding="utf8")
    for mode in ("raw", "limited"):
        data = [r[mode] for r in rows]
        print(mode, len(rows), "charts",
              {k: round(max(r[k] for r in data), 4) for k in ("peak_speed", "a", "reach", "flex", "peak1")},
              {k: round(sum(r[k] for r in data), 3) for k in ("cross_s", "close_s", "stuck_s", "miss")})


def main():
    ap = argparse.ArgumentParser(description="复测手臂活动范围和速度，生成本地静音复盘")
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("chart", type=Path, nargs="?")
    group.add_argument("--high", action="store_true", help="本机标注 14 以上，含 14 和 14+，跳过短版万花筒")
    ap.add_argument("--level", type=int)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--csv-only", action="store_true", help="仅写 CSV 和 JSON")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--hz", type=int, choices=[120, 240], default=120)
    for key in ("radius", "depth", "width", "height", "upper", "fore", "hand", "hover", "bend"):
        ap.add_argument("--"+key, type=float, default=getattr(Body(), key))
    args = ap.parse_args()
    if not 1 <= args.jobs <= 32:
        ap.error("--jobs 的取值为 1 到 32")
    body = Body(**{k: getattr(args, k) for k in asdict(Body()) if hasattr(args, k)})
    out = args.out or ROOT/"research"/("arm-audit" if args.high else "arm-single")
    dest = None if args.csv_only else out
    out.mkdir(exist_ok=True, parents=True)
    if dest:
        (out/"clips").mkdir(exist_ok=True)
    jobs = []
    paths = sorted((ROOT/"charts").glob("*/maidata.txt")) if args.high else [args.chart]
    for path in paths:
        if args.high and path.parent.name.split()[0] == "11879":
            continue
        text = path.read_text(encoding="utf-8-sig")
        data = fields(text)
        levels = level_keys(data) if args.high else [str(parse(text, args.level).difficulty)]
        for level in levels:
            rating = data.get("lv_"+level, "")
            if args.high and (not re.fullmatch(r"\d+(?:\.\d+|\+)?", rating) or float(rating.rstrip("+")) < 14):
                continue
            jobs.append((len(jobs), path, level, rating, body, args.hz, dest))
    if not jobs:
        ap.error("没有符合条件的谱面")
    if len(jobs) == 1:
        rows = [evaluate(jobs[0])]
    else:
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            rows = list(pool.map(evaluate, jobs, chunksize=2))
    save(rows, body, args.hz, out, bool(dest))


if __name__ == "__main__":
    main()
