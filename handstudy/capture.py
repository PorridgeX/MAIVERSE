"""Online glove features from a visible muted player or a local silent video.

Only pooled glove/forearm evidence and playback timestamps leave the sampler.
No recording, audio, browser profile, media URLs or credentials are used as data.
"""
import argparse
import json
import re
import time
from pathlib import Path

import cv2
import numpy as np

SIDE = 960
SIZE = 80


def evidence(img):
    """Appearance evidence, not an assumption about which hand is on which side."""
    img = cv2.resize(img, (SIZE, SIZE), interpolation=cv2.INTER_AREA)
    y, cr, cb = cv2.split(cv2.cvtColor(img, cv2.COLOR_BGR2YCrCb).astype(np.float32))
    # Black gloves, exposed arm, and light glove tips. Quantize region
    # occupancy. Discard source pixels, faces and panel artwork.
    dark = np.clip((55-y)/34, 0., 1.)
    warm = np.clip((cr-128)/18, 0., 1.)*np.clip((y-20)/35, 0., 1.)
    light = np.clip((y-148)/68, 0., 1.)*np.clip((164-cb)/36, 0., 1.)
    return np.rint(np.stack((dark, warm, light), -1)*7).astype('uint8')


def local(path, spec):
    cam = cv2.VideoCapture(str(path))
    if not cam.isOpened():
        raise ValueError(f"无法读取视频 {path}")
    try:
        x,y,w,h = spec['box']
        cam.set(cv2.CAP_PROP_POS_MSEC, spec.get("start", 0)*1000)
        while True:
            ok, frame = cam.read()
            if not ok:
                break
            t = cam.get(cv2.CAP_PROP_POS_MSEC)/1000
            if t > spec["stop"]:
                break
            frame = cv2.resize(frame, (SIDE, 540), interpolation=cv2.INTER_AREA)
            yield t, evidence(frame[y:y+h,x:x+w])
    finally:
        cam.release()


def public(spec):
    """Process the rendered panel in real time. Never access a stream directly."""
    from playwright.sync_api import sync_playwright
    bv = spec['source']
    if not re.fullmatch("BV[a-zA-Z0-9]{10}",bv):
        raise ValueError("请输入公开手元的 BV 号，或用 --local 指定本地文件")
    with sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge",headless=True,args=["--mute-audio"])
        try:
            page = browser.new_page(viewport=dict(width=SIDE,height=540))
            page.route("**/*",lambda r: r.abort() if (
                r.request.resource_type == 'media' and 'audio' in r.request.headers.get('accept','')
                or '.m4a' in r.request.url) else r.continue_())
            start = int(spec.get("start",0))
            page.goto(f"https://player.bilibili.com/player.html?bvid={bv}&autoplay=1&muted=1&danmaku=0&t={start}",
                      wait_until="domcontentloaded", timeout=20000)
            video = page.locator("video").first
            video.wait_for(state="visible",timeout=12000)
            page.mouse.move(SIDE-4,105)
            page.wait_for_timeout(3500)
            x,y,w,h = spec['box']
            clip = dict(x=x,y=y,width=w,height=h)
            last = -1.
            advanced = time.monotonic()
            while True:
                t0,muted,ended = video.evaluate("v=>[v.currentTime,v.muted||v.volume===0,v.ended]")
                if not muted:
                    raise RuntimeError("播放器未静音，停止采样")
                if ended or t0 >= spec['stop']:
                    break
                if time.monotonic()-advanced > 10:
                    raise RuntimeError("公开播放器未继续显示画面，检查视频可用性")
                if t0-last < .018:
                    page.wait_for_timeout(8)
                    continue
                buf = page.screenshot(type="jpeg",quality=85,clip=clip,timeout=8000)
                t1 = video.evaluate("v=>v.currentTime")
                if t1 < t0 or t1-t0 > .13:
                    continue
                img = cv2.imdecode(np.frombuffer(buf,np.uint8), cv2.IMREAD_COLOR)
                last = (t0+t1)*.5
                advanced = time.monotonic()
                yield last,evidence(img)
        finally:
            browser.close()


def collect(spec, target, path=None):
    times, masks = [], []
    wall = time.monotonic()
    for t, mask in (local(path,spec) if path else public(spec)):
        if times and t <= times[-1]:
            continue
        times.append(t)
        masks.append(mask)
        if len(times)%500 == 0:
            print(target.name,len(times),round(t,2),flush=True)
    if len(times)<40:
        raise ValueError("可见的有效采样点不足")
    target.parent.mkdir(exist_ok=True, parents=True)
    np.savez_compressed(target, time=np.asarray(times), masks=np.asarray(masks))
    print(target.name,len(times),round(times[0],2),round(times[-1],2),
          round(time.monotonic()-wall,1),flush=True)


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("spec",type=Path)
    ap.add_argument("name")
    ap.add_argument("--local",type=Path)
    ap.add_argument("--out",type=Path,default=Path("research/imitation"))
    args=ap.parse_args()
    config=json.loads(args.spec.read_text(encoding="utf-8-sig"))[args.name]
    collect(config,args.out/(args.name+".npz"),args.local)
