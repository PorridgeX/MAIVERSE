"""Local MP4 export from a private, frame-stepped copy of the Canvas player."""

import base64
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
import wave
from datetime import datetime
from itertools import chain
from pathlib import Path

SIZES = {1080: 1920, 1440: 2560, 2160: 3840}
RATES = (30, 60, 90, 120)
SAMPLE_RATE = 48000
RENDERER = Path(__file__).resolve().parents[1] / "player" / "export-render.js"


class Cancelled(Exception):
    pass


def options(values):
    if not isinstance(values, dict):
        raise ValueError("缺少导出设置")
    result = {}
    for key, choices in (("mode", ("auto", "ai")), ("height", SIZES), ("fps", RATES)):
        value = values.get(key)
        if type(value) not in (str, int) or value not in choices:
            raise ValueError("不支持的演示模式、分辨率或帧率")
        result[key] = value
    for key in ("ui", "cover", "score", "results", "music", "sfx"):
        value = values.get(key)
        if type(value) is not bool:
            raise ValueError("缺少画面或声音设置")
        result[key] = value
    # None chooses the real beginning (including count-in) or the drained end.
    for key in ("start", "end"):
        value = values[key]
        if value is not None and (type(value) not in (float, int) or not 0 <= value <= 86400):
            raise ValueError("时间超出范围")
        result[key] = value
    if result["end"] is not None:
        if result["start"] is None or result["end"] <= result["start"]:
            raise ValueError("结束时间应晚于开始时间")
        result["results"] = False
    return result


def filename(data, params):
    title = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", str(data["title"])).strip(". ")[:60]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    mode = params["mode"].upper()
    level = {"1": "EASY", "2": "BASIC", "3": "ADVANCED", "4": "EXPERT",
             "5": "MASTER", "6": "ReMASTER", "7": "UTAGE"}.get(str(data["level"]), "CUSTOM")
    return f"MAIVERSE - {title} - {level} - {mode} - {params['height']}p{params['fps']} - {stamp}.mp4"


def encoder(exe, audio, output, params, direct=False, color=None):
    fps = str(params["fps"])
    if direct:
        # WebCodecs returns a checked, non-reordered Annex B stream.
        source = ["-f", "h264", "-r", fps, "-i", "pipe:0"]
        # Explicit sample lengths also fix the last frame on hardware encoders
        # whose nominal rate differs from the requested offline frame rate.
        metadata = f"h264_metadata=tick_rate={2 * params['fps']}"
        # Carry the encoder's actual range through Annex B to the MP4. A
        # shared D3D surface can be full-range even on the same GPU that
        # produces limited-range frames when given CPU pixel buffers.
        if color:
            if type(color.get("fullRange")) is bool:
                metadata += f":video_full_range_flag={int(color['fullRange'])}"
            if color.get("matrix") == "bt709":
                metadata += ":matrix_coefficients=1"
            if color.get("primaries") == "bt709":
                metadata += ":colour_primaries=1"
            transfer = {"bt709": 1, "iec61966-2-1": 13}.get(color.get("transfer"))
            if transfer:
                metadata += f":transfer_characteristics={transfer}"
        codec = ["-c:v", "copy", "-bsf:v", f"{metadata},setts=duration=1/{fps}/TB"]
    else:
        source = ["-f", "image2pipe", "-framerate", fps, "-vcodec", "mjpeg", "-i", "pipe:0"]
        codec = [
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
            "-vf", "scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        ]
    return [
        exe, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        *source, "-i", str(audio), *codec, "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", str(output),
    ]


def read_block(data, receive):
    if isinstance(data, int):
        if receive is None:
            raise RuntimeError("缺少导出数据接收端")
        return receive(data)
    return base64.b64decode(data)


def frames(page, cdp, params, info, direct, receive=None):
    """Yield (number of frames completed, bytes to pipe), with bounded buffering."""
    total, drain = info["frames"], info["drainFrame"]
    i = 0
    native_results = False
    settled = total
    while i < total:
        if direct and i == drain:
            tail = page.evaluate("OrbitRender.prepareResults()")
            native_results, settled = tail["native"], tail["settled"]
            if native_results:
                png = cdp.send("Page.captureScreenshot", {
                    "format": "png", "optimizeForSpeed": True,
                })["data"]
                page.evaluate("png => OrbitRender.installImage(png, 'end')", png)
        end = i + 1
        jpeg = None
        if direct and (i < drain or native_results or i > settled):
            # Never step over the hand-off to the results. After the reveal
            # finishes the same still is encoded with fresh frame timestamps.
            end = min(drain if i < drain else total, i + (24 if params["height"] < 2160 else 16))
        else:
            if not direct or i != drain:
                jpeg = page.evaluate("i => OrbitRender.frame(i)", i)
            if not jpeg:
                jpeg = cdp.send("Page.captureScreenshot", {
                    "format": "jpeg", "quality": 95, "optimizeForSpeed": True,
                })["data"]
        if direct:
            data = page.evaluate("args => OrbitRender.encode(...args)", [i, end, end == total, jpeg])
            chunk = read_block(data, receive)
        else:
            chunk = base64.b64decode(jpeg)
            if i == 0 or i == drain:
                # Check both canvas and composited frames at the actual output density.
                j = chunk.find(b"\xff\xc0") + 5
                h = int.from_bytes(chunk[j:j+2], "big")
                w = int.from_bytes(chunk[j+2:j+4], "big")
                if (w, h) != (SIZES[params["height"]], params["height"]):
                    raise RuntimeError(f"渲染尺寸异常 {w} × {h}，请更新浏览器后重试")
        yield end, chunk
        i = end


def launch(playwright):
    from playwright.sync_api import Error

    flags = [
        "--mute-audio", "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding", "--hide-scrollbars",
        "--force-high-performance-gpu", "--disable-frame-rate-limit", "--disable-gpu-vsync",
    ]
    if os.name == "nt":
        # Let the private render browser pass D3D textures to the encoder.
        # Chromium still checks adapter and driver compatibility.
        flags.append("--enable-features=MediaFoundationSharedImageEncode,MediaFoundationD3DVideoProcessing")
    for channel in ("msedge", "chrome", None):
        try:
            return playwright.chromium.launch(
                channel=channel, headless=True, args=flags,
            )
        except Error:
            continue
    raise RuntimeError("视频渲染需要本机安装 Microsoft Edge 或 Google Chrome")


class VideoExport:
    """One cancellable job per desktop player. No client-provided file paths."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self._lock = threading.Lock()
        self._job = None
        self._stop = threading.Event()
        self._status = {"state": "idle"}
        self._last = None

    @property
    def running(self):
        return bool(self._job and self._job.is_alive())

    def close(self):
        if self.running:
            self._stop.set()
            self._job.join(timeout=5)

    def _update(self, **changes):
        with self._lock:
            self._status.update(changes)

    def _check(self):
        if self._stop.is_set():
            raise Cancelled()

    def request(self, message, session, server_class):
        action = message["action"]
        if action == "start":
            params = options(message["options"])
            prefs = message["settings"]
            if not isinstance(prefs, dict):
                raise ValueError("播放器设置无效")
            prefs = dict(prefs, speed=1, keys=False, muted=False, showRate=params["score"],
                         sfx=params["sfx"])
            if not params["music"]:
                prefs["volume"] = 0
            if not params["sfx"]:
                prefs["countIn"] = False
            with self._lock:
                if self.running:
                    raise ValueError("已有视频正在导出")
                snapshot = session.for_export()
                self._stop.clear()
                self._status = dict(state="running", stage="准备谱面", progress=0,
                                    title=snapshot.data["title"], options=params)
                self._job = threading.Thread(
                    target=self._run, args=(snapshot, prefs, params, server_class),
                    name="MAIVERSE-export", daemon=True,
                )
                self._job.start()
        elif action == "cancel":
            with self._lock:
                if self._status["state"] == "running":
                    self._stop.set()
                    self._status.update(stage="正在取消")
        elif action == "reveal":
            if not self._last or not self._last.is_file():
                raise ValueError("视频文件已移走或删除")
            if os.name == "nt":
                subprocess.Popen(["explorer.exe", "/select,", str(self._last)])
            else:
                import sys
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(self.folder)])
        elif action != "status":
            raise ValueError("未知的视频操作")
        with self._lock:
            return self._status.copy()

    def _run(self, session, prefs, params, server_class):
        try:
            from imageio_ffmpeg import get_ffmpeg_exe
            from playwright.sync_api import sync_playwright

            self.folder.mkdir(parents=True, exist_ok=True)
            target = self.folder / filename(session.data, params)
            exe = get_ffmpeg_exe()
            with tempfile.TemporaryDirectory(prefix=".render-", dir=self.folder) as tmp:
                work = Path(tmp)
                with server_class(session, work / "prefs.json", rendering=True) as server:
                    server.save_settings(prefs)
                    self._check()
                    with sync_playwright() as playwright:
                        browser = launch(playwright)
                        try:
                            self._render(browser, server.url, work, params, exe, server.take_render_block)
                        finally:
                            browser.close()
                with self._lock:
                    self._check()
                    (work / "output.mp4").replace(target)
                    self._last = target
                    self._status.update(state="done", stage="导出完成", progress=1,
                                        file=target.name, path=str(target))
        except Cancelled:
            self._update(state="cancelled", stage="已取消导出")
        except Exception as exc:
            logging.getLogger(__name__).exception("Video export failed")
            if isinstance(exc, ImportError):
                reason = "缺少导出组件，请通过 MAIVERSE.cmd 重新启动"
            else:
                reason = str(exc).splitlines()[0][:220] if str(exc) else type(exc).__name__
            self._update(state="error", stage="导出失败", error=reason)

    def _render(self, browser, url, work, params, exe, receive=None):
        self._check()
        page = browser.new_page(viewport={"width": 1920, "height": 1080},
                                reduced_motion="no-preference")
        # Screen metrics and capture must be set on the same CDP session. Otherwise
        # Edge returns CSS pixels even when the canvas used the requested density.
        cdp = page.context.new_cdp_session(page)
        cdp.send("Emulation.setDeviceMetricsOverride", {
            "width": 1920, "height": 1080, "mobile": False,
            "deviceScaleFactor": params["height"] / 1080,
        })
        page.add_init_script("window.orbitRendering = true")
        page.goto(url)
        page.locator("#previewCard[data-transport=ready]").wait_for(state="attached")
        self._check()
        self._update(stage="规划双手动作" if params["mode"] == "ai" else "准备画面", progress=.015)
        page.evaluate(RENDERER.read_text(encoding="utf-8"))
        params = dict(params, binary=receive is not None)
        page.evaluate("p => OrbitRender.prepare(p)", params)
        self._check()
        self._update(stage="混合音乐和音效", progress=.035)
        info = page.evaluate("OrbitRender.mix()")
        total = info["frames"]
        samples = total * SAMPLE_RATE // params["fps"]
        audio = work / "mix.wav"
        with wave.open(str(audio), "wb") as stream:
            stream.setparams((2, 2, SAMPLE_RATE, samples, "NONE", ""))
            for offset in range(0, samples, SAMPLE_RATE * 2):
                self._check()
                size = min(samples - offset, SAMPLE_RATE * 2)
                data = page.evaluate("a => OrbitRender.pcm(...a)", [offset, size])
                stream.writeframesraw(read_block(data, receive))
        page.evaluate("OrbitRender.releaseAudio()")
        self._check()
        self._update(stage="生成视频", progress=.07, frames=total, duration=total / params["fps"])
        from playwright.sync_api import Error

        for parallel in (True, False):
            layers = None
            try:
                layers = page.evaluate("multi => OrbitRender.accelerate(multi)", parallel)
                if not layers:
                    break
                # The clean chart needs no screenshots. Stage/UI need a single
                # lossless background plus an optional turntable texture.
                if layers.get("plate"):
                    for layer in ("disc", "plate"):
                        capture = {"format": "png", "optimizeForSpeed": True}
                        if layer == "disc":
                            if not layers.get("clip"):
                                continue
                            capture["clip"] = layers["clip"]
                        png = cdp.send("Page.captureScreenshot", capture)["data"]
                        page.evaluate("a => OrbitRender.installImage(...a)", [png, layer])
                        self._check()
                self._update(stage="生成视频", hardware=layers["hardware"])
                self._encode(page, cdp, params, info, work, exe, direct=True, receive=receive)
                return
            except (Error, RuntimeError):
                self._check()
                logging.getLogger(__name__).info("Video encoder fallback", exc_info=True)
                self._update(stage="切换到兼容编码", progress=.07, hardware=False, eta=0, frame=0, factor=0)
                page.evaluate("OrbitRender.restore()")
                page.evaluate("p => OrbitRender.prepare(p)", params)
                # Retry a single stream if the driver limits concurrent sessions.
                if layers and layers["lanes"] == 1:
                    break
        self._update(stage="生成视频 · 兼容模式")
        self._encode(page, cdp, params, info, work, exe, direct=False)

    def _encode(self, page, cdp, params, info, work, exe, *, direct, receive=None):
        audio = work / "mix.wav"
        total = info["frames"]
        output = work / "output.mp4"
        start = last = time.monotonic()
        blocks = frames(page, cdp, params, info, direct, receive)
        color = None
        if direct:
            # The first output callback supplies the stream metadata. Initial
            # batches may be empty while the hardware queue is filling up.
            for first in blocks:
                self._check()
                if first[1]:
                    color = page.evaluate("OrbitRender.colorSpace()")
                    blocks = chain((first,), blocks)
                    break
            else:
                raise RuntimeError("编码器未输出视频")
        with (work / "encode.log").open("w+b") as log:
            proc = subprocess.Popen(encoder(exe, audio, output, params, direct, color), stdin=subprocess.PIPE,
                                    stdout=subprocess.DEVNULL, stderr=log,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                for completed, chunk in blocks:
                    self._check()
                    proc.stdin.write(chunk)
                    now = time.monotonic()
                    if now - last >= .3 or completed == total:
                        last = now
                        speed = completed / max(.01, now - start)
                        self._update(progress=.07 + .91 * completed / total, frame=completed,
                                     factor=round(speed / params["fps"], 2),
                                     eta=round((total - completed) / speed))
                self._check()
                self._update(stage="正在封装 MP4", progress=.99)
                proc.stdin.close()
                while proc.poll() is None:
                    if self._stop.wait(.15):
                        raise Cancelled()
                if proc.returncode or not output.stat().st_size:
                    raise BrokenPipeError
            except BrokenPipeError as exc:
                log.seek(0)
                detail = log.read(1500).decode("utf-8", "replace")
                raise RuntimeError("视频编码失败，请检查硬盘空间。" + detail) from exc
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                if not proc.stdin.closed:
                    try:
                        proc.stdin.close()
                    except OSError:
                        pass
