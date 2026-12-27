"""Plan in-place bursts and alternating strikes before rendering."""

from dataclasses import replace
from functools import lru_cache
from itertools import pairwise
from math import cos, dist, pi, sin

from .hand_policy import BURST_PRESS, HOLD, ROLL, STEP_MS, SWEEP, TAP, Task, flight


def short_jacks(seq):
    """Offer in-place repeats at consecutive onsets, including chord edges.

    A steady stream of single keys leading into or out of a stack cues
    alternation. Chords break that cue, but do not break a repeated lane.
    """
    beats = []
    for i, a in enumerate(seq):
        if not beats or a.t - beats[-1][0] >= 1:
            beats.append((a.t, {}))
        if a.kind in (TAP, HOLD) and a.note.kind in ("tap", "hold") and not a.arc:
            beats[-1][1][a.note.zone] = i

    def neighbors(k, step, delta):
        if len(beats[k][1]) != 1:
            return []
        lead = []
        for _ in range(3):
            j = k + step
            if (not 0 <= j < len(beats) or len(beats[j][1]) != 1
                    or abs(abs(beats[j][0]-beats[k][0])-delta) > max(3., delta*.1)):
                break
            lead.append(int(next(iter(beats[j][1]))[1]))
            k = j
        return lead

    def guided(i, j, key, delta):
        left, right = neighbors(i, -1, delta), neighbors(j-1, 1, delta)
        for lead in (left, right):
            if len(lead) >= 2 and lead[0] != lead[1]:
                return True
            if len(lead) == 3 and (lead[0]-lead[2]) % 8 in (1, 7):
                return True
        # The middle of AA BB CC has a pair on *both* sides. Carry the
        # alternation through a staircase, but leave distant stacks local.
        return (len(left) >= 2 and len(right) >= 2
                and (key-left[0]) % 8 == (right[0]-key) % 8 in (1, 7))

    for i, (t, keys) in enumerate(beats):
        for zone, first in keys.items():
            if i and zone in beats[i-1][1] and t-beats[i-1][0] <= 165:
                continue
            j = i+1
            while j < len(beats) and zone in beats[j][1] and beats[j][0]-beats[j-1][0] <= 165:
                j += 1
            if j-i not in (2, 3):
                continue
            run = [keys[zone] for _, keys in beats[i:j]]
            delta = (beats[j-1][0]-t)/(j-i-1)
            # Short impulses, never a sustained increase in wrist speed.
            minimum = 75. if j-i == 2 else 85.
            if any(b.t-a.t < minimum-1e-6 or a.end+15 > b.t or a.note.end > b.t+.5
                   for a, b in pairwise(seq[k] for k in run)):
                continue
            if delta <= 130 and guided(i, j, int(zone[1]), delta):
                continue
            for k in run:
                seq[k] = replace(seq[k], burst=(first, minimum))


def jack_end(seq, i):
    """Exclusive end of an uninterrupted run. Do not steal a hand from a chord."""
    a = seq[i]
    j = i + 1
    if a.kind != TAP or a.burst or (i and a.t - seq[i-1].t < 1):
        return j
    while j < len(seq) and seq[j].kind == TAP and seq[j].note.zone == a.note.zone:
        if not 1 <= seq[j].t - seq[j-1].t <= 130:
            break
        if j+1 < len(seq) and seq[j+1].t - seq[j].t < 1:
            break
        j += 1
    if j == i+2 and seq[i+1].t - a.t >= 100:
        return i+1
    return j


def pace_trills(seq):
    """Share timing drift across a fast, regular ABAB trill on separate lanes."""
    i = 0
    while i+3 < len(seq):
        a, b = seq[i:i+2]
        dt = b.t - a.t
        if (a.kind != TAP or b.kind != TAP or a.note.zone == b.note.zone
                or not 1 <= dt < STEP_MS or (i and a.t - seq[i-1].t < 1)):
            i += 1
            continue
        j = i+2
        while (j < len(seq) and seq[j].kind == TAP and seq[j].note.zone == seq[j-2].note.zone
               and abs(seq[j].t - seq[j-1].t - dt) < 1):
            j += 1
        if j-i < 4 or (j < len(seq) and (seq[j].t - seq[j-1].t < 1
                        or seq[j].note.zone == seq[j-1].note.zone and seq[j].t - seq[j-1].t <= 130)):
            i += 1
            continue
        lead = min(85., (STEP_MS - dt) * (j-i-1) / 2)
        early = min(lead, a.t - seq[i-1].t - 1) if i else lead
        late = min(lead, seq[j].t - seq[j-1].t - 1) if j < len(seq) else lead
        # Preserve chronological order at both ends of the trill. Additional
        # recovery between contacts on the same hand is enforced by flight().
        for k in range(i, j):
            task = seq[k]
            shift = (early+late) * (k-i) / (j-i-1) - early
            seq[k] = replace(task, t=task.t+shift, end=task.end+shift, alternating=True)
        i = j


@lru_cache(None)
def layouts(key):
    angle = (key - .5) * pi / 4

    def point(r, turn=0.):
        return r * sin(angle + turn), -r * cos(angle + turn)

    # Different places within ONE switch still require its release before
    # reactivation. In the mixed case each hand controls an independent input.
    inner = sorted((point(.76, -.17), point(.76, .17)))
    outer = sorted((point(1.07, -.14), point(1.07, .14)))
    mixed = sorted((point(.76), point(1.07)))
    return (("inner", inner), ("outer", outer), ("mixed", mixed), ("mixed", mixed[::-1]))


def exit_delay(last, following):
    """Estimate the cost of leaving a run for the next two targets."""
    if not following:
        return 0.
    a = following[0]
    best = float("inf")
    for h in (0, 1):
        at = max(a.t, last[h].end + flight(last[h], a))
        # Leave the nearer arm available for the next launch.
        cost = at - a.t + 20 * max(0., a.a[0] * (1 - 2*h))
        if len(following) > 1:
            b = following[1]
            free = last[1-h]
            ready = min(free.end + flight(free, b), at + a.end - a.t + flight(a, b))
            cost += max(0., ready - b.t)
        best = min(best, cost)
    return best


def roll_pairs(run, previous, following):
    """A compact K-to-A stroke can play two notes without two wrist lifts.

    Sample the real transition across the rim. No zone or hit is inserted
    into the action stream. Alternate whole strokes for a stationary roll.
    """
    if len(run) % 2:
        return None
    if len(run) == 2 and not (following and following[0].kind == SWEEP
                              and len(following[0].arc) == 5):
        return None
    gaps = [b.t - a.t for a, b in zip(run, run[1:])]
    if min(gaps) < 30 or max(gaps) >= STEP_MS or max(gaps)-min(gaps) > 2:
        return None
    # Don't brush the screen beneath an active rail or a held contact.
    if any(p.kind != TAP and p.end > run[0].t for p in previous):
        return None
    angle = (int(run[0].note.zone[1]) - .5) * pi / 4
    side = .14 if cos(angle) > 0 else -.14
    best, best_cost = None, float("inf")
    for first in (0, 1):
        last = previous.copy()
        steps = []
        cost = 0.
        for k in range(0, len(run), 2):
            hand = first ^ (k//2 % 2)
            a, b = run[k:k+2]
            theta = angle + (2*hand-1)*side
            x, y = sin(theta), -cos(theta)
            start, end = (1.072*x, 1.072*y), (.928*x, .928*y)
            # Use the last 20 ms before the second hit to transfer pressure.
            # At the middle knot the fingertip has just crossed into A.
            at = max(a.t, last[hand].end + flight(last[hand], replace(a, a=start)))
            if steps:
                # Clear both sensors before the next wrist takes over.
                at = max(at, steps[-1][1].end + 6)
            if at - a.t > 35:
                break
            mid = at + (b.t-a.t)
            arc = [(at, *start)]
            for j in range(9):
                u = j/8
                r = 1.072 - .144*u*u*(3-2*u)
                if j == 4:
                    r = .9999
                arc.append((mid + 5*(j-4), r*x, r*y))
            step = Task(at, mid+24, start, end, ROLL, a.note, tuple(arc), alternating=True)
            cost += at-a.t + 4*dist(last[hand].b, start)
            last[hand] = step
            steps.append((hand, step))
        else:
            cost += exit_delay(last, following)
            if cost < best_cost:
                best, best_cost = steps, cost
    return best


def alternate(run, previous, following, style):
    """Compare both starting hands, entry, exit and separation for the whole run."""
    if style == "auto":
        rolls = roll_pairs(run, previous, following)
        if rolls:
            return rolls
    times = [run[0].t]
    for task in run[1:]:
        times.append(max(task.t, times[-1] + STEP_MS))
    # Spread drift either side of the beat on over-speed runs. The judge
    # still sees the real contact times, including early, late and missed taps.
    drift = times[-1] - run[-1].t
    if following and following[0].kind == SWEEP and following[0].note.zone == run[-1].note.zone:
        drift = max(0., times[-1] + STEP_MS - following[0].t)
    advance = min(100., drift / 2)
    fast = (run[-1].t - run[0].t) / (len(run) - 1) < 70
    preferred = "mixed" if len(run) >= 5 or fast and len(run) >= 3 else "inner" if fast else "outer"
    best, best_cost = None, float("inf")
    for layout, points in layouts(int(run[0].note.zone[1])):
        # Short doubles embedded in a moving pattern still need both hands
        # to get to the next lane. Apply the fixed style to trains of 3+.
        if len(run) >= 3 and style != "auto" and layout != style:
            continue
        for first in (0, 1):
            last = previous.copy()
            steps = []
            cost = 0. if layout == preferred else 14.
            cost += 10. * max(0., points[0][0] - points[1][0])
            for k, (a, goal) in enumerate(zip(run, times)):
                hand = first ^ (len(steps) % 2)
                prev, pos = last[hand], points[hand]
                strike = replace(a, a=pos, b=pos, alternating=True)
                ready = prev.end + flight(prev, strike)
                aim = min(a.t, goal - advance)
                at = max(aim, ready)
                if steps:
                    at = max(at, steps[-1][1].t + STEP_MS)
                if at - a.t > 100:
                    if k < 2:
                        break  # the other hand is occupied
                    cost += 200
                    continue  # never let an unplayable run displace the rest of the song
                cost += at - aim + 4 * dist(prev.b, pos)
                strike = replace(strike, t=at, end=at+BURST_PRESS)
                last[hand] = strike
                steps.append((hand, strike))
            else:
                cost += 2 * exit_delay(last, following)
                if cost < best_cost:
                    best, best_cost = steps, cost
    return best
