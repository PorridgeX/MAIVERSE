"""Try continuous TOUCH strokes and wider grips on the chosen slide path."""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
from math import dist

from .gestures import preserves, replay, setbacks
from .hand_policy import FINGERS, PALM, SLIDE, TOUCH, Task
from .rail_brushes import effort, moving_contacts


@dataclass(frozen=True)
class Stroke:
    anchor: int
    task: Task
    touches: tuple

    def change(self):
        return {**dict.fromkeys(self.touches), self.anchor: self.task}


def wider_slides(seq, times):
    """Keep the chosen wrist path. Prefer the smallest spread that takes
    the most nearby TOUCHes. Never widen a finger onto a physical key.
    """
    from .hands import reached, stroke, touch_times

    for i,a in enumerate(seq):
        if a.kind != SLIDE or not a.note.paths:
            continue
        near = [j for j in range(bisect_left(times, a.t-120), bisect_right(times, a.end+120))
                if seq[j].note.kind == "touch" and seq[j].kind in (TOUCH,PALM)
                and not seq[j].arc]
        if not near:
            continue
        points = stroke(a,a.t)
        narrow = best = reached(points,seq,near)
        if len(narrow) == len(near):
            continue
        choice = None
        for kind in (FINGERS,PALM):
            wide = [(t,x,y,kind if k else 0) for t,x,y,k in points]
            hits = touch_times(wide,seq,near)
            extra = [t-a.t for j,t in hits.items() if j not in narrow]
            if not extra:
                continue
            # Follow the original centreline before and after the extra
            # pads. In particular, do not reach the star's exit early.
            window = (max(0.,min(extra)-55),max(extra)+60)
            arc = tuple(p[:3] for p in wide[:-1])
            task = replace(a,kind=kind,arc=arc,end=wide[-1][0],grip_window=window)
            hit = reached(stroke(task,a.t),seq,near)
            if not hit > best:
                continue
            choice = Stroke(i,task,tuple(sorted(hit)))
            best = hit
            if len(hit) == len(near):
                break
        if choice:
            yield choice


def touch_lines(seq):
    """Roll through a short, flowing line. Keep repeated pads, chords,
    sustained touches and changes of direction as independent gestures.
    """
    i = 0
    while i < len(seq):
        a = seq[i]
        if a.kind != TOUCH or a.arc or (i and a.t-seq[i-1].t < 1):
            i += 1
            continue
        j = i+1
        pads = {a.note.zone}
        direction = None
        while j < len(seq):
            prev,b = seq[j-1],seq[j]
            gap = b.t-prev.t
            if (b.kind != TOUCH or b.arc or b.note.zone in pads or
                    not 40 <= gap <= 150 or b.t-a.t > 750 or
                    (j+1 < len(seq) and seq[j+1].t-b.t < 1)):
                break
            step = dist(prev.a,b.a)
            if not .1 < step <= min(.78,gap*.014):
                break
            unit = ((b.a[0]-prev.a[0])/step, (b.a[1]-prev.a[1])/step)
            if direction and sum(x*y for x,y in zip(unit,direction)) < .26:
                break
            direction = unit
            pads.add(b.note.zone)
            j += 1
        if j-i < 3:
            i += 1
            continue
        end = seq[j-1]
        arc = tuple((b.t,*b.a) for b in seq[i:j])
        gesture = replace(a,arc=arc,end=end.t+18,b=end.a)
        yield Stroke(i,gesture,tuple(range(i,j)))
        i = j


def candidates(seq):
    if not any(a.note.kind == "touch" for a in seq):
        return []
    times = [a.t for a in seq]
    options = [*wider_slides(seq,times), *touch_lines(seq)]
    selected, used = [], set()
    # Try existing slides before adding a new landing, and never claim a
    # TOUCH twice when several slides cross the same place.
    for opt in sorted(options,key=lambda c:(c.task.kind==TOUCH,-len(c.touches))):
        if used.isdisjoint(opt.touches):
            selected.append(opt)
            used.update(opt.touches)
    return selected


def on_one_stroke(indices,env,edges):
    shared = None
    for i in indices:
        n,s = env.notes[i],env.states[i]
        if s.result != 0 or s.dt is None:
            return False
        hits = edges.get((n.zone,round(n.t+s.dt,3)))
        if not hits:
            # The judge can finish a connected simultaneous group before
            # the fingers actually arrive at its last pad. Require the
            # same stroke to have made a real majority of those contacts.
            group = env.groups.get(i,())
            if len(group) < 3:
                return False
            counts = {}
            for j in group:
                state = env.states[j]
                if state.result != 0 or state.dt is None:
                    continue
                pad = env.notes[j]
                for edge in edges.get((pad.zone,round(pad.t+state.dt,3)),()):
                    counts[edge] = counts.get(edge,0)+1
            hits = {k for k,v in counts.items() if 2*v > len(group)}
        shared = hits if shared is None else shared & hits
        if not shared:
            return False
    return True


def guarded_notes(old, new):
    """A saved landing may not worsen a grade, hold or early slide exit."""
    yield from setbacks(old,new)
    for n,s,t in zip(old.notes,old.states,new.states):
        if t.result > s.result or ("hold" in n.kind and t.lost > s.lost+1):
            yield n
        if (n.paths and s.dt is not None and t.dt is not None
                and t.dt < min(s.dt-12,-30)):
            yield n


def remove_doubles(chart, plan, rows, start):
    """A new assignment may be worse than the current one. Keep both hands'
    jobs and remove only a redundant single landing from the fitted plan.
    """
    from .hands import fit_rows, visible_plan
    from .rail_brushes import slide_edges

    singles = [c for row in rows for c in row if c.task.kind == TOUCH and
               len(c.points)==2 and c.task.note.kind == "touch" and not c.task.arc]
    if not singles:
        return plan
    times = sorted(c.task.note.t for c in singles)
    if not any(bisect_left(times,c.task.t-150) < bisect_right(times,c.task.end+150)
               for row in rows for c in row if c.task.note.paths):
        return plan
    edges = slide_edges(plan.tracks)
    if not edges:
        return plan
    index = {id(n):i for i,n in enumerate(chart.notes)}
    def carried(env, i, contacts):
        n,s = env.notes[i],env.states[i]
        return s.result == 0 and (n.zone,round(n.t+s.dt,3)) in contacts

    old = replay(chart,plan)
    spare = {c:index[id(c.task.note)] for c in singles
             if carried(old,index[id(c.task.note)],edges)}
    if not spare:
        return plan
    # Refit the actual approaches so the idle hand doesn't fly to the
    # redundant tap in midair. Preserve the rest of both assignments.
    trial = visible_plan(fit_rows([[c for c in row if c not in spare] for row in rows],start),
                         plan.skipped)
    contacts = slide_edges(trial.tracks)
    for skip in (True,False):
        before = old if skip else replay(chart,plan,False)
        after = replay(chart,trial,skip)
        if not preserves(before,after) or any(guarded_notes(before,after)):
            return plan
        if not all(carried(after,i,contacts) for i in spare.values()):
            return plan
    for c in spare:
        t = c.task.note.t / 1000
        old_cost,old_cross,old_close = effort(plan.tracks,t-.25,t+.25)
        cost,cross,close = effort(trial.tracks,t-.25,t+.25)
        if cost>old_cost+.1 or cross>old_cross+.008 or close>old_close+.003:
            return plan
    return trial


def prefer_strokes(chart, seq, plan, schedule):
    """Accept only actual sensor coverage. Recheck both judges after
    fitting, including all other slide timings and adjacent presses.
    """
    options = candidates(seq)
    if not options:
        return plan
    index = {id(n):i for i,n in enumerate(chart.notes)}
    before = [replay(chart,plan,skip) for skip in (True,False)]
    if any(opt.task.kind == TOUCH for opt in options):
        original = moving_contacts(plan.tracks,(TOUCH,PALM))
        options = [o for o in options if o.task.kind != TOUCH or
                   not on_one_stroke([index[id(seq[i].note)] for i in o.touches],before[0],original)]
        if not options:
            return plan
    for _ in range(3):
        changes = {i:a for opt in options for i,a in opt.change().items()}
        trial = schedule([task for i,a in enumerate(seq) if (task:=changes.get(i,a)) is not None])
        after = [replay(chart,trial,skip) for skip in (True,False)]
        lost = []
        for old,new in zip(before,after):
            lost.extend(guarded_notes(old,new))
        strokes = {kind:moving_contacts(trial.tracks,(kind,)) for kind in {o.task.kind for o in options}}
        keep = []
        for opt in options:
            ids = [index[id(seq[i].note)] for i in opt.touches]
            lo,hi = opt.task.t-180,opt.task.end+190
            if any(n.t <= hi and n.end >= lo for n in lost):
                continue
            if not all(on_one_stroke(ids,e,strokes[opt.task.kind]) for e in after):
                continue
            cost,crowd,close = effort(trial.tracks,lo/1000,hi/1000)
            former,tight,near = effort(plan.tracks,lo/1000,hi/1000)
            if cost > former+.8 or crowd > tight+.02 or close > near+.008:
                continue
            keep.append(opt)
        if len(keep) == len(options):
            if not lost and all(preserves(a,b) for a,b in zip(before,after)):
                return trial
            break
        if not keep:
            break
        options = keep
    return plan
