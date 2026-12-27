"""Create a Windows x64 portable ZIP. Requires PyInstaller and Edge or Chrome."""
import argparse
import base64
import importlib.metadata
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from xml.etree import ElementTree

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from canvas_player import LocalPlayer, Session


def app_icon(work):
    # Compile the player SVG to a multi-size Windows icon.
    source = (ROOT / "player/maiverse.svg").read_text(encoding="utf8")
    sizes = (16, 24, 32, 48, 64, 128, 256)
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="msedge")
        except Exception:
            browser = pw.chromium.launch(channel="chrome")
        frames = browser.new_page().evaluate("""async ([svg, sizes]) => {
          const image = new Image();
          image.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
          await image.decode();
          return sizes.map(n => {
            const c = document.createElement('canvas');
            c.width = c.height = n;
            c.getContext('2d').drawImage(image, 0, 0, n, n);
            return c.toDataURL().split(',')[1];
          });
        }""", [source, sizes])
        browser.close()
    pngs = [base64.b64decode(data) for data in frames]
    icon = work / "maiverse.ico"
    offset = 6 + 16 * len(sizes)
    with icon.open("wb") as out:
        out.write(struct.pack("<HHH", 0, 1, len(sizes)))
        for n, image in zip(sizes, pngs):
            out.write(struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(image), offset))
            offset += len(image)
        out.write(b"".join(pngs))
    return icon


def copy_asset(path, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, dest)


def package(output):
    version = ElementTree.parse(ROOT / "android/AndroidManifest.xml").getroot().attrib[
        "{http://schemas.android.com/apk/res/android}versionName"
    ]
    output.mkdir(exist_ok=True, parents=True)
    name = f"MAIVERSE-{version}-Windows-x64"
    with tempfile.TemporaryDirectory(dir=output) as temp:
        work = Path(temp)
        args = [
            sys.executable, "-m", "PyInstaller", "--name", "MAIVERSE", "--onedir",
            "--windowed", "--noupx", "--log-level", "WARN", "--icon", app_icon(work),
            "--distpath", work, "--specpath", work, "--workpath", work / "build",
            "--paths", ROOT, "--hidden-import", "cmath", "--hidden-import", "imageio_ffmpeg.binaries",
            "--collect-data", "imageio_ffmpeg", "--collect-data", "playwright",
            "--exclude-module", "numpy", "--exclude-module", "pygame",
        ]
        subprocess.run([str(a) for a in args + [ROOT / "windows/launcher.py"]], check=True, cwd=ROOT)
        app = work / "MAIVERSE"
        internal = app / "_internal"
        # Explicit asset lists only. Never copy the local library, preferences or exports.
        with LocalPlayer(Session()) as player:
            for path in player.assets.values():
                rel = path.relative_to(ROOT)
                if rel.parts[0] not in {"sfx", "skins"}:
                    copy_asset(path, internal / rel)
        for module in json.loads((ROOT / "player/modules.json").read_text()):
            rel = Path("research/oc") / module
            copy_asset(ROOT / rel, internal / rel)
        for rel in ("player/modules.json", "player/export-render.js", "orbit/hand_policy.json",
                    "orbit/video_policy.json", "player/fonts/outfit-OFL.txt"):
            copy_asset(ROOT / rel, internal / rel)
        for rel in ("charts/Pulse.txt", "android/web/mobile.css", "ipad/tablet.js", "ipad/tablet.css",
                    "sfx/README.md"):
            copy_asset(ROOT / rel, app / rel)
        licenses = app / "licenses"
        copy_asset(Path(sys.base_prefix) / "LICENSE.txt", licenses / "Python.txt")
        for module in ("websockets", "playwright", "greenlet", "imageio-ffmpeg", "segno", "pyinstaller"):
            dist = importlib.metadata.distribution(module)
            for item in dist.files or []:
                if item.name.upper().startswith(("LICENSE", "COPYING", "NOTICE")) and ".dist-info" in str(item):
                    copy_asset(dist.locate_file(item), licenses / module / item.name)
        (app / "MAIVERSE-iPad.cmd").write_bytes(b'@echo off\r\nstart "" "%~dp0MAIVERSE.exe" --ipad\r\n')
        copy_asset(ROOT / "windows/使用说明.txt", app / "使用说明.txt")
        if not list((internal / "imageio_ffmpeg").rglob("ffmpeg*.exe")):
            raise RuntimeError("Missing FFmpeg")
        if not (internal / "playwright/driver/node.exe").is_file():
            raise RuntimeError("Missing Playwright driver")
        with zipfile.ZipFile(work / "portable.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(app.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(work))
        target = output / (name + ".zip")
        (work / "portable.zip").replace(target)
        print(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    package(parser.parse_args().out.resolve())
