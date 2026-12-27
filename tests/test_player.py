"""Check the renderer bridge, including an optional end-to-end Edge test."""

import base64
import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from canvas_player import LocalPlayer
from orbit.chart import parse
from orbit.engine import Env
from orbit.player import ROOT, Session, ai_hit_times, payload
from orbit.replay import load


@contextmanager
def temporary_library():
    # Match the resolved project ROOT and Session.choose even when TEMP uses an 8.3 alias.
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp).resolve()


class PlayerTests(unittest.TestCase):
    def setUp(self):
        self.s = Session()

    def test_clock_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "maidata.txt"
            for value, expected in [(None, 4), (" 7 ", 7), ("0", 0), ("-1", 4), ("oops", 4)]:
                with self.subTest(value=value):
                    marker = "" if value is None else f"&clock_count={value}\n"
                    path.write_text(f"&title=Count\n{marker}&inote_5=(180)1,E", encoding="utf8")
                    self.s.choose(path)
                    self.assertEqual(self.s.data["clockCount"], expected)

    def test_beat_guide_tracks_meter_and_keeps_phase(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Needs Playwright and Edge")
        with temporary_library() as root, sync_playwright() as pw:
            path = root / "maidata.txt"
            path.write_text("&title=Meter\n&clock_count=7\n&meter=4/4\n"
                            "&meter_5=3/4,3:6/8,6:5/4\n&inote_5=(120){8}1,,2,(60)3,,,,4,E",
                            encoding="utf8")
            session = Session(path, 5)
            self.assertEqual(session.data["clockCount"], 7)
            self.assertEqual(session.data["meters"], [(0, 3, 4), (3, 6, 8), (6, 5, 4)])
            with (LocalPlayer(session, root / "prefs.json") as server,
                  pw.chromium.launch(channel="msedge", headless=True) as browser):
                page = browser.new_page(reduced_motion="no-preference")
                page.goto(server.url)
                page.wait_for_function("()=>typeof state!=='undefined' && state==='ready'")
                ev = page.evaluate
                ev("restart('auto',.4,false)")
                # The BPM change at 0.75s is halfway through a beat. Seeking
                # backwards must restore both the earlier meter and the phase.
                self.assertEqual(ev("""()=>[0,.75,1.25,2.25,2.75,4.75,5.25,.75].map(t=>{
                    OrbitUI.frame(chart.beatAt(t));
                    const strip=$('beatIndex'), items=Array.from(strip.children);
                    return [items.length,items.findIndex(el=>el.classList.contains('on'))+1];
                })"""), [[3,1],[3,2],[3,3],[6,1],[6,2],[6,6],[5,1],[3,2]])
                # Unaccented ticks give no evidence for a bar length. A count-in
                # of six by itself should not force a six-beat grouping.
                self.assertEqual(ev("""()=>{
                    const guide=(period,clockCount)=>{
                        const notes=[];
                        for(let i=0;i<84;i++){
                            notes.push({kind:"tap",t:i/2});
                            if(period&&i%period===0)notes.push({kind:"hold",t:i/2});
                        }
                        return OrbitUI.beatGuide({notes,bpm:[[0,120]],clockCount})(2).count;
                    };
                    return [guide(0,6),guide(3,6),guide(5,6),guide(7,7),guide(4,4)];
                }"""), [0,6,5,7,4])
            path.write_text("&meter=4/4,8:0/4\n&inote_5=(120)1,E", encoding="utf8")
            session.choose(path, 5)
            self.assertEqual(session.data["meters"], [])

    def test_catalog_refresh(self):
        from unittest.mock import patch

        with temporary_library() as root, patch("orbit.player.ROOT", root):
            session = Session()
            folder = root / "charts" / "A song"
            folder.mkdir(parents=True)
            path = folder / "maidata.txt"
            path.write_text(
                "&title=Example\n&artist=Artist\n&des=Alice\n&des_5=Bob\n&version=GreeN PLUS\n"
                "&lv_4=10\n&lv_5=13+\n&inote_4=(120)1,E\n&inote_5=(120)2,E\n&inote_6=\n",
                encoding="utf8",
            )
            audio = folder / "Track.FLAC"
            audio.write_bytes(b"fLaC")
            entries = session.handle({"op": "catalog"})["entries"]
            self.assertEqual(entries[0]["format"], "FLAC")
            self.assertEqual(entries[0]["version"], "GreeN PLUS")
            self.assertEqual(entries[0]["ratings"], {"4": "10", "5": "13+"})
            self.assertEqual(entries[0]["designers"], {"4": "Alice", "5": "Bob"})
            self.assertEqual(session.library[session.data["song"]], session.path)
            chart = session.handle({"op": "song", "id": 0, "level": "4"})["chart"]
            self.assertEqual((chart["title"], chart["level"]), ("Example", "4"))
            self.assertEqual(session.audio, audio)
            audio.rename(folder / "different name.opus")
            path.write_text("&title=Edited\n&versionid=3\n&inote_5=(120)1,E", encoding="utf8")
            item = session.handle({"op": "catalog", "refresh": True})["entries"][0]
            self.assertEqual((item["title"], item["format"]), ("Edited", "OPUS"))
            self.assertEqual(item["version"], "")

    def test_index_is_persistent_until_manual_refresh(self):
        from unittest.mock import patch

        with temporary_library() as root, patch("orbit.player.ROOT", root):
            song = root / "charts" / "One" / "maidata.txt"
            song.parent.mkdir(parents=True)
            song.write_text("&title=First\n&lv_5=14\n&inote_5=(120)1,E", encoding="utf8")
            cover = song.with_name("bg.jpg")
            cover.touch()
            initial = Session().handle({"op": "catalog"})
            index = root / "library-index.json"
            self.assertTrue(index.is_file())
            self.assertNotIn(str(root), index.read_text(encoding="utf8"))
            new = root / "charts" / "Two" / "maidata.txt"
            new.parent.mkdir()
            new.write_text("&title=New\n&lv_5=13\n&inote_5=(160)2,E", encoding="utf8")
            song.unlink()
            with patch.object(Session, "scan", side_effect=AssertionError("unexpected rescan")):
                s = Session()
                self.assertEqual(s.handle({"op": "catalog"}), initial)
                self.assertEqual(s.covers["0"], cover)
            refreshed = s.handle({"op": "catalog", "refresh": True})
            self.assertEqual(refreshed["entries"][0]["title"], "New")
            self.assertEqual(len(refreshed["entries"]), 2)
            self.assertNotIn("0", s.covers)
            self.assertEqual(Session().handle({"op": "catalog"}), refreshed)
            index.write_text("{", encoding="utf8")
            self.assertEqual(Session().handle({"op": "catalog"}), refreshed)
            self.assertEqual(
                json.loads(index.read_text(encoding="utf8"))["songs"][0]["folder"], "Two"
            )

    def test_recent_difficulty_and_order(self):
        from unittest.mock import patch

        with (
            temporary_library() as root,
            patch("orbit.player.ROOT", root),
            patch("canvas_player.ROOT", root),
        ):
            path = root / "charts" / "Same" / "maidata.txt"
            path.parent.mkdir(parents=True)
            path.write_text(
                "&title=Song\n&lv_5=13\n&lv_6=14\n&inote_5=(120)1,E\n&inote_6=(120)2,E",
                encoding="utf8",
            )
            settings = root / "prefs.json"
            with LocalPlayer(Session(), settings) as srv:
                for level in ("5", "6", "5"):
                    srv.session.choose(path, level)
                    srv.remember_song()
                self.assertEqual([r["level"] for r in srv.recent_songs()], ["5", "6"])
            with LocalPlayer(Session(), settings) as srv:
                self.assertEqual([r["level"] for r in srv.landing_data()["recent"]], ["5", "6"])
                for i in range(13):
                    external = root / f"custom{i}.simai"
                    external.write_text("(120)1,E", encoding="utf8")
                    srv.session.choose(external)
                    srv.remember_song()
                cards = srv.landing_data()["recent"]
                self.assertEqual(len(cards), 12)
                self.assertEqual(srv.external_cards[cards[0]["external"]][0], external)

    def test_extra_charts(self):
        with temporary_library() as folder:
            main = folder / "maidata.txt"
            extra = folder / "extra-charts"
            extra.mkdir()
            main.write_text("&title=New\n&des_5=New\n&lv_5=13.6\n&inote_5=(120)1,E", encoding="utf8")
            (extra / "maidata.txt").write_text(
                "&title=Old\n&des=Old\n&lv_4=10\n&inote_4=(120)2,E\n&inote_5=(120)3,E",
                encoding="utf8",
            )
            (folder / "track.ogg").touch()
            (extra / "track.mp3").touch()
            session = Session(main)
            self.assertEqual(session.data["levels"], {"4": "10", "5": "13.6"})
            self.assertEqual(session.data["des"], "New")
            session.choose(main, 4)
            self.assertEqual(session.audio, extra / "track.mp3")
            self.assertEqual(session.data["des"], "Old")
            session.choose(main, 5)
            self.assertEqual(session.audio, folder / "track.ogg")
            self.assertEqual(session.data["des"], "New")

    def test_sound_flags(self):
        notes = payload(Env(parse("(120){4}1b-5[2:1],2-6b[2:1],3x-7[2:1]b,Ch[4:1]f,Chf[4:1],B1f,E")))[
            "notes"
        ]
        self.assertEqual(
            [(n["kind"], n["br"], n["ex"]) for n in notes[:6]],
            [
                ("star", True, False),
                ("slide", False, False),
                ("star", False, False),
                ("slide", True, False),
                ("star", False, True),
                ("slide", True, False),
            ],
        )
        self.assertTrue(all(n["firework"] for n in notes[6:]))

    def test_star_motion_time(self):
        def spin(word):
            return parse("(120){4}" + word + ",E").notes[0].star_dps

        # 19 visible arrows + 1 unit, with MajdataPlay's velocity normalization.
        self.assertAlmostEqual(spin("1-5[0.25##1]"), 185.1395256002)
        self.assertEqual(spin("1-5[0.25##1]"), spin("1-5[1.5##1]"))
        self.assertEqual(spin("1-5[0.5]"), 2 * spin("1-5[1]"))
        self.assertEqual(spin("1w5[1]"), spin("1-5[1]"))
        self.assertEqual(spin("1-5[0.05]"), 1080)
        self.assertLess(spin("1-3[1]"), spin("1-5[1]"))
        self.assertEqual(spin("1>2[1]"), spin("5<6[1]"))
        self.assertEqual(spin("1p7[1]"), spin("1q3[1]"))

    def test_star_ownership(self):
        def spin(word):
            return parse("(120){4}" + word + ",E").notes[0].star_dps

        self.assertEqual(spin("1-3[1]*-5[0.1]"), spin("1-3[1]"))
        self.assertEqual(spin("1-3[0.25]-5[1.75]"), spin("1-3-5[2]"))
        self.assertAlmostEqual(spin("1-3-5[2]"), (14 + 13 + 1) * 9.25697628001 / 2)
        self.assertIsNone(spin("1@-5[1]"))
        self.assertIsNone(spin("1/1?-5[1]"))
        self.assertEqual(spin("1$"), 0)
        self.assertEqual(spin("1$$"), 440)

    def test_ai_sound_times_use_actual_hits_and_silent_misses(self):
        from orbit.replay import demo

        chart = parse("(120){4}1,3h[.9],2x,4b,B3,Chf[.75],,6!-2[.4]b,E")
        actions = [(15, ["K1"]), (45, []), (483, ["K3"]), (1400, []),
                   (1980, ["B3"]), (2030, []), (2540, ["C"]), (3251, [])]
        self.assertEqual(ai_hit_times(chart, actions), [
            [.015, .015], [.483, 1.4], [None, None], [None, None],
            [1.98, 1.98], [2.54, 3.25], [None, None]])
        # A BREAK slide is judged at its last sensor, before the drawn path ends.
        times = ai_hit_times(chart, demo(chart))
        self.assertEqual(times[-1], [None, chart.notes[-1].target / 1000])
        self.assertLess(times[-1][1], chart.notes[-1].end / 1000)

    def test_manual_hold(self):
        s = self.s
        r = s.handle({"op": "restart", "mode": "manual", "t": 2.8})
        self.assertTrue(all(e[1] == 7 for e in r["events"]))
        r = s.handle({"op": "tick", "t": 2.8, "held": ["K4"]})
        self.assertEqual(r["heads"], [[6, 0, 2.8]])
        s.advance(2830, [])
        r = s.advance(3800)
        self.assertEqual(r["events"][0][1], 6)
        self.assertEqual(r["events"][0][2:4], [2.8, 3.8])

    def test_manual_seek(self):
        s = self.s
        s.reset("manual")
        s.advance(800, ["K1"])
        s.advance(830, [])
        s.advance(1300, ["K8"])
        self.assertEqual(s.env.combo, 2)
        back = s.handle({"op": "seek", "t": 1.0})
        self.assertEqual(back["combo"], 1)
        self.assertFalse(s.env.down)
        self.assertEqual(s.env.log, [(800, ["K1"]), (830, [])])
        s.advance(1300, ["K8"])
        forward = s.handle({"op": "seek", "t": 1.5})
        self.assertEqual(forward["combo"], 2)
        self.assertFalse(s.env.down)

    def test_replay(self):
        s = self.s
        s.replay = load(s.env, ROOT / "replays/sample.json")
        demo = s.handle({"op": "restart", "mode": "auto", "t": s.data["duration"]})
        replay = s.handle({"op": "restart", "mode": "replay", "t": s.data["duration"]})
        self.assertEqual(demo["events"], replay["events"])
        self.assertEqual(replay["combo"], 67)

    def test_geometry(self):
        data = self.s.data
        self.assertEqual(data["approx"], [])
        self.assertEqual(len(data["paths"]["1w5"]), 3)
        for paths in data["paths"].values():
            for path in paths:
                self.assertGreater(len(path), 9)
        self.assertTrue(any(n["kind"] == "star" for n in data["notes"]))
        self.assertEqual(data["ceiling"], 101)
        self.assertEqual(payload(Env(parse("1,1")))["ceiling"], 100)

    def test_slide_sections(self):
        data = payload(Env(parse("(120){4}1-5[8],1w5[8],1pp5[8],E")))
        sections = data["railSections"]
        straight = sections["1-5"]
        self.assertEqual([count for _, count in straight], [3, 7, 12, 15, 19])
        self.assertEqual([t for t, _ in straight[:3]], [0.2, 0.38, 0.66])
        self.assertEqual([count for _, count in sections["1w5"]], [2, 5, 8, 11])
        # The middle Wi-Fi lane reaches B1 at .192, the outside lanes at .31.
        self.assertAlmostEqual(sections["1w5"][0][0], 0.31)
        for steps in sections.values():
            self.assertEqual(steps[-1][0], 1)
            for (t, a), (u, b) in zip(steps, steps[1:]):
                self.assertLess(t, u)
                self.assertLess(a, b)

    def test_canvas_pixels(self):
        from importlib.util import find_spec

        from orbit.canvas_pixels import CanvasPixels

        if not find_spec("playwright"):
            self.skipTest("Needs Playwright")
        env = self.s.env
        with CanvasPixels(160) as camera:
            env.advance(800)
            before = camera.capture(env)
            self.assertEqual(len(before), 160 * 160 * 3)
            env.advance(800, ["K1"])
            env.advance(840)
            after = camera.capture(env)
            self.assertNotEqual(before, after)
            camera.options["judgeText"] = True
            self.assertNotEqual(after, camera.capture(env))
            camera.options["judgeText"] = False
            self.assertEqual(after, camera.capture(env))
            self.assertEqual(env.combo, 1)
            self.assertEqual(env.time, 840)
            env.reset()
            env.advance(800)
            self.assertEqual(camera.capture(env), before)

    def test_legacy_speed_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prefs.json"
            path.write_text('{"flow":6,"touch":0,"volume":72}', encoding="utf8")
            with LocalPlayer(self.s, path) as server:
                self.assertEqual(server.read_settings(), {"flow": 8, "touch": 7.5, "volume": 72})
                path.write_text('{"flow":6,"touch":0,"settingsVersion":2}', encoding="utf8")
                self.assertEqual(server.read_settings(), {"flow": 6, "touch": 0})

    def test_recent_plans_follow_chart_edits_and_difficulty(self):
        from unittest.mock import patch
        from orbit.hands import plan_hands

        with temporary_library() as folder, patch("orbit.hands.plan_hands", wraps=plan_hands) as compute:
            path = folder / "chart.txt"
            source = "&title=test\n&lv_5=14\n&lv_4=11\n&inote_5=(130)1,2,3,E\n&inote_4=(130)2,1,E"
            path.write_text(source, encoding="utf8")
            s = Session(path, 5)
            s.reset("ai")
            first, sounds = s.ai_plan, s.ai_hits
            s.advance(s.env.stop)
            s.choose(path, 4)
            s.reset("ai")
            self.assertEqual(len(s.ai_hits), 2)
            s.choose(path, 5)
            self.assertIsNone(s.ai_plan)
            s.reset("ai")
            self.assertIs(s.ai_plan, first)
            self.assertIs(s.ai_hits, sounds)
            self.assertEqual(compute.call_count, 2)
            self.assertEqual(s.env.results, [])
            path.write_text(source.replace("1,2,3", "1,2,4"), encoding="utf8")
            s.choose(path, 5)
            s.reset("ai")
            self.assertIsNot(s.ai_plan, first)
            self.assertEqual(compute.call_count, 3)
            s.reset("ai", jack_style="outer")
            s.reset("ai", jack_style="inner")
            self.assertEqual(compute.call_count, 5)
            path.write_text(source, encoding="utf8")
            s.choose(path, 4)
            s.reset("ai")
            self.assertEqual(compute.call_count, 6)

    def test_centre_setting(self):
        values = {
            "flow": 8,
            "touch": 7.5,
            "size": 1,
            "brightness": 15,
            "volume": 80,
            "center": "down",
            "labels": False,
            "zones": False,
            "rotate": True,
            "keys": False,
            "sfx": True,
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prefs.json"
            with LocalPlayer(self.s, path) as server:
                self.assertEqual(server.save_settings(values), {})
                self.assertEqual(server.read_settings()["center"], "down")
                self.assertTrue(server.read_settings()["countIn"])
                self.assertTrue(server.read_settings()["limitMotion"])
                self.assertFalse(server.read_settings()["handTrails"])
                self.assertTrue(server.read_settings()["visualFX"])
                server.save_settings({**values, "visualFX": False})
                with self.assertRaises(ValueError):
                    server.save_settings({**values, "visualFX": 1})
                server.save_settings({**values, "handTrails": True})
                with self.assertRaises(ValueError):
                    server.save_settings({**values, "handTrails": 1})
                self.assertEqual(server.read_settings()["uiTheme"], "industry")
                self.assertEqual(server.read_settings()["noteSkin"], "maiverse")
                server.save_settings({**values, "noteSkin": "classic"})
                self.assertEqual(server.read_settings()["noteSkin"], "classic")
                with self.assertRaises(ValueError):
                    server.save_settings({**values, "noteSkin": "unknown"})
                self.assertEqual(server.read_settings()["hitLayer"], "all")
                server.save_settings({**values, "hitLayer": "judge"})
                with self.assertRaises(ValueError):
                    server.save_settings({**values, "hitLayer": "invalid"})
                server.save_settings({**values, "uiTheme": "classic"})
                self.assertEqual(server.read_settings()["hitLayer"], "judge")
                with self.assertRaises(ValueError):
                    server.save_settings({**values, "uiTheme": "unknown"})
                server.save_settings({**values, "limitMotion": False})
                self.assertEqual(server.read_settings()["uiTheme"], "classic")
                with self.assertRaises(ValueError):
                    server.save_settings({**values, "limitMotion": "false"})
                self.assertEqual(server.read_settings()["speed"], 1)
                self.assertEqual(server.read_settings()["slideTiming"], 0.1)
                server.save_settings({**values, "slideTiming": -0.2})
                with self.assertRaises(ValueError):
                    server.save_settings({**values, "slideTiming": 1.1})
                server.save_settings({**values, "speed": 1.25})
                self.assertEqual(server.read_settings()["slideTiming"], -0.2)
                with self.assertRaises(ValueError):
                    server.save_settings({**values, "speed": 3})
                server.save_settings({**values, "countIn": False})
                server.save_settings(values)
                self.assertFalse(server.read_settings()["countIn"])
                self.assertFalse(server.read_settings()["limitMotion"])
                self.assertTrue(server.read_settings()["handTrails"])
                self.assertFalse(server.read_settings()["visualFX"])
                self.assertEqual(server.read_settings()["speed"], 1.25)
                self.assertEqual(json.loads(path.read_text(encoding="utf8"))["settingsVersion"], 3)
                with self.assertRaises(ValueError):
                    server.save_settings({**values, "center": "sideways"})
                with self.assertRaises(ValueError):
                    server.save_settings({k: v for k, v in values.items() if k != "center"})
                self.assertEqual(json.loads(path.read_text(encoding="utf8"))["center"], "down")

    def test_settings_merge_keeps_unrelated_mixer_changes(self):
        from copy import deepcopy
        from canvas_player import CHANNELS

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prefs.json"
            with LocalPlayer(self.s, path) as server:
                server.save_settings(
                    dict(
                        flow=8,
                        touch=7.5,
                        size=1,
                        brightness=15,
                        volume=80,
                        center="combo",
                        labels=False,
                        zones=False,
                        rotate=True,
                        keys=False,
                        sfx=True,
                        channels={k: {"enabled": True, "volume": 100} for k in CHANNELS},
                    )
                )
                old = server.read_settings()
                first = deepcopy(old)
                first["channels"]["firework"]["volume"] = 58
                server.save_settings(first, previous=old)
                second = deepcopy(old)
                second["brightness"] = 30
                second["channels"]["firework"]["enabled"] = False
                server.save_settings(second, previous=old)
                saved = server.read_settings()
                self.assertEqual(saved["channels"]["firework"], {"volume": 58, "enabled": False})
                self.assertEqual(saved["brightness"], 30)

    def test_library_import_and_retired_replay_menu(self):
        from unittest.mock import patch

        try:
            from playwright.sync_api import sync_playwright
            from tkinter import filedialog
        except ImportError:
            self.skipTest("Needs Playwright, Edge and Tk")

        with temporary_library() as root, sync_playwright() as pw:
            for i in range(16):
                folder = root / "charts" / f"Song {i:02}"
                folder.mkdir(parents=True)
                (folder / "maidata.txt").write_text(
                    f"&title=Song {i:02}\n&lv_5=14\n&inote_5=(120)1,E", encoding="utf8"
                )
            external = root / "new.simai"
            external.write_text("&title=Imported\n&lv_5=14\n&inote_5=(120)1,E", encoding="utf8")
            with patch("orbit.player.ROOT", root):
                session = Session()
            with (
                LocalPlayer(session, root / "prefs.json", landing=True) as server,
                patch("canvas_player.ROOT", root),
                patch("tkinter.Tk"),
                patch.object(filedialog, "askopenfilename", side_effect=["", "", str(external)]) as select,
                pw.chromium.launch(channel="msedge", headless=True) as browser,
            ):
                page = browser.new_page(reduced_motion="reduce")
                page.set_default_timeout(8000)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(server.url)
                page.click("#startImport")
                page.wait_for_selector("#landing:not([inert])")
                self.assertEqual(select.call_count, 1)
                page.click("#startLibrary")
                page.wait_for_selector("#picker:not([aria-busy]) .songRow")
                page.fill("#songQuery", "Song")
                page.evaluate("$('songList').scrollTop=230")
                scroll = page.evaluate("$('songList').scrollTop")
                self.assertGreater(scroll, 0)
                page.click("#picker .pickHeader #open")
                page.wait_for_selector("#picker:not([inert]) #open:enabled")
                self.assertEqual(select.call_count, 2)
                self.assertEqual(page.input_value("#songQuery"), "Song")
                self.assertEqual(page.evaluate("$('songList').scrollTop"), scroll)
                page.keyboard.press("F2")
                page.wait_for_selector("#bar")
                self.assertEqual(page.text_content("#title"), "Imported")
                self.assertFalse(page.is_visible("#picker"))
                self.assertFalse(page.locator("#top #open,#menu,#replays,#replay,#save").count())
                self.assertTrue(page.is_visible("#videoOpen"))
                page.evaluate("()=>{window.ops=[];send=async msg=>{ops.push(msg.op);return {}}}")
                page.keyboard.press("F3")
                page.keyboard.press("F4")
                self.assertEqual(page.evaluate("ops"), [])
                self.assertEqual(errors, [])

    def test_industry_dial_and_selection_motion(self):
        from unittest.mock import patch

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Needs Playwright and Edge")

        with temporary_library() as root, sync_playwright() as pw:
            icon = base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
            )
            for i in range(24):
                folder = root / "charts" / f"Song {i:02}"
                folder.mkdir(parents=True)
                (folder / "maidata.txt").write_text(
                    f"&title=Song {i:02}\n&lv_5=14\n&inote_5=(120)1,E", encoding="utf8"
                )
                (folder / "bg.png").write_bytes(icon)
            with patch("orbit.player.ROOT", root):
                session = Session()
            with (
                LocalPlayer(session, root / "prefs.json", landing=True) as server,
                patch("canvas_player.ROOT", root),
                pw.chromium.launch(channel="msedge", headless=True) as browser,
            ):
                page = browser.new_page(reduced_motion="no-preference")
                page.set_default_timeout(8500)
                # Record the start of short transitions even on low frame-rate machines.
                page.add_init_script("""
                    window.started = [];
                    const animateElement = Element.prototype.animate;
                    Element.prototype.animate = function(frames, opts) {
                        if(opts?.id)started.push([opts.id,this.id||this.className]);
                        return animateElement.call(this,frames,opts);
                    };
                """)
                page.goto(server.url)
                page.wait_for_selector("#landing")
                ev = page.evaluate
                ev("document.fonts.ready")
                page.wait_for_function("()=>$('ranges').width>300 && panel.hasAttribute('data-fx')")
                page.click("#startSettings")
                page.uncheck("#visualFX")
                self.assertFalse(page.is_visible("#terrain"))
                self.assertFalse(page.is_visible(".dialChart"))
                self.assertEqual(ev("$('drift').width"), 1)
                page.check("#visualFX")
                page.click("#done")
                page.wait_for_function("()=>$('drift').width>300")
                self.assertTrue(ev("Array.from(document.fonts).some(f=>f.family==='Outfit' && f.status==='loaded')"))
                self.assertEqual(ev("getComputedStyle(document.querySelector('.startHero h1')).fontWeight"), "675")
                # Labels and controls must share the display face and a CJK
                # sans fallback, including the inline SVG and native form fields.
                self.assertTrue(ev("""()=>{
                    const selectors=['.startHero h1','#instrument text','#startLibrary','#songQuery',
                        '#hitLayer','#prefs h3','#clock','#ai','#rateNumber','#resultRate','#resultRank'];
                    return selectors.every(s=>{
                        const family=getComputedStyle(document.querySelector(s)).fontFamily;
                        return family.startsWith('Outfit')&&family.includes('Noto Sans SC')
                            &&family.includes('Microsoft YaHei')&&family.endsWith('sans-serif');
                    });
                }"""))
                # The approved wordmark is outlined. System font substitution
                # must not change the proportions or swap in the classic title.
                self.assertEqual(page.title(), "MAIVERSE")
                self.assertTrue(ev("""async()=>{
                    const icon=new Image();
                    icon.src=document.querySelector('link[rel="icon"]').href;
                    await icon.decode();
                    return icon.naturalWidth>0;
                }"""))
                self.assertEqual(page.locator(".startHero h1").get_attribute("aria-label"), "MAIVERSE")
                self.assertEqual(page.locator(".startHero h1>span").text_content(), "MAIVERSE")
                self.assertEqual(page.locator("#instrument textPath").first.text_content(), "MAIVERSE")
                self.assertTrue(page.is_visible(".startHero h1 .wordmark"))
                self.assertFalse(page.is_visible(".startHero h1>span"))
                self.assertTrue(ev("""()=>{
                    const mark=document.querySelector('.startHero .wordmark');
                    const box=mark.getBoundingClientRect(), view=mark.viewBox.baseVal;
                    return mark.querySelectorAll('path').length===8
                        && Math.abs(box.width/box.height - 4832/960)<.005
                        && view.width===4832&&view.height===960;
                }"""))
                # As the face turns, the star should still meet the four
                # consecutive judgement points on the correct beats.
                self.assertTrue(page.is_visible(".dialChart"))
                self.assertTrue(ev("""()=>{
                    const star=document.querySelector(".dialStarFace");
                    const pins=document.querySelectorAll(".dialPin circle");
                    const trace=document.querySelector(".dialGuide").getAnimations()[0];
                    const at=e=>new DOMPoint(0,0).matrixTransform(e.getScreenCTM());
                    return pins.length===8 && [7,0,1,2].every((lane,i)=>{
                        trace.currentTime=trace.effect.getTiming().duration*(4+2*i)/16;
                        const pin=pins[lane];
                        const p=new DOMPoint(0,pin.cy.baseVal.value).matrixTransform(pin.getScreenCTM());
                        const s=at(star);
                        return Math.hypot(p.x-s.x,p.y-s.y)<.1;
                    });
                }"""))
                # At angle zero a misplaced SVG rotation origin is invisible.
                for width in (1280, 900):
                    page.set_viewport_size({"width": width, "height": 770})
                    offsets = ev("""() => {
                        const svg=document.querySelector('#instrument svg');
                        const center=el=>new DOMPoint(0,0).matrixTransform(el.getScreenCTM());
                        const ref=center(svg);
                        return svg.getAnimations({subtree:true})
                            .filter(a=>a.animationName==='orbitTurn').map(a=>{
                                let error=0;
                                for(const phase of [.125,.25,.5,.75,1]){
                                    a.currentTime=phase*a.effect.getTiming().duration;
                                    const p=center(a.effect.target);
                                    error=Math.max(error,Math.hypot(p.x-ref.x,p.y-ref.y));
                                }
                                return error;
                            });
                    }""")
                    self.assertEqual(len(offsets), 3)
                    self.assertLess(max(offsets), 0.1)
                page.click("#startLibrary")
                page.wait_for_selector("#songList .songMain")
                count = ev("started.filter(([id])=>id==='library-row').length")
                self.assertTrue(0 < count < 18, count)
                self.assertEqual(ev("getComputedStyle(document.querySelector('.dialKeys')).animationPlayState"), "paused")
                # Theme colour transitions may still be finishing after the toggle.
                page.wait_for_function("""()=>document.querySelector('.dialChart').getAnimations({subtree:true})
                    .every(a=>a.playState==='paused')""")
                self.assertFalse(page.is_visible("#bootMark"))
                self.assertFalse(page.is_visible("#selectionPanel"))
                page.fill("#songQuery", "Song 09")
                page.set_viewport_size({"width": 1280, "height": 770})
                page.wait_for_selector("#deckImage")
                self.assertEqual(ev("$('deckTitle').textContent"), "Song 09")
                self.assertTrue(ev("!$('deckBackdrop').hidden && $('deckBackdrop').src===$('deckImage').src"))
                page.keyboard.press("ArrowDown")
                page.keyboard.press("ArrowRight")
                self.assertTrue(ev("document.activeElement.matches('.badge.previewTier')"))
                page.fill("#songQuery", "no such track")
                self.assertTrue(ev("$('openSelection').disabled"))
                page.fill("#songQuery", "Song 09")
                page.set_viewport_size({"width": 900, "height": 770})
                page.click("#songList .songMain")
                page.wait_for_selector("#bar")
                self.assertEqual(page.title(), "Song 09 · MAIVERSE")
                self.assertEqual(page.locator("#toStart span").text_content(), "MAIVERSE")
                self.assertIn(["song-jacket", "cover"], ev("started"))
                self.assertEqual(ev("[$('picker').inert,!!document.querySelector('.launching')]"), [False, False])
                page.click("#toStart")
                page.wait_for_selector(".recentTag")
                page.set_viewport_size({"width": 1440, "height": 800})
                page.locator(".quickSong").first.hover()
                page.wait_for_selector("#instrument.hasLabel")
                self.assertTrue(ev("$('labelImage').hasAttribute('href')"))
                page.wait_for_function("()=>getComputedStyle($('homeSleeve')).opacity==='1'")
                self.assertEqual(page.text_content("#homeTitle"), "Song 09")
                self.assertEqual(ev("document.querySelector('.homePrint .printed').src"),
                                 ev("document.querySelector('.quickArt img').src"))
                page.mouse.move(20, 20)
                page.wait_for_function("()=>getComputedStyle($('homeSleeve')).opacity==='0'")
                page.locator(".quickSong").first.click()
                page.wait_for_selector("#bar")
                self.assertIn(["song-jacket", "wingCover"], ev("started"))
                self.assertFalse(page.is_visible("#arrival"))
                page.hover("#density")
                page.wait_for_selector("#seekLabel")
                page.click("#settings")
                page.locator(".prefJump button").nth(1).click()
                page.wait_for_function("()=>document.querySelector('.prefBody').scrollTop>0")
                self.assertEqual(ev("document.querySelector('.prefJump [aria-current]').textContent"), "音符")
                page.keyboard.press("Escape")
                page.wait_for_selector("#prefs", state="hidden")
                page.emulate_media(reduced_motion="reduce")
                page.click("#toStart")
                page.wait_for_selector("#landing")
                self.assertEqual(ev("getComputedStyle(document.querySelector('.dialKeys')).animationName"), "none")
                self.assertEqual(ev("document.querySelector('.dialChart').getAnimations({subtree:true}).length"), 0)
                ev("started.length=0")
                page.click("#startLibrary")
                page.click("#songList .songMain")
                page.wait_for_selector("#bar")
                self.assertEqual(ev("started"), [])

    def test_natural_end_allows_song_and_last_break_to_finish(self):
        import wave

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Needs Playwright and Edge")

        with temporary_library() as root, sync_playwright() as pw:
            chart = root / "maidata.txt"
            chart.write_text("&title=Tail\n&first=1\n&lv_5=14\n&inote_5=(120)1b,E", encoding="utf8")

            def silence(name, seconds):
                path = root / name
                with wave.open(str(path), "wb") as wav:
                    wav.setparams((1, 2, 24000, 0, "NONE", ""))
                    wav.writeframes(b"\0\0" * round(seconds * 24000))
                return path

            silence("track.wav", 3.5)
            with (
                LocalPlayer(Session(chart, 5), root / "prefs.json") as server,
                pw.chromium.launch(channel="msedge", headless=True, args=["--mute-audio"]) as browser,
            ):
                # In wall time this sample outlasts the sped-up song.
                name = "break_cheer_classic"
                if name not in server.samples:
                    server.samples.append(name)
                server.assets[f"sfx/{name}.wav"] = silence("cheer.wav", 2.0)
                page = browser.new_page(reduced_motion="no-preference")
                page.set_default_timeout(8000)
                page.goto(server.url)
                page.wait_for_function("()=>typeof state!=='undefined' && state==='ready'")
                ev = page.evaluate
                self.assertAlmostEqual(ev("chart.duration"), 3.5, places=3)
                self.assertLess(ev("chart.judgeEnd"), 2)
                ev("""async()=>{
                    $('audioOffset').value=-150;
                    $('speed').value=2;
                    configure();
                    // Simulate a device with 120 ms of queued output. Inspect
                    // the actual reveal, not just the later playback state.
                    audioNow=()=>sound.currentTime-.120;
                    new MutationObserver(()=>{
                        if(!$('trackResults').hidden)window.reveal={
                            state, audible:audioNow()-origin, active:!!source||percussion.api.active()
                        };
                    }).observe($('trackResults'),{attributes:true,attributeFilter:['hidden']});
                    await restart('auto',.7,true);
                    window.musicEnded=null;
                    source.addEventListener('ended',()=>window.musicEnded=sound.currentTime-origin);
                }""")
                self.assertAlmostEqual(ev("chart.duration"), 3.8, places=3)
                page.wait_for_selector("#trackResults")
                self.assertEqual(ev("[$('resultRate').textContent,$('resultRank').textContent,"
                                    "$('resultBadge').textContent,$('resultDX').textContent]"),
                                 ["101.0000", "SSS+", "ALL PERFECT+", "3"])
                self.assertEqual(ev("Array.from($('resultRows').rows[4].cells,c=>c.textContent)"),
                                 ["BREAK", "1", "0", "0", "0", "0"])
                self.assertEqual(ev("reveal.state"), "end")
                self.assertFalse(ev("reveal.active"))
                self.assertGreaterEqual(ev("musicEnded"), 1.88)
                self.assertGreaterEqual(ev("reveal.audible"), 2.48)
                # The playfield should fade through dark and mid tones before
                # the light score sheet appears. Sample the actual CSS timeline.
                self.assertTrue(ev("$('trackResults').classList.contains('finale')"))
                self.assertTrue(ev("""()=>{
                    const panel=$('trackResults');
                    return panel.dataset.award==='ap-plus' && panel.classList.contains('maximum')
                        && $('awardTitle').textContent==='ALL PERFECT+'
                        && panel.getAnimations({subtree:true}).some(a=>a.effect.getTiming().iterations===Infinity)
                        && ['resultRate','resultRank'].every(id=>getComputedStyle($(id)).fontStyle==='normal')
                        && ['.resultNumber','.resultAward'].every(s=>getComputedStyle(panel.querySelector(s)).transform==='none')
                        && panel.getAnimations({subtree:true}).some(a=>a.animationName==='fxStar');
                }"""))
                tones = ev("""()=>{
                    const panel=$('trackResults'), animations=panel.getAnimations({subtree:true});
                    for(const a of animations)a.pause();
                    return [0, 525, 2130, 2480, 2680, 1920].map(ms=>{
                        for(const a of animations)a.currentTime=ms;
                        return parseInt(getComputedStyle(panel).backgroundColor.split('(')[1],10);
                    });
                }""")
                self.assertLess(tones[1], 55)
                self.assertLess(tones[1], tones[5])
                self.assertLess(tones[5], tones[2])
                self.assertLess(tones[2], tones[3])
                self.assertLess(tones[3], tones[4])
                self.assertGreater(tones[4], 220)
                # The left print and the wordmark occupy different parts of the
                # wide stage. The extracted cover must land on the actual jacket.
                self.assertTrue(ev("""()=>{
                    const panel=$('trackResults'), timeline=panel.getAnimations({subtree:true});
                    for(const a of timeline)a.currentTime=600;
                    const title=$('awardTitle').getBoundingClientRect(), field=panel.getBoundingClientRect();
                    const art=panel.querySelector('.jacketPrint').getBoundingClientRect();
                    return title.left>field.left+field.width*.48 && title.right<field.right
                        && art.left+art.width*.5<title.left
                        && $('proofSong').textContent===$('resultTitle').textContent
                        && $('proofLevel').textContent===$('resultLevel').textContent;
                }"""))
                self.assertLess(ev("""()=>{
                    const panel=$('trackResults'), timeline=panel.getAnimations({subtree:true});
                    for(const a of timeline)a.currentTime=2530;
                    const print=panel.querySelector('.jacketPrint').getBoundingClientRect();
                    const jacket=panel.querySelector('.resultJacket').getBoundingClientRect();
                    for(const a of timeline)a.currentTime=1450;
                    return Math.max(...['x','y','width','height'].map(k=>Math.abs(print[k]-jacket[k])));
                }"""), 3)
                self.assertTrue(ev("""()=>{
                    const panel=$('trackResults'), label=panel.querySelector('.maxCaption').getBoundingClientRect();
                    const number=panel.querySelector('.maxFigures').getBoundingClientRect();
                    return label.bottom<=number.top && number.bottom<=$('proofLevel').getBoundingClientRect().top
                        && Number(getComputedStyle($('awardTitle')).opacity)===0;
                }"""))
                page.mouse.click(640, 360)
                page.wait_for_function("()=>getComputedStyle($('resultTransition')).visibility==='hidden'")
                self.assertTrue(page.is_visible("#trackResults"))
                page.keyboard.press("Escape")
                self.assertFalse(page.is_visible("#trackResults"))
                page.click("#resultOpen")
                page.wait_for_selector("#trackResults")
                self.assertFalse(ev("$('trackResults').classList.contains('finale')"))
                self.assertFalse(page.is_visible("#resultTransition"))
                self.assertEqual(ev("$('resultRank').textContent"), "SSS+")
                # AP qualifies independently of rank. Reusing the panel must
                # not keep the special treatment on the next ordinary score.
                self.assertEqual(ev("""()=>{
                    const old=[rate,grades,breakPerfect], panel=$('trackResults');
                    function run(score, counts, partial){
                        Results.hide();
                        [rate,grades,breakPerfect]=[score,counts,partial];
                        plan.presented=false;
                        Results.show();
                        return [panel.dataset.award||"",$("awardTitle").textContent,panel.classList.contains("maximum"),
                            panel.getAnimations({subtree:true}).some(a=>a.animationName==='fxStar')];
                    }
                    // Non-BREAK Perfects affect DX score, not the achievement ceiling.
                    const states=[run(101,[0,1,0,0,0],0), run(100,[1,0,0,0,0],0),
                        run(100.25,[0,1,0,0,0],1), run(100.5,[0,0,1,0,0],0),
                        run(100.49,[0,0,1,0,0],0)];
                    [rate,grades,breakPerfect]=old;
                    return states;
                }"""), [["ap-plus", "ALL PERFECT+", True, True], ["ap-plus", "ALL PERFECT+", False, True],
                         ["ap", "ALL PERFECT", False, True], ["sss", "SSS+", False, True],
                         ["", "SSS", False, False]])
                page.click("#resultClose")
                # Resume inside the outro. Only the music is left to drain.
                ev("restart('auto',3.4,false)")
                self.assertAlmostEqual(ev("time"), 3.4)
                self.assertFalse(page.is_visible("#trackResults"))
                page.click("#play")
                page.wait_for_selector("#trackResults")
                self.assertEqual(ev("reveal.state"), "end")
                self.assertFalse(ev("reveal.active"))
                self.assertGreaterEqual(ev("reveal.audible"), 1.9)
                page.click("#resultRetry")
                page.wait_for_function("()=>playing&&$('trackResults').hidden")
                self.assertEqual(ev("plan.times.length"), 0)
                page.click("#stop")
                page.wait_for_function("()=>state==='ready'")
                self.assertFalse(page.is_visible("#trackResults"))
                # Practice charts without an audio file still reach results.
                page.emulate_media(reduced_motion="reduce")
                ev("()=>{audioData=null;updateDuration();return restart('auto',chart.duration-.1,true)}")
                page.wait_for_selector("#trackResults")
                self.assertEqual(ev("reveal.state"), "end")
                self.assertFalse(ev("reveal.active"))
                self.assertFalse(page.is_visible("#resultTransition"))
                self.assertFalse(ev("""$('trackResults').getAnimations({subtree:true})
                    .some(a=>a.effect.getTiming().iterations===Infinity)"""))

    def test_home_and_mixer_reload(self):
        from unittest.mock import patch

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Needs Playwright and Edge")

        with temporary_library() as root, sync_playwright() as pw:
            folder = root / "charts" / "Test song"
            folder.mkdir(parents=True)
            (folder / "maidata.txt").write_text(
                "&title=Test song\n&lv_5=14\n&inote_5=(120)1,E", encoding="utf8"
            )
            prefs = root / "prefs.json"
            with patch("orbit.player.ROOT", root):
                session = Session()
            with (
                LocalPlayer(session, prefs, landing=True) as server,
                patch("canvas_player.ROOT", root),
            ):
                browser = pw.chromium.launch(channel="msedge", headless=True)
                try:
                    page = browser.new_page()
                    page.set_default_timeout(8000)
                    page.goto(server.url)
                    page.wait_for_selector("#landing")
                    self.assertFalse(page.is_visible("#bar"))
                    self.assertFalse(page.evaluate("playing"))
                    page.click("#startSettings")
                    self.assertEqual(page.input_value("#uiTheme"), "industry")
                    page.select_option("#uiTheme", "classic")
                    self.assertEqual(page.get_attribute("#previewCard", "data-theme"), "classic")
                    self.assertEqual(page.input_value("#slideTiming"), "0.1")
                    page.fill("#slideTiming", "-0.3")
                    self.assertEqual(page.inner_text("#slideTimingValue"), "-0.3 拍")
                    page.click("#noteMix summary")
                    page.select_option("#hitLayer", "answer")
                    page.fill("#gain-firework", "64")
                    page.click("#done")
                    page.locator("#prefs").wait_for(state="hidden")
                    self.assertEqual(server.read_settings()["channels"]["firework"]["volume"], 64)
                    page.reload()
                    page.wait_for_selector("#landing")
                    self.assertEqual(page.get_attribute("#previewCard", "data-theme"), "classic")
                    self.assertEqual(page.input_value("#gain-firework"), "64")
                    self.assertEqual(page.input_value("#hitLayer"), "answer")
                    self.assertEqual(page.input_value("#slideTiming"), "-0.3")
                    page.click("#startSettings")
                    page.click("#noteMix summary")
                    with page.expect_navigation():
                        page.evaluate("""()=>{
                            const slider=$('gain-firework');
                            slider.value=37;
                            slider.dispatchEvent(new Event('input'));
                            location.reload();
                        }""")
                    page.wait_for_selector("#landing")
                    self.assertEqual(page.input_value("#gain-firework"), "37")
                    page.click("#startLibrary")
                    page.wait_for_selector("#picker .songMain")
                    self.assertEqual(page.inner_text("#libraryStatus"), "")
                    page.fill("#songQuery", "no matches")
                    page.keyboard.press("Enter")
                    self.assertTrue(page.is_visible("#songQuery:focus"))
                    page.fill("#songQuery", "Test")
                    page.keyboard.down("Enter")
                    page.keyboard.down("Enter")
                    page.keyboard.up("Enter")
                    self.assertTrue(page.is_visible("#songList .songMain:focus"))
                    self.assertFalse(page.is_visible("#bar"))
                    page.keyboard.press("ArrowUp")
                    self.assertTrue(page.is_visible("#songQuery:focus"))
                    page.keyboard.press("ArrowDown")
                    self.assertTrue(page.is_visible("#songList .songMain:focus"))
                    page.keyboard.press("Escape")
                    page.locator("#picker").wait_for(state="hidden")
                    page.locator(".quickSong").first.click()
                    page.wait_for_selector("#bar")
                    self.assertEqual(page.inner_text("#title"), "Test song")
                    page.click("#toStart")
                    page.wait_for_selector(".recentTag")
                    self.assertEqual(server.recent_songs()[0], {"folder": "Test song", "level": "5"})
                finally:
                    browser.close()

    def check_ai_sound_clock(self, page):
        layers = page.evaluate("""() => {
            const notes = [
                {kind:'tap', t:.1, end:.1}, {kind:'tap', t:.1, end:.1, ex:true},
                {kind:'tap', t:.15, end:.15, br:true},
                {kind:'touchhold', t:.2, end:.65, firework:true},
                {kind:'slide', t:.25, shoot:.35, end:.9, br:true}
            ];
            const hits = [[.107,.107],[.107,.107],[null,null],[.18,.65],[null,.84]];
            return OrbitHits.score(notes,hits).map(e=>[e.name,e.t,e.end]);
        }""")
        self.assertEqual(layers, [
            ["answer_classic",.1,None], ["judge_classic",.107,None],
            ["judge_ex_classic",.107,None], ["answer_classic",.15,None],
            ["touch_classic",.18,None], ["touch_Hold_riser",.18,.65], ["answer_classic",.2,None],
            ["break_slide_start_classic",.35,.9], ["answer_classic",.65,None],
            ["touch_hanabi",.65,None], ["break_slide_judge_classic",.84,None],
            ["break_slide_cheer_classic",.84,None]])
        # A test impulse at the music position and the AI sample should
        # land on the same audio frame after a seek, even at practice speed.
        peaks = page.evaluate("""async () => {
            const rate=16000, ctx=new OfflineAudioContext(2,rate,rate);
            const mixer=new OrbitHits.Mixer(ctx);
            await mixer.ready;
            const clip=ctx.createBuffer(1,8,rate);
            clip.getChannelData(0)[0]=1;
            mixer.bank.judge_classic=clip;
            const music=ctx.createBuffer(2,rate,rate);
            music.getChannelData(0)[rate*.825]=1;
            const src=ctx.createBufferSource();
            src.buffer=music;src.playbackRate.value=1.5;src.connect(ctx.destination);
            src.start(.05,.225);
            const notes=[{kind:'tap',t:.2,end:.2},{kind:'tap',t:.8,end:.8}];
            const hits=[[.19,.19],[.825,.825]];
            const score=OrbitHits.score(notes,hits).filter(e=>e.group==='judge');
            mixer.start(score,.225,.05-.225/1.5,true,1.5);
            const audio=await ctx.startRendering();
            return [0,1].map(i=>audio.getChannelData(i).findIndex(x=>Math.abs(x)>.01));
        }""")
        self.assertEqual(peaks, [7200, 7200])

        # Render isolated mixer channels. A seek at 1.5x must preserve the
        # chart rhythm even on split chords, misses and a late hold release.
        pulses = page.evaluate("""async () => {
            const notes=[
                {kind:'tap',t:.1,end:.1},
                {kind:'tap',t:.3,end:.3}, {kind:'star',ex:true,t:.3,end:.3},
                {kind:'tap',br:true,t:.45,end:.45},
                {kind:'hold',t:.6,end:.9}, {kind:'tap',t:.9,end:.9}
            ];
            const hits=[[.1,.1],[.285,.285],[.315,.315],[null,null],[.63,.945],[null,null]];
            async function render(mode,answer,contact=false) {
                const ctx=new OfflineAudioContext(1,18000,24000);
                const mixer=new OrbitHits.Mixer(ctx);
                await mixer.ready;
                const clip=ctx.createBuffer(1,8,24000);
                clip.getChannelData(0)[0]=1;
                for(const name of Object.keys(mixer.bank))mixer.bank[name]=clip;
                const cue={enabled:answer,volume:100}, judge={enabled:!answer,volume:100};
                mixer.configure(true,100,{tap:cue,hold:cue,judge,ex:judge,break:judge});
                mixer.start(OrbitHits.score(notes,mode==='ai'?hits:null),
                            .225,.05-.225/1.5,mode==='ai'||mode==='auto',1.5);
                if(contact)mixer.judge({heads:[],events:[[1,0,.285,.285,-15]]},notes);
                const data=(await ctx.startRendering()).getChannelData(0);
                const frames=[];
                data.forEach((value,i)=>{if(Math.abs(value)>.01)frames.push(i)});
                return frames;
            }
            return [await render('auto',true),await render('ai',true),await render('manual',true),
                    await render('replay',true,true),await render('manual',false),await render('ai',false)];
        }""")
        expected = [2400, 4800, 7200, 12000]
        self.assertEqual(pulses[:4], [expected] * 4)
        self.assertEqual(pulses[4], [])
        self.assertEqual(pulses[5], [2160, 2640, 7680, 12720])

        # TOUCH and TOUCH HOLD share a channel between answer and judgment.
        # BREAK SLIDE shares one between its glide and the completion samples.
        isolated = page.evaluate("""async () => {
            const notes = [
                {kind:'tap', t:.1, end:.1, ex:true}, {kind:'touch', t:.1, end:.1},
                {kind:'touchhold', t:.153, end:.233, firework:true},
                {kind:'tap', t:.3, end:.3, br:true},
                {kind:'slide', t:.2, shoot:.35, end:.67, br:true},
                {kind:'slide', t:.2, shoot:.37, end:.69},
            ];
            const hits = [[.115,.115],[.11,.11],[.17,.25],[.315,.315],[null,.65],[null,null]];
            const score = OrbitHits.score(notes,hits);
            async function mix(layer,change=false) {
                const sr=16000, ctx=new OfflineAudioContext(1,sr,sr);
                const mixer=new OrbitHits.Mixer(ctx);
                await mixer.ready;
                for(const ev of score){
                    const frames=ev.end===null?8:Math.round((ev.end-ev.t)*sr);
                    const clip=ctx.createBuffer(1,frames,sr);
                    clip.getChannelData(0)[0]=1;
                    mixer.bank[ev.name]=clip;
                }
                const levels={tap:{enabled:true,volume:40},touch:{enabled:true,volume:50}};
                mixer.configure(true,100,levels,layer);
                mixer.start(score,0,0,true);
                mixer.audition('tap',50);
                mixer.audition('ex',50);
                const pause=change&&ctx.suspend(.1519);
                const output=ctx.startRendering();
                if(change){
                    await pause; // The next answer is already queued, just 1 ms away.
                    mixer.configure(true,100,levels,'judge');
                    await ctx.resume();
                }
                const data=(await output).getChannelData(0);
                const ms=[];
                data.forEach((v,i)=>{if(Math.abs(v)>.01)ms.push(i/16)});
                return [ms, data[1600], data[400]];
            }
            return [await mix('answer'),await mix('judge'),await mix('all'),await mix('answer',true)];
        }""")
        answer = [100, 153, 233, 300]
        judged = [110, 115, 170, 250, 315, 650]
        self.assertEqual([row[0] for row in isolated], [
            [25, *answer], [25, *judged], [25, *sorted(answer + judged + [350, 370])],
            [25, 100, 170, 250, 315, 650],
        ])
        # A simultaneous TAP and TOUCH use the louder channel once. Both
        # audition buttons remain audible independently of the selected mix.
        self.assertAlmostEqual(isolated[0][1], .72 * .5, places=5)
        for _, _, preview in isolated:
            self.assertAlmostEqual(preview, (.72 + .4) * .5, places=5)

    def check_dense_effects(self, page):
        # Each attack keeps one firework, both BREAK layers and one EX judgement.
        levels = page.evaluate("""async () => {
            const ctx = new OfflineAudioContext(1, 8000, 16000);
            const mixer = new OrbitHits.Mixer(ctx);
            await mixer.ready;
            const clip = ctx.createBuffer(1, 8000, 16000);
            clip.getChannelData(0).fill(.1);
            const layers = ['touch_hanabi','break_judge_classic','break_cheer_classic','judge_ex_classic'];
            for (const name of layers) mixer.bank[name] = clip;
            const notes = [.1, .13, .16].flatMap((t,i) => [
                {kind:'touch', t, end:t, firework:true}, {kind:'tap', t, end:t, br:true},
                {kind:['tap','star','hold'][i], t, end:i===2 ? .4 : t, ex:true}
            ]);
            mixer.start(OrbitHits.score(notes).filter(e => layers.includes(e.name)), 0, 0, true);
            const data = (await ctx.startRendering()).getChannelData(0);
            return [1800, 2300, 2800, 7000].map(i => data[i]);
        }""")
        self.assertAlmostEqual(levels[0], 0.1 * (0.7 + 0.48 + 0.53 + 0.4) * 0.85**1.3, places=5)
        self.assertEqual(levels, [levels[0]] * 4)
        bursts = page.evaluate("""async () => {
            const canvas = document.createElement('canvas');
            const note = {kind:'touch', t:1, end:1, hs:1, xy:[80,0], firework:true};
            const hold = {...note, kind:'touchhold', t:0, end:1.03, xy:[0,0]};
            const score = View.prepare({notes:[hold,note], start:0, duration:2});
            const options = {effects:'vector', viewport:{width:320,height:320}};
            await VisualEffects.ready;
            if (VisualEffects.loaded) {
                // Check sprite size and opacity on the very first frame of a 30 ms gap.
                const ctx = canvas.getContext('2d');
                const draw = ctx.drawImage;
                const sprites = [];
                ctx.drawImage = function(img,...args) {
                    if (img.src?.endsWith('/firework.png')) sprites.push([args[2],this.globalAlpha]);
                    draw.call(this,img,...args);
                };
                for (const t of [1,1.02,1.03])
                    View.render(canvas,score,t,8,1,7.5,{...options,effects:'visual'});
                if (sprites.length!==3 || sprites.some(([w,a])=>w<120 || a<.15)
                    || sprites[1][0]<=sprites[0][0]) throw Error('Invisible or frozen firework');
            }
            const impact = ClassicTouch.impact;
            function frame(t, hands) {
                const hits = [];
                ClassicTouch.impact = (c,n) => hits.push(n.firework ? n.kind : 'hit');
                View.render(canvas,score,t,8,1,7.5,{...options,hands});
                return hits;
            }
            try {
                const hands = {grades:[0,0], judged:[0,1.06], scoreTimes:[1.03,1.06],
                               tracks:[], times:[], combos:[]};
                const late = frame(1.08,hands);
                hands.grades[1] = 7;
                return [frame(1.08), frame(1.01), late, frame(1.08,hands)];
            } finally { ClassicTouch.impact = impact; }
        }""")
        self.assertEqual(bursts, [["touchhold", "hit"], ["touch"], ["hit", "touch"], ["touchhold"]])

    def check_slide_sections(self, page):
        score = payload(Env(parse("(120){4}1-5[8],E")))
        result = page.evaluate(
            """data => {
                const score=View.prepare(data), note=score.notes.find(n=>n.kind==="slide");
                const canvas=document.createElement("canvas");
                canvas.getContext("2d",{willReadFrequently:true});
                const opts={viewport:{width:400,height:400},center:'off',skin:'vector'};
                let arrows=0;
                // Count only the chevrons actually drawn by the vector renderer.
                for(const m of score.railMarkers['1-5']){
                    const point=m.point;
                    Object.defineProperty(m,'point',{get(){arrows++;return point;}});
                }
                function frame(p){
                    arrows=0;
                    View.render(canvas,score,note.shoot+8*p,8,1,7.5,opts);
                    return canvas.toDataURL();
                }
                // The first section covers 0–20%. The head keeps moving until
                // the end even after the last arrows clear at 91.85305%.
                const moving=frame(.02)!==frame(.09) && frame(.93)!==frame(.99);
                const counts=[.0999,.10,.20,.2899,.2901,.5199,.5201,.7485,.7486,
                              .9185,.9186,1,.05].map(p=>{
                    frame(p);
                    return arrows;
                });
                return {moving,counts};
            }""",
            json.loads(json.dumps(score)),
        )
        self.assertTrue(result["moving"])
        self.assertEqual(result["counts"], [19, 16, 16, 16, 12, 12, 7, 7, 4, 4, 0, 0, 19])

    def check_slide_timing(self, page):
        score = payload(Env(parse("(120){4}1-5[4:1],,,,(240)1w5[4:1],E")))
        result = page.evaluate(
            """async data => {
                await NoteSkin.ready;
                const score=View.prepare(data), canvas=document.createElement("canvas");
                canvas.getContext("2d",{willReadFrequently:true});
                const [line,fan]=score.notes.filter(n=>n.kind==="slide");
                const lead=ClassicMotion.outerLead(8);
                const opts={viewport:{width:400,height:400},center:"off",skin:"vector"};
                let drawn=0;
                for(const marks of Object.values(score.railMarkers)){
                    for(const m of marks){
                        const k=m.points?"points":"point", value=m[k];
                        Object.defineProperty(m,k,{get(){drawn++;return value;}});
                    }
                }
                function frame(t,slideTiming){
                    drawn=0;
                    View.render(canvas,score,t,8,1,7.5,{...opts,slideTiming});
                    return drawn>0;
                }
                function onset(n,beat){
                    const base=n.t-.7*lead;
                    return [-1,0,.1,1].every(value=>{
                        const at=base+value*beat;
                        return !frame(at-.001,value) && frame(at+.001,value);
                    });
                }
                const starts=[onset(line,.5),onset(fan,.25)];
                const first=View.firstAppearance(score,8,7.5,-1);
                // Remove only the arrows. The head, waiting star and traveling star
                // must render identically even when the rail is still hidden.
                for(const k of Object.keys(score.railMarkers))score.railMarkers[k]=[];
                function pixels(t,value){frame(t,value);return canvas.toDataURL();}
                const same=[line.t-.2,line.t+.05,line.shoot+.08].map(t=>
                    pixels(t,-1)===pixels(t,1));
                return {starts,same,early:Math.abs(first-(line.t-.7*lead-.5))<1e-6};
            }""",
            json.loads(json.dumps(score)),
        )
        self.assertEqual(result, {"starts": [True, True], "same": [True]*3, "early": True})

    def check_overlapping_arcs(self, page):
        # A 1¼-turn chain, two opposing arcs, and a counterclockwise full lap.
        score = payload(Env(parse("(120){4}2>7>4[4],,,,,,,,,,,,4>5[2]/5<4[2],,,,,,8<8[2],E")))
        result = page.evaluate(
            """data => {
                const score=View.prepare(data), canvas=document.createElement("canvas");
                const [chain,pair,,lap]=score.notes.filter(n=>n.kind==="slide");
                const opts={viewport:{width:400,height:400},center:"off",skin:"vector"};
                let drawn=[];
                const marks=Object.values(score.railMarkers).flat().concat(chain.railJoins.filter(Boolean));
                for(const m of marks){
                    const point=m.point;
                    Object.defineProperty(m,"point",{get(){drawn.push(m);return point;}});
                }
                function frame(t){
                    drawn=[];
                    View.render(canvas,score,t,8,1,7.5,opts);
                    return drawn;
                }
                const start=frame(chain.shoot);
                const positions=new Set(start.map(m=>m.slot));
                const second=frame(chain.shoot+chain.lengths[0]+.3);
                const opposing=frame(pair.shoot);
                return {
                    full:start.length===64 && positions.size===64,
                    second:second.length>0 && second.length<40 && second.every(m=>positions.has(m.slot)),
                    opposing:opposing.length===110 && new Set(opposing.map(m=>m.slot)).size===55
                             && new Set(opposing.map(m=>m.direction)).size===2,
                    wrapped:frame(lap.shoot).length===63 && drawn.every(m=>positions.has(m.slot)),
                    cleared:frame(lap.end).length===0,
                    rewind:frame(chain.shoot).every((m,i)=>m===start[i]) && drawn.length===64
                };
            }""",
            json.loads(json.dumps(score)),
        )
        for check, passed in result.items():
            self.assertTrue(passed, check)

        # In the bundled skin, check the actual paint order and coordinates.
        # Include opposite arcs, a crossing, and coincident arcs at two speeds.
        for body in ("1-5[2]/5-1[2]", "1p5[2]/5q1[2]", "1-5[2]/3-7[2]",
                     "4>5[2]/5<4[2]", "4>5[2]/4>5[1]", "5<4[1]/4>5[2]"):
            data = payload(Env(parse("(120){4}" + body + ",E")))
            with self.subTest(body=body):
                result = page.evaluate("""async data=>{
                  await NoteSkin.ready;
                  const score=View.prepare(data), canvas=document.createElement("canvas");
                  const slides=score.notes.filter(n=>n.kind==="slide");
                  const marks=n=>score.railMarkers[n.shapes[0]];
                  const original=MaiverseSkin.arrow, samples=[];
                  MaiverseSkin.arrow=(c,n,x,y,a,size)=>{
                    const m=marks(n).find(m=>m.point[0]===x && m.point[1]===y && m.point[2]===a);
                    if (!m || size!==1) throw Error("moved or resized a slide");
                    samples.push([slides.indexOf(n),n.shoot+n.lengths[0]*m.at,x,y]);
                  };
                  function frame(t){
                    samples.length=0;
                    View.render(canvas,score,t,8,1,7.5,{viewport:{width:600,height:600},center:"off",skin:"maiverse"});
                    return samples.slice();
                  }
                  try{
                    const first=frame(.5), middle=frame(1.23), late=frame(1.85);
                    return {
                      complete:slides.length===2 && slides.every((n,i)=>
                        first.filter(m=>m[0]===i).length===marks(n).length),
                      ordered:[first,middle,late].every(row=>row.every((m,i)=>
                        !i || row[i-1][1]>=m[1])),
                      cleared:late.length>0 && late.length<middle.length && middle.length<first.length,
                      rewind:JSON.stringify(first)===JSON.stringify(frame(.5))
                    };
                  }finally{MaiverseSkin.arrow=original;}
                }""", json.loads(json.dumps(data)))
                self.assertEqual(result, dict(complete=True, ordered=True, cleared=True, rewind=True))

    def check_slide_finish(self, page):
        score = payload(Env(parse("(120){4}1-5[8],E")))
        for style in ("visual", "vector"):
            with self.subTest(style=style):
                result = page.evaluate(
                    """async ([data, style]) => {
                        await VisualEffects.ready;
                        const score = View.prepare(data);
                        const slide = score.notes.find(n => n.kind === "slide");
                        const star = score.notes.find(n => n.kind === "star");
                        const canvas = document.createElement("canvas");
                        canvas.getContext("2d", {willReadFrequently: true});
                        const at = score.notes.map(n => n === slide ? slide.end : n.t);
                        const hands = {
                            grades: score.notes.map(() => 0), judged: at, scoreTimes: at,
                            directions: score.notes.map(() => 0), tracks: [], times: [], combos: [],
                            progress: score.notes.map(n =>
                                n.kind === "slide" ? score.paths[n.shapes[0]].map(() => []) : null)
                        };
                        const kinds = [];
                        const impact = VisualEffects.impact;
                        VisualEffects.impact = function(c, n, ...rest) {
                            kinds.push(n.kind);
                            return impact.call(this, c, n, ...rest);
                        };
                        const options = {center: "off", effects: style, viewport: {width: 400, height: 400}};
                        try {
                            View.render(canvas, score, slide.end + .05, 8, 1, 7.5, {...options, hands});
                            const end = kinds.length;
                            View.render(canvas, score, star.t + .05, 8, 1, 7.5, {...options, hands});
                            return [kinds.slice(0, end), kinds.slice(end)];
                        } finally { VisualEffects.impact = impact; }
                    }""",
                    [json.loads(json.dumps(score)), style],
                )
                self.assertEqual(result, [[], ["star"]])

    def check_touch_layer(self, page):
        # Compare an overlap against the same scene with the touch drawn last.
        for skin in ("classic", "vector"):
            with self.subTest(skin=skin):
                result = page.evaluate(
                    """async skin=>{
                        await NoteSkin.ready;
                        const canvas=document.createElement("canvas"),ctx=canvas.getContext("2d",{willReadFrequently:true});
                        const options={center:"off",skin,viewport:{width:562,height:558}};
                        const hold={kind:"hold",key:1,t:1,end:3,hs:1};
                        const slide={kind:"slide",key:1,t:.5,shoot:1,end:2,hs:1,shapes:["1-5"],lengths:[1]};
                        const paths={"1-5":[[[92,-222],[-92,222]]]};
                        const t=1.12;
                        function check(kind){
                            const touch={kind,key:1,t:1.2,end:kind==="touch"?1.2:2,xy:[76,-183],hs:1};
                            const scene=notes=>View.render(canvas,View.prepare({notes,paths,start:0,duration:4}),t,8,1,7.5,options);
                            scene([slide,hold]);
                            const lead=ClassicMotion.touchLead(7.5);
                            if(skin==="classic"&&NoteSkin.loaded)NoteSkin.note(ctx,touch,t,lead,8,1);
                            else ClassicTouch.draw(ctx,touch,t,lead,1);
                            const reference=canvas.toDataURL();
                            scene([slide,hold,touch]);
                            return canvas.toDataURL()===reference;
                        }
                        return [check("touch"),check("touchhold")];
                    }""",
                    skin,
                )
                self.assertEqual(result, [True, True])

    def check_touch_feedback(self, page):
        for style in ("visual", "vector"):
            with self.subTest(style=style):
                result = page.evaluate(
                    """style => {
                    const notes=Array.from({length:16},(_,i)=>({
                        kind:'touch',pad:'C',key:0,xy:[0,0],hs:1,t:i+1,end:i+1
                    }));
                    const score=View.prepare({notes,start:0,duration:18});
                    const canvas=document.createElement('canvas');
                    const ctx=canvas.getContext('2d',{willReadFrequently:true});
                    function frame(t){
                        View.render(canvas,score,t,8,1,7.5,{effects:style,center:'off',
                            viewport:{width:320,height:320}});
                        return canvas.toDataURL();
                    }
                    const center=()=>ctx.getImageData(160,160,1,1).data[3];
                    const early=frame(1.02), lit=center()>0;
                    frame(1.13);
                    const faded=center()===0;
                    const turns=notes.map(n=>n.touchTurn);
                    const a=turns.indexOf(0),b=turns.indexOf(Math.PI/8);
                    const distinct=a>=0 && b>=0 && frame(a+1.1875)!==frame(b+1.1875);
                    View.prepare(score);
                    return {lit,faded,distinct,stable:frame(1.02)===early,
                        repeat:notes.every((n,i)=>n.touchTurn===turns[i])};
                }""",
                    style,
                )
                self.assertTrue(all(result.values()), result)

    def check_ex_glow(self, page):
        # EX halos used to be white sprites; they must carry the note colour.
        # EX faces keep the inner shadow only. Plain notes retain both shadows.
        result = page.evaluate(
            """async () => {
                await NoteSkin.ready;
                const kinds = {
                    tap: {kind:"tap", key:1, t:1, hs:1, ex:true},
                    each: {kind:"tap", key:1, t:1, hs:1, ex:true, each:true},
                    plainEach: {kind:"tap", key:1, t:1, hs:1, each:true},
                    br: {kind:"tap", key:1, t:1, hs:1, ex:true, br:true},
                    brEach: {kind:"tap", key:1, t:1, hs:1, ex:true, br:true, each:true},
                    plain: {kind:"tap", key:1, t:1, hs:1},
                };
                const out = {};
                for (const [label, n] of Object.entries(kinds)) {
                    const canvas = document.createElement("canvas");
                    canvas.width = canvas.height = 140;
                    const ctx = canvas.getContext("2d", {willReadFrequently: true});
                    ctx.translate(70, 70);
                    NoteSkin.note(ctx, n, 0, 50, 8, 1, false, {r:0, scale:1});
                    const data = ctx.getImageData(0, 0, 140, 140).data;
                    let r = 0, g = 0, b = 0, count = 0, dark = 0, inner = 0;
                    for (let y = 0; y < 140; y++) for (let x = 0; x < 140; x++) {
                        const d = Math.hypot(x - 70, y - 70);
                        const i = (y * 140 + x) * 4;
                        if (data[i + 3] < 30) continue;
                        if (d >= 10 && d < 15 && Math.max(data[i],data[i+1],data[i+2]) < 80)
                            inner += data[i+3];
                        if (d >= 18 && d < 32 && Math.max(data[i], data[i+1], data[i+2]) < 80) dark++;
                        if (d < 29 || d >= 30.5) continue;
                        r += data[i]; g += data[i + 1]; b += data[i + 2]; count++;
                    }
                    out[label] = {color: count ? [r / count, g / count, b / count] : null, dark, inner,
                                  centerAlpha:data[(70*140+70)*4+3]};
                    if(label==="each" || label==="plainEach"){
                        // Compare the rim and centre on a full-size moving TAP.
                        const score=View.prepare({notes:[{...n,end:n.t}],start:0,duration:2});
                        // 550 playfield units at 2 px/unit plus the horizontal margin.
                        View.render(canvas,score,.9,8,1,7.5,{center:"off",viewport:{width:1112,height:1112}});
                        const motion=ClassicMotion.outer(8,1,.1);
                        const x=556+2*motion.r*Math.sin(Math.PI/8);
                        const y=556-2*motion.r*Math.cos(Math.PI/8);
                        const sample=dx=>Array.from(ctx.getImageData(Math.floor(x+dx),Math.floor(y),1,1).data);
                        out[label].core=sample(0);
                        out[label].light=sample(12);
                        out[label].rim=sample(48);
                        out[label].halo=sample(56);
                    }
                }
                return out;
            }"""
        )
        for label in ("tap", "each", "br"):
            self.assertIsNotNone(result[label]["color"], label)
            self.assertEqual(result[label]["dark"], 0, label)
            self.assertGreater(result[label]["inner"], 0, label)
            self.assertEqual(result[label]["centerAlpha"], 0, label)
        for ex, plain in (("each", "plainEach"), ("tap", "plain")):
            self.assertAlmostEqual(result[ex]["inner"] / result[plain]["inner"], 0.85, delta=0.08)
        self.assertGreater(result["plain"]["dark"], 20)
        tap, each, br = (result[k]["color"] for k in ("tap", "each", "br"))
        self.assertGreater(tap[0], tap[1] + 40, tap)
        self.assertGreater(each[1], each[2] + 40, each)
        self.assertEqual(result["brEach"], result["br"])
        self.assertGreater(result["each"]["rim"][3], 220)
        # Both halves of a double share a white rim and the same guide light.
        # The EX cue is a translucent, warm halo outside the rim.
        self.assertGreater(result["each"]["rim"][2], 190)
        self.assertGreater(result["plainEach"]["rim"][2], 190)
        self.assertEqual(result["each"]["core"], result["plainEach"]["core"])
        self.assertGreater(result["plainEach"]["core"][2], 150)
        self.assertEqual(result["each"]["light"], result["plainEach"]["light"])
        halo = result["each"]["halo"]
        self.assertLess(halo[3], 200)
        self.assertGreater(halo[3], 65)
        self.assertGreater(halo[1], halo[2] + 60)
        self.assertGreater(br[0], br[2] + 40, br)

    def check_judgments(self, page):
        checks = page.evaluate("""async () => {
            await VisualEffects.ready;
            const canvas=document.createElement("canvas");
            const ctx=canvas.getContext("2d",{willReadFrequently:true});
            const text=ctx.fillText.bind(ctx), labels=[];
            ctx.fillText=(label,...args)=>{labels.push(label);text(label,...args);};
            function frame(kind,g,show,dt=0,effects='visual',age=.09,delay=0){
                const note={kind,hs:1,key:1,pad:"A1",xy:[0,0],t:1,end:1};
                if(kind.endsWith("hold"))note.t=.5;
                if(kind==="slide")Object.assign(note,{t:.25,shoot:.5,shapes:["1-5"],lengths:[.5]});
                const paths={"1-5":[[[92,-222],[-92,222]]]};
                const score=View.prepare({notes:[note],paths,start:0,duration:3});
                const at=1+delay;
                const hands={grades:[g],judged:[kind.endsWith("hold") ? .5 : at],scoreTimes:[at],
                    directions:[dt],times:[],combos:[],tracks:[],down:["A1"]};
                labels.length=0;
                View.render(canvas,score,at+age,8,1,7.5,{center:"off",hands,effects,judgeText:show,
                    viewport:{width:320,height:320}});
                return {text:labels.join(" "),image:canvas.toDataURL()};
            }
            const expected=["PERFECT CRITICAL","PERFECT FAST","PERFECT LATE",
                "GREAT FAST","GREAT LATE","GREAT FAST","GOOD LATE","MISS"];
            const results={};
            for(const kind of ["tap","star","hold","touch","touchhold","slide"]){
                results[kind]=expected.every((label,g)=>{
                    const sign=g%2?-1:1;
                    return frame(kind,g,true,sign).text===label && !frame(kind,g,false,sign).text;
                });
                if(kind==="slide")continue;
                for(const style of ["visual","vector"]){
                    const frames=[0,1,3,6,7].map(g=>frame(kind,g,false,0,style).image);
                    results[kind+style]=new Set(frames).size===5;
                }
            }
            results.timeout=frame("slide",7,true,0,"visual",.36,.6).text==="MISS";
            results.noHeadVerdict=!frame("hold",3,true,1,"visual",-.15).text;
            results.noEarlyMiss=!frame("tap",7,true,0,"visual",-.03,.15).text;
            results.noDirection=frame("touch",6,true).text==="GOOD";
            results.fade=!frame("tap",6,true,0,"visual",.46).text;
            // Two hits share a lane. Keep only the latest label, even after rewinding.
            const notes=[1,1.12].map(t=>({kind:"tap",key:1,pad:"A1",hs:1,t,end:t}));
            const score=View.prepare({notes,paths:{},start:0,duration:3});
            const hands={grades:[3,6],judged:[.95,1.2],scoreTimes:[.95,1.2],
                directions:[-1,1],times:[],combos:[],tracks:[],down:[]};
            function repeated(t){
                labels.length=0;
                View.render(canvas,score,t,8,1,7.5,{center:"off",hands,judgeText:true,
                    viewport:{width:320,height:320}});
                return labels.join(" ");
            }
            results.latest=repeated(1.27)==="GOOD LATE" && repeated(1.05)==="GREAT FAST";
            return results;
        }""")
        self.assertTrue(all(checks.values()), checks)

    def check_hold_feedback(self, page):
        # Compare rendered frames at the same impact age, including manual releases.
        for style in ("visual", "vector"):
            with self.subTest(style=style):
                result = page.evaluate(
                    """style => {
                    const canvas = document.createElement('canvas');
                    canvas.getContext('2d',{willReadFrequently:true});
                    function frame(kind,br,t,down,grade=0,finish=2) {
                        const note={kind,br,hs:1,key:4,pad:'A4',t:kind==='hold'?1:2,end:2};
                        const score=View.prepare({notes:[note],start:0,duration:3});
                        const hands=down && {down,grades:[grade],judged:[1],scoreTimes:[finish],
                                             times:[],combos:[],tracks:[]};
                        View.render(canvas,score,t,8,1,7.5,{center:'off',hands,effects:style,
                            skin:style==='vector'?'vector':'classic',viewport:{width:400,height:400}});
                        return canvas.toDataURL();
                    }
                    const held=frame('hold',false,1.2);
                    const tap=frame('tap',false,2.1), star=frame('tap',true,2.1);
                    const empty=frame('hold',false,2.5);
                    return {
                        pressed:held===frame('hold',false,1.2,['K4'])
                            && held===frame('hold',false,1.2,['A4']),
                        lifted:held!==frame('hold',false,1.2,[]),
                        distinct:tap!==star && tap!==empty && star!==empty,
                        regular:tap===frame('star',false,2.1) && tap===frame('hold',false,2.1),
                        special:star===frame('star',true,2.1) && star===frame('hold',true,2.1,[]),
                        miss:empty!==frame('hold',true,2.1,[],7)
                            && star!==frame('hold',true,2.1,[],7)
                            && empty===frame('hold',true,2.5,[],7),
                        pending:empty===frame('hold',false,2.1,[],0,Infinity)
                    };
                }""",
                    style,
                )
                self.assertTrue(all(result.values()), result)

    def test_break_panel_counts_final_judgments_and_seeks(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Needs Playwright and Edge")
        with temporary_library() as root, sync_playwright() as pw:
            chart = root / "break.txt"
            chart.write_text(
                "&title=test\n&first=1\n&lv_5=14\n"
                "&inote_5=(120){4}1b,2b,3b,4,5bh[4:1],,6-2b[4:1],,,7b,E",
                encoding="utf8",
            )
            with (LocalPlayer(Session(chart, 5), root / "prefs.json") as server,
                  pw.chromium.launch(channel="msedge", headless=True, args=["--mute-audio"]) as browser):
                page = browser.new_page()
                page.goto(server.url)
                page.wait_for_function("()=>typeof state!=='undefined' && state==='ready'")
                ev = page.evaluate

                def summary():
                    return ev("""()=>[+$('breakCritical').textContent,+$('breakPerfect').textContent,
                           $('breakRow').querySelector('dd').textContent,
                           ...Array.from($('handGrades').querySelectorAll('dd'),el=>+el.textContent)]""")

                ev("restart('manual', .5, false)")
                self.assertFalse(page.is_visible("#breakDetail"))
                self.assertTrue(ev("""()=>{
                    const row=$('breakRow'), slide=row.previousElementSibling;
                    return row.offsetHeight===slide.offsetHeight
                        && getComputedStyle(row).backgroundColor===getComputedStyle(slide).backgroundColor
                        && getComputedStyle(row).boxShadow==='none'
                        && getComputedStyle(row.querySelector('svg')).color==='rgb(255, 225, 44)';
                }"""))
                page.hover("#breakRow")
                self.assertTrue(page.is_visible("#breakDetail"))
                page.mouse.move(8, 8)
                self.assertFalse(page.is_visible("#breakDetail"))
                page.set_viewport_size({"width": 900, "height": 820})
                page.wait_for_function("()=>!$('previewCard').classList.contains('spacious')")
                self.assertEqual(ev("getComputedStyle($('breakRow')).pointerEvents"), "none")
                page.set_viewport_size({"width": 1280, "height": 720})
                # Three BREAKs rated CP, P2, P3, one ordinary P2 and a BREAK hold head.
                ev("""async()=>{for(const [t,pad] of [[1,1],[1.525,2],[2.043,3],[2.523,4],[3,5]])
                       accept(await send({op:'tick',t,held:['K'+pad]}),true)}""")
                self.assertEqual(summary(), [1, 2, "3 / 6", 1, 3, 0, 0, 0])
                ev("async()=>accept(await send({op:'tick',t:3.5,held:[]}),true)")
                self.assertEqual(summary(), [2, 2, "4 / 6", 2, 3, 0, 0, 0])
                ev("async()=>accept(await send({op:'tick',t:chart.duration,held:[]}),true)")
                self.assertEqual(summary(), [2, 2, "6 / 6", 2, 3, 0, 0, 3])
                # Misses have no timing samples. A seek rebuilds the trace from the same feed.
                self.assertEqual(ev("plan.timing.length"), 5)
                ev("Results.show()")
                self.assertEqual(ev("$('meanDelta').textContent"), "平均 +18.2 ms")
                self.assertEqual(ev("Array.from($('trackResults').querySelectorAll('thead th'),c=>c.textContent)"),
                                 ["判定", "CRITICAL PERFECT", "PERFECT", "GREAT", "GOOD", "MISS"])
                self.assertEqual(ev("Array.from($('resultRows').rows[4].cells,c=>c.textContent)"),
                                 ["BREAK", "2", "2", "0", "0", "2"])
                for theme in ("industry", "classic"):
                    page.evaluate("theme=>$('previewCard').dataset.theme=theme", theme)
                    self.assertTrue(ev("""()=>{
                        const rows=$('resultRows').rows;
                        return getComputedStyle(rows[4]).backgroundColor===getComputedStyle(rows[3]).backgroundColor
                            && getComputedStyle(rows[4]).boxShadow==='none';
                    }"""))
                page.set_viewport_size({"width": 320, "height": 740})
                self.assertTrue(ev("""()=>Array.from($('trackResults').querySelectorAll('thead th'))
                    .every(th=>th.scrollWidth<=th.clientWidth+1)"""))
                ev("restart('manual',1.6,false,false,true)")
                self.assertEqual(summary(), [1, 1, "2 / 6", 1, 1, 0, 0, 0])
                self.assertEqual(ev("plan.timing.length"), 2)
                ev("restart('auto',chart.duration,false)")
                self.assertEqual(summary(), [6, 0, "6 / 6", 8, 0, 0, 0, 0])
                ev("restart('auto',null,false,true)")
                self.assertEqual(summary(), [0, 0, "0 / 6", 0, 0, 0, 0, 0])
                self.assertEqual(ev("plan.timing.length"), 0)

    def test_edge(self):
        """Exercise the bundled chart without requiring a personal media library."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Needs Playwright and Edge")
        with (
            tempfile.TemporaryDirectory() as tmp,
            LocalPlayer(self.s, Path(tmp) / "prefs.json") as server,
            sync_playwright() as pw,
        ):
            browser = pw.chromium.launch(channel="msedge", headless=True)
            try:
                page = browser.new_page()
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.goto(server.url)
                ready = page.locator("#stageState").filter(has_text="待播放")
                ready.wait_for(state="attached", timeout=10000)
                self.assertTrue(page.evaluate("time === chart.start && time < chart.beats[0]"))
                self.check_slide_sections(page)
                self.check_slide_timing(page)
                self.check_overlapping_arcs(page)
                self.check_slide_finish(page)
                self.check_dense_effects(page)
                self.check_ai_sound_clock(page)
                self.check_hold_feedback(page)
                self.check_judgments(page)
                self.assertEqual(page.input_value("#noteSkin"), "maiverse")
                if page.evaluate("NoteSkin.loaded"):
                    self.check_ex_glow(page)
                self.check_touch_layer(page)
                self.check_touch_feedback(page)
                ev = page.evaluate
                self.assertEqual(ev("$('artist').textContent"), "MAIVERSE")
                self.assertEqual(
                    ev("['1','12','13','13.0','14','14.5','14+','15','15.0','?'].map(levelText)"),
                    ["1.0", "12.0", "13.0", "13.0", "14.0", "14.5", "14+", "15.0", "15.0", "?"],
                )
                self.assertIn("6.0", ev("$('wingLevel').textContent"))
                for speed in (0.5, 1.25, 2.0):
                    page.locator("#speed").fill(str(speed))
                    self.assertEqual(ev("playRate"), speed)
                    self.assertAlmostEqual(
                        ev("(chart.notes[0].t-View.firstAppearance(chart,8,7.5))/playRate"),
                        ev("ClassicMotion.outerLead(8)"),
                    )
                    self.assertAlmostEqual(
                        ev("ClassicMotion.touchLead(7.5,chart.notes[0].hs)/playRate"),
                        ev("ClassicMotion.touchLead(7.5)"),
                    )
                page.click("#normalSpeed")
                self.assertEqual(ev("playRate"), 1)
                page.click("#settings")
                self.assertEqual(
                    ev("[!!$('showRate'),!$('skin'),!$('effects'),!$('soundPack')]"),
                    [True, True, True, True],
                )
                page.uncheck("#showRate")
                self.assertTrue(ev("$('achievementValue').hidden && $('achievementLabel').hidden"))
                page.check("#showRate")
                self.assertFalse(page.is_visible("#noteVolume"))
                page.click("#noteMix summary")
                self.assertTrue(page.is_visible("#noteVolume"))
                page.uncheck("#countIn")
                page.click("#done")
                self.assertEqual(page.evaluate("chart.beats.length"), 0)
                page.click("#play")
                page.locator("#stageState").filter(has_text="播放中").wait_for(state="attached")
                page.click("#stop")
                ready.wait_for(state="attached")
                self.assertTrue(page.evaluate("time === chart.start && combo === 0"))
                ev("restart('auto', 8, false)")
                paused = page.locator("#stageState").filter(has_text="已暂停")
                for button, target in [("#backHalf", 7.5), ("#aheadHalf", 8)]:
                    page.click(button)
                    paused.wait_for(state="attached")
                    self.assertEqual(ev("time"), target)
                for key, target in [("ArrowRight", 13), ("ArrowLeft", 8)]:
                    page.keyboard.press(key)
                    paused.wait_for(state="attached")
                    self.assertEqual(ev("time"), target)
                page.keyboard.press("Space")
                page.locator("#stageState").filter(has_text="播放中").wait_for(state="attached")
                page.keyboard.press("Space")
                paused.wait_for(state="attached")
                page.locator("#speed").fill("0.75")
                page.locator("#speed").blur()
                for key, direction in [("ArrowRight", 1), ("ArrowLeft", -1)]:
                    start = ev("time")
                    page.keyboard.down(key)
                    page.locator("#scanHint").wait_for(state="visible")
                    self.assertEqual(ev("playRate"), direction * 3)
                    # Wait for the browser audio clock to advance before key-up.
                    page.wait_for_function(
                        "([start, sign]) => (pos() - start) * sign > 0.1",
                        arg=[start, direction], timeout=3000,
                    )
                    page.keyboard.up(key)
                    paused.wait_for(state="attached")
                    self.assertGreater((ev("time") - start) * direction, 0)
                    self.assertEqual(ev("playRate"), 0.75)
                page.evaluate("restart('auto', chart.duration, false)")
                self.assertEqual(page.evaluate("combo"), len(self.s.env.notes))
                self.assertEqual(errors, [])
            finally:
                browser.close()
