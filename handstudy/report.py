"""Make an offline inspection page. The page contains numbers, not footage."""
import json
from .observe import Observations, OUT
from .train import LABELS, TRAIN, DEV, TEST, OFFSETS
from orbit.imitation import predictions


def main():
    ann=json.loads(LABELS.read_text(encoding="utf8"))
    songs=[]
    for name in TEST+DEV+TRAIN:
        o=Observations(name)
        o.align()
        rows=[]
        labels=ann[name]["hands"]
        for i,(n,p) in enumerate(predictions(o.chart)):
            if str(i) not in labels:
                continue
            t=o.times[i]+o.offset
            ts=t+OFFSETS
            ks=o.nearest(ts)
            strength=[o.strength[k].round(3).tolist() if abs(o.time[k]-u)<=.064 else None
                      for k,u in zip(ks,ts)]
            if strength[2] is None:
                continue
            rows.append(dict(id=i,key=int(n.zone[1]),truth=labels[str(i)],p=round(p,6),
                             sec=round(t,3),chart=round(n.t/1000,3),motion=strength))
        songs.append(dict(name=o.chart.title,part="测试" if name in TEST else "验证" if name in DEV else "训练",
                          source=o.spec["source"],rows=rows))
    template=LABELS.with_name("report.html").read_text(encoding="utf8")
    data=json.dumps(songs,ensure_ascii=False,separators=(',',':')).replace("<","\\u003c")
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'review.html').write_text(template.replace("/*observations*/[]",data),encoding="utf8")


if __name__=="__main__":
    main()
