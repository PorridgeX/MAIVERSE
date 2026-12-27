"""Distill a two-arm motion planner into a small policy on local Simai charts."""

import argparse
import json
import os
import random
from collections import Counter, defaultdict
from math import dist
from pathlib import Path

from orbit.chart import fields, level_keys, parse
from orbit.hand_policy import WEIGHTS, SLIDE, features, flight, rest, tasks

ROOT = Path(__file__).resolve().parent


def split_charts(root, seed, train, validation):
    # All difficulties and folders with the same title stay on the same side.
    by_title = defaultdict(list)
    for path in sorted(root.glob("*/maidata.txt")):
        try:
            meta = fields(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError):
            continue
        by_title[(meta.get("title") or path.parent.name).strip().casefold()].append(path)
    titles = sorted(by_title)
    random.Random(seed).shuffle(titles)
    if len(titles) <= validation or validation < 1 or train < 1:
        raise ValueError("训练和验证都需要至少一首不同的歌曲，请调整 --validation 和 --train")
    cut = validation + train
    groups = (titles[validation:cut], titles[:validation], titles[cut:])
    return [([p for name in group for p in by_title[name]], len(group)) for group in groups]


def charts(paths):
    for path in paths:
        text = path.read_text(encoding="utf-8-sig")
        for level in level_keys(fields(text)):
            try:
                yield parse(text, level)
            except ValueError as error:
                print("Skipped", path.parent.name, level, error, flush=True)


def teach(seq, width=6):
    """Search hand sequences offline, retaining the cheapest route per arm state."""
    start = seq[0].t - 1300
    nodes = seq + [rest(0, start), rest(1, start)]
    beam = {(len(seq), len(seq) + 1): (0., None)}
    for i, a in enumerate(seq):
        options = {}
        for pair, (cost, back) in beam.items():
            for hand in (0, 1):
                last = nodes[pair[hand]]
                travel = dist(a.a, last.b)
                gap = a.t - last.end
                late = max(0., flight(last, a) - gap)
                side = (1 - 2 * hand) * (a.a[0] + a.b[0]) * .5
                effort = .35 * travel + .65 * max(0., side)
                effort += .6 * max(0., 1 - gap / 135) * travel
                if a.kind < SLIDE and last.kind < SLIDE and a.t - last.t < 145:
                    effort += .48
                # Long holds mustn't dominate the rest of the song when both arms are busy.
                penalty = min(12., late * .046 + (late / 45) ** 2)
                key = (pair[0], i) if hand else (i, pair[1])
                score = cost + effort + penalty
                if key not in options or score < options[key][0]:
                    options[key] = (score, (back, hand))
        beam = dict(sorted(options.items(), key=lambda kv: kv[1][0])[:width])
    _, link = next(iter(beam.values()))
    labels = []
    while link:
        link, hand = link
        labels.append(hand)
    return reversed(labels)


def dataset(np, paths):
    rows, count = [], 0
    for chart in charts(paths):
        seq = tasks(chart)
        previous = [rest(h, seq[0].t - 1300) for h in (0, 1)]
        examples = []
        for i, hand in enumerate(teach(seq)):
            examples.append(features(seq, i, previous) + [hand])
            previous[hand] = seq[i]
        rows.append(np.asarray(examples, dtype=np.float32))
        count += len(examples)
        if len(rows) % 100 == 0:
            print("Planned", len(rows), "charts,", count, "actions", flush=True)
    if not rows:
        raise ValueError("没有可用的谱面")
    return np.concatenate(rows), len(rows)


def fit(np, train, val, epochs, seed):
    rng = np.random.default_rng(seed)
    width = 24
    d = train.shape[1] - 1
    params = [rng.normal(0, .22, (d, width)).astype("f"), np.zeros(width, "f"),
              rng.normal(0, .2, width).astype("f"), np.zeros(1, "f")]
    w, b, v, offset = params
    m, s = [[np.zeros_like(p) for p in params] for _ in range(2)]
    best, step = 0., 0
    snapshot = None
    for epoch in range(epochs):
        perm = rng.permutation(len(train))
        for start in range(0, len(train), 1024):
            batch = train[perm[start:start + 1024]]
            x, y = batch[:, :-1], batch[:, -1]
            h = np.tanh(x @ w + b)
            dz = (1 / (1 + np.exp(-(h @ v + offset))) - y) / len(y)
            dh = dz[:, None] * v * (1 - h * h)
            step += 1
            for p, g, first, second in zip(params, (x.T @ dh, dh.sum(0), h.T @ dz, dz.sum()), m, s):
                first *= .9
                first += .1 * g
                second *= .999
                second += .001 * g * g
                rate = .004 * (1 - .7 * epoch / epochs)
                p -= rate * (1 - .999 ** step) ** .5 / (1 - .9 ** step) * first / (np.sqrt(second) + 1e-8)
        logits = np.tanh(val[:, :-1] @ w + b) @ v + offset
        match = float(np.mean((logits > 0) == val[:, -1]))
        print(f"Epoch {epoch + 1}/{epochs} validation hand agreement {match:.3%}", flush=True)
        if match > best:
            best = match
            snapshot = dict(hidden=w.T.tolist(), bias=b.tolist(), output=v.tolist(),
                            offset=float(offset[0]), epoch=epoch + 1, agreement=round(match, 6))
    return snapshot


def evaluate(paths):
    """Play complete held-out charts via the same input path as the desktop UI."""
    from orbit.engine import Env
    from orbit.hands import plan_hands
    from orbit.replay import Stream

    scores, counts = [], Counter()
    for chart in charts(paths):
        env = Env(chart, record=False)
        plan = plan_hands(chart, env.start)
        Stream(plan.actions).play(env, env.stop)
        if len(env.results) != len(chart.notes):
            raise RuntimeError(f"Incomplete judgment for {chart.title}")
        scores.append(env.achievement)
        counts.update(env.counts)
    if not scores:
        raise ValueError("无剩余独立测试谱面")
    print(f"Held out {len(scores)} charts, mean {sum(scores) / len(scores):.4f}%, "
          f"minimum {min(scores):.4f}%, {sum(counts.values())} notes, {dict(counts)}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT / "charts")
    parser.add_argument("--train", type=int, default=1500, help="maximum training titles")
    parser.add_argument("--validation", type=int, default=48, help="titles for model selection")
    parser.add_argument("--epochs", type=int, default=12)
    parser.add_argument("--seed", type=int, default=2212)
    parser.add_argument("--out", type=Path, default=WEIGHTS)
    parser.add_argument("--evaluate", action="store_true",
                        help="play the remaining titles with the installed policy")
    args = parser.parse_args()
    if args.epochs < 1:
        parser.error("--epochs must be positive")
    (training, train_count), (validation, _), (held_out, _) = split_charts(
        args.root, args.seed, args.train, args.validation
    )
    if args.evaluate:
        evaluate(held_out)
        return
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    import numpy as np

    train, n = dataset(np, training)
    val, m = dataset(np, validation)
    print(f"Training {n} charts / {len(train)} actions, validation {m} / {len(val)}", flush=True)
    params = fit(np, train, val, args.epochs, args.seed)
    data = dict(version=1, seed=args.seed, train_titles=train_count,
                validation_titles=args.validation, train_charts=n, validation_charts=m,
                train_actions=len(train), validation_actions=len(val), **params)
    temp = args.out.with_suffix(".tmp")
    temp.write_text(json.dumps(data, allow_nan=False, indent=1) + "\n", encoding="utf8")
    temp.replace(args.out)
    print("Saved", args.out)


if __name__ == "__main__":
    main()
