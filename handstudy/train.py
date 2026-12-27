"""Imitate filmed key assignments and learn a visual movement target jointly.

Run with python -m handstudy.train. There is no planner or score oracle here.
"""
import argparse
import json
import os
from pathlib import Path

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import numpy as np

from orbit.imitation import DIM, MIDDLE, VERSION, WEIGHTS, contexts
from .observe import OUT, SOURCES, Observations

LABELS = Path(__file__).with_name("annotations.json")
# Whole recordings, with a separate performer for testing.
TRAIN = ("tsugite","vallista","gensokyo","rondeaux")
DEV = ("shukusei",)
TEST = ("boys",)
OFFSETS = np.array([-.16,-.08,0.,.08,.16])


def dataset(names, annotations, augment=False):
    rows, details = [], {}
    for name in names:
        obs=Observations(name)
        stats=obs.align()
        if max(stats['by_window'])-min(stats['by_window'])>.18 or stats['contrast']<.02:
            raise ValueError(f"视频和谱面无法稳定对齐 {name} {stats}")
        data=annotations[name]
        if data["chart"]!=obs.spec["chart"] or data["source"]!=obs.spec["source"]:
            raise ValueError("录像或谱面与标注不一致")
        t=obs.times[:,None]+obs.offset+OFFSETS
        frames=obs.nearest(t)
        mask=(abs(t-obs.time[frames])<=.064)
        valid=mask[:,2]
        activity=obs.strength
        norm=(activity-activity.mean(axis=0))/np.maximum(activity.std(axis=0),.075)
        motion=norm[frames].clip(-2.5,2.5)
        y=np.full(len(valid),-1.)
        for j,hand in data["hands"].items():
            i=int(j)
            if hand not in ("L","R") or not 0<=i<len(y):
                raise ValueError((name,j,hand))
            y[i]=int(hand=="R")
        labels=(y>=0)&valid
        details[name]=dict(**stats, events=int(valid.sum()),labels=int(labels.sum()))
        for mirror in ((False,True) if augment else (False,)):
            x=np.array([v for _,v in contexts(obs.chart,mirror)])
            target=motion[...,::-1] if mirror else motion
            rows.append((x[valid],(1-y if mirror else y)[valid],labels[valid],
                         target[valid].reshape(-1,8*len(OFFSETS)),
                         np.repeat(mask[valid],8,axis=1)))
    if augment:
        rows=rows[::2]+rows[1::2]
    return tuple(np.concatenate(cols).astype(np.float64) for cols in zip(*rows)),details


def forward(x,params):
    w,b,v,c=params
    h=np.tanh(x@w+b)
    return h,h@v+c


def accuracy(y, logit, side):
    hit=(logit>0)==y
    rare=side!=y
    return dict(n=len(hit), hits=int(hit.sum()), side_hits=int((~rare).sum()),
                cross=int(rare.sum()),cross_hits=int(hit[rare].sum()),
                accuracy=round(float(hit.mean()),5),
                loss=round(float(np.mean(np.logaddexp(0,logit)-y*logit)),5))


def evaluate(data,params):
    x,y,label,motion,mask=data
    _,p=forward(x,params)
    n=len(y)//2
    assert np.array_equal(label[:n],label[n:])
    use=label[:n].astype(bool)
    logits=(p[:n,0]-p[n:,0])*.5
    results=accuracy(y[:n][use],logits[use],x[:n,MIDDLE][use]>0)
    results["motion_rmse"]=round(float(np.sqrt(np.sum((p[:,1:]-motion)**2*mask)/mask.sum())),5)
    results["motion_zero_rmse"]=round(float(np.sqrt(np.sum(motion**2*mask)/mask.sum())),5)
    return results


def fit(train,dev,seed,epochs,aux):
    x,y,label,motion,mask=train
    rng=np.random.default_rng(seed)
    width=32
    outputs=1+motion.shape[1]
    params=[rng.normal(0,.12,(x.shape[1],width)),np.zeros(width),
            rng.normal(0,.1,(width,outputs)),np.zeros(outputs)]
    m=[np.zeros_like(a) for a in params]
    v=[np.zeros_like(a) for a in params]
    # Unknown hands contribute visual motion, never a guessed class.
    weights=label/label.mean()
    best=None
    step=0
    for epoch in range(epochs):
        order=rng.permutation(len(y))
        for i in range(0,len(order),128):
            j=order[i:i+128]
            h,p=forward(x[j],params)
            delta=p
            delta[:,0]=(1/(1+np.exp(-p[:,0]))-y[j])*weights[j]
            delta[:,1:]=(p[:,1:]-motion[j])*mask[j]*(aux/motion.shape[1])
            delta/=len(j)
            dh=(delta@params[2].T)*(1-h*h)
            grads=[x[j].T@dh, dh.sum(0), h.T@delta, delta.sum(0)]
            step+=1
            for a,g,first,second in zip(params,grads,m,v,strict=True):
                first*=.9
                first+=.1*g
                second*=.999
                second+=.001*g*g
                rate=.0025*np.sqrt(1-.999**step)/(1-.9**step)
                a-=rate*first/(np.sqrt(second)+1e-8)
        metrics=evaluate(dev,params)
        if best is None or metrics["loss"]<best[0]:
            best=(metrics["loss"],[a.copy() for a in params],epoch+1)
    return best[1],best[2]


def pack(params):
    w,b,v,c=params
    return dict(version=VERSION,dim=DIM,hidden=w.T.tolist(),bias=b.tolist(),
                output=v[:,0].tolist(),offset=float(c[0]))


def write_json(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False,indent=1)+"\n",encoding="utf8")
    temp.replace(path)


def run(path,seed=7021,epochs=45,aux=1.,test=True):
    if aux<0 or epochs<1:
        raise ValueError("训练轮数应为正，辅助损失权重不能为负")
    annotations=json.loads(LABELS.read_text(encoding="utf8"))
    splits=[TRAIN,DEV,TEST]
    for field in ('chart','source'):
        groups=[{SOURCES[k][field].split('-')[0] for k in part} for part in splits]
        if sum(map(len,groups))!=len(set.union(*groups)):
            raise ValueError("数据集存在重叠")
    train,ds=dataset(TRAIN,annotations,True)
    dev,dd=dataset(DEV,annotations,True)
    params,epoch=fit(train,dev,seed,epochs,aux)
    model=pack(params)
    model.update(epoch=epoch,seed=seed,video_loss=aux,train_keys=sum(d["events"] for d in ds.values()),
                 train_labels=sum(d["labels"] for d in ds.values()))
    write_json(path,model)
    report=dict(epoch=epoch,seed=seed,aux=aux,training=ds,validation=dd,
                train=evaluate(train,params),dev=evaluate(dev,params))
    if test:
        test_data,dt=dataset(TEST,annotations,True)
        report.update(test_source=dt,test=evaluate(test_data,params))
    print(json.dumps(report,indent=1))
    write_json(OUT/(path.stem+"-metrics.json"),report)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=WEIGHTS)
    parser.add_argument("--seed",type=int,default=7021)
    parser.add_argument("--epochs",type=int,default=45)
    parser.add_argument("--aux",type=float,default=1.)
    parser.add_argument("--no-test",action="store_true")
    args=parser.parse_args()
    run(args.out,args.seed,args.epochs,args.aux,not args.no_test)
