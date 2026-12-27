"""Player-side video imitation has no numerical or video dependencies."""
from dataclasses import replace
from math import dist
from unittest import TestCase
from unittest.mock import patch

from orbit.chart import parse
from orbit.engine import Env
from orbit.hands import MAX_SPEED, plan_hands
from orbit.imitation import DIM, contexts, predictions
from orbit.player import Session
from orbit.replay import Stream


class ImitationTests(TestCase):
    def test_context_is_local_and_player_independent(self):
        chart=parse("(180){8}3-7[0.7],2,1,6,8,5h[0.47],24,3,E")
        self.assertTrue(all(len(x)==DIM for _,x in contexts(chart)))
        a=list(predictions(chart))
        b=list(predictions(replace(chart,title="Unrelated",difficulty="6")))
        self.assertEqual(a,b)
        self.assertTrue(all(0<=p<=1 for _,p in a))
        self.assertEqual(len(a),9)

    def test_mirror_swaps_probabilities(self):
        a=parse("(180){8}3-7[0.7],2,1,6,8,5h[0.47],24,3,E")
        b=parse("(180){8}6-2[0.7],7,8,3,1,4h[0.47],75,6,E")
        for (_,p),(_,q) in zip(predictions(a),predictions(b),strict=True):
            self.assertAlmostEqual(p+q,1.,places=10)

    def test_video_network_assigns_keys_without_planner_labels(self):
        chart=parse("(120){8}1,4,6,8,2,7,4,3,E")
        e=Env(chart)
        with patch('orbit.hands.choose',side_effect=AssertionError("Unexpected teacher")):
            p=plan_hands(chart,e.start,video_hands=True)
        Stream(p.actions).play(e,e.stop)
        self.assertTrue(e.done and not e.down)
        self.assertEqual(e.counts["MISS"],0)
        self.assertEqual(len(p.tracks),2)
        for row in p.tracks:
            for a,b in zip(row,row[1:]):
                self.assertGreater(b[0],a[0])
                self.assertLessEqual(dist(a[1:3],b[1:3]),MAX_SPEED*1000*(b[0]-a[0])+.0001)

    def test_legacy_mode_is_unchanged_and_experiment_replays(self):
        with patch("orbit.imitation.predictions",side_effect=AssertionError("Not requested")):
            old=Session()
            old.reset("ai")
            self.assertFalse(old.info().get("videoHands"))
        session=Session(video_hands=True)
        session.reset("ai")
        self.assertTrue(session.info()["videoHands"])
        session.advance(session.env.stop)
        results=list(session.env.results)
        self.assertEqual(len(results),len(session.env.notes))
        session.reset("ai")
        session.advance(session.env.stop)
        self.assertEqual(results,session.env.results)
