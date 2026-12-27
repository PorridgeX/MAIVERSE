"""Measure planned contacts at 1x without changing the judge or the policy."""

import argparse
import csv
import json
from bisect import bisect_left
from math import acos, ceil, degrees, dist, hypot, sqrt
from pathlib import Path

from orbit.chart import parse
from orbit.engine import Env
from orbit.hand_policy import JACK_STYLES, ROLL, TAP
from orbit.hands import plan_hands
from orbit.replay import Stream
from orbit.zones import input_zone
from train_hands import ROOT, charts, split_charts

HZ = 120
STEP = 3  # 25 ms each side of an acceleration sample


def sample(row, first, stop, radius):
    """The same piecewise-linear interpolation and contact state as the canvas."""
    j = 0
    for k in range(first, stop):
        t = k / HZ
        while j+1 < len(row) and row[j+1][0] <= t:
            j += 1
        t0, x, y, kind = row[j]
        if j+1 < len(row):
            t1, u, v, _ = row[j+1]
            p = max(0., (t-t0) / (t1-t0))
            x, y = x+(u-x)*p, y+(v-y)*p
        yield x*radius, y*radius, kind


def measure(tracks, radius=.26):
    first = ceil(min(row[0][0] for row in tracks) * HZ)
    stop = ceil(max(row[-1][0] for row in tracks) * HZ)
    frames = []
    peak_v = peak_a = reach = (0., 0., "")
    count = quick = rolls = over35 = over45 = 0
    flex_lo, flex_hi, flex_speed = 180., 0., 0.
    closest = None
    result = {}
    for h, row in enumerate(tracks):
        side = "LR"[h]
        on = [b for a,b in zip(row,row[1:]) if not a[3] and b[3]]
        count += len(on)
        rolls += sum(p[3] == ROLL for p in on)
        # Time stamps are rounded to 100 ns in HandPlan. Use integer ticks
        # so exactly 100 ms never compares as slightly less than 100 ms.
        times = [round(t * 10_000_000) for t, *_ in on]
        for span in (1, 3, 5):
            result[f"{side}_landings_{span}s"] = max(
                (bisect_left(times, t+span*10_000_000)-i for i,t in enumerate(times)), default=0)
        for a,b in zip(on,on[1:]):
            if a[3] not in (TAP, ROLL) or b[3] not in (TAP, ROLL):
                continue
            za, zb = input_zone(*a[1:3]), input_zone(*b[1:3])
            if za and zb and za[1:] == zb[1:]:
                gap = round((b[0]-a[0])*10_000_000)
                quick += gap < 1_000_000
                closest = gap if closest is None else min(closest, gap)

        # Fixed-shoulder sensitivity test, in metres. Count landings, not
        # repeated rail samples. The model has no measured z-axis or torso.
        for t,x,y,_ in on:
            d2 = (x*radius - (2*h-1)*.1825)**2 + (y*radius + .10)**2
            reach = max(reach, (sqrt(d2 + .35**2), t, side))
            over35 += d2 + .35**2 > .73**2
            over45 += d2 + .45**2 > .73**2

        for a,b in zip(row,row[1:]):
            if b[0] > a[0]:
                speed = radius * dist(a[1:3],b[1:3]) / (b[0]-a[0])
                peak_v = max(peak_v, (speed, a[0], side))
        f = list(sample(row, first, stop, radius))
        frames.append(f)
        # Sensitivity probe only. A 34 cm upper arm and an effective 39 cm
        # forearm + hand are rigid links. The tip is projected onto the plane
        # even while hovering. There is no elbow swivel or wrist model.
        angles = []
        for x,y,_ in f:
            d2 = (x - (2*h-1)*.1825)**2 + (y+.10)**2 + .35**2
            cosine = (d2-.34**2-.39**2)/(2*.34*.39)
            q = acos(cosine) if abs(cosine) <= 1 else None
            if q is not None:
                flex_lo, flex_hi = min(flex_lo, degrees(q)), max(flex_hi, degrees(q))
                if len(angles) >= STEP and angles[-STEP] is not None:
                    flex_speed = max(flex_speed, abs(q - angles[-STEP]) * HZ / STEP)
            angles.append(q)
        for i in range(STEP, len(f)-STEP):
            x,y,_ = f[i]
            l,m,_ = f[i-STEP]
            u,v,_ = f[i+STEP]
            acc = hypot(l-2*x+u, m-2*y+v) * (HZ / STEP)**2
            if acc > peak_a[0]:
                peak_a = (acc, (first+i)/HZ, side)

    simultaneous = crossed = near = 0
    for (x,y,a),(u,v,b) in zip(*frames):
        if a and b:
            simultaneous += 1
            crossed += x > u
            near += hypot(x-u,y-v) < .04
    result.update(landings=count, rolls=rolls, repeats_under_100ms=quick,
                  min_repeat_ms=None if closest is None else closest/10_000,
                  simultaneous_s=round(simultaneous/HZ, 3), crossed_s=round(crossed/HZ, 3),
                  under_4cm_s=round(near/HZ, 3), over_73cm_z35=over35, over_73cm_z45=over45)
    feasible = flex_hi >= flex_lo
    result.update(flex_min_deg=round(flex_lo, 2) if feasible else None,
                  flex_max_deg=round(flex_hi, 2) if feasible else None,
                  flex25_rad_s=round(flex_speed, 2) if feasible else None)
    for name, (value,t,side) in (("peak_m_s",peak_v), ("acc25_m_s2",peak_a), ("reach_z35_m",reach)):
        result[name] = round(value,4)
        result[name+"_at_s"] = round(t,4)
        result[name+"_hand"] = side
    return result


def main():
    ap = argparse.ArgumentParser(description="按 1 倍速检查 AI 双手轨迹")
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("chart", nargs="?", type=Path)
    source.add_argument("--held-out", action="store_true", help="使用训练脚本的默认留出集")
    ap.add_argument("--level", type=int)
    ap.add_argument("--radius", type=float, default=.26, help="内屏半径，单位为米")
    ap.add_argument("--style", choices=JACK_STYLES, default="auto")
    ap.add_argument("--csv", type=Path)
    args = ap.parse_args()
    if not 0 < args.radius < 1:
        ap.error("内屏半径应在 0 至 1 米之间")
    if args.held_out:
        test, _ = split_charts(ROOT/"charts", 2212, 1500, 48)[2]
        scores = charts(test)
    else:
        scores = [parse(args.chart.read_text(encoding="utf-8-sig"), args.level)]
    rows = []
    for chart in scores:
        env = Env(chart, record=False)
        plan = plan_hands(chart, env.start, jack_style=args.style)
        Stream(plan.actions).play(env, env.stop)
        rows.append(dict(song=chart.title, level=chart.difficulty, score=round(env.achievement,6),
                         miss=env.counts["MISS"], **measure(plan.tracks, args.radius)))
    if not rows:
        ap.error("没有可检查的谱面")
    if args.csv:
        with args.csv.open("w", encoding="utf-8-sig", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)
    print(json.dumps(rows[0] if len(rows) == 1 else dict(
        charts=len(rows), mean=sum(r["score"] for r in rows)/len(rows),
        miss=sum(r["miss"] for r in rows),
        repeats_under_100ms=sum(r["repeats_under_100ms"] for r in rows)
    ), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
