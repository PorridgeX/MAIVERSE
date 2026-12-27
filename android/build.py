"""Build an offline APK with Windows SDK tools and a JDK. Run with the MAIVERSE venv."""
import argparse
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from canvas_player import LocalPlayer, Session

# Keep the existing SDK cache and signing key so 1.1.0 users can update in place.
OUT = Path(os.environ.get("ORBIT_ANDROID", ROOT.parent / "OrbitLab-Android")).resolve()
JDK = Path(os.environ.get("JAVA_HOME", "C:/Program Files/Java/jdk-17")) / "bin"
TOOLS = OUT / "android-15"
JAR = OUT / "android-35/android.jar"
APK = OUT / "MAIVERSE.apk"
DEPS = [
    ("https://dl.google.com/android/repository/build-tools_r35_windows.zip",
     "5753c679a1b90bcf6fbc9945a2ce39dfb9e74f1df0831a1e1866ae5b594326f0", TOOLS / "aapt2.exe"),
    ("https://dl.google.com/android/repository/platform-35_r02.zip",
     "0988cacad01b38a18a47bac14a0695f246bc76c1b06c0eeb8eb0dc825ab0c8e0", JAR),
    ("https://registry.npmjs.org/pyodide/-/pyodide-0.27.7.tgz",
     "89d5d952675eb08e11286e52c7238f1248ce71726e896db9703e73bef23dc343", OUT / "package/pyodide.js"),
]


def run(*args, **kwargs):
    subprocess.run([str(a) for a in args], check=True, **kwargs)


def prepare():
    OUT.mkdir(parents=True, exist_ok=True)
    for url, checksum, value in DEPS:
        if value.exists():
            continue
        src = OUT / url.split("/")[-1]
        if not src.exists():
            run("curl.exe", "-fLSs", "--retry", 3, "-o", src, url)
        if hashlib.sha256(src.read_bytes()).hexdigest() != checksum:
            raise ValueError(f"Unexpected download: {src}")
        if src.suffix == ".zip":
            with zipfile.ZipFile(src) as dep:
                dep.extractall(OUT)
        else:
            with tarfile.open(src) as dep:
                dep.extractall(OUT, filter="data")


def patch(file, changes):
    text = file.read_text(encoding="utf-8")
    for old, new in changes:
        if text.count(old) != 1:
            raise ValueError(f"{file.name} integration point changed: {old}")
        text = text.replace(old, new)
    file.write_text(text, encoding="utf-8")


def assets(dest):
    # Share the desktop allowlist. No user library, settings, history or replays.
    with LocalPlayer(Session()) as player:
        for name, path in player.assets.items():
            if name.startswith(("skin/", "effects/", "sfx/")):
                continue
            target = dest / name
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(path, target)
        (dest / "samples.json").write_text("[]")
    for name in ("pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "pyodide-lock.json", "python_stdlib.zip"):
        shutil.copyfile(OUT / "package" / name, dest / name)
    shutil.copytree(HERE / "web", dest, dirs_exist_ok=True)
    shutil.copyfile(HERE / "MPL-2.0.txt", dest / "MPL-2.0.txt")
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", dest / "Python-LICENSE.txt")
    (dest / "NOTICE.txt").write_text("Pyodide 0.27.7 (MPL-2.0) source: https://github.com/pyodide/pyodide/tree/0.27.7\n"
                                     "CPython 3.12.7: https://github.com/python/cpython/tree/v3.12.7\n")
    with zipfile.ZipFile(dest / "engine.zip", "w", zipfile.ZIP_DEFLATED) as z:
        # Keep the engine offline. Explicitly include the local hand planner,
        # leaving out the desktop-only renderer, training code and media.
        modules = (
            "__init__ chart engine library player replay sensors stars zones "
            "palms hand_policy hands motion comfort gestures alternation rail_brushes touch_strokes"
        )
        z.write(ROOT / "orbit/hand_policy.json", "orbit/hand_policy.json")
        for module in modules.split():
            z.write(ROOT / "orbit" / (module + ".py"), "orbit/" + module + ".py")
        for name in ("player/modules.json", "charts/Pulse.txt"):
            z.write(ROOT / name, name)
        for name in json.loads((ROOT / "player/modules.json").read_text()):
            z.write(ROOT / "research/oc" / name, "research/oc/" + name)
        z.write(HERE / "mobile.py", "mobile.py")
    patch(dest / "index.html", [
        ('<script defer src="client.js">', '<link rel="stylesheet" href="mobile.css">\n<link rel="stylesheet" href="phone.css">\n<script defer src="mobile.js"></script>\n<script defer src="client.js">'),
        ('<body>', '''<body>
<div id="boot"><strong>MAI<em>VERSE</em></strong><span id="bootText">正在加载本地播放器…</span></div>
<dialog id="scan"><span id="scanText"></span></dialog>'''),
        ('<button id="refreshLibrary"', '<button id="folder">选择文件夹</button><button id="refreshLibrary"'),
        ('<div id="stageInfo"', '<button id="exitWide" aria-label="退出全屏">✕</button><div id="stageInfo"'),
        ('导入谱面</button>', '选择曲库文件夹</button>'),
        ('导入谱面 (F2)', '选择曲库文件夹'),
        (' autocomplete="off" placeholder=', ' autocomplete="off" enterkeyhint="search" placeholder='),
        (' autofocus>', '>'),
    ])
    patch(dest / "client.js", [
        ('new WebSocket(new URL("events", location.href.replace("http:", "ws:")))', 'mobilePlayer()'),
        ('"audio?"+id', '"audio/"+chart.song+"?v="+id'),
        ('"cover?"+id', '"cover/"+chart.song+"?v="+id'),
        ('await panel.requestFullscreen()', 'panel.classList.add("wide")'),
        ('const wide=width>=1000 && height>=415 && width-height>=440;',
         'const wide=width>=620 && height>=180 && width-height>=342;'),
        ('width>0&&width<=710&&height-width>=188', 'width>0&&height-width>=188'),
    ])
    # Share the actual desktop artwork. phone.css fits the deck to a short
    # landscape rail or a portrait strip without changing the iPad/site CSS.
    desktop_deck = "(min-width:1080px) and (min-height:580px)"
    phone_deck = "(min-width:680px) and (min-height:300px), (min-height:600px)"
    patch(dest / "identity.css", [(desktop_deck, phone_deck)])
    patch(dest / "kinetic.css", [
        (desktop_deck, phone_deck),
        ("@media(min-width:711px) and (aspect-ratio > 4/5){", "@media all{"),
        ("@media(min-width:961px){", "@media all{"),
    ])
    patch(dest / "library.js", [
        (desktop_deck, phone_deck),
        ('dialog.showModal();query.focus();query.select();', 'dialog.showModal();'),
        ('return {open,adjacent,sync};', '''async function reopen(){
    entries=[];queue=[];query.value=tier.value=rating.value=version.value="";
    await open();
  }
  return {open,adjacent,sync,reopen};'''),
        ('    updateMenus();\n    list.querySelector', '''    updateMenus();
    if(!matches.length && entries.length)setGroups(true,true);
    list.querySelector'''),
    ])


def sign(src):
    keys = OUT / "keys"
    keys.mkdir(exist_ok=True)
    ks, password = keys / "orbit.p12", keys / "password.txt"
    if not ks.exists() and not password.exists():
        password.write_text(secrets.token_hex(32))
    env = dict(os.environ, ORBIT_KEY=password.read_text().strip())
    if not ks.exists():
        run(JDK / "keytool.exe", "-genkeypair", "-keystore", ks, "-storetype", "PKCS12",
            "-alias", "orbitlab", "-keyalg", "RSA", "-keysize", "3072", "-validity", "10000",
            "-storepass:env", "ORBIT_KEY", "-dname", "CN=MAIVERSE", env=env)
    signer = [JDK / "java.exe", "-jar", TOOLS / "lib/apksigner.jar"]
    signed = src.with_name("signed.apk")
    run(*signer, "sign", "--ks", ks, "--ks-pass", "env:ORBIT_KEY", "--out", signed, src, env=env)
    run(*signer, "verify", "--verbose", signed)
    os.replace(signed, APK)
    print(f"{APK}  {APK.stat().st_size:,} bytes")


def build(*, side_by_side=False):
    prepare()
    with tempfile.TemporaryDirectory(dir=OUT) as temp:
        work = Path(temp)
        classes, dex, site = work / "classes", work / "dex", work / "assets"
        for path in (classes, dex, site):
            path.mkdir()
        run(JDK / "javac.exe", "-encoding", "UTF-8", "-source", "8", "-target", "8",
            "-bootclasspath", os.pathsep.join(map(str,[TOOLS / "core-lambda-stubs.jar", JAR])), "-d", classes, HERE / "Library.java", HERE / "MainActivity.java")
        with zipfile.ZipFile(work / "code.jar", "w") as jar:
            for file in classes.rglob("*.class"):
                jar.write(file, file.relative_to(classes))
        run(JDK / "java.exe", "-cp", TOOLS / "lib/d8.jar", "com.android.tools.r8.D8",
            "--release", "--lib", JAR, "--min-api", "26", "--output", dex, work / "code.jar")
        run(TOOLS / "aapt2.exe", "compile", "--dir", HERE / "res", "-o", work / "res.zip")
        unsigned = work / "base.apk"
        manifest = HERE / "AndroidManifest.xml"
        if side_by_side:
            # A separately signed build must not displace an existing install.
            manifest = Path(shutil.copy(manifest, work))
            patch(manifest, [
                ('package="app.orbitlab.player"', 'package="app.orbitlab.player.industry"'),
            ])
        run(TOOLS / "aapt2.exe", "link", "-I", JAR, "--manifest", manifest,
            "-o", unsigned, work / "res.zip")
        assets(site)
        with zipfile.ZipFile(unsigned, "a", zipfile.ZIP_DEFLATED) as z:
            z.write(dex / "classes.dex", "classes.dex")
            for file in site.rglob("*"):
                if file.is_file():
                    z.write(file, file.relative_to(work))
        run(TOOLS / "zipalign.exe", "-f", "4", unsigned, work / "aligned.apk")
        sign(work / "aligned.apk")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--side-by-side", action="store_true", help="Use a separate app ID alongside 1.0.1")
    build(side_by_side=parser.parse_args().side_by_side)
