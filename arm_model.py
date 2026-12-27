"""Offline 3-D kinematic sensitivity check for MAIVERSE hand plans.

NumPy is only used for the audit. Units are metres, seconds and degrees;
x points right, y down, z from the panel to the player. All frames follow
the actual two input tracks, including the air between contacts.
"""
from dataclasses import dataclass
from math import cos, radians, sin, sqrt

import numpy as np

from orbit.hand_policy import RIM
from orbit.motion import RADIUS, SPEED, ACCEL, RIM_SPEED, RIM_ACCEL, KNOT


@dataclass(frozen=True)
class Body:
    radius: float = RADIUS
    width: float = .365
    height: float = .10
    depth: float = .35
    upper: float = .32
    fore: float = .25
    hand: float = .16
    bend: float = 18.
    hover: float = .055
    elbow_limit: float = 150.
    elevation_limit: float = 165.

    def __post_init__(self):
        if not all(0 < x < 2 for x in (self.radius, self.width, self.depth,
                                       self.upper, self.fore, self.hand)):
            raise ValueError("身体和面板尺寸应为正数，单位为米")
        if not (0 <= self.hover < self.depth and 0 <= self.bend < 90
                and -1 < self.height < 1 and 0 < self.elbow_limit < 180
                and 0 < self.elevation_limit <= 180):
            raise ValueError("请检查站位、抬手距离和关节角度")

    @property
    def length(self):
        return self.upper+self.fore+self.hand

    def shoulder(self, side):
        return np.array([side*self.width/2, -self.height, self.depth])


def dot(a, b):
    return np.einsum('...i,...i->...', a, b)


def norm(a):
    return np.sqrt(dot(a, a))


def unit(a):
    return a / np.maximum(1e-12, norm(a))[..., None]


def angle(x):
    return np.degrees(np.arccos(np.clip(x, -1, 1)))


def sample(row, time, body):
    """Interpolate the XY polyline. Only the hover depth is estimated."""
    t, x, y, k = np.asarray(row).T
    if np.any(np.diff(t) <= 0):
        raise ValueError("轨迹时间必须严格递增")
    idx = np.maximum(0, np.searchsorted(t, time, side='right')-1)
    kind = k[idx].astype(int)
    down = kind != 0
    # Interpolate a bounded lift for the whole flight, not for each knot.
    land = t[(k != 0) & np.r_[True, k[:-1] == 0]]
    lift = t[(k == 0) & np.r_[False, k[:-1] != 0]]
    prev = np.r_[-np.inf, lift][np.searchsorted(lift, time, side='right')]
    nxt = np.r_[land, np.inf][np.searchsorted(land, time, side='right')]
    d = np.maximum(0, np.minimum(time-prev, nxt-time))
    # Short gaps leave too little time to lift the hand fully.
    duration = np.minimum(nxt-prev, .24)
    top = np.minimum(1., duration/.24)**2
    u = np.minimum(1., d / np.maximum(1.e-9, duration/2))
    z = np.where(down, 0., body.hover*top*(u*u*(3-2*u)))
    return np.column_stack((np.interp(time, t, x)*body.radius,
                            np.interp(time, t, y)*body.radius, z)), kind


def solve(tips, side, body, swivel=0.):
    """Analytic shoulder, elbow, wrist and contact chain with a fixed elbow pole.

    The distal triangle uses a small wrist bend which can straighten at full
    extension. Invalid frames stay flagged, even though a nearest pose is
    returned for inspection. No mirror-flipping the elbow between samples.
    """
    s = np.broadcast_to(body.shoulder(side), tips.shape)
    reach = norm(tips-s)
    line = unit(tips-s)
    pole = np.array([side*.58, 1., 0.])
    down = unit(pole-line*dot(pole, line)[:, None])
    # A mirrored outward direction for arm swivel changes.
    v = down*cos(radians(swivel))+side*np.cross(line, down)*sin(radians(swivel))
    upper, fore, hand = body.upper, body.fore, body.hand
    rest = sqrt(fore**2+hand**2+2*fore*hand*cos(radians(body.bend)))
    distal = np.clip(reach-upper, rest, fore+hand)
    valid = (reach <= body.length+1.e-9) & (reach >= abs(upper-distal)-1.e-9)
    r = np.clip(reach, np.maximum(1.e-8, abs(upper-distal)), upper+distal)
    projection = (r**2+upper**2-distal**2)/(2*r)
    high = np.sqrt(np.maximum(0, upper**2-projection**2))
    elbow = s + projection[:, None]*line + high[:, None]*v
    end = s + line*r[:, None]
    axis = unit(end-elbow)
    along = (fore**2+distal**2-hand**2)/(2*distal)
    offset = np.sqrt(np.maximum(0, fore**2-along**2))
    # Keep the wrist behind the contacting fingers in the arm plane.
    outward = unit((projection-r)[:, None]*v-high[:, None]*line)
    wrist = elbow + along[:, None]*axis + offset[:, None]*outward
    flexion = angle(dot(elbow-s, wrist-elbow)/(upper*fore))
    elevation = angle((elbow[:, 1]-s[:, 1])/upper)
    pose_ok = (valid & (flexion <= body.elbow_limit) & (elevation <= body.elevation_limit)
               & (elbow[:, 2] >= .035) & (wrist[:, 2] >= .018))
    return dict(points=(s, elbow, wrist, end), reach=reach, valid=valid, ok=pose_ok,
                flex=flexion, elevation=elevation)


def segment_distance(a, b, c, d):
    """Exact finite segment distance, including parallel and zero-length cases."""
    u, v, w = b-a, d-c, a-c
    aa, bb, cc = dot(u, u), dot(u, v), dot(v, v)
    dd, ee = dot(u, w), dot(v, w)
    det = aa*cc-bb*bb
    # Minimize over the four edges of the parameter square and its interior.
    def point2(p, axis, length):
        residual = p-axis*np.clip(dot(p, axis)/np.maximum(length, 1.e-15), 0., 1.)[:, None]
        return dot(residual, residual)
    best = np.minimum.reduce([point2(w, v, cc), point2(w+u, v, cc),
                              point2(-w, u, aa), point2(v-w, u, aa)])
    div = np.maximum(det, 1.e-15)
    p, q = (bb*ee-cc*dd)/div, (aa*ee-bb*dd)/div
    inside = (det > 1.e-15) & (p >= 0) & (p <= 1) & (q >= 0) & (q <= 1)
    diff = w+u*p[:, None]-v*q[:, None]
    return np.sqrt(np.where(inside, np.minimum(best, dot(diff, diff)), best))


def clearance(left, right):
    """Signed clearance for upper/forearm capsules, separately for the hands."""
    radii = (.040, .032, .019)
    arms, hands = [np.full(len(left[0]), np.inf) for _ in range(2)]
    for i, (a, b) in enumerate(zip(left, left[1:])):
        for j, (c, d) in enumerate(zip(right, right[1:])):
            width = radii[i]+radii[j]
            # Exact distance only where the bounding boxes may intersect.
            use = ((np.maximum(a, b)+width >= np.minimum(c, d))
                   & (np.maximum(c, d)+width >= np.minimum(a, b))).all(axis=1)
            if not use.any():
                continue
            gap = segment_distance(a[use], b[use], c[use], d[use])-width
            result = hands if i == 2 or j == 2 else arms
            result[use] = np.minimum(result[use], gap)
    return arms, hands


def interference(poses, tips, body):
    """Check alternative postures only for frames with a neutral-pose conflict.

    A frame cleared by a different pose is not proof of a continuous escape.
    No alternative solution is spliced into the reported neutral motion.
    """
    arms, hands = clearance(*(p["points"] for p in poses))
    valid = poses[0]['valid'] & poses[1]['valid']
    conflict = valid & ((arms < 0) | (hands < 0))
    blocked = conflict.copy()
    if conflict.any():
        choices = [[solve(pt[conflict], side, body, swivel)
                    for swivel in (0., -25., 25.)] for pt, side in zip(tips, (-1, 1))]
        stuck = np.ones(int(conflict.sum()), dtype=bool)
        for i, a in enumerate(choices[0]):
            for j, b in enumerate(choices[1]):
                if (i == j == 0) or not stuck.any():
                    continue
                gap, hand = clearance(a['points'], b['points'])
                stuck &= ~((gap >= 0) & (hand >= 0) & a['ok'] & b['ok'])
        blocked[conflict] = stuck
    return (arms < 0) & valid, (hands < 0) & valid, blocked


def derivatives(p, hz, lag):
    """25 ms chord speed, acceleration with 25 ms on either side, same frame clock."""
    v = norm(p[lag:]-p[:-lag])*hz/lag
    a = norm(p[2*lag:]-2*p[lag:-lag]+p[:-2*lag])*(hz/lag)**2
    return np.pad(v, (lag//2, lag-lag//2))[:len(p)], np.pad(a, (lag, lag))[:len(p)]


def frames(tracks, body=Body(), hz=120):
    if hz < 120 or hz % 40:
        raise ValueError("采样率需为 40 的倍数且至少 120 Hz")
    first = int(np.floor(min(r[0][0] for r in tracks)*hz))
    time = np.arange(first, int(np.ceil(max(r[-1][0] for r in tracks)*hz))+1)/hz
    tips, kinds = zip(*(sample(row, time, body) for row in tracks))
    poses = [solve(pt, side, body) for pt, side in zip(tips, (-1, 1))]
    arms, hands, stuck = interference(poses, tips, body)
    lag = hz//40
    for p, tip in zip(poses, tips):
        p['v'], p['a'] = derivatives(tip[:, :2], hz, lag)
        p['wrist_v'], p['wrist_a'] = derivatives(p['points'][2], hz, lag)
        p['omega'] = np.pad(abs(p['flex'][lag:]-p['flex'][:-lag])*hz/lag, (lag, 0))[:len(time)]
    down = (kinds[0] != 0) & (kinds[1] != 0)
    return dict(time=time, tips=tips, kinds=kinds, poses=poses,
                cross=down & (tips[0][:, 0] > tips[1][:, 0]),
                close=down & (norm(tips[1]-tips[0]) < .018),
                arms=arms, hands=hands, stuck=stuck, both=down)


def longest(mask):
    """First tick and duration in ticks of the longest contiguous episode."""
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    if not len(edges):
        return 0, 0
    lengths = edges[1::2]-edges[::2]
    index = lengths.argmax()
    return int(edges[index*2]), int(lengths[index])


def rim_intervals(row):
    """Contact intervals on this hand only, in seconds."""
    t, _, _, k = np.asarray(row).T
    down = k == RIM
    return t[down & np.r_[True, ~down[:-1]]], t[~down & np.r_[False, down[:-1]]]


def rim_samples(intervals, times, pad):
    """Does the measurement window touch a frame-guided stroke?"""
    start, stop = intervals
    return np.searchsorted(start, times+pad, 'right') > np.searchsorted(stop, times-pad, 'left')


def motion_peaks(row):
    """Check every chord and the extrema of the 25 ms second difference."""
    t, x, y, k = np.asarray(row).T
    dt = np.diff(t)
    if np.any(dt <= 0):
        raise ValueError("手部轨迹时间必须严格递增")
    v = np.hypot(np.diff(x), np.diff(y))*RADIUS/dt
    guided = k[:-1] == RIM
    u = .025
    # A quadratic bend spans half a control period on either side.
    pad = u + KNOT/2000
    starts, stops = rim_intervals(row)
    boundaries = np.r_[starts-pad, stops+pad]
    q = np.sort(np.concatenate((t-u, t, t+u, boundaries-1e-9, boundaries+1e-9)))
    a = np.hypot(*(np.interp(q-u, t, p)-2*np.interp(q, t, p)+np.interp(q+u, t, p)
                   for p in (x, y)))*RADIUS/u**2
    turning = rim_samples((starts, stops), q, pad)
    bad = (int(np.sum(v > np.where(guided, RIM_SPEED, SPEED)+1e-6)) +
           int(np.sum(a > np.where(turning, RIM_ACCEL, ACCEL)+1e-6)))
    return dict(peak_v=float(v.max(initial=0)), peak_a=float(a.max(initial=0)),
                ordinary_v=float(v[~guided].max(initial=0)), ordinary_a=float(a[~turning].max(initial=0)),
                rim_strokes=len(starts), bad=bad)


def metrics(tracks, f, body=Body(), hz=120):
    time, poses = f["time"], f["poses"]
    result = {}
    for key in ("reach", "flex", "elevation", "v", "a", "wrist_v", "wrist_a", "omega"):
        h, i = np.unravel_index(np.argmax([p[key] for p in poses]), (2, len(time)))
        result[key] = round(float(poses[h][key][i]), 5)
        result[key+"_at"] = round(float(time[i]), 5)
        result[key+"_side"] = "LR"[h]
    result['flex_min'] = round(min(float(p['flex'].min()) for p in poses), 3)
    result['unreachable_s'] = round(float((~poses[0]['valid'] | ~poses[1]['valid']).sum()/hz), 4)
    out_down = ((~poses[0]['valid'] & (f['kinds'][0] != 0))
                | (~poses[1]['valid'] & (f['kinds'][1] != 0)))
    result['unreachable_down_s'] = round(float(out_down.sum()/hz), 4)
    result['pose_warn_s'] = round(float((~poses[0]['ok'] | ~poses[1]['ok']).sum()/hz), 4)
    for key in ("both", "cross", "close", "arms", "hands", "stuck"):
        i, n = longest(f[key])
        result[key+"_s"] = round(int(f[key].sum())/hz, 4)
        result[key+"_long"] = round(n/hz, 4)
        result[key+"_at"] = round(float(time[i]), 5) if n else None
    result['stuck_down_s'] = round(int((f['stuck'] & f['both']).sum())/hz, 4)
    air = (f['kinds'][0] == 0) & (f['kinds'][1] == 0)
    result['stuck_air_s'] = round(int((f['stuck'] & air).sum())/hz, 4)
    intervals = [rim_intervals(row) for row in tracks]
    for name, limit, rim_limit, pad in (('v', SPEED, RIM_SPEED, (hz//40+1)//2/hz),
                                        ('a', ACCEL, RIM_ACCEL, .025+KNOT/2000)):
        over = np.zeros(len(time), dtype=bool)
        for pose, windows in zip(poses, intervals):
            over |= pose[name] > np.where(rim_samples(windows, time, pad), rim_limit, limit)
        result[name+'_over_s'] = round(int(over.sum())/hz, 4)
    result.update(peak_speed=0., peak1=0, peak5=0, min_gap_ms=None)
    for h, row in enumerate(tracks):
        row = np.asarray(row)
        t, k = row[:, 0], row[:, 3]
        v = norm(np.diff(row[:, 1:3], axis=0))*body.radius/np.diff(t)
        if len(v) and v.max() > result["peak_speed"]:
            result.update(peak_speed=round(float(v.max()), 5),
                          peak_speed_at=round(float(t[v.argmax()]), 5), peak_speed_side="LR"[h])
        hits = t[1:][(k[:-1] == 0) & (k[1:] != 0)]
        if len(hits) > 1:
            result['min_gap_ms'] = round(min(result['min_gap_ms'] or np.inf, float(np.min(np.diff(hits))*1000)), 4)
        for span in (1, 5):
            counts = np.searchsorted(hits, hits+span-1.e-8)-np.arange(len(hits))
            if len(counts):
                result['peak'+str(span)] = max(result['peak'+str(span)], int(counts.max()))
    return result
