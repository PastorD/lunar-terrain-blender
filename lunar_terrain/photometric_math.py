"""Hapke (2012) & Sato et al. (2014) multi-band rough-surface radiative transfer.

Supports:
- Two-lobe Henyey-Greenstein (2HG, c in [-1, 1], positive backward) and two-term
  Legendre polynomial single-particle phase functions (USGS ISIS HAPKEHEN/HAPKELEG;
  Sato et al. 2014; Lin et al. 2020; Wang et al. 2024).
- Shadow-hiding (SHOE) and coherent-backscatter (CBOE) opposition surges.
- Equant-grain top-layer porosity factor K(phi) with H(mu_e / K, w) multiple
  scattering matching USGS ISIS3 HapkeLROC.cpp (phi=0 gives K=1).
- Isotropic (IMSA) and first-order anisotropic (MIMSA, Hapke 2002) multiple
  scattering, preserving exact Helmholtz reciprocity.
- Macroscopic unresolved-slope roughness S(i, e, psi; theta) (Hapke 1984, 2012).
- Shared achromatic roughness geometry for 3-channel (643/566/415 nm) CIE 1931
  Linear Rec.709 spectral evaluation, capturing physical lunar phase reddening.
- 2x2 Gauss-Legendre hemispherical-directional reflectance r_hd(mu_e; lambda)
  for energy-conserving multi-bounce secondary PSR illumination, Earthshine and
  artificial rover/habitat lights.
"""
import math

DEFAULTS = dict(
    w=0.19069647789001465,
    b=0.26402950286865234,
    c=0.07014839351177216,
    B_SH0=2.1867916584014893,
    h_SH=0.07088305801153183,
    B_CB0=0.0,
    h_CB=1.0,
    theta=23.656600952148438,
)

# CIE 1931 2-deg D65-adapted tristimulus matrix mapping LROC WAC (643, 566, 415 nm)
# linear piece-wise reflectance to Linear Rec.709 / sRGB. Row sums are identically 1,
# so achromatic/monochrome 566 nm inputs pass through unchanged to machine precision.
WAC_643_566_415_TO_REC709 = (
    (0.752901, 0.338235, -0.091136),
    (-0.001291, 0.860558, 0.140733),
    (-0.015219, 0.184118, 0.831101),
)

# 2x2 Gauss-Legendre quadrature nodes & weights on [0, 1] x [0, pi] (symmetric 2x for [0, 2pi])
_G2_LOC = (0.21132486540518713, 0.7886751345948129)
_G2_WT = (0.5, 0.5)
HEMISPHERE_QUAD_2X2 = tuple(
    (u0, math.sqrt(max(0.0, 1.0 - u0 * u0)), math.cos(math.pi * p), u0 * wu * (2.0 * math.pi * wp))
    for u0, wu in zip(_G2_LOC, _G2_WT)
    for p, wp in zip(_G2_LOC, _G2_WT)
)


def _ops(m):
    add = lambda a, b: m('ADD', a, b)
    sub = lambda a, b: m('SUBTRACT', a, b)
    mul = lambda a, b: m('MULTIPLY', a, b)
    div = lambda a, b: m('DIVIDE', a, m('MAXIMUM', b, 1e-8))
    sq = lambda a: mul(a, a)
    sqrt = lambda a: m('SQRT', m('MAXIMUM', a, 0.0))
    exp = lambda a: m('EXPONENT', m('MAXIMUM', a, -80.0))
    clamp = lambda a, lo, hi: m('MAXIMUM', lo, m('MINIMUM', hi, a))
    choose = lambda cond, a, b: add(mul(cond, a), mul(sub(1.0, cond), b))
    return add, sub, mul, div, sq, sqrt, exp, clamp, choose


def porosity_factor(m, phi):
    """Equant-grain porosity K(phi) (Hapke 2008; USGS ISIS HapkeLROC.cpp). phi=0 -> K=1."""
    if isinstance(phi, (int, float)) and phi <= 0.0:
        return 1.0
    add, sub, mul, div, sq, _, _, clamp, choose = _ops(m)
    phi_c = clamp(phi, 0.0, 0.58)
    u = mul(1.209, m('POWER', m('MAXIMUM', phi_c, 1e-12), 2.0 / 3.0))
    u_safe = clamp(u, 1e-5, 0.98)
    neg_ln = mul(-1.0, m('LOGARITHM', sub(1.0, u_safe), math.e))
    exact = div(neg_ln, u_safe)
    series = add(1.0, mul(u, add(0.5, mul(1.0 / 3.0, u))))
    return choose(m('LESS_THAN', u, 1e-3), series, exact)


def roughness_geometry(m, mu0, mu, ca, theta):
    """Achromatic Hapke (1984, 2012) effective cosines and shadowing factor S(i,e,psi;theta)."""
    add, sub, mul, div, sq, sqrt, exp, clamp, choose = _ops(m)
    valid = mul(m('GREATER_THAN', mu0, 1e-6), m('GREATER_THAN', mu, 1e-6))
    mu0_c, mu_c = clamp(mu0, 1e-6, 1.0), clamp(mu, 1e-6, 1.0)
    ca_c = clamp(ca, -1.0, 1.0)
    si, se = sqrt(sub(1.0, sq(mu0_c))), sqrt(sub(1.0, sq(mu_c)))
    cospsi = clamp(div(sub(ca_c, mul(mu0_c, mu_c)), mul(si, se)), -1.0, 1.0)
    psi = m('ARCCOSINE', cospsi)
    sinhalf2 = mul(0.5, sub(1.0, cospsi))
    fpsi = exp(mul(-2.0, sqrt(div(sub(1.0, cospsi), add(1.0, cospsi)))))
    tangent = m('MAXIMUM', m('TANGENT', mul(theta, math.pi / 180.0)), 1e-7)
    chi = div(1.0, sqrt(add(1.0, mul(math.pi, sq(tangent)))))

    def ef(cosine, sine):
        z = div(cosine, mul(tangent, sine))
        return exp(mul(-2.0 / math.pi, z)), exp(mul(-1.0 / math.pi, sq(z)))

    e1i, e2i = ef(mu0_c, si)
    e1e, e2e = ef(mu_c, se)
    eta_i = mul(chi, add(mu0_c, div(mul(mul(si, tangent), e2i), sub(2.0, e1i))))
    eta_e = mul(chi, add(mu_c, div(mul(mul(se, tangent), e2e), sub(2.0, e1e))))
    # i <= e corresponds to cos(i) >= cos(e)
    ie = sub(1.0, m('LESS_THAN', mu0_c, mu_c))
    d_i = sub(sub(2.0, e1e), mul(div(psi, math.pi), e1i))
    d_e = sub(sub(2.0, e1i), mul(div(psi, math.pi), e1e))
    ni = choose(ie, div(add(mul(cospsi, e2e), mul(sinhalf2, e2i)), d_i), div(sub(e2i, mul(sinhalf2, e2e)), d_e))
    ne = choose(ie, div(sub(e2e, mul(sinhalf2, e2i)), d_i), div(add(mul(cospsi, e2i), mul(sinhalf2, e2e)), d_e))
    u0 = m('MAXIMUM', mul(chi, add(mu0_c, mul(mul(si, tangent), ni))), 1e-8)
    u = m('MAXIMUM', mul(chi, add(mu_c, mul(mul(se, tangent), ne))), 1e-8)
    q_i, q_e = div(mu0_c, eta_i), div(mu_c, eta_e)
    shadow = div(
        mul(mul(div(u, eta_e), q_i), chi),
        add(sub(1.0, fpsi), mul(mul(fpsi, chi), choose(ie, q_i, q_e))),
    )
    phase_tan = sqrt(div(sub(1.0, ca_c), add(1.0, ca_c)))
    return dict(valid=valid, mu0=mu0_c, mu=mu_c, ca=ca_c, u0=u0, u=u, shadow=shadow, phase_tan=phase_tan)


def band_kernel(m, geom, w, b, c, B_SH0, h_SH, B_CB0=0.0, h_CB=1.0, opposition=1.0, K=1.0, use_legendre=0.0, anisotropic_ms=0.0):
    """Evaluate pi * f_r(i, e, alpha; lambda) for one spectral band using shared geometry."""
    add, sub, mul, div, sq, sqrt, exp, clamp, choose = _ops(m)
    ca, u0, u, shadow, phase_tan = geom['ca'], geom['u0'], geom['u'], geom['shadow'], geom['phase_tan']
    bsh = div(mul(opposition, B_SH0), add(1.0, div(phase_tan, m('MAXIMUM', h_SH, 1e-5))))

    if isinstance(B_CB0, (int, float)) and B_CB0 == 0.0:
        one_plus_bcb = 1.0
    else:
        x = div(phase_tan, m('MAXIMUM', h_CB, 1e-5))
        cb_regular = div(add(1.0, div(sub(1.0, exp(mul(-1.0, x))), x)), mul(2.0, sq(add(1.0, x))))
        cb_shape = choose(m('LESS_THAN', x, 0.001), sub(1.0, mul(2.25, x)), cb_regular)
        one_plus_bcb = add(1.0, mul(mul(opposition, B_CB0), cb_shape))

    # Two-lobe Henyey-Greenstein phase function (c in [-1, 1], positive backward)
    b_hg = clamp(b, 0.0, 0.95)
    b2 = sq(b_hg)
    t = mul(mul(2.0, b_hg), ca)
    backward = div(sub(1.0, b2), m('POWER', m('MAXIMUM', sub(add(1.0, b2), t), 1e-8), 1.5))
    forward = div(sub(1.0, b2), m('POWER', m('MAXIMUM', add(add(1.0, b2), t), 1e-8), 1.5))
    phase_hg = add(mul(mul(0.5, add(1.0, c)), backward), mul(mul(0.5, sub(1.0, c)), forward))

    if isinstance(use_legendre, (int, float)) and use_legendre == 0.0:
        phase = phase_hg
        a1 = mul(3.0, mul(b_hg, c))
    else:
        # Two-term Legendre polynomial: P(alpha) = max(0, 1 + b*cos(alpha) + c*(1.5*cos^2(alpha) - 0.5))
        p2 = mul(0.5, sub(mul(3.0, sq(ca)), 1.0))
        phase_lg = m('MAXIMUM', 0.0, add(1.0, add(mul(b, ca), mul(c, p2))))
        if isinstance(use_legendre, (int, float)) and use_legendre == 1.0:
            phase = phase_lg
            a1 = b
        else:
            phase = choose(use_legendre, phase_lg, phase_hg)
            a1 = choose(use_legendre, b, mul(3.0, mul(b_hg, c)))

    w_c = clamp(w, 1e-4, 0.999)
    gamma = sqrt(sub(1.0, w_c))
    r0 = div(sub(1.0, gamma), add(1.0, gamma))

    def H(v):
        logarithm = m('LOGARITHM', add(1.0, div(1.0, v)), math.e)
        term = add(r0, mul(mul(0.5, sub(1.0, mul(mul(2.0, r0), v))), logarithm))
        return div(1.0, m('MAXIMUM', sub(1.0, mul(mul(w_c, v), term)), 1e-6))

    if isinstance(K, (int, float)) and K == 1.0:
        x0, x1 = u0, u
    else:
        x0, x1 = div(u0, K), div(u, K)

    h0, h1 = H(x0), H(x1)
    imsa = sub(mul(h0, h1), 1.0)
    if isinstance(anisotropic_ms, (int, float)) and anisotropic_ms == 0.0:
        ms = imsa
    else:
        # First-order anisotropic multiple scattering (Hapke 2002 Eq. 23; beta_1 = -1/2):
        a1_c = clamp(a1, -1.0, 1.0)
        h0m, h1m = sub(h0, 1.0), sub(h1, 1.0)
        pm0_0 = sub(1.0, mul(0.5, mul(a1_c, clamp(x0, 0.0, 1.0))))
        pm0_1 = sub(1.0, mul(0.5, mul(a1_c, clamp(x1, 0.0, 1.0))))
        pmm = add(1.0, mul(0.25, a1_c))
        mimsa = add(add(mul(pm0_0, h1m), mul(pm0_1, h0m)), mul(pmm, mul(h0m, h1m)))
        ms = mimsa if (isinstance(anisotropic_ms, (int, float)) and anisotropic_ms == 1.0) else add(mul(sub(1.0, anisotropic_ms), imsa), mul(anisotropic_ms, mimsa))

    scatter = add(mul(add(1.0, bsh), phase), ms)
    kw4 = mul(K, div(w_c, 4.0)) if not (isinstance(K, (int, float)) and K == 1.0) else div(w_c, 4.0)
    ls = div(u0, add(u0, u))
    return mul(geom['valid'], mul(mul(mul(mul(kw4, ls), scatter), one_plus_bcb), div(shadow, geom['mu0'])))


def kernel(m, mu0, mu, ca, p, opposition):
    """Backwards-compatible single-band kernel returning pi * f_r."""
    geom = roughness_geometry(m, mu0, mu, ca, p['theta'])
    K = porosity_factor(m, p['phi']) if 'phi' in p else 1.0
    use_lg = p['use_legendre'] if 'use_legendre' in p else 0.0
    ams = p['anisotropic_ms'] if 'anisotropic_ms' in p else 0.0
    return band_kernel(
        m, geom, p['w'], p['b'], p['c'], p['B_SH0'], p['h_SH'],
        p.get('B_CB0', 0.0) if isinstance(p, dict) else p['B_CB0'],
        p.get('h_CB', 1.0) if isinstance(p, dict) else p['h_CB'],
        opposition, K=K, use_legendre=use_lg, anisotropic_ms=ams,
    )


def hemispherical_band_set(m, mu, theta, band_params, opposition=1.0, K=1.0, use_legendre=0.0, anisotropic_ms=0.0):
    """2x2 Gauss-Legendre hemispherical-directional reflectance r_hd(mu_e) for N bands sharing geometry."""
    add, sub, mul, div, sq, sqrt, _, clamp, _ = _ops(m)
    mu_c = clamp(mu, 1e-4, 1.0)
    se = sqrt(sub(1.0, sq(mu_c)))
    totals = [0.0 for _ in band_params]
    for u0_val, si_val, cospsi_val, weight in HEMISPHERE_QUAD_2X2:
        ca_q = add(mul(u0_val, mu_c), mul(si_val * cospsi_val, se))
        geom_q = roughness_geometry(m, u0_val, mu_c, ca_q, theta)
        scale = weight / math.pi  # band_kernel returns pi * f_r; r_hd = sum(f_r * u0 * dw)
        for idx, bp in enumerate(band_params):
            pi_f = band_kernel(
                m, geom_q, bp['w'], bp['b'], bp['c'], bp['B_SH0'], bp['h_SH'],
                bp.get('B_CB0', 0.0), bp.get('h_CB', 1.0),
                opposition=opposition, K=K, use_legendre=use_legendre, anisotropic_ms=anisotropic_ms,
            )
            term = mul(scale, pi_f)
            totals[idx] = term if (isinstance(totals[idx], float) and totals[idx] == 0.0) else add(totals[idx], term)
    return [clamp(t, 0.0, 0.995) for t in totals]


def apply_cie_rec709(m, f_643, f_566, f_415):
    """Transform (643, 566, 415 nm) reflectances to non-negative Linear Rec.709 RGB."""
    add, _, mul, _, _, _, _, _, _ = _ops(m)
    channels = []
    for r643, r566, r415 in WAC_643_566_415_TO_REC709:
        val = add(add(mul(r643, f_643), mul(r566, f_566)), mul(r415, f_415))
        channels.append(m('MAXIMUM', 0.0, val))
    return tuple(channels)


def scalar(op, a, b=None):
    if op == 'ADD': return a + b
    if op == 'SUBTRACT': return a - b
    if op == 'MULTIPLY': return a * b
    if op == 'DIVIDE': return a / b
    if op == 'MAXIMUM': return max(a, b)
    if op == 'MINIMUM': return min(a, b)
    if op == 'POWER': return a ** b
    if op == 'SQRT': return math.sqrt(a)
    if op == 'EXPONENT': return math.exp(a)
    if op == 'ARCCOSINE': return math.acos(a)
    if op == 'TANGENT': return math.tan(a)
    if op == 'LOGARITHM': return math.log(a, b)
    if op == 'GREATER_THAN': return float(a > b)
    if op == 'LESS_THAN': return float(a < b)
    raise ValueError(op)


def analytic(alpha_deg, incidence_deg=30, emergence_deg=30, opposition=1, **overrides):
    """Bidirectional reflectance Distribution Function f_r (sr^-1)."""
    params = DEFAULTS | overrides
    return kernel(
        scalar,
        math.cos(math.radians(incidence_deg)),
        math.cos(math.radians(emergence_deg)),
        math.cos(math.radians(alpha_deg)),
        params,
        opposition,
    ) / math.pi


def hemispherical_analytic(emergence_deg=0.0, opposition=1.0, exact_quadrature=False, **overrides):
    """Hemispherical-directional reflectance r_hd(e) = int_{2pi} f_r(i, e, alpha) cos(i) dw_i."""
    params = DEFAULTS | overrides
    if not exact_quadrature:
        K = porosity_factor(scalar, params.get('phi', 0.0))
        return hemispherical_band_set(
            scalar,
            math.cos(math.radians(emergence_deg)),
            params['theta'],
            [params],
            opposition=opposition,
            K=K,
            use_legendre=params.get('use_legendre', 0.0),
            anisotropic_ms=params.get('anisotropic_ms', 0.0),
        )[0]
    import numpy as np
    mn, mw = np.polynomial.legendre.leggauss(24)
    u0_q, wu_q = 0.5 * (mn + 1.0), 0.5 * mw
    pn, pw = np.polynomial.legendre.leggauss(24)
    psi_q, wp_q = 0.5 * math.pi * (pn + 1.0), math.pi * pw
    er = math.radians(emergence_deg)
    mu, se = math.cos(er), math.sin(er)
    total = 0.0
    for u0, wu in zip(u0_q, wu_q):
        idg = math.degrees(math.acos(float(u0)))
        si = math.sqrt(max(0.0, 1.0 - float(u0) ** 2))
        for psi, wp in zip(psi_q, wp_q):
            ca = max(-1.0, min(1.0, float(u0) * mu + si * se * math.cos(float(psi))))
            total += analytic(math.degrees(math.acos(ca)), idg, emergence_deg, opposition=opposition, **params) * float(u0 * wu * wp)
    return float(total)


def bond_albedo(opposition=1.0, **overrides):
    """Bihemispherical (spherical / Bond) reflectance r_bh = 2 * int_0^1 r_hd(mu) mu dmu."""
    total = 0.0
    for mu, w_mu in zip(_G2_LOC, _G2_WT):
        e_deg = math.degrees(math.acos(mu))
        total += 2.0 * hemispherical_analytic(e_deg, opposition=opposition, **overrides) * mu * w_mu
    return total


def spectral_analytic(alpha_deg, incidence_deg=30.0, emergence_deg=30.0, bands_rgb=None, opposition=1.0, cie_transform=True):
    """Evaluate 3-band (R=643, G=566, B=415 nm) BRDF f_r (sr^-1) in Linear Rec.709."""
    if bands_rgb is None:
        f = analytic(alpha_deg, incidence_deg, emergence_deg, opposition=opposition)
        return (f, f, f)
    f_r = analytic(alpha_deg, incidence_deg, emergence_deg, opposition=opposition, **bands_rgb['R'])
    f_g = analytic(alpha_deg, incidence_deg, emergence_deg, opposition=opposition, **bands_rgb['G'])
    f_b = analytic(alpha_deg, incidence_deg, emergence_deg, opposition=opposition, **bands_rgb['B'])
    if not cie_transform:
        return (f_r, f_g, f_b)
    return apply_cie_rec709(scalar, f_r, f_g, f_b)
