"""Small chart-only network trained on synchronized hand-camera observations.

No source identifiers, performer names, absolute song times, video pixels or
numerical dependencies are needed by the player.
"""
from collections import Counter
from functools import lru_cache
import json
from math import dist, exp, tanh
from pathlib import Path

from .hand_policy import sumprod
from .zones import center

WEIGHTS = Path(__file__).with_name("video_policy.json")
WINDOW = 4
SLOT = 11
MIDDLE = SLOT*WINDOW
DIM = SLOT*(2*WINDOW+1)+12
VERSION = 1


def key_events(chart):
    return [n for n in chart.notes if n.kind in ("tap", "hold")]


def contexts(chart, mirror=False):
    """Index the nine surrounding key events, plus the slide at each head."""
    notes = key_events(chart)
    counts = Counter(n.t for n in notes)
    chords = {}
    for n in notes:
        chords.setdefault(n.t,[]).append(n)
    launches = {(n.t, n.zone):n for n in chart.notes if n.paths}
    rails = sorted((n for n in chart.notes if n.paths),key=lambda n:n.start)
    side = -1 if mirror else 1
    data = []
    for n in notes:
        x,y = center(n.zone)
        s = launches.get((n.t, n.zone))
        u,v = center('A'+s.shapes[-1][-1]) if s else (0.,0.)
        data.append((side*x,y,min((n.end-n.t)/700,1.),float(counts[n.t]>1),
                     float(s is not None),side*u,v))
    times = [n.t for n in notes]
    active = []
    cursor = 0
    for i, n in enumerate(notes):
        x = []
        for j in range(i-WINDOW,i+WINDOW+1):
            if not 0 <= j < len(notes) or abs(times[j]-n.t)>1200:
                x.extend([0.]*SLOT)
                continue
            gap = (abs(times[j]-times[j+(1 if j<i else -1)]) if i!=j else 0.)
            x.extend((*data[j], 1., (times[j]-n.t)/1200, min(gap/300,1.),
                      dist(data[i][:2],data[j][:2])/1.65))
        # Raw geometry only. Include overlapping rails whose heads may
        # have scrolled out of the local key-event window.
        while cursor<len(rails) and rails[cursor].start<=n.t+60:
            active.append(rails[cursor])
            cursor+=1
        active=[s for s in active if s.end>=n.t-20]
        peers=[center(b.zone) for b in chords[n.t] if b is not n]
        if peers:
            u,v=center(n.zone)
            x.extend((side*(u-sum(p[0] for p in peers)/len(peers)),
                      v-sum(p[1] for p in peers)/len(peers)))
        else:
            x.extend((0.,0.))
        for s in active[-2:]:
            u,v=center(s.zone)
            a,b=center('A'+s.shapes[-1][-1])
            x.extend((side*u,v,side*a,b,(n.t-s.start)/max(50.,s.end-s.start)))
        x.extend([0.]*(DIM-len(x)))
        yield n,x


@lru_cache(2)
def read_model(path=WEIGHTS):
    with Path(path).open(encoding="utf-8") as inp:
        model=json.load(inp)
    if (model["version"] != VERSION or model["dim"] != DIM or
            len(model["hidden"])!=len(model["bias"]) or
            len(model["hidden"])!=len(model["output"]) or
            any(len(w)!=DIM for w in model["hidden"])):
        raise ValueError("手元模型维度与当前版本不符")
    return model


def logit(model,x):
    return model["offset"] + sum(
        w*tanh(sumprod(row,x)+b)
        for row,b,w in zip(model["hidden"],model["bias"],model["output"],strict=True))


def predictions(chart,model=None):
    """One probability per original key note. Mirror averaging is equivariant."""
    if model is None:
        model=read_model()
    for (note,x),(_,xm) in zip(contexts(chart),contexts(chart,True),strict=True):
        a=(logit(model,x)-logit(model,xm))*.5
        yield note,1./(1.+exp(-max(-40.,min(40.,a))))
