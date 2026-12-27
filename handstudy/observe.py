"""Calibrate a cabinet from its eight visible ring marks and align glove evidence."""
from pathlib import Path
import json

import cv2
import numpy as np

from orbit.chart import parse
from orbit.zones import center

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'research'/'imitation'
SOURCES = json.loads(Path(__file__).with_name('sources.json').read_text(encoding='utf8'))


def chart_for(key):
    folder, level = key.split('-')
    file = next((ROOT/'charts').glob(folder+' */maidata.txt'))
    return parse(file.read_text(encoding='utf-8-sig'),level)


class Observations:
    def __init__(self, name, folder=OUT, spec=None):
        self.spec = spec or SOURCES[name]
        self.name = name
        self.chart = chart_for(self.spec['chart'])
        self.notes = [n for n in self.chart.notes if n.kind in ("tap","hold")]
        self.times = np.array([n.t/1000 for n in self.notes])
        self.zones = np.array([int(n.zone[1])-1 for n in self.notes])
        path = folder/(name+".npz")
        if not path.exists() and spec is None:
            # The bundled numeric signal permits retraining without any video.
            with np.load(Path(__file__).with_name("signals")/path.name,allow_pickle=False) as data:
                if (str(data["source"]) != self.spec["source"]
                        or not np.array_equal(data["onsets"],self.times)
                        or not np.array_equal(data["keys"],self.zones)):
                    raise ValueError(f"{name} 的谱面或录像与训练信号不匹配")
                self.time=data["time"]
                self.strength=data["strength"]
            if self.strength.shape!=(len(self.time),8) or not (np.diff(self.time)>0).all():
                raise ValueError(f"{name} 的采样序列有误")
            return
        with np.load(path,allow_pickle=False) as data:
            self.time = data['time']
            self.masks = data['masks']
        assert len(self.masks)==len(self.time) and (np.diff(self.time)>0).all()
        self.size = self.masks.shape[1]
        unit = np.array([center('A'+str(i+1)) for i in range(8)])/.824
        points = np.array(self.spec['ring'])*self.size/np.array(self.spec['box'][2:])
        self.matrix,_ = cv2.findHomography(unit,points)
        # Pool across the pad and its outer button. Use both the persistent
        # dark-glove shape and change relative to this camera's background.
        self.xy = self.project(unit*.99)
        self.dark = self.masks[...,0].astype('float32')/7.
        bg = np.median(self.dark[::5],axis=0)
        feature = np.maximum(self.dark-bg,0.)+.12*self.dark
        self.radial=[]
        for radius in (.78,1.,1.21):
            patches=[]
            for x,y in self.project(unit*radius):
                dx,dy = np.ogrid[:self.size,:self.size]
                area = (dx-y)**2+(dy-x)**2<=3.1**2
                patches.append(feature[:,area].mean(axis=1))
            self.radial.append(np.stack(patches,1))
        self.radial = np.stack(self.radial,1)
        self.strength = self.radial.mean(axis=1)
    def export(self,folder):
        folder.mkdir(parents=True,exist_ok=True)
        np.savez_compressed(folder/(self.name+".npz"),source=self.spec['source'],
                            time=self.time,strength=self.strength,onsets=self.times,keys=self.zones)

    def project(self, pts):
        return cv2.perspectiveTransform(pts.astype('float32')[None],self.matrix)[0]

    def nearest(self,t):
        i = self.time.searchsorted(t).clip(1,len(self.time)-1)
        return i-((self.time[i]-t)>(t-self.time[i-1]))

    def align(self, width=5.):
        # Look for a peak against all other sensors in the same frame.
        # Never use predicted hands or playback score to set the offset.
        activity = self.strength-self.strength.mean(axis=1,keepdims=True)
        offsets = np.arange(-round(width*100),round(width*100)+1)/100 + self.spec["offset"]
        t = self.times[:,None]+offsets
        i = self.nearest(t)
        values = activity[i,self.zones[:,None]]
        values[np.abs(self.time[i]-t)>.085]=np.nan
        best = np.nanmean(values,axis=0).argmax()
        self.offset = float(offsets[best])
        parts = np.array_split(values,5)
        windows=[round(float(offsets[np.nanmean(a,0).argmax()]),3) for a in parts]
        peak=float(np.nanmean(values[:,best]))
        floor=float(np.nanmedian(np.nanmean(values,axis=0)))
        return dict(offset=round(self.offset,4), peak=round(peak,4),
                    contrast=round(peak-floor,4), by_window=windows,
                    frames=len(self.time), hz=round(len(self.time)/(self.time[-1]-self.time[0]),2))

    def frames(self):
        t=self.times+self.offset
        ids=self.nearest(t)
        usable = np.abs(self.time[ids]-t)<=.064
        return ids,usable


if __name__ == "__main__":
    for name in SOURCES:
        if (OUT/(name+'.npz')).is_file():
            obs=Observations(name)
            print(name,obs.align(),obs.frames()[1].sum())
