"""A small learned left/right policy. Playback needs only the standard library."""

import json
from bisect import bisect_left
from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import groupby
from math import cos, dist, pi, sin, tanh
from pathlib import Path

from .chart import Note
from .zones import center

try:
    from math import sumprod
except ImportError:  # Training can also run on Python 3.10/3.11.
    def sumprod(x, y):
        return sum(a * b for a, b in zip(x, y, strict=True))

WEIGHTS = Path(__file__).with_name("hand_policy.json")
REST = ((-.51, .51), (.51, .51))
AIR_MS = 72.0  # milliseconds per board radius, before easing
MAX_SPEED = .023  # screen radii per millisecond
AIR, TAP, TOUCH, HOLD, SLIDE, FAN, SWEEP, ROLL, PALM, RIM, FINGERS = range(11)
INNER_RADIUS = .72  # inside the A sensors, with less travel between successive taps
BURST_GAP = 60.0
BURST_PRESS = 24.0
JACK_STYLES = ("auto", "inner", "mixed", "outer")
# Player-supplied top-end sixteenth-note alternation, at normal playback.
TRILL_BPM = 280
STEP_MS = 15_000 / TRILL_BPM


@dataclass(frozen=True, slots=True)
class Task:
    t: float
    end: float
    a: tuple
    b: tuple
    kind: int
    note: Note | None = None
    arc: tuple = ()
    alternating: bool = False
    grip_window: tuple = ()  # relative ms when a slide needs extra fingers
    burst: tuple = ()  # (first task index, minimum landing interval) for a short jack


def rest(hand, time):
    return Task(time, time, REST[hand], REST[hand], AIR)


def rim(zone, r):
    x, y = center(zone)
    return x * r / .824, y * r / .824


def paired_taps(times, keys):
    """Reserve disjoint pairs in a fast burst before joining longer arcs.

    For instance, in AA BC DD EF the second D may otherwise become the
    start of an unrelated sweep. Keep doubles as taps for the jack planner.
    """
    pairs = {}
    i = 0
    n = len(keys)
    while i + 5 < n:
        dt = times[i+1] - times[i]
        if not 30 <= dt < STEP_MS or (i and times[i] - times[i-1] < 1):
            i += 1
            continue
        j = i
        while j+1 < n:
            if (abs(times[j+1] - times[j] - dt) > 2 or (keys[j+1] - keys[j]) % 8 not in (0, 1, 7)
                    or (j+2 < n and times[j+2] - times[j+1] < 1)):
                break
            if j > i:
                a, b, c, d = keys[j-2:j+2]
                if (abs(times[j] - times[j-1] - dt) > 2 or a in (c, d) or b in (c, d)
                        or (a == b and c == d) or (b-a) % 8 == (c-b) % 8 == (d-c) % 8):
                    break
            j += 2
        if j-i < 6:
            i += 1
            continue
        # Leave a continuous turn at the end for the ordinary sweep planner.
        if j < n and abs(times[j] - times[j-1] - dt) <= 2:
            a, b, c = keys[j-2:j+1]
            if a != b and (b-a) % 8 == (c-b) % 8:
                j -= 2
        for k in range(i, j, 2):
            pairs[k] = [k, k+1] if keys[k] != keys[k+1] else [k]
            pairs[k+1] = [k+1]
        i = j
    return pairs


def pair_angle(key, sign, u):
    """Roll across adjacent A pads, easing in and out at their near edges."""
    return (key-.5)*pi/4 + sign*(.17 + (pi/4 - .34)*u*u*(3-2*u))


def rolling_chords(taps, times, keys):
    """Roll each K into its own A, then follow any two outward runs.
    Swapping two held buttons would produce no new edge.
    """
    i = 0
    while i+3 < len(taps):
        a, b = keys[i:i+2]
        step = times[i+2]-times[i]
        if (not 42 <= step < 2*STEP_MS or times[i+1] != times[i]
                or a == b
                or (i and times[i-1] == times[i])):
            i += 1
            continue
        sign = 1 if (a-b) % 8 == 1 else -1
        count = 0
        # Stop at the opposite pair instead of letting the wrists cross.
        while count < 5 and i+2*count+1 < len(taps):
            if count >= 2 and (b-a) % 8 not in (1, 7):
                break
            j = i+2*count
            shift = max(0, count-1)*sign
            wanted = {(a-1+shift)%8+1, (b-1-shift)%8+1}
            if (set(keys[j:j+2]) != wanted or abs(times[j]-times[i]-count*step) > 2
                    or times[j] != times[j+1] or any(t.kind != TAP for t in taps[j:j+2])
                    or (j+2 < len(taps) and times[j+2] == times[j])):
                break
            count += 1
        if count < 2:
            i += 2
            continue
        pair = []
        for index, direction in ((i, sign), (i+1, -sign)):
            angle = (keys[index]-.5)*pi/4
            second = times[i+2]
            arc = [(t, r*sin(angle), -r*cos(angle)) for t,r in (
                (times[i], 1.06), (second-8, 1.045), (second, .999), (second+13, .79))]
            for k in range(1, count-1):
                t = times[i+2*k+2]
                start = arc[-1][0]
                origin = max(0., k-1-.16)
                for m in range(1, 5):
                    theta = angle+direction*(origin+(k-.16-origin)*m/4)*pi/4
                    arc.append((start+(t-start)*m/4, .79*sin(theta), -.79*cos(theta)))
            pair.append(Task(arc[0][0], arc[-1][0]+14, arc[0][1:], arc[-1][1:],
                             SWEEP, taps[index].note, tuple(arc)))
        yield i, i+2*count, pair
        i += 2*count


def held_turns(taps, times, keys):
    """Keep turning on the screen while the other wrist holds one outer key."""
    for i, hold in enumerate(taps):
        if hold.kind != HOLD or hold.end-hold.t < 400:
            continue
        last = bisect_left(times, hold.note.end+1, i+1)
        run = []
        direction = crossings = 0
        for j in range(bisect_left(times, hold.t), last):
            if j == i:
                continue
            if taps[j].kind != TAP:
                run = []
                break
            if run:
                k = run[-1]
                delta = (keys[j]-keys[k]+4) % 8 - 4
                gap = abs(delta) == 2 and (keys[k]+delta//2-keys[i]) % 8 == 0
                if ((abs(delta) == 1 or gap) and delta*direction >= 0
                        and 24 <= (times[j]-times[k])/abs(delta) <= 55):
                    direction = 1 if delta > 0 else -1
                    crossings += gap
                else:
                    run = []
                    direction = crossings = 0
            run.append(j)
        if not run or crossings < 2:
            continue
        # Cross the held lane without lifting. A fresh button press there
        # would be impossible, but the matching A sensor is independent.
        arc = []
        for k, j in enumerate(run):
            steps = 4 * ((keys[j]-keys[run[k-1]])*direction % 8) if k else 1
            t = times[run[k-1]] if k else times[j]
            for sub in range(steps-1, -1, -1):
                theta = (keys[j]-.5-direction*(.16+sub/4))*pi/4
                arc.append((times[j]-(times[j]-t)*sub/steps,
                            INNER_RADIUS*sin(theta), -INNER_RADIUS*cos(theta)))
        yield run, Task(arc[0][0], arc[-1][0]+12, arc[0][1:], arc[-1][1:],
                        SWEEP, taps[run[0]].note, tuple(arc))


def sweeps(taps):
    """A turn can end on a hold. Stay there until the hand is free again."""
    times = [a.t for a in taps]
    keys = [int(a.note.zone[1]) for a in taps]
    pairs = {i: pair for i, pair in paired_taps(times, keys).items()
             if all(taps[j].kind == TAP for j in pair)}
    # A micro-hold that fits within a normal 32 ms press can be part
    # of a circular brush. Longer holds still stop the moving hand.
    sustain = [a.kind == HOLD and a.note.end - a.t > 32 for a in taps]
    used = set()
    for first, stop, strokes in rolling_chords(taps, times, keys):
        used.update(range(first, stop))
        yield from strokes
    for run, turn in held_turns(taps, times, keys):
        if not used.intersection(run):
            used.update(run)
            yield turn
    if used:
        pairs = {i: pair for i, pair in pairs.items() if not used.intersection(pair)}
    button_turns = set()
    for i, a in enumerate(taps):
        if i in used:
            continue
        if sustain[i]:
            yield a
            continue
        run = pairs.get(i, [i])
        for j in range(i + 1, len(taps)) if i not in pairs else ():
            dt = times[j] - a.t
            if dt > 92:
                break
            direction = (keys[j] - keys[i]) % 8
            # Very close paired columns can be swept as one motion per
            # side. The rendered stroke still takes the full travel time.
            if dt < 13 or j in used or j in pairs or direction not in (1, 7) or sustain[j]:
                continue
            candidate = [i, j]
            while not sustain[candidate[-1]]:
                k = candidate[-1]
                expected = times[k] + dt
                m = bisect_left(times, expected - 2, k + 1)
                while m < len(times) and times[m] <= expected + 2:
                    if (m not in used and m not in pairs and (keys[m] - keys[k]) % 8 == direction
                            and (dt <= 70 or not sustain[m])):
                        break
                    m += 1
                else:
                    break
                candidate.append(m)
            if len(candidate) >= 3 and len(candidate) > len(run):
                run = candidate
        if len(run) < 2:
            yield a
            continue
        used.update(run)
        sign = 1 if (keys[run[1]] - keys[i]) % 8 == 1 else -1
        # Mark screen and button runs separately during hand assignment.
        # The motion fitter moves fast screen runs out along the bezel.
        fast = len(run) == 2 or times[run[1]] - a.t < 38
        if not fast:
            # In parallel adjacent runs (34, 45, 56), changing wrists on
            # the same button keeps it depressed. Put one run on A so
            # each repeated key has an independent physical down edge.
            beats = tuple(times[j] for j in run)
            if any((beats, sign, (keys[i]-1+d) % 8) in button_turns for d in (-1, 1)):
                fast = True
            else:
                button_turns.add((beats, sign, keys[i]-1))
        radius, lead = (INNER_RADIUS, .16) if fast else (1.04, .34)
        angle = (keys[i] - .5 - sign * lead) * pi / 4
        arc = []
        for k in range(4 * (len(run) - 1) + 1):
            index, sub = divmod(k, 4)
            t = times[run[index]]
            if sub:
                t += (times[run[index + 1]] - t) * sub / 4
            if len(run) == 2:
                theta = pair_angle(keys[i], sign, k/4)
            else:
                theta = angle + sign * k * pi / 16
            arc.append((t, radius * sin(theta), -radius * cos(theta)))
        end = arc[-1][0] + 12
        if sustain[run[-1]]:
            end = max(end, taps[run[-1]].end)
        yield Task(a.t, end, arc[0][1:], arc[-1][1:], SWEEP, a.note, tuple(arc))


def shared_arcs(actions):
    """One continuous turn for branches sharing both an edge and its timing."""
    # A stacked rail or an identical first leg of a longer rail only needs
    # one glove. Keep every note in the chart and the judge. Compare the
    # duration of *each* leg, not just the two endpoints.
    shared = set()
    reuse = set()
    slides = (i for i, a in enumerate(actions) if a.kind in (SLIDE, FAN))
    for i in sorted(slides, key=lambda j: -len(actions[j].note.shapes)):
        a = actions[i]
        legs = tuple(zip(a.note.shapes, a.note.spans, strict=True))
        if (round(a.t, 3), legs) in shared:
            reuse.add(i)
        else:
            shared.update((round(a.t, 3), legs[:k]) for k in range(1, len(legs)+1))
            # A new rail can start at a joint and follow the rest of
            # this stroke. Only reuse legs with identical timing.
            t = a.t
            for k in range(1, len(legs)):
                t += legs[k-1][1]
                shared.add((round(t, 3), legs[k:]))
    actions = [a for i, a in enumerate(actions) if i not in reuse]
    indices = [i for i,a in enumerate(actions) if a.kind == SLIDE and len(a.note.shapes) == 1
               and a.note.shapes[0][1] in "<>^" and len(a.note.paths[0]) > 1]
    edges, paths, reuse = {}, {}, set()
    for i in sorted(indices, key=lambda i: (actions[i].t, -len(actions[i].note.paths[0]))):
        a = actions[i]
        path = a.note.paths[0]
        step = (a.note.end - a.t) / (len(path)-1)
        start, root, offset = a.t, i, 0
        for t, dt, j, k in edges.get(path[:2], ()):
            # A tempo change may shift the join slightly. On a slow turn,
            # compare both ends so a speed mismatch cannot accumulate.
            drift = (dt-step)*(len(path)-1)
            if ((abs(t-a.t) < 1 and abs(drift) < 1000/60)
                    or (min(dt, step) >= 200 and max(abs(t-a.t), abs(t-a.t+drift)) < 25)):
                # On a directed circle a common edge fixes all subsequent
                # sectors. Only extend beyond the previous stopping point.
                reuse.add(i)
                start, step, root, offset = actions[j].t, dt, j, k
                break
        old = paths.get(root, ())
        path = old[:offset] + path
        if len(path) <= len(old):
            continue
        paths[root] = path
        for k in range(max(0, len(old)-1), len(path)-1):
            edges.setdefault(path[k:k+2], []).append((start+k*step, step, root, k))

    # An overlapping train can go further than any individual shape.
    # Keep the original geometry for a wholly contained branch.
    crossings = set()
    for i, path in paths.items():
        a = actions[i]
        count = len(a.note.paths[0])-1
        if len(path) == count+1:
            continue
        step = (a.note.end-a.t)/count
        sign = 1 if (int(path[1][1])-int(path[0][1])) % 8 == 1 else -1
        arc = []
        for k in range(8*(len(path)-1)+1):
            angle = (int(path[0][1])-.5 + sign*k/8)*pi/4
            arc.append((a.t+k*step/8, .94*sin(angle), -.94*cos(angle)))
            if k % 8 == 0:
                crossings.add((round(arc[-1][0], 3), path[k//8]))
        actions[i] = replace(a, end=arc[-1][0]+6, b=arc[-1][1:], arc=tuple(arc))
    return [a for i,a in enumerate(actions) if i not in reuse and
            not (a.kind == TOUCH and (round(a.t, 3), a.note.zone) in crossings)]


def compact_doubles(actions):
    """Use the inner ring for fast paired jumps that outrun a button flight."""
    def shorten(i):
        hit = actions[i]
        pos = rim(hit.note.zone, INNER_RADIUS)
        end = hit.t+BURST_PRESS if hit.kind == TAP else hit.end
        actions[i] = replace(hit, a=pos, b=pos, end=end)

    previous = ()
    for _, group in groupby(enumerate(actions), key=lambda item: item[1].t):
        row = [i for i, _ in group]
        if len(row) != 2 or any(actions[i].note.kind not in ("tap", "hold")
                                or actions[i].kind not in (TAP, HOLD) for i in row):
            previous = ()
            continue
        a, b = (actions[i] for i in row)
        # A single before the pair has to return to at least one side.
        # Shorten that return as well as the final jump of the other wrist.
        j = row[0]-1
        if (j >= 0 and actions[j].kind == TAP and 40 <= a.t-actions[j].t <= 110
                and (not j or actions[j].t-actions[j-1].t >= 1)
                and actions[j].end+min(flight(actions[j], x) for x in (a, b)) > a.t+20):
            for k in (j, *row):
                if actions[k].end-actions[k].t < 100:
                    shorten(k)
            if j and actions[j-1].kind == TAP and 40 <= actions[j].t-actions[j-1].t <= 110:
                shorten(j-1)
        if max(a.end, b.end)-a.t > 100:
            previous = ()
            continue
        if previous:
            left, right = (actions[i] for i in previous)
            gap = a.t-left.t
            if 100 <= gap <= 165:
                reach = min(max(dist(left.a, x.a), dist(right.a, y.a)) for x, y in ((a, b), (b, a)))
                if reach*AIR_MS+40 > gap:
                    for i in previous+row:
                        shorten(i)
        previous = row


def tasks(chart):
    """Star heads and slide launches are separate, independently assignable tasks."""
    actions = []
    for n in chart.notes:
        if n.paths:
            a = rim(n.zone, .94)
            b = rim("A" + n.shapes[-1][-1], .94)
            end = n.end - min(24, .07 * (n.end - n.start))
            actions.append(Task(n.start, end, a, b, FAN if len(n.paths) > 1 else SLIDE, n))
        else:
            key = n.kind in ("tap", "hold")
            pos = rim(n.zone, 1.04) if key else center(n.zone)
            kind = HOLD if "hold" in n.kind else TAP if key else TOUCH
            end = max(n.t + 32, n.end - 25)
            actions.append(Task(n.t, end, pos, pos, kind, n))
    actions = shared_arcs(actions)
    # A slide launch puts a new finger down on A, which the manual judge also
    # accepts as the tap at that exact position. Don't send the other hand there.
    # BPM changes can leave simultaneous notes a fraction of a millisecond
    # apart. Use the same sub-ms tolerance across a rounding boundary.
    launches = {}
    for a in actions:
        if a.kind in (SLIDE, FAN):
            launches.setdefault(a.note.zone, []).append(a.t)
    for times in launches.values():
        times.sort()

    def at_launch(a):
        times = launches.get(a.note.zone, ())
        i = bisect_left(times, a.t-.5)
        return i < len(times) and times[i] <= a.t+.5

    # Duration-zero key holds also need just the launch edge.
    taps = [a for a in actions if a.note.kind in ("tap", "hold")
            and (a.note.end > a.t or not at_launch(a))]
    actions = [a for a in actions if a.note.kind not in ("tap", "hold")] + list(sweeps(taps))
    # Reserve hands for long gestures and precise button hits before nearby
    # touches. A TOUCH group can be rolled with the other hand over several frames.
    actions.sort(key=lambda a: (a.t, a.kind == TOUCH, -a.kind, a.a[0]))
    compact_doubles(actions)
    # In a fast burst use the smaller A ring and release sooner. Keep isolated
    # taps on the buttons, in particular when another hand is tracing a slide.
    for i, a in enumerate(actions):
        if a.kind != TAP:
            continue
        # Wider jumps in a fast stream benefit from the shorter travel
        # even a little below the threshold for adjacent keys.
        if any(0 <= j < len(actions) and actions[j].kind == TAP
               and 0 < abs(a.t - actions[j].t) <= (70 if dist(a.a, actions[j].a) > 1.25
                                                   else BURST_GAP)
               for j in (i - 1, i + 1)):
            pos = rim(a.note.zone, INNER_RADIUS)
            actions[i] = Task(a.t, a.t + BURST_PRESS, pos, pos, TAP, a.note)
    return actions


def burst_interval(previous, task):
    """Only an in-place second or third strike gets the short recovery."""
    if previous.burst and previous.burst == task.burst and previous.b == task.a:
        return task.burst[1]
    return None


def flight(previous, task):
    gap = max(10., dist(previous.b, task.a) * AIR_MS)
    interval = burst_interval(previous, task)
    if interval:
        return max(15., interval - (previous.end - previous.t))
    if (previous.kind in (TAP, ROLL) and task.kind in (TAP, SWEEP, ROLL)
            and previous.note.zone == task.note.zone):
        # The start of a sweep also needs a fresh press. Changing A to K
        # doesn't magically reset the same wrist's recovery time.
        gap = max(gap, 2 * STEP_MS - (previous.end - previous.t))
    return gap


def features(seq, i, previous):
    """State at launch, with two more actions of lookahead. Distances in radii."""
    a = seq[i]
    values = [*a.a, *a.b, min(1., (a.end - a.t) / 400), float(a.kind >= SLIDE),
              float(a.kind == HOLD), float(a.kind == TOUCH)]
    for last in previous:
        gap = a.t - last.end
        d = dist(last.b, a.a)
        slack = gap - flight(last, a)
        values.extend((*last.b, max(-1., min(1., gap / 400)), d,
                       max(-1., min(1., slack / 120)), float(gap < 0),
                       min(1., max(0., (a.t - last.t) / 250)), float(last.kind >= SLIDE)))
    for j in (i + 1, i + 2):
        if j >= len(seq) or seq[j].t - a.t > 650:
            values.extend((0., 0., 1., 1., 1., 1., 0.))
            continue
        nxt = seq[j]
        values.extend((*nxt.a, (nxt.t - a.t) / 650, dist(a.b, nxt.a),
                       dist(previous[0].b, nxt.a), dist(previous[1].b, nxt.a),
                       max(-1., min(1., (nxt.t - a.end - flight(a, nxt)) / 120))))
    return values


@lru_cache(1)
def model():
    with WEIGHTS.open(encoding="utf8") as f:
        data = json.load(f)
    if data["version"] != 1:
        raise ValueError("双手模型版本不匹配")
    return tuple(zip(data["hidden"], data["bias"], data["output"], strict=True)), data["offset"]


def choose(seq, i, previous):
    x = features(seq, i, previous)
    hidden, offset = model()
    logit = offset + sum(w * tanh(sumprod(x, row) + b) for row, b, w in hidden)
    return int(logit > 0)
