"""Short open-hand strokes for slide interiors. Choose the path by touch
regions. Only the ordinary hand renderer and judge can accept a proposal.
"""
from bisect import bisect_left
from collections import Counter
from dataclasses import replace
from functools import lru_cache
from itertools import groupby, product
from math import dist, hypot

from .hand_policy import FAN, FINGERS, PALM, SLIDE, SWEEP, TOUCH, rim
from .motion import RADIUS
from .palms import footprint, open_hand, placements
from .zones import center, neighbors


# Small vertical/horizontal wipes. At this radius an open hand reaches
# three neighbouring B pads and C, staying clear of every outside A pad.
GRIPS = tuple((x,y) for u,v in product((-.28,.28), (-.14,.14))
              for x,y in ((u,v),(v,u)))


def length(path):
    return sum(dist(p,q) for p,q in zip(path,path[1:]))


def outer(pads):
    """A short brush across the seam between adjacent rim pads."""
    if len(pads) > 2:
        return
    x,y = (sum(axis) for axis in zip(*(center(z) for z in pads)))
    r = hypot(x,y)
    if r < .1:
        return
    point = (.69*x/r,.69*y/r)
    if set(pads) <= footprint(*point):
        return point


def spread_options(count, vertical):
    if count == 1:
        return tuple((p,) for p in GRIPS)
    # Keep the two wrists in separate strips while the fingers share C.
    return tuple(((u,-.28),(v,.28)) if vertical else ((-.28,u),(.28,v))
                 for u,v in product((-.14,.14), repeat=2))


@lru_cache(512)
def inner(paths, before, after, vertical):
    """Shortest sequence of comfortable poses covering ordered gates.
    A single pose may advance both stars. Each move must make progress.
    """
    options = spread_options(len(paths), vertical)
    masks = [frozenset().union(*(footprint(*p) for p in pose)) for pose in options]
    end = tuple(map(len, paths))

    @lru_cache(None)
    def visit(cursors, last):
        pos = before if last < 0 else options[last]
        if cursors == end:
            return sum(map(dist,pos,after)), ()
        choices = []
        for j,pads in enumerate(masks):
            advanced = []
            for path,k in zip(paths,cursors):
                while k < len(path) and any(z in pads for z in path[k].split("|")):
                    k += 1
                advanced.append(k)
            nxt = tuple(advanced)
            if nxt == cursors:
                continue
            cost, rest = visit(nxt, j)
            choices.append((cost + sum(map(dist,pos,options[j])) + .13, (j,)+rest))
        return min(choices, default=(float("inf"), ()))

    cost, steps = visit((0,)*len(paths), -1)
    if cost < float("inf"):
        return tuple(options[i] for i in steps)


def positions(tasks):
    """Turn runs of inner and outer gates into one or two coupled wipes."""
    first = tuple(rim(a.note.zone, .73) for a in tasks)
    last = tuple(center(a.note.paths[0][-2].split("|")[0]) for a in tasks)
    vertical = len(tasks) == 2 and abs(first[0][0]-first[1][0]) < .36
    if vertical and first[0][1] > first[1][1]:
        return None
    groups = [[(outside,tuple(g)) for outside,g in groupby(a.note.paths[0][1:-1],
                lambda z: z.startswith("A") and "|" not in z)] for a in tasks]
    if any([k for k,_ in group] != [k for k,_ in groups[0]] for group in groups):
        return None

    def rim_pose(i):
        points = tuple(outer(row[i][1]) for row in groups)
        if None not in points:
            return tuple(sorted(points, key=lambda p: p[0]))

    poses = [first]
    for i,(outside,_) in enumerate(groups[0]):
        if outside:
            points = rim_pose(i)
            if not points:
                return None
            poses.append(points)
        else:
            following = rim_pose(i+1) if i+1<len(groups[0]) else last
            if not following:
                return None
            steps = inner(tuple(row[i][1] for row in groups), poses[-1], following, vertical)
            if not steps:
                return None
            poses.extend(steps)
    # Don't trade tracing the arrows for a wrist collision.
    if len(tasks) == 2:
        for (a,b),(p,q) in zip(poses,poses[1:]):
            dx,dy = a[0]-b[0], a[1]-b[1]
            vx,vy = p[0]-q[0]-dx,p[1]-q[1]-dy
            u = max(0.,min(1.,-(dx*vx+dy*vy)/max(1e-8,vx*vx+vy*vy)))
            if hypot(dx+u*vx,dy+u*vy)<.46:
                return None
    return poses


def propose(tasks, parts):
    poses = positions(tasks)
    if not poses or len(poses) < 2:
        return
    old = sum(length([p[1:] for p in head.arc]) for head,_ in parts)
    travel = sum(length(row) for row in zip(*poses))
    if travel > .82 * old:
        return
    # A common clock keeps both sides in phase. Smooth turns happen in
    # the motion fitter. Hold each critical pose briefly before reversing.
    start = min(head.t for head,_ in parts)
    times = [start]
    for a,b in zip(poses,poses[1:]):
        times.append(times[-1]+max(62., 32+max(map(dist,a,b))*128))
    end = times[-1]+24
    if end+230 > min(tail.t for _,tail in parts):
        return
    # An outside pose may be the other loop's exit. Lift off the seam
    # before moving back inward, so a permitted skip cannot finish it.
    exits = {z for a in tasks for z in a.note.paths[0][-1].split("|")}
    cuts = [k+1 for k,pose in enumerate(poses[1:-1],1)
            if any(footprint(*p) & exits for p in pose)]
    bounds = [0,*cuts,len(poses)]
    result = []
    for task,(_,tail),path in zip(tasks,parts,zip(*poses)):
        arc = tuple((t,*p) for t,p in zip(times,path))
        moves = [open_hand(task,path[i],times[j-1]+24,arc[i:j]) for i,j in zip(bounds,bounds[1:])]
        result.append((*moves,tail))
    return result


def wait_for_exit(task, parts, events, times, rails):
    """Leave the exit unavailable until the last risky touch has lifted.
    D/E seams and B next to the exit need margin even when an ideal
    fingertip happens not to trigger A. K is a separate physical button.
    """
    n = task.note
    final = set(n.paths[0][-1].split("|"))
    nearby = final.union(*(neighbors(z) for z in final))
    head, tail = parts
    until = head.t
    for b in events[bisect_left(times,n.t-1):bisect_left(times,n.target-90)]:
        if b.kind.startswith("touch") and b.zone in nearby:
            until = max(until, b.end+120)
    # Another rail may start at our exit or run through it. Guard its
    # scheduled visits, including visits that occur before the last leg.
    for other in rails:
        if (other is n or other.end < head.t or other.start > n.target-120
                or (abs(other.start-n.start)<1 and abs(other.end-n.end)<1)):
            continue
        for lane,marks in zip(other.paths,other.marks):
            for z,t in zip(lane,marks):
                if head.t-20 <= t < n.target-120 and final.intersection(z.split("|")):
                    until = max(until,t+105)
    if until <= head.t+1:
        return
    if any(b.kind in ("tap","hold") and b.zone==n.zone and abs(b.t-task.t)<1
           for b in events[bisect_left(times,task.t-1):bisect_left(times,task.t+1)]):
        return
    if until + (head.end-head.t) + 170 <= tail.t:
        delay = until-head.t
        return replace(head,t=until,end=head.end+delay,
                       arc=tuple((t+delay,x,y) for t,x,y in head.arc)),tail
    # A late touch can leave room for just one fluid finish, with no
    # separate lift. Keep the original entry time into the last zone.
    if tail.t-until >= (head.end-head.t)*.82:
        # If the next touch falls beside the launch, start on that beat
        # with the other hand instead of reaching across a moving wrist.
        latest = tail.t-(head.end-head.t)*.82
        for b in events[bisect_left(times,until):bisect_left(times,latest+1)]:
            if b.kind=="touch" and b.zone in neighbors(n.zone):
                until = b.t
                break
        scale = (tail.t-until)/(head.arc[-1][0]-head.t)
        lead = tuple((until+(t-head.t)*scale,x,y) for t,x,y in head.arc[:-1])
        return (replace(head,t=until,arc=lead+tail.arc,end=tail.end,b=tail.b),)


def proposals(chart, seq):
    from .hands import leave_tail

    events = [n for n in chart.notes if not n.paths]
    times = [n.t for n in events]
    rails = [n for n in chart.notes if n.paths]
    shared = Counter((round(n.start,3),n.zone) for n in rails)
    launches = ((i,a) for i,a in enumerate(seq) if a.note.paths)
    for _,group in groupby(launches, lambda pair: round(pair[1].t, 3)):
        batch = list(group)
        if len(batch)>2:
            continue
        ids, tasks = zip(*batch)
        if any(a.kind != SLIDE or a.arc or shared[round(a.note.start,3),a.note.zone]>1
               or a.note.end-a.note.start < 900 for a in tasks):
            continue
        if len(tasks)==2 and (tasks[0].note.zone==tasks[1].note.zone or
                              abs(tasks[0].end-tasks[1].end)>1):
            continue
        parts = [leave_tail(a, events[bisect_left(times,a.t-1):bisect_left(times,a.note.target-60)])
                 for a in tasks]
        if not all(parts):
            continue
        delayed = [wait_for_exit(a,p,events,times,rails) for a,p in zip(tasks,parts)]
        if any(delayed):
            yield {i:m for i,m in zip(ids,delayed) if m}, True
            continue
        if any(sum(z[0] in "BC" for z in a.note.paths[0]) < 2 for a in tasks):
            continue
        moves = propose(tasks, parts)
        if moves:
            yield dict(zip(ids,moves)), False


def already_swept(chart, seq, plan):
    """Reuse real progress made by a preceding sweep. Even without skips
    the stored gates must leave at most the two touched by the final flick.
    """
    from .engine import Env
    from .hands import leave_tail
    from .replay import Stream

    prior = -float("inf")
    checks = []
    for i,a in enumerate(seq):
        if (a.kind == SLIDE and not a.arc and a.note.end-a.t >= 900
                and prior >= a.note.t-50 and len(a.note.paths[0]) >= 4):
            parts = leave_tail(a, ())
            if parts:
                head, tail = parts
                checks.append((head.t-1,i,tail))
        if a.kind in (SWEEP, TOUCH, SLIDE, PALM, FAN):
            prior = max(prior,a.end)
    if not checks:
        return
    strict = Env(chart, skip=False, record=False)
    stream = Stream(plan.actions)
    index = {id(n):i for i,n in enumerate(chart.notes)}
    for at,i,tail in sorted(checks):
        stream.play(strict, at)
        n = seq[i].note
        state = strict.states[index[id(n)]]
        if state.result is None and state.cursors[0] >= len(n.paths[0])-2:
            yield i, (tail,)


def effort(tracks, lo, hi):
    """Include the approach and exit. Count travel while down, flight,
    extra landings and time spent reaching across the opposite wrist."""
    cost = crowd = close = 0.
    down = []
    for row in tracks:
        i = max(0, bisect_left(row,(lo,))-1)
        j = bisect_left(row,(hi,))+1
        part = row[i:j]
        down.append(part)
        for a,b in zip(part,part[1:]):
            dt = b[0]-a[0]
            fraction = (min(hi,b[0])-max(lo,a[0]))/dt
            cost += dist(a[1:3],b[1:3]) * max(0.,fraction) * (1. if a[3] else .45)
            if not a[3] and b[3] and lo <= b[0] < hi:
                cost += .12
    # Merge both clocks. A long stationary hold can have no new knots
    # at all while the opposite hand is crossing over it.
    left, right = down
    i = j = 0
    while i+1 < len(left) and j+1 < len(right):
        a,b = left[i:i+2]
        r,s = right[j:j+2]
        start = max(lo,a[0],r[0])
        stop = min(hi,b[0],s[0])
        if a[3] and r[3] and stop > start:
            # Use the same panel radius and hand clearance as the arm audit.
            steps = max(1,round(120*(stop-start)))
            dt = (stop-start)/steps
            for k in range(steps):
                at = start+(k+.5)*dt
                u,v = (at-a[0])/(b[0]-a[0]), (at-r[0])/(s[0]-r[0])
                x = a[1]+u*(b[1]-a[1])-r[1]-v*(s[1]-r[1])
                y = a[2]+u*(b[2]-a[2])-r[2]-v*(s[2]-r[2])
                gap = hypot(x,y)
                cost += max(0.,x)*dt*3
                if x > .05 or gap < .19:
                    crowd += dt
                if gap*RADIUS < .038:
                    close += dt
        i += b[0] <= s[0]
        j += s[0] <= b[0]
    return cost,crowd,close


@lru_cache(1024)
def close_grips(wanted):
    """All fingers travel together. Prefer a natural landing near the
    centre of the two pads, with some tolerance for imperfect placement.
    """
    points = [center(z) for z in sorted(wanted)]
    middle = tuple(sum(axis)/len(points) for axis in zip(*points))
    poses = [(footprint(*middle), middle)] + placements()
    valid = []
    for pads,pos in poses:
        if not wanted <= pads:
            continue
        x,y = pos
        misses = sum(not wanted <= footprint(x+u,y+v)
                     for u,v in ((.02,0),(-.02,0),(0,.02),(0,-.02)))
        cost = .12*misses + dist(pos,middle) + .04*len(pads-wanted)
        valid.append((cost,pads,pos))
    return tuple(valid)


def touch_pairs(seq):
    """Adjacent doubles and lightly staggered touches can share one
    real downstroke. Only the judge may assist a simultaneous group.
    Keep existing chord, hold and fast sweep planners intact.
    """
    from .engine import groups

    taps = [(i,a) for i,a in enumerate(seq) if a.kind==TOUCH and not a.arc]
    if len(taps)<2:
        return
    counts = Counter(a.t for _,a in taps)
    held = {a.t for a in seq if a.note.kind=="touchhold"}
    slides = [a.note for a in seq if a.note.paths]
    # A pair on each side of the screen can be two separate single-hand
    # landings. Never split a larger linked group that can use assistance.
    linked = groups([a.note for _,a in taps]) if max(counts.values())>2 else {}
    used = set()
    for j,(i,a) in enumerate(taps[:-1]):
        if i in used or a.t in held:
            continue
        if counts[a.t]>2:
            part = linked.get(j, ())
            if len(part)!=2 or part[0]!=j:
                continue
            k,b = taps[part[1]]
        else:
            k,b = taps[j+1]
        if (b.t-a.t>100 or b.t in held or
                (b.t!=a.t and (counts[b.t]>1 or counts[a.t]>1)) or a.note.zone==b.note.zone):
            continue
        # Avoid breaking a connected roll into a string of re-attacks.
        if b.t!=a.t and ((j and a.t-taps[j-1][1].t<=95) or
                         (j+2<len(taps) and taps[j+2][1].t-b.t<=95)):
            continue
        if dist(a.a,b.a)>.55:
            continue
        wanted = frozenset((a.note.zone,b.note.zone))
        options = close_grips(wanted)
        if not options:
            continue
        at = (a.t+b.t)*.5
        protected = {zone for n in slides if n.t-50 <= at < n.target-65
                     for lane in n.paths for zone in lane[-1].split("|")}
        # Avoid touching a third pad wanted by a fresh nearby press.
        reserved = {t.note.zone for t in seq[max(0,i-5):k+6]
                    if t is not a and t is not b and not t.note.paths
                    and at-65 <= t.t <= at+150}
        def value(option):
            cost,pads,_ = option
            extra = pads-wanted
            return 5*len(extra & protected)+len(extra & reserved)+cost
        _,pads,pos = min(options,key=value)
        if (pads-wanted) & protected:
            continue
        used.add(k)
        yield {i:(open_hand(replace(a,t=at),pos,at+48),),k:()}


def slide_touches(seq):
    """Offer a single stroke for the rail and any TOUCH along its path.

    A turn in a chain is also the tail of the previous segment. Use the
    actual contact edges, including repeated visits to the same sensor.
    A sustained touch still needs its own task.
    """
    from .engine import grade
    from .hands import changes, stroke

    taps = [(i,a.note) for i,a in enumerate(seq)
            if a.kind == TOUCH and not a.arc and a.note.kind == "touch"]
    if not taps:
        return set()
    times = [n.t for _,n in taps]
    covered = set()
    for a in seq:
        if not a.note.paths or a.kind not in (SLIDE, FAN, PALM):
            continue
        lo = bisect_left(times, a.t-150)
        hi = bisect_left(times, a.note.end+151)
        if lo == hi:
            continue
        nearby = taps[lo:hi]
        prev = frozenset()
        for t,down in changes(stroke(a,a.t)):
            for z in down-prev:
                # One edge may only take the first pending note on this pad.
                for i,n in nearby:
                    if i not in covered and z == n.zone and grade(n,t-n.t) == 0:
                        covered.add(i)
                        break
            prev = down
    return covered


def moving_contacts(tracks, kinds):
    """Index each new pad contact by the hand and uninterrupted stroke."""
    from .hands import changes

    edges = {}
    for hand,row in enumerate(tracks):
        i = 0
        while i < len(row):
            if not row[i][3]:
                i += 1
                continue
            j = i+1
            while j < len(row) and row[j][3]:
                j += 1
            part = row[i:j+1]
            if not any(p[3] in kinds for p in part):
                i = j
                continue
            # A stationary palm on a nearby chord cannot take credit for a slide.
            if row[i][3] not in (PALM,TOUCH) or any(dist(row[i][1:3],p[1:3])>.10 for p in part):
                prev = frozenset()
                for t,pads in changes([(1000*u,x,y,k) for u,x,y,k in part]):
                    for z in pads-prev:
                        edges.setdefault((z,round(t,3)),set()).add((hand,i))
                    prev = pads
            i = j
    return edges


def slide_edges(tracks):
    return moving_contacts(tracks, (SLIDE,FAN,PALM,FINGERS)).keys()


def prefer_brushes(chart, seq, plan, schedule):
    """Choose locally, reassign both hands globally, then replay the
    fitted inputs. Neither a lucky skip nor another rail may hide a loss.
    """
    from .gestures import replay, preserves, setbacks

    choices = list(proposals(chart, seq))
    groups = [g for g,_ in choices]
    delayed = {i for g,wait in choices if wait for i in g}
    swept = dict(already_swept(chart, seq, plan))
    groups = [g for g in groups if not swept.keys() & g.keys()]
    groups.extend({i:v} for i,v in swept.items())
    carried = slide_touches(seq)
    groups.extend({i:()} for i in sorted(carried))
    deferred = []
    for pair in touch_pairs(seq):
        if carried.isdisjoint(pair):
            groups.append(pair)
        else:
            deferred.append(pair)
    if not groups:
        return plan
    original = [replay(chart,plan,skip) for skip in (True,False)]
    index = {id(n):i for i,n in enumerate(chart.notes)}
    for _ in range(5):
        updates = {i:parts for g in groups for i,parts in g.items()}
        tasks = [p for i,a in enumerate(seq) for p in updates.get(i,(a,))]
        trial = schedule(sorted(tasks,key=lambda a:a.t))
        played = [replay(chart,trial,skip) for skip in (True,False)]
        lost = [n for old,new in zip(original,played) for n in setbacks(old,new)]
        edges = slide_edges(trial.tracks) if carried.intersection(updates) else set()
        keep = []
        for g in groups:
            notes = [seq[i].note for i in g]
            lo, hi = min(n.t for n in notes)-170, max(n.end for n in notes)+190
            if any(n.t < hi and n.end > lo for n in lost):
                continue
            if any(env.states[index[id(n)]].result != 0 for n in notes for env in played):
                continue
            # A shifted launch, a lifted hand, or a different slide split
            # can remove the edge. Verify the TOUCH's own judged instant.
            if carried.intersection(g) and any(
                    (n.zone,round(n.t+env.states[index[id(n)]].dt,3)) not in edges
                    for n in notes for env in played):
                continue
            # Do not add a grip or a detour for a negligible gain.
            # A modest detour is worth allowing a real hand to clear the
            # touch field. Otherwise require actual effort savings.
            pair = not notes[0].paths
            margin = 1.5 if delayed.intersection(g) else (1. if pair else -.12)
            cost,crowd,close = effort(trial.tracks,lo/1000,hi/1000)
            former,tight,near = effort(plan.tracks,lo/1000,hi/1000)
            if cost >= former+margin or crowd > tight+.025 or close > near+.008:
                continue
            keep.append(g)
        if len(keep) == len(groups):
            if not lost and all(preserves(old,new) for old,new in zip(original,played)):
                return trial
            break
        if deferred:
            # A failed shared entrance must not turn a comfortable
            # two-pad palm back into two individual presses.
            carried.intersection_update(i for g in keep for i in g)
            keep.extend(g for g in deferred if carried.isdisjoint(g))
            deferred = [g for g in deferred if not carried.isdisjoint(g)]
        if not keep:
            break
        groups = keep
    return plan
