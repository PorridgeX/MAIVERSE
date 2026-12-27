"""The whole-chart pass changes the motion, preserving the physical judge."""
from math import dist
from unittest import TestCase
from unittest.mock import patch

from orbit.chart import parse
from orbit.comfort import crossing_cost
from orbit.engine import Env
from orbit.hand_policy import HOLD, MAX_SPEED, STEP_MS, SWEEP
from orbit.hands import plan_hands
from orbit.replay import Stream
from orbit.zones import input_zone


def contacts(plan):
    return sorted((b[0], h, input_zone(*b[1:3]), b[3])
                  for h, row in enumerate(plan.tracks)
                  for a, b in zip(row, row[1:]) if not a[3] and b[3])


def travel(plan):
    return sum(dist(a[1:3], b[1:3]) for row in plan.tracks for a, b in zip(row, row[1:]))


class ComfortTests(TestCase):
    def compare(self, body, style="auto"):
        chart = parse(body)
        before, after = [plan_hands(chart, Env(chart).start, jack_style=style, lookahead=flag)
                         for flag in (False, True)]
        self.assertEqual(after.skipped, before.skipped)
        self.assertEqual([(t, k) for t, _, _, k in contacts(before)],
                         [(t, k) for t, _, _, k in contacts(after)])
        for skip in (False, True):
            a, b = Env(chart, skip=skip), Env(chart, skip=skip)
            Stream(before.actions).play(a, a.stop)
            Stream(after.actions).play(b, b.stop)
            self.assertTrue(b.done and not b.down)
            self.assertEqual(a.results, b.results)
        return before, after

    def test_fifth_bar_decides_the_first_hand(self):
        # Identical for more than four bars. Only the side of the final
        # keys changes. The center must remain held through all four hits.
        prefix = "(180){4}Ch[7.4]," + "D1,"*16
        for key, anchor in (("7", 1), ("2", 0)):
            with self.subTest(key=key):
                before, after = self.compare(prefix + ",".join([key]*4))
                self.assertEqual(before.actions, after.actions)
                head, *tail = contacts(after)
                self.assertEqual(head, (0., anchor, "C", HOLD))
                self.assertEqual([h for _, h, _, _ in tail], [1-anchor]*20)

    def test_jack_lead_and_layout_consider_the_exit(self):
        prefix = "(180){16}" + "1,"*6 + "{#0.1}"
        runs = []
        for ending in ("4,4,8", "7,7,8"):
            _, after = self.compare(prefix+ending)
            run = contacts(after)[:6]
            self.assertTrue(all(a[1] != b[1] for a,b in zip(run,run[1:])))
            self.assertTrue(all((b[0]-a[0])*1000 >= STEP_MS-.001 for a,b in zip(run,run[1:])))
            runs.append((run[0][1], {z for _,_,z,_ in run}))
        self.assertNotEqual(runs[0][0], runs[1][0])
        self.assertNotEqual(runs[0][1], runs[1][1])
        for style, expected in (("outer", {"K1"}), ("inner", {"A1"}), ("mixed", {"A1","K1"})):
            _, after = self.compare(prefix+"4,4,8", style)
            self.assertEqual({z for _,_,z,_ in contacts(after)[:6]}, expected)

    def play_keys(self, pattern, ms=91, style="auto"):
        chart = parse(f"(180){{#{ms/1000}}}"+pattern)
        env = Env(chart, skip=False)
        plan = plan_hands(chart, env.start, jack_style=style, limit_motion=True)
        Stream(plan.actions).play(env, env.stop)
        self.assertTrue(env.done and not env.down)
        self.assertEqual(env.counts["CRITICAL"], len(chart.notes), pattern)
        for row in plan.tracks:
            starts = [b[0] for a,b in zip(row,row[1:]) if not a[3] and b[3]]
            self.assertTrue(all((b-a)*1000 >= 8*STEP_MS-.001 for a,b in zip(starts,starts[4:])))
        return contacts(plan)

    def test_stationary_bursts_include_holds_and_chord_edges(self):
        for key in range(1, 9):
            for body in ("x,x", "x,x,x", "x,xh[.25]", "xh[.05],x,xh[.25]"):
                with self.subTest(key=key, pattern=body):
                    run = self.play_keys(body.replace("x", str(key)))
                    self.assertEqual(len({(h,z) for _,h,z,_ in run}), 1)
                    self.assertEqual(len(run), body.count("x"))
        a,b,c,d = self.play_keys("2,2,5,5")
        self.assertEqual(a[1], b[1])
        self.assertEqual(c[1], d[1])
        self.assertNotEqual(a[1], c[1])
        for pattern in ("3/5,3,3,2/4,4,4,1/5", "6/4,6,6,7/5,5,5,8/4"):
            run = self.play_keys(pattern)
            wrists = []
            for key in (pattern[0], pattern.split(",")[4]):
                hits = [h for _,h,z,_ in run if z[1:] == key]
                self.assertEqual(len(hits), 3)
                self.assertEqual(len(set(hits)), 1)
                wrists.append(hits[0])
            self.assertNotEqual(*wrists)

    def test_guided_or_sustained_stacks_keep_alternating(self):
        for pattern, ms in (("3,5,4,4,3,5,4,4,4", 94), ("7,8,8,7,7,6,6,5,5,4,4", 94),
                            ("3,5,3,5,3,4,4,5,3,4,4,5,3", 65), ("5,5,6,6,7,7", 94),
                            ("4,4,4,4", 91), ("4,4,4", 70)):
            with self.subTest(pattern=pattern):
                hits = self.play_keys(pattern, ms)
                self.assertEqual(len(hits), pattern.count(",")+1)
                self.assertTrue(all(a[1]!=b[1] for a,b in zip(hits, hits[1:])))
        fixed = self.play_keys("3,3,3", 91, "mixed")
        self.assertEqual({z for _,_,z,_ in fixed}, {"A3", "K3"})
        self.assertNotEqual(fixed[0][1], fixed[1][1])

    def test_inner_ring_shortcut_needs_a_clear_screen(self):
        before, after = self.compare("(200){16}4,2,5,8,3,7,1,5")
        self.assertLess(travel(after), travel(before))
        self.assertNotEqual(before.actions, after.actions)
        for body in ("(200){16}4-8[2.1],2,5,8,3,7,1,5",
                     "(180){16}Ch[2.1],2,5,8,3,7,1,5",
                     "(190){16}4,2,A5,8,3,7,1,5"):
            before, after = self.compare(body)
            self.assertEqual(before.actions, after.actions)

    def test_brush_or_split_preserves_every_real_edge_time(self):
        # Rotate and mirror an alternating pair pattern, including 8 to 1.
        for sign in (-1, 1):
            for key in range(8):
                seq = [str((key+sign*j) % 8+1) for j in (0, 1, -1, -2)]*3
                chart = parse("(180){#0.064}"+",".join(seq))
                with self.subTest(key=key, sign=sign):
                    a, b = Env(chart, skip=False), Env(chart, skip=False)
                    before = plan_hands(chart, a.start, lookahead=False)
                    after = plan_hands(chart, b.start)
                    Stream(before.actions).play(a, a.stop)
                    Stream(after.actions).play(b, b.stop)
                    self.assertEqual(a.results, b.results)
                    self.assertEqual(b.counts["CRITICAL"], len(seq))
                    self.assertLess(len(contacts(after)), len(contacts(before)))
                    self.assertTrue(any(k == SWEEP for _,_,_,k in contacts(after)))
                    self.assertTrue(any(z.startswith("E") for _,zones in after.actions for z in zones))
                    for row in after.tracks:
                        for p, q in zip(row, row[1:]):
                            self.assertGreater(q[0], p[0])
                            self.assertLessEqual(dist(p[1:3], q[1:3]),
                                                 MAX_SPEED*1000*(q[0]-p[0])+.0001)

    def test_no_brush_through_an_open_touch_or_a_held_key(self):
        for body in ("1,2,E2", "1,2,1h[0.65]"):
            before, after = self.compare("(180){#0.064}"+body)
            self.assertEqual(before.actions, after.actions)

    def test_crossing_cost_follows_the_moving_hand(self):
        def row(start, end):
            return [(0., start, 0., 1), (500., end, 0., 0)]
        cost = crossing_cost(row(-1., 1.), row(0., 0.))
        self.assertGreater(cost[0], 0.)
        self.assertAlmostEqual(cost[0], cost[1])
        self.assertEqual(crossing_cost(row(-1., -.5), row(0., 0.))[0], 0.)

    def test_deterministic_and_independent_of_video_experiment(self):
        chart = parse("(180){16}1,5,8,4,7,3,2,6")
        start = Env(chart).start
        self.assertEqual(plan_hands(chart, start), plan_hands(chart, start))
        with patch("orbit.hands.arrange", side_effect=AssertionError("unexpected second pass")):
            plan_hands(chart, start, lookahead=False)
            plan_hands(chart, start, video_hands=True)
