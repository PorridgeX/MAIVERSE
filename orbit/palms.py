"""Fit TOUCH chords and fast streams to physical hand placements in screen units."""

from dataclasses import replace
from functools import lru_cache
from itertools import groupby
from math import atan2, cos, dist, hypot, pi, sin

from .engine import groups
from .hand_policy import HOLD, MAX_SPEED, PALM, TAP, TOUCH, flight
from .zones import center, locate, neighbors

# Effective contact samples of an open glove, not independent fingertips.
# At a panel radius of 26 cm their full width is 12.5 cm. Every sample
# moves with the hand. No sensor outside the panel is touched by a palm.
RADIUS = .24
OFFSETS = ((0., 0.), (-RADIUS, 0.), (RADIUS, 0.), (0., -RADIUS), (0., RADIUS))
# The same contact pattern with the fingers only half open.
FINGER_OFFSETS = tuple((x*.5, y*.5) for x,y in OFFSETS)
# Half-width at the rim and centre, then radii where the fingers start
# opening and reach full span. Also used by the canvas contact markers.
FAN_GRIP = (.18, RADIUS, .50, .12)


def footprint(x, y, offsets=OFFSETS):
    return frozenset(z for dx, dy in offsets if (z := locate(x + dx, y + dy)))


@lru_cache(1)
def placements():
    # Keep the most central placement of each attainable sensor combination.
    best = {}
    for i in range(-22, 23):
        for j in range(-22, 23):
            pos = (i*.04, j*.04)
            if hypot(*pos) > .88:
                continue
            pads = footprint(*pos)
            if len(pads) < 2:
                continue
            cost = sum(dist(center(z), pos)**2 for z in sorted(pads))
            if pads not in best or cost < best[pads][0]:
                best[pads] = cost, pos
    return [(pads, pos) for pads, (_, pos) in best.items()]


@lru_cache(1024)
def cover(wanted, sustained):
    """Find one or two open palms for a connected group of sensors."""
    choices = []
    hit = frozenset()
    while len(choices) < 2:
        left = wanted - hit
        def value(candidate):
            pads, pos = candidate
            if choices and dist(choices[0], pos) < .34:
                return -100, 0
            return (4*len(left & pads) + 2*len(left & sustained & pads)
                    - len(pads - wanted) - len(pads & hit), -hypot(*pos))
        pads, pos = max(placements(), key=value)
        if value((pads, pos))[0] <= 0:
            break
        hit |= wanted & pads
        choices.append(pos)
        # The unmodified judge assists a connected group only after a
        # strict majority, and sustained contacts have their own quorum.
        if 2*len(hit) > len(wanted) and (not sustained or 2*len(hit & sustained) > len(sustained)):
            return tuple(choices)
    return ()


def open_hand(a, pos, end, arc=()):
    return replace(a, kind=PALM, a=pos, b=arc[-1][1:] if arc else pos, end=end, arc=arc)


def centre_chord(batch, wanted, end, following):
    """Anchor C and release the side notes early enough for the next beat."""
    anchor = next(b for b in batch if b.note.zone == "C" and b.kind == HOLD)
    start = anchor.t
    sustained = frozenset({"C"})
    if len(wanted) == 3 and end < following:
        poses = cover(wanted, sustained)
        if len(poses) == 1 and wanted <= footprint(*poses[0]):
            return [open_hand(anchor, poses[0], end)]
    if len(wanted) < 4:
        return None
    side = next(b for b in batch if b is not anchor)
    poses = cover(wanted - sustained, frozenset())
    if len(poses) == 2 and end < following:
        # One extended palm can keep C held after the other lifts.
        for other in reversed(poses):
            left = wanted - footprint(*other)
            keep = cover(left, sustained)
            if (len(keep) == 1 and left <= footprint(*keep[0])
                    and dist(keep[0], other) >= .5):
                return [open_hand(anchor, keep[0], end), open_hand(side, other, start+62)]
    if not poses or any("C" in footprint(*p) for p in poses):
        return None
    if len(poses) == 1:
        return [anchor, open_hand(side, poses[0], start+62)]
    if len(wanted) >= 8 and dist(*poses) < .85:
        # Roll the free hand across the side group, keeping clear of C.
        p, q = poses
        if min(hypot(p[0]+u*(q[0]-p[0]), p[1]+u*(q[1]-p[1]))
               for u in (.25, .5, .75)) > .45:
            arc = ((start, *p), (start+68, *q))
            return [anchor, open_hand(side, p, start+100, arc)]


def cluster(chord, following=float("inf")):
    """Use a real footprint even for short holds. Keep unrelated taps separate."""
    touch = [a for a in chord if a.kind == TOUCH or a.note.kind == "touchhold"]
    holds = [a for a in touch if a.kind == HOLD]
    if (len(holds) == 2 and all(a.end-a.t >= 600 for a in holds)
            and (len(chord) > 2 or (abs(holds[0].end-holds[1].end) < 1 and following < holds[0].end))):
        # Leave a wrist free to take the next key during a double hold.
        wanted = frozenset(a.note.zone for a in holds)
        poses = cover(wanted, wanted)
        if len(poses) == 1 and wanted <= footprint(*poses[0]):
            palm = open_hand(holds[0], poses[0], max(a.end for a in holds))
            return [palm] + [a for a in chord if a not in holds]
    if len(touch) < 3:
        return chord
    others = [a for a in chord if a not in touch]
    linked = groups([a.note for a in touch])
    work = []
    for i, a in enumerate(touch):
        ids = linked.get(i, (i,))
        if ids[0] != i:
            continue
        batch = [touch[j] for j in ids]
        wanted = frozenset(b.note.zone for b in batch)
        sustained = frozenset(b.note.zone for b in batch if b.kind == HOLD and b.note.end > a.t)
        if len(wanted) >= 11 and not sustained and all(z[0] in "AD" for z in wanted) and not others:
            # Sweep the two halves of the rim from top to bottom.
            for side in (-1, 1):
                arc = tuple((a.t+10*i, side*.81*sin(i*pi/16), -.81*cos(i*pi/16))
                            for i in range(1, 16))
                work.append(open_hand(a, arc[0][1:], arc[-1][0]+12, arc))
            continue
        # A field of inner-ring touches: both hands start low and brush up.
        if (len(wanted) >= 11 and not sustained and not others
                and ("C" in wanted or all(z[0] in "BE" for z in wanted))):
            for side in (-1, 1):
                x = side * .32
                arc = ((a.t, x, .4), (a.t+55, x, 0.), (a.t+110, x, -.4))
                work.append(open_hand(a, (x, .4), a.t+126, arc))
            continue
        # Don't pin incidental sensors for the length of a single hold.
        # Later beats on the same pads need a fresh contact.
        end = max(a.t+48, max(b.end for b in batch))
        if len(sustained) == 1 and end - a.t > 450:
            moves = None
            if sustained == {"C"}:
                moves = centre_chord(batch, wanted, end, following)
            work.extend(moves or batch)
            continue
        poses = cover(wanted, sustained) if len(wanted) >= 3 else ()
        if not poses:
            work.extend(batch)
            continue
        for pos in poses:
            work.append(open_hand(a, pos, end))
    return others + sorted(work, key=lambda a: (a.kind == TOUCH, -a.kind, a.a[0]))


def bearing(batch):
    """Average direction of a narrow radial group (including the 8/1 seam)."""
    if not 1 <= len(batch) <= 4 or any(a.kind != TOUCH or a.note.zone == 'C' for a in batch):
        return None
    if not any(a.note.zone[0] in "AD" for a in batch):
        return None
    x = sum(a.a[0] for a in batch)
    y = sum(a.a[1] for a in batch)
    if hypot(x, y) < .91 * sum(hypot(*a.a) for a in batch):
        return None
    return atan2(y, x)


def independent_turn(rows, i):
    """Trace a turn with one hand even when the other is tapping or holding.

    Read the two timelines independently. A key can be on the same beat as
    a sensor, or between sensors. Require a reachable path for *both* hands.
    """
    a = rows[i][-1]
    if a.kind != TOUCH or a.note.zone == "C":
        return None
    ring = a.note.zone[0]
    radius = hypot(*a.a)
    min_step = 8*radius*sin(pi/32)/MAX_SPEED
    buttons = []
    ready = a.t
    arc = [(a.t, *a.a)]
    direction = 0
    prev = a
    stop = i+1
    for j in range(i, len(rows)):
        row = rows[j]
        if row[0].t-prev.t > 80:
            break
        b = row[-1] if row[-1].kind == TOUCH else None
        extra = row[:-1] if b else row
        if len(extra) > 1 or (extra and extra[0].kind not in (TAP, HOLD)):
            break
        if extra:
            key = extra[0]
            arrival = max(key.t, ready + flight(buttons[-1], key)) if buttons else key.t
            if arrival > key.t + 50:
                break
            ready = arrival + key.end-key.t
            buttons.append(key)
        if b is None or b is a:
            continue
        if b.note.zone[0] != ring:
            break
        step = b.t-prev.t
        delta = (int(b.note.zone[1])-int(prev.note.zone[1])) % 8
        if step < min_step or delta not in (1, 7) or direction not in (0, delta):
            break
        direction = delta
        theta = atan2(prev.a[1], prev.a[0])
        for k in range(1, 4):
            angle = theta + (1 if delta == 1 else -1)*k*pi/16
            arc.append((prev.t+step*k/4, radius*cos(angle), radius*sin(angle)))
        arc.append((b.t, *b.a))
        prev = b
        stop = j+1
    if len(arc) < 13:  # at least three consecutive sectors
        return None
    strokes = [b for b in buttons if b.t <= prev.t]
    if not strokes and (ring != "E" or any(
            arc[j][0]-arc[j-4][0] > 55 for j in range(4, len(arc), 4))):
        # Uninterrupted slower turns already have a shorter direct route
        # through B. Leave them and ordinary rim sweeps to their planners.
        return None
    if strokes and ring in "ADE":
        # Crossing A before an intended button hit could consume it early.
        visited = {locate(x, y) for _, x, y in arc}
        if any(k.note.zone in visited for k in strokes):
            if ring != "E":
                return None
            # E has an inner route through B instead of A. Keep all the E
            # waypoints but stay away from the other hand's button lane.
            scale = .55 / radius
            arc = [(t, x*scale, y*scale) for t,x,y in arc]
    strokes.append(replace(a, arc=tuple(arc), end=prev.t+14, a=arc[0][1:], b=arc[-1][1:]))
    return stop-i, sorted(strokes, key=lambda p: p.t)


def paired_wheel(rows, i):
    """Two columns of close A/D beats, either mirrored or diametrically opposed."""
    if len(rows[i]) != 2:
        return None
    arcs = [[], []]
    j = i
    while j < len(rows):
        batch = rows[j]
        t = batch[0].t
        if j > i and not 7 <= t-arcs[0][-1][0] <= 40:
            break
        # Some charts stagger the two sides by a few milliseconds.
        span = 1
        if len(batch) == 1 and j+1 < len(rows) and rows[j+1][0].t-t <= 13:
            batch = batch+rows[j+1]
            span = 2
        if not 1 <= len(batch) <= 2 or any(
                a.kind != TOUCH or a.note.zone[0] not in "AD" for a in batch):
            break
        batch = sorted(batch, key=lambda a: a.a[0])
        if j > i:
            def gap(h, a):
                return dist(arcs[h][-1][1:], a.a)
            if len(batch) == 1:
                # A shared seam at the end only needs one of the two hands.
                if all(gap(h, batch[0]) < .41 for h in (0, 1)):
                    arcs[0].append((t, *batch[0].a))
                    j += span
                break
            if gap(0, batch[1]) < gap(0, batch[0]):
                batch.reverse()
            if any(not .25 <= gap(h,a) < .41 for h,a in enumerate(batch)):
                break
        if dist(batch[0].a, batch[1].a) < .48:
            break
        for arc, a in zip(arcs, batch):
            arc.append((a.t, *a.a))
        j += span
    if len(arcs[1]) < 4:
        return None
    strokes = []
    for a, arc in zip(rows[i], arcs):
        # The same turn direction must be maintained on each side.
        signs = {x*v-y*u > 0 for (_,x,y),(_,u,v) in zip(arc, arc[1:])}
        if len(signs) != 1:
            return None
        knots = []
        for t,x,y in arc:
            theta = atan2(y, x)
            if knots:
                t = max(t, knots[-1][0]+19)
            knots.append((t, .81*cos(theta), .81*sin(theta)))
        strokes.append(open_hand(a, knots[0][1:], knots[-1][0]+14, tuple(knots)))
    return j-i, strokes


def wheel(rows, i):
    """Recognize a rapid ring of touch clusters. The sweep also hits intermediate pads."""
    angle = bearing(rows[i])
    if angle is None:
        return None
    step = rows[i+1][0].t - rows[i][0].t
    if not 18 <= step < 50:
        return None
    angles = [angle]
    for j in range(i+1, len(rows)):
        nxt = bearing(rows[j])
        if nxt is None or abs(rows[j][0].t - rows[j-1][0].t - step) > 1:
            break
        delta = (nxt - angles[-1] + pi) % (2*pi) - pi
        if not .28 <= abs(delta) <= 1.04 or (j > i+1 and (angles[-1]-angles[-2])*delta <= 0):
            break
        # Keep an unwrapped angle through the negative x axis. Otherwise
        # interpolating the midpoint would send a hand across the screen.
        angles.append(angles[-1] + delta)
    if len(angles) < 4 or (len(angles) < 6 and all(len(rows[i+k]) == 1 for k in range(len(angles)))):
        return None
    a = rows[i][0]
    arc = []
    for k, theta in enumerate(angles):
        batch = rows[i+k]
        r = .755 if len(batch) > 1 else .81
        if k:
            mid = (angles[k-1]+theta)/2
            arc.append((batch[0].t-step/2, r*cos(mid), r*sin(mid)))
        arc.append((batch[0].t, r*cos(theta), r*sin(theta)))
    return len(angles), [open_hand(a, arc[0][1:], arc[-1][0]+14, tuple(arc))]


def adjust(arc, t, wanted, avoid, keep, travel=96):
    """Move to new pads while the previous ones stay down, e.g. thumb on C."""
    origin = arc[-1][1:] if arc else (0., 0.)
    target = tuple(sum(center(z)[i] for z in sorted(wanted))/len(wanted) for i in (0, 1))
    # For a neutral pose between presses, return close to the anchor.
    # Otherwise the next movement may start too far to one side.
    extra = .01 if len(wanted) == 1 and arc else .08
    choices = [(len(pads-wanted)*extra + dist(target, pos) + .25*dist(origin, pos), pos)
               for pads, pos in placements()
               if wanted <= pads and not avoid & pads]
    for _, pos in sorted(choices):
        if arc:
            # Follow a short, slow transition. Reject a move that lifts a
            # required finger between the two stable positions.
            if any(not keep <= footprint(*(a+(b-a)*k/32 for a,b in zip(origin, pos)))
                   for k in range(33)):
                continue
            arc.append((t-travel, *origin))
        arc.append((t, *pos))
        return True
    return False


def accumulating(holds, extra, avoid):
    """Spread one hand over a sequence of overlapping holds."""
    arc, down = [], set()
    pending = {a.note.zone for a in holds} | avoid
    for t, batch in groupby(holds, key=lambda a: a.t):
        new = {a.note.zone for a in batch}
        pending -= new
        wanted = down | new
        if t == holds[-1].t:
            wanted |= extra
        avoid_now = pending | (extra - wanted)
        if not adjust(arc, t, wanted, avoid_now, down):
            return None
        down = wanted
    return open_hand(holds[0], arc[0][1:], max(a.end for a in holds), tuple(arc))


def staggered_holds(batch):
    """Try each partition of three or four sustained pads between two wrists."""
    if len(batch) not in (3, 4) or max(a.end for a in batch)-min(a.end for a in batch) >= 1:
        return None
    zones = {a.note.zone for a in batch}

    def pose(a, b=None):
        if b is None:
            return a
        pair = rocking_pair(a.note.zone, b.note.zone)
        if not pair:
            return None
        p, q = pair
        avoid = zones - {a.note.zone, b.note.zone}
        if any(footprint(*point) & avoid for point in pair):
            return None
        # Keep one finger on the first pad as the palm rocks onto the next.
        arc = ((a.t, *p), (b.t-30, *p), (b.t+25, *q))
        return open_hand(a, p, max(a.end, b.end), arc)

    options = []
    # For three pads try each singleton. For four, pair the earliest
    # pad with each of the other three in turn.
    for j in range(3):
        chosen = {j} if len(batch) == 3 else {0, j+1}
        first = pose(*(a for k, a in enumerate(batch) if k in chosen))
        second = pose(*(a for k, a in enumerate(batch) if k not in chosen))
        if first and second:
            space = min(dist(p, q) for p in (first.a, first.b) for q in (second.a, second.b))
            if space >= .34:
                options.append((space, sorted((first, second), key=lambda a: a.t)))
    if options:
        return max(options, key=lambda entry: entry[0])[1]


def two_sides(rows, i):
    """Anchor each side before the next chord grows under the same palms."""
    row = rows[i]
    if row[0].note.kind != "touchhold" or row[0].end-row[0].t < 600:
        return None
    batch = [a for a in row if a.note.kind == "touchhold"]
    end = min(a.end for a in batch)
    j = i+1
    while j < len(rows) and rows[j][0].t < end:
        if (rows[j][0].t-rows[j-1][0].t < 200
                or any(a.note.kind != "touchhold" for a in rows[j])):
            return None
        batch.extend(rows[j])
        end = min(end, *(a.end for a in rows[j]))
        j += 1
    if j == i+1 or len(batch) < 3 or len({a.note.zone for a in batch}) < len(batch):
        return None
    if len(batch) == j-i and len(row) == 1 and end-batch[-1].t > 100:
        pair = staggered_holds(batch)
        if pair:
            return j-i, pair
    hands = [[a for a in batch if (a.a[0] > 0) == right] for right in (False, True)]
    if any(not 2 <= len(holds) <= len(OFFSETS) for holds in hands):
        return None
    shared = [accumulating(holds, set(), {a.note.zone for a in hands[1-h]})
              for h, holds in enumerate(hands)]
    if all(shared):
        shared.extend(a for a in row if a.note.kind != "touchhold")
        return j-i, sorted(shared, key=lambda a: (a.t, -a.kind, a.a[0]))


def handoff(rows, i, anchor):
    """One hand starts on C. The other takes C before the first hand leaves."""
    if len(rows[i]) != 2:
        return None
    run = []
    for j in range(i, len(rows)):
        row = rows[j]
        items = [a for a in row if a is not anchor]
        if len(items) != 1:
            break
        a = items[0]
        if (a.note.kind != "touchhold" or not a.note.zone.startswith("B")
                or abs(a.end - anchor.end) > 1 or (run and a.t-run[-1].t < 240)
                or any(b.note.zone == a.note.zone for b in run)):
            break
        run.append(a)
    if len(run) < 3:
        return None
    # Opposite sides use separate hands. Require a stable overlap first.
    cut = next((k for k,a in enumerate(run) if a.a[0]*run[0].a[0] < 0), len(run))
    if cut < 2 or cut == len(run):
        return None
    first = accumulating(run[:cut], {"C"}, {a.note.zone for a in run[cut:]})
    second = accumulating(run[cut:], set(), set())
    if first and second:
        center_hold = replace(anchor, end=run[cut-1].t+100)
        return len(run), [center_hold, first, second]


def pivot(rows, i, anchor):
    """Rock an anchored palm to hit neighboring sensors during a central hold."""
    reach = []
    for j in range(i, len(rows)):
        row = rows[j]
        if row[0].t > anchor.end-100:
            break
        if j > i and row[0].t-rows[j-1][0].t < 200:
            return None
        pads = {a.note.zone for a in row if a.kind == TOUCH and a.note.zone[0] in "BE"}
        if (j != i and len(pads) != len(row)) or any(
                a.kind == TOUCH and a.note.zone not in pads for a in row):
            return None
        reach.append((row[0].t, pads))
    if len(reach) < 3:
        return None
    arc = []
    for k, (t, pads) in enumerate(reach):
        nxt = reach[k+1][1] if k+1 < len(reach) else set()
        if not k and not pads and not footprint(0., 0.) & nxt:
            arc.append((t, 0., 0.))
            continue
        if adjust(arc, t, pads | {"C"}, nxt, {"C"}):
            continue
        # Spread onto B first, then rock toward the E pad. The anchor
        # has to remain under the same palm throughout both movements.
        outside = {z for z in pads if z.startswith("E")}
        if (not outside or not k or t-reach[k-1][0] < 260 or t+110 >= anchor.end
                or not adjust(arc, t-45, (pads-outside) | {"C"}, nxt | outside, {"C"})
                or not adjust(arc, t+65, outside | {"C"}, nxt, {"C"})):
            return None
    work = [a for a in rows[i] if a is not anchor and a.kind != TOUCH]
    return len(reach), work + [open_hand(anchor, arc[0][1:], anchor.end, tuple(arc))]


@lru_cache(256)
def rocking_pair(anchor, neighbor, repeated=False):
    """Pick the resting and extended poses together, before landing.

    The same contact sample must hold the anchor for the whole excursion.
    Leave a little room to retract, instead of balancing on a sensor edge.
    """
    rest = [(pads, p) for pads, p in placements() if anchor in pads and neighbor not in pads]
    press = [(pads, p) for pads, p in placements() if {anchor, neighbor} <= pads]
    options = []
    for pads, p in rest:
        for extended, q in press:
            travel = dist(p, q)
            if .08 <= travel <= .32:
                cost = travel + .025*len(pads | extended) + .1*dist(center(anchor), p)
                options.append((cost, p, q))
    fallback = None
    for _, p, q in sorted(options):
        for dx, dy in OFFSETS:
            if all(locate(p[0]+dx+(q[0]-p[0])*k/32, p[1]+dy+(q[1]-p[1])*k/32) == anchor
                   for k in range(33)):
                if not repeated:
                    return p, q
                # The fitted wrist rounds off each reversal. A pose that
                # only toggles the neighbour at the exact vertex is fragile.
                if fallback is None:
                    fallback = p, q
                if (neighbor not in footprint(*(.8*x+.2*y for x,y in zip(p,q))) and
                        neighbor in footprint(*(.2*x+.8*y for x,y in zip(p,q)))):
                    return p, q
                break
    return fallback


def edge_pivot(rows, i, anchor):
    """Release neighboring pads between beats without lifting the anchored finger."""
    z = anchor.note.zone
    if z.startswith("E"):
        near = {"B"+z[1], "B"+str((int(z[1])-2) % 8+1)}
        near.update("E"+str((int(z[1])+k) % 8+1) for k in (0,-2))
    else:
        near = {p for p in neighbors(z) if p[0] in "BE"}
    run, other = [], []
    j = i
    while j < len(rows) and rows[j][0].t < anchor.end:
        for a in rows[j]:
            if a is anchor:
                continue
            if a.kind == TOUCH and a.note.zone in near:
                run.append(a)
            else:
                other.append(a)
        j += 1
    if len(run) < 2 or not other or any(a.t-b.t < 150 for b,a in zip(run,run[1:])):
        return None
    pads = {a.note.zone for a in run}
    if len(pads) > 2 or (z == "C" and (len(pads) != 1 or anchor.end-anchor.t > 600)):
        return None
    if 0 < run[0].t-anchor.t < 150:
        return None
    pair = rocking_pair(z, run[0].note.zone, repeated=True) if len(pads) == 1 else None
    arc = []

    def pose(t, pressing):
        if pair:
            if arc:
                arc.append((t-62, *arc[-1][1:]))
            arc.append((t, *pair[bool(pressing)]))
            return True
        return adjust(arc, t, {z} | pressing, pads-pressing, {z}, 62)

    if run[0].t > anchor.t and not pose(anchor.t, set()):
        return None
    for k,a in enumerate(run):
        if k:
            # Come back to a neutral pose between presses. This creates
            # actual new edges, even for consecutive notes on one pad.
            mid = (run[k-1].t+a.t)/2
            if not pose(mid, set()):
                return None
        if not pose(a.t, {a.note.zone}):
            return None
    work = [open_hand(anchor, arc[0][1:], anchor.end, tuple(arc))]
    for _, batch in groupby(other, key=lambda a: a.t):
        work.extend(cluster(list(batch)))
    return j-i, work


def palm_tasks(actions):
    rows = [list(batch) for _, batch in groupby(actions, key=lambda a: a.t)]
    i = 0
    while i < len(rows):
        row = rows[i]
        anchor = next((a for a in row if a.note.kind == "touchhold" and a.note.zone == "C"
                       and a.end-a.t > 600), None)
        move = (anchor and (handoff(rows, i, anchor) or pivot(rows, i, anchor))) or two_sides(rows, i)
        if not move:
            held = next((a for a in row if a.note.kind == "touchhold" and a.end-a.t >= 300), None)
            if held:
                move = edge_pivot(rows, i, held)
        if not move and i+3 < len(rows) and row[-1].kind == TOUCH:
            move = independent_turn(rows, i)
            if not move and row[0].kind == TOUCH:
                move = paired_wheel(rows, i) or wheel(rows, i)
        if move:
            length, strokes = move
            yield from strokes
            i += length
        else:
            yield from cluster(row, rows[i+1][0].t if i+1 < len(rows) else float("inf"))
            i += 1
