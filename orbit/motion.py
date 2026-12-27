"""Retain physical contact times while fitting a bounded path to each hand.

Units in the planner are screen radii and milliseconds. Limits are adjustable
simulation parameters for the centre of a contact, not medical thresholds.
"""
from dataclasses import replace
from math import ceil, cos, dist, floor, hypot, pi, sin, sqrt

from .hand_policy import AIR, AIR_MS, INNER_RADIUS, PALM, RIM, STEP_MS, SWEEP, TOUCH, burst_interval, rim
from .palms import footprint
from .zones import BUTTON_RADIUS, center, input_zone

RADIUS = .26
SPEED = 4.8
ACCEL = 120.
# Only the continuous, frame-guided part of a single-fingertip sweep.
# At r=.95 and 25 ms per sector the tip travels at 7.76 m/s and its
# centripetal acceleration is 244 m/s². These are simulation budgets.
RIM_SPEED = 8.2
RIM_ACCEL = 270.
RIM_RADIUS = .985  # smoothing the polygon rounds off the outer corners
KNOT = 20.  # ms between quadratic spline controls
SPACING = .045  # preferred separation in metres for two down hands


def sector_ms(radius, speed=SPEED, accel=ACCEL):
    """Fastest steady 45-degree turn at this radius, from v=rω and a=rω²."""
    r = radius*RADIUS
    return 1000*pi/4*max(r/speed, sqrt(r/accel))


RIM_STEP = round(sector_ms(RIM_RADIUS, RIM_SPEED, RIM_ACCEL), 1)


def replan(contact, points):
    """Keep the intended path, lift and endpoints consistent for the next fit."""
    contact.points = points
    contact.task = replace(contact.task, t=points[0][0], end=points[-1][0],
                           a=points[0][1:3], b=points[-1][1:3], kind=points[0][3],
                           arc=tuple(p[:3] for p in points[:-1]))


def rim_direction(a, radius=INNER_RADIUS):
    """Recognize regular neighbouring keys, including short downward runs.
    Reject rolls, mixed TOUCH gestures and runs on a different radius.
    """
    arc = a.arc
    if (a.kind != SWEEP or len(arc) < 9 or (len(arc)-1) % 4
            or abs(hypot(*a.a)-radius) > .001):
        return 0
    _, x, y = arc[0]
    _, u, v = arc[1]
    sign = 1 if x*v > y*u else -1
    step = complex(cos(pi/16), sign*sin(pi/16))
    if any(abs(complex(*p[1:])*step-complex(*q[1:])) > .001
           for p, q in zip(arc, arc[1:])):
        return 0
    return sign


def join_turns(row):
    """Continue past the start of a partner hold without lifting on the seam."""
    out = []
    for c in row:
        a = c.task
        sign = rim_direction(a)
        if sign and out and rim_direction(out[-1].task) == sign:
            prev = out[-1]
            b = prev.task
            t, x, y = b.arc[-1]
            step = complex(cos(pi/4), sign*sin(pi/4))
            dt = a.arc[0][0]-t
            if (b.end-prev.points[-2][0] <= 14 and dt > 0
                    and abs(dt-(t-b.arc[-5][0])) < 1
                    and abs(dt-(a.arc[4][0]-a.arc[0][0])) < 1
                    and abs(complex(x, y)*step-complex(*a.a)) < .001):
                bridge = []
                for i in range(1, 4):
                    p = complex(x, y)*complex(cos(i*pi/16), sign*sin(i*pi/16))
                    bridge.append((t+i*dt/4, p.real, p.imag))
                prev.task = replace(b, arc=b.arc+tuple(bridge)+a.arc, end=a.end, b=a.b)
                prev.points = prev.points[:-1] + [(*p, SWEEP) for p in bridge] + c.points
                continue
        out.append(c)
    row[:] = out


def parallel_turns(rows):
    """Staggered sweeps down the same lanes need independent A and K edges."""
    outer = [[c for c in row if rim_direction(c.task, 1.04)
              and c.task.end-c.points[-2][0] < 15] for row in rows]
    split = {}
    for left in outer[0]:
        for right in outer[1]:
            if left in split or right in split:
                continue
            lead, follow = sorted((left, right), key=lambda c: c.task.arc[0][0])
            a, b = lead.task, follow.task
            dt = a.arc[4][0]-a.arc[0][0]
            if (dt > 55 or abs(b.arc[4][0]-b.arc[0][0]-dt) > 1
                    or not 0 < b.arc[0][0]-a.arc[0][0] <= 3*dt+1
                    or a.end <= b.t or dist(a.a, b.a) > .001
                    or dist(a.arc[4][1:], b.arc[4][1:]) > .001):
                continue
            split[lead], split[follow] = .90, 1.11
    return split


def rim_turns(rows):
    """One fingertip follows the inside of the bezel. The moving finger
    can cross a held lane because its partner presses the outer button.
    """
    for row in rows:
        join_turns(row)
    split = parallel_turns(rows)
    for h, row in enumerate(rows):
        for c in row:
            a = c.task
            radius = 1.04 if c in split else INNER_RADIUS
            sign = rim_direction(a, radius)
            if not sign:
                continue
            arc = a.arc
            tail = a.end-c.points[-2][0]
            pad = input_zone(*a.b)
            hold = tail >= 160 and any(
                other.task.kind in (SWEEP, RIM)
                and other.task.t < a.end and other.task.end > arc[-1][0]
                and any(arc[-1][0] <= t <= a.end and input_zone(x, y) == pad
                        for t, x, y in other.task.arc)
                for other in rows[1-h])
            # For a button run reassigned to A use the screen's lead angle.
            angle = sign*.18*pi/4 if c in split and split[c] < 1 else 0.
            rotation = complex(cos(angle), sin(angle))/radius
            points = []
            at = a.t
            for j, (t, x, y) in enumerate(arc):
                if j:
                    at = max(at+RIM_STEP/4, t)
                r = split.get(c, RIM_RADIUS)
                if hold and j >= len(arc)-2:
                    # Cross the frame only after clearing the preceding
                    # button. Pressing it early would consume a later TAP.
                    r = BUTTON_RADIUS-.03 if j == len(arc)-1 else .91
                p = complex(x, y)*rotation*r
                points.append((at, p.real, p.imag, RIM))
            if tail > 14:
                points[-1] = (at, *points[-1][1:3], SWEEP)
            points.append((max(at+12, a.end), *points[-1][1:3], AIR))
            replan(c, points)


def finish_sweep(c, i, gap, touched):
    """Correct a near-edge two-key roll or the final sector of a longer sweep."""
    a, ps = c.task, c.points
    pair = len(a.arc) <= 5
    if (len(ps) < 3 or a.end-ps[-2][0] > (34 if pair else 14)
            or (not pair and ((len(a.arc)-1) % 4 or gap < 60))):
        return False
    first, last = input_zone(*a.a), input_zone(*a.b)
    if not first or not last or first[0] not in "AK" or last[0] != first[0]:
        return False
    if pair:
        if first[0] != "A" or (int(last[1])-int(first[1])) % 8 not in (1, 7):
            return False
        if {first, last} <= touched(i):
            return False
        # Give the fingertip more margin on both sides of the E sensor.
        # Keep the stroke continuous and retain its original timing.
        x, y = a.a
        u, v = a.b
        sign = 1 if x*v > y*u else -1
        points = []
        for j, (t, x, y, kind) in enumerate(ps):
            angle = sign*.14*(2*min(1., j/(len(ps)-2))-1)
            points.append((t, x*cos(angle)-y*sin(angle), y*cos(angle)+x*sin(angle), kind))
    else:
        # A previous lap must not count as the final hit. A and K can
        # both register a button note, but only on a physical contact.
        if {"K"+last[1], "A"+last[1]} & touched(i, tail_ms=40):
            return False
        t = ps[-1][0]
        # Aim inside the pad. Continuing outward can roll A into K and
        # accidentally spend the next same-lane press on a second edge.
        pad = "A"+last[1]
        end = center(pad) if last[0] == "K" else rim(pad, INNER_RADIUS)
        points = ps[:-1]+[(t+6, *end, SWEEP), (t+12, *end, AIR)]
    replan(c, points)
    return True


def finish_strokes(row, touched):
    """One correction pass for contacts shortened by the first physical fit.

    Inspect actual sensor coverage only. All moves go back through landing
    times, separation and the same velocity and acceleration constraints.
    """
    changed = False
    for i, c in enumerate(row):
        a, ps = c.task, c.points
        gap = row[i+1].task.t-a.end if i+1 < len(row) else float("inf")
        if a.kind == SWEEP:
            changed |= finish_sweep(c, i, gap, touched)
            continue
        if (a.kind == TOUCH and len(a.arc) >= 3 and len(ps) == len(a.arc)+1
                and all(q[0]-p[0] <= 60 for p, q in zip(a.arc, a.arc[1:]))):
            # A short chord across the B ring can lose both E endpoints
            # while braking. Approach the first one early, then follow through.
            pads = [input_zone(x, y) for _, x, y in a.arc]
            if (any(not pad for pad in pads) or pads[0][0] != "E" or pads[-1][0] != "E"
                    or any(pad[0] != "B" for pad in pads[1:-1])
                    or {pads[0], pads[-1]} <= touched(i)):
                continue
            points = ps.copy()
            for j in (0, -2, -1):
                t, x, y, k = points[j]
                points[j] = t, x*1.16, y*1.16, k
            if any(input_zone(*points[j][1:3]) != pad for j, pad in ((0, pads[0]), (-2, pads[-1]))):
                continue
            replan(c, [(a.t-25, *points[0][1:])] + points)
        elif a.kind == PALM and len(ps) == 2 and a.end-a.t < 3*KNOT and gap >= 170:
            # Give a wide, stationary chord three full spline intervals to
            # settle if the curve cut a fingertip off the intended pads.
            pads = footprint(*a.a)
            if len(pads) < 4 or pads <= touched(i):
                continue
            replan(c, [ps[0], (a.t+3*KNOT, *a.b, AIR)])
        else:
            continue
        changed = True
    return changed


def landing_times(row):
    """Balance early/late errors around a too-dense run of independent hits.

    A roll or a continuous swipe only counts once. Allow a brief double,
    but reserve at least 60 ms per new landing and four one-hand cycles
    over every five landings. Never take time out of a hold.
    """
    times = [c.points[0][0] for c in row]
    gaps = [max(60., c.points[-1][0]-c.points[0][0]+15.) for c in row]
    zones = [input_zone(*c.points[0][1:3]) for c in row]
    for i, (a, b) in enumerate(zip(zones, zones[1:])):
        release = row[i].points[-1]
        travel = AIR_MS*dist(release[1:3], row[i+1].points[0][1:3])
        gaps[i] = max(gaps[i], release[0]-times[i]+travel)
        if a and b and a[0] in "AK" and b[0] in "AK" and a[1] == b[1]:
            repeat = burst_interval(row[i].task, row[i+1].task)
            gaps[i] = max(gaps[i], repeat or 2*STEP_MS)
    late, early = times.copy(), times.copy()
    for i in range(1, len(row)):
        late[i] = max(late[i], late[i-1]+gaps[i-1])
        if i >= 4:
            late[i] = max(late[i], late[i-4]+8*STEP_MS)
    for i in range(len(row)-2, -1, -1):
        early[i] = min(early[i], early[i+1]-gaps[i])
        if i+4 < len(row):
            early[i] = min(early[i], early[i+4]-8*STEP_MS)
    return [(a+b)/2 for a, b in zip(early, late)]


def controls(row, start, size):
    """Uniform position goals, with a stationary extension at either end."""
    points, down = [], []
    j = 0
    for i in range(size):
        t = start + i*KNOT
        while j+1 < len(row) and row[j+1][0] <= t:
            j += 1
        t0, x, y, k = row[j]
        p = complex(x, y)
        if t > t0 and j+1 < len(row):
            t1, u, v, _ = row[j+1]
            p += (complex(u, v)-p)*((t-t0)/(t1-t0))
        points.append(p)
        down.append(k)
    return points, down


def separate(left, right, on_l, on_r):
    """Leave space for two fingertips, including a shared launch or handoff."""
    # Where there is time, withdraw an idle arm from the active hand's
    # route. Taper the retreat to zero before takeoff and landing.
    for side, points, other, on in ((-1, left, right.copy(), on_l), (1, right, left.copy(), on_r)):
        free = [0]*len(points)
        for i in range(1, len(points)):
            if not on[i]:
                free[i] = free[i-1]+1
        risk = [0.]*len(points)
        for i in range(len(points)-2, 0, -1):
            free[i] = min(free[i], free[i+1]+1)
            p, q = points[i], other[i]
            risk[i] = max(0., min(1., (.5-side*(p.real-q.real))/.4, (.8-abs(p.imag-q.imag))/.4))
        # Look across the passing hand's next few samples. Chasing its
        # instantaneous position would make the parked wrist jitter.
        for i in range(3, len(points)-3):
            if free[i] >= 3:
                u = min(1., (free[i]-2)*KNOT/180)
                extent = sum(risk[i-3:i+4])/7
                points[i] += (complex(side*.99, .35)-points[i])*(.87*extent*u*u*(3-2*u))
    width = SPACING/RADIUS
    for i in range(1, len(left)-1):
        if not (on_l[i] and on_r[i]):
            continue
        gap = right[i]-left[i]
        if abs(gap) >= width:
            continue
        if abs(gap) < .01:
            # Prefer the tangent to the panel at the rim.
            p = left[i]
            axis = 1j*p/abs(p) if abs(p) > .4 else 1.
            if axis.real < 0:
                axis = -axis
        else:
            axis = gap/abs(gap)
        delta = (axis*width-gap)/2
        left[i] -= delta
        right[i] += delta


def constrain(points, speed=SPEED, accel=ACCEL, *, kinds=None):
    """Project the control polygon onto speed and acceleration bounds.

    On a quadratic span velocity interpolates two consecutive first
    differences, and acceleration is exactly the second difference / dt².
    Correct all three points symmetrically instead of delaying later hits.
    """
    step = KNOT/1000
    v = .998*speed*step/RADIUS
    a = .998*accel*step*step/RADIUS
    rim_v = .998*RIM_SPEED*step/RADIUS
    rim_a = .998*RIM_ACCEL*step*step/RADIUS
    guided = kinds if kinds is not None and RIM in kinds else None
    # A small margin avoids long convergence tails at the exact boundary.
    active = range(1, len(points))
    for iteration in range(120):
        changed = False
        indices = reversed(active) if iteration % 2 else active
        dirty = set()
        for i in indices:
            # The velocity and bend budgets belong to the two knots of
            # this segment and the central knot of this bend respectively.
            vmax = rim_v if guided and guided[i-1] == guided[i] == RIM else v
            amax = rim_a if guided and guided[i-1] == RIM else a
            diff = points[i]-points[i-1]
            length = abs(diff)
            if length > vmax:
                delta = .57*(1-.995*vmax/length)*diff
                points[i] -= delta
                points[i-1] += delta
                changed = True
                dirty.update(range(max(1, i-1), min(len(points), i+3)))
            if i < 2:
                continue
            bend = points[i]-2*points[i-1]+points[i-2]
            length = abs(bend)
            if length > amax:
                delta = .21*(1-.995*amax/length)*bend
                points[i] -= delta
                points[i-1] += 2*delta
                points[i-2] -= delta
                changed = True
                dirty.update(range(max(1, i-2), min(len(points), i+3)))
        if not changed:
            return
        active = sorted(dirty)
    # Extremely dense motion may converge slowly. A moving average is
    # still a feasible polygon once the window spans enough controls.
    window = 2
    while window < len(points):
        buf = [points[0]]*window + points + [points[-1]]*window
        total = sum(buf[:2*window+1])
        fitted = [total/(2*window+1)]
        for i in range(1, len(points)):
            total += buf[i+2*window]-buf[i-1]
            fitted.append(total/(2*window+1))
        diffs = [y-x for x, y in zip(fitted, fitted[1:])]
        if max(map(abs, diffs)) <= v and all(abs(y-x) <= a for x, y in zip(diffs, diffs[1:])):
            points[:] = fitted
            return
        window *= 2
    raise ArithmeticError("动作曲线未收敛")


def fitted_track(row, points, start):
    """Sample the same curve for the judge and canvas, retaining all lifts."""
    # Keep a uniform 5 ms grid. Insert contact transitions on its chords
    # so a new down edge cannot spike acceleration in a 25 ms audit.
    step = KNOT/4
    grid = {}
    for i in range(1, len(points)-1):
        if points[i-1] == points[i] == points[i+1]:
            continue
        t = start+i*KNOT-KNOT/2
        p, q, r = points[i-1:i+2]
        grid[t] = (p+q)*.5
        grid[t+step] = q+((p-q)*9+r-q)/32
        grid[t+2*step] = q+(p-2*q+r)/8
        grid[t+3*step] = q+((r-q)*9+p-q)/32
        grid[t+4*step] = (q+r)*.5
    times = {row[0][0], row[-1][0]}
    times.update(p[0] for p, q in zip(row[1:], row) if p[3] != q[3])
    for t in times:
        if t not in grid:
            before = floor(t/step)*step
            p = grid.get(before, points[round((t-start)/KNOT)])
            grid[t] = p + (grid.get(before+step, p)-p)*((t-before)/step)
    j = 0
    result = []
    for t, p in sorted(grid.items()):
        if not row[0][0] <= t <= row[-1][0]:
            continue
        while j+1 < len(row) and row[j+1][0] <= t:
            j += 1
        if result and t-result[-1][0] < .05:
            # A rounded grid point within 50 microseconds of a real
            # contact edge can create a spurious velocity spike.
            if t not in times:
                continue
            if result[-1][0] not in times:
                result.pop()
        result.append((t, p.real, p.imag, row[j][3]))
    return result


def bounded_tracks(tracks):
    start = (floor(min(row[0][0] for row in tracks)/KNOT)-3)*KNOT
    size = ceil((max(row[-1][0] for row in tracks)-start)/KNOT)+4
    left, on_l = controls(tracks[0], start, size)
    right, on_r = controls(tracks[1], start, size)
    separate(left, right, on_l, on_r)
    out = []
    for row, points, kinds in zip(tracks, (left, right), (on_l, on_r)):
        guided = RIM in kinds
        while True:
            constrain(points, kinds=kinds)
            track = fitted_track(row, points, start)
            if not guided:
                break
            # At landing or release a rounded corner can carry some
            # fingertip speed into an airborne chord. In that case use
            # the ordinary budget on the adjacent control and refit.
            retry = False
            for (t, x, y, k), (u, a, b, _) in zip(track, track[1:]):
                if k == RIM or RADIUS*hypot(x-a, y-b) <= SPEED*(u-t)/1000 + 1e-10:
                    continue
                i = round(((t+u)/2-start)/KNOT)
                if kinds[i] == RIM:
                    kinds[i] = SWEEP
                    retry = True
            if not retry:
                break
        out.append(track)
    return out
