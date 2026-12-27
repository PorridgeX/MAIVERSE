"""Turn the learned hand choices into physical contacts and a matching 2D replay."""

from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import groupby
from math import ceil, dist, hypot

from .alternation import alternate, jack_end, pace_trills, short_jacks
from .comfort import Contact, IDLE_MS, arrange
from .hand_policy import (
    AIR, FAN, FINGERS, HOLD, INNER_RADIUS, JACK_STYLES, MAX_SPEED, PALM, REST, ROLL, SLIDE, SWEEP,
    TAP, TOUCH, choose, flight, rest, rim, tasks,
)
from .palms import FAN_GRIP, FINGER_OFFSETS, cover, footprint, open_hand, palm_tasks
from .zones import center, input_zone, locate, neighbors, ring

# Experiment parameters in screen radii and milliseconds, not measured cabinet limits.
FAN_SPAN = FAN_GRIP[0]
TAP_ADVANCE = 15.0  # less than one 60 Hz frame, only used to make room for a move


@dataclass
class HandPlan:
    tracks: list
    actions: list
    skipped: int


def interpolate(p, q, u):
    return p[0] + (q[0] - p[0]) * u, p[1] + (q[1] - p[1]) * u


def samples(p, q):
    return max(1, ceil(dist(p, q) / .045))


def adjacent_touches(a, b):
    """Is there a direct stroke between the two sensors without a third edge?"""
    if b.note.zone not in neighbors(a.note.zone):
        return False
    count = samples(a.b, b.a)
    return all(locate(*interpolate(a.b, b.a, k/count)) in (a.note.zone, b.note.zone)
               for k in range(1, count))


def touch_runs(actions):
    """Follow TOUCH streams, reserving separate hands for simultaneous tasks."""
    out = []
    i = 0
    while i < len(actions):
        a = actions[i]
        i += 1
        if a.kind != TOUCH or a.arc:
            out.append(a)
            continue
        if i < len(actions) and actions[i].t - a.t < 1:
            # Brush two adjacent pads when both wrists would otherwise
            # be occupied at a launch, a third touch or the next beat.
            b = actions[i]
            before = i > 1 and a.t - actions[i-2].t < 1
            after = actions[i+1] if i+1 < len(actions) else None
            crowded = before or (after and after.t-a.t < 1)
            if after and after.kind == TOUCH and 30 <= after.t-a.t <= 100:
                crowded = True
            if b.kind == TOUCH and not b.arc and crowded and adjacent_touches(a, b):
                a = replace(a, end=a.t+52, b=b.a, arc=((a.t, *a.a), (a.t+36, *b.a)))
                i += 1
            out.append(a)
            continue
        arc = [(a.t, *a.a)]
        prev = a
        while i < len(actions):
            b = actions[i]
            if (b.kind != TOUCH or b.arc or not 18 <= b.t - prev.t <= 95
                    or dist(prev.a, b.a) > (b.t - prev.t) * MAX_SPEED
                    or (i+1 < len(actions) and actions[i+1].t - b.t < 1)):
                break
            # D and E rings cross an intermediate sensor between pads.
            # Keep that actual contact, and require time to travel the arc.
            z, w = prev.note.zone, b.note.zone
            circular = (z[0] in "DE" and w[0] == z[0] and (int(z[1])-int(w[1])) % 8 in (1, 7)
                        and dist(prev.a, b.a) <= (b.t-prev.t)*.014)
            if not circular and not adjacent_touches(prev, b):
                break
            if len(arc) > 1:
                _, x, y = arc[-2]
                if (prev.a[0]-x)*(b.a[0]-prev.a[0]) + (prev.a[1]-y)*(b.a[1]-prev.a[1]) < -.01:
                    break
            arc.append((b.t, *b.a))
            prev = b
            i += 1
        out.append(a if len(arc) < 2 else replace(a, end=prev.t+16, b=prev.b, arc=tuple(arc)))
    return out


def spread(axis):
    x, y = axis
    r = hypot(x, y)
    return -y * FAN_SPAN / r, x * FAN_SPAN / r


def fan_path(a, b):
    # One hand fans out across the inner ring, then sweeps the two outer edges.
    dx, dy = spread(a)
    return [a, (0., 0.), (.86 * b[0] + dx, .86 * b[1] + dy),
            (.86 * b[0] - dx, .86 * b[1] - dy), b]


@lru_cache(1024)
def rail(shape):
    from .player import geometry

    return [(x * .94 / 240, y * .94 / 240) for x, y in geometry(shape)[0]]


def slide_points(task):
    n = task.note
    if task.kind == FAN:
        yield fan_path(task.a, task.b), n.spans[0]
        return
    try:
        curves = [rail(shape) for shape in n.shapes]
    except (KeyError, ValueError, AttributeError, AssertionError):
        # The same fallback as the chart view, interpolated before hit testing.
        curves = [[center(z.split("|")[0]) for z in n.paths[0]]]
        curves[0][0], curves[0][-1] = task.a, task.b
        yield curves[0], sum(n.spans)
        return
    yield from zip(curves, n.spans, strict=True)


def glide(track, start, end, destination):
    """Smoothstep in the air, with a bounded speed including between keyframes."""
    origin = track[-1][1:3]
    if end <= start or dist(origin, destination) < .00001:
        return
    # Do not serialize the same hover twice after rounding to 100 ns.
    if start - track[-1][0] > .0001:
        track.append((start, *origin, AIR))
    for k in range(1, 8):
        u = k / 8
        p = interpolate(origin, destination, u * u * (3 - 2 * u))
        track.append((start + u * (end - start), *p, AIR))


def approach(track, hand, t, dest, prepare=False):
    last = track[-1][0]
    if t - last > IDLE_MS:
        glide(track, last, last + 250, REST[hand])
        track.append((last + 250, *REST[hand], AIR))
        last += 250
    d = dist(track[-1][1:3], dest)
    # Stage an open hand just above the target before a train. The finger
    # stays off the panel until the scheduled down edge.
    wait = min(45., max(0., t-last-100-d*92)) if prepare and d > .2 else 0.
    if wait < .001:
        wait = 0.
    glide(track, max(last, t - wait - 100 - d * 92), t - wait, dest)
    if wait > 0:
        track.append((t - wait, *dest, AIR))


def trace(track, task, at):
    """Follow actual slide geometry with duration proportional to each leg's span."""
    if task.kind in (PALM,FINGERS) or (task.kind == SLIDE and task.arc):
        if not task.arc:
            return max(at+32, task.end)
        for t, x, y in task.arc[1:]:
            at = max(t, at + dist(track[-1][1:3], (x, y)) / MAX_SPEED)
            track.append((at, x, y, task.kind))
        return at + task.end - task.arc[-1][0]
    if task.kind in (ROLL, TOUCH):
        for t, x, y in task.arc[1:]:
            track.append((at + (t-task.t), x, y, task.kind))
        return at + (task.end-task.t)
    if task.kind == SWEEP:
        lag = max(0., at-task.t) if len(task.arc) == 5 else 0.
        for t, x, y in task.arc[1:]:
            at = max(t + lag, at + dist(track[-1][1:3], (x, y)) / MAX_SPEED)
            track.append((at, x, y, SWEEP))
        return max(at + 12, task.end)
    n = task.note
    scale = max(0., (task.end - at - 6) / (n.end - n.start))
    for points, span in slide_points(task):
        lengths = [dist(p, q) for p, q in zip(points, points[1:])]
        length = sum(lengths)
        step = max(1 / MAX_SPEED, span * scale / max(length, .00001))
        for point, d in zip(points[1:], lengths):
            if d > 0:
                at += step * d
                track.append((at, *point, task.kind))
    return at + 6


def contact(x, y, fan=None):
    down = {input_zone(x, y)}
    if fan and hypot(x, y) <= 1:
        # The two fingertips pass opposite B pads as the palm crosses C.
        # Open along the launch tangent, then close before the outer sweep
        # so the tips don't catch the neighboring key or a later star.
        narrow, wide, outer, inner = FAN_GRIP
        u = min(1., max(0., (outer-hypot(x, y))/(outer-inner)))
        scale = 1 + (wide/narrow-1)*u*u*(3-2*u)
        dx, dy = fan[0]*scale, fan[1]*scale
        down.update((locate(x + dx, y + dy), locate(x - dx, y - dy)))
    down.discard(None)
    return frozenset(down)


def changes(track):
    """Sample the rendered polyline, including intermediate sensors on fast swipes."""
    previous = frozenset()
    fan = None
    for i, (at, x, y, kind) in enumerate(track):
        if kind == AIR:
            if previous:
                previous = frozenset()
                yield at, previous
            continue
        if kind == FAN and track[i - 1][3] != FAN:
            fan = spread((x, y))
        end, u, v, _ = track[i + 1]
        count = samples((x, y), (u, v))
        for k in range(count):
            p = interpolate((x, y), (u, v), k / count)
            if kind == PALM:
                down = footprint(*p)
            elif kind == FINGERS:
                down = footprint(*p, FINGER_OFFSETS)
            else:
                down = contact(*p, fan if kind == FAN else None)
            if down != previous:
                yield at + (end - at) * k / count, down
                previous = down


def inputs(tracks):
    """Coalesce simultaneous changes into complete snapshots, as in manual play."""
    events = [(t, i, down) for i, track in enumerate(tracks) for t, down in changes(track)]
    hands = [frozenset(), frozenset()]
    previous = frozenset()
    for t, group in groupby(sorted(events), key=lambda row: row[0]):
        for _, hand, contact_set in group:
            hands[hand] = contact_set
        down = hands[0] | hands[1]
        if down != previous:
            yield t, sorted(down)
            previous = down


def stroke(task, at):
    """Contact keyframes including the lift, with no airborne motion."""
    points = [(at, *task.a, task.kind)]
    if task.arc or task.kind >= SLIDE:
        end = trace(points, task, at)
    elif task.kind == TAP:
        end = at + (task.end - task.t)
    else:
        end = max(at + 32, task.end)
    if task.grip_window:
        # The centre finger stays down for the entire slide. Opening or
        # closing the others changes only the footprint, never the path.
        lo,hi = task.grip_window
        points = [(t,x,y,k if lo <= t-at <= hi else SLIDE) for t,x,y,k in points]
    points.append((end, *task.b, AIR))
    return points


def rail_section(task, path, begin, end):
    lengths = [0.]
    for p, q in zip(path, path[1:]):
        lengths.append(lengths[-1] + dist(p, q))
    if not 0 < lengths[-1] <= (end-begin)*.014:
        return None
    arc = tuple((begin+(end-begin)*d/lengths[-1], *p) for d,p in zip(lengths,path))
    return replace(task, t=begin, end=end+6, a=path[0], b=path[-1], arc=arc)


def split_loop(task, burst):
    """Brush a slow loop before a trill and come back for the last sector."""
    if len(burst) < 6 or any(a.kind != TAP for a in burst):
        return None
    n = task.note
    if burst[0].t-task.t < 360 or n.target-burst[-1].t < 190:
        return None
    curve = rail(n.shapes[0])
    # Split inside the penultimate pad. The first movement must never
    # enter the last one or the original judge would finish the rail early.
    zone = n.paths[0][-2]
    near = [i for i,p in enumerate(curve) if locate(*p) == zone]
    if not near:
        return None
    cut = near[len(near)//2]
    if any(locate(*p) == n.paths[0][-1] for p in curve[:cut+1]):
        return None
    pieces = []
    for path, begin, end in ((curve[:cut+1], task.t, burst[0].t-120),
                             (curve[cut:], n.target-75, n.target+35)):
        piece = rail_section(task, path, begin, end)
        if not piece:
            return None
        pieces.append(piece)
    return pieces


def split_around_chords(task, burst):
    """Pause a slow turn at real A pads to let both hands take TOUCH chords."""
    anchors = [a for a in burst if a.note.kind == "touchhold" and a.note.zone == "C"
               and a.end-a.t > 450]
    path = task.note.paths[0]
    if not 2 <= len(anchors) <= len(path)-2 or len(set(path)) != len(path):
        return None
    if any(a.kind != TOUCH and a not in anchors for a in burst) or any(
            sum(b.kind == TOUCH and b.t == a.t for b in burst) < 3 for a in anchors):
        return None
    curve = rail(task.note.shapes[0])
    pieces, start, begin = [], 0, task.t
    for i, a in enumerate(anchors):
        # Resume from the same sensor. Leave one sector for the final
        # stroke and keep the end pad clear until the star arrives.
        sector = round((i+1)*(len(path)-2)/len(anchors))
        indices = [k for k,p in enumerate(curve) if locate(*p) == path[sector]]
        if not indices:
            return None
        stop = indices[len(indices)//2]
        piece = rail_section(task, curve[start:stop+1], begin, a.t-140)
        if not piece:
            return None
        pieces.append(piece)
        # The side palm lifts well before the central hold finishes.
        start, begin = stop, min(a.end+90, a.t+310)
    tail = rail_section(task, curve[start:], max(begin,task.note.target-105), task.note.target+50)
    if tail:
        return pieces+[tail]


def checkpoints(task):
    """Indices into the rendered stroke, including repeated visits in order."""
    points = stroke(task, task.t)[:-1]
    pads = [locate(x,y) for _,x,y,_ in points]
    indices = []
    j = 0
    for checkpoint in task.note.paths[0]:
        zones = checkpoint.split("|")
        while j < len(pads) and pads[j] not in zones:
            j += 1
        start = j
        while j < len(pads) and pads[j] in zones:
            j += 1
        if j == start:
            return points, []
        indices.append((start+j)//2)
    indices[0], indices[-1] = 0, len(points)-1
    return points, indices


def leave_tail(task, nearby):
    """Push to a real gate, lift, then enter the final zone at its target.

    Walk the ordered checkpoints, not the first occurrence of the exit
    sensor: circles and chains can visit the very same pad earlier.
    """
    n = task.note
    points, gates = checkpoints(task)
    if len(gates) < 3:
        return
    curve = [p[1:3] for p in points]
    cut = gates[-2]
    final = n.paths[0][-1].split("|")
    # A slow rail may turn back into a pad previously crossed by the
    # prefix. The actual final approach needs an unambiguous fresh edge.
    entry = next((i for i in range(cut, len(curve)) if locate(*curve[i]) in final), None)
    if entry is None or entry <= cut:
        return
    lengths = [0.]
    for p,q in zip(curve,curve[1:]):
        lengths.append(lengths[-1]+dist(p,q))
    # Continue a short distance into the exit so that smoothing at lift
    # cannot leave the fingertip just outside its boundary.
    stop = min(len(curve)-1, bisect_left(lengths, lengths[entry]+.16))
    tail_length = lengths[stop]-lengths[cut]
    if tail_length < .1:
        return
    finish_ms = max(90., 42+135*tail_length)
    entry_ms = finish_ms*(lengths[entry]-lengths[cut])/tail_length
    finish = n.target-entry_ms
    # Leave time for an airborne move on either side of a chord. An
    # earlier push can use the interval after the star head. Do not shift
    # the launch if another TAP relies on its exact A-sensor edge.
    press = max(135., 55+lengths[cut]*126)
    begin = task.t
    following = [b for b in nearby if b.t < finish-55 and b.t > task.t+1]
    if following and not any(abs(b.t-task.t) < 1 and b.zone == n.zone for b in nearby):
        due = following[0].t-125-press
        begin = min(begin, max(n.t+160, begin-300, due))
    if finish-begin-press < 260:
        return
    head = rail_section(task, curve[:cut+1], begin, begin+press)
    tail = rail_section(task, curve[cut:stop+1], finish, finish+finish_ms)
    if head and tail:
        return head, tail


def tail_choices(chart, seq):
    """Offer two independent hand assignments before allocating the taps."""
    events = [n for n in chart.notes if not n.paths]
    times = [n.t for n in events]
    launches = Counter((round(n.start, 3), n.zone) for n in chart.notes if n.paths)
    for i,task in enumerate(seq):
        n = task.note
        if task.kind != SLIDE or task.arc or n.end-n.start < 900:
            continue
        # Stacked stems and fork handoffs are already a shared gesture.
        # A free-standing cut can break the timing of its other branch.
        if launches[round(n.start, 3), n.zone] > 1:
            continue
        nearby = events[bisect_left(times, task.t-1):bisect_left(times, n.target-60)]
        # For a moderate rail with no intervening work the extra lift and
        # return would only add travel. Very slow rails can rest in the gap.
        if n.end-n.start < 1600 and not any(b.t > task.t+50 for b in nearby):
            continue
        parts = leave_tail(task, nearby)
        if parts:
            yield i, parts


def exchange_sides(a, b, meeting):
    """Brush to an intersection, lift, and take the outgoing lane on each side."""
    parts = []
    p, q = a.note.paths[0], b.note.paths[0]
    for task in (a, b):
        points, cuts = checkpoints(task)
        if not cuts:
            return None
        curve = [row[1:3] for row in points]
        # One hand covers the common pad. The other stays a sector short,
        # so the two wrists never have to pass through the same place.
        i = int(task is b and p[0] == q[0])
        j = meeting-int(task is b)
        parts.append(rail_section(task, curve[cuts[i]:cuts[j]+1], task.t, task.t+820))
        if meeting+1 < len(cuts)-2:
            parts.append(rail_section(task, curve[cuts[meeting+1]:cuts[-2]+1],
                                      task.t+1120, task.t+1920))
        if task is a or p[-1] != q[-1]:
            parts.append(rail_section(task, curve[cuts[-2]:], task.note.target-200, task.note.target+135))
    return parts if all(parts) else None


def paired_rails(a, b):
    """Give a shared stem to one hand. Keep both real branches of a fork."""
    p, q = a.note.paths[0], b.note.paths[0]
    if min(len(p), len(q)) < 4:
        return None
    if a.end-a.t > 3600 and len(a.note.shapes) == len(b.note.shapes) == 1:
        if (len(p) == len(q) == 9 and p[0] == p[-1] and p == q[::-1]
                and all(z.startswith("A") for z in p)):
            return exchange_sides(a, b, 4)
        if (p[0] != q[0] and p[2] == q[2] == "C" and p[-1] != q[-1]
                and len(p) == len(q) and p.count("C") == q.count("C") == 1):
            return exchange_sides(a, b, 2)
    if p[-1] != q[-1]:
        # Keep both distinct arms of the fork, including any lead-in
        # before the common stem. Share only time-aligned checkpoints.
        size = min(len(p), len(q))
        for same, run in groupby(range(size), key=lambda k: p[k] == q[k]):
            if not same:
                continue
            common = list(run)
            first, after = common[0], common[-1] + 1
            if len(common) < 3 or after >= size or first == 1:
                continue
            pa, ca = checkpoints(a)
            pb, cb = checkpoints(b)
            if not ca or not cb or any(abs(pa[ca[k]][0]-pb[cb[k]][0]) >= 55 for k in common):
                return None
            tail = tuple(row[:3] for row in pb[cb[after]:])
            if len(tail) < 2:
                return None
            parts = [a]
            if first:
                lead = tuple(row[:3] for row in pb[:cb[first-1]+1])
                parts.append(replace(b, arc=lead, b=lead[-1][1:], end=lead[-1][0]+8))
            return parts+[replace(b, arc=tail, t=tail[0][0], a=tail[0][1:])]
        return None
    if abs(a.note.target-b.note.target) > 1:
        return None
    if (p[:3] == q[:3] and p[2] == "C" and p[3] != q[3] and p[-2] != q[-2]
            and a.end-a.t >= 3200 and len(a.note.shapes) == len(b.note.shapes) == 1):
        # Trace to C once, then brush the sides independently. Keep the
        # common end untouched while the stars travel over the cleared area.
        parts = []
        for task in (a, b):
            path = task.note.paths[0]
            curve = rail(task.note.shapes[0])
            cuts = []
            for z in ("C", path[3], path[-2]):
                match = [k for k,pos in enumerate(curve) if locate(*pos) == z]
                if not match:
                    return None
                cuts.append(match[len(match)//2])
            mid, start, stop = cuts
            if not mid < start < stop or any(locate(*pos) == path[-1] for pos in curve[mid:stop]):
                return None
            if task is a:
                parts.append(rail_section(a, curve[:mid+1], a.t, a.t+400))
                parts.append(rail_section(a, curve[stop:], a.note.target-125, a.note.target+90))
            parts.append(rail_section(task, curve[start:stop+1], a.t+680, a.t+1380))
        if all(parts):
            return parts
        return None
    # Converging lanes. Lift one hand in its last distinct sensor, so
    # that the other can complete the common path without a collision.
    shared = 0
    for x, y in zip(reversed(p), reversed(q)):
        if x != y:
            break
        shared += 1
    if shared < 3 or shared >= min(len(p), len(q))-1:
        return None
    points, indices = checkpoints(b)
    if not indices:
        return None
    cut = indices[-shared-1]
    arc = tuple(row[:3] for row in points[:cut+1])
    return [a, replace(b, arc=arc, b=arc[-1][1:], end=arc[-1][0]+8)]


def touch_times(track, seq, nearby):
    """Match each new contact to at most one pending TOUCH on that pad."""
    left, prev, times = set(nearby), frozenset(), {}
    for t, down in changes(track):
        for z in down-prev:
            j = next((k for k in sorted(left) if seq[k].note.zone == z
                      and abs(seq[k].t-t) <= 120), None)
            if j is not None:
                left.remove(j)
                times[j] = t
        prev = down
    return times


def reached(track, seq, nearby):
    return set(touch_times(track, seq, nearby))


def paired_brush(seq, i, j, last):
    """Try sweeping two vertical bands of TOUCHes, possibly into a rim pair."""
    batch = seq[i:j]
    if len(batch) < 5 or batch[-1].t-batch[0].t > 180:
        return None
    start, end = batch[0].t, batch[-1].t
    pads = {a.note.zone for a in batch}
    if len(pads) != len(batch):
        return None
    # With a spread five-pad chord, sweep from the previous release
    # through C. Reverse the stroke on successive chords.
    centre = "C" in pads and all(z[0] in "CBE" for z in pads)
    field = centre and (len(pads) >= 7 or (len(pads) == 5 and start == end
                                         and all(z[0] in "CE" for z in pads)))
    if not field and (len(batch) < 8 or end-start < 40 or sum(z[0] == "E" for z in pads) < 3):
        return None
    # The middle of each column reaches both adjacent B pads and E.
    # Curve inward at the seam to take top/bottom E and D together.
    seam = ("E1" in pads or {"A1","A8"} <= pads, "E5" in pads or {"A4","A5"} <= pads)
    opposed = seam == (True, True) and {a.note.zone for a in batch[:2]} == {"E3", "E7"}
    up = sum(a.a[1] for a in batch[:2]) > sum(a.a[1] for a in batch[-2:])
    if start == end:
        up = last is None or last.b[1] >= 0
    if field:
        # A pair of star heads can precede the sweep by only a few ms.
        # Leave time for the buttons to release and the hands to travel.
        end = max(end, start+55)
        if i and seq[i-1].kind == TAP and start-seq[i-1].t < 25:
            end = max(end, start+132)
    rim_pair = False
    if j+1 < len(seq) and 0 < seq[j].t-end <= 35 and abs(seq[j+1].t-seq[j].t) < 1:
        pair = {a.note.zone for a in seq[j:j+2] if a.kind == TAP}
        if pair == ({"A1","A8"} if up else {"A4","A5"}):
            j += 2
            end = seq[j-1].t
            rim_pair = True
    moves = []
    remaining = set(range(i,j))
    # Take an inner TOUCH column through B and E. A wider line across
    # every A pad can finish both pending circular slides before launch.
    inner = (field and not rim_pair and len(pads) >= 7 and j < len(seq)
             and seq[j].kind == SLIDE and seq[j].note.t <= start)
    radius, tip = (.28, .40) if inner else (.4, .7)
    for side in (-1, 1):
        path = [(radius,-radius), (radius,0.), (radius,radius)]
        if seam[0] or (up and rim_pair):
            path.insert(0, (.14,-tip))
        if seam[1] or (not up and rim_pair):
            path.append((.14,tip))
        if opposed:
            path = path[2:] if side < 0 else path[2::-1]
        elif up:
            path.reverse()
        step = max(23, (end-start)/(len(path)-1))
        if field:
            step = min(step, 32)
        if last and last.kind == TAP and start-last.t < 25 and end-start >= 130:
            step = min(step, (end-start-40)/(len(path)-1))
        arc = tuple((end-step*(len(path)-1-k), side*x, y) for k,(x,y) in enumerate(path))
        move = replace(batch[0], kind=PALM, t=arc[0][0], a=arc[0][1:],
                       b=arc[-1][1:], arc=arc, end=end+16)
        if last and move.t < last.end:
            return None
        remaining -= reached(stroke(move, move.t), seq, remaining)
        moves.append(move)
    if not remaining:
        return j, moves


def brush_runs(seq):
    i = 0
    last = None
    while i < len(seq):
        j = i+1
        if seq[i].kind == TOUCH:
            while j < len(seq) and seq[j].kind == TOUCH and seq[j].t-seq[j-1].t < 40:
                j += 1
            brush = paired_brush(seq, i, j, last)
            if brush:
                i, moves = brush
                yield from moves
                last = moves[-1]
                continue
        yield from seq[i:j]
        last = seq[j-1]
        i = j


def launch_chord(a, b, band):
    """Land on intervening rim pads, then spread out into the two slides."""
    if not all(t.kind == TOUCH and t.note.zone[0] in "AD" for t in band):
        return None
    zones = frozenset(t.note.zone for t in band)
    heads = {a.note.zone, b.note.zone}
    middle = zones - heads
    if not heads <= zones or not 2 <= len(middle) <= 5:
        return None
    poses = cover(middle, frozenset())
    if len(poses) == 1 and middle <= footprint(*poses[0]):
        tap = open_hand(replace(band[0], t=a.t-105), poses[0], a.t-72)
        if min(flight(tap, s) for s in (a,b)) <= 72:
            return tap


def shared_turn(seq, times, i, covered):
    """A straight rail ending a chain can be the first arm of a V.

    Keep the first rail's actual motion, then continue from the elbow.
    Require the same direction, start and elbow time, not just a crossing.
    """
    a = seq[i]
    if len(a.note.shapes) != 1 or a.note.shapes[0][1] != "V":
        return False
    shape = a.note.shapes[0]
    start, mid, end = shape[0], shape[2], shape[3]
    if (int(mid)-int(end)) % 8 not in (2, 6):
        return False
    for j in range(i-1, bisect_left(times, a.note.t-1)-1, -1):
        prior = seq[j]
        n = prior.note
        if (j in covered or prior.kind != SLIDE or prior.arc or n.shapes[-1] != start+"-"+mid
                or abs(n.end-n.spans[-1]-a.t) > 1 or abs(n.end-a.t-(a.note.end-a.t)/2) > 1):
            continue
        head = tuple(row[:3] for row in stroke(prior, prior.t)[:-1])
        curve = rail(mid+"-"+end)
        tail = rail_section(a, curve, head[-1][0], a.end-6)
        if tail and dist(head[-1][1:], curve[0]) < .001:
            seq[j] = replace(prior, b=tail.b, end=tail.end, arc=head+tail.arc[1:])
            return True
    return False


def anticipate_arc(a, following):
    """Pass the first pad before it opens for a later key on the same lane."""
    imminent = [s for s in following if s.kind in (TAP, SWEEP) and 85 <= s.t-a.t <= 160]
    if not imminent:
        return a
    lead = 0.
    for t, pads in changes(stroke(a, a.t)):
        for hit in imminent:
            if hit.note.zone in pads and 90 < hit.t-t <= 150:
                lead = max(lead, 155-(hit.t-t))
    if 0 < lead <= 65:
        return replace(a, t=a.t-lead, end=a.end-lead)
    return a


def inset_sweep(a, seq, nearby):
    """Trace alternating E and A pads when TOUCHes shadow a button run."""
    if len(a.arc) < 9 or a.end-a.arc[-1][0] > 13 or hypot(*a.a) < 1:
        return None
    # Only ordinary button turns have four substeps per sector at one radius.
    if any(hypot(x, y) < 1 for _, x, y in a.arc):
        return None
    _, x, y = a.arc[0]
    _, u, v = a.arc[1]
    sign = 1 if x*v-y*u > 0 else -1
    key = int(a.note.zone[1])
    beats = a.arc[::4]
    step = beats[1][0]-a.t
    targets = {(round(seq[j].t, 3), seq[j].note.zone): j for j in nearby if seq[j].kind == TOUCH}
    arc, taken = [], set()
    for k in range(len(beats)+1):
        t = beats[k][0] if k < len(beats) else beats[-1][0]+step
        edge = ring("E", key + int(sign < 0))
        hit = targets.get((round(t, 3), edge))
        if hit is None:
            if k == len(beats):
                break
            return None
        taken.add(hit)
        arc.append((t, *center(edge)))
        if k < len(beats):
            arc.append((t+step/2, *rim(ring("A", key), INNER_RADIUS)))
        key += sign
    move = replace(a, a=arc[0][1:], b=arc[-1][1:], arc=tuple(arc), end=arc[-1][0]+12)
    if reached(stroke(move, move.t), seq, taken) == taken:
        return move, taken


def prepare_slides(seq):
    """Make room for two-handed bursts and brush TOUCH pads along short lines."""
    times = [a.t for a in seq]
    covered, tails = set(), []
    for i, a in enumerate(seq):
        if a.kind == SWEEP and i+1 < len(seq) and times[i+1]-a.t < 1:
            nearby = range(bisect_left(times, a.t-1), bisect_right(times, a.end+55))
            match = inset_sweep(a, seq, nearby)
            if match:
                seq[i], hits = match
                covered.update(hits)
            continue
        if i in covered or a.kind != SLIDE or a.arc:
            continue
        if shared_turn(seq, times, i, covered):
            covered.add(i)
            continue
        if (i+4 < len(seq) and seq[i+1].kind == SLIDE and times[i+4]-a.t < .01
                and (not i or a.t-seq[i-1].end > 200)):
            end = bisect_right(times, a.t+.01)
            tap = launch_chord(a, seq[i+1], seq[i+2:end])
            if tap:
                tails.append(tap)
                covered.update(range(i+2,end))
        if (a.end-a.t > 1700 and i+1 < len(seq) and abs(times[i+1]-a.t) < .01
                and (not i or a.t-times[i-1] > 1)):
            b = seq[i+1]
            if (b.kind == SLIDE and not b.arc and abs(b.end-a.end) < .01
                    and (i+2 == len(seq) or times[i+2] >= a.end
                         or (a.note.shapes[0] == b.note.shapes[0] and a.b != b.b))):
                pair = paired_rails(a, b)
                if pair:
                    covered.update((i, i+1))
                    tails.extend(pair)
                    continue
        if len(a.note.shapes) != 1:
            continue
        shape = a.note.shapes[0][1:-1]
        if (shape in ("<", ">", "^") and a.end-a.t < 450
                and (not i or a.t-times[i-1] >= 85)
                and (i+1 == len(seq) or times[i+1]-a.t >= 85)):
            seq[i] = a = anticipate_arc(a, seq[i+1:bisect_right(times, a.t+160)])
        if (shape in ("-", "<", ">", "^") and a.end-a.t < 150 and i and i+1 < len(seq)
                and seq[i-1].kind == seq[i+1].kind == TAP
                and seq[i-1].note.zone == a.note.zone == seq[i+1].note.zone
                and 95 <= times[i+1]-a.t <= 150 and a.t-times[i-1] >= 100):
            # Start the fast stroke between the two key presses, before
            # contact on the inner A pad could take the next press.
            seq[i] = replace(a, t=times[i+1]-155)
            continue
        if shape == "-" and i+1 < len(seq):
            # A new contact on the A pad would steal the next button hit.
            # When there is enough time, let that hit launch the line.
            hit = seq[i+1]
            if (hit.kind == TAP and hit.note.zone == a.note.zone and 55 <= hit.t-a.t <= 150
                    and a.end-hit.t >= dist(a.a, a.b)/.021+10
                    and (not i or a.t-times[i-1] > 1)
                    and (i+2 == len(seq) or times[i+2] > a.end)):
                seq[i] = replace(a, t=hit.t)
                covered.add(i+1)
                continue
        if shape in ("<", ">", "^") and 310 <= a.end-a.t <= 640:
            # Alternating half-turns. Finish each brush early enough for
            # the same hand to return to its own button for the next head.
            nearby = seq[i+1:bisect_right(times, a.note.end+1)]
            home = next((b for b in nearby if b.kind == TAP and b.note.zone == a.note.zone
                         and abs(b.t-a.note.end) < 1), None)
            if home and any(b.kind == SLIDE and abs(b.t-home.t) < 1
                            and b.note.paths[0][1:] == a.note.paths[0][:0:-1] for b in nearby):
                release = home.t-flight(a, home)-5
                if release >= a.note.target-110 and release-a.t >= 220:
                    seq[i] = replace(a, end=release)
        if shape in ("p", "q") and a.end-a.t >= 1300:
            parts = split_loop(a, seq[i+1:bisect_left(times, a.end)])
            if parts:
                seq[i] = parts[0]
                tails.append(parts[1])
        if shape in ("<", ">", "^") and a.end-a.t >= 1800:
            parts = split_around_chords(a, seq[i+1:bisect_left(times, a.end)])
            if parts:
                seq[i] = parts[0]
                tails.extend(parts[1:])
        if shape not in ("-", "<", ">", "^") or a.end-a.t > 475:
            continue
        nearby = [j for j in range(bisect_left(times,a.t-5), bisect_right(times,a.note.end+.01))
                  if j not in covered and (seq[j].kind == TOUCH or
                      (seq[j].note.kind == "touchhold" and seq[j].note.end == seq[j].t))]
        if not nearby:
            continue
        if a.end-a.t > 300:
            inner = {seq[j].note.zone for j in nearby if seq[j].note.zone[0] == "E"}
            if shape == "-" or len(inner) < 4:
                continue
        # Count actual new contacts, including those between the path knots.
        # A straight through C can use the existing fingertip. Open the
        # hand only when it reaches additional pads in the same stroke.
        points = stroke(a, a.t)
        hit = reached(points, seq, nearby)
        if len(hit) < len(nearby):
            # Avoid clearing the end of another, slower slide whose
            # star is already active while the line is being brushed.
            protected = {b.note.paths[0][-1] for b in seq[i+1:bisect_right(times, a.t+1000)]
                         if b.kind == SLIDE and b.note.t <= a.end and b.note.target > a.end+300}
            # A line is already pressing its start pad. Widening that
            # initial contact cannot add a new edge to a later loop there.
            if shape == "-" and protected == {a.note.zone} and any(
                    j != i and seq[j].kind in (SLIDE, PALM) and seq[j].note.paths
                    and seq[j].note.zone == a.note.zone
                    for j in range(bisect_left(times, a.t-1), bisect_right(times, a.t+1))):
                protected.discard(a.note.zone)
            # On a straight line the palm can also ride a little inside
            # the arrows. Keep the A endpoints and all intermediate pads.
            for scale in ((1., .88) if shape == "-" else (1.,)):
                wide_track = [(t,x*scale,y*scale,PALM if kind else AIR) for t,x,y,kind in points]
                wide = reached(wide_track, seq, nearby)
                if not wide > hit or (protected and any(
                        protected & pads for _,pads in changes(wide_track))):
                    continue
                if scale != 1:
                    pads = iter(changes(wide_track))
                    if any(not any(z in down for _,down in pads) for z in a.note.paths[0]):
                        continue
                arc = tuple(row[:3] for row in wide_track[:-1])
                seq[i] = replace(a, kind=PALM, arc=arc, a=arc[0][1:], b=arc[-1][1:], end=points[-1][0])
                hit = wide
                if len(hit) == len(nearby):
                    break
        covered.update(hit)
    out = [a for i,a in enumerate(seq) if i not in covered]
    if tails:
        out.extend(tails)
        out.sort(key=lambda a: a.t)
    # Only promote an already widened brush. Ordinary rails can wait
    # while the player takes the surrounding chord first.
    for j, a in enumerate(out):
        if a.kind == PALM and a.note.paths:
            while j and out[j-1].kind == TOUCH and abs(a.t-out[j-1].t) < .001:
                out[j-1], out[j] = a, out[j-1]
                j -= 1
    return out


def timed_contacts(hand, schedule, start):
    # Budget flight time backwards along this hand. A chain of late hits can
    # often be avoided by starting the first tap a little ahead of the beat.
    aims = [task.t for task, _ in schedule]
    for i in range(len(schedule) - 2, -1, -1):
        task = schedule[i][0]
        following = schedule[i + 1][0]
        if task.kind == TAP and not task.alternating and not task.burst and task.note.zone != following.note.zone:
            travel = flight(task, following)
            latest = aims[i + 1] - travel - (task.end - task.t)
            aims[i] = max(task.t - TAP_ADVANCE, min(task.t, latest))

    # Then enforce the real release time and reach of the preceding gesture.
    row = []
    release = start
    previous = rest(hand, start)
    for (task, points), aim in zip(schedule, aims):
        at = max(aim, release + flight(previous, task))
        if at != points[0][0]:
            points = stroke(task, at)
        if (previous.kind == task.kind == TOUCH and not previous.arc
                and previous.note.t == task.note.t and at - row[-1].points[-2][0] < 100
                and adjacent_touches(previous, task)):
            # Keep the complete downstroke together, including the movement
            # between neighboring pads. It must never change hands mid-brush.
            points = row.pop().points[:-1] + points
        release = points[-1][0]
        actual = replace(task, t=points[0][0], a=points[0][1:3], end=release)
        row.append(Contact(hand, actual, points))
        previous = task
    return row


def hand_track(hand, row, start, limited=False):
    track = [(start, *REST[hand], AIR)]
    if limited:
        from .motion import landing_times

        times = landing_times(row)
        if times and times[0] <= start:
            times = [t+start+1-times[0] for t in times]
    for i, contact in enumerate(row):
        task = contact.task
        at = times[i] if limited else task.t
        approach(track, hand, at, task.a, task.alternating)
        if at == task.t:
            track.extend(contact.points)
        else:
            track.extend((at+(t-task.t), x, y, k) for t, x, y, k in contact.points)
    last = track[-1][0]
    glide(track, last, last + 250, REST[hand])
    track.append((last + 250, *REST[hand], AIR))
    return track


def fit_rows(rows, start):
    from .motion import bounded_tracks

    return bounded_tracks([hand_track(h, row, start, True) for h, row in enumerate(rows)])


def fitted_hands(rows, start):
    """Check a fitted stroke against its own physical contacts before replay."""
    from .motion import rim_turns, finish_strokes

    rim_turns(rows)
    tracks = fit_rows(rows, start)
    changed = False
    for row, track in zip(rows, tracks):
        # A landing budget always separates successive downstrokes by air.
        # Index by actual edges so delayed approaches use their fitted times.
        starts = None

        def touched(i, tail_ms=None):
            nonlocal starts
            if starts is None:
                starts = [j for j in range(1, len(track)) if track[j][3] and not track[j-1][3]]
            j = k = starts[i]
            while track[k][3]:
                k += 1
            if tail_ms:
                j = bisect_left(track, (track[k][0]-tail_ms,), j, k)
            return set().union(*(pads for _, pads in changes(track[j:k+1])))

        changed |= finish_strokes(row, touched)
    return fit_rows(rows, start) if changed else tracks


def visible_plan(tracks, skipped):
    """Always replay the exact rounded contacts sent to the canvas."""
    frames = [[(round(t / 1000, 8), round(x, 7), round(y, 7), kind)
               for t, x, y, kind in track] for track in tracks]
    visible = [[(t*1000, x, y, k) for t, x, y, k in track] for track in frames]
    return HandPlan(frames, list(inputs(visible)), skipped)


def release_for_jump(task, previous, schedules, ready, preferred=None):
    """Lift near the end of a long button hold to start a necessary flight."""
    if task.kind not in (TAP, HOLD):
        return
    if min(ready) <= task.t+40:
        if preferred is None or ready[preferred] <= task.t+15:
            return
        candidates = (preferred,)
    else:
        candidates = sorted((0, 1), key=ready.__getitem__)
    for h in candidates:
        old = previous[h]
        if (old.kind != HOLD or old.note.kind != "hold" or old.end-old.t < 500
                or not -20 <= task.t-old.note.end <= 85):
            continue
        # Limit anticipation to a short release gesture. Keep the hold
        # through its scored sustain and always budget the full flight.
        gap = flight(old, task)
        end = max(old.note.end-125, task.t-gap)
        if end+gap > task.t+28 or end >= old.end:
            continue
        action, points = schedules[h][-1]
        schedules[h][-1] = replace(action, end=end), points[:-1]+[(end, *old.b, AIR)]
        previous[h] = replace(old, end=end)
        ready[h] = end+gap
        break


def hold_side(task, upcoming, i):
    """Free the outside wrist for a second sustained key, even if it starts later."""
    if task.kind != HOLD or task.note.kind != "hold" or task.end-task.t < 900:
        return None
    for j in range(i, len(upcoming)):
        other = upcoming[j]
        if task.end-other.t < 750:
            break
        if (other.kind == HOLD and other.note.kind == "hold" and other.end-other.t >= 750
                and abs(task.a[0]-other.a[0]) > .2):
            return int(task.a[0] > other.a[0])
    return int(task.a[0] > 0)


def chord_hand(hand, previous, ready, task, other):
    """Compare both assignments before committing a wrist to the first key."""
    def delay(h):
        partner = previous[1-h]
        return max(ready[h]-task.t, partner.end+flight(partner, other)-other.t)

    late = delay(hand)
    limit = 60 if task.note.br or other.note.br or task.kind != TAP or other.kind != TAP else 35
    if late > limit and delay(1-hand) < late-5:
        return 1-hand
    return hand


def trill_exits(seq):
    """Finish a fast ABAB trill with two K-to-A rolls at a staggered launch.

    One wrist continues down the first rail. The other rolls inward for
    its final tap so it can reach the second launch across the panel.
    """
    def roll(tap, t):
        return ((tap.t, *rim(tap.note.zone, 1.06)), (t-10, *rim(tap.note.zone, 1.04)),
                (t, *rim(tap.note.zone, .999)))

    for i in range(len(seq)-5, -1, -1):
        if not seq[i].alternating or seq[i+2].kind != SLIDE:
            continue
        a, b, first, last, second = seq[i:i+5]
        if (a.kind != TAP or b.kind != TAP or last.kind != TAP or second.kind != SLIDE
                or first.arc or first.note.zone != a.note.zone or second.note.zone != a.note.zone
                or b.note.zone != last.note.zone or dist(first.a, last.a) < 1.25
                or not 30 <= first.t-a.t <= 110 or not 35 <= last.t-b.t <= 110
                or not 0 < second.t-last.t <= 65 or first.end <= second.t):
            continue
        path = stroke(first, first.t+4)
        rail_arc = roll(a, first.t) + tuple(pt[:3] for pt in path[:-1])
        t = last.t-12
        free_arc = roll(b, t) + ((t+14, *rim(b.note.zone, INNER_RADIUS)),)
        seq[i:i+4] = [
            replace(first, t=a.t, a=rail_arc[0][1:], arc=rail_arc, end=path[-1][0]),
            replace(b, kind=ROLL, a=free_arc[0][1:], b=free_arc[-1][1:], arc=free_arc, end=t+20),
        ]


def plan_hands(chart, start, *, jack_style="auto", video_hands=False, lookahead=True,
               limit_motion=False):
    if jack_style not in JACK_STYLES:
        raise ValueError("未知的纵连拆法")
    base = prepare_slides(tasks(chart))

    # Retain the assignments only while comparing candidates. A local
    # cleanup can then preserve the winning left/right split.
    assigned = {} if limit_motion and lookahead and not video_hands else None

    def schedule(seq):
        return _schedule(chart, start, seq, jack_style, video_hands, lookahead, limit_motion,
                         assigned=assigned)

    if not lookahead or video_hands:
        return schedule(base)
    from .rail_brushes import prefer_brushes
    from .touch_strokes import prefer_strokes, remove_doubles

    # Preserve the actual, possibly split, slide tasks of the winning plan.
    # Work on those strokes so widening a slide cannot undo a handoff.
    sources = {}
    def remember(seq):
        plan = schedule(seq)
        sources[id(plan)] = seq
        return plan

    def allocate(seq):
        return _tail_plan(chart, seq, remember)

    plan = prefer_brushes(chart, base, allocate(base), allocate)
    plan = prefer_strokes(chart, sources[id(plan)], plan, schedule)
    return remove_doubles(chart,plan,assigned[id(plan)],start) if assigned is not None else plan


def _tail_plan(chart, base, schedule):
    choices = dict(tail_choices(chart, base))
    if not choices:
        return schedule(base)
    from .gestures import preserves, replay, setbacks

    plan = normal = strict = None
    for _ in range(2):
        # Starting with the full task list recovers chords which a wrist
        # following the whole star may have discarded before lookahead.
        seq = [piece for i,a in enumerate(base) for piece in choices.get(i, (a,))]
        candidate = schedule(sorted(seq, key=lambda a: a.t))
        played = replay(chart, candidate)
        checked = None
        # No reference can improve on a complete CP replay in both modes.
        # Avoid scheduling the entire chart twice in this common case.
        if played.counts["CRITICAL"] == len(chart.notes):
            checked = replay(chart, candidate, False)
            if checked.counts["CRITICAL"] == len(chart.notes):
                return candidate
        if plan is None:
            plan = schedule(base)
            normal = replay(chart, plan)
        lost = list(setbacks(normal, played))
        if not lost and preserves(normal, played):
            strict = strict or replay(chart, plan, False)
            checked = checked or replay(chart, candidate, False)
            lost = list(setbacks(strict, checked))
            if not lost and preserves(strict, checked):
                return candidate
        # A neighbouring slide may have reached the reserved exit, even
        # via a legal skip. Restore only the proposals around that conflict.
        safe = {i:parts for i,parts in choices.items() if not any(
            b.t < base[i].end+250 and b.end > parts[0].t-250 for b in lost)}
        if not safe or len(safe) == len(choices):
            break
        choices = safe
    return plan


def _schedule(chart, start, seq, jack_style, video_hands, lookahead, limit_motion, *, assigned=None):
    seq = touch_runs(list(palm_tasks(brush_runs(seq))))
    pace_trills(seq)
    if jack_style == "auto":
        trill_exits(seq)
        if not video_hands:
            short_jacks(seq)
    filmed = {}
    if video_hands:
        from .imitation import predictions

        filmed = {id(n): int(p > .5) for n, p in predictions(chart)}
    previous = [rest(h, start) for h in (0, 1)]
    schedules = [[], []]
    skipped = 0
    i = 0
    while i < len(seq):
        task = seq[i]
        end = jack_end(seq, i)
        if end > i + 1:
            run = alternate(seq[i:end], previous, seq[end:end+2], jack_style)
            if run:
                skipped += end - i - sum(2 if a.kind == ROLL else 1 for _, a in run)
                for hand, strike in run:
                    schedules[hand].append((strike, stroke(strike, strike.t)))
                    previous[hand] = strike
                i = end
                continue
        # A filmed key has its own hand prediction. Existing constraints
        # below still own reach, recovery and already occupied wrists.
        hand = filmed.get(id(task.note)) if task.kind in (TAP, HOLD) else None
        if task.burst:
            hand = next((h for h, old in enumerate(previous) if old.burst == task.burst), None)
        if hand is None:
            hand = choose(seq, i, previous)
        # Keep the hand on the side of the incoming cluster free to take
        # the centre from its partner during a sustained handoff.
        if (task.note.zone == "C" and i+1 < len(seq) and seq[i+1].t == task.t
                and seq[i+1].kind == PALM and seq[i+1].arc):
            hand = int(seq[i+1].a[0] < 0)
        i += 1
        ready = [max(task.t, p.end + flight(p, task)) for p in previous]
        anchor_side = hold_side(task, seq, i)
        release_for_jump(task, previous, schedules, ready, anchor_side)
        # A wrist already finishing at the next launch can take that
        # slide again. Keep the original lift: a star head may need it.
        # The other hand must be able to reach the simultaneous far tap.
        if (task.kind == SLIDE and i < len(seq) and seq[i].kind == TAP
                and abs(task.t-seq[i].t) < 1 and dist(task.a, seq[i].a) > 1):
            for h, old in enumerate(previous):
                partner = previous[1-h]
                if (old.kind == SLIDE and old.b == task.a and 0 <= task.t-old.end <= 45
                        and ready[h] <= task.t+10 and partner.end+flight(partner,seq[i]) <= seq[i].t+15):
                    hand = h
                    break
        # Respect occupied hands and reachability even if the network guesses wrong.
        if ready[hand] > ready[1 - hand] + 16:
            hand = 1 - hand
        if i < len(seq) and seq[i].t-task.t < 1 and (i == 1 or task.t-seq[i-2].t >= 1):
            other = seq[i]
            keys = (task.kind in (TAP, HOLD) and other.kind in (TAP, HOLD)
                    and task.note.kind != "touchhold" and other.note.kind != "touchhold")
            launch = (task.kind == SLIDE and other.kind == TAP and dist(task.a, other.a) > 1
                      and ready[1-hand] <= task.t+40)
            if keys or launch:
                hand = chord_hand(hand, previous, ready, task, other)
        # When both are within the TOUCH window, avoid keeping the
        # forearms crossed for an entire multi-second chord.
        if task.kind == PALM and task.end-task.t > 450 and abs(task.b[0]) > .12:
            side = int(task.b[0] > 0)
            if ready[side] <= task.t+90:
                hand = side
        if anchor_side is not None:
            if max(ready) <= task.t+15 and (i == len(seq) or seq[i].t > task.t+100
                    or previous[1-anchor_side].end + flight(previous[1-anchor_side], seq[i]) <= seq[i].t+15):
                hand = anchor_side
        # For a long slide beside a hold or ending in a long jump,
        # reserve the hand on the hold's side if both hands can arrive.
        if (task.kind == SLIDE and task.end-task.t >= 900 and i < len(seq)
                and seq[i].kind == HOLD and seq[i].end-seq[i].t >= 900
                and (abs(seq[i].t-task.t) < 1
                     or (0 <= seq[i].t-task.end < 50 and dist(task.b,seq[i].a) > 1.5))):
            other = seq[i]
            side = int(other.a[0] < 0)
            partner = previous[1-side]
            if ready[side] <= task.t+15 and partner.end+flight(partner,other) <= other.t+15:
                hand = side
        if task.kind == TAP:
            other = previous[1-hand]
            if (other.kind == HOLD and other.note.zone == task.note.zone
                    and other.end > task.t and hypot(*other.b) > 1):
                # The button is still depressed. The matching A sensor
                # is a physically separate place to make a fresh edge.
                pos = center(task.note.zone)
                task = replace(task, a=pos, b=pos)
                ready[hand] = max(task.t, previous[hand].end + flight(previous[hand], task))
        t = ready[hand]
        late = t - task.t
        budget = 145 if task.kind >= SLIDE or task.kind == TOUCH else 85
        # After two simultaneous holds, a whole TOUCH run can still be
        # reached late. Only delay it into free space before the next note.
        if task.kind == TOUCH and task.arc and (i == len(seq) or task.end + late + 70 < seq[i].t):
            budget = 200
        if late > budget:
            skipped += len(task.arc) if task.kind == TOUCH and task.arc else 1
            continue
        points = stroke(task, t)
        schedules[hand].append((task, points))
        previous[hand] = replace(task, t=t, end=points[-1][0])
    rows = [timed_contacts(h, schedule, start) for h, schedule in enumerate(schedules)]
    if lookahead and not video_hands:
        rows = arrange(chart, rows, start, jack_style, guarded=limit_motion)
    if limit_motion:
        from .gestures import refine

        def render(trial, tracks=None):
            plan = visible_plan(fit_rows(trial, start) if tracks is None else tracks, skipped)
            if assigned is not None:
                assigned[id(plan)] = trial
            return plan

        plan = render(rows, fitted_hands(rows, start))
        if lookahead and not video_hands:
            return refine(chart, rows, plan, render)
        return plan

    def raw(trial):
        tracks = [hand_track(h, row, start) for h, row in enumerate(trial)]
        frames = [[(round(t / 1000, 7), round(x, 5), round(y, 5), kind)
                   for t, x, y, kind in track] for track in tracks]
        return HandPlan(frames, list(inputs(tracks)), skipped)

    plan = raw(rows)
    if lookahead and not video_hands and any(a.kind == FAN for a in seq):
        from .gestures import prefer_fans, replay

        return prefer_fans(chart, rows, plan, raw, replay(chart, plan), None, guarded=False)
    return plan
