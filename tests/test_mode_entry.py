"""Keep the hand planner's waiting UI independent of the song clock."""

import threading
import unittest
from unittest.mock import patch

from canvas_player import LocalPlayer
from orbit.player import Session


class ModeEntryTests(unittest.TestCase):
    def test_wait_for_hand_plan_and_reuse(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Needs Playwright and Edge")

        session = Session()
        handle = session.handle
        release = threading.Event()
        requests = []
        fail_plan = False

        def gated(msg):
            if msg["op"] == "restart" and msg["mode"] == "ai":
                requests.append(msg)
                if not release.wait(10) or fail_plan:
                    raise RuntimeError("test plan failed")
            return handle(msg)

        with (
            patch.object(session, "handle", gated),
            LocalPlayer(session) as server,
            sync_playwright() as pw,
            pw.chromium.launch(channel="msedge", headless=True, args=["--mute-audio"]) as browser,
        ):
            page = browser.new_page(reduced_motion="no-preference")
            page.set_default_timeout(7500)
            page.goto(server.url)
            page.wait_for_selector("#ai:enabled")
            ev = page.evaluate
            try:
                page.keyboard.press("F6")
                page.wait_for_selector("#handPreparation")
                page.keyboard.press("F6")  # Must not queue another request.
                self.assertTrue(ev("$('ai').ariaBusy==='true' && $('play').disabled && !playing"))
                self.assertEqual(ev("+$('planNotes').textContent"), ev("chart.notes.length"))
                self.assertEqual(ev("$('planTitle').textContent"), ev("chart.title"))
                self.assertTrue(ev("$('planBars').getTotalLength() > 0"))
                self.assertEqual(ev("[$('ai').textContent.trim(),$('planMode').textContent]"), ["AI", "AI"])
                page.wait_for_function("""()=>state==='loading' &&
                    document.querySelector('.planArm').getAnimations().some(a=>a.currentTime>40)""")
                # The score panel sits outside the isolated playfield. The loading
                # screen must cover both even when portrait mode relocates the score.
                for width, height in [(1280, 720), (390, 844), (600, 320)]:
                    page.set_viewport_size({"width": width, "height": height})
                    page.wait_for_function("""() => {
                        const rect = sel => document.querySelector(sel).getBoundingClientRect();
                        const deck = rect('.planDeck'), copy = rect('.planCopy'), area = rect('#handPreparation');
                        const score = rect('#achievementValue');
                        const top = document.elementFromPoint(score.x + score.width/2, score.y + score.height/2);
                        return (!score.width || $('handPreparation').contains(top)) &&
                            (deck.left >= copy.right || deck.bottom <= copy.top) &&
                            Math.min(deck.top, copy.top) >= area.top && Math.max(deck.bottom, copy.bottom) <= area.bottom &&
                            rect('.planMeter svg').width > 0;
                    }""", timeout=1500)
                page.set_viewport_size({"width": 1280, "height": 720})
            finally:
                release.set()
            page.wait_for_selector("#ai[aria-pressed=true]:enabled")
            self.assertEqual(ev("[state,playing,$('handPreparation').hidden,$('ai').ariaBusy]"),
                             ["ready", False, True, None])
            self.assertEqual(len(requests), 1)
            page.keyboard.press("Tab")
            page.wait_for_selector("#auto[aria-pressed=true]:enabled")
            page.keyboard.press("Tab")
            page.wait_for_selector("#manual[aria-pressed=true]:enabled")
            page.click("#play")
            page.wait_for_function("()=>playing")
            page.click("#ai")
            page.wait_for_selector("#ai[aria-pressed=true]:enabled")
            self.assertTrue(requests[-1].get("reuseHands"))
            self.assertTrue(ev("playing && $('handPreparation').hidden"))

            # A changed planning preference invalidates the previous plan.
            # Classic and reduced motion must still provide visible status.
            page.click("#auto")
            page.wait_for_selector("#auto[aria-pressed=true]:enabled")
            page.emulate_media(reduced_motion="reduce")
            ev("""()=>{ $('uiTheme').value='classic'; $('jackStyle').value='outer'; configure(); }""")
            fail_plan = True
            release.clear()
            try:
                page.click("#ai")
                page.wait_for_selector("#handPreparation")
                self.assertEqual(ev("$('handPreparation').getAnimations({subtree:true}).length"), 0)
            finally:
                release.set()
            page.wait_for_selector("#ai:enabled")
            self.assertIn("test plan failed", ev("$('notice').textContent"))
            self.assertEqual(ev("[mode,state,$('handPreparation').hidden,$('ai').ariaBusy]"),
                             ["auto", "paused", True, None])
            fail_plan = False
            page.click("#ai")
            page.wait_for_selector("#ai[aria-pressed=true]:enabled")
            self.assertTrue(ev("!playing && $('handPreparation').hidden"))
