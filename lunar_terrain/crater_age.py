"""Scale-dependent radial diffusion and a stationary, survival-limited population.

This is a synthetic approximation, not the authors' crater inversion software.
See docs/Geology_Model.md for calibration, extrapolation and age assumptions.
"""
from functools import lru_cache
import numpy as np
from .geology import diffusivity, reference_geology

INITIAL_DD = .18
VISIBLE_DD = .025


@lru_cache(maxsize=1)
def profile_table():
    # Finite-volume radial heat equation, zero-flux at centre and outer radius.
    # q=r/R, tau=kappa*t/R², heights in units of crater diameter.
    dq = .025
    q = (np.arange(160)+.5)*dq
    faces = np.arange(161)*dq
    h = -.84*np.maximum(0., 1-q*q)**2+.16*np.exp(-((q-1)/.20)**2)
    h *= INITIAL_DD/(h.max()-h[0])
    times = np.linspace(0., 1., 257)
    profiles = [h.copy()]
    for interval in np.diff(times):
        count = int(np.ceil(interval/(.2*dq*dq)))
        dt = interval/count
        for _ in range(count):
            flux = np.zeros(len(q)+1)
            flux[1:-1] = faces[1:-1]*np.diff(h)/dq
            h += dt*np.diff(flux)/(q*dq)
        profiles.append(h.copy())
    profiles = np.asarray(profiles)
    depth = profiles.max(axis=1)-profiles[:, 0]
    # Stop catalogued craters before their residual depth is undetectable.
    visible_tau = float(np.interp(VISIBLE_DD, depth[::-1], times[::-1]))
    return q, times, profiles, visible_tau


def profile(q, tau):
    radial, times, table, _ = profile_table()
    u = np.clip(tau, 0., 1.)*(len(times)-1)
    i = min(int(u), len(times)-2)
    h = table[i]*(1-(u-i))+table[i+1]*(u-i)
    return np.interp(q, radial, h, left=h[0], right=0.)


def lifetime(diameter, geology):
    return profile_table()[3]*(np.asarray(diameter)/2)**2/diffusivity(diameter, geology)


def residence(diameter, geology):
    return np.minimum(max(0., geology['age']), lifetime(diameter, geology))


def population_weights(diameter, geology):
    # Infer a stationary birth rate from the observed CE6 survivors, then apply
    # the destination residence time. This is not a Neukum chronology function.
    return residence(diameter, geology)/residence(diameter, reference_geology())


def sample_ages(rng, diameter, geology):
    age = rng.random(len(diameter))*residence(diameter, geology)
    tau = diffusivity(diameter, geology)*age/(np.asarray(diameter)/2)**2
    return age, tau


def remove_obliterated(rows):
    """Drop old centres inside younger, larger rims (Zhang et al. criterion).

    Rows: x,y,D,depth_scale,angle,ellipticity,phase1,phase2,age_Myr,tau.
    Grid lookup avoids O(N²). Partial overlaps remain superposed relief.
    """
    if len(rows) == 0:
        return np.empty((0, 10)), 0
    rows = np.asarray(rows)
    cell = max(float(rows[:, 2].max())/2, .1)
    buckets, kept = {}, []
    for index in np.argsort(rows[:, 8], kind='stable'):
        x, y, d = rows[index, :3]
        key = (int(np.floor(x/cell)), int(np.floor(y/cell)))
        covered = False
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for younger in buckets.get((key[0]+dx, key[1]+dy), ()):
                    a, b, big = rows[younger, :3]
                    if big >= d and (x-a)**2+(y-b)**2 < (big/2)**2:
                        covered = True
                        break
                if covered: break
            if covered: break
        if not covered:
            kept.append(index)
            buckets.setdefault(key, []).append(index)
    # Old to young for relief construction and ejecta masking.
    return rows[kept[::-1]], len(rows)-len(kept)
