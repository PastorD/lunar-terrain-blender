"""Conditional rock placement; reweights positions, never multiplies CFA counts.

Ejecta weighting is an explicit engineering interpretation of crater/rock
association and age-dependent breakdown (Rüsch & Aussel 2024), not their fit.
"""
import numpy as np
from .crater_age import profile_table
from .dem import interpolate


class CraterRockField:
    def __init__(self, surface, radius, strength, minimum_parent=0.):
        self.radius=radius
        self.step=max(.20, 2*radius/1600)
        self.half=np.ceil(radius/self.step)*self.step
        size=int(round(2*self.half/self.step))+1
        self.a=np.zeros((size,size),np.float32)
        self.strength=strength
        if strength<=0:return
        for cx,cy,d,_,_,_,_,_,_,tau in surface.crater_rows:
            if d<max(.52,minimum_parent):continue
            r=d/2;support=2.8*r
            x0=max(0,int((cx-support+self.half)/self.step));x1=min(size,int((cx+support+self.half)/self.step)+2)
            y0=max(0,int((cy-support+self.half)/self.step));y1=min(size,int((cy+support+self.half)/self.step)+2)
            if x0>=x1 or y0>=y1:continue
            x=(np.arange(x0,x1)*self.step-self.half-cx)[None,:]
            y=(np.arange(y0,y1)*self.step-self.half-cy)[:,None]
            q=np.hypot(x,y)/r
            fresh=np.exp(-3*tau/profile_table()[3])
            # Rim + inner ejecta, depleted floor, fading with relative degradation.
            weight=2.5*np.exp(-((q-1.28)/.45)**2)-.7*np.exp(-(q/.65)**4)
            self.a[y0:y1,x0:x1]+=fresh*min(1.,d/2.)*weight

    def weight(self,x,y):
        if self.strength<=0:return np.ones_like(np.asarray(x),dtype=float)
        a=interpolate(self.a,(np.asarray(x)+self.half)/self.step,(np.asarray(y)+self.half)/self.step)
        return np.clip(1+self.strength*a,.15,5.)

    def sample(self,rng,count):
        # Rejection sampling from a bounded intensity field implements its
        # normalized spatial PDF. Global expected rock number remains unchanged.
        result=[];remaining=count
        while remaining:
            n=max(64,min(250000,remaining*6))
            r=np.sqrt(rng.random(n))*self.radius;a=rng.random(n)*2*np.pi
            x,y=r*np.cos(a),r*np.sin(a)
            take=rng.random(n)*5 < self.weight(x,y)
            pts=np.column_stack((x[take],y[take]))[:remaining]
            result.append(pts);remaining-=len(pts)
        return np.concatenate(result) if result else np.empty((0,2))
