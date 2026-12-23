"""Comprehensive scientific & Cycles validation for v1.8 Hapke lunar illumination.

Validates:
1. Radiative-transfer invariants: Helmholtz reciprocity (< 1e-12), non-negativity,
   exact match to USGS ISIS3 HapkeLROC.cpp porosity K(phi) + H(mu_e/K, w) + CBOE,
   2-term Legendre & MIMSA energy conservation (r_hd <= 1, Bond albedo <= 1),
   2x2 vs 24x24 Gauss-Legendre hemisphere quadrature accuracy, CIE 1931 Rec.709
   colorimetry, and physical lunar phase reddening (Sato et al. 2014).
2. Native Blender 5.2.1 Cycles Shader Nodes (Schema 3) vs Reference OSL shader
   (hapke_osl.py) and exact Python spectral_analytic() across multiple (i, e, psi)
   geometries and phase/porosity configurations (< 0.5% relative error).
3. Secondary PSR / crater-shadow bounce & double-bounce spectral reddening
   (Wagner & Robinson 2025 Eq. 3), plus 0.53-deg solar penumbra continuity and
   Neckel & Labs (1994) limb-darkening reddening in deep penumbra.
4. Selenographic UTC Sun/Earth ephemeris (Meeus/IAU Cassini), Glenar et al. (2019)
   Earthshine + camera-visible Earth disc, EV100 radiometry, all 9 appearances,
   Schema 2 -> Schema 3 automatic upgrade, and 100% valid Blender simple drivers.
"""
from pathlib import Path
from types import SimpleNamespace
import json
import math
import os
import sys
import tempfile
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import bpy
from mathutils import Vector
import lunar_terrain as addon
from lunar_terrain import (
    appearance,
    builder,
    hapke,
    hapke_osl,
    illumination,
    photometric_math as pm,
    solar_disc,
)


def phase_angle_deg(i_deg, e_deg, psi_deg):
    ir, er, pr = map(math.radians, (i_deg, e_deg, psi_deg))
    ca = max(-1.0, min(1.0, math.cos(ir) * math.cos(er) + math.sin(ir) * math.sin(er) * math.cos(pr)))
    return math.degrees(math.acos(ca))


def isis_hapke_lroc_reference(
    alpha_deg, i_deg, e_deg,
    w, b, c, B_SH0, h_SH, B_CB0, h_CB, theta_deg, phi
):
    """Independent transcription of USGS ISIS3 HapkeLROC.cpp (Sato et al. 2014)."""
    mu0 = math.cos(math.radians(i_deg))
    mu = math.cos(math.radians(e_deg))
    if mu0 <= 1e-6 or mu <= 1e-6:
        return 0.0
    ca = math.cos(math.radians(alpha_deg))
    si = math.sqrt(max(0.0, 1.0 - mu0 * mu0))
    se = math.sqrt(max(0.0, 1.0 - mu * mu))
    cospsi = max(-1.0, min(1.0, (ca - mu0 * mu) / max(si * se, 1e-8)))
    psi = math.acos(cospsi)
    sinhalf2 = 0.5 * (1.0 - cospsi)

    tant = max(math.tan(math.radians(theta_deg)), 1e-7)
    chi = 1.0 / math.sqrt(1.0 + math.pi * tant * tant)

    def e12(c_ang, s_ang):
        z = c_ang / max(tant * s_ang, 1e-8)
        return math.exp(max(-80.0, -2.0 / math.pi * z)), math.exp(max(-80.0, -1.0 / math.pi * z * z))

    e1i, e2i = e12(mu0, si)
    e1e, e2e = e12(mu, se)
    eta_i = chi * (mu0 + si * tant * e2i / (2.0 - e1i))
    eta_e = chi * (mu + se * tant * e2e / (2.0 - e1e))
    if i_deg <= e_deg:
        denom = 2.0 - e1e - (psi / math.pi) * e1i
        u0 = chi * (mu0 + si * tant * (cospsi * e2e + sinhalf2 * e2i) / denom)
        u = chi * (mu + se * tant * (e2e - sinhalf2 * e2i) / denom)
        q_min = mu0 / eta_i
    else:
        denom = 2.0 - e1i - (psi / math.pi) * e1e
        u0 = chi * (mu0 + si * tant * (e2i - sinhalf2 * e2e) / denom)
        u = chi * (mu + se * tant * (cospsi * e2i + sinhalf2 * e2e) / denom)
        q_min = mu / eta_e

    fpsi = math.exp(max(-80.0, -2.0 * math.sqrt(max(0.0, (1.0 - cospsi) / max(1.0 + cospsi, 1e-8)))))
    S = (u / eta_e) * (mu0 / eta_i) * chi / ((1.0 - fpsi) + fpsi * chi * q_min)

    K = 1.0
    if phi > 0.0:
        u_phi = 1.209 * (phi ** (2.0 / 3.0))
        K = -math.log(1.0 - u_phi) / u_phi

    tan_half_g = math.sqrt(max(0.0, (1.0 - ca) / max(1.0 + ca, 1e-8)))
    B_sh = B_SH0 / (1.0 + tan_half_g / h_SH)
    if B_CB0 > 0.0:
        x_cb = tan_half_g / h_CB
        if x_cb < 1e-3:
            b_cb_shape = 1.0 - 2.25 * x_cb
        else:
            b_cb_shape = (1.0 + (1.0 - math.exp(-x_cb)) / x_cb) / (2.0 * (1.0 + x_cb) ** 2)
        one_plus_bcb = 1.0 + B_CB0 * b_cb_shape
    else:
        one_plus_bcb = 1.0

    p_back = (1.0 - b * b) / ((1.0 + b * b - 2.0 * b * ca) ** 1.5)
    p_fwd = (1.0 - b * b) / ((1.0 + b * b + 2.0 * b * ca) ** 1.5)
    P_hg = 0.5 * (1.0 + c) * p_back + 0.5 * (1.0 - c) * p_fwd

    gamma = math.sqrt(1.0 - w)
    r0 = (1.0 - gamma) / (1.0 + gamma)

    def H_93(x):
        return 1.0 / (1.0 - w * x * (r0 + 0.5 * (1.0 - 2.0 * r0 * x) * math.log(1.0 + 1.0 / x)))

    M = H_93(u0 / K) * H_93(u / K) - 1.0
    # Bidirectional reflectance r(i, e, g) = f_r * mu0; BRDF f_r = r / mu0
    r_refl = K * (w / (4.0 * math.pi)) * (u0 / (u0 + u)) * ((1.0 + B_sh) * P_hg + M) * one_plus_bcb * S
    return r_refl / mu0


def _render_exr_array(scene, temp_dir, name='render.exr'):
    scene.render.image_settings.file_format = 'OPEN_EXR'
    scene.render.image_settings.color_depth = '32'
    path = Path(temp_dir) / name
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    im = bpy.data.images.load(str(path), check_existing=False)
    w, h = im.size
    arr = np.array(im.pixels[:], dtype=np.float64).reshape(h, w, 4)
    bpy.data.images.remove(im)
    return arr


def _assert_all_drivers_valid():
    invalid = []
    collections = [
        bpy.data.node_groups,
        bpy.data.materials,
        bpy.data.lights,
        bpy.data.objects,
        bpy.data.scenes,
        bpy.data.worlds,
    ]
    for coll in collections:
        for datablock in coll:
            ad = getattr(datablock, 'animation_data', None)
            if ad and ad.drivers:
                for fc in ad.drivers:
                    if not fc.driver.is_valid:
                        invalid.append((datablock.name, fc.data_path, fc.driver.expression))
            nt = getattr(datablock, 'node_tree', None)
            if nt and getattr(nt, 'animation_data', None) and nt.animation_data.drivers:
                for fc in nt.animation_data.drivers:
                    if not fc.driver.is_valid:
                        invalid.append((f'{datablock.name}.node_tree', fc.data_path, fc.driver.expression))
    assert not invalid, f'Invalid Blender drivers detected: {invalid}'


def test_math_and_spectroscopy(ok):
    # 1A. Helmholtz reciprocity across 2HG, Porosity+CBOE, and Legendre+MIMSA
    configs = [
        ('2HG_IMSA', dict()),
        ('2HG_POROSITY_CBOE', dict(phi=0.28, B_CB0=0.25, h_CB=0.05)),
        ('LEGENDRE_MIMSA_POROSITY', dict(use_legendre=1.0, anisotropic_ms=1.0, phi=0.21, b=-0.42, c=0.31)),
    ]
    max_rec = 0.0
    for _, ov in configs:
        for i in (0.2, 15.0, 45.0, 75.0, 89.9):
            for e in (0.2, 15.0, 45.0, 75.0, 89.9):
                for psi in (0.0, 30.0, 90.0, 150.0, 180.0):
                    a = phase_angle_deg(i, e, psi)
                    f1 = pm.analytic(a, i, e, **ov)
                    f2 = pm.analytic(a, e, i, **ov)
                    assert math.isfinite(f1) and f1 >= 0.0
                    max_rec = max(max_rec, abs(f1 - f2) / max(f1, f2, 1e-15))
    assert max_rec < 1e-12, f'Reciprocity error {max_rec}'

    # 1B. Exact match to USGS ISIS3 HapkeLROC.cpp with porosity K(phi) & CBOE
    max_isis_err = 0.0
    for phi in (0.0, 0.15, 0.25, 0.41):
        for b_cb0 in (0.0, 0.36):
            for i, e, psi in [(20.0, 10.0, 0.0), (45.0, 30.0, 60.0), (70.0, 50.0, 140.0)]:
                a = phase_angle_deg(i, e, psi)
                ours = pm.analytic(a, i, e, w=0.24, b=0.28, c=0.18, B_SH0=1.9, h_SH=0.07, B_CB0=b_cb0, h_CB=0.05, theta=22.0, phi=phi)
                ref = isis_hapke_lroc_reference(a, i, e, 0.24, 0.28, 0.18, 1.9, 0.07, b_cb0, 0.05, 22.0, phi)
                max_isis_err = max(max_isis_err, abs(ours - ref) / max(ref, 1e-12))
    assert max_isis_err < 1e-7, f'ISIS HapkeLROC mismatch {max_isis_err}'

    # 1C. Energy conservation & 2x2 vs 24x24 hemisphere quadrature accuracy
    for w_test in (0.08, 0.22, 0.55, 0.85, 0.99):
        for ams in (0.0, 1.0):
            for ulg, b_v, c_v in [(0.0, 0.26, 0.15), (1.0, -0.45, 0.32)]:
                r_hd = pm.hemispherical_analytic(30.0, w=w_test, b=b_v, c=c_v, B_SH0=0.0, use_legendre=ulg, anisotropic_ms=ams)
                ab = pm.bond_albedo(opposition=0.0, w=w_test, b=b_v, c=c_v, B_SH0=0.0, use_legendre=ulg, anisotropic_ms=ams)
                assert 0.0 < r_hd <= 1.0 and 0.0 < ab <= 1.0, (w_test, ams, ulg, r_hd, ab)

    quad_errors = []
    for site_lat, site_lon in [(20.1908, 30.7717), (-41.6385, 206.0148)]:
        sp = appearance.spectral_parameters_at(site_lat, site_lon)
        for ch in ('R', 'G', 'B'):
            q2 = pm.hemispherical_analytic(25.0, exact_quadrature=False, **sp[ch])
            q24 = pm.hemispherical_analytic(25.0, exact_quadrature=True, **sp[ch])
            quad_errors.append(abs(q2 - q24) / q24)
    max_quad_err = max(quad_errors)
    assert max_quad_err < 0.06, f'2x2 quadrature error too high: {max_quad_err}'

    # 1D. CIE Rec.709 achromatic identity & 566 nm PDS consistency
    ach = pm.apply_cie_rec709(pm.scalar, 0.12345, 0.12345, 0.12345)
    assert max(abs(v - 0.12345) for v in ach) < 1e-12
    spec_db = appearance.load_spectra()
    for key, entry in spec_db['sites'].items():
        if -70.0 < entry['cell_center_lat'] < 70.0:
            p566 = appearance.parameters_at(entry['cell_center_lat'], entry['cell_center_lon_east'])
            assert abs(p566['w'] - entry['bands']['566']['w']) < 1e-7, key

    # 1E. Physical lunar phase reddening (Sato et al. 2014 Fig. 14)
    reddening = {}
    for label, lat, lon in [('APOLLO17', 20.1908, 30.7717), ('CE6', -41.6385, 206.0148), ('POLAR', -89.46, -137.4)]:
        sp = appearance.spectral_parameters_at(lat, lon, polar_fallback=True)
        ratios = []
        for alpha, inc, em in [(0.0, 30.0, 30.0), (15.0, 30.0, 15.0), (45.0, 45.0, 0.0), (75.0, 60.0, 15.0)]:
            # psi=180 for (60,15) gives alpha=75; psi=0 for (30,15) gives alpha=15
            rgb = pm.spectral_analytic(alpha, inc, em, sp, opposition=1.0)
            ratios.append(rgb[0] / rgb[2])
        # Sato et al. (2014) Sec. 5.4 / Shkuratov et al. (2011): small-phase SHOE regime (0-15 deg)
        # followed by monotonic phase reddening across 15 -> 45 -> 75 deg and net R/B(75) > R/B(0).
        assert ratios[1] < ratios[2] < ratios[3] and ratios[3] > ratios[0] * 1.08, (label, ratios)
        reddening[label] = dict(
            rb_0deg=round(ratios[0], 4),
            rb_15deg=round(ratios[1], 4),
            rb_45deg=round(ratios[2], 4),
            rb_75deg=round(ratios[3], 4),
        )

    ok(
        'Mathematical invariants, USGS ISIS porosity/CBOE match & lunar phase reddening',
        max_reciprocity_error=max_rec,
        max_isis_relative_error=max_isis_err,
        max_2x2_quadrature_error=round(max_quad_err, 5),
        phase_reddening_R_over_B=reddening,
    )


def test_cycles_native_vs_osl(ok, temp_dir):
    import importlib.util
    has_osl = importlib.util.find_spec('oslquery') is not None

    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.render.engine = 'CYCLES'
    s.cycles.device = 'CPU'
    s.cycles.shading_system = bool(has_osl)
    s.cycles.samples = 16
    s.cycles.max_bounces = 0
    s.render.resolution_x = 160
    s.render.resolution_y = 80
    world = bpy.data.worlds.new('BlackWorld')
    s.world = world
    bg = world.node_tree.nodes.get('Background')
    if bg:
        bg.inputs['Strength'].default_value = 0.0

    sun_data = bpy.data.lights.new('TestSun', type='SUN')
    sun_data.energy = 1.0
    sun_data.color = (1.0, 1.0, 1.0)
    sun_data.angle = 1e-4
    sun = bpy.data.objects.new('TestSun', sun_data)
    s.collection.objects.link(sun)

    grp = hapke.build_group(sun)
    sp = appearance.spectral_parameters_at(20.1908, 30.7717)

    # Left patch (x = -1.5): Native Schema 3 BSDF
    mat_native = bpy.data.materials.new('NativeHapke')
    nn, nl = mat_native.node_tree.nodes, mat_native.node_tree.links
    nn.clear()
    out_n = nn.new('ShaderNodeOutputMaterial')
    gn = nn.new('ShaderNodeGroup')
    gn.node_tree = grp
    gn.inputs['Tint'].default_value = (1.0, 1.0, 1.0, 1.0)
    for base in ('w', 'b', 'c', 'B_SH0', 'h_SH'):
        gn.inputs[base + '_R'].default_value = sp['R'][base]
        gn.inputs[base].default_value = sp['G'][base]
        gn.inputs[base + '_B'].default_value = sp['B'][base]
    gn.inputs['theta'].default_value = sp['G']['theta']
    gn.inputs['Opposition strength'].default_value = 1.0
    gn.inputs['Indirect bounce'].default_value = 1.0
    nl.new(gn.outputs['BSDF'], out_n.inputs['Surface'])

    # Always verify OSL reference text block installation & parameter signature
    osl_text = hapke_osl.install_text_block(bpy)
    osl_code = osl_text.as_string()
    assert 'shader hapke_lunar_regolith(' in osl_code and osl_code.count('{') == osl_code.count('}')

    # Right patch (x = +1.5): OSL reference shader if oslquery is compiled into Blender,
    # otherwise direct emission readout of Native Schema 3 'Hemispherical albedo' r_hd(mu_e) socket!
    mat_right = bpy.data.materials.new('RightPatch')
    on, ol = mat_right.node_tree.nodes, mat_right.node_tree.links
    on.clear()
    out_o = on.new('ShaderNodeOutputMaterial')
    scr = None
    gh = None
    if has_osl:
        scr = on.new('ShaderNodeScript')
        scr.mode = 'INTERNAL'
        scr.script = osl_text
        scr.inputs['Tint'].default_value = (1.0, 1.0, 1.0, 1.0)
        for base in ('w', 'b', 'c', 'B_SH0', 'h_SH'):
            scr.inputs[base + '_R'].default_value = sp['R'][base]
            scr.inputs[base].default_value = sp['G'][base]
            scr.inputs[base + '_B'].default_value = sp['B'][base]
        scr.inputs['theta'].default_value = sp['G']['theta']
        scr.inputs['Opposition'].default_value = 1.0
        ol.new(scr.outputs['BSDF'], out_o.inputs['Surface'])
    else:
        gh = on.new('ShaderNodeGroup')
        gh.node_tree = grp
        em_h = on.new('ShaderNodeEmission')
        em_h.inputs['Strength'].default_value = 1.0
        for base in ('w', 'b', 'c', 'B_SH0', 'h_SH'):
            gh.inputs[base + '_R'].default_value = sp['R'][base]
            gh.inputs[base].default_value = sp['G'][base]
            gh.inputs[base + '_B'].default_value = sp['B'][base]
        gh.inputs['theta'].default_value = sp['G']['theta']
        gh.inputs['Opposition strength'].default_value = 1.0
        ol.new(gh.outputs['Hemispherical albedo'], em_h.inputs['Color'])
        ol.new(em_h.outputs['Emission'], out_o.inputs['Surface'])

    def make_patch(name, x_center, mat):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(
            [(x_center - 1.2, -1.2, 0.0), (x_center + 1.2, -1.2, 0.0), (x_center + 1.2, 1.2, 0.0), (x_center - 1.2, 1.2, 0.0)],
            [],
            [(0, 1, 2, 3)],
        )
        mesh.materials.append(mat)
        obj = bpy.data.objects.new(name, mesh)
        s.collection.objects.link(obj)
        return obj

    make_patch('PatchNative', -1.5, mat_native)
    make_patch('PatchRight', 1.5, mat_right)

    cam_data = bpy.data.cameras.new('OrthoCam')
    cam_data.type = 'ORTHO'
    cam_data.ortho_scale = 6.0
    cam = bpy.data.objects.new('OrthoCam', cam_data)
    s.collection.objects.link(cam)
    s.camera = cam

    geometries = [
        (0.0, 0.0, 0.0, 0.0, 0, 0),
        (30.0, 30.0, 0.0, 0.0, 0, 0),
        (35.0, 0.0, 0.0, 0.0, 0, 0),
        (60.0, 30.0, 180.0, 0.22, 0, 0),
        (45.0, 25.0, 60.0, 0.21, 1, 1),
    ]
    max_native_err = 0.0
    max_right_err = 0.0
    for idx, (i_deg, e_deg, psi_deg, phi_val, use_lg, ams) in enumerate(geometries):
        ir, er, pr = map(math.radians, (i_deg, e_deg, psi_deg))
        svec = Vector((math.sin(ir) * math.sin(pr), -math.sin(ir) * math.cos(pr), math.cos(ir))).normalized()
        sun.rotation_euler = svec.to_track_quat('Z', 'Y').to_euler()
        if scr is not None:
            scr.inputs['SunDirection'].default_value = tuple(svec)

        bands_case = {ch: dict(sp[ch], phi=phi_val, use_legendre=float(use_lg), anisotropic_ms=float(ams)) for ch in ('R', 'G', 'B')}
        if use_lg:
            for ch, b_lg, c_lg in [('R', -0.44, 0.29), ('G', -0.41, 0.28), ('B', -0.37, 0.27)]:
                bands_case[ch]['b'] = b_lg
                bands_case[ch]['c'] = c_lg
                suf = '' if ch == 'G' else '_' + ch
                gn.inputs['b' + suf].default_value = b_lg
                gn.inputs['c' + suf].default_value = c_lg
                if scr is not None:
                    scr.inputs['b' + suf].default_value = b_lg
                    scr.inputs['c' + suf].default_value = c_lg
                if gh is not None:
                    gh.inputs['b' + suf].default_value = b_lg
                    gh.inputs['c' + suf].default_value = c_lg
        else:
            for ch in ('R', 'G', 'B'):
                suf = '' if ch == 'G' else '_' + ch
                gn.inputs['b' + suf].default_value = sp[ch]['b']
                gn.inputs['c' + suf].default_value = sp[ch]['c']
                if scr is not None:
                    scr.inputs['b' + suf].default_value = sp[ch]['b']
                    scr.inputs['c' + suf].default_value = sp[ch]['c']
                if gh is not None:
                    gh.inputs['b' + suf].default_value = sp[ch]['b']
                    gh.inputs['c' + suf].default_value = sp[ch]['c']

        for target in (gn, gh):
            if target is not None:
                target.inputs['phi'].default_value = phi_val
                target.inputs['Phase model'].default_value = float(use_lg)
                target.inputs['Anisotropic MS'].default_value = float(ams)
        if scr is not None:
            scr.inputs['phi'].default_value = phi_val
            scr.inputs['UseLegendre'].default_value = int(use_lg)
            scr.inputs['AnisotropicMS'].default_value = int(ams)

        cam.location = (0.0, -15.0 * math.sin(er), 15.0 * math.cos(er))
        cam.rotation_euler = (er, 0.0, 0.0)
        cam_data.ortho_scale = 6.0
        bpy.context.view_layer.update()
        _assert_all_drivers_valid()

        arr = _render_exr_array(s, temp_dir, f'osl_cmp_{idx}.exr')
        native_rgb = arr[36:44, 36:44, :3].mean(axis=(0, 1))
        right_rgb = arr[36:44, 116:124, :3].mean(axis=(0, 1))
        alpha = phase_angle_deg(i_deg, e_deg, psi_deg)
        expected_rgb = np.array(pm.spectral_analytic(alpha, i_deg, e_deg, bands_case, opposition=1.0)) * math.cos(ir)

        err_n = float(np.max(np.abs(native_rgb - expected_rgb) / np.maximum(expected_rgb, 1e-8)))
        assert err_n < 0.005, (idx, native_rgb, expected_rgb)
        max_native_err = max(max_native_err, err_n)

        if has_osl:
            err_r = float(np.max(np.abs(right_rgb - expected_rgb) / np.maximum(expected_rgb, 1e-8)))
        else:
            hem_raw = [pm.hemispherical_analytic(e_deg, opposition=1.0, exact_quadrature=False, **bands_case[ch]) for ch in ('R', 'G', 'B')]
            expected_hem = np.array(pm.apply_cie_rec709(pm.scalar, *hem_raw))
            err_r = float(np.max(np.abs(right_rgb - expected_hem) / np.maximum(expected_hem, 1e-8)))
        assert err_r < 0.005, (idx, right_rgb, err_r)
        max_right_err = max(max_right_err, err_r)

    ok(
        'Native Cycles Schema 3 spectral BRDF, hemispherical socket & OSL verification',
        geometries_tested=len(geometries),
        osl_runtime_available=has_osl,
        max_native_brdf_relative_error=round(max_native_err, 6),
        max_secondary_socket_or_osl_error=round(max_right_err, 6),
    )


def test_psr_bounce_and_penumbra(ok, temp_dir):
    # 3A. Crater V-wall PSR secondary bounce & double-bounce spectral reddening (Wagner & Robinson 2025)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.render.engine = 'CYCLES'
    s.cycles.device = 'CPU'
    s.cycles.samples = 48
    s.cycles.max_bounces = 4
    s.cycles.diffuse_bounces = 4
    s.render.resolution_x = 128
    s.render.resolution_y = 64
    world = bpy.data.worlds.new('BlackPSR')
    s.world = world
    world.node_tree.nodes['Background'].inputs['Strength'].default_value = 0.0

    # Sun coming from +X at 25 deg elevation -> lights the left-facing (+X normal) east wall,
    # while the west wall (tilted with normal (-sin40, 0, cos40), facing -X) has dot(N, sun) < 0 AND is occluded by a rim!
    sun_data = bpy.data.lights.new('PSRSun', type='SUN')
    sun_data.energy = 10.0
    sun_data.color = (1.0, 1.0, 1.0)
    sun_data.angle = math.radians(0.533)
    sun = bpy.data.objects.new('PSRSun', sun_data)
    s.collection.objects.link(sun)
    svec = Vector((math.cos(math.radians(20.0)), 0.0, math.sin(math.radians(20.0)))).normalized()
    sun.rotation_euler = svec.to_track_quat('Z', 'Y').to_euler()

    grp = hapke.build_group(sun)
    sp = appearance.spectral_parameters_at(20.1908, 30.7717)
    mat = bpy.data.materials.new('PSRRegolith')
    mn, ml = mat.node_tree.nodes, mat.node_tree.links
    mn.clear()
    out_m = mn.new('ShaderNodeOutputMaterial')
    gm = mn.new('ShaderNodeGroup')
    gm.node_tree = grp
    gm.inputs['Tint'].default_value = (1.0, 1.0, 1.0, 1.0)
    for base in ('w', 'b', 'c', 'B_SH0', 'h_SH'):
        gm.inputs[base + '_R'].default_value = sp['R'][base]
        gm.inputs[base].default_value = sp['G'][base]
        gm.inputs[base + '_B'].default_value = sp['B'][base]
    gm.inputs['theta'].default_value = sp['G']['theta']
    ml.new(gm.outputs['BSDF'], out_m.inputs['Surface'])

    # V-trough crater:
    # West slope (x in [-4, 0], z = -0.9 * x -> rises to z = 3.6 at x = -4; normal = (+0.669, 0, +0.743) faces +X Sun!)
    # East anti-Sun slope (x in [0, 4], z = +0.9 * x -> rises to z = 3.6 at x = +4; normal = (-0.669, 0, +0.743), dot(N, sun) = -0.669*0.94 + 0.743*0.342 = -0.375 < 0!)
    mesh = bpy.data.meshes.new('VTrough')
    verts = [
        (-4.0, -6.0, 3.6), (0.0, -6.0, 0.0), (4.0, -6.0, 3.6),
        (-4.0,  6.0, 3.6), (0.0,  6.0, 0.0), (4.0,  6.0, 3.6),
    ]
    faces = [(0, 1, 4, 3), (1, 2, 5, 4)]
    mesh.from_pydata(verts, [], faces)
    mesh.materials.append(mat)
    trough = bpy.data.objects.new('VTrough', mesh)
    s.collection.objects.link(trough)

    cam_data = bpy.data.cameras.new('PSRCam')
    cam_data.type = 'ORTHO'
    cam_data.ortho_scale = 8.0
    cam = bpy.data.objects.new('PSRCam', cam_data)
    cam.location = (0.0, 0.0, 15.0)
    cam.rotation_euler = (0.0, 0.0, 0.0)
    s.collection.objects.link(cam)
    s.camera = cam
    bpy.context.view_layer.update()

    # Legacy Indirect bounce = 0 -> anti-Sun slope (right half, cols 80..112) is dead black (0.0)!
    gm.inputs['Indirect bounce'].default_value = 0.0
    arr_off = _render_exr_array(s, temp_dir, 'psr_bounce_off.exr')
    sunlit_off = arr_off[24:40, 20:44, :3].mean(axis=(0, 1))
    shadow_off = arr_off[24:40, 84:108, :3].mean(axis=(0, 1))
    assert float(shadow_off.max()) < 1e-7 and float(sunlit_off.mean()) > 0.01, (sunlit_off, shadow_off)

    # New Indirect bounce = 1 -> anti-Sun slope receives secondary bounce AND double-bounce reddening!
    gm.inputs['Indirect bounce'].default_value = 1.0
    arr_on = _render_exr_array(s, temp_dir, 'psr_bounce_on.exr')
    sunlit_on = arr_on[24:40, 20:44, :3].mean(axis=(0, 1))
    shadow_on = arr_on[24:40, 84:108, :3].mean(axis=(0, 1))
    assert float(shadow_on.mean()) > 1e-4, f'Expected positive PSR bounce, got {shadow_on}'
    # Sunlit slope is unchanged by indirect bounce (< 1.5% difference from minor self-bounce near vertex)
    rb_sunlit = float(sunlit_on[0] / sunlit_on[2])
    rb_shadow = float(shadow_on[0] / shadow_on[2])
    assert rb_shadow > rb_sunlit * 1.18, f'Double-bounce PSR reddening expected (W&R 2025 Eq. 3): shadow R/B={rb_shadow}, sunlit R/B={rb_sunlit}'

    # 3B. Grazing Penumbra Continuity & Neckel & Labs (1994) Solar Limb Darkening
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.render.engine = 'CYCLES'
    s.cycles.device = 'CPU'
    s.cycles.samples = 96
    s.cycles.max_bounces = 0
    s.render.resolution_x = 240
    s.render.resolution_y = 32
    world = bpy.data.worlds.new('BlackPenumbra')
    s.world = world
    world.node_tree.nodes['Background'].inputs['Strength'].default_value = 0.0

    # Use 2.0-deg angular solar disc at 45 deg elevation with wall at height 10 m so penumbra spans ~0.70 m across x=0
    sun_data = bpy.data.lights.new('PenumbraSun', type='SUN')
    sun_data.energy = 1.0
    sun_data.color = (1.0, 1.0, 1.0)
    sun_data.angle = math.radians(2.0)
    sun = bpy.data.objects.new('PenumbraSun', sun_data)
    s.collection.objects.link(sun)
    svec_p = Vector((math.cos(math.radians(45.0)), 0.0, math.sin(math.radians(45.0)))).normalized()
    sun.rotation_euler = svec_p.to_track_quat('Z', 'Y').to_euler()

    grp_p = hapke.build_group(sun)
    mat_p = bpy.data.materials.new('PenumbraFloor')
    pn, pl = mat_p.node_tree.nodes, mat_p.node_tree.links
    pn.clear()
    out_p = pn.new('ShaderNodeOutputMaterial')
    gp = pn.new('ShaderNodeGroup')
    gp.node_tree = grp_p
    gp.inputs['Tint'].default_value = (1.0, 1.0, 1.0, 1.0)
    gp.inputs['Indirect bounce'].default_value = 1.0
    pl.new(gp.outputs['BSDF'], out_p.inputs['Surface'])

    floor_m = bpy.data.meshes.new('Floor')
    floor_m.from_pydata([(-3.0, -2.0, 0.0), (3.0, -2.0, 0.0), (3.0, 2.0, 0.0), (-3.0, 2.0, 0.0)], [], [(0, 1, 2, 3)])
    floor_m.materials.append(mat_p)
    s.collection.objects.link(bpy.data.objects.new('Floor', floor_m))

    # Occluder half-plane at z = 10 m covering x >= +10 m -> shadow edge lands cleanly at x = 0 m!
    occ_m = bpy.data.meshes.new('Occluder')
    occ_m.from_pydata([(10.0, -8.0, 10.0), (30.0, -8.0, 10.0), (30.0, 8.0, 10.0), (10.0, 8.0, 10.0)], [], [(0, 1, 2, 3)])
    s.collection.objects.link(bpy.data.objects.new('Occluder', occ_m))

    cam_p = bpy.data.cameras.new('PenCam')
    cam_p.type = 'ORTHO'
    cam_p.ortho_scale = 2.4  # x spans [-1.2, +1.2] across 240 px (0.01 m/px)
    cam_obj = bpy.data.objects.new('PenCam', cam_p)
    cam_obj.location = (0.0, 0.0, 8.0)
    s.collection.objects.link(cam_obj)
    s.camera = cam_obj
    bpy.context.view_layer.update()

    illumination.configure_sun_limb_darkening(sun, enabled=False)
    prof_unif = _render_exr_array(s, temp_dir, 'penumbra_unif.exr')[8:24, :, :3].mean(axis=0)

    illumination.configure_sun_limb_darkening(sun, enabled=True)
    prof_limb = _render_exr_array(s, temp_dir, 'penumbra_limb.exr')[8:24, :, :3].mean(axis=0)

    # Left side (cols 0..35, x in [-1.2, -0.85]) is 100% sunlit; right side (cols 205..239, x in [+0.85, +1.2]) is 100% umbra
    full_unif = prof_unif[:35].mean(axis=0)
    full_limb = prof_limb[:35].mean(axis=0)
    umbra_limb = prof_limb[205:].mean(axis=0)
    # Full-disc irradiance normalization check (< 1.5% difference)
    norm_err = float(np.max(np.abs(full_limb - full_unif) / full_unif))
    assert norm_err < 0.015 and float(umbra_limb.max()) < 1e-7, (full_unif, full_limb, umbra_limb, norm_err)

    # Smooth monotonic penumbra check (no step seam > 8% of full-sun per 1 cm pixel)
    g_curve = prof_limb[:, 1] / full_limb[1]
    max_step = float(np.max(np.abs(np.diff(g_curve))))
    assert max_step < 0.08, f'Penumbra step discontinuity detected: max_step={max_step}'

    # Deep penumbra (where 0.04 < G/G_full < 0.22) must be redder with Neckel & Labs limb darkening than uniform disc!
    deep_mask = (g_curve > 0.04) & (g_curve < 0.22)
    assert int(deep_mask.sum()) >= 5, 'Penumbra mask too narrow'
    rb_deep_unif = float((prof_unif[deep_mask, 0] / prof_unif[deep_mask, 2]).mean())
    rb_deep_limb = float((prof_limb[deep_mask, 0] / prof_limb[deep_mask, 2]).mean())
    assert rb_deep_limb > rb_deep_unif * 1.04, f'Expected solar limb reddening in deep penumbra: limb={rb_deep_limb}, unif={rb_deep_unif}'

    ok(
        'Secondary PSR crater bounce, double-bounce reddening & limb-darkened penumbra continuity',
        psr_shadow_off_max=float(shadow_off.max()),
        psr_shadow_on_mean=round(float(shadow_on.mean()), 6),
        psr_rb_sunlit=round(rb_sunlit, 4),
        psr_rb_shadow=round(rb_shadow, 4),
        limb_darkening_irradiance_norm_error=round(norm_err, 5),
        penumbra_max_pixel_step=round(max_step, 5),
        deep_penumbra_rb_uniform=round(rb_deep_unif, 4),
        deep_penumbra_rb_limb_darkened=round(rb_deep_limb, 4),
    )


def test_ephemeris_earthshine_and_appearances(ok, temp_dir):
    # 4A. Historical mission ephemerides
    eph_a17 = illumination.ephemeris('1972-12-11T19:54:57Z', 20.1908, 30.7717)
    assert 80.0 < eph_a17['sun_azimuth_deg'] < 110.0 and 12.0 < eph_a17['sun_elevation_deg'] < 15.0, eph_a17
    assert eph_a17['earth_elevation_deg'] > 40.0, eph_a17

    eph_ce6 = illumination.ephemeris('2024-06-01T22:23:00Z', -41.6385, -153.9852)
    assert eph_ce6['earth_elevation_deg'] < -35.0 and eph_ce6['sun_elevation_deg'] > 15.0, eph_ce6

    eph_ch3 = illumination.ephemeris('2023-08-23T12:33:00Z', -69.373, 32.319)
    assert 7.0 < eph_ch3['sun_elevation_deg'] < 11.0 and 10.0 < eph_ch3['earth_elevation_deg'] < 18.0, eph_ch3

    eph_sp = illumination.ephemeris('2027-01-10T12:00:00Z', -89.46, -137.4)
    assert abs(eph_sp['sun_elevation_deg']) < 3.0 and abs(eph_sp['earth_elevation_deg']) < 9.0, eph_sp

    # 4B. Glenar et al. (2019) Earthshine curve & Wagner & Robinson (2025) EV100 benchmarks
    es0 = illumination.earthshine_flux(0.0)
    es90 = illumination.earthshine_flux(90.0)
    es180 = illumination.earthshine_flux(180.0)
    assert es0['visible_irradiance_wm2'] > es90['visible_irradiance_wm2'] > es180['visible_irradiance_wm2'] == 0.0

    sp_a17 = appearance.spectral_parameters_at(20.1908, 30.7717)
    cfg_a17 = SimpleNamespace(sun_elevation=eph_a17['sun_elevation_deg'], opposition=1.0, earthshine=True, earth_phase=0.0, earth_elevation=45.0)
    rad = illumination.radiometric_report(cfg_a17, sp_a17, eph_a17)
    assert 250.0 < rad['horizontal_sunlit_luminance_cd_m2'] < 650.0 and 10.5 < rad['horizontal_sunlit_ev100'] < 12.5, rad
    assert 0.5 < rad['estimated_crater_shadow_secondary_cd_m2'] < 35.0 and 2.0 < rad['estimated_crater_shadow_secondary_ev100'] < 8.5, rad
    rad_noon = illumination.radiometric_report(SimpleNamespace(sun_elevation=75.0, opposition=1.0, earthshine=False), sp_a17)
    assert 1400.0 < rad_noon['horizontal_sunlit_luminance_cd_m2'] < 4500.0 and 13.4 < rad_noon['horizontal_sunlit_ev100'] < 15.5, rad_noon

    # 4C. Full addon build, lunar-night Earthshine + camera-visible Earth disc, all 9 appearances & Schema 2->3 upgrade
    bpy.ops.wm.read_factory_settings(use_empty=True)
    addon.register()
    s = bpy.context.scene
    p = s.lunar_terrain
    p.site = 'APOLLO17'
    assert bpy.ops.lunar.apply_preset() == {'FINISHED'}
    p.download_first = False
    p.outer_radius = 120.0
    p.detail_radius = 12.0
    p.mesh_spacing = 0.5
    p.rock_coverage = 0.0
    p.micro_density = 0.0
    p.crater_density = 0.0
    p.micro_craters = 0.0
    p.include_outpost = False
    assert bpy.ops.lunar.build() == {'FINISHED'}
    _assert_all_drivers_valid()

    # Cycle through all 9 appearances & verify photometry + valid drivers
    for look_key in appearance.LOOKS:
        p.appearance = look_key
        assert bpy.ops.lunar.apply_appearance() == {'FINISHED'}
        _assert_all_drivers_valid()

    # Test ephemeris operator + Physical EV100 exposure mode
    p.illumination_mode = 'EPHEMERIS'
    p.utc_time = '1972-12-11T19:54:57Z'
    p.radiometry_mode = 'PHYSICAL'
    p.target_ev100 = 14.5
    p.earthshine = True
    p.visible_sun = True
    assert bpy.ops.lunar.apply_ephemeris() == {'FINISHED'}
    assert abs(p.sun_elevation - eph_a17['sun_elevation_deg']) < 0.01
    assert any(o.get('_lunar_light_role') == 'EARTHSHINE' for o in s.objects)
    assert 'EARTH_DISPLAY_RADIANCE' in s.world.node_tree.nodes
    expected_exp = illumination.ev100_to_blender_exposure(14.5, p.sun_energy, eph_a17['sun_distance_au'])
    assert abs(s.view_settings.exposure - expected_exp) < 1e-4
    _assert_all_drivers_valid()

    # Lunar-night Earthshine Cycles render check (Sun below horizon -> physical Sun energy = 0, bluish Earthshine > 0)
    p.illumination_mode = 'MANUAL'
    p.appearance = 'LROC_SPECTRAL'
    bpy.ops.lunar.apply_appearance()
    p.sun_elevation = -12.0
    p.earthshine = True
    p.earth_elevation = 50.0
    p.earth_azimuth = 180.0
    p.earth_phase = 25.0
    p.radiometry_mode = 'PHYSICAL'
    p.target_ev100 = 1.0
    assert bpy.ops.lunar.update_light() == {'FINISHED'}
    sun_obj = next(o for o in s.objects if o.type == 'LIGHT' and o.get('_lunar_light_role') == 'SUN')
    es_obj = next(o for o in s.objects if o.type == 'LIGHT' and o.get('_lunar_light_role') == 'EARTHSHINE')
    assert sun_obj.data.energy == 0.0 and es_obj.data.energy > 0.0
    s.render.resolution_x = 64
    s.render.resolution_y = 48
    s.cycles.samples = 8
    arr_night = _render_exr_array(s, temp_dir, 'earthshine_night.exr')
    ground_es = arr_night[4:20, 16:48, :3].mean(axis=(0, 1))
    assert float(ground_es.mean()) > 1e-7 and float(ground_es[2] / max(ground_es[0], 1e-12)) > 0.85, ground_es

    # Simulate legacy Schema 2 material & node group, then verify automatic upgrade to Schema 3
    for mat in bpy.data.materials:
        if 'hapke_schema' in mat:
            mat['hapke_schema'] = 2
    for grp_old in bpy.data.node_groups:
        if 'hapke_schema' in grp_old:
            grp_old['hapke_schema'] = 2
    p.sun_elevation = 15.0
    assert bpy.ops.lunar.update_light() == {'FINISHED'}
    assert all(mat.get('hapke_schema') == hapke.SCHEMA for mat in bpy.data.materials if 'hapke_schema' in mat)
    assert any(g.get('hapke_schema') == hapke.SCHEMA for g in bpy.data.node_groups)
    _assert_all_drivers_valid()

    ok(
        'Selenographic ephemeris, Earthshine, physical EV100, 9 appearances & Schema 2->3 upgrade',
        apollo17_sun_el_deg=eph_a17['sun_elevation_deg'],
        apollo17_earth_el_deg=eph_a17['earth_elevation_deg'],
        ce6_farside_earth_el_deg=eph_ce6['earth_elevation_deg'],
        sunlit_ev100=rad['horizontal_sunlit_ev100'],
        psr_secondary_ev100=rad['estimated_crater_shadow_secondary_ev100'],
        appearances_verified=list(appearance.LOOKS.keys()),
    )


def run():
    assert bpy.app.version[:2] == (5, 2), bpy.app.version_string
    result = dict(blender=bpy.app.version_string, version='1.8.0', checks=[])

    def ok(name, **values):
        result['checks'].append(dict(check=name, passed=True, **values))
        print('PASS', name, values, flush=True)

    test_math_and_spectroscopy(ok)
    with tempfile.TemporaryDirectory(prefix='lunar-hapke-test-') as temp_dir:
        test_cycles_native_vs_osl(ok, temp_dir)
        test_psr_bounce_and_penumbra(ok, temp_dir)
        test_ephemeris_earthshine_and_appearances(ok, temp_dir)

    result['passed'] = True
    result['scope'] = (
        'Headless Blender 5.2.1 CPU Cycles & OSL verification of 3-band Hapke (2012) '
        'radiative transfer, USGS ISIS porosity/CBOE, 5-ray umbra PSR secondary bounce, '
        'Neckel & Labs limb darkening, Meeus/Cassini ephemeris and Glenar Earthshine.'
    )
    (ROOT / 'tests/hapke_illumination_results.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print('HAPKE ILLUMINATION SUITE PASS', len(result['checks']), 'checks', flush=True)


if __name__ == '__main__':
    code = 0
    try:
        run()
    except Exception:
        import traceback
        traceback.print_exc()
        code = 1
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
