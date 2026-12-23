"""Reference Open Shading Language (OSL) implementation of the 3-band Hapke (2012)
rough-surface lunar reflectance model.

Native Cycles Shader Nodes in hapke.py are used by default so scenes render on
both CPU and GPU without external script files. This OSL shader provides an
inspectable reference implementation for CPU OSL pipelines (comparable to CORTO,
SISPO and Villa et al. 2023) and independent cross-verification in tests.
"""

HAPKE_OSL_SOURCE = r"""
/* Hapke (2012) & Sato et al. (2014) 3-band CIE Rec.709 Lunar Regolith Shader */
float hapke_H(float x, float w, float r0) {
    float xv = max(x, 1e-6);
    float term = r0 + 0.5 * (1.0 - 2.0 * r0 * xv) * log(1.0 + 1.0 / xv);
    return 1.0 / max(1.0 - w * xv * term, 1e-6);
}

float hapke_band(
    float u0, float u, float mu0, float ca, float phase_tan, float shadow,
    float w, float b, float c, float B_SH0, float h_SH,
    float B_CB0, float h_CB, float opposition, float K,
    int use_legendre, int anisotropic_ms
) {
    float wc = clamp(w, 1e-4, 0.999);
    float bsh = (opposition * B_SH0) / (1.0 + phase_tan / max(h_SH, 1e-5));
    float one_plus_bcb = 1.0;
    if (B_CB0 > 0.0) {
        float x = phase_tan / max(h_CB, 1e-5);
        float cb = (x < 0.001) ? (1.0 - 2.25 * x) : ((1.0 + (1.0 - exp(-x)) / x) / (2.0 * (1.0 + x) * (1.0 + x)));
        one_plus_bcb = 1.0 + opposition * B_CB0 * cb;
    }
    float phase = 1.0;
    float a1 = 0.0;
    if (use_legendre != 0) {
        phase = max(0.0, 1.0 + b * ca + c * 0.5 * (3.0 * ca * ca - 1.0));
        a1 = b;
    } else {
        float bh = clamp(b, 0.0, 0.95);
        float b2 = bh * bh;
        float t = 2.0 * bh * ca;
        float back = (1.0 - b2) / pow(max(1.0 + b2 - t, 1e-8), 1.5);
        float fwd  = (1.0 - b2) / pow(max(1.0 + b2 + t, 1e-8), 1.5);
        phase = 0.5 * (1.0 + c) * back + 0.5 * (1.0 - c) * fwd;
        a1 = 3.0 * bh * c;
    }
    float gamma = sqrt(1.0 - wc);
    float r0 = (1.0 - gamma) / (1.0 + gamma);
    float x0 = u0 / K;
    float x1 = u / K;
    float h0 = hapke_H(x0, wc, r0);
    float h1 = hapke_H(x1, wc, r0);
    float ms = h0 * h1 - 1.0;
    if (anisotropic_ms != 0) {
        float a1c = clamp(a1, -1.0, 1.0);
        float h0m = h0 - 1.0;
        float h1m = h1 - 1.0;
        ms = (1.0 - 0.5 * a1c * clamp(x0, 0.0, 1.0)) * h1m
           + (1.0 - 0.5 * a1c * clamp(x1, 0.0, 1.0)) * h0m
           + (1.0 + 0.25 * a1c) * h0m * h1m;
    }
    float scatter = (1.0 + bsh) * phase + ms;
    return K * (wc * 0.25) * (u0 / (u0 + u)) * scatter * one_plus_bcb * (shadow / mu0);
}

shader hapke_lunar_regolith(
    normal Normal = N,
    vector SunDirection = vector(0.0, 0.0, 1.0),
    color Tint = color(1.0, 1.0, 1.0),
    float w_R = 0.22179, float b_R = 0.2469, float c_R = 0.2309, float B_SH0_R = 1.9531, float h_SH_R = 0.06334,
    float w   = 0.19070, float b   = 0.2640, float c   = 0.0701, float B_SH0   = 2.1868, float h_SH   = 0.07088,
    float w_B = 0.13172, float b_B = 0.2491, float c_B = 0.2094, float B_SH0_B = 2.4990, float h_SH_B = 0.08560,
    float B_CB0 = 0.0, float h_CB = 1.0,
    float theta = 23.6566,
    float phi = 0.0,
    float Opposition = 1.0,
    int UseLegendre = 0,
    int AnisotropicMS = 0,
    output closure color BSDF = 0,
    output color PiReflectance = color(0.0)
) {
    vector s = normalize(SunDirection);
    vector n = normalize(Normal);
    vector v = normalize(I);
    float mu0_raw = dot(n, s);
    float mu_raw = dot(n, v);
    if (mu0_raw <= 1e-6 || mu_raw <= 1e-6) {
        PiReflectance = color(0.0);
        BSDF = 0;
        return;
    }
    float mu0 = clamp(mu0_raw, 1e-6, 1.0);
    float mu  = clamp(mu_raw, 1e-6, 1.0);
    float ca  = clamp(dot(s, v), -1.0, 1.0);
    float si = sqrt(max(0.0, 1.0 - mu0 * mu0));
    float se = sqrt(max(0.0, 1.0 - mu * mu));
    float cospsi = clamp((ca - mu0 * mu) / max(si * se, 1e-8), -1.0, 1.0);
    float psi = acos(cospsi);
    float sinhalf2 = 0.5 * (1.0 - cospsi);
    float fpsi = exp(max(-80.0, -2.0 * sqrt(max(0.0, (1.0 - cospsi) / max(1.0 + cospsi, 1e-8)))));
    float tant = max(tan(radians(theta)), 1e-7);
    float chi = 1.0 / sqrt(1.0 + M_PI * tant * tant);

    float zi = mu0 / max(tant * si, 1e-8);
    float ze = mu  / max(tant * se, 1e-8);
    float e1i = exp(max(-80.0, -2.0 / M_PI * zi)), e2i = exp(max(-80.0, -1.0 / M_PI * zi * zi));
    float e1e = exp(max(-80.0, -2.0 / M_PI * ze)), e2e = exp(max(-80.0, -1.0 / M_PI * ze * ze));
    float eta_i = chi * (mu0 + si * tant * e2i / max(2.0 - e1i, 1e-8));
    float eta_e = chi * (mu  + se * tant * e2e / max(2.0 - e1e, 1e-8));
    float d_i = 2.0 - e1e - (psi / M_PI) * e1i;
    float d_e = 2.0 - e1i - (psi / M_PI) * e1e;
    float ni, ne;
    if (mu0 >= mu) {
        ni = (cospsi * e2e + sinhalf2 * e2i) / max(d_i, 1e-8);
        ne = (e2e - sinhalf2 * e2i) / max(d_i, 1e-8);
    } else {
        ni = (e2i - sinhalf2 * e2e) / max(d_e, 1e-8);
        ne = (cospsi * e2i + sinhalf2 * e2e) / max(d_e, 1e-8);
    }
    float u0 = max(chi * (mu0 + si * tant * ni), 1e-8);
    float u  = max(chi * (mu  + se * tant * ne), 1e-8);
    float q_i = mu0 / max(eta_i, 1e-8);
    float q_e = mu  / max(eta_e, 1e-8);
    float q_sel = (mu0 >= mu) ? q_i : q_e;
    float shadow = ((u / max(eta_e, 1e-8)) * q_i * chi) / max((1.0 - fpsi) + fpsi * chi * q_sel, 1e-8);
    float phase_tan = sqrt(max(0.0, (1.0 - ca) / max(1.0 + ca, 1e-8)));

    float K = 1.0;
    if (phi > 0.0) {
        float up = 1.209 * pow(clamp(phi, 0.0, 0.58), 2.0 / 3.0);
        K = (up < 1e-3) ? (1.0 + up * (0.5 + up / 3.0)) : (-log(1.0 - min(up, 0.98)) / up);
    }

    float f643 = hapke_band(u0, u, mu0, ca, phase_tan, shadow, w_R, b_R, c_R, B_SH0_R, h_SH_R, B_CB0, h_CB, Opposition, K, UseLegendre, AnisotropicMS);
    float f566 = hapke_band(u0, u, mu0, ca, phase_tan, shadow, w,   b,   c,   B_SH0,   h_SH,   B_CB0, h_CB, Opposition, K, UseLegendre, AnisotropicMS);
    float f415 = hapke_band(u0, u, mu0, ca, phase_tan, shadow, w_B, b_B, c_B, B_SH0_B, h_SH_B, B_CB0, h_CB, Opposition, K, UseLegendre, AnisotropicMS);

    float rec_r = max(0.0,  0.752901 * f643 + 0.338235 * f566 - 0.091136 * f415);
    float rec_g = max(0.0, -0.001291 * f643 + 0.860558 * f566 + 0.140733 * f415);
    float rec_b = max(0.0, -0.015219 * f643 + 0.184118 * f566 + 0.831101 * f415);

    PiReflectance = Tint * color(rec_r, rec_g, rec_b);
    BSDF = PiReflectance * diffuse(n);
}
"""


def install_text_block(bpy_module, name='Hapke_Lunar_Regolith.osl'):
    text = bpy_module.data.texts.get(name) or bpy_module.data.texts.new(name)
    text.clear()
    text.write(HAPKE_OSL_SOURCE.lstrip())
    return text
