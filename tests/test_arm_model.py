"""Regressions for hand timing, the actual judged path and the optional arm audit."""
from math import cos, dist, hypot, pi, sin
from unittest import TestCase, skipUnless
from unittest.mock import patch

from orbit.chart import parse
from orbit.comfort import Contact, side_handoffs
from orbit.engine import Env
from orbit.hand_policy import AIR, AIR_MS, HOLD, PALM, RIM, SLIDE, STEP_MS, SWEEP, TAP, Task
from orbit.hands import inputs, plan_hands
from orbit.motion import (ACCEL, RADIUS, RIM_ACCEL, RIM_SPEED, SPEED, bounded_tracks,
                          finish_strokes, landing_times)
from orbit.palms import footprint
from orbit.player import Session
from orbit.replay import Stream
from orbit.zones import center, input_zone

try:
    import numpy as np
except ImportError:
    np = None
else:
    from arm_model import Body, frames, metrics, motion_peaks, norm, segment_distance, solve


def play(chart_text, limited=True):
    env = Env(parse(chart_text))
    plan = plan_hands(env.chart, env.start, limit_motion=limited)
    Stream(plan.actions).play(env, env.stop)
    return env, plan


CIRCLE = "(150){#0.028}3,2,1,8,7,6,5,4,3,2,1,8,7,6,5,4"


class MotionTests(TestCase):
    def test_setting_changes_cached_motion_only_on_restart(self):
        s = Session()
        command = dict(op="restart", mode="ai", t=0, reuseHands=True)
        self.assertTrue(s.handle(command)["limitMotion"])
        self.assertNotIn("aiHands", s.handle(command))
        before = s.ai_plan
        self.assertFalse(s.handle(dict(command, limitMotion=False))["limitMotion"])
        self.assertIsNot(s.ai_plan, before)
        self.assertNotIn("aiHands", s.handle(command))
        self.assertEqual(s.handle(dict(command, limitMotion=True))["aiHands"], before.tracks)
        with self.assertRaises(ValueError):
            s.handle(dict(command, limitMotion="false"))

    def test_curved_sweep_scores_only_the_rendered_path(self):
        env, plan = play(CIRCLE)
        tracks = [[(t*1000, x, y, k) for t, x, y, k in row] for row in plan.tracks]
        self.assertEqual(list(inputs(tracks)), plan.actions)
        self.assertTrue(env.done and not env.down)
        self.assertEqual(env.counts["CRITICAL"], 16)
        self.assertEqual({k for row in tracks for *_, k in row if k}, {RIM})
        self.assertTrue(all(.90 < hypot(x, y) < 1 for row in tracks for _, x, y, k in row if k))
        self.assertTrue(all(len(pads) <= 1 for _, pads in plan.actions))
        self.assertEqual({z[0] for _, pads in plan.actions for z in pads}, {"A", "D"})
        for row in plan.tracks:
            for a, b in zip(row, row[1:]):
                self.assertGreater(b[0], a[0])
                limit = RIM_SPEED if a[3] == RIM else SPEED
                self.assertLessEqual(dist(a[1:3], b[1:3])*RADIUS/(b[0]-a[0]), limit)

    def test_fast_turn_rotations_and_directions_use_one_landing(self):
        for start in range(8):
            for sign in (-1, 1):
                keys = [str(1+(start+i*sign) % 8) for i in range(12)]
                with self.subTest(start=start, sign=sign):
                    env, plan = play("(190){#0.026315789}"+",".join(keys))
                    self.assertEqual(env.counts["CRITICAL"], len(keys))
                    landings = [b[3] for row in plan.tracks for a,b in zip(row, row[1:])
                                if not a[3] and b[3]]
                    self.assertEqual(landings, [RIM])
                    self.assertTrue(all(z[0] in "AD" for _, pads in plan.actions for z in pads))

    def test_slow_turn_and_sustained_exit_keep_the_finger(self):
        for text, kinds in ((CIRCLE.replace("0.028", "0.034"), {RIM}),
                            ("(150){#0.028}1,2,3,4,5h[.8]", {RIM, SWEEP})):
            env, plan = play(text)
            self.assertEqual(env.counts["MISS"], 0)
            self.assertEqual({k for row in plan.tracks for *_, k in row if k}, kinds)

    def test_downward_sweeps_use_one_fingertip_per_side(self):
        for keys in ("1,28,37,46,5", "8,71,62,53,4"):
            env, plan = play("(150){#0.025}"+keys)
            self.assertEqual(env.counts["CRITICAL"], 8)
            for row in plan.tracks:
                self.assertEqual({k for *_, k in row if k}, {RIM})
                self.assertTrue(all(.90 < hypot(x, y) < 1 for _, x, y, k in row if k))
            self.assertTrue(all(len(pads) <= 2 for _, pads in plan.actions))
            self.assertEqual({z for _, pads in plan.actions for z in pads if z[0] != "D"},
                             {"A"+str(i) for i in range(1, 9)})

    def test_staggered_sweeps_have_separate_button_and_screen_edges(self):
        env, plan = play("(150){#0.042}4,5,46,57,68,7,8,1,2")
        self.assertEqual(env.counts["CRITICAL"], 12)
        self.assertEqual({z[0] for _, pads in plan.actions for z in pads}, {"A", "D", "K"})
        runs = [[hypot(x, y) for _, x, y, k in row if k == RIM] for row in plan.tracks]
        self.assertTrue(any(min(run) > 1 for run in runs))
        self.assertTrue(any(min(run) > .85 and max(run) < 1 for run in runs))

    def test_turn_can_still_outrun_the_hand(self):
        env, plan = play("(150){#0.016}"+",".join("12345678"*4))
        self.assertGreater(env.counts["MISS"], 0)
        self.assertEqual(len(env.results), 32)
        self.assertFalse(plan.actions[-1][1])

    def test_button_anchor_and_screen_spin_work_around_the_whole_panel(self):
        for start in range(8):
            for sign in (-1, 1):
                def lane(i):
                    return str(1+(start+sign*i) % 8)
                keys = [lane(i)+lane(i+4) for i in range(4)]
                keys.append(lane(0)+"h[.536]/"+lane(4))
                keys.extend(lane(i) if i % 8 else "" for i in range(5, 20))
                with self.subTest(start=start, sign=sign):
                    env, plan = play("(150){#0.028}"+",".join(keys))
                    self.assertEqual(env.counts["MISS"], 0)
                    down = [pads for t,pads in plan.actions if 130 <= t <= 600]
                    self.assertTrue(down and all("K"+lane(0) in pads for pads in down))
                    self.assertTrue(any("A"+lane(0) in pads for pads in down))
                    self.assertTrue(all(not z.startswith("K") or z == "K"+lane(0)
                                        for pads in down for z in pads))

    def test_short_swipe_finishes_through_the_last_key(self):
        env, plan = play("(150){#0.02381}2,3,4,,,,,,1,8,7,,,,,,2,3,4")
        self.assertEqual(env.counts["MISS"], 0)
        self.assertEqual({k for row in plan.tracks for *_, k in row if k}, {RIM})

    def test_rocking_finger_makes_new_edges_while_the_other_stays_down(self):
        text = "(150){#0.175}B3h[2.1]/5h[2.1],," + ",".join(["B4"]*10)
        env, plan = play(text)
        down = set()
        presses = 0
        for t, pads in plan.actions:
            if 100 < t < 2000:
                self.assertTrue({"B3", "K5"} <= set(pads))
            presses += "B4" in pads and "B4" not in down
            down = pads
        self.assertEqual(presses, 10)
        self.assertEqual(env.counts["MISS"], 0)

    def test_touch_stroke_lands_on_both_edges(self):
        env, plan = play("(150){#0.027778}1,E2,B2,B3,E4,,7,E7,B6,B5,E5,,8")
        self.assertEqual(env.counts["CRITICAL"], 11)
        self.assertFalse(any(k == PALM for row in plan.tracks for *_, k in row))
        self.assertTrue({"E2", "E4", "E7", "E5"} <= set().union(*(z for _,z in plan.actions)))

    def test_chord_only_settles_longer_if_the_hand_fell_short(self):
        pos = (0., -.24)
        pads = footprint(*pos)
        c = Contact(0, Task(0., 48., pos, pos, PALM), [(0., *pos, PALM), (48., *pos, AIR)])
        self.assertFalse(finish_strokes([c], lambda i: pads))
        self.assertEqual(c.task.end, 48.)
        self.assertTrue(finish_strokes([c], lambda i: pads-{"B2"}))
        self.assertEqual(c.points[-1], (60., *pos, AIR))

    def test_budget_counts_actual_releases_and_flight(self):
        def key(t, n, duration=20):
            p = center(n)
            a = Task(t, t+duration, p, p, TAP)
            return Contact(0, a, [(t, *p, TAP), (t+duration, *p, AIR)])
        row = [key(i*40, "A1" if i%2 == 0 else "K1") for i in range(6)]
        row.extend([key(255, "K5", 220), key(480, "K7")])
        times = landing_times(row)
        for i in range(4):
            self.assertGreaterEqual(times[i+4]-times[i], 8*STEP_MS-1e-6)
        for i, c in enumerate(row[:-1]):
            self.assertGreaterEqual(times[i+1]-times[i], 60-1e-6)
            if i < 5:
                self.assertGreaterEqual(times[i+1]-times[i], 2*STEP_MS-1e-6)
            gap = times[i+1]-times[i]-(c.task.end-c.task.t)
            self.assertGreaterEqual(gap, max(15, AIR_MS*dist(c.task.b, row[i+1].task.a))-1e-6)

    def test_top_speed_alternation_still_uses_both_hands(self):
        env, plan = play("(280){16}"+",".join(["1"]*28))
        self.assertEqual(env.counts["CRITICAL"], 28)
        for row in plan.tracks:
            land = [q[0] for p, q in zip(row, row[1:]) if not p[3] and q[3]]
            self.assertEqual(len(land), 14)
            self.assertTrue(all((b-a)*1000 >= 2*STEP_MS-.001 for a,b in zip(land, land[1:])))

    def test_outer_hold_relay_keeps_the_same_button_down(self):
        text = "(120){4}7h[2.3],,5h[2.6],,,,4h[1.7]"
        raw, original = play(text, False)
        env, plan = play(text)
        self.assertEqual(raw.results, env.results)
        self.assertEqual(plan.actions, original.actions)
        for row in plan.tracks:
            self.assertTrue(any(k == HOLD and input_zone(x,y) == "K5" for _,x,y,k in row))
        self.assertTrue(all("K5" in down for t, down in plan.actions if 1000 <= t < 3575))

    def test_relay_reserves_more_time_for_the_longer_flight(self):
        text = "(120){4}8h[1.725]/1h[3.5],,,,3h[2.2]"
        env, plan = play(text)
        self.assertEqual(env.counts["CRITICAL"], 3)
        spans = []
        for row in plan.tracks:
            key = [t for t,x,y,k in row if k == HOLD and input_zone(x,y) == "K1"]
            self.assertTrue(key)
            spans.append((key[0], key[-1]))
        self.assertGreater(min(b for _,b in spans)-max(a for a,_ in spans), .05)

    def test_staggered_rails_exchange_only_at_a_shared_location(self):
        def rail(h, t, sign, y):
            pts = [(t, sign, y, SLIDE), (500., 0., y, SLIDE),
                   (900., -sign, y, SLIDE), (930.+h*50, -sign, y, AIR)]
            return Contact(h, Task(t, pts[-1][0], (sign,y), (-sign,y), SLIDE), pts)
        for y, swap in [(0., True), (.6, False)]:
            a, b = rail(0, 0., -1., 0.), rail(1, 100., 1., y)
            side_handoffs([[a], [b]])
            self.assertEqual((a.task.b[0] < 0), swap)
            self.assertEqual(a.task.end, 980 if swap else 930)
            self.assertEqual(b.task.end, 930 if swap else 980)
            for c in (a,b):
                self.assertTrue(all(p[0]<q[0] for p,q in zip(c.points,c.points[1:])))
                self.assertTrue(all(p[3] == SLIDE for p in c.points[:-1]))
                self.assertEqual(c.points[-1][3], AIR)


@skipUnless(np is not None, "optional arm audit requires NumPy")
class ArmTests(TestCase):
    def test_fast_turn_clears_a_finger_held_on_the_button(self):
        text = "(150){#0.028}15,26,37,48,1h[.536]/5,6,7,8,,2,3,4,5,6,7,8,,2,3,4,5,6,7,8"
        env, plan = play(text)
        self.assertEqual(env.counts["MISS"], 0)
        hold = next(r for r in env.results if env.chart.notes[r["id"]].kind == "hold")
        self.assertEqual(hold["coverage"], 1.)
        f = frames(plan.tracks, hz=240)
        self.assertEqual(env.counts["CRITICAL"], 27)
        self.assertTrue(any(set(pads) == {"K1", "A1"} for _, pads in plan.actions))
        self.assertEqual([motion_peaks(row)["rim_strokes"] for row in plan.tracks], [1, 1])
        both = f["both"] & (f["time"] > .13) & (f["time"] < .60)
        self.assertTrue(both.any())
        self.assertGreater(min(norm(f["tips"][0]-f["tips"][1])[both]), .04)

    def test_link_lengths_and_mirror_symmetry(self):
        body = Body()
        tips = np.array([[.14, -.16, .0], [-.24, .08, .02], [.20, .20, .055]])
        for swivel in (-25., 0., 25.):
            right = solve(tips, 1, body, swivel)
            left = solve(tips*[-1,1,1], -1, body, swivel)
            points = right["points"]
            self.assertTrue(right["valid"].all())
            for a,b in zip(points, left["points"]):
                np.testing.assert_allclose(a*[-1,1,1], b, atol=1e-10)
            for a,b,length in zip(points, points[1:], (body.upper,body.fore,body.hand)):
                np.testing.assert_allclose(norm(a-b), length, atol=1e-10)
            np.testing.assert_allclose(points[-1], tips, atol=1e-10)
        extended = solve(np.array([[.90, .20, .0]]), -1, body)
        self.assertFalse(extended["valid"][0])
        self.assertFalse(extended["ok"][0])
        with self.assertRaises(ValueError):
            Body(depth=-.1)

    def test_capsules_use_finite_segments_in_three_dimensions(self):
        a = np.zeros((4,3))
        b = np.array([[2.,0,0]]*3+[[0.,0,0]])
        c = np.array([[1.,-2,0], [1.,-2,.3], [3.,0,0], [0.,3,4]])
        d = np.array([[1.,2,0], [1.,2,.3], [4.,0,0], [0.,3,4]])
        for p,q,r,s in ((a,b,c,d),(d,c,b,a)):
            np.testing.assert_allclose(segment_distance(p,q,r,s), [0.,.3,1.,5.])

    def test_limited_acceleration_at_both_sample_rates(self):
        _, raw = play(CIRCLE, False)
        _, plan = play(CIRCLE)
        for hz in (120,240):
            def check(p):
                return metrics(p.tracks, frames(p.tracks, hz=hz), hz=hz)
            self.assertGreater(check(raw)["a"], ACCEL)
            data = check(plan)
            self.assertGreater(data["a"], ACCEL)
            self.assertLessEqual(data["a"], RIM_ACCEL)
            self.assertEqual(data["a_over_s"], 0)
            self.assertEqual(data["v_over_s"], 0)
            self.assertEqual(data["unreachable_s"], 0)
            self.assertEqual(data["pose_warn_s"], 0)

    def test_ordinary_hits_and_flights_keep_the_original_limits(self):
        _, plan = play("(150){8}1,5,2,6,3,7,4,8")
        for row in plan.tracks:
            peaks = motion_peaks(row)
            self.assertEqual(peaks["rim_strokes"], 0)
            self.assertLessEqual(peaks["peak_v"], SPEED)
            self.assertLessEqual(peaks["peak_a"], ACCEL)

    def test_approach_does_not_borrow_speed_from_a_sweep(self):
        # Landing between 5 ms samples can otherwise accelerate the last air chord.
        turn = [(10.5+i*6.25, .985*cos(i*pi/16), .985*sin(i*pi/16), RIM)
                for i in range(17)]
        moving = [(-120., .8, -1., AIR)] + turn + [(122.5, -.985, 0., AIR),
                                                    (300., -.985, 0., AIR)]
        idle = [(-120., -.8, -.2, AIR), (300., -.8, -.2, AIR)]
        track = bounded_tracks([moving, idle])[0]
        peaks = motion_peaks([(t/1000, x, y, k) for t, x, y, k in track])
        self.assertGreater(peaks["peak_v"], SPEED)
        self.assertLessEqual(peaks["ordinary_v"], SPEED)
        self.assertEqual(peaks["bad"], 0)

    def test_two_rails_reduce_physical_conflicts(self):
        text = "(180){4}7p6[1:3]/2q3[1:3]"
        # The compact grip also works with the motion fitter off. Isolate
        # the old geometry to retain a genuine collision as a control.
        with patch("orbit.rail_brushes.prefer_brushes",lambda c,s,p,f:p):
            raw, old = play(text, False)
        env, new = play(text)
        self.assertEqual(env.counts, raw.counts)
        self.assertTrue(frames(old.tracks)["stuck"].any())
        f = frames(new.tracks)
        self.assertFalse(f["cross"].any())
        self.assertFalse(f["stuck"].any())
        self.assertFalse((f["close"] & ~f["both"]).any())

    def test_short_clips_retain_their_frame_clock(self):
        row = [(0., 0., .2, AIR), (.005, .1, .2, AIR)]
        f = frames([row,row])
        self.assertEqual(len(f["time"]), 2)
        for p in f["poses"]:
            for name in ("v","a","omega","wrist_v","wrist_a"):
                self.assertEqual(len(p[name]), 2)
        with self.assertRaises(ValueError):
            frames([row,row], hz=100)

    def test_short_arms_cannot_reach_the_opposite_button_from_far_away(self):
        body = Body(depth=.50, width=.35, upper=.29, fore=.23, hand=.14)
        left = [(0., .96, .4, AIR), (.1, .96, .4, HOLD), (.35, .96, .4, AIR)]
        right = [(0., .5, .1, AIR), (.4, .5, .1, AIR)]
        tracks = [left, right]
        f = frames(tracks, body)
        self.assertEqual(metrics(tracks, f, body)["unreachable_down_s"], .25)
        self.assertEqual(metrics(tracks, frames(tracks))["unreachable_down_s"], 0)
