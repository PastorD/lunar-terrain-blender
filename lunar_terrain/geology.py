"""Regional priors, not a global geological-unit or rock-abundance map.

A regional emplacement age is an upper bound on synthetic crater ages. Unknown
coordinates deliberately report a fallback, never a measured local age/density.
Units: age in Myr, diffusivity in m²/Myr, diameter in m, rock k as a fraction.
"""
import math
import numpy as np

DIFFUSION_DOI = 'https://doi.org/10.1029/2026AV002542'
ROCK_DOI = 'https://doi.org/10.1029/2017JE005496'
CE6_DOI = 'https://doi.org/10.1029/2025JE008960'
FRAGMENTATION_DOI = 'https://doi.org/10.1029/2024JE008626'

# The radius is a lookup guard, NOT the boundary of a mapped geological unit.
# All non-CE6 densities below are explicit photographic/regional priors. No
# conversion from thermally inferred Diviner boulder cover to centimetre k.
REGIONS = (
    dict(key='APOLLO17', name='Taurus–Littrow', lat=20.1908, lon=30.7717,
         radius_km=5., age=3750., terrain='MARE', k=.010,
         age_basis='Regional mare samples 3.7–3.8 Ga; mixed valley deposits',
         age_url='https://www.lpi.usra.edu/lunar/missions/apollo/apollo_17/samples/',
         rock_basis='Photographic prior; no local measured CFA fit'),
    dict(key='CE6', name='Chang’e-6 / Apollo basin', lat=-41.6385, lon=206.0148,
         radius_km=5., age=2800., terrain='CE6', k=.00179,
         age_basis='Regional basalt age about 2.8 Ga; not an age for each crater',
         age_url='https://doi.org/10.1038/s41586-024-08382-0',
         rock_basis='Measured CE6 CFA k=0.179%; transferred beyond sampled window'),
    dict(key='BLUEGHOST', name='Blue Ghost / Mare Crisium', lat=18.5623, lon=61.8103,
         radius_km=5., age=3500., terrain='MARE', k=.0012,
         age_basis='3.5 Ga working prior; LROC establishes only older than 3 Ga',
         age_url='https://lroc.im-ldi.com/images/1400',
         rock_basis='Sparse photographic prior; no measured Blue Ghost CFA fit'),
    dict(key='CH3', name='Chandrayaan-3 / Shiv Shakti', lat=-69.373, lon=32.319,
         radius_km=5., age=3700., terrain='HIGHLAND', k=.0007,
         age_basis='Regional crater chronology about 3.7 Ga; secondary ejecta present',
         age_url='https://www.sciencedirect.com/science/article/pii/S0273117725000377',
         rock_basis='Sparse photographic prior; no measured centimetre CFA fit'),
)

# Zhang et al. (2026), Table 2. Apollo 15 and Apollo 16 are analogues, not
# fitted parameters for Apollo 17, Blue Ghost, CH3 or the lunar poles.
DIFFUSIVITY = {'CE6': (6.0, .925, 'Chang’e-6 fit'),
               'MARE': (3.5, .775, 'Apollo 15 mare analogue'),
               'HIGHLAND': (6.5, .55, 'Apollo 16 highland analogue')}


def distance_km(lat, lon, region):
    p, q = math.radians(lat), math.radians(region['lat'])
    dl = math.radians((lon-region['lon']+180) % 360-180)
    a = math.sin((p-q)/2)**2+math.cos(p)*math.cos(q)*math.sin(dl/2)**2
    return 3474.8*math.asin(math.sqrt(min(1., max(0., a))))


def resolve(cfg, lat=None, lon=None):
    lat = cfg.latitude if lat is None else lat
    lon = cfg.longitude if lon is None else lon
    matches = [(distance_km(lat, lon, r), r) for r in REGIONS]
    distance, region = min(matches, key=lambda x: x[0])
    if distance <= region['radius_km']:
        result = dict(region)
        result['distance_from_reference_km'] = distance
    else:
        polar = abs(lat) >= 80
        result = dict(key='POLAR' if polar else 'UNKNOWN',
            name='Polar highlands analogue' if polar else 'Unmapped location: user prior',
            age=4000. if polar else getattr(cfg, 'surface_age_myr', 3750.),
            terrain='HIGHLAND' if polar else getattr(cfg, 'terrain_class', 'MARE'),
            k=.00179 if polar else cfg.rock_coverage,
            age_basis='4.0 Ga engineering prior; local resurfacing age unknown' if polar
                else 'User prior; no geological-unit lookup available here',
            age_url='', rock_basis='CE6 density analogue; not measured at this polar site'
                if polar else 'User abundance; no local measurement available')
    if getattr(cfg, 'geology_mode', 'AUTO') == 'MANUAL':
        result.update(age=cfg.surface_age_myr, terrain=cfg.terrain_class,
                      age_basis='User-specified surface exposure/resurfacing age', age_url='')
    if getattr(cfg, 'rock_density_mode', 'AUTO') == 'MANUAL' or cfg.rock_coverage <= 0:
        result.update(k=cfg.rock_coverage, rock_basis='User-specified CFA abundance (zero disables)')
    k800, exponent, basis = DIFFUSIVITY[result['terrain']]
    result.update(kappa800=k800, exponent=exponent, diffusion_basis=basis,
                  degradation_scale=getattr(cfg, 'degradation_scale', 1.),
                  lookup_latitude=float(lat), lookup_longitude_east=float(lon % 360),
                  diffusion_source=DIFFUSION_DOI, rock_distribution_source=ROCK_DOI,
                  crater_sfd_source=CE6_DOI, rock_evolution_source=FRAGMENTATION_DOI,
                  validity='Diffusion fit measured at 50–500 m diameter; all smaller craters '
                           'here extrapolate that law. CE6 SFD is a transferred analogue, '
                           'not a measured population at other sites.')
    return result


def diffusivity(diameter, geology):
    return (geology['kappa800'] * (np.asarray(diameter)/800.)**geology['exponent']
            * geology.get('degradation_scale', 1.))


def reference_geology():
    return dict(kappa800=6., exponent=.925, degradation_scale=1., age=2800.)


def select_rock_lod(diameter, distance, threshold=1.):
    """0=medium, 1=small/far, 2=large. Size AND angular extent govern detail."""
    diameter, distance = np.broadcast_arrays(diameter, distance)
    angular = diameter / np.maximum(distance, 1.)
    tier = np.where((diameter < .15) | (angular < .0015), 1, 0)
    return np.where((diameter >= threshold) & (angular >= .003), 2, tier)
