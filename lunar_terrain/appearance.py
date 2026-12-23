"""Regional LROC 7-band photometric priors, in-situ rover fits and display presets."""
from pathlib import Path
import hashlib
import json
import math
import urllib.request
import numpy as np

PARAMETER_FIELDS = {
    'w': 'single_scattering_albedo',
    'b': 'phase_b',
    'c': 'phase_c',
    'theta': 'photometric_roughness',
    'B_SH0': 'shoe_amplitude',
    'h_SH': 'shoe_width',
    'B_CB0': 'cboe_amplitude',
    'h_CB': 'cboe_width',
}
BAND_R_FIELDS = {'w': 'w_red', 'b': 'b_red', 'c': 'c_red', 'B_SH0': 'shoe_amplitude_red', 'h_SH': 'shoe_width_red'}
BAND_B_FIELDS = {'w': 'w_blue', 'b': 'b_blue', 'c': 'c_blue', 'B_SH0': 'shoe_amplitude_blue', 'h_SH': 'shoe_width_blue'}
BANDS = ('w', 'b', 'c', 'B_CB0', 'h_CB', 'B_SH0', 'h_SH', 'theta', 'phi')
WAVELENGTHS_NM = (321, 360, 415, 566, 604, 643, 689)

LOOKS = {
    'APOLLO': dict(latitude=20.1908, longitude=30.7717, exposure=4.4, soil_tint=(0.95, 0.95, 0.95), albedo_variation=0.10, rock_albedo_ratio=1.08, spectral_mode='MONOCHROME'),
    'CHANGE': dict(latitude=-41.6385, longitude=206.0148, exposure=2.8, soil_tint=(1.0, 0.90, 0.74), albedo_variation=0.08, rock_albedo_ratio=1.08, spectral_mode='MONOCHROME'),
    # Regional LROC physics and an independent image-reference colour balance.
    'BLUEGHOST': dict(latitude=18.5623, longitude=61.8103, exposure=4.7, soil_tint=(0.50, 0.64, 1.0), albedo_variation=0.06, rock_albedo_ratio=1.04, spectral_mode='MONOCHROME'),
    # NavCam is grayscale; anaglyph red/cyan is a stereo display, not soil colour.
    'CH3': dict(latitude=-69.373, longitude=32.319, exposure=1.8, soil_tint=(0.92, 0.92, 0.92), albedo_variation=0.06, rock_albedo_ratio=1.04, regolith_relief=2.2, spectral_mode='MONOCHROME'),
    # Scientifically calibrated multi-band LROC & in-situ spectrophotometric presets (no artistic tint):
    'LROC_SPECTRAL': dict(kind='LROC_LOCATION', exposure=3.9, soil_tint=(1.0, 1.0, 1.0), albedo_variation=0.08, rock_albedo_ratio=1.08, spectral_mode='SPECTRAL'),
    'POLAR_HIGHLAND': dict(kind='REGIONAL_MEDIAN', median_key='SOUTH_POLAR_HIGHLAND', exposure=3.1, soil_tint=(1.0, 1.0, 1.0), albedo_variation=0.07, rock_albedo_ratio=1.05, spectral_mode='SPECTRAL'),
    'CE3_INSITU': dict(kind='INSITU', insitu_key='CE3_PCAM_INSITU', exposure=3.4, soil_tint=(1.0, 1.0, 1.0), albedo_variation=0.08, rock_albedo_ratio=1.10, spectral_mode='SPECTRAL'),
    'CE4_INSITU': dict(kind='INSITU', insitu_key='CE4_VNIS_INSITU', exposure=3.2, soil_tint=(1.0, 1.0, 1.0), albedo_variation=0.08, rock_albedo_ratio=1.08, spectral_mode='SPECTRAL'),
    'CE5_INSITU': dict(kind='INSITU', insitu_key='CE5_LMS_INSITU', exposure=3.7, soil_tint=(1.0, 1.0, 1.0), albedo_variation=0.08, rock_albedo_ratio=1.08, spectral_mode='SPECTRAL'),
}

_SPECTRA_CACHE = None


def load_spectra():
    global _SPECTRA_CACHE
    if _SPECTRA_CACHE is None:
        path = Path(__file__).parent / 'data/hapke_spectra.json'
        _SPECTRA_CACHE = json.loads(path.read_text(encoding='utf-8'))
    return _SPECTRA_CACHE


def _validate_band(p, allow_porosity=False):
    if not all(math.isfinite(v) and abs(v) < 1e10 for v in p.values()) or not 0 < p['w'] < 1:
        raise ValueError('No valid regional fit in this cell; current parameters retained.')
    if not allow_porosity and (p.get('phi', 0.0) != 0 or p.get('B_CB0', 0.0) != 0):
        raise ValueError('This cell needs a different porosity/CBOE variant.')
    bounds = {'w': (0.001, 0.99), 'b': (-0.98, 0.95), 'c': (-1.0, 1.0), 'B_SH0': (0.0, 5.0), 'h_SH': (0.0001, 1.0), 'theta': (0.0, 45.0)}
    if any(not lo <= p[k] <= hi for k, (lo, hi) in bounds.items()):
        raise ValueError('This regional fit exceeds supported parameter limits; existing values retained.')
    return p


def parameters_at(latitude, longitude):
    """Exact 566 nm LROC WAC parameter lookup (70S-70N), compatible with v1.1-1.7."""
    if not -70 < latitude < 70:
        raise ValueError('LROC map covers 70°S–70°N; use an explicit analogue for polar terrain. Existing parameters retained.')
    with np.load(Path(__file__).parent / 'data/photometry/WAC_Hapke_566nm.npz', allow_pickle=False) as pack:
        values = pack['parameters'][:, int(math.floor(70 - latitude)), int(math.floor(longitude % 360))]
    p = dict(zip(BANDS, map(float, values)))
    if p['b'] < 0:
        raise ValueError('This regional fit exceeds supported 2HG b limits; existing values retained.')
    return _validate_band(p, allow_porosity=False)


def download_7band_cube(cache_dir):
    """Download and SHA-256-verify NASA PDS WAC_HAPKEPARAMMAP_7BAND.IMG into cache_dir."""
    spec = load_spectra()
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    npz_path = cache / 'WAC_Hapke_7band_v1_1.npz'
    if npz_path.is_file():
        return npz_path
    req = urllib.request.Request(spec['pds_url'], headers={'User-Agent': 'LunarTerrain-Photometry/1.8.0'})
    with urllib.request.urlopen(req, timeout=90) as resp:
        raw = resp.read()
    if len(raw) != spec['pds_bytes'] or hashlib.sha256(raw).hexdigest() != spec['pds_sha256']:
        raise ValueError('Downloaded WAC_HAPKEPARAMMAP_7BAND.IMG failed size or SHA-256 verification')
    arr = np.frombuffer(raw, dtype='<f4', offset=5 * 1440).reshape(7, 9, 140, 360).copy()
    tmp = cache / 'WAC_Hapke_7band_v1_1.partial.npz'
    np.savez_compressed(tmp, parameters=arr)
    tmp.replace(npz_path)
    return npz_path


def spectral_parameters_at(latitude, longitude, cache_dir=None, polar_fallback=False):
    """Return 3-band RGB (643, 566, 415 nm) Hapke parameters and provenance at (latitude, longitude)."""
    spec = load_spectra()
    if not -70 < latitude < 70:
        if not polar_fallback:
            raise ValueError('LROC map covers 70°S–70°N; choose Polar Highland analogue or enable polar fallback.')
        key = 'SOUTH_POLAR_HIGHLAND' if latitude <= -70 else 'NORTH_POLAR_HIGHLAND'
        med = spec['regional_medians'][key]
        return dict(
            R=dict(med['bands']['643']),
            G=dict(med['bands']['566']),
            B=dict(med['bands']['415']),
            phase_model='HG2',
            provenance=f"LROC WAC 7-band {med['title']} ({med['basis']})",
            exact_7band=True,
        )

    row, col = int(math.floor(70.0 - latitude)), int(math.floor(longitude % 360.0))
    # 1. Check cached full 7-band PDS cube if downloaded
    if cache_dir is not None:
        cube_path = Path(cache_dir) / 'WAC_Hapke_7band_v1_1.npz'
        if cube_path.is_file():
            with np.load(cube_path, allow_pickle=False) as pack:
                cube = pack['parameters']
            bands_out = {}
            for ch, wi in [('B', 2), ('G', 3), ('R', 5)]:
                d = dict(zip(BANDS, map(float, cube[wi, :, row, col])))
                if d['h_SH'] < 1e-4:
                    adj_r = max(0, min(139, row - 1 if row >= 70 else row + 1))
                    d['h_SH'] = max(1e-4, float(cube[wi, 6, adj_r, col]))
                _validate_band(d)
                bands_out[ch] = d
            return dict(**bands_out, phase_model='HG2', provenance=f'Exact LROC WAC_HAPKEPARAMMAP_7BAND v1.1 cell (row {row}, col {col})', exact_7band=True)

    # 2. Check bundled exact 7-band PDS cells in hapke_spectra.json
    for entry in spec['sites'].values():
        if entry['row'] == row and entry['column'] == col:
            return dict(
                R=dict(entry['bands']['643']),
                G=dict(entry['bands']['566']),
                B=dict(entry['bands']['415']),
                phase_model='HG2',
                provenance=f"Exact LROC WAC_HAPKEPARAMMAP_7BAND v1.1 cell ({entry['title']}; row {row}, col {col})",
                exact_7band=True,
            )

    # 3. Offline arbitrary tile: exact 566 nm from WAC_Hapke_566nm.npz + LROC regression slope for 415/643 nm
    g_band = parameters_at(latitude, longitude)
    reg = spec['offline_rgb_regression_from_566nm']
    w566 = g_band['w']
    inferred = {}
    for ch, wl_key in [('R', '643'), ('B', '415')]:
        d = dict(g_band)
        for pname, bounds in [('w', (0.005, 0.98)), ('b', (0.01, 0.94)), ('c', (-0.98, 0.98)), ('B_SH0', (0.0, 4.9)), ('h_SH', (0.002, 0.5))]:
            cf = reg[wl_key][pname]
            val = cf['intercept'] + cf['slope_w566'] * w566
            d[pname] = max(bounds[0], min(bounds[1], float(val)))
        inferred[ch] = d
    return dict(
        R=inferred['R'],
        G=g_band,
        B=inferred['B'],
        phase_model='HG2',
        provenance=f'Exact LROC 566 nm cell (row {row}, col {col}) with offline LROC mare-highland 643/415 nm spectral slope; download 7-band cube for exact per-band fit',
        exact_7band=False,
    )


def apply_bands_to_settings(settings, bands_dict):
    """Write R (643 nm), G (566 nm) and B (415 nm) Hapke parameters onto settings."""
    g = bands_dict['G']
    r = bands_dict['R']
    b = bands_dict['B']
    for key, field in PARAMETER_FIELDS.items():
        setattr(settings, field, float(g[key]))
    for key, field in BAND_R_FIELDS.items():
        if hasattr(settings, field):
            setattr(settings, field, float(r[key]))
    for key, field in BAND_B_FIELDS.items():
        if hasattr(settings, field):
            setattr(settings, field, float(b[key]))
    if hasattr(settings, 'filling_factor'):
        settings.filling_factor = float(g.get('phi', 0.0))
    if hasattr(settings, 'phase_function'):
        settings.phase_function = bands_dict.get('phase_model', 'HG2')
    if hasattr(settings, 'photometry_provenance'):
        settings.photometry_provenance = bands_dict.get('provenance', '')


def set_photometry(settings, latitude, longitude, cache_dir=None):
    """Load local LROC parameters at (latitude, longitude); raises ValueError outside 70S-70N."""
    p566 = parameters_at(latitude, longitude)
    spec = spectral_parameters_at(latitude, longitude, cache_dir=cache_dir, polar_fallback=False)
    spec['G'] = p566
    apply_bands_to_settings(settings, spec)


def current_bands_rgb(cfg):
    """Extract {'R': ..., 'G': ..., 'B': ...} dictionaries from a settings/snapshot object."""
    phi = float(getattr(cfg, 'filling_factor', 0.0))
    use_lg = 1.0 if getattr(cfg, 'phase_function', 'HG2') == 'LEGENDRE' else 0.0
    ams = 1.0 if getattr(cfg, 'anisotropic_multiple_scattering', False) else 0.0
    common = dict(
        B_CB0=float(cfg.cboe_amplitude),
        h_CB=float(cfg.cboe_width),
        theta=float(cfg.photometric_roughness),
        phi=phi,
        use_legendre=use_lg,
        anisotropic_ms=ams,
    )
    g = dict(
        w=float(cfg.single_scattering_albedo),
        b=float(cfg.phase_b),
        c=float(cfg.phase_c),
        B_SH0=float(cfg.shoe_amplitude),
        h_SH=float(cfg.shoe_width),
        **common,
    )
    if getattr(cfg, 'spectral_mode', 'MONOCHROME') == 'MONOCHROME' or not hasattr(cfg, 'w_red'):
        return {'R': dict(g), 'G': dict(g), 'B': dict(g)}
    r = dict(
        w=float(cfg.w_red),
        b=float(cfg.b_red),
        c=float(cfg.c_red),
        B_SH0=float(cfg.shoe_amplitude_red),
        h_SH=float(cfg.shoe_width_red),
        **common,
    )
    b = dict(
        w=float(cfg.w_blue),
        b=float(cfg.b_blue),
        c=float(cfg.c_blue),
        B_SH0=float(cfg.shoe_amplitude_blue),
        h_SH=float(cfg.shoe_width_blue),
        **common,
    )
    return {'R': r, 'G': g, 'B': b}


def apply(settings, look, cache_dir=None):
    p = LOOKS[look]
    kind = p.get('kind', 'LEGACY_SITE')
    spec_db = load_spectra()
    if kind == 'LEGACY_SITE':
        set_photometry(settings, p['latitude'], p['longitude'], cache_dir=cache_dir)
    elif kind == 'LROC_LOCATION':
        lat = float(getattr(settings, 'latitude', 20.1908))
        lon = float(getattr(settings, 'longitude', 30.7717))
        bands = spectral_parameters_at(lat, lon, cache_dir=cache_dir, polar_fallback=True)
        apply_bands_to_settings(settings, bands)
    elif kind == 'REGIONAL_MEDIAN':
        med = spec_db['regional_medians'][p['median_key']]
        apply_bands_to_settings(settings, dict(
            R=med['bands']['643'], G=med['bands']['566'], B=med['bands']['415'],
            phase_model='HG2', provenance=f"{med['title']}: {med['basis']}",
        ))
    elif kind == 'INSITU':
        ins = spec_db['in_situ_presets'][p['insitu_key']]
        apply_bands_to_settings(settings, dict(
            R=ins['bands']['R'], G=ins['bands']['G'], B=ins['bands']['B'],
            phase_model=ins['phase_model'], provenance=f"{ins['title']} ({ins['paper']})",
        ))
    for key in ('exposure', 'soil_tint', 'albedo_variation', 'rock_albedo_ratio'):
        setattr(settings, key, p[key])
    if hasattr(settings, 'spectral_mode') and 'spectral_mode' in p:
        settings.spectral_mode = p['spectral_mode']
    settings.regolith_relief = p.get('regolith_relief', 1.0)
    settings.opposition = 1.0
    settings.appearance = look
