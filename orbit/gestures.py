"""Feasible follow-throughs for short rails and crowded touch gestures.

Try the same few grips on any chart. Nothing here emits sensor events. A trial
must be fitted, sampled and replayed exactly like the original two wrists.
"""
from dataclasses import replace
from math import dist, hypot

from .comfort import Contact, crossing_cost
from .engine import Env
from .hand_policy import AIR, AIR_MS, FAN, HOLD, PALM, SLIDE, TOUCH, Task, rim
from .motion import replan
from .palms import RADIUS as PALM_RADIUS, cover, footprint, placements, rocking_pair
from .replay import Stream
from .zones import center

NEAR, OTHER, BOTH, GAP = range(4)


def replay(chart, plan, skip=True):
    env = Env(chart, skip=skip, record=False)
    Stream(plan.actions).play(env, env.stop)
    return env


def stroke(contact, points):
    # The original contact may still be used by another candidate.
    new = replace(contact)
    replan(new, points)
    return new


def spread_rail(c, scale):
    """Follow the same bend a little inside it with a fixed open glove."""
    return stroke(c, [(t, x*scale, y*scale, PALM if k else AIR)
                      for t, x, y, k in c.points])


def split_fan(c, side, window=None):
    """Both hands launch near the same key, then each follows its own half."""
    a = c.task
    axis = complex(*a.a)/hypot(*a.a)
    # Assign by the screen side of the two exits, including mirrored starts.
    sign = 1 if (axis.imag < 0) == bool(side) else -1
    if window is None:
        # Short, early follow-through when a chord immediately follows.
        span = max(150., a.end-a.t)
        begin = a.t-.4*(span-(a.end-a.t))
        phases = (0., .28, .50, .72, .94)
    else:
        begin, span = window
        # A fingertip reaches the outside gate well before the centre of
        # the glove. Let both brushes open near C, then push out together.
        phases = (0., .34, .70, .88, .97)
    points = []
    for phase, (along, across) in zip(phases, ((.82,.13), (.37,.26), (0.,.32),
                                               (-.37,.32), (-.82,.34))):
        p = axis*complex(along, sign*across)
        points.append((begin+phase*span, p.real, p.imag, PALM))
    points.append((begin+span, *points[-1][1:3], AIR))
    return stroke(replace(c, home=side), points)


def take_fan(rows, h, c, window=None, *, guarded=True):
    a = c.task
    if window is None and a.end-a.t > 300:
        return False
    partner = rows[1-h]
    left, right = split_fan(c, h, window), split_fan(c, 1-h, window)
    start, end = right.task.t, right.task.end
    # A short field of touches can be covered by the two brushes themselves.
    # Keep the candidate only if replay verifies every original hit.
    busy = [s for s in partner if s.task.t < end+15 and s.task.end > start-15]
    if any(s.task.kind not in (TOUCH, PALM) or s.task.note.kind != "touch"
           or s.task.end-s.task.t > 200 for s in busy):
        return False
    if not guarded:
        # Without the motion fitter there is no later pass to retime air
        # travel. Reserve the complete approach and departure on both sides.
        for row,brush in ((rows[h],left.task), (partner,right.task)):
            for other in row:
                if other is c or other in busy:
                    continue
                a, b = (other.task,brush) if other.task.t < start else (brush,other.task)
                if b.t-a.end < max(15., AIR_MS*dist(a.b,b.a)):
                    return False
    for s in busy:
        partner.remove(s)
    partner.insert(sum(s.task.t < start for s in partner), right)
    rows[h][rows[h].index(c)] = left
    return True


def parallel_fans(rows, guarded):
    """Adjacent synchronized fans share the middle. Brush through together,
    keeping each wrist on its own side of the common axis, then fan out.
    """
    left = {(round(c.task.note.start, 2), round(c.task.note.end, 2)): c
            for c in rows[0] if c.task.kind == FAN}
    trial = None
    for right in rows[1]:
        if right.task.kind != FAN:
            continue
        n = right.task.note
        other = left.get((round(n.start, 2), round(n.end, 2)))
        if not other or (int(other.task.note.zone[1])-int(n.zone[1])) % 8 not in (1, 7):
            continue
        axis = complex(*center(n.zone)) + complex(*center(other.task.note.zone))
        axis /= abs(axis)
        # The contact samples form a cross. On a diagonal the outside
        # finger has less reach across the lane, so start opening earlier.
        spread_at = .825 if min(abs(axis.real), abs(axis.imag)) < .01 else .74
        span = max(175., n.end-n.start)
        begin = max(n.start-25, n.target-.84*span)
        if trial is None:
            trial = [row.copy() for row in rows]
        for h,c in enumerate((other, right)):
            sign = 1 if (axis.imag < 0) == bool(h) else -1
            points = []
            for phase, along, across in ((0.,.78,.32), (.30,.36,.31), (.52,0.,.30),
                                         (spread_at,-.23,.32), (.97,-.60,.52)):
                p = axis*complex(along, sign*across)
                points.append((begin+span*phase, p.real, p.imag, PALM))
            points.append((begin+span, *points[-1][1:3], AIR))
            i = rows[h].index(c)
            brush = stroke(c, points)
            if not guarded:
                # Explicitly budget the flights without the motion fitter.
                group = [a.task for a in rows[h][max(0,i-1):i]+[brush]+rows[h][i+1:i+2]]
                if span < 230 or any(b.t-a.end < max(15., AIR_MS*dist(a.b,b.a))
                                     for a,b in zip(group,group[1:])):
                    return None
            trial[h][i] = brush
    return trial


def setbacks(before, after):
    """An equal score must not hide an early tail, a lost bonus or a missed tap."""
    for n, a, b in zip(before.notes, before.states, after.states):
        limit = a.result if n.br or n.paths else max(2, a.result)
        if b.result > limit or (n.paths and any(
                i == len(lane) and j < i for i,j,lane in zip(a.cursors,b.cursors,n.paths))):
            yield n


def prefer_fans(chart, rows, plan, render, env, strict, *, guarded=True):
    """Use both hands even on a perfect single-hand fan. Never displace
    another key or a hold. Try a shorter, later stroke if the launch is busy.
    """
    fans = [(h,c) for h,row in enumerate(rows) for c in row if c.task.kind == FAN]
    if not fans:
        return plan

    def attempt(trial):
        nonlocal rows, plan, env, strict
        candidate = render(trial)
        played = replay(chart, candidate)
        lost = list(setbacks(env, played))
        if not lost:
            strict = strict or replay(chart, plan, False)
            checked = replay(chart, candidate, False)
            lost = list(setbacks(strict, checked))
            if not lost and preserves(env, played) and preserves(strict, checked):
                rows, plan, env, strict = trial, candidate, played, checked
                return None
        return lost

    paired = parallel_fans(rows, guarded) if len(fans) >= 2 else None
    if paired:
        attempt(paired)
    for compact in (False, True):
        pending = [(h,c) for h,c in fans if c in rows[h]]
        # Try the chart in one pass. A conflict at one fan shouldn't prevent
        # an unrelated fan from using the second hand.
        for _ in range(2):
            trial = [row.copy() for row in rows]
            edits = []
            for h,c in pending:
                n = c.task.note
                span = max(150., n.end-n.start)
                if compact:
                    span = min(280., max(150., .6*span))
                if not guarded:
                    # The short outward flick needs more time when using
                    # straight keyframe segments rather than a fitted curve.
                    span = max(230., span)
                begin = max(c.task.t-(25 if guarded else 95), n.target-.84*span)
                if compact:
                    # A partner finishing a tap may join just after launch.
                    free = max((p.task.end for p in trial[1-h] if p.task.t <= begin+1
                                and p.task.note.kind != "touch"), default=-1e9)
                    begin = max(begin, free+25)
                if begin+.84*span > n.target+65:
                    continue
                if take_fan(trial, h, c, (begin,span), guarded=guarded):
                    edits.append((h,c))
            if not edits:
                break
            lost = attempt(trial)
            if not lost:
                break
            # Retiming a sweep into the launch can move its first key, as
            # far back as the head beat. Include that approach in the veto.
            pending = [(h,c) for h,c in edits if not any(
                n.t < c.task.end+220 and n.end > c.task.note.t-220 for n in lost)]
            if not pending or len(pending) == len(edits):
                break
    return plan


def with_anchor(c, note, targets):
    """Hold one touch with a fixed finger and rock the glove to the next."""
    a = c.task
    if (a.kind != HOLD or a.note.kind != "touchhold" or a.note.zone == note.zone
            or a.end < note.t+30 or a.t > note.t+50):
        return None
    z, pad = a.note.zone, note.zone
    end = max(a.end, note.end-25)
    if abs(a.note.t-note.t) < 1:
        poses = [(len(pads), dist(pos, a.a), pos) for pads,pos in placements()
                 if {z,pad} <= pads]
        if not poses:
            return None
        pos = min(poses)[-1]
        points = [(a.t, *pos, PALM)]
    else:
        pair = rocking_pair(z, pad, repeated=True)
        if not pair or note.t-a.t < 100:
            return None
        rest, pos = pair
        points = [(a.t, *rest, PALM)]
        for tap in targets:
            if tap.zone != pad or tap.kind != note.kind or not note.t <= tap.t < a.end:
                continue
            if tap.t-80 <= points[-1][0]:
                continue
            points.extend([(tap.t-80, *rest, PALM), (tap.t, *pos, PALM)])
            if tap.kind != "touch" or tap.t+145 >= end:
                break
            points.extend([(tap.t+50, *pos, PALM), (tap.t+130, *rest, PALM)])
        pos = points[-1][1:3]
    points.append((end, *pos, AIR))
    return stroke(c, points)


def hold_chord(nearby, note, targets):
    """Divide simultaneous holds between two fixed, disjoint placements."""
    pair = [(h,c) for h,c in nearby if c.task.kind == HOLD
            and c.task.note.kind == "touchhold" and abs(c.task.note.t-note.t) < 1]
    if len(pair) != 2 or pair[0][0] == pair[1][0]:
        return []
    held = [c.task.note for _,c in pair] + [
        v for v in targets if v.kind == "touchhold" and abs(v.t-note.t) < 1]
    if max(v.end for v in held)-min(v.end for v in held) > 25:
        return []
    pads = frozenset(v.zone for v in held)
    poses = cover(pads, pads)
    if len(poses) != 2 or not pads <= footprint(*poses[0]) | footprint(*poses[1]):
        return []
    poses = sorted(poses)
    return [(h, c, stroke(c, [(c.task.t, *poses[h], PALM), (c.task.end, *poses[h], AIR)]))
            for h,c in pair]


def leave_open(c, note):
    """A neighbouring touch needs a fresh edge, even beside a long hold."""
    a = c.task
    if (a.kind != PALM or a.note.kind != "touchhold" or len(c.points) != 2
            or a.t >= note.t-150 or a.end <= note.t or a.a != a.b):
        return
    pads = footprint(*a.a)
    if note.zone in pads:
        choices = [(dist(pos, a.a), pos) for mask,pos in placements()
                   if note.zone not in mask and pads-{note.zone} <= mask]
        if choices:
            pos = min(choices)[1]
            return stroke(c, [(a.t, *pos, PALM), (a.end, *pos, AIR)])


def touch_brush(c, note, deeper):
    """Keep the end fingers on the seam when brushing a field of touches."""
    a = c.task
    if a.kind == TOUCH:
        if (note.kind == "touch" and len(c.points) > 2 and 45 < a.t-note.t <= 110
                and dist(a.a, center(note.zone)) * AIR_MS < a.t-note.t):
            return stroke(c, [(note.t, *center(note.zone), TOUCH)] + c.points)
        return spread_rail(c, .9 if deeper else 1.)
    # Paired columns have their tips closer to the centre line than the
    # middle of each stroke. Extend the tips to E, keeping the same span.
    if a.kind == PALM and len(c.points) >= 4 and a.end-a.t < 340:
        points = []
        tip = .84 if note.zone.startswith("D") else (.68 if deeper else .58)
        for t, x, y, k in c.points:
            if abs(x) < .20 and abs(y) >= .35:
                y = tip if y > 0 else -tip
            points.append((t, x, y, k))
        if points != c.points:
            return stroke(c, points)
        if note.zone.startswith("B"):
            return spread_rail(c, .85)


def shared_exit(rows, note):
    """In two timed V turns the first wrist may already trace the entire
    incoming leg. Join the outgoing leg one pad beyond the shared corner.
    """
    path = note.paths[0]
    if len(path) != 5 or len(note.shapes) != 1 or "V" not in note.shapes[0]:
        return
    half = (note.end-note.start)/2
    for row in rows:
        for c in row:
            n = c.task.note
            if (n.paths and len(n.paths) == 1 and n.paths[0][-3:] == path[:3]
                    and abs(n.end-note.start-half) < 1 and abs(n.start+half-note.start) < 1):
                return note.end-half*.5, center(path[-2].split("|")[0])


def around_anchor(rows, h, rail):
    """For a turn around a sustained touch, leave room to uncross at the
    release. Swap the lead-in and the anchor together if that crosses less.
    """
    start = rail.task.note.start
    other = rows[1-h]
    anchor = next((c for c in other if c.task.kind == HOLD and c.task.note.kind == "touchhold"
                   and abs(c.task.t-start) < 1 and c.task.end-start >= 600), None)
    if not anchor:
        return
    a = anchor.task
    end = min(a.end, a.note.end-125)
    hold = stroke(anchor, [*anchor.points[:-1], (end, *a.b, AIR)])
    other[other.index(anchor)] = hold
    cost = crossing_cost(rail.points, hold.points)
    if cost[h] <= cost[1-h]:
        return
    lead = [c for c in rows[h] if start-1 <= c.task.t <= rail.task.t]
    if any(c is not rail and c.task.kind != TOUCH for c in lead):
        return
    for row, give, take in ((other, [hold], lead), (rows[h], lead, [hold])):
        i = row.index(give[0])
        if i + len(give) < len(row) and row[i+len(give)].task.t-take[-1].task.end < 150:
            return
        if i and take[0].task.t-row[i-1].task.end < 150:
            return
    i = rows[h].index(lead[0])
    rows[h][i:i+len(lead)] = [hold]
    j = other.index(hold)
    other[j:j+1] = lead


def fit_gap(rows, note):
    """Wait for a free hand rather than abandoning a late launch.

    Only insert into real gaps. The usual flight and repetition limits are
    applied again when fitting the new row, including the following landing.
    """
    from .hands import rail_section, stroke as trace

    exit_leg = None
    if note.paths:
        if len(note.paths) != 1 or not note.shapes or note.end-note.start < 450:
            return False
        t, end = note.start, note.end-24
        a, b = rim(note.zone, .94), rim("A"+note.shapes[-1][-1], .94)
        exit_leg = shared_exit(rows, note)
        if exit_leg:
            t, a = exit_leg
        latest = t+(end-t)*.42
        kind = SLIDE
    else:
        t, latest = note.t, note.t+145
        a = b = center(note.zone)
        end = note.end-25
        kind = HOLD if note.kind == "touchhold" else TOUCH
    slots = []
    earliest = t-130 if kind == TOUCH else t
    for h, row in enumerate(rows):
        for j in range(len(row)+1):
            prev = row[j-1].task if j else None
            after = row[j].task if j < len(row) else None
            if after and after.t < earliest+60:
                continue
            at = earliest
            if prev:
                at = max(at, prev.t+60, prev.end+max(15, AIR_MS*dist(prev.b, a)))
            if at > latest:
                break
            leave = end
            if after:
                lift = after.t-max(15, AIR_MS*dist(b, after.a))
                if kind == TOUCH:
                    at = max(at, min(t, after.t-60, lift-34))
                    leave = at+34
                if kind == HOLD and note.end-t >= 600:
                    leave = max(note.end-125, min(leave, lift))
                if at+60 > after.t or max(at+34, leave) > lift:
                    continue
            else:
                at = max(t, at)
            slots.append((abs(at-t)+25*abs(a[0]-(h-.5)), h, j, at, max(leave, at+34)))
    if not slots:
        return False
    _, h, j, at, leave = min(slots)
    task = Task(at, leave, a, b, kind, note)
    if exit_leg:
        task = rail_section(task, [a,b], at, leave-6)
        if not task:
            return False
    points = trace(task, at)
    if points[-1][0] > leave+1:
        return False
    contact = Contact(h, replace(task, end=points[-1][0]), points)
    rows[h].insert(j, contact)
    if kind == SLIDE and not exit_leg:
        around_anchor(rows, h, contact)
    return True


def revise(rows, targets, mode):
    """Try a single glove first, then the opposite side or a paired brush."""
    out = [r.copy() for r in rows]
    changed = set()
    inserted = False
    for n in targets:
        if mode == GAP:
            if not any(c.task.note is n and c.task.kind in (HOLD, SLIDE, FAN)
                       for row in rows for c in row):
                inserted |= fit_gap(out, n)
            continue
        t = n.start if n.paths else n.t
        nearby = [(h,c) for h,row in enumerate(rows) for c in row
                  if c.task.t <= t+95 and c.task.end >= t-55]
        key = lambda pair: (pair[1].task.note is not n, pair[1].task.kind != PALM,
                            dist(pair[1].task.a, center(n.zone)))
        nearby.sort(key=key)
        if mode == NEAR and n.kind == "touchhold":
            pair = hold_chord(nearby, n, targets)
            if pair and all(c in out[h] for h,c,_ in pair):
                for h,c,held in pair:
                    out[h][out[h].index(c)] = held
                    changed.add(c)
                continue
        rails = [(h,c) for h,c in nearby if c.task.note.paths]
        if n.paths:
            rails = [(h,c) for h,c in rails if c.task.note is n or abs(c.task.note.start-t) < 5]
        if rails and not (mode == BOTH and not n.paths and any(c.task.kind == HOLD for _,c in nearby)):
            if len(rails) == 2 and mode == OTHER:
                rails.reverse()
            for h,c in rails[:2 if mode == BOTH else 1]:
                if c in changed or c not in out[h]:
                    continue
                if c.task.kind == FAN:
                    if take_fan(out, h, c):
                        changed.add(c)
                    continue
                if c.task.kind not in (PALM, SLIDE):
                    continue
                scale = (.87, 1., .82)[mode]
                if c.task.kind == PALM and scale == 1.:
                    continue
                out[h][out[h].index(c)] = spread_rail(c, scale)
                changed.add(c)
            continue
        if n.paths:
            continue
        if mode == OTHER:
            nearby.reverse()
        for h, c in nearby:
            if c in changed or c not in out[h]:
                continue
            if c.task.kind == HOLD:
                candidate = with_anchor(c, n, targets)
            else:
                candidate = leave_open(c, n) or touch_brush(c, n, mode != NEAR)
            if candidate is None:
                continue
            out[h][out[h].index(c)] = candidate
            changed.add(c)
            if mode != BOTH:
                break
    if changed or inserted:
        return out


def preserves(current, trial):
    """A new brush must not erase a hit or lower overall timing accuracy."""
    return (trial.achievement >= current.achievement-1e-9
            and all(a.result == 7 or b.result != 7
                    for a,b in zip(current.states, trial.states)))


def preserves_grades(current, trial):
    # Protect the normal playthrough while improving coverage. Results
    # 0-2 are the three perfect timings. Break bonuses still count in score.
    return (trial.achievement >= current.achievement-1e-9
            and all(b.result <= max(2, a.result) for a,b in zip(current.states, trial.states)))


def finish_fans(rows, env):
    """A fan can score GOOD even with an unfinished outside lane."""
    pending = {id(n) for n,s in zip(env.notes, env.states) if len(n.paths) > 1 and s.result >= 3}
    if not pending:
        return
    out = [r.copy() for r in rows]
    changed = False
    for h,row in enumerate(rows):
        for c in row:
            if c.task.kind == FAN and id(c.task.note) in pending:
                changed |= take_fan(out, h, c)
    if changed:
        return out


def sustain_touches(rows, env):
    """Follow a short chord into its sustained centre. A group can award
    the head even if the palm lifts immediately and misses the entire tail.
    """
    out = [r.copy() for r in rows]
    changed = set()
    for n, state in zip(env.notes, env.states):
        if n.kind != "touchhold" or state.result != 6 or n.end-n.t < 450:
            continue
        for h, row in enumerate(rows):
            for i, c in enumerate(row):
                a = c.task
                if abs(a.t-n.t) > 35 or c in changed or len(c.points) != 2:
                    continue
                if a.note is n and a.kind == HOLD and state.dt is None:
                    # A passing hand was still on this pad. Give it time to
                    # leave, then press with a fresh edge inside the window.
                    points = [(a.t+90, *a.a, HOLD), c.points[-1]]
                elif (n.zone == "C" and a.kind == PALM and a.note.kind == "touch"
                      and abs(a.note.t-n.t) < 1 and a.end-a.t <= 100):
                    # Point the inside finger at C, leaving the wrist on
                    # its own side and room for the other arm to pass.
                    pos = ((2*h-1)*PALM_RADIUS, 0.)
                    end = n.end-85
                    if i+1 < len(row):
                        after = row[i+1].task
                        end = min(end, after.t-max(40, AIR_MS*dist(pos, after.a)))
                    if end < n.end-125 or dist(a.a, pos)*AIR_MS > 85:
                        continue
                    points = [c.points[0], (a.t+30, *a.a, PALM),
                              (a.t+115, *pos, PALM), (end, *pos, AIR)]
                else:
                    continue
                out[h][i] = stroke(c, points)
                changed.add(c)
                break
            else:
                continue
            break
    if changed:
        return out


def refine(chart, rows, plan, render):
    """Try a bounded number of full-chart alternatives, keeping the original
    if the new movement conflicts with another note in either replay.
    """
    if not any(n.paths or n.kind.startswith("touch") for n in chart.notes):
        return plan
    env = replay(chart, plan)
    strict = None
    for mode in (NEAR, OTHER, BOTH, GAP):
        targets = [n for n,s in zip(chart.notes, env.states)
                   if s.result == 7 and (n.paths or n.kind.startswith("touch"))]
        if not targets:
            break
        trial = revise(rows, targets, mode)
        if trial is None:
            continue
        candidate = render(trial)
        played = replay(chart, candidate)
        if played.counts["MISS"] >= env.counts["MISS"] or not preserves(env, played):
            continue
        if strict is None:
            strict = replay(chart, plan, False)
        checked = replay(chart, candidate, False)
        if preserves(strict, checked):
            rows, plan, env, strict = trial, candidate, played, checked

    def improve(trial):
        nonlocal rows, plan, env, strict
        if trial is None:
            return
        candidate = render(trial)
        played = replay(chart, candidate)
        if played.achievement > env.achievement+1e-9 and preserves_grades(env, played):
            strict = strict or replay(chart, plan, False)
            checked = replay(chart, candidate, False)
            if preserves(strict, checked):
                rows, plan, env, strict = trial, candidate, played, checked

    improve(finish_fans(rows, env))

    # Tight bends can pass only because the default judge permits a missing
    # intermediate gate. Prefer a continuous brush even on a perfect score.
    short_rails = any(n.paths and n.end-n.start < 450 for n in chart.notes)
    for mode in ((NEAR, BOTH, OTHER) if short_rails else ()):
        strict = strict or replay(chart, plan, False)
        targets = [n for n,s in zip(chart.notes, strict.states) if n.paths and s.result == 7]
        if not targets:
            break
        trial = revise(rows, targets, mode)
        if trial is None:
            continue
        candidate = render(trial)
        checked = replay(chart, candidate, False)
        if checked.counts["MISS"] >= strict.counts["MISS"] or not preserves(strict, checked):
            continue
        played = replay(chart, candidate)
        if preserves_grades(env, played):
            rows, plan, env, strict = trial, candidate, played, checked
    if env.counts["GOOD"]:
        improve(sustain_touches(rows, env))
    return prefer_fans(chart, rows, plan, render, env, strict)
