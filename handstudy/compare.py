"""Replay a fixed chart split with both policies through the unmodified manual judge."""
import csv
from concurrent.futures import ProcessPoolExecutor
import json
from math import dist
from pathlib import Path

from orbit.chart import fields, level_keys, parse
from orbit.engine import Env
from orbit.hands import plan_hands, MAX_SPEED
from orbit.replay import Stream
from train_hands import split_charts, ROOT

OUT=ROOT/"research"/"imitation"


def compare(file):
    s=file.read_text(encoding="utf-8-sig")
    rows=[]
    for level in level_keys(fields(s)):
        chart=parse(s,level)
        row=dict(song=chart.title,level=level,notes=len(chart.notes))
        both=[]
        for tag,mode in (("original",False),("video",True)):
            env=Env(chart,record=False)
            plan=plan_hands(chart,env.start,video_hands=mode)
            Stream(plan.actions).play(env,env.stop)
            assert env.done and len(env.results)==len(chart.notes) and not env.down
            assert all(t<u for (t,_),(u,_) in zip(plan.actions,plan.actions[1:]))
            row[tag+"_score"]=round(env.achievement,6)
            row[tag+"_miss"]=env.counts["MISS"]
            row[tag+"_violations"]=sum(b[0]<=a[0] or dist(b[1:3],a[1:3])>
                (b[0]-a[0])*1000*MAX_SPEED+.0001 for r in plan.tracks for a,b in zip(r,r[1:]))
            both.append(plan)
        row.update(changed=both[0].tracks!=both[1].tracks)
        rows.append(row)
    return rows


def main():
    files,_=split_charts(ROOT/"charts",2212,1500,48)[2]
    sources=json.loads(Path(__file__).with_name("sources.json").read_text(encoding="utf8"))
    avoid={v["chart"].split('-')[0] for v in sources.values()} | {'11879'}
    avoid_names={fields(f.read_text(encoding='utf-8-sig'))["title"].casefold()
                 for f in (ROOT/"charts").glob("*/maidata.txt") if f.parent.name[:5] in avoid}
    files=[f for f in files if fields(f.read_text(encoding='utf-8-sig'))["title"].casefold() not in avoid_names]
    with ProcessPoolExecutor(max_workers=4) as pool:
        data=[r for batch in pool.map(compare,files,chunksize=3) for r in batch]
    OUT.mkdir(parents=True,exist_ok=True)
    with (OUT/"gameplay.csv").open("w",encoding="utf-8-sig",newline="") as f:
        wr=csv.DictWriter(f,fieldnames=data[0])
        wr.writeheader()
        wr.writerows(data)
    print("charts",len(data),"changed",sum(r["changed"] for r in data),"notes",sum(r["notes"] for r in data))
    for tag in ("original","video"):
        print(tag,sum(r[tag+"_miss"] for r in data),
              sum(r[tag+"_score"] for r in data)/len(data),sum(r[tag+"_violations"] for r in data))
    print("score up",sum(r["video_score"]>r["original_score"] for r in data),
          "down",sum(r["video_score"]<r["original_score"] for r in data))


if __name__=="__main__":
    main()
