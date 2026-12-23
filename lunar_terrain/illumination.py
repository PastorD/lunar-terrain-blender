"""Physical lunar illumination: selenographic Sun/Earth ephemeris, Neckel & Labs
(1994) solar limb darkening, Glenar et al. (2019) Earthshine, and Wagner &
Robinson (2025) luminance / EV100 radiometric calibration.

All calculations use Python's standard library and NumPy so the Blender
extension requires zero external astronomy packages.
"""
from datetime import datetime, timezone
import math
from . import photometric_math as pm

SOLAR_IRRADIANCE_1AU_WM2 = 1361.0        # Coddington et al. (2021) TSIS-1 / ASTM E490
SOLAR_ILLUMINANCE_1AU_LUX = 127500.0     # Extraterrestrial AMO photopic illuminance (lm/m^2)
SOLAR_ANGULAR_DIAMETER_1AU_DEG = 0.53313 # Mean solar disc angular diameter at 1 AU
AMO_SUN_REC709 = (1.055, 0.996, 0.916)   # 5778 K extraterrestrial Sun in D65 Linear Rec.709 (Y=1)

EARTHSHINE_FULL_IRRADIANCE_VIS_WM2 = 0.085  # Glenar et al. (2019) solar-band visible peak (~0.15 W/m^2 total w/ IR)
EARTHSHINE_FULL_ILLUMINANCE_LUX = 10.8      # Matches Wagner & Robinson (2025) Table 1 peak ~0.25 cd/m^2 (EV 1)
EARTHSHINE_REC709 = (0.86, 0.98, 1.22)      # Rayleigh/ocean/cloud Earthlight in Linear Rec.709 (Y=1)
MEAN_EARTH_MOON_KM = 384400.0
EARTH_RADIUS_KM = 6371.0
MOON_RADIUS_KM = 1737.4

# Neckel & Labs (1994) linear limb-darkening coefficients u_lambda at (643, 566, 450 nm)
# Normalized by 1 / (1 - u_lambda / 3) so full-disc integral equals (1, 1, 1) exactly.
SOLAR_LIMB_U_RGB = (0.52, 0.60, 0.74)
SOLAR_LIMB_NORM_RGB = tuple(1.0 / (1.0 - u / 3.0) for u in SOLAR_LIMB_U_RGB)

# EV100 middle-gray (18% linear = 0.125 * 2^EV100 cd/m^2) offset for sun_energy = 1.0 (= 127,500 lx at 1 AU)
EV100_BLENDER_EXPOSURE_OFFSET = math.log2(0.18 * SOLAR_ILLUMINANCE_1AU_LUX / 0.125)  # 17.48622 stops


def parse_utc(utc_text):
    """Parse ISO-8601 UTC timestamp (e.g. '1972-12-11T19:54:57Z') into Julian Date."""
    text = (utc_text or '').strip()
    if not text:
        raise ValueError('Enter an ISO-8601 UTC timestamp such as 1972-12-11T19:54:57Z')
    if text.endswith(('Z', 'z')):
        text = text[:-1] + '+00:00'
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    # Julian Date from UTC POSIX timestamp (J1970 = 2440587.5)
    jd = 2440587.5 + dt.timestamp() / 86400.0
    return jd, dt.strftime('%Y-%m-%dT%H:%M:%SZ')


def _wrap360(deg):
    return deg % 360.0


def _wrap180(deg):
    return (deg + 180.0) % 360.0 - 180.0


def topocentric_az_el(lat_deg, lon_east_deg, sub_lat_deg, sub_lon_east_deg, distance_km=None):
    """Convert selenographic sub-body point to local azimuth (N->E deg) and elevation (deg)."""
    lat = math.radians(lat_deg)
    sub_lat = math.radians(sub_lat_deg)
    dlon = math.radians(_wrap180(sub_lon_east_deg - lon_east_deg))
    cos_z = math.sin(lat) * math.sin(sub_lat) + math.cos(lat) * math.cos(sub_lat) * math.cos(dlon)
    cos_z = max(-1.0, min(1.0, cos_z))
    sin_z = math.sqrt(max(0.0, 1.0 - cos_z * cos_z))
    east = math.cos(sub_lat) * math.sin(dlon)
    north = math.cos(lat) * math.sin(sub_lat) - math.sin(lat) * math.cos(sub_lat) * math.cos(dlon)
    azimuth = _wrap360(math.degrees(math.atan2(east, north))) if sin_z > 1e-9 else 0.0
    if distance_km is not None and distance_km > MOON_RADIUS_KM:
        # Topocentric parallax shift for finite-distance bodies ( ~0.26 deg for Earth )
        px = MOON_RADIUS_KM / distance_km
        elevation = math.degrees(math.atan2(cos_z - px, sin_z))
    else:
        elevation = math.degrees(math.asin(cos_z))
    return azimuth, elevation


def ephemeris(utc_text, latitude_deg, longitude_east_deg):
    """Analytical lunar Sun & Earth ephemeris (Meeus 1998 Ch. 25, 47, 53; IAU Cassini frame).

    Accuracy is ~0.05-0.15 deg in topocentric Sun/Earth angles, suitable for
    scientific visualization, seasonal polar horizon studies and Earthshine phase.
    """
    jd, iso = parse_utc(utc_text)
    # Approximate TT - UTC (~69 s in 2020s, ~43 s in 1972)
    year = 2000.0 + (jd - 2451545.0) / 365.25
    delta_t_sec = 62.92 + 0.32217 * (year - 2000.0) if year >= 1972 else 42.0
    T = (jd + delta_t_sec / 86400.0 - 2451545.0) / 36525.0

    # 1. Geocentric Sun (Meeus Ch. 25)
    L0 = _wrap360(280.46646 + 36000.76983 * T + 0.0003032 * T * T)
    M_sun = _wrap360(357.52911 + 35999.05029 * T - 0.0001537 * T * T)
    e_orb = 0.016708634 - 0.000042037 * T - 0.0000001267 * T * T
    Ms = math.radians(M_sun)
    C_sun = (
        (1.914602 - 0.004817 * T - 0.000014 * T * T) * math.sin(Ms)
        + (0.019993 - 0.000101 * T) * math.sin(2.0 * Ms)
        + 0.000289 * math.sin(3.0 * Ms)
    )
    sun_true_lon = _wrap360(L0 + C_sun)
    sun_true_anom = math.radians(M_sun + C_sun)
    r_earth_sun_au = (1.000001018 * (1.0 - e_orb * e_orb)) / (1.0 + e_orb * math.cos(sun_true_anom))

    # 2. Geocentric Moon (Meeus Ch. 47 major periodic terms)
    Lp = _wrap360(218.3164477 + 481267.88123421 * T - 0.0015786 * T * T)
    D = _wrap360(297.8501921 + 445267.1114034 * T - 0.0018819 * T * T)
    Mp = _wrap360(134.9633964 + 477198.8675055 * T + 0.0087414 * T * T)
    F = _wrap360(93.2720950 + 483202.0175233 * T - 0.0036539 * T * T)
    Omega = _wrap360(125.0445479 - 1934.1362891 * T + 0.0020754 * T * T)

    Dr, Msr, Mpr, Fr = map(math.radians, (D, M_sun, Mp, F))
    dlon_moon = (
        6.288774 * math.sin(Mpr)
        + 1.274027 * math.sin(2 * Dr - Mpr)
        + 0.658314 * math.sin(2 * Dr)
        + 0.213618 * math.sin(2 * Mpr)
        - 0.185116 * math.sin(Msr)
        - 0.114332 * math.sin(2 * Fr)
        + 0.058793 * math.sin(2 * Dr - 2 * Mpr)
        + 0.057066 * math.sin(2 * Dr - Msr - Mpr)
        + 0.053322 * math.sin(2 * Dr + Mpr)
        + 0.045758 * math.sin(2 * Dr - Msr)
        - 0.040923 * math.sin(Msr - Mpr)
        - 0.034720 * math.sin(Dr)
        - 0.030383 * math.sin(Msr + Mpr)
    )
    dlat_moon = (
        5.128122 * math.sin(Fr)
        + 0.280602 * math.sin(Mpr + Fr)
        + 0.277693 * math.sin(Mpr - Fr)
        + 0.173237 * math.sin(2 * Dr - Fr)
        + 0.055413 * math.sin(2 * Dr - Mpr + Fr)
        + 0.046271 * math.sin(2 * Dr - Mpr - Fr)
        + 0.032573 * math.sin(2 * Dr + Fr)
    )
    dr_moon_km = (
        -20905.355 * math.cos(Mpr)
        - 3699.111 * math.cos(2 * Dr - Mpr)
        - 2955.968 * math.cos(2 * Dr)
        - 569.925 * math.cos(2 * Mpr)
        + 246.158 * math.cos(2 * Mpr - 2 * Dr)
        - 204.586 * math.cos(2 * Dr - Msr)
        - 170.733 * math.cos(2 * Dr + Mpr)
    )
    lam_moon = _wrap360(Lp + dlon_moon)
    bet_moon = dlat_moon
    dist_earth_moon_km = 385000.56 + dr_moon_km

    # 3. Optical + physical libration (Meeus Ch. 53: sub-Earth & sub-solar selenographic coords)
    I_rad = math.radians(1.54242)  # Mean inclination of lunar equator to ecliptic
    # Major physical libration terms (rho, sigma, tau in degrees, Meeus Eq. 53.2)
    Omr = math.radians(Omega)
    tau = 0.02520 * math.sin(Msr) + 0.00473 * math.sin(2 * Mpr - 2 * Fr) - 0.00467 * math.sin(Mpr)
    rho = -0.02752 * math.cos(Mpr) - 0.00666 * math.sin(Fr)
    I_sin_sigma = -0.02812 * math.sin(Mpr) + 0.00666 * math.cos(Fr)
    I_eff = I_rad + math.radians(rho)
    Omega_eff = Omega + I_sin_sigma / math.sin(I_rad)

    def ecliptic_to_selenographic(lam_target_deg, bet_target_deg):
        W = math.radians(_wrap360(lam_target_deg - Omega_eff))
        bet = math.radians(bet_target_deg)
        A = math.degrees(math.atan2(
            math.sin(W) * math.cos(bet) * math.cos(I_eff) - math.sin(bet) * math.sin(I_eff),
            math.cos(W) * math.cos(bet),
        ))
        f_eff = F - (Omega_eff - Omega)
        sub_lon = _wrap180(A - (f_eff + 180.0 + tau))
        sub_lat = math.degrees(math.asin(max(-1.0, min(1.0,
            math.sin(W) * math.cos(bet) * math.sin(I_eff) + math.sin(bet) * math.cos(I_eff)
        ))))
        return sub_lat, sub_lon

    # Direction from Moon to Earth in ecliptic is (lam_moon + 180, -bet_moon)
    sub_earth_lat, sub_earth_lon = ecliptic_to_selenographic(lam_moon + 180.0, -bet_moon)

    # Direction from Moon to Sun in ecliptic (correcting geocentric Sun for Moon-Earth vector)
    au_km = 149597870.7
    ratio = dist_earth_moon_km / au_km
    dl_sm = math.radians(sun_true_lon - lam_moon)
    lam_sun_from_moon = _wrap360(sun_true_lon + math.degrees(ratio / r_earth_sun_au * math.sin(dl_sm)))
    bet_sun_from_moon = -ratio / r_earth_sun_au * bet_moon * math.cos(math.radians(bet_moon))
    r_moon_sun_au = r_earth_sun_au - ratio * math.cos(dl_sm) * math.cos(math.radians(bet_moon))
    sub_solar_lat, sub_solar_lon = ecliptic_to_selenographic(lam_sun_from_moon, bet_sun_from_moon)

    sun_az, sun_el = topocentric_az_el(latitude_deg, longitude_east_deg, sub_solar_lat, sub_solar_lon, r_moon_sun_au * au_km)
    earth_az, earth_el = topocentric_az_el(latitude_deg, longitude_east_deg, sub_earth_lat, sub_earth_lon, dist_earth_moon_km)

    # Earth phase angle g_earth as viewed from the Moon (0 = full Earth at new Moon, 180 = new Earth at full Moon)
    s_lat, s_lon = math.radians(sub_solar_lat), math.radians(sub_solar_lon)
    e_lat, e_lon = math.radians(sub_earth_lat), math.radians(sub_earth_lon)
    cos_sep = max(-1.0, min(1.0, math.sin(s_lat) * math.sin(e_lat) + math.cos(s_lat) * math.cos(e_lat) * math.cos(s_lon - e_lon)))
    # Separation between Moon->Sun and Moon->Earth vectors is (180 - g_earth) approximately:
    # Actually Earth->Sun is nearly parallel to Moon->Sun, while Earth->Moon is -Moon->Earth!
    # So cos(g_earth) = dot(Earth->Sun, Earth->Moon) ~= -dot(Moon->Sun, Moon->Earth) = -cos_sep!
    earth_phase_deg = math.degrees(math.acos(max(-1.0, min(1.0, -cos_sep))))
    earth_illum_fraction = 0.5 * (1.0 + math.cos(math.radians(earth_phase_deg)))

    local_solar_time_hr = ((_wrap180(longitude_east_deg - sub_solar_lon) + 180.0) / 360.0) * 24.0
    sun_diam_deg = SOLAR_ANGULAR_DIAMETER_1AU_DEG / r_moon_sun_au
    earth_diam_deg = 2.0 * math.degrees(math.asin(EARTH_RADIUS_KM / dist_earth_moon_km))

    return dict(
        utc=iso,
        julian_date=round(jd, 6),
        sun_azimuth_deg=round(sun_az, 4),
        sun_elevation_deg=round(sun_el, 4),
        sun_diameter_deg=round(sun_diam_deg, 4),
        sun_distance_au=round(r_moon_sun_au, 6),
        sub_solar_lat_deg=round(sub_solar_lat, 4),
        sub_solar_lon_east_deg=round(_wrap360(sub_solar_lon), 4),
        local_solar_time_hr=round(local_solar_time_hr, 3),
        earth_azimuth_deg=round(earth_az, 4),
        earth_elevation_deg=round(earth_el, 4),
        earth_diameter_deg=round(earth_diam_deg, 4),
        earth_distance_km=round(dist_earth_moon_km, 1),
        sub_earth_lat_deg=round(sub_earth_lat, 4),
        sub_earth_lon_east_deg=round(_wrap360(sub_earth_lon), 4),
        earth_phase_deg=round(earth_phase_deg, 3),
        earth_illuminated_fraction=round(earth_illum_fraction, 4),
    )


def earthshine_flux(earth_phase_deg, earth_distance_km=MEAN_EARTH_MOON_KM):
    """Glenar et al. (2019) diurnal-average solar-band Earthshine irradiance & illuminance."""
    g = math.radians(max(0.0, min(180.0, float(earth_phase_deg))))
    # Lambertian sphere phase law enhanced by forward ocean/cloud scattering at crescent phases
    lambert_phase = (math.sin(g) + (math.pi - g) * math.cos(g)) / math.pi
    cloud_forward = 1.0 + 0.35 * (math.sin(0.5 * g) ** 4)
    phase_factor = min(1.0, lambert_phase * cloud_forward)
    dist_scale = (MEAN_EARTH_MOON_KM / max(earth_distance_km, 300000.0)) ** 2
    irradiance_wm2 = EARTHSHINE_FULL_IRRADIANCE_VIS_WM2 * phase_factor * dist_scale
    illuminance_lux = EARTHSHINE_FULL_ILLUMINANCE_LUX * phase_factor * dist_scale
    sun_ratio = illuminance_lux / SOLAR_ILLUMINANCE_1AU_LUX
    return dict(
        earth_phase_deg=round(float(earth_phase_deg), 3),
        phase_factor=round(phase_factor, 5),
        visible_irradiance_wm2=round(irradiance_wm2, 6),
        photopic_illuminance_lux=round(illuminance_lux, 4),
        ratio_to_1au_sun=sun_ratio,
    )


def luminance_to_ev100(luminance_cd_m2):
    """ISO 2720 / Wagner & Robinson (2025) Section 1.4 photographic EV (ISO 100, K=12.5)."""
    if luminance_cd_m2 <= 0.0:
        return -20.0
    return math.log2(luminance_cd_m2 / 0.125)


def ev100_to_blender_exposure(ev100, sun_energy=1.0, sun_distance_au=1.0):
    """Convert target camera EV100 into Blender Cycles exposure stops."""
    irradiance_scale = max(sun_energy, 1e-6) * (sun_distance_au ** 2)
    return EV100_BLENDER_EXPOSURE_OFFSET - float(ev100) - math.log2(irradiance_scale)


def radiometric_report(cfg, bands_rgb, eph=None):
    """Predict sunlit, opposition, phase-reddening, PSR secondary-bounce & Earthshine metrics."""
    r_au = eph['sun_distance_au'] if eph else 1.0
    e_lux = SOLAR_ILLUMINANCE_1AU_LUX / (r_au * r_au)
    e_wm2 = SOLAR_IRRADIANCE_1AU_WM2 / (r_au * r_au)
    sun_el = float(getattr(cfg, 'sun_elevation', 18.0))
    inc_deg = max(0.0, min(89.9, 90.0 - sun_el))
    mu0 = math.cos(math.radians(inc_deg)) if sun_el > 0.0 else 0.0

    # Cross-Sun nadir viewing (phase = inc_deg, emergence = 0) and down-Sun opposition
    rgb_nadir = pm.spectral_analytic(inc_deg, inc_deg, 0.0, bands_rgb, opposition=cfg.opposition)
    lum_weight = (0.2126, 0.7152, 0.0722)
    fr_photopic = sum(w * c for w, c in zip(lum_weight, rgb_nadir))
    sunlit_lum_cd_m2 = e_lux * mu0 * fr_photopic if sun_el > 0.0 else 0.0

    rgb_opp0 = pm.spectral_analytic(0.0, 30.0, 30.0, bands_rgb, opposition=1.0)
    rgb_opp30 = pm.spectral_analytic(30.0, 30.0, 0.0, bands_rgb, opposition=1.0)
    rgb_opp75 = pm.spectral_analytic(75.0, 60.0, 15.0, bands_rgb, opposition=1.0)
    rb_0 = rgb_opp0[0] / max(rgb_opp0[2], 1e-9)
    rb_30 = rgb_opp30[0] / max(rgb_opp30[2], 1e-9)
    rb_75 = rgb_opp75[0] / max(rgb_opp75[2], 1e-9)

    r_hd_rgb = tuple(
        pm.hemispherical_analytic(30.0, opposition=cfg.opposition, **bands_rgb[ch])
        for ch in ('R', 'G', 'B')
    )
    r_hd_rec709 = pm.apply_cie_rec709(pm.scalar, *r_hd_rgb)
    r_hd_photopic = sum(w * c for w, c in zip(lum_weight, r_hd_rec709))
    bond_g = pm.bond_albedo(opposition=cfg.opposition, **bands_rgb['G'])

    # Typical crater PSR secondary luminance estimate (view factor F_wall ~ 0.08 on a 20-deg sunlit rim;
    # Wagner & Robinson 2025 Section 3.1: summer PSRs span ~0.5 to 32 cd/m^2, EV 2 to 8)
    wall_inc = max(10.0, abs(sun_el + 20.0)) if sun_el > -15.0 else 90.0
    if wall_inc < 89.5 and sun_el > -5.0:
        wall_fr = sum(w * c for w, c in zip(lum_weight, pm.spectral_analytic(90.0, 90.0 - min(89.0, max(0.5, sun_el + 18.0)), 60.0, bands_rgb, opposition=cfg.opposition)))
        wall_mu0 = math.sin(math.radians(max(0.5, sun_el + 18.0)))
        psr_secondary_cd_m2 = e_lux * wall_mu0 * wall_fr * (0.08 * math.pi) * (r_hd_photopic / math.pi)
    else:
        psr_secondary_cd_m2 = 0.0

    earth_phase = eph['earth_phase_deg'] if eph else float(getattr(cfg, 'earth_phase', 45.0))
    earth_dist = eph['earth_distance_km'] if eph else MEAN_EARTH_MOON_KM
    earth_el = eph['earth_elevation_deg'] if eph else float(getattr(cfg, 'earth_elevation', 0.0))
    es = earthshine_flux(earth_phase, earth_dist)
    earthshine_cd_m2 = (
        es['photopic_illuminance_lux'] * math.sin(math.radians(earth_el)) * (r_hd_photopic / math.pi)
        if getattr(cfg, 'earthshine', False) and earth_el > 0.0 else 0.0
    )

    return dict(
        solar_irradiance_wm2=round(e_wm2, 2),
        solar_illuminance_lux=round(e_lux, 1),
        horizontal_sunlit_luminance_cd_m2=round(sunlit_lum_cd_m2, 2),
        horizontal_sunlit_ev100=round(luminance_to_ev100(sunlit_lum_cd_m2), 2) if sunlit_lum_cd_m2 > 0 else None,
        hemispherical_albedo_rec709=[round(x, 5) for x in r_hd_rec709],
        bond_spherical_albedo_566nm=round(bond_g, 5),
        opposition_surge_ratio_0_to_30deg=round(rgb_opp0[1] / max(rgb_opp30[1], 1e-9), 4),
        phase_reddening_R_over_B=dict(
            phase_0deg=round(rb_0, 4),
            phase_30deg=round(rb_30, 4),
            phase_75deg=round(rb_75, 4),
            reddening_0_to_75_pct=round((rb_75 / rb_0 - 1.0) * 100.0, 2),
        ),
        estimated_crater_shadow_secondary_cd_m2=round(psr_secondary_cd_m2, 3),
        estimated_crater_shadow_secondary_ev100=round(luminance_to_ev100(psr_secondary_cd_m2), 2) if psr_secondary_cd_m2 > 0 else None,
        earthshine=dict(es, horizontal_luminance_cd_m2=round(earthshine_cd_m2, 4),
                        horizontal_ev100=round(luminance_to_ev100(earthshine_cd_m2), 2) if earthshine_cd_m2 > 0 else None),
        ephemeris=eph,
    )


def configure_sun_limb_darkening(sun_obj, enabled=True, warm_amo=False):
    """Build Neckel & Labs (1994) wavelength-dependent solar limb darkening on a Blender 5.2 Sun light.

    Normalizes each RGB channel by 1 / (1 - u_lambda / 3) so unoccluded total
    irradiance is identically 1.000000 while partial horizon penumbrae dim and
    redden toward the solar limb.
    """
    nt = sun_obj.data.node_tree
    if nt is None:
        return
    nodes, links = nt.nodes, nt.links
    nodes.clear()
    out = nodes.new('ShaderNodeOutputLight'); out.location = (700, 0)
    em = nodes.new('ShaderNodeEmission'); em.name = 'SOLAR_EMISSION'; em.location = (480, 0)
    em.inputs['Strength'].default_value = 1.0
    links.new(em.outputs['Emission'], out.inputs['Surface'])
    base_rgb = AMO_SUN_REC709 if warm_amo else (1.0, 1.0, 1.0)
    if not enabled:
        em.inputs['Color'].default_value = (*base_rgb, 1.0)
        return

    geom = nodes.new('ShaderNodeNewGeometry'); geom.location = (-900, 200)
    sdir = nodes.new('ShaderNodeCombineXYZ'); sdir.name = 'SUN_DIRECTION'; sdir.location = (-900, -140)
    expressions = [
        'cos(rx)*sin(ry)*cos(rz)+sin(rx)*sin(rz)',
        'cos(rx)*sin(ry)*sin(rz)-sin(rx)*cos(rz)',
        'cos(rx)*cos(ry)',
    ]
    for i, expr in enumerate(expressions):
        dr = sdir.inputs[i].driver_add('default_value').driver
        dr.expression = expr
        for name, axis in [('rx', 'ROT_X'), ('ry', 'ROT_Y'), ('rz', 'ROT_Z')]:
            v = dr.variables.new(); v.name = name; v.type = 'TRANSFORMS'
            v.targets[0].id = sun_obj; v.targets[0].transform_type = axis; v.targets[0].transform_space = 'WORLD_SPACE'

    rev = nodes.new('ShaderNodeVectorMath'); rev.operation = 'SCALE'; rev.inputs['Scale'].default_value = -1.0; rev.location = (-680, 200)
    links.new(geom.outputs['Incoming'], rev.inputs[0])
    cross = nodes.new('ShaderNodeVectorMath'); cross.operation = 'CROSS_PRODUCT'; cross.location = (-480, 120)
    links.new(rev.outputs['Vector'], cross.inputs[0]); links.new(sdir.outputs['Vector'], cross.inputs[1])
    sin_off = nodes.new('ShaderNodeVectorMath'); sin_off.operation = 'LENGTH'; sin_off.location = (-280, 120)
    links.new(cross.outputs['Vector'], sin_off.inputs[0])

    sin_rad = nodes.new('ShaderNodeValue'); sin_rad.name = 'SIN_HALF_ANGLE'; sin_rad.location = (-480, -140)
    dr = sin_rad.outputs[0].driver_add('default_value').driver
    dr.expression = 'max(sin(angle/2), 1e-6)'
    var = dr.variables.new(); var.name = 'angle'; var.type = 'SINGLE_PROP'
    var.targets[0].id_type = 'LIGHT'; var.targets[0].id = sun_obj.data; var.targets[0].data_path = 'angle'

    # Note: for collimated Sun (angle == 0), sin_off == 0 -> r_norm == 0, Wait:
    # For angle == 0, only disc center is sampled so limb darkening must evaluate to 1.0 (not center peak 1/(1-u/3))!
    has_disc = nodes.new('ShaderNodeMath'); has_disc.operation = 'GREATER_THAN'; has_disc.inputs[1].default_value = 1e-4; has_disc.location = (-260, -220)
    links.new(sin_rad.outputs[0], has_disc.inputs[0])

    r_norm = nodes.new('ShaderNodeMath'); r_norm.operation = 'DIVIDE'; r_norm.use_clamp = True; r_norm.location = (-80, 120)
    links.new(sin_off.outputs['Value'], r_norm.inputs[0]); links.new(sin_rad.outputs[0], r_norm.inputs[1])
    r2 = nodes.new('ShaderNodeMath'); r2.operation = 'MULTIPLY'; r2.location = (80, 120)
    links.new(r_norm.outputs[0], r2.inputs[0]); links.new(r_norm.outputs[0], r2.inputs[1])
    one_m_r2 = nodes.new('ShaderNodeMath'); one_m_r2.operation = 'SUBTRACT'; one_m_r2.use_clamp = True; one_m_r2.inputs[0].default_value = 1.0; one_m_r2.location = (220, 120)
    links.new(r2.outputs[0], one_m_r2.inputs[1])
    mu_sun = nodes.new('ShaderNodeMath'); mu_sun.operation = 'SQRT'; mu_sun.location = (360, 120)
    links.new(one_m_r2.outputs[0], mu_sun.inputs[0])
    one_m_mu = nodes.new('ShaderNodeMath'); one_m_mu.operation = 'SUBTRACT'; one_m_mu.inputs[0].default_value = 1.0; one_m_mu.location = (500, 120)
    links.new(mu_sun.outputs[0], one_m_mu.inputs[1])

    comb = nodes.new('ShaderNodeCombineColor'); comb.mode = 'RGB'; comb.location = (300, -140)
    for idx, (u_l, norm_l, c_base) in enumerate(zip(SOLAR_LIMB_U_RGB, SOLAR_LIMB_NORM_RGB, base_rgb)):
        # limb = norm_l * (1 - u_l * (1 - mu_sun)) = norm_l + (-norm_l * u_l) * (1 - mu_sun)
        limb = nodes.new('ShaderNodeMath'); limb.operation = 'MULTIPLY_ADD'; limb.location = (-40, -340 - idx * 120)
        links.new(one_m_mu.outputs[0], limb.inputs[0])
        limb.inputs[1].default_value = -norm_l * u_l
        limb.inputs[2].default_value = norm_l
        # Blend with 1.0 when angle == 0 (collimated diagnostic Sun) so angle=0 gives exact unit irradiance!
        diff = nodes.new('ShaderNodeMath'); diff.operation = 'SUBTRACT'; diff.location = (110, -340 - idx * 120)
        links.new(limb.outputs[0], diff.inputs[0]); diff.inputs[1].default_value = 1.0
        blended = nodes.new('ShaderNodeMath'); blended.operation = 'MULTIPLY_ADD'; blended.location = (230, -340 - idx * 120)
        links.new(has_disc.outputs[0], blended.inputs[0]); links.new(diff.outputs[0], blended.inputs[1]); blended.inputs[2].default_value = 1.0
        scaled = nodes.new('ShaderNodeMath'); scaled.operation = 'MULTIPLY'; scaled.location = (350, -340 - idx * 120)
        links.new(blended.outputs[0], scaled.inputs[0]); scaled.inputs[1].default_value = c_base
        links.new(scaled.outputs[0], comb.inputs[idx])
    links.new(comb.outputs['Color'], em.inputs['Color'])
