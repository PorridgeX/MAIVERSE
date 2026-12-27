"""Desktop export invariants and offline video/audio smoke tests."""

import base64
import subprocess
import tempfile
import unittest
import wave
from array import array
from http.client import HTTPConnection
from pathlib import Path

from canvas_player import LocalPlayer
from orbit.player import Session
from orbit.video import RATES, RENDERER, SIZES, encoder, filename, frames, launch, options


def config(**changes):
    values = dict(mode="auto", height=1080, fps=30, ui=False, cover=False, score=False,
                  results=False, start=None, end=None, music=True, sfx=True)
    return {**values, **changes}


class VideoTests(unittest.TestCase):
    def test_sizes_and_time_range(self):
        for height in SIZES:
            for fps in RATES:
                p = config(fps=fps, height=height, start=.25, results=True)
                self.assertEqual(options(p), p)
        self.assertFalse(options(config(start=.25, end=1, results=True))["results"])
        for invalid in (dict(start=3, end=3), dict(start=5, end=1), dict(end=2),
                        dict(start=float("nan")), dict(start=-1), dict(height=720),
                        dict(fps=24), dict(cover="yes"), dict(mode="manual")):
            with self.assertRaises(ValueError):
                options(config(**invalid))

    def test_h264_preserves_reported_range_and_timing(self):
        color = dict(matrix="bt709", primaries="bt709", transfer="iec61966-2-1")
        for full in (False, True, None):
            args = encoder("ffmpeg", "audio", "out", config(fps=120), direct=True,
                           color=dict(color, fullRange=full))
            filters = args[args.index("-bsf:v") + 1]
            self.assertIn("tick_rate=240", filters)
            self.assertIn("setts=duration=1/120/TB", filters)
            self.assertIn("matrix_coefficients=1", filters)
            self.assertIn("colour_primaries=1", filters)
            self.assertIn("transfer_characteristics=13", filters)
            if full is None:
                self.assertNotIn("video_full_range_flag", filters)
            else:
                self.assertIn(f"video_full_range_flag={int(full)}", filters)
        args = encoder("ffmpeg", "audio", "out", config(), direct=True)
        self.assertNotIn("video_full_range_flag", " ".join(args))

    def test_name_and_isolated_judge(self):
        data = dict(title='../Title<>:"X"|*?\\x', level="5")
        name = filename(data, config())
        self.assertTrue(name.startswith("MAIVERSE - "))
        self.assertEqual(Path(name).name, name)
        self.assertNotRegex(name, r'[<>:"/\\|?*]')
        live = Session()
        live.handle(dict(op="restart", mode="manual", t=2))
        private = live.for_export()
        private.handle(dict(op="restart", mode="auto", t=private.data["duration"]))
        self.assertEqual(live.mode, "manual")
        self.assertEqual(live.env.time, 2000)
        self.assertIsNot(live.env.states, private.env.states)
        self.assertNotIn("initial", live.data)
        self.assertTrue(private.env.done)
        with LocalPlayer(private, rendering=True) as srv:
            self.assertIsNone(srv.export)
            # Fetch the shared result page before closing the private server.
            # On Windows an immediate shutdown can race its first socket poll.
            conn = HTTPConnection(srv.origin.removeprefix("http://"), timeout=5)
            try:
                conn.request("GET", srv.token)
                page = conn.getresponse()
                self.assertEqual(page.status, 200)
                self.assertIn(b'id="awardTitle"', page.read())
            finally:
                conn.close()

    @staticmethod
    def pulse(path, length, time):
        samples = array("h", [0]) * round(length * 48000)
        i = round(time * 48000)
        samples[i:i+240] = array("h", [16000, -16000, 0, 0] * 60)
        with wave.open(str(path), "wb") as wav:
            wav.setparams((1, 2, 48000, 0, "NONE", ""))
            wav.writeframes(samples.tobytes())

    def chart(self, root):
        path = root / "maidata.txt"
        path.write_text("&title=Export\n&first=1\n&lv_5=14\n&inote_5=(120)1b,E", encoding="utf8")
        self.pulse(root / "track.wav", 2.25, .875)
        return Session(path, 5)

    def test_export_selected_clip_from_player(self):
        try:
            from imageio_ffmpeg import get_ffmpeg_exe
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Requires desktop video packages")
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
            root = Path(tmp).resolve()
            session = self.chart(root)
            with LocalPlayer(session, root / "prefs.json") as srv, launch(pw) as browser:
                srv.export.folder = root / "video"
                p = browser.new_page()
                p.goto(srv.url)
                p.locator("#previewCard[data-transport=ready]").wait_for(state="attached")
                p.evaluate("""async()=>{
                    $('audioOffset').value=125;
                    $('sfx').checked=false;
                    await restart('auto',.5,false);
                }""")
                p.keyboard.press("BracketLeft")
                p.evaluate("restart('auto',1.5,false)")
                p.keyboard.press("BracketRight")
                p.keyboard.press("Control+e")
                self.assertEqual(p.input_value("#vStart"), "00:00.500")
                self.assertEqual(p.input_value("#vEnd"), "00:01.500")
                self.assertTrue(p.is_disabled("#vOutro"))
                p.click("#vToEnd")
                self.assertTrue(p.is_enabled("#vOutro"))
                p.click("#vOutro")
                p.click("#vHereOut")
                self.assertFalse(p.is_checked("#vOutro"))
                p.click("#vStartJob")
                p.locator("#vReveal").wait_for(state="visible", timeout=30000)
                self.assertEqual(p.evaluate("pos()"), 1.5)
                self.assertFalse((root / "prefs.json").exists())
                result, = srv.export.folder.glob("*.mp4")
                self.assertFalse(list(srv.export.folder.glob(".render-*")))
                cmd = [get_ffmpeg_exe(), "-hide_banner", "-i", str(result)]
                probe = subprocess.run(cmd + ["-f", "null", "-"], check=True, capture_output=True)
                log = probe.stderr.decode("utf8", "replace")
                self.assertIn("1920x1080", log)
                self.assertIn("60 fps", log)
                self.assertRegex(log, r"frame=\s*60\s")
                pcm = subprocess.check_output(cmd + ["-v", "error", "-vn", "-ac", "1",
                                                   "-ar", "48000", "-f", "s16le", "-"])
                # 875 ms in the backing track, advanced by 125 ms, cut at 500 ms.
                signal = array("h", pcm)
                onset = next(i for i, x in enumerate(signal) if abs(x) > 1500)
                self.assertAlmostEqual(onset / 48000, .25, delta=.003)

    def test_accelerated_ui_orders_independent_encoders(self):
        """Exercise the real compositor and judge without requiring a particular GPU."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Requires desktop browser")
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
            session = self.chart(Path(tmp))
            with LocalPlayer(session, rendering=True) as srv, launch(pw) as browser:
                p = browser.new_page(viewport={"width": 1920, "height": 1080})
                cdp = p.context.new_cdp_session(p)
                cdp.send("Emulation.setDeviceMetricsOverride", dict(
                    width=1920, height=1080, mobile=False, deviceScaleFactor=4/3))
                p.add_init_script("""window.orbitRendering=true;
                    // Simulate a driver capped at nominal 30 Hz. Each encoder delivers
                    // all its groups at flush, interleaving groups from the two workers.
                    window.VideoEncoder=class {
                      static async isConfigSupported(s){return {supported:s.framerate===30};}
                      constructor({output}){this.output=output;this.frames=[];this.encodeQueueSize=0;}
                      configure(settings){this.config=settings;window.lastCodec=settings.codec;}
                      encode(f,{keyFrame}){
                        const timestamp=f.timestamp, index=Math.round(timestamp*120/1e6);
                        if(f.displayWidth!==this.config.width||f.displayHeight!==this.config.height)
                          throw Error('wrong size');
                        const group=this.config.height===2160?32:16;
                        if(keyFrame!==(index%group===0))throw Error('wrong key frame');
                        this.frames.push({timestamp,type:keyFrame?'key':'delta',byteLength:1,
                          copyTo:bytes=>{bytes[0]=index;}});
                      }
                      async flush(){
                        const colorSpace={fullRange:true,matrix:"bt709"};
                        this.frames.forEach((f,i)=>this.output(f,i?{}:{decoderConfig:{colorSpace}}));
                      }
                      close(){}
                    };
                """)
                p.goto(srv.url)
                p.locator("#previewCard[data-transport=ready]").wait_for(state="attached")
                p.evaluate(RENDERER.read_text(encoding="utf8"))
                params = config(start=.25, end=1.275, height=1440, fps=120, ui=True,
                                score=True, cover=True, sfx=False, binary=True)
                p.evaluate("p => OrbitRender.prepare(p)", params)
                info = p.evaluate("OrbitRender.mix()")
                # A PCM block is larger than the normal control message limit.
                size = p.evaluate("OrbitRender.pcm(0, 48000)")
                self.assertEqual(size, 48000 * 4)
                self.assertEqual(len(srv.take_render_block(size)), size)
                with self.assertRaises(RuntimeError):
                    srv.take_render_block(size)
                layers = p.evaluate("OrbitRender.accelerate()")
                self.assertEqual(layers["lanes"], 2)
                self.assertTrue(layers["plate"])
                for layer in ("disc", "plate"):
                    opts = dict(format="png", optimizeForSpeed=True)
                    if layer == "disc":
                        opts["clip"] = layers["clip"]
                    png = cdp.send("Page.captureScreenshot", opts)["data"]
                    p.evaluate("a=>OrbitRender.installImage(...a)", [png, layer])
                # No further screenshots may be used while playing, even with both rails.
                parts = list(frames(p, None, params, info, direct=True,
                                    receive=srv.take_render_block))
                self.assertEqual(p.evaluate("OrbitRender.colorSpace()"),
                                 {"fullRange": True, "matrix": "bt709"})
                self.assertEqual(parts[-1][0], 123)
                self.assertEqual(b"".join(data for _, data in parts), bytes(range(123)))
                self.assertEqual(p.text_content("#rateNumber"), "101.0000")
                self.assertEqual(p.evaluate("window.lastCodec"), "avc1.640034")

                # 4K120 uses longer groups with the same frame order. Include
                # a partial final group and exercise the chart-only path.
                p.evaluate("OrbitRender.restore()")
                cdp.send("Emulation.setDeviceMetricsOverride", dict(
                    width=1920, height=1080, mobile=False, deviceScaleFactor=2))
                params.update(height=2160, ui=False, score=False, cover=False)
                p.evaluate("p => OrbitRender.prepare(p)", params)
                info = p.evaluate("OrbitRender.mix()")
                layers = p.evaluate("OrbitRender.accelerate()")
                self.assertEqual(layers["lanes"], 2)
                self.assertEqual(p.evaluate("window.lastCodec"), "avc1.4d003d")
                parts = frames(p, None, params, info, direct=True, receive=srv.take_render_block)
                self.assertEqual(b"".join(data for _, data in parts), bytes(range(123)))

    def test_tail_waits_for_break_and_reveals_real_results(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Requires desktop browser")
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
            root = Path(tmp).resolve()
            session = self.chart(root)
            self.pulse(root / "cheer.wav", 2.75, 2.5)
            with LocalPlayer(session, rendering=True) as srv, launch(pw) as browser:
                name = "break_cheer_classic"
                if name not in srv.samples:
                    srv.samples.append(name)
                srv.assets["sfx/" + name + ".wav"] = root / "cheer.wav"
                p = browser.new_page(viewport=dict(width=1920, height=1080),
                                     reduced_motion="no-preference")
                p.add_init_script("window.orbitRendering = true")
                p.goto(srv.url)
                p.locator("#previewCard[data-transport=ready]").wait_for(state="attached")
                p.evaluate(RENDERER.read_text(encoding="utf8"))
                p.evaluate("p => OrbitRender.prepare(p)", config(start=1.5, results=True,
                                                                  fps=60, ui=True, score=True))
                info = p.evaluate("OrbitRender.mix()")
                self.assertEqual(info, {"drainFrame": 135, "frames": 405})
                # An effect which started before the in-point is still audible two seconds in.
                sound = p.evaluate("OrbitRender.pcm(2*48000,480)")
                self.assertGreater(max(array("h", base64.b64decode(sound))), 1000)
                p.evaluate("OrbitRender.frame(134)")
                self.assertTrue(p.is_hidden("#trackResults"))
                self.assertFalse(p.is_visible("#wing"))
                self.assertTrue(p.is_visible(".stageScore"))
                p.evaluate("OrbitRender.frame(135)")
                self.assertTrue(p.is_visible("#trackResults.finale.measured"))
                self.assertEqual(p.text_content("#resultRate"), "101.0000")
                self.assertTrue(p.evaluate("""()=>{
                  const a=$('trackResults').getAnimations({subtree:true});
                  return a.length>0 && a.every(x=>x.currentTime===0);
                }"""))
                p.evaluate("OrbitRender.frame(222)")
                self.assertGreater(p.evaluate("Number(getComputedStyle(document.querySelector('.maximumType')).opacity)"), .9)
                p.evaluate("OrbitRender.frame(404)")
                self.assertTrue(p.is_visible("#trackResults.maximum .maxSeal"))
                self.assertFalse(p.is_visible("#resultTransition"))
                self.assertTrue(p.evaluate("""$('trackResults').getAnimations({subtree:true})
                    .some(a=>a.effect.getTiming().iterations===Infinity && a.currentTime>4400)"""))
