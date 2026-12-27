"""The visible two-hand trajectories must produce ordinary, replayable inputs."""

import math
import tempfile
import unittest
from pathlib import Path

from audit_hands import measure
from canvas_player import LocalPlayer
from orbit.chart import parse
from orbit.engine import Env
from orbit.hand_policy import AIR, HOLD, PALM, ROLL, SLIDE, STEP_MS, SWEEP, TAP, tasks
from orbit.hands import MAX_SPEED, plan_hands
from orbit.palms import OFFSETS, RADIUS, footprint, palm_tasks
from orbit.player import DEFAULT, Session
from orbit.replay import Stream, load, save
from orbit.zones import center, fingers, input_zone, ring


def play(body, style="auto"):
    env = Env(parse("&inote_5=(150){4}" + body + ",E"))
    plan = plan_hands(env.chart, env.start, jack_style=style)
    Stream(plan.actions).play(env, env.stop)
    return env, plan


class HandTests(unittest.TestCase):
    def test_button_ring_and_independent_edges(self):
        for i in range(1, 9):
            key, pad = "K"+str(i), "A"+str(i)
            x, y = center(key)
            self.assertEqual(input_zone(x, y), key)
            self.assertEqual(fingers([(x, y, .2)]), {key})
            self.assertEqual(fingers([(x, y), center(pad)]), {key, pad})
            self.assertIsNone(input_zone(x*1.1, y*1.1))
        e = Env(parse("(150){16}1,1,1,1"))
        Stream([(0, ["K1"]), (100, ["K1","A1"]), (115, ["A1"]),
                (200, ["A1","K1"]), (210, ["K1"]), (300, ["K1","A1"])]).play(e,e.stop)
        self.assertEqual(e.counts["CRITICAL"], 4)
        e = Env(parse("A1"))
        Stream([(0, ["K1"])]).play(e,e.stop)
        self.assertEqual(e.counts["MISS"], 1)
        e = Env(parse("1h[1.5]"))
        Stream([(0, ["K1"]), (450, ["K1","A1"]), (500, ["A1"])]).play(e,e.stop)
        self.assertEqual(e.counts["CRITICAL"], 1)

    def test_jack_styles_at_280(self):
        for key in range(1, 9):
            for style in ("auto", "mixed", "inner", "outer"):
                with self.subTest(key=key, style=style):
                    body = "(280){16}" + ",".join([str(key)] * 24)
                    env, plan = play(body, style)
                    self.assert_continuous(plan)
                    taps = sorted((t,h,x,y) for h,row in enumerate(plan.tracks)
                                  for t,x,y,k in row if k == TAP)
                    self.assertEqual(len(taps), 24)
                    self.assertEqual(env.counts["CRITICAL"], 24)
                    self.assertTrue(all(a[1] != b[1] for a,b in zip(taps,taps[1:])))
                    self.assertGreater(math.dist(taps[0][2:], taps[1][2:]), .2)
                    expected = {"inner":"A","outer":"K"}.get(style, "AK")
                    zones = [input_zone(x,y) for _,_,x,y in taps]
                    self.assertEqual(set(zones), {z+str(key) for z in expected})
                    self.assertEqual([z for _,down in plan.actions for z in down], zones)
                    self.assertTrue(all(zones[i] == zones[i%2] for i in range(len(zones))))

    def test_fast_run_recovery_includes_start_of_sweep(self):
        env, plan = play("{#0.042}" + "1,"*16 + "1,2,3,4", "outer")
        self.assert_continuous(plan)
        self.assertLess(env.counts["CRITICAL"], len(env.notes))
        self.assertEqual(env.counts["MISS"], 0)
        for row in plan.tracks:
            times = [p[0] for prev,p in zip(row,row[1:]) if not prev[3] and p[3]]
            self.assertTrue(all((b-a)*1000 >= 2*STEP_MS-.001 for a,b in zip(times,times[1:])))

    def test_auto_roll_uses_real_button_then_pad(self):
        for i in range(1, 9):
            key = str(i)
            env, plan = play("{#0.042}" + ",".join([key]*16))
            self.assert_continuous(plan)
            self.assertEqual(env.counts["CRITICAL"], 16)
            self.assertEqual(plan.skipped, 0)
            strokes = sorted((b[0],h) for h,row in enumerate(plan.tracks)
                             for a,b in zip(row,row[1:]) if a[3] == AIR and b[3] == ROLL)
            self.assertEqual(len(strokes), 8)
            self.assertTrue(all(a[1] != b[1] for a,b in zip(strokes,strokes[1:])))
            self.assertEqual([d for _,d in plan.actions], [["K"+key], ["A"+key], []]*8)
            for row in plan.tracks:
                starts = [b[0] for a,b in zip(row,row[1:]) if not a[3] and b[3]]
                self.assertTrue(all(abs(b-a-.168)<.00001 for a,b in zip(starts,starts[1:])))

    def test_too_fast_to_roll_does_not_steal_later_hold(self):
        env, plan = play("{#0.020}" + "5," * 28 + "{1},2h[1.5]")
        self.assert_continuous(plan)
        self.assertFalse(any(p[3] == ROLL for row in plan.tracks for p in row))
        self.assertGreater(plan.skipped, 0)
        self.assertEqual(env.states[-1].result, 0)

    def test_doubles_and_sweeps_keep_the_final_pair(self):
        env, plan = play("{#0.042}3,3,5,4,8,8,6,7,1,1,3,2,7,7,5,6,4,5,4,5")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["MISS"], 0)
        self.assertEqual(measure(plan.tracks)["rolls"], 4)
        pairs = [(z, b) for (_, a), (_, b) in zip(plan.actions, plan.actions[1:])
                 for z in a if z.startswith("K")]
        self.assertEqual(pairs, [("K"+key, ["A"+key]) for key in "3817"])
        self.assertEqual([a.kind for a in tasks(env.chart)[:12]], [TAP, TAP, SWEEP]*4)

    def test_touch_chain_lifts_before_reversing(self):
        env, plan = play("{#0.056}E7,B6,B5,E5,A4")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 5)
        self.assertEqual([d for _, d in plan.actions], [["E7"], ["B6"], ["B5"], ["E5"], ["A4"], []])
        self.assertEqual(measure(plan.tracks)["landings"], 1)
        env, plan = play("{#0.056}E7,B6,E7")
        self.assertEqual(env.counts["CRITICAL"], 3)
        self.assertEqual(measure(plan.tracks)["landings"], 2)

    def test_late_touch_chain_waits_for_both_holds(self):
        env, plan = play("{#0.322}E7h[0.485]/B6h[0.485],{#0.040}B1,B2,B3,B4,E5")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["MISS"], 0)
        self.assertGreater(env.counts["PERFECT"], 0)
        self.assertEqual(plan.actions[1], (460, []))
        self.assertGreater(plan.actions[2][0], 485)

    def test_circular_touch_keeps_intermediate_contacts(self):
        for ring, through in (("D", "A"), ("E", "B")):
            with self.subTest(ring=ring):
                env, plan = play("{#0.070}" + ",".join(ring + k for k in "67812345"))
                self.assert_continuous(plan)
                self.assertEqual(env.counts["CRITICAL"], 8)
                self.assertEqual(measure(plan.tracks)["landings"], 1)
                self.assertIn([through+"8"], [d for _, d in plan.actions])

    def test_touch_chords_do_not_need_one_lift_per_pad(self):
        env, plan = play("{#0.091}B2/E3,B8,B4/E5,B6")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 6)
        self.assertEqual(measure(plan.tracks)["landings"], 4)
        env, plan = play("{#0.231}D8/E8/A8,D6/E6/A5,D8/E8/A8")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 9)
        self.assertLessEqual(measure(plan.tracks)["landings"], 6)

    def test_audit_respects_inclusive_100ms_boundary(self):
        x, y = center("K1")
        row = [(0, x, y, AIR)]
        for t in (1., 1.1, 1.199999):
            row.extend([(t, x, y, TAP), (t+.024, x, y, AIR)])
        report = measure([row, [(0, 0., 0., AIR)]])
        self.assertEqual(report["repeats_under_100ms"], 1)
        self.assertEqual(report["min_repeat_ms"], 99.999)
        self.assertEqual(report["acc25_m_s2"], 0)

    def test_held_hand_not_reassigned_to_jack(self):
        env, plan = play("{#0.115}7h[2.0],2,2,2,2,2,2,2,2,2,2")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 11)
        self.assertEqual(sorted(sum(p[3] == TAP for p in row) for row in plan.tracks), [0, 10])

    def test_jack_choice_invalidates_cached_poses(self):
        s = Session()
        for style in ("outer", "inner"):
            resp = s.handle({"op":"restart", "mode":"ai", "t":0,
                             "reuseHands":True, "jackStyle":style})
            self.assertEqual(resp["jackStyle"], style)
            self.assertIn("aiHands", resp)
        with self.assertRaises(ValueError):
            s.handle({"op":"restart", "mode":"ai", "t":0, "jackStyle":"other"})

    def assert_continuous(self, plan):
        self.assertEqual(len(plan.tracks), 2)
        for track in plan.tracks:
            self.assertEqual(track[0][3], AIR)
            self.assertEqual(track[-1][3], AIR)
            for a, b in zip(track, track[1:]):
                self.assertGreater(b[0], a[0])
                self.assertLessEqual(math.dist(a[1:3], b[1:3]),
                                     (b[0] - a[0]) * 1000 * MAX_SPEED + .0001)

    def test_motion(self):
        env, plan = play("18,1,1,8h[2:1]/2,2,,1-5[8:1],,8w4[4:1]")
        self.assert_continuous(plan)
        self.assertEqual(len(env.notes), env.counts["CRITICAL"])
        self.assertEqual(plan.actions[-1][1], [])
        self.assertEqual(plan.actions[0][1], ["K1", "K8"])
        self.assertTrue({HOLD, SLIDE, PALM} <= {p[3] for tr in plan.tracks for p in tr})
        self.assertTrue(all(any(k == PALM for _,_,_,k in row) for row in plan.tracks))

    def test_slide_with_two_taps_at_launch(self):
        env, plan = play("1-5[8:1],18")
        self.assertEqual(len(tasks(env.chart)), 3)
        self.assertEqual(env.counts["CRITICAL"], 4)
        self.assertIn((400., ["A1", "K8"]), plan.actions)
        self.assertIn(["C"], [d for _, d in plan.actions])
        self.assertTrue(all(len(d) <= 2 for _, d in plan.actions))

    def test_fast_arc_in_both_directions(self):
        for body in ("{#0.056}7,8,1,2", "{#0.028}3,2,1,8", "{#0.021}8,1,2"):
            with self.subTest(body=body):
                env, plan = play(body)
                self.assert_continuous(plan)
                self.assertEqual([a.kind for a in tasks(env.chart)], [SWEEP])
                self.assertEqual(env.counts["CRITICAL"], len(env.notes))
                self.assertEqual(sum(not d for _, d in plan.actions), 1)
                self.assertEqual(sum(any(p[3] for p in tr) for tr in plan.tracks), 1)

    def test_break_with_simultaneous_touch_cluster(self):
        env, _ = play("2b/A5/E6/A6,A3/E4/A4/7b,1b/C/B4/B5/E5")
        self.assertEqual(env.breaks, 3)
        self.assertEqual(env.counts["CRITICAL"], len(env.notes))
        self.assertEqual(env.achievement, 101)

    def test_burst_uses_inner_ring_and_budgets_flight_time(self):
        env, plan = play("{#0.042}4,5,3,2")
        self.assertTrue(all(z.startswith("A") for _, down in plan.actions for z in down))
        self.assertEqual(env.counts["CRITICAL"], 4)
        self.assertTrue(any(-15.001 <= r["delta"] < 0 for r in env.results))
        self.assert_continuous(plan)

    def test_repeated_pairs_brush_the_intervening_sensors(self):
        env, plan = play("{#0.042}4,5,3,2,4,5,3,2")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 8)
        self.assertEqual(measure(plan.tracks)["landings"], 4)
        self.assertEqual([d for _, d in plan.actions],
                         [["A4"], ["E5"], ["A5"], [], ["A3"], ["E3"], ["A2"], []] * 2)

    def test_conflicting_holds_cannot_grow_an_extra_hand(self):
        env, plan = play("1h[1:1]/4h[1:1]/7h[1:1]")
        self.assertEqual(plan.skipped, 1)
        self.assertEqual(max(len(d) for _, d in plan.actions), 2)
        self.assertEqual(env.counts["MISS"], 1)

    def test_turn_lands_and_stays_on_both_holds(self):
        env, plan = play("{#0.032}18,27,36,4h[0.65]/5h[0.65]")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 8)
        self.assertEqual([a.kind for a in tasks(env.chart)], [SWEEP, SWEEP])
        self.assertEqual(plan.actions[-2][1], ["A4","A5"])
        self.assertGreater(plan.actions[-1][0], 700)
        env, plan = play("{#0.034}1h,2h,3h,4h,5h")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 5)
        self.assertEqual(len(tasks(env.chart)), 1)

    def test_shared_arcs_require_matching_speed_and_direction(self):
        env, plan = play("1>4[0.6]*>5[0.8]")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 3)
        self.assertEqual(sum(a.kind == SLIDE for a in tasks(env.chart)), 1)
        for body in ("1>4[0.7]*>5[0.8]", "1<6[0.6]*>5[0.8]"):
            self.assertEqual(sum(a.kind == SLIDE for a in tasks(parse("(150)"+body))), 2)

    def test_stacked_lines_share_motion_but_keep_both_judgments(self):
        env, plan = play("6-3[3]*-3[3]")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 3)
        self.assertEqual(sum(any(v[3] == SLIDE for v in row) for row in plan.tracks), 1)
        self.assertEqual(sum(r["kind"] == "slide" for r in env.results), 2)
        self.assertEqual(sum(a.kind == SLIDE for a in tasks(parse("(150)6-3[3]*-3[3.4]"))), 2)

    def test_isolated_double_rails_clear_stems_and_leave_both_tails(self):
        for body in ("5pp5[13]*qq5[13]", "4>4[9.6]*<4[9.6]", "1pp8[8.85]/5pp4[8.85]"):
            with self.subTest(body=body):
                env, plan = play(body)
                self.assert_continuous(plan)
                strict = Env(env.chart, skip=False)
                Stream(plan.actions).play(strict, strict.stop)
                self.assertEqual(strict.counts["CRITICAL"], len(env.notes))
                self.assertEqual([z for t,z in plan.actions if t < 4000][-1], [])
                self.assertTrue(any(t > 7000 and z for t,z in plan.actions))
                self.assertFalse(any(4000 <= t < 7000 for t,_ in plan.actions))

    def test_slow_circle_frees_both_hands_for_center_chords(self):
        env, plan = play("{#1.3}5<4[4.5],Ch[0.65]/B3/A3/B4/E4/A4,"
                         "Ch[0.65]/B1/E1/A1/B8/A8,Ch[0.65]/B5/A5/B6/E6/A6")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 20)
        self.assertEqual(sum("C" in down and len(down) >= 4 for _,down in plan.actions), 3)
        self.assertEqual(sum(b[3] == SLIDE and not a[3] for row in plan.tracks
                             for a,b in zip(row,row[1:])), 4)

    def test_paired_brush_and_fast_inner_wheel(self):
        for body, landings in (("{#0.013}D2/D8,A2/A7,D3/D7,A3/A6,D4/D6,A4/A5,D5", 2),
                               ("{#0.020}E1,E2/E8,C/E3/E7,E4/E5/E6,45", 2),
                               ("{#0.0139}27,36,45", 2),
                               ("{#0.028}3/E8,E7,E6,3h[0.167],E5", 3),
                               ("{#0.01875}18,27,36,45", 2),
                               ("{#0.0315}E4,E3,E2,E1,E8,E7,E6,E5,E4,E3,E2,E1,E8,E7,E6,E5", 1)):
            with self.subTest(body=body):
                env, plan = play(body)
                self.assert_continuous(plan)
                self.assertEqual(env.counts["CRITICAL"]+env.counts["PERFECT"], len(env.notes))
                self.assertEqual(measure(plan.tracks)["landings"], landings)

    def test_turn_and_key_are_independent_across_rotations(self):
        for band in "ABDE":
            for start in range(1, 9):
                for direction in (-1, 1):
                    pads = [ring(band, start + direction*k) for k in range(5)]
                    # The other wrist strikes opposite the middle of the arc.
                    key = ring("K", start + 2*direction + 4)
                    beats = pads.copy()
                    beats[2] += "/" + key[1]
                    with self.subTest(beats=beats):
                        env, plan = play("{#0.041}" + ",".join(beats))
                        self.assert_continuous(plan)
                        self.assertEqual(env.counts["CRITICAL"], 6)
                        self.assertEqual(measure(plan.tracks)["landings"], 2)
                        self.assertTrue(any(key in z for _,z in plan.actions))

    def test_turn_tucks_in_before_a_button_and_rejects_conflicts(self):
        env, plan = play("{#0.04}E2,E3,E4/2,E5,E6")
        self.assertEqual(env.counts["CRITICAL"], 6)
        self.assertFalse(any("A2" in z for _,z in plan.actions))
        self.assertTrue(any("B2" in z for _,z in plan.actions))
        for body in ("E1,E2/34,E3,E4", "E1,E2/4,E1,E8", "E1,E2/4,E4,E5",
                     "D1,D2/1,D3,D4", "E1,E2/3h[2],E3/6,E4"):
            with self.subTest(body=body):
                seq = list(palm_tasks(tasks(parse("{#0.04}"+body))))
                self.assertFalse(any(a.arc for a in seq))

    def test_repeated_neighbor_contacts_keep_the_anchor(self):
        for body, keys in (("{#0.175}B3h[1.9]/5h[1.9],,B4,B4,B4,B4,B4,B4,B4,B4,B4", {"B3","K5"}),
                           ("{#0.5}E5h[2]/E6/8h[2],E4,E6,E4", {"E5","K8"})):
            with self.subTest(body=body):
                env, plan = play(body)
                self.assert_continuous(plan)
                self.assertEqual(env.counts["CRITICAL"], len(env.notes))
                self.assertTrue(all(keys <= set(z) for _,z in plan.actions[:-1]))
                self.assertEqual(measure(plan.tracks)["landings"], 2)

    def test_rocking_palm_chooses_a_reachable_rest_before_landing(self):
        for band in "BE":
            for i in range(1, 9):
                key = ring("K", i+4)
                anchor = ring(band, i)
                for step in (-1, 1):
                    pad = ring(band, i+step)
                    body = f"{{#0.185}}{anchor}h[1.1]/{key[1]}h[1.1]" + ("," + pad)*5
                    with self.subTest(body=body):
                        env, plan = play(body)
                        self.assert_continuous(plan)
                        self.assertEqual(env.counts["CRITICAL"], 7)
                        edges = sum(pad in b and pad not in a
                                    for (_,a), (_,b) in zip(plan.actions, plan.actions[1:]))
                        self.assertEqual(edges, 5)
                        self.assertTrue(all({anchor, key} <= set(z) for _,z in plan.actions[:-1]))
                        self.assertEqual(measure(plan.tracks)["landings"], 2)

    def test_button_hold_leaves_the_same_screen_pad_free(self):
        env, plan = play("{#0.45}1h[0.6]/2,1")
        self.assert_continuous(plan)
        self.assertIn((450, ["A1", "K1"]), plan.actions)
        self.assertEqual(env.counts["CRITICAL"], 3)
        env, plan = play("{#0.8}1h[1.6],2h[1.6],4,6")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 4)
        self.assertTrue(all(r["coverage"] == 1 for r in env.results if r["kind"] == "hold"))

    def test_alternating_arcs_return_home_and_line_waits_for_break(self):
        env, plan = play("2>6[4:1],7<3[4:1],2>6[4:1],7<3[4:1],2,7")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["MISS"], 0)
        for row, key in zip(plan.tracks, ("K7", "K2")):
            self.assertEqual([input_zone(x,y) for t,x,y,k in row if k == TAP and t < 1.6], [key,key])
        env, plan = play("{#0.52}3-7[0.24],3b")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 3)
        self.assertIn((520, ["A3"]), plan.actions)

    def test_slow_turns_share_only_with_matching_join_and_finish(self):
        for delay, duration, count in ((.82,1.18,1), (.84,1.16,2), (.82,1.25,2)):
            env, plan = play(f"4>4[2.4],{{#{delay}}},8<4[{duration}]")
            self.assert_continuous(plan)
            self.assertEqual(sum(a.kind == SLIDE for a in tasks(env.chart)), count)
            self.assertEqual(sum(r["kind"] == "slide" for r in env.results), 2)
            self.assertEqual(env.counts["MISS"], 0)

    def test_compound_slides_rejoin_and_fork_without_losing_the_chords(self):
        for body, mid in (("1p5pp6[4.4]*q5qq4[4.4]", 2.7),
                          ("8-4pp5[2.1]*-4qq3[2.1],,,A8,C", 1.4)):
            env, plan = play(body)
            self.assert_continuous(plan)
            strict = Env(env.chart, skip=False)
            Stream(plan.actions).play(strict, strict.stop)
            self.assertEqual(strict.counts["CRITICAL"], len(env.notes))
            held = [next(p[3] for p in reversed(row) if p[0] <= mid) for row in plan.tracks]
            self.assertEqual(held.count(SLIDE), 1)

    def test_reserve_the_near_wrist_for_staggered_holds(self):
        for body, keys in (("{#0.57}5h[1.15],6,6h[4],3,3h[2.86]", [["K5","K6"],["K3"]]),
                           ("{#0.5}3h[2],8,8,1,1h[1.5],4,4,18", [[],["K3","K1"]]),
                           ("{#0.6}5-1[2.0],,,,5h[5],,,4h[3.2]", [["K5"],["K4"]])):
            with self.subTest(body=body):
                env, plan = play(body)
                self.assert_continuous(plan)
                self.assertEqual(env.counts["CRITICAL"], len(env.notes))
                self.assertTrue(all(r["coverage"] == 1 for r in env.results if r["kind"] == "hold"))
                self.assertEqual([[input_zone(x,y) for _,x,y,k in row if k == HOLD]
                                  for row in plan.tracks], keys)

    def test_double_hold_and_short_rim_brush_respect_hand_order(self):
        env, plan = play("1h[1.8]/2h[1.8]")
        self.assertEqual(env.counts["CRITICAL"], 2)
        self.assertEqual([input_zone(x,y) for row in plan.tracks for t,x,y,k in row if k == HOLD],
                         ["K1","K2"])
        for body in ("{#0.010}D4/D8,A3/A7,D3/D7,A2/A6,D2/D6,A1/A5",
                     "Ch[1.6]/B2/E2/E3/B3/B6/B7/E7/E8", "3qq1[0.7]/5pp7[0.7],A3/D4/A4/D5/A5"):
            env, plan = play(body)
            self.assert_continuous(plan)
            self.assertEqual(env.counts["CRITICAL"], len(env.notes))
            self.assertTrue(any(k == PALM for row in plan.tracks for _,_,_,k in row))

    def test_spread_chords_and_button_pair_to_downstroke(self):
        for body in ("C/E3/E4/E7/E8,C/E2/E3/E6/E7", "{#0.003}18,B1/B8,B3/B6,C,B4/B5,E5"):
            env, plan = play(body)
            self.assert_continuous(plan)
            self.assertEqual(env.counts["CRITICAL"], 10)
            self.assertEqual(measure(plan.tracks)["landings"], 4)
            for row in plan.tracks:
                sweep = [p[2] for p in row if p[3] == PALM]
                self.assertLess(sweep[-3], sweep[-1])

    def test_successive_launch_keeps_fresh_edges_and_far_taps(self):
        env, plan = play("{#0.15873}(189)6>2[0.47619],,2,2<7[0.47619],,7,7pp7[0.556],,3,,4")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 10)
        self.assertEqual([input_zone(x,y) for _,x,y,k in plan.tracks[1] if k == TAP],
                         ["K2","K2","K7","K7","K3","K4"])
        env, plan = play("6<1[0.4],1>4[0.4],4q6[0.4]")
        self.assertEqual(env.counts["MISS"], 0)
        env, plan = play("{#0.02}E7,B6,B5,E5")
        self.assert_continuous(plan)
        self.assertEqual(measure(plan.tracks)["landings"], 1)
        self.assertEqual(env.counts["CRITICAL"], 4)

    def test_staggered_arcs_keep_each_slide_and_free_the_second_hand(self):
        env, plan = play("{#0.1}7<2[0.5],6>1[0.5],5>8[0.5],4>7[0.5],"
                         "A7,A6,A5,A4,7/A3,6/A2,5/A1,4/A8,3/A7")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 22)
        self.assertEqual(sum(r["kind"] == "slide" for r in env.results), 4)
        self.assertEqual(sum(a.kind == SLIDE for a in tasks(env.chart)), 1)
        self.assertTrue(all(len(down) <= 2 for _,down in plan.actions))

    def test_slow_loop_leaves_tail_until_after_trill(self):
        env, plan = play("{#1}1p8[2.7],{#0.08}4,5,4,5,3,5,3,5,3,4,3,4,2,4,2,4,2,3,2,3,1")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 23)
        launches = sorted(b[0] for row in plan.tracks for a,b in zip(row,row[1:])
                          if a[3] == AIR and b[3] == SLIDE)
        self.assertEqual(len(launches), 2)
        self.assertLess(launches[0], 1)
        self.assertGreater(launches[1], 2.6)
        for row in plan.tracks:
            self.assertGreaterEqual(sum(p[3] == TAP and p[0] > .9 for p in row), 10)

    def test_short_line_brushes_center_but_does_not_replace_a_hold(self):
        for z in ("C", "Ch"):
            env, plan = play("1-5[0.15],"+z+"/15")
            self.assert_continuous(plan)
            self.assertEqual(env.counts["CRITICAL"], 5)
            self.assertFalse(any(p[3] == HOLD for tr in plan.tracks for p in tr))
        env, plan = play("1-5[0.15],Ch[1.5]/1")
        self.assertTrue(any(p[3] == HOLD for tr in plan.tracks for p in tr))
        self.assertTrue(any(r["coverage"] == 1 for r in env.results))

    def test_palm_is_bounded_and_has_no_button_contacts(self):
        self.assertEqual(max(math.hypot(*p) for p in OFFSETS), RADIUS)
        self.assertTrue(all(not z.startswith("K") for z in footprint(.92, 0)))
        env, plan = play("{#0.4}6h[1.875],B4/A4/B5/E5/A5/D5")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 7)
        pos = [(x,y) for tr in plan.tracks for _,x,y,k in tr if k == PALM]
        self.assertEqual(len(pos), 1)
        self.assertIn((400., sorted(footprint(*pos[0]) | {"K6"})), plan.actions)

    def test_wheel_stays_on_rim_through_angle_wrap(self):
        env, plan = play("{#0.033}D5,D4,D3,D2,D1,D8,D7,D6")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 8)
        radii = [math.hypot(x,y) for row in plan.tracks for _,x,y,k in row if k == PALM]
        self.assertGreater(min(radii), .75)
        self.assertFalse(any("C" in down for _,down in plan.actions))

    def test_center_handoff_preserves_every_contact_on_replay(self):
        env, plan = play("{#0.5}Ch[3.5]/B2h[3.5],B3h[3],B4h[2.5],B5h[2],B6h[1.5],B7h[1]")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 7)
        self.assertTrue(all(r["coverage"] == 1 for r in env.results))
        self.assertTrue(all("C" in down for _,down in plan.actions[:-1]))
        self.assertEqual(set(plan.actions[-2][1]), {"C","B2","B3","B4","B5","B6","B7"})
        left, right = plan.tracks
        self.assertTrue(any(x < 0 and k == PALM for _,x,y,k in left))
        self.assertTrue(any(x > 0 and k == PALM for _,x,y,k in right))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"handoff.json"
            save(env, path)
            replay = Env(env.chart)
            Stream(load(replay, path)).play(replay, replay.stop)
            self.assertEqual(replay.results, env.results)

    def test_rocking_palm_and_staged_hold(self):
        env, plan = play("{#0.35}Ch[2.2]/8h[2.2],B6,B5,B6,B5,B7,B6")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 8)
        self.assertTrue(all({"K8", "C"} <= set(down) for t,down in plan.actions if t <= 2100))
        env, plan = play("Ch[1.9],B2h[1.5]/B3h[1.5]/E3h[1.5]/B6h[1.5]/B7h[1.5]/E7h[1.5]")
        self.assert_continuous(plan)
        self.assertEqual(env.counts["CRITICAL"], 7)
        self.assertTrue(all(r["coverage"] == 1 for r in env.results))

    def test_session_seeking_and_recording(self):
        s = Session()
        start = s.handle({"op": "restart", "mode": "ai", "t": 0})
        self.assertEqual(len(start["aiHands"]), 2)
        self.assertEqual(len(start["aiHits"]), len(s.env.notes))
        self.assertEqual(s.env.results, [])
        self.assertEqual(s.env.log, [])
        s.handle({"op": "tick", "t": 2.1, "held": ["K3"]})
        saved = list(s.env.log)
        s.advance(s.env.stop)
        results = list(s.env.results)
        self.assertEqual(len(results), len(s.env.notes))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ai.json"
            save(s.env, path)
            s.replay = load(s.env, path)
        packet = s.handle({"op": "restart", "mode": "ai", "t": 2.1, "reuseHands": True})
        self.assertNotIn("aiHands", packet)
        self.assertNotIn("aiHits", packet)
        self.assertIs(s.ai_hits, start["aiHits"])
        for r in results:
            at = r["ms"] / 1000 if r["grade"] != "MISS" else None
            self.assertEqual(start["aiHits"][r["id"]][1], at)
        self.assertEqual(saved, s.env.log)
        s.reset("replay")
        s.advance(s.env.stop)
        self.assertEqual(results, s.env.results)
        s.choose(DEFAULT, 1)
        self.assertIsNone(s.ai_plan)
        self.assertIsNone(s.ai_hits)
        self.assertNotIn("aiHands", s.info())
        self.assertNotIn("aiHits", s.info())

    def test_hand_trails_follow_song_time(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Needs Playwright and Edge")
        with (
            tempfile.TemporaryDirectory() as tmp,
            sync_playwright() as pw,
            LocalPlayer(Session(), Path(tmp) / "prefs.json") as server,
        ):
            browser = pw.chromium.launch(channel="msedge", headless=True)
            try:
                page = browser.new_page()
                page.set_default_timeout(8000)
                page.goto(server.url)
                page.wait_for_selector("#ai:enabled")
                page.evaluate("restart('ai',1.82,false)")
                plan = server.session.ai_plan
                page.click("#settings")
                self.assertFalse(page.is_checked("#handTrails"))
                page.check("#handTrails")
                page.click("#done")
                page.wait_for_selector("#prefs", state="hidden")
                self.assertTrue(server.read_settings()["handTrails"])
                self.assertIs(server.session.ai_plan, plan)
                # Left finger stays down, right moves in air. Clip both ends
                # between samples and revisit the same frame after a seek.
                checks = page.evaluate("""() => {
                    const canvas=document.createElement("canvas");
                    const c=canvas.getContext("2d",{willReadFrequently:true});
                    const score={...chart,notes:[]};
                    const aiHands=[[[0,-.9,-.25,4],[1,.9,-.25,0]],[[0,-.9,.25,0],[1,.9,.25,0]]];
                    function draw(t,enabled=true,hands=aiHands) {
                        View.render(canvas,score,t,8,1,8,{aiHands:hands,handTrails:enabled,
                            viewport:{width:562,height:558},center:"off"});
                        return canvas.toDataURL();
                    }
                    const frame=draw(.75);
                    function row(y) {
                        const data=c.getImageData(221,y,120,1).data;
                        return Array.from({length:120},(_,i)=>data.slice(i*4,i*4+4));
                    }
                    const blue=row(219).filter(([r,g,b,a])=>a && b>r).length;
                    const red=row(339).filter(([r,g,b,a])=>a && r>b).length;
                    const clear=x=>c.getImageData(x,219,1,1).data[3]===0;
                    return {
                        solid:blue>115, dashed:red>40 && red<95, clipped:clear(125) && clear(450),
                        enabled:frame!==draw(.75,false), expired:draw(1.6)===draw(1.6,false),
                        seek:frame===draw(.75), noHands:draw(.75,true,null)===draw(.75,false,null)
                    };
                }""")
                for name, passed in checks.items():
                    self.assertTrue(passed, name)
                page.reload()
                page.wait_for_selector("#ai:enabled")
                self.assertTrue(page.is_checked("#handTrails"))
            finally:
                browser.close()

    def test_desktop_toggle(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Needs Playwright and Edge")
        with LocalPlayer(Session()) as server, sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            try:
                page = browser.new_page()
                page.set_default_timeout(8000)
                page.goto(server.url)
                page.wait_for_selector("#ai:enabled")
                page.keyboard.press("F6")
                page.wait_for_selector("#ai[aria-pressed=true]:enabled")
                self.assertTrue(page.is_visible("#handLegend"))
                self.assertEqual(page.evaluate("chart.aiHands.length"), 2)
                self.assertTrue(page.evaluate("""async () => {
                    await enableAudio();
                    let live=0;
                    const judge=percussion.judge;
                    percussion.judge=()=>{ live++; };
                    try {
                        await restart('ai',.2,true);
                        const score=chart.aiHitScore;
                        if(!score || percussion.events!==score || !percussion.index) return false;
                        await tick(.94);
                        await pause();
                        if(live || percussion.events.length) return false;
                        await restart('ai',1.1,true);
                        changePracticeRate(1.5);
                        return chart.aiHitScore===score && percussion.events===score &&
                               percussion.speed===1.5 && percussion.origin===origin;
                    } finally {
                        await pause();
                        changePracticeRate(1);
                        percussion.judge=judge;
                    }
                }"""))
                page.evaluate("restart('ai',1.82,false)")
                # Scrub a fan backward through C. Both side markers must
                # follow the same launch axis and width as the judge.
                self.assertTrue(page.evaluate("""() => {
                    const saved=chart.aiHands, c=ring.getContext('2d');
                    const r=240*devicePixelRatio*View.fieldScale(ring.clientWidth,ring.clientHeight);
                    const [narrow,wide]=chart.fanGrip;
                    function sample(y,span) {
                        chart.aiHands=[[[time-.2,0,-.94,5],[time,0,y,5],
                                        [time+.2,0,.94,5],[time+.21,0,.94,0]],[]];
                        redraw();
                        return [-span,span].every(x=>{
                            const [red,g,b]=c.getImageData(ring.width/2+x*r,ring.height/2+y*r,1,1).data;
                            return Math.hypot(red-22,g-132,b-255)<12;
                        });
                    }
                    try { return sample(.68,narrow) && sample(0,wide) && sample(-.68,narrow); }
                    finally { chart.aiHands=saved; redraw(); }
                }"""))
                # The half-open hand uses exactly the sensor offsets sent by the planner.
                self.assertTrue(page.evaluate("""() => {
                    const saved=chart.aiHands, c=ring.getContext('2d');
                    const r=240*devicePixelRatio*View.fieldScale(ring.clientWidth,ring.clientHeight);
                    try {
                        chart.aiHands=[[[time-.2,0,0,10],[time+.2,0,0,0]],[]];
                        redraw();
                        return chart.fingerOffsets.length>1 && chart.fingerOffsets.slice(1).every(([x,y])=>{
                            const [red,g,b]=c.getImageData(ring.width/2+x*r,ring.height/2+y*r,1,1).data;
                            return Math.hypot(red-22,g-132,b-255)<12;
                        });
                    } finally { chart.aiHands=saved; redraw(); }
                }"""))
                self.assertTrue(page.evaluate("""() => {
                    const c=ring.getContext('2d'), w=ring.width, h=ring.height;
                    const r=240*devicePixelRatio*Math.min((ring.clientHeight-8)/550,(ring.clientWidth-12)/550);
                    const saved=chart.aiHands;
                    const tips=saved.map(track=>track.findLast(p=>p[0]<=time));
                    const colors=()=>tips.map(([,x,y],hand)=>{
                        const pixels=c.getImageData(w/2+x*r-10,h/2+y*r-10,20,20).data;
                        const [r0,g0,b0]=hand?[255,53,78]:[22,132,255];
                        let count=0;
                        for(let i=0;i<pixels.length;i+=4)
                            if(Math.hypot(pixels[i]-r0,pixels[i+1]-g0,pixels[i+2]-b0)<12)count++;
                        return count;
                    });
                    const [blue,red]=colors();
                    chart.aiHands=undefined; redraw();
                    const [left,right]=colors();
                    chart.aiHands=saved; redraw();
                    return blue>left+10 && red>right+10;
                }"""))
                page.click("#manual")
                page.wait_for_selector("#manual[aria-pressed=true]:enabled")
                self.assertTrue(page.is_hidden("#handLegend"))
                page.evaluate("restart('manual', 0, false)")
                points = page.evaluate("""() => {
                    const b=ring.getBoundingClientRect(), r=240*View.fieldScale(b.width,b.height);
                    return Array.from({length:8},(_,i)=>{
                        const a=(i+.5)*Math.PI/4;
                        return [b.left+b.width/2+r*1.07*Math.sin(a),
                                b.top+b.height/2-r*1.07*Math.cos(a)];
                    });
                }""")
                page.keyboard.down("j")
                for i,(x,y) in enumerate(points, 1):
                    page.mouse.move(x,y)
                    page.mouse.down()
                    page.wait_for_function("k=>plan.down?.includes(k)", arg="K"+str(i))
                    self.assertEqual(set(page.evaluate("plan.down")), {"A1", "K"+str(i)})
                    page.mouse.up()
                    page.wait_for_function("()=>plan.down.length === 1")
                page.keyboard.up("j")
                page.wait_for_function("()=>plan.down.length === 0")
                page.click("#settings")
                page.select_option("#jackStyle","mixed")
                self.assertTrue(page.is_checked("#limitMotion"))
                page.uncheck("#limitMotion")
                page.click("#done")
                page.wait_for_selector("#prefs", state="hidden")
                page.keyboard.press("F6")
                page.wait_for_function("()=>chart.jackStyle === 'mixed'")
                self.assertEqual(server.session.jack_style,"mixed")
                self.assertFalse(server.session.limit_motion)
                self.assertFalse(page.evaluate("chart.limitMotion"))
            finally:
                browser.close()
