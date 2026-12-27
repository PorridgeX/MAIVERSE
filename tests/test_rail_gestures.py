"""Synthetic charts only. Judge the rendered wrists with and without slide skips."""
import unittest
from itertools import groupby
from math import dist
from unittest.mock import patch

from orbit.chart import parse
from orbit.engine import Env
from orbit.gestures import preserves
from orbit.hand_policy import FINGERS, HOLD, PALM, RIM, SLIDE, TAP, TOUCH
from orbit.hands import inputs, plan_hands
from orbit.motion import RADIUS, RIM_SPEED, SPEED
from orbit.replay import Stream


class GestureTest(unittest.TestCase):
    def play(self, body, *, clear=True):
        chart = parse(body)
        plan = plan_hands(chart, Env(chart).start, limit_motion=True)
        self.assertEqual(len(plan.tracks), 2)
        visible = [[(1000*t, x, y, k) for t,x,y,k in row] for row in plan.tracks]
        self.assertEqual(list(inputs(visible)), plan.actions)
        for track in plan.tracks:
            for a,b in zip(track, track[1:]):
                self.assertLess(a[0], b[0])
                speed = RIM_SPEED if a[3] == RIM else SPEED
                self.assertLessEqual(RADIUS*dist(a[1:3], b[1:3]), speed*(b[0]-a[0])+1e-8)
        for skip in (True, False):
            env = Env(chart, skip=skip)
            Stream(plan.actions).play(env, env.stop)
            self.assertTrue(env.done)
            self.assertFalse(env.down)
            if clear:
                self.assertEqual(env.counts["MISS"], 0, (body, skip))
        return plan, env

    def test_turns_and_fans_rotate_with_the_chart(self):
        for key in range(1, 9):
            across, exit_key, other = (key+3)%8+1, (key+5)%8+1, (key+1)%8+1
            for body in (f"(150){key}q{exit_key}[0.199]/{across}p{exit_key}[0.199]",
                         f"(270){{4}}{key}w{across}[8:1],{key},{other}{exit_key}"):
                with self.subTest(body=body):
                    p, env = self.play(body)
                    self.assertTrue(all(any(k == PALM for t,x,y,k in row) for row in p.tracks))
                    for note, state in zip(env.chart.notes, env.states):
                        if note.paths:
                            self.assertEqual(state.cursors, list(map(len, note.paths)))

    def test_busy_partner_keeps_the_hold_instead_of_assisting_a_fan(self):
        body = "(249){4}1w5[8:1]/6h[1.5],1,3"
        plan, env = self.play(body, clear=False)
        self.assertFalse(any(k == PALM for row in plan.tracks for t,x,y,k in row))
        self.assertTrue(all(s.result == 0 for n,s in zip(env.chart.notes, env.states)
                            if n.kind == "hold"))

    def test_slow_rail_lifts_for_chords_then_enters_the_exit_on_time(self):
        for shape in ("1-5", "1-3", "1v3", "1>1", "1p6", "1s5", "1-5-8", "1V37"):
            with self.subTest(shape=shape):
                plan, env = self.play(f"(150){{#1.1}}{shape}[2.7],37,48")
                note, state = next((n,s) for n,s in zip(env.notes,env.states) if n.paths)
                self.assertEqual(state.cursors, [len(note.paths[0])])
                self.assertLess(abs(state.dt), 25)
                self.assertEqual(env.counts["CRITICAL"], len(env.notes))
                # Both hands make real downstrokes on both intervening beats.
                for t in (1.1, 2.2):
                    for row in plan.tracks:
                        self.assertTrue(any(abs(at-t)<.017 and k==TAP for at,x,y,k in row))
                starts = sorted(b[0] for row in plan.tracks for a,b in zip(row,row[1:])
                                if not a[3] and b[3] in (SLIDE,PALM))
                self.assertEqual(len(starts), 2)
                self.assertLess(starts[0], .5)
                self.assertGreater(starts[1], 2.25)

    def test_tail_guard_distinguishes_button_from_screen_touch(self):
        for pad,strokes in (("5",2), ("A5",1)):
            plan,env = self.play(f"(150){{#1.1}}1-5[2.0],{pad}")
            self.assertEqual(env.counts["CRITICAL"], len(env.notes))
            self.assertEqual(sum(b[3] in (SLIDE,PALM) and not a[3] for row in plan.tracks
                                 for a,b in zip(row,row[1:])), strokes)

    def test_close_touches_use_one_real_grip_even_when_staggered(self):
        for key in range(1,9):
            for gap in (0, .05, .09):
                with self.subTest(key=key,gap=gap):
                    body = f"D{key}/E{key}" if not gap else f"{{#{gap}}}D{key},E{key}"
                    plan, env = self.play("(150)"+body)
                    self.assertEqual(env.counts["CRITICAL"], 2)
                    self.assertEqual(sum(any(k for *_,k in row) for row in plan.tracks), 1)
                    self.assertTrue(any({f"D{key}",f"E{key}"} <= set(held)
                                        for _,held in plan.actions))
                    self.assertEqual(len({r["ms"] for r in env.results}), 1)

    def test_slide_takes_touch_at_launch_turn_or_exit(self):
        for start in range(1,9):
            end = (start+3)%8+1
            for body in (f"(160){{4}}{start}v{start%8+1}[.20],A{start}",
                         f"(150){{#0.62}}{start}-{end}-{start}[.44],A{end}",
                         f"(150){{#0.81}}{start}-{end}[.46],A{end}"):
                with self.subTest(body=body):
                    plan, env = self.play(body)
                    self.assertEqual(env.counts["CRITICAL"],len(env.notes))
                    self.assertEqual({k for row in plan.tracks for *_,k in row if k},{TAP,SLIDE})
                    self.assertEqual(sum(bool(k) and not prev[3] for row in plan.tracks
                                         for prev,(_,_,_,k) in zip(row,row[1:])),2)
                    i = next(i for i,n in enumerate(env.notes) if n.kind=="touch")
                    t = env.notes[i].t+env.states[i].dt
                    self.assertTrue(any(abs(at-t)<.001 and env.notes[i].zone in held
                                        for at,held in plan.actions))

    def test_carried_touch_leaves_the_other_hand_for_a_key(self):
        plan, env = self.play("(160){4}7v4[.20],A7/2")
        self.assertEqual(env.counts["CRITICAL"],4)
        self.assertTrue(any(abs(t-375)<1 and "A7" in pads and {"A2","K2"}.intersection(pads)
                            for t,pads in plan.actions))
        self.assertFalse(any(k==TOUCH for row in plan.tracks for *_,k in row))

    def test_slide_opens_only_to_reach_nearby_touches_then_closes_before_exit(self):
        for tail,grips in (("[.64],A1/E1", [SLIDE,FINGERS,SLIDE]),
                           ("[.6],D1/E1", [PALM,SLIDE]),
                           ("[.6],A1/E1/D1", [PALM,SLIDE])):
            with self.subTest(tail=tail):
                plan,env = self.play("(150){4}1-5"+tail)
                self.assertEqual(env.counts["CRITICAL"],len(env.notes))
                # Exactly one landing for the head, one continuous slide.
                parts = [[k for k,_ in groupby(row,key=lambda p:p[3])]
                         for row in plan.tracks if any(k for *_,k in row)]
                self.assertEqual(parts,[[0,TAP,0,*grips,0]])
                state = next(s for n,s in zip(env.notes,env.states) if n.paths)
                self.assertLess(abs(state.dt),45)
                self.assertFalse(any(pad.startswith("K") for t,pads in plan.actions
                                     if t>=400 for pad in pads))

    def test_finger_can_sweep_along_touch_only_lines_without_restriking(self):
        for path in ("A1,A2,A3,A4", "A1,B1,C,B5,A5"):
            with self.subTest(path=path):
                plan,env = self.play("(150){#0.125}"+path)
                self.assertEqual(env.counts["CRITICAL"],len(env.notes))
                self.assertEqual([k for row in plan.tracks for k,_ in
                                  groupby(row,key=lambda p:p[3]) if k],[TOUCH])
                seen = [(pad,round(t,3)) for (_,prev),(t,pads) in
                        zip([(None,[])]+plan.actions,plan.actions) for pad in pads if pad not in prev]
                for n,s in zip(env.notes,env.states):
                    self.assertIn((n.zone,round(n.t+s.dt,3)),seen)

    def test_rail_contact_cannot_replace_a_sustain_or_a_second_press(self):
        for tail,kind in (("A7h[.85]",HOLD), ("A7,A7",TOUCH), ("A6",TOUCH)):
            with self.subTest(tail=tail):
                plan, env = self.play("(150){#0.4}7v4[.2],"+tail)
                self.assertEqual(env.counts["CRITICAL"],len(env.notes))
                self.assertTrue(any(k==kind for row in plan.tracks for *_,k in row))
                if kind==HOLD:
                    self.assertEqual(env.states[-1].lost,0)
                elif tail=="A7,A7":
                    self.assertEqual(sum("A7" in pads and "A7" not in old for (_,old),(t,pads)
                                         in zip(plan.actions,plan.actions[1:]) if t>300),2)

    def test_fixed_assignment_cleanup_keeps_a_later_strike_on_the_same_pad(self):
        # Force the initial split to include a second hand at the launch.
        with patch("orbit.rail_brushes.slide_touches",lambda seq:set()), \
             patch("orbit.touch_strokes.candidates",lambda seq:[]):
            plan,env = self.play("(160){4}7v4[.20],A7,A7")
            self.assertEqual(env.counts["CRITICAL"],len(env.notes))
            landings = [b[0] for row in plan.tracks for a,b in zip(row,row[1:])
                        if not a[3] and b[3]==TOUCH]
            self.assertEqual(len(landings),1)
            self.assertAlmostEqual(landings[0],.750,places=3)

    def test_touch_majority_stays_local_and_distant_pairs_need_both_hands(self):
        plan,env = self.play("(150)B1/B2/B3/B4/B5")
        self.assertEqual(env.counts["CRITICAL"], 5)
        self.assertEqual(sum(any(k for *_,k in row) for row in plan.tracks), 1)
        self.assertEqual(max(len(set(held) & {f"B{j}" for j in range(1,6)})
                             for t,held in plan.actions), 3)
        for body in ("A1/A5","D1/E1/D5/E5"):
            plan,env = self.play("(150)"+body)
            self.assertEqual(env.counts["CRITICAL"],len(env.notes))
            self.assertTrue(all(any(k for *_,k in row) for row in plan.tracks))

    def test_adjacent_touch_seams_then_delayed_rim_slide(self):
        plan,env = self.play("(160){4}8>7[1.875]/7,,D7/E7,D8/E8,D1/E1,D2/E2,D3/E3,D4/E4")
        starts = [b[0] for row in plan.tracks for a,b in zip(row,row[1:])
                  if not a[3] and b[3]==SLIDE]
        self.assertGreater(min(starts),1.17)
        for at,key in ((.75,7),(1.125,8),(1.5,1)):
            self.assertEqual(sum(any(k==PALM and abs(t-at)<.017 for t,x,y,k in row)
                                 for row in plan.tracks),1)
            self.assertTrue(any(abs(t-at*1000)<17 and {f"D{key}",f"E{key}"} <= set(held)
                                for t,held in plan.actions))
        self.assertFalse(any("A7" in held for t,held in plan.actions if 500<t<1900))
        self.assertEqual(env.counts["CRITICAL"],len(env.notes))

    def test_two_separated_pairs_land_once_on_each_side(self):
        for i in range(1,5):
            j = i+4
            plan, env = self.play(f"(162)D{i}/E{i}/D{j}/E{j}")
            self.assertEqual(env.counts["CRITICAL"],4)
            self.assertTrue(all(any(k==PALM for *_,k in row) for row in plan.tracks))
            self.assertEqual(len(plan.actions),2)
            self.assertTrue({f"D{i}",f"E{i}",f"D{j}",f"E{j}"} <= set(plan.actions[0][1]))

    def test_crossing_during_a_stationary_hold_is_counted_on_either_hand(self):
        from orbit.rail_brushes import effort
        for side in (-1,1):
            anchor = [(0.,0.,0.,TAP),(2.,0.,0.,0)]
            press = [(.3,.48*side,0.,0),(.6,-.1*side,0.,PALM),(.65,-.1*side,0.,0)]
            tracks = [anchor,press] if side==1 else [press,anchor]
            _,crowd,close = effort(tracks,.4,.8)
            self.assertAlmostEqual(crowd,.05)
            self.assertAlmostEqual(close,.05)

    def test_contacts_can_prep_two_loops_without_tracing_two_circles(self):
        for body in ("8p6[5.3]/4p2[5.3]", "7pp2[1.37]/3pp6[1.37]",
                     "7p6[2.1]/2q3[2.1]", "8qq5[1.62]/1pp4[1.62]"):
            with self.subTest(body=body):
                plan,env = self.play("(160)"+body)
                self.assertEqual(env.counts["CRITICAL"],len(env.notes))
                for row in plan.tracks:
                    self.assertTrue(any(k==PALM for t,x,y,k in row))
                    self.assertTrue(any(k==SLIDE for t,x,y,k in row))
                for n,s in zip(env.notes,env.states):
                    if n.paths:
                        self.assertEqual(s.cursors,[len(n.paths[0])])
                        self.assertLess(abs(s.dt),25)

    def test_reuse_a_rim_sweep_instead_of_triggering_a_skipped_exit(self):
        plan,env = self.play("(150){#0.028}1>7[3.8]/8<2[3.8],27,36,45")
        self.assertFalse(any(k and .2<t<3.4 for row in plan.tracks for t,x,y,k in row))
        for skip in (True,False):
            e = Env(env.chart, skip=skip)
            Stream(plan.actions).play(e,e.stop)
            self.assertEqual(e.counts["CRITICAL"],len(e.notes))

    def test_well_scoring_fans_use_both_hands_and_finish_every_lane(self):
        for key in range(1,9):
            for duration in (0.19, .5, 1.5, 3.5):
                with self.subTest(key=key, duration=duration):
                    plan,env = self.play(f"(150){key}w{(key+3)%8+1}[{duration}]")
                    self.assertTrue(all(any(k==PALM for _,_,_,k in row) for row in plan.tracks))
                    self.assertEqual(env.states[-1].cursors, [4,4,4])
                    self.assertEqual(env.counts["CRITICAL"], len(env.notes))

    def test_adjacent_fans_share_the_middle_without_colliding(self):
        for key in range(1,9):
            for duration in (.207, 1.73):
                with self.subTest(key=key, duration=duration):
                    plan,env = self.play(f"(150){key}w{(key+3)%8+1}[{duration}]/"
                                         f"{key%8+1}w{(key+4)%8+1}[{duration}]")
                    self.assertEqual(env.counts["CRITICAL"], len(env.notes))
                    for state in env.states:
                        if state.cursors:
                            self.assertEqual(state.cursors, [4,4,4])
                    # The two paths meet at C, but each hand stays on its side.
                    for row in plan.tracks:
                        down = [p for p in row if p[3]==PALM]
                        self.assertTrue(down)
                        self.assertGreater(min(dist(p[1:3], (0,0)) for p in down), .24)

    def test_fan_finishes_even_when_default_would_award_good(self):
        body = "(180){4}1w5[8:1],1,37"
        with patch("orbit.gestures.refine", lambda chart,rows,plan,render: plan):
            _, base = self.play(body)
        self.assertEqual(base.counts["GOOD"], 1)
        _, env = self.play(body)
        self.assertEqual(env.counts["CRITICAL"], len(env.notes))

    def test_short_bends_visit_the_middle_gates_even_if_skipping_is_enabled(self):
        for body in ("1s5[0.140]", "1z5[0.140]", "1V37[0.140]", "7z3[0.110]"):
            with self.subTest(body=body):
                chart = "(150){4}"+body
                with patch("orbit.gestures.refine", lambda chart,rows,plan,render: plan):
                    _, before = self.play(chart, clear=False)
                self.assertEqual(before.counts["MISS"], 1)
                _, env = self.play(chart)
                self.assertEqual(env.counts["CRITICAL"], len(env.notes))

    def test_inside_edges_of_simultaneous_rails(self):
        for body in ("3-8[0.15]/4-7[0.15],{#0.0375}E4,C,E8",
                     "4-8[0.117]/8-4[0.117]", "3V58[0.194]/5V38[0.194]", "8q7[0.167]"):
            with self.subTest(body=body):
                self.play("(150){4}"+body)

    def test_two_placements_for_four_separate_holds(self):
        p, _ = self.play("(150)A1h[0.167]/E2h[0.167]/E3h[0.167]/A3h[0.167]")
        self.assertTrue(any({"A1","E2","E3","A3"} <= set(z) for t,z in p.actions))

    def test_brush_returns_to_sustain_centre_while_other_hand_holds_button(self):
        for side, key in (("B3/B4/E4", "7"), ("B6/B7/E7", "2")):
            with self.subTest(side=side):
                body = f"(150)Ch[1.4]/{side}/{key}h[1.4]"
                plan, env = self.play(body)
                self.assertEqual(env.counts["CRITICAL"], 5)
                hold = next(r for r in env.results if r["kind"] == "touchhold")
                self.assertEqual(hold["coverage"], 1.)
                for t in range(250, 1201, 10):
                    down = next(z for at,z in reversed(plan.actions) if at <= t)
                    self.assertTrue({"C", "K"+key} <= set(down))

    def test_wait_for_a_clean_centre_after_another_hand_passes(self):
        plan, env = self.play("(150){4}1-5[1.6],{#0.9},Ch[1.6]")
        hold = next(r for r in env.results if r["kind"] == "touchhold")
        self.assertEqual(hold["rank"], "CRITICAL")
        self.assertEqual(hold["coverage"], 1.)
        edges = [at for (u,prev),(at,now) in zip(plan.actions,plan.actions[1:])
                 if "C" not in prev and "C" in now]
        self.assertEqual(len(edges), 2)

    def test_neighbour_of_a_sustained_chord_gets_its_own_edge(self):
        p, _ = self.play("(150){4}B1h[1.7]/A1h[1.7]/E2h[1.7],{#0.0585}B4,B5,B6,B7,B8")
        self.assertTrue(any("B8" in z and t > 450 for t,z in p.actions))
        self.assertTrue(all({"B1","A1","E2"} <= set(z) for t,z in p.actions if 0 <= t < 1400))

    def test_leave_time_for_late_rail_early_touch_and_shared_exit(self):
        for body in ("(134){4}8<2[4:2],Ch[4:2]/B4/B5",
                     "(128){8}2<4[4:1],7<1[4:1]<6[4:2],,C",
                     "(180){4}5,3V57[4:2],5V71[4:2],7V13[4:2],1,,6"):
            with self.subTest(body=body):
                self.play(body)

    def test_same_score_cannot_hide_a_different_miss(self):
        chart = parse("(150){4}B1,B5")
        first, second = Env(chart), Env(chart)
        for i,env in enumerate((first,second)):
            n = chart.notes[i]
            Stream([(n.t,[n.zone]), (n.t+35,[])]).play(env, env.stop)
        self.assertEqual(first.achievement, second.achievement)
        self.assertFalse(preserves(first, second))

    def test_refinement_respects_explicit_planner_modes(self):
        chart = parse("(150)2q8[0.199]/6p8[0.199]")
        with patch("orbit.gestures.refine", side_effect=AssertionError):
            for flags in (dict(limit_motion=False), dict(limit_motion=True, lookahead=False)):
                plan_hands(chart, Env(chart).start, **flags)
