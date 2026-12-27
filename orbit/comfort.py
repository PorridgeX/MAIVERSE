"""Whole-chart hand assignment on timed, indivisible contact strokes.

The first pass owns timing, slide geometry and coverage. The second pass can
change the hand between contacts and try alternative key positions where a
different sensor cannot interact with a rail, TOUCH, hold or another contact.
"""
from bisect import bisect_right
from dataclasses import dataclass, replace
from functools import lru_cache
from math import cos, dist, hypot, sin

from .alternation import layouts
from .hand_policy import (
    AIR, AIR_MS, HOLD, INNER_RADIUS, REST, SLIDE, STEP_MS, SWEEP, TAP, Task,
    burst_interval, flight, pair_angle, rest, rim,
)
from .motion import ACCEL, RADIUS
from .zones import input_zone

IDLE_MS = 850.  # same return to rest as hands.approach
TURN_MS = 185.
CROSS = .2  # horizontal separation, in screen radii
TRAVEL = .65


@dataclass(eq=False, slots=True)
class Contact:
    home: int
    task: Task
    points: list
    crossing: tuple = (0., 0.)
    tail: Task | None = None

    def at(self, position):
        """Relocate a stationary tap without changing either edge time."""
        a = self.task
        if a.a == position:
            return self
        return Contact(self.home, replace(a, a=position, b=position),
                       [(a.t, *position, TAP), (a.end, *position, AIR)])


def crossing_cost(a, b):
    """Measure the extent and duration of a crossover for either assignment."""
    i = j = 0
    total = [0., 0.]
    extent = [0., 0.]
    continuous = [0., 0.]
    longest = [0., 0.]
    while i+1 < len(a) and j+1 < len(b):
        t, x = a[i][:2]
        u, y = a[i+1][:2]
        v, p = b[j][:2]
        w, q = b[j+1][:2]
        start, end = max(t, v), min(u, w)
        if end > start:
            dx, dp = (y-x)/(u-t), (q-p)/(w-v)
            first = x-p + dx*(start-t) - dp*(start-v)
            last = first + (dx-dp)*(end-start)
            for h, sign in enumerate((1, -1)):
                lo, hi = sorted((sign*first, sign*last))
                extent[h] = max(extent[h], hi-CROSS)
                if sign*first <= CROSS:
                    continuous[h] = 0.
                if hi > CROSS:
                    dt = end-start if lo >= CROSS else (end-start)*(hi-CROSS)/(hi-lo)
                    total[h] += dt
                    continuous[h] += dt
                    longest[h] = max(longest[h], continuous[h])
        i += u <= w
        j += w <= u
    # A wide simultaneous reach matters even on a short chord. Long
    # overlaps are uncomfortable even when the two hands barely cross.
    return tuple(ms/85 + max(span, span*span)*min(1., ms/24) + (max(0., run-500)/250)**2
                 for ms, span, run in zip(total, extent, longest))


def prepare(chart, seq):
    """Mark isolated key presses and charge each simultaneous interval once."""
    isolated, free = [], []
    # A sensor switch is safe only in a plain TAP gap. Include the early
    # detection window and wait past the last possible slide timeout.
    blocked = iter(sorted((n.t-150, n.end+601) for n in chart.notes if n.kind != "tap"))
    window = next(blocked, None)
    until = float("-inf")
    last = [None, None]
    for i, c in enumerate(seq):
        a = c.task
        other = last[1-c.home]
        overlaps = other is not None and other.task.end >= a.t
        if overlaps:
            # Every feasible route must put these two strokes on opposite
            # wrists. Neither of their contact positions may now be altered.
            c.crossing = crossing_cost(c.points, other.points)
        last[c.home] = c
        while window and window[0] <= a.end:
            until = max(until, window[1])
            window = next(blocked, None)
        alone = a.kind == TAP and not overlaps and (i+1 == len(seq) or seq[i+1].task.t > a.end)
        isolated.append(alone)
        free.append(alone and a.t > until)
    return isolated, free


@lru_cache(16)
def brush_path(first, second):
    """A compact turn with samples closer than the judge's interpolation step."""
    key = int(first[1])
    sign = 1 if (int(second[1])-key) % 8 == 1 else -1
    path = []
    for k in range(13):
        angle = pair_angle(key, sign, k/12)
        path.append((INNER_RADIUS*sin(angle), -INNER_RADIUS*cos(angle)))
    zones = [input_zone(*p) for p in path]
    if zones[0] == first and zones[-1] == second:
        return path, zones.index(second)
    return None


def brush(c, following):
    """Two adjacent keys can be one continuous inner-ring motion."""
    a, b = c.task, following.task
    dt = b.t-a.t
    if (b.alternating or not STEP_MS <= dt < 100
            or (int(b.note.zone[1])-int(a.note.zone[1])) % 8 not in (1, 7)):
        return None
    arc = brush_path(a.note.zone, b.note.zone)
    if not arc:
        return None
    path, hit = arc
    # Align the first real A contact, not the end of the sweep, to the
    # second hit. Keep the intervening E sensor and the final release.
    points = [(b.t if i == hit else a.t+dt*i/hit, *pos, SWEEP)
              for i, pos in enumerate(path)]
    if points[-1][0] >= b.end:
        return None
    points.append((b.end, *path[-1], AIR))
    task = Task(a.t, b.end, path[0], path[-1], SWEEP, a.note)
    # Remember which pad was pressed last for same-wrist recovery.
    tail = replace(b, b=path[-1])
    return Contact(c.home, task, points, tail=tail)


def variants(seq, isolated, free, style):
    """Offer one group at a time, with an optional edge covering two groups."""
    i = 0
    while i < len(seq):
        c = seq[i]
        a = c.task
        j = i+1
        # Keep same-lane alternations and K-to-A rolls intact. Reverse the
        # lead only for the entire group.
        if a.alternating:
            while j < len(seq):
                last, nxt = seq[j-1], seq[j]
                if (not nxt.task.alternating or last.home == nxt.home
                        or nxt.task.kind != a.kind or nxt.task.t-last.task.t > 130
                        or nxt.task.note.zone != a.note.zone):
                    break
                j += 1
        run = seq[i:j]
        choices = [(0., [(s.home ^ flip, s) for s in run]) for flip in (0, 1)]
        if j-i > 1 and a.kind == TAP and all(free[i:j]):
            # Reconsider the original inner/outer/mixed layout together
            # with both starting hands, keeping the selected style for 3+.
            choices = []
            for name, pair in layouts(int(a.note.zone[1])):
                if len(run) >= 3 and style not in ("auto", name):
                    continue
                for first in (c.home, 1-c.home):
                    steps = []
                    change = False
                    for k, s in enumerate(run):
                        h = first ^ (k % 2)
                        change |= s.task.a != pair[s.home]
                        steps.append((h, s.at(pair[h])))
                    # Prefer a separated mixed grip on a long run, unless
                    # the cost of getting into or out of it warrants a change.
                    choices.append((.35 * change + .12 * len(run) * (name != "mixed"), steps))
        elif isolated[i] and not a.alternating and hypot(*a.a) > 1 and (
                (i and a.t-seq[i-1].task.end <= 165)
                or (j < len(seq) and seq[j].task.t-a.end <= 165)):
            if free[i]:
                # Ordinary keys retain their button unless the inner
                # shortcut saves substantial effort.
                inner = c.at(rim(a.note.zone, .76))
                choices.extend((.46, [(h, inner)]) for h in (c.home, 1-c.home))
            else:
                # Near a rail or hold, shorten the flight by landing off
                # center on the same physical button. Stay clear of its seams.
                x, y = a.a
                for angle in (-.20, .20):
                    side = c.at((x*cos(angle)-y*sin(angle), y*cos(angle)+x*sin(angle)))
                    choices.extend((.16, [(h, side)]) for h in (c.home, 1-c.home))
        pair = None
        if free[i] and not a.alternating and j < len(seq) and free[j]:
            pair = brush(c, seq[j])
        yield choices, pair
        i = j


def shared_rails(left, right, lo, hi):
    """Interpolate two slides on a common clock, including staggered starts."""
    times = sorted({t for c in (left, right) for t, *_ in c.points if lo <= t < hi})

    def positions(row):
        i = 0
        for t in times:
            while row[i+1][0] <= t:
                i += 1
            t0, x, y, _ = row[i]
            t1, u, v, _ = row[i+1]
            w = (t-t0)/(t1-t0)
            yield t, x+(u-x)*w, y+(v-y)*w, SLIDE

    pairs = list(zip(positions(left.points), positions(right.points)))
    diff = [p[1]-q[1] for p, q in pairs]
    if not diff or max(diff) < .15 or min(diff) > -.15:
        return None
    origin = next(x > 0 for x in diff if abs(x) > .001)
    side = origin
    legs = [[], []]
    for k, (p, q) in enumerate(pairs):
        if abs(diff[k]) > .001 and (diff[k] > 0) != side:
            # A horizontal crossing does not imply that the contacts meet.
            a, b = pairs[k-1]
            if min(dist(p[1:3], q[1:3]), dist(a[1:3], b[1:3])) > .15:
                return None
            side = not side
        for h in (0, 1):
            legs[h].append(pairs[k][h ^ (side != origin)])
    return legs, side != origin


def side_handoffs(rows):
    """Follow the near exit of intersecting rails without stealing a later hit."""
    j = 0
    for i, left in enumerate(rows[0]):
        if left.task.kind != SLIDE:
            continue
        while j < len(rows[1]) and rows[1][j].task.end <= left.task.t:
            j += 1
        if j == len(rows[1]):
            break
        right = rows[1][j]
        if right.task.kind != SLIDE:
            continue
        lo, hi = max(left.task.t, right.task.t), min(left.task.end, right.task.end)
        if hi-lo < 100:
            continue
        result = shared_rails(left, right, lo, hi)
        if not result:
            continue
        legs, swap = result
        exits = (right, left) if swap else (left, right)
        if swap and any(k+1 < len(row) and end.task.end+15 > row[k+1].task.t
                        for k, row, end in zip((i, j), rows, exits)):
            continue
        tails = [[p for p in c.points if p[0] >= hi] for c in exits]
        for c, leg, tail in zip((left, right), legs, tails):
            c.points = [p for p in c.points if p[0] < lo] + leg + tail
            c.task = replace(c.task, end=tail[-1][0], b=tail[-1][1:3])
        j += 1


def relay_buttons(rows):
    """Hand over a held outer key in the free beat between two flanking holds.

    Both fingertips press the same button for 60 ms, at different positions.
    The next wrist cannot leave until the receiving hand has made contact.
    """
    transfers = []
    for h, row in enumerate(rows):
        other = rows[1-h]
        j = 0
        for c in row:
            a = c.task
            if a.kind != HOLD or a.end-a.t < 1200 or a.a != a.b or hypot(*a.a) <= 1:
                continue
            while j < len(other) and other[j].task.end <= a.t:
                j += 1
            if j+1 >= len(other):
                break
            before, after = other[j].task, other[j+1].task
            if (before.kind != HOLD or after.kind != HOLD or after.t-before.end < 260
                    or before.end-a.t < 350 or a.end-after.t < 350):
                continue
            x, y = a.a
            if (x-before.b[0])*(x-after.a[0]) > -.10:
                continue
            # Place the receiver toward the side which has just become free.
            angle = .24 if (x-before.b[0])*y > 0 else -.24
            dest = x*cos(angle)-y*sin(angle), y*cos(angle)+x*sin(angle)
            if input_zone(*dest) != input_zone(x, y):
                continue
            # Reserve actual flight on each side of the joint press.
            # The longer approach can need more than half the free beat.
            earliest = before.end + AIR_MS*dist(before.b, dest) + 25
            latest = after.t - 60 - AIR_MS*dist(a.a, after.a) - 25
            if earliest > latest:
                continue
            t = (earliest+latest)/2
            transfers.append((t, c, dest))
    if not transfers:
        return rows
    extra = []
    for t, c, dest in transfers:
        a = c.task
        extra.append(Contact(c.home, replace(a, t=t, a=dest, b=dest),
                             [(t, *dest, HOLD), (a.end, *dest, AIR)]))
        c.task = replace(a, end=t+60)
        c.points = [(a.t, *a.a, HOLD), (t+60, *a.a, AIR)]
    # Each relay changes the side of every subsequent stroke in the seed
    # plan. The whole-chart search can then choose either assignment again.
    out = [[], []]
    edges = sorted(t for t, _, _ in transfers)
    for c in sorted(rows[0]+rows[1]+extra, key=lambda c: c.task.t):
        c.home ^= bisect_right(edges, c.task.t) % 2
        out[c.home].append(c)
    return out


def proximity(hand, current, partner):
    """Penalize parking across the other wrist between consecutive landings."""
    if partner.kind == AIR or current.t <= partner.end:
        return 0.
    remaining = 1 - (current.t-partner.end)/360
    if remaining <= 0:
        return 0.
    dx = (1-2*hand)*(current.a[0]-partner.b[0])
    if dx < -.1:
        return 0.
    near = max(0., 1-abs(current.a[1]-partner.b[1]))
    return remaining * (max(0., dx)*(1.2+4*near) + 2.2*max(0., .23-dist(current.a, partner.b)))


@lru_cache(1024)
def _approach_cost(origin, hand, entry, exit_point, gap, timing, guarded, elapsed, crossing, repeat):
    """Kinematic costs before the turn, independent of the approach vector.

    Only numbers and positions are cached here. No chart or route is retained.
    """
    home = REST[hand]
    d = dist(origin, entry)
    # Charge the final return now and refund it if this hand moves again
    # before settling. This also makes expired states equivalent.
    cost = timing + TRAVEL * (d + dist(exit_point, home) - dist(origin, home))
    # Scale both by distance and by the speed needed. A short hop with
    # almost no time to accelerate can still be an uncomfortable motion.
    cost += 1.1 * max(0., d - gap/135)**2
    cost += 3.6 * max(0., 100*d/(gap+12) - .67)**2
    if guarded:
        cost += 1.5*min(6., crossing)
        # Minimum peak acceleration for a straight rest-to-rest flight.
        # A short slide may already have momentum, so this is a cost.
        need = 4*RADIUS*d*1e6/max(gap, 1)**2
        cost += min(8., 1.25*max(0., need/ACCEL-.8)**2)
        lateral = entry[0]*RADIUS-(2*hand-1)*.1825
        reach = hypot(lateral, entry[1]*RADIUS+.10, .35)
        cost += 100*max(0., reach-.49)**2
    if repeat:
        # A planted wrist can repeat with the fingers without a full lift.
        cost += .35 * max(0., (115-elapsed)/30)**2
    else:
        cost += .68 * max(0., (168-elapsed)/60)**2
        cost += 2.8 * max(0., (114-elapsed)/20)**2
    return cost, d


def move(wrist, hand, target, guarded=False):
    """Incremental cost, plus the information a subsequent move will need."""
    contact, incoming = wrist
    old, a = contact.task, target.task
    gap = a.t-old.end
    last = contact.tail or old
    short = flight(last, a)-gap
    timing = 0.
    if short > 1e-6:
        # Do not lock a whole alternating run into a crossed posture
        # because one transition needs a few extra ms. The motion pass
        # reserves the FULL flight by moving the actual landing times.
        if (not guarded or gap < 15 or short > 42 or old.kind not in (TAP, SWEEP)
                or a.kind not in (TAP, SWEEP) or last.note.zone == a.note.zone):
            return None
        timing = 10+.5*short

    origin = old.b
    cost, d = _approach_cost(origin, hand, a.a, a.b, gap, timing, guarded,
                             a.t-old.t, target.crossing[hand], burst_interval(old, a))
    delta = None
    if gap <= TURN_MS and d > .4:
        dx, dy = a.a[0]-origin[0], a.a[1]-origin[1]
        if incoming:
            cost += .55 * max(0., -dx*incoming[0]-dy*incoming[1])
        if a.end-a.t <= 70:
            delta = (dx, dy)
    # A transient crossover can shorten a move. Sustained crossings and
    # parking a hand across the body for a hold are a different tradeoff.
    outside = max(0., (1-2*hand) * (a.a[0]+a.b[0]) * .5)
    cost += outside * (.43 + min(2., (a.end-a.t)/550))
    if a.kind == HOLD:
        cost += min(1., outside/.4) * min(3., (a.end-a.t)/400)
    cost += target.crossing[hand]
    cost += .035 * (hand != target.home)
    return cost, (target, delta)


def extend(paths, choices, future, idle, guarded):
    """Keep the least effort to each distinct pair of wrist states."""
    missing = object()  # None is a cached infeasible move.
    for bias, steps in choices:
        # For each step, costs and state changes depend on one wrist at a
        # time. Reuse them across pairs without reordering paths or sums.
        transitions = [(hand, c, {}, {}) for hand, c in steps]
        for pair, (total, link) in paths.items():
            cost = total + bias
            for hand, c, moves, waits in transitions:
                wrist, other = pair[hand], pair[1-hand]
                result = moves.get(wrist, missing)
                if result is missing:
                    origin = idle[hand] if c.task.t-wrist[0].task.end > IDLE_MS else wrist
                    result = moves[wrist] = move(origin, hand, c, guarded)
                if result is None:
                    break
                effort, new = result
                cost += effort
                wait = waits.get(other)
                if wait is None:
                    gap = c.task.t-other[0].task.end
                    if gap > IDLE_MS:
                        still = idle[1-hand]
                    elif other[1] and gap > TURN_MS:
                        still = (other[0], None)
                    else:
                        still = other
                    near = proximity(hand, c.task, still[0].task) if guarded else 0.
                    if c.task.burst and c.task.burst == still[0].task.burst:
                        near += 2.5
                    wait = waits[other] = still, near
                still, near = wait
                cost += near
                pair = (still, new) if hand else (new, still)
            else:
                prior = future.get(pair)
                if prior is None or cost < prior[0]:
                    future[pair] = cost, (link, steps)


def arrange(chart, rows, start, style, *, guarded=False):
    """Dynamic programming to the last stroke, then recover the entire route.

    Key by both occupied wrists, including short-lived approach vectors.
    Only histories with the same future choices and costs can be merged.
    There is no cutoff after a fixed number of notes or a tempo change.
    """
    if guarded:
        side_handoffs(rows)
        rows = relay_buttons(rows)
    seq = sorted(rows[0]+rows[1], key=lambda c: c.task.t)
    isolated, free = prepare(chart, seq)
    idle = tuple((Contact(h, rest(h, start), []), None) for h in (0, 1))
    paths = {idle: (0., None)}
    ahead = {}
    for choices, brush_pair in variants(seq, isolated, free, style):
        # The previous brush has already reached this group's exit. A
        # brush starting here competes with separate strikes one step later.
        future, ahead = ahead, {}
        extend(paths, choices, future, idle, guarded)
        if brush_pair:
            combined = [(.85, [(h, brush_pair)]) for h in (0, 1)]
            extend(paths, combined, ahead, idle, guarded)
        if not future and not ahead:
            return rows
        paths = future

    _, link = min(paths.values(), key=lambda item: item[0])
    result = [[], []]
    while link:
        link, steps = link
        for hand, c in reversed(steps):
            result[hand].append(c)
    for row in result:
        row.reverse()
    return result
