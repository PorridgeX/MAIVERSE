"""Leave one performer out, keeping training settings and features fixed.

Exploratory cross-check. The original unseen-player test is reported separately.
"""
import csv
from functools import lru_cache
from .train import LABELS, SOURCES, OUT, dataset, fit, evaluate, json, np

# A player may have several different songs.
PLAYERS = (("tsugite",), ("rondeaux",), ("shukusei","gensokyo","vallista"), ("boys",))


def main():
    labels=json.loads(LABELS.read_text(encoding="utf-8"))
    assert set(labels)=={name for group in PLAYERS for name in group}
    @lru_cache(None)
    def one(name):
        return dataset((name,),labels,True)[0]

    def merged(names):
        rows=[one(k) for k in names]
        return tuple(np.concatenate([np.split(a,2)[side] for side in (0,1) for a in column])
                     for column in zip(*rows))
    rows=[]
    for i,group in enumerate(PLAYERS):
        dev=PLAYERS[(i+1)%len(PLAYERS)]
        source=[k for k in labels if k not in group+dev]
        train=merged(source)
        val=merged(dev)
        for aux in (0.,1.):
            params,ep=fit(train,val,7021,45,aux)
            for name in group:
                stats=evaluate(one(name),params)
                row=dict(held_out=name,source=SOURCES[name]["source"],train=" ".join(source),
                         validation=" ".join(dev),aux=aux,epoch=ep,**stats)
                rows.append(row)
                print(name,aux,stats["hits"],stats["side_hits"],stats["n"],stats["cross_hits"],stats["cross"])
    for aux in (0.,1.):
        print(aux, {k:sum(row[k] for row in rows if row["aux"]==aux)
                   for k in ("hits","n","side_hits","cross_hits","cross")})
    OUT.mkdir(parents=True,exist_ok=True)
    with (OUT/"by-player.csv").open("w",encoding="utf-8-sig",newline="") as f:
        wr=csv.DictWriter(f,fieldnames=rows[0])
        wr.writeheader()
        wr.writerows(rows)


if __name__=="__main__":
    main()
