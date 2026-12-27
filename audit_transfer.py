"""Generate new hand-planning exercises without reading the song library.

Shuffle and connect gestures, vary the approach, handedness, orientation and
timing. The same seed generates the same note stream for different planners.
"""
import argparse
import csv
from collections import Counter
from math import dist
from pathlib import Path
from random import Random

from orbit.chart import Chart, parse
from orbit.engine import Env
from orbit.hands import MAX_SPEED, plan_hands
from orbit.replay import Stream
from orbit.zones import ring


def blocks(rng):
    # Keep streams and interruptions independent. Insert a key on a sensor,
    # between sensors, or as a sustained note. Even the speed within a turn varies.
    k = rng.randrange(8)
    sign = rng.choice((-1, 1))
    band = rng.choice("ABDE")
    length = rng.randint(4, 6)
    steps = [rng.randint(34, 67) for _ in range(length)]
    insert = rng.randint(1, length-2)
    key = ring("K", k+sign*insert+4)[1]
    if rng.random() < .45:
        key += f"h[{rng.uniform(.16,.55):.5f}]"
    beats = []
    for j, dt in enumerate(steps):
        pad = ring(band, k+sign*j)
        if j == insert and rng.random() < .5:
            part = rng.randint(9, dt-9)
            beats.append(f"{{#{part/1000}}}{pad}")
            pad = key
            dt -= part
        elif j == insert:
            pad += "/" + key
        beats.append(f"{{#{dt/1000}}}{pad}")
    yield "转圈时接键", ",".join(beats)

    # Palm anchored on B or E, the free finger must release between pulses.
    anchor = rng.randint(1, 8)
    band = rng.choice("BE")
    key = ring("K", anchor+4)[1]
    period = rng.randint(160, 360)
    length = rng.randint(3, 7)
    hold = f"h[{(length+1)*period/1000}]"
    press = ring(band, anchor + rng.choice((-1,1)))
    yield "长按兼点邻区", (f"{{#{period/1000}}}{band}{anchor}{hold}/{key}{hold}"
                       + ("," + press)*length)

    # A pair of opposite rim sweeps in either direction, at arbitrary angles.
    k = rng.randint(1, 8)
    sign = rng.choice((-1, 1))
    phase = k % 2
    beats = []
    for j in range(rng.randint(4, 8)):
        band = "AD"[(j+phase) % 2]
        beats.append(ring(band, k) + "/" + ring(band, k+4))
        if (band == "A") == (sign == 1):
            k += sign
    yield "对侧同转", f"{{#{rng.randint(11,36)/1000}}}" + ",".join(beats)

    # Two independent judgments on one path. Add nearby spare-hand duties.
    i = rng.randint(1, 8)
    j = ring("A", i+rng.choice((2, 3, 4, 5, 6)))[1]
    key = ring("K", i-1)[1]
    span = rng.uniform(1.25, 3.8)
    leg = f"-{j}[{span:.5f}]"
    yield "共轨与空手", f"{{#{rng.uniform(.23,.33):.5f}}}{i}{leg}*{leg},,{key},{key},{key}"

    # Same-side overlapping holds. Their order is picked independently of side.
    a = rng.choice([1, 2, 3, 5, 6, 7])
    a, b = rng.sample([a, a+1], 2)
    step = rng.uniform(.28,.62)
    yield "错开长按", f"{{#{step:.5f}}}{a}h[{4*step:.5f}],{b}h[{3*step:.5f}]"

    # Leave a recurring familiar gesture in the mixture as a regression control.
    key = str(rng.randint(1, 8))
    bpm = rng.randint(205, 280)
    yield "纵连交替", f"({bpm}){{16}}" + ",".join([key]*rng.randint(6,14))


def exercise(seed):
    rng = Random(seed)
    parts = list(blocks(rng))
    rng.shuffle(parts)
    notes, labels, bodies = [], [], []
    t = 0.
    for label, body in parts:
        chunk = parse(f"&first={t/1000:.6f}\n&inote_5=(150){body},E")
        notes.extend(chunk.notes)
        labels.extend([label]*len(chunk.notes))
        bodies.append((label, body))
        t = max(n.end for n in chunk.notes) + rng.randint(135, 430)
    return Chart("Mix", "5", tuple(notes), ()), labels, bodies


def evaluate(seed, planner=plan_hands):
    chart, labels, bodies = exercise(seed)
    env = Env(chart, skip=False, record=False)
    plan = planner(chart, env.start)
    Stream(plan.actions).play(env, env.stop)
    assert env.done and not env.down and len(plan.tracks) == 2
    assert all(a < b for (a, _), (b, _) in zip(plan.actions, plan.actions[1:]))
    landings = violations = 0
    for track in plan.tracks:
        for a, b in zip(track, track[1:]):
            landings += int(bool(b[3]) and not a[3])
            dt = b[0]-a[0]
            violations += int(dt <= 0 or dist(a[1:3], b[1:3]) > 1000*MAX_SPEED*dt + .0001)
    bad = Counter(labels[r["id"]] for r in env.results if r["rank"] == "MISS")
    return dict(seed=seed, notes=len(labels), miss=env.counts["MISS"], great=env.counts["GREAT"],
                good=env.counts["GOOD"], landings=landings, violations=violations,
                **{k:bad[k] for k, _ in sorted(bodies)}, order=" / ".join(k for k,_ in bodies))


def summary(rows):
    sums = Counter()
    for row in rows:
        sums.update({k: v for k,v in row.items() if k not in ("seed", "order")})
    print(len(rows), "mixes,", sum(r["miss"] == 0 for r in rows), "without misses")
    print(dict(sums))


def save(rows, path):
    with path.open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="随机拼接六类动作，使用手动判定器，关闭跳区")
    ap.add_argument("--seed", type=int, default=61031)
    ap.add_argument("--count", type=int, default=256)
    ap.add_argument("--csv", type=Path)
    args = ap.parse_args()
    if args.count < 1:
        ap.error("请至少生成一组")
    result = [evaluate(i) for i in range(args.seed, args.seed + args.count)]
    summary(result)
    if args.csv:
        save(result, args.csv)
