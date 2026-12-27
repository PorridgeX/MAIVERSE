"""Synthetic patterns, judged from the ordinary two-hand input stream."""
import unittest
from math import dist, hypot

from orbit.chart import parse
from orbit.engine import Env
from orbit.hand_policy import AIR, FAN, HOLD, MAX_SPEED, PALM, ROLL, SLIDE, SWEEP, tasks
from orbit.hands import plan_hands, prepare_slides
from orbit.replay import Stream
from orbit.zones import ring


class MotionTests(unittest.TestCase):
    def run_pattern(self, body, *, critical=True):
        chart = parse(body)
        plan = plan_hands(chart, Env(chart).start)
        self.assertEqual(len(plan.tracks), 2)
        self.assertEqual(plan.skipped, 0)
        for row in plan.tracks:
            for a, b in zip(row, row[1:]):
                self.assertGreater(b[0], a[0])
                self.assertLessEqual(dist(a[1:3], b[1:3]), 1000*MAX_SPEED*(b[0]-a[0])+.0001)
        for skip in (True, False):
            env = Env(chart, skip=skip)
            Stream(plan.actions).play(env, env.stop)
            self.assertTrue(env.done)
            self.assertFalse(env.down)
            self.assertEqual(env.counts["MISS"], 0, (body, skip))
            if critical:
                self.assertEqual(env.counts["CRITICAL"], len(chart.notes), (body, skip))
        return plan, env

    def test_fans_visit_all_three_paths_at_three_speeds(self):
        for key in range(1, 9):
            for span in ("8:1", "4:1", "4:3"):
                with self.subTest(key=key, span=span):
                    plan, env = self.run_pattern(f"(195){key}w{(key+3)%8+1}[{span}]")
                    self.assertEqual(env.states[1].cursors, [4, 4, 4])
                    self.assertTrue(all(any(p[3] == PALM for p in row) for row in plan.tracks))
                    self.assertFalse(any(p[3] == FAN for row in plan.tracks for p in row))
                    for side in (-1, 1):
                        pads = [ring("B", key+side*k) for k in (1, 2)]
                        first, second = [next(t for t, down in plan.actions if z in down) for z in pads]
                        self.assertLess(first, second)

    def test_single_fan_remains_available_when_the_other_hand_is_locked(self):
        plan, env = self.run_pattern("(150)1w5[0.5]/7h[1.6]")
        self.assertEqual(next(s.cursors for s in env.states if s.cursors), [4, 4, 4])
        self.assertEqual(sum(any(p[3] == FAN for p in row) for row in plan.tracks), 1)
        self.assertTrue(any(k == HOLD for row in plan.tracks for _,_,_,k in row))

    def test_only_time_aligned_turns_can_share_a_stroke(self):
        for prefix, same, different in (("(222){4}2<6-4[8:3],", "6V42[4:1]", "6V42[4:2]"),
                                        ("(150){4}1>4[4:1]<7[4:1],", "4<7[4:1]", "4<7[4:2]")):
            for suffix, count in ((same, 1), (different, 2)):
                seq = prepare_slides(tasks(parse(prefix+suffix)))
                self.assertEqual(sum(a.kind == SLIDE for a in seq), count)
            self.run_pattern(prefix+same+",5,6")

    def test_early_arc_preserves_following_key(self):
        self.run_pattern("(220){8}1>4[8:1],,,2,12")

    def test_launch_reuses_only_an_instant_hold(self):
        self.run_pattern("(150){4}1>4[8:1],1h/5")
        self.assertTrue(any(a.kind == HOLD for a in tasks(parse("(150){4}1>4[8:1],1h[4:1]/5"))))

    def test_repeated_chord_has_distinct_button_and_screen_edges(self):
        for first, rest in (("18", "27,36"), ("45", "36,27"), ("27", ",36,,45")):
            plan, _ = self.run_pattern(f"(200){{16}}{first},{first},{rest}")
            for k in first:
                self.assertTrue(any("K"+k in down for _, down in plan.actions))
                self.assertTrue(any("A"+k in down for _, down in plan.actions))

    def test_adjacent_parallel_sweeps_cannot_share_a_held_switch(self):
        for start in range(8):
            for direction in (1, -1):
                keys = [str((start+direction*k) % 8+1) for k in range(4)]
                body = "(185){16}" + ",".join(a+b for a, b in zip(keys, keys[1:]))
                with self.subTest(body=body):
                    plan, _ = self.run_pattern(body)
                    pads = {z for _, down in plan.actions for z in down}
                    for k in keys[1:3]:
                        self.assertTrue({"K"+k, "A"+k} <= pads)

    def test_busy_wrist_can_keep_the_outer_key_held_while_partner_turns(self):
        body = "(200){32}1/5h[1.2],2,3,4," + ",6,7,8,1,2,3,4,"*3 + ",6,7,8,1"
        plan, _ = self.run_pattern(body)
        self.assertEqual(sum(not a[3] and b[3] == SWEEP for row in plan.tracks
                             for a, b in zip(row, row[1:])), 1)
        self.assertTrue(any({"K5", "A5"} <= set(down) for _, down in plan.actions))

    def test_trill_frees_a_hand_for_the_second_rail(self):
        body = "(163){32}1,5,1-4[8:1],5,1-6[8:1],5,1,5,1,5,1,5,1"
        plan, env = self.run_pattern(body, critical=False)
        self.assertTrue(any(k == ROLL for row in plan.tracks for _, _, _, k in row))
        for n, state in zip(env.chart.notes, env.states):
            if n.paths:
                self.assertEqual(state.cursors, [len(n.paths[0])])

    def test_jump_into_two_breaks(self):
        self.run_pattern("(180){16}1,5,1,5,2b/6b,,37")
        self.run_pattern("(184){16}3,6,4,5,2b/7b")

    def test_touch_holds_share_real_palm_placements(self):
        for body in ("(150){4}E8h[1.6],B7h[1.2],B6h[0.8]",
                     "(150){4}E3h[2.0],E4h[1.6],E6h[1.2],E7h[0.8]",
                     "(120){4}E2h[1.125]/E3h[0.75]/B5/E6,,6"):
            plan, _ = self.run_pattern(body)
            self.assertTrue(any(p[3] == PALM for row in plan.tracks for p in row))

    def test_touch_brush_leaves_launch_on_time(self):
        self.run_pattern("(150){4}A6/B6/B2/A2")
        self.run_pattern("(194){4}8<3[0.23],C/B2/8b,8")
        self.run_pattern("(245){4}5-2[8:1]*-8[8:1],C/B3/A3/5b/B7/A7")

    def test_inner_columns_do_not_finish_future_rails(self):
        self.run_pattern("(212){64}4>5[1:2]/5<4[1:2],E5,,B3/B6,C/E3/E7,B2/B7,B1/B8,E1")

    def test_opposed_sensor_sweeps(self):
        self.run_pattern("(220){96}D8/D1,A1,A7,D2,D7,A2,A6,D3,D6,A3,A5,D4,D5,,A4")
        plan, _ = self.run_pattern("(180){32}17/E1/E8,26/E2/E7,35/E3/E6,4/E4/E5")
        for row in plan.tracks:
            self.assertEqual(sum(a[3] == AIR and b[3] == SWEEP for a, b in zip(row, row[1:])), 1)
            self.assertTrue(all(hypot(x, y) < 1 for _, x, y, k in row if k == SWEEP))
