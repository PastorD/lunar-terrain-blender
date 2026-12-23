"""Cycles node implementation of 3-band spectral Hapke (2012) lunar reflectance
with 5-ray solar-disc raycast umbra detection and hemispherical secondary bounce.

Direct sunlight (and 100% of the finite solar penumbra) is shaded by the exact
3-band (643/566/415 nm -> CIE 1931 Linear Rec.709) rough-surface Hapke BRDF,
capturing opposition surges (SHOE + CBOE), porosity K(phi), 2HG or 2-term
Legendre phase functions, anisotropic multiple scattering (MIMSA), and physical
lunar phase reddening.

In full umbra (cast shadows, anti-Sun slopes, PSR crater interiors, lunar night),
Blender 5.2's native ShaderNodeRaycast switches cleanly to the energy-conserving
3-band Hapke hemispherical-directional reflectance r_hd(mu_e; lambda) with
Oren-Nayar micro-roughness, enabling physically accurate double-bounce PSR
illumination, Earthshine and rover/outpost lights on both CPU and GPU.
"""
import bpy
import math

SCHEMA = 3
SURFACE_SCHEMA = 5
from .photometric_math import (
    DEFAULTS,
    HEMISPHERE_QUAD_2X2,
    porosity_factor,
    roughness_geometry,
    band_kernel,
    hemispherical_band_set,
    apply_cie_rec709,
    kernel,
    analytic,
    hemispherical_analytic,
    spectral_analytic,
)


def _make_math_builder(nodes, links, x0=-850, y0=750):
    index = 0

    def m(op, a, b=None, label=''):
        nonlocal index
        n = nodes.new('ShaderNodeMath')
        n.operation = op
        n.label = label or op
        n.location = (x0 + (index // 16) * 230, y0 - (index % 16) * 95)
        index += 1
        for i, v in enumerate([a, b]):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                links.new(v, n.inputs[i])
        return n.outputs[0]

    return m


def _build_roughness_subgroup():
    sg = bpy.data.node_groups.new('HAPKE • roughness geometry', 'ShaderNodeTree')
    for name in ('mu0', 'mu', 'ca', 'theta'):
        sg.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketFloat')
    out_names = ('valid', 'mu0', 'ca', 'u0', 'u', 'shadow', 'phase_tan')
    for name in out_names:
        sg.interface.new_socket(name=name, in_out='OUTPUT', socket_type='NodeSocketFloat')
    nodes, links = sg.nodes, sg.links
    inp = nodes.new('NodeGroupInput'); inp.location = (-1200, 200)
    out = nodes.new('NodeGroupOutput'); out.location = (1800, 200)
    m = _make_math_builder(nodes, links)
    io = inp.outputs
    geom = roughness_geometry(m, io['mu0'], io['mu'], io['ca'], io['theta'])
    for name in out_names:
        links.new(geom[name], out.inputs[name])
    sg['hapke_helper'] = True
    return sg


def _build_band_subgroup():
    sg = bpy.data.node_groups.new('HAPKE • band kernel', 'ShaderNodeTree')
    geom_keys = ('valid', 'mu0', 'ca', 'u0', 'u', 'shadow', 'phase_tan')
    param_keys = ('w', 'b', 'c', 'B_SH0', 'h_SH', 'B_CB0', 'h_CB', 'opposition', 'K', 'use_legendre', 'anisotropic_ms')
    for name in geom_keys + param_keys:
        sg.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketFloat')
    sg.interface.new_socket(name='pi_f', in_out='OUTPUT', socket_type='NodeSocketFloat')
    nodes, links = sg.nodes, sg.links
    inp = nodes.new('NodeGroupInput'); inp.location = (-1200, 200)
    out = nodes.new('NodeGroupOutput'); out.location = (2200, 200)
    m = _make_math_builder(nodes, links)
    io = inp.outputs
    gdict = {k: io[k] for k in geom_keys}
    pi_f = band_kernel(
        m, gdict, io['w'], io['b'], io['c'], io['B_SH0'], io['h_SH'],
        io['B_CB0'], io['h_CB'], opposition=io['opposition'],
        K=io['K'], use_legendre=io['use_legendre'], anisotropic_ms=io['anisotropic_ms'],
    )
    links.new(pi_f, out.inputs['pi_f'])
    sg['hapke_helper'] = True
    return sg


def _add_transform_drivers(node, target_obj, expressions):
    for j, expr in enumerate(expressions):
        dr = node.inputs[j].driver_add('default_value').driver
        dr.expression = expr
        for name, axis in [('rx', 'ROT_X'), ('ry', 'ROT_Y'), ('rz', 'ROT_Z')]:
            v = dr.variables.new()
            v.name = name
            v.type = 'TRANSFORMS'
            v.targets[0].id = target_obj
            v.targets[0].transform_type = axis
            v.targets[0].transform_space = 'WORLD_SPACE'


def build_group(sun):
    rough_sg = _build_roughness_subgroup()
    band_sg = _build_band_subgroup()
    g = bpy.data.node_groups.new('HAPKE • spectral solar & secondary reflectance', 'ShaderNodeTree')

    def socket(n, t, v=None, minv=None, maxv=None, desc=''):
        s = g.interface.new_socket(name=n, in_out='INPUT', socket_type=t)
        if v is not None:
            s.default_value = v
        if minv is not None:
            s.min_value = minv
        if maxv is not None:
            s.max_value = maxv
        s.description = desc

    socket('Normal', 'NodeSocketVector', (0, 0, 0), desc='Surface shading normal; defaults to Geometry.Normal when unconnected.')
    socket('Tint', 'NodeSocketColor', (0.94, 0.93, 0.92, 1.0))
    bounds = {
        'w': (0.001, 0.99), 'b': (-0.98, 0.95), 'c': (-1.0, 1.0),
        'B_SH0': (0.0, 5.0), 'h_SH': (0.0001, 1.0),
        'B_CB0': (0.0, 2.0), 'h_CB': (0.0001, 1.0), 'theta': (0.0, 45.0),
    }
    for name, v in DEFAULTS.items():
        socket(name, 'NodeSocketFloat', v, *bounds[name])
    socket('Opposition strength', 'NodeSocketFloat', 1.0, 0.0, 1.0, '0 disables both SHOE and CBOE; 1 enables them.')

    # Red (643 nm) and Blue (415 nm) spectral channels; default to 566 nm DEFAULTS so
    # standalone/diagnostic evaluation matches monochrome 566 nm analytic() identically.
    for suffix, label in [('_R', '643 nm Red'), ('_B', '415 nm Blue')]:
        for base in ('w', 'b', 'c', 'B_SH0', 'h_SH'):
            socket(base + suffix, 'NodeSocketFloat', DEFAULTS[base], *bounds[base], f'{label} channel {base}')

    socket('phi', 'NodeSocketFloat', 0.0, 0.0, 0.55, 'Top-layer filling factor for porosity K(phi); 0 fixes K=1 (LROC convention).')
    socket('Phase model', 'NodeSocketFloat', 0.0, 0.0, 1.0, '0 = Two-lobe Henyey-Greenstein; 1 = Two-term Legendre polynomial.')
    socket('Anisotropic MS', 'NodeSocketFloat', 0.0, 0.0, 1.0, '0 = IMSA; 1 = Hapke (2002) first-order anisotropic multiple scattering.')
    socket('Indirect bounce', 'NodeSocketFloat', 1.0, 0.0, 1.0, '1 = Enable raycast umbra hemispherical bounce for PSRs, Earthshine and spotlights.')

    g.interface.new_socket(name='BSDF', in_out='OUTPUT', socket_type='NodeSocketShader')
    g.interface.new_socket(name='Phase radians', in_out='OUTPUT', socket_type='NodeSocketFloat')
    g.interface.new_socket(name='Hemispherical albedo', in_out='OUTPUT', socket_type='NodeSocketColor')

    nodes, links = g.nodes, g.links
    inp = nodes.new('NodeGroupInput'); inp.location = (-1800, 350)
    out = nodes.new('NodeGroupOutput'); out.location = (2600, 300)
    geom = nodes.new('ShaderNodeNewGeometry'); geom.location = (-1800, -350)
    m = _make_math_builder(nodes, links, x0=-600, y0=750)

    vec_idx = 0

    def vecop(op, a=None, b=None, scale=None, label=''):
        nonlocal vec_idx
        n = nodes.new('ShaderNodeVectorMath')
        n.operation = op
        n.label = label or op
        n.location = (-1500 + (vec_idx // 10) * 220, -450 - (vec_idx % 10) * 140)
        vec_idx += 1
        if a is not None:
            if isinstance(a, tuple): n.inputs[0].default_value = a
            else: links.new(a, n.inputs[0])
        if b is not None:
            if isinstance(b, tuple): n.inputs[1].default_value = b
            else: links.new(b, n.inputs[1])
        if scale is not None:
            if isinstance(scale, (int, float)): n.inputs['Scale'].default_value = scale
            else: links.new(scale, n.inputs['Scale'])
        return n

    # Orthonormal Sun basis: local +Z (direction to Sun) and local +X (limb tangent 1)
    s = nodes.new('ShaderNodeCombineXYZ'); s.name = 'SUN_DIRECTION'
    s.label = 'Actual Sun rotation → surface-to-Sun vector'; s.location = (-1800, -700)
    _add_transform_drivers(s, sun, [
        'cos(rx)*sin(ry)*cos(rz)+sin(rx)*sin(rz)',
        'cos(rx)*sin(ry)*sin(rz)-sin(rx)*cos(rz)',
        'cos(rx)*cos(ry)',
    ])

    tx = nodes.new('ShaderNodeCombineXYZ'); tx.name = 'SUN_LIMB_X'
    tx.label = 'Orthonormal solar disc X tangent'; tx.location = (-1800, -940)
    _add_transform_drivers(tx, sun, [
        'cos(ry)*cos(rz)',
        'cos(ry)*sin(rz)',
        '-sin(ry)',
    ])
    ty = vecop('CROSS_PRODUCT', s.outputs[0], tx.outputs[0], label='Solar disc Y tangent')

    tan_half = nodes.new('ShaderNodeValue'); tan_half.name = 'SUN_TAN_HALF'; tan_half.location = (-1800, -1160)
    dr_ang = tan_half.outputs[0].driver_add('default_value').driver
    dr_ang.expression = '1.05*tan(min(max(angle,0)/2,0.35))'
    va = dr_ang.variables.new(); va.name = 'angle'; va.type = 'SINGLE_PROP'
    va.targets[0].id_type = 'LIGHT'; va.targets[0].id = sun.data; va.targets[0].data_path = 'angle'

    sun_energy = nodes.new('ShaderNodeValue'); sun_energy.name = 'SUN_ENERGY_VAL'; sun_energy.location = (-1800, -1300)
    dr_en = sun_energy.outputs[0].driver_add('default_value').driver
    dr_en.expression = 'energy'
    ve = dr_en.variables.new(); ve.name = 'energy'; ve.type = 'SINGLE_PROP'
    ve.targets[0].id_type = 'LIGHT'; ve.targets[0].id = sun.data; ve.targets[0].data_path = 'energy'

    io = inp.outputs
    n_len = vecop('LENGTH', io['Normal'], label='Custom normal length').outputs['Value']
    has_n = m('GREATER_THAN', n_len, 0.5, 'Has custom normal')
    n_shade = vecop(
        'ADD',
        vecop('SCALE', io['Normal'], scale=has_n).outputs['Vector'],
        vecop('SCALE', geom.outputs['Normal'], scale=m('SUBTRACT', 1.0, has_n)).outputs['Vector'],
        label='Effective shading normal',
    ).outputs['Vector']
    mu0 = vecop('DOT_PRODUCT', n_shade, s.outputs[0], label='cos incidence').outputs['Value']
    mu = vecop('DOT_PRODUCT', n_shade, geom.outputs['Incoming'], label='cos emergence').outputs['Value']
    cosalpha = vecop('DOT_PRODUCT', s.outputs[0], geom.outputs['Incoming'], label='cos phase').outputs['Value']
    alpha = m('ARCCOSINE', m('MAXIMUM', -1.0, m('MINIMUM', 1.0, cosalpha)))
    K = porosity_factor(m, io['phi'])

    grp_idx = 0

    def eval_roughness(mu0_v, mu_v, ca_v, theta_v, label=''):
        nonlocal grp_idx
        gn = nodes.new('ShaderNodeGroup')
        gn.node_tree = rough_sg
        gn.label = label or 'Roughness geometry'
        gn.location = (150, 700 - grp_idx * 180)
        grp_idx += 1
        for k, val in [('mu0', mu0_v), ('mu', mu_v), ('ca', ca_v), ('theta', theta_v)]:
            if isinstance(val, (int, float)): gn.inputs[k].default_value = val
            else: links.new(val, gn.inputs[k])
        return gn.outputs

    band_idx = 0

    def eval_band(g_outs, bp, label=''):
        nonlocal band_idx
        bn = nodes.new('ShaderNodeGroup')
        bn.node_tree = band_sg
        bn.label = label or 'Hapke band'
        bn.location = (550 + (band_idx // 5) * 260, 750 - (band_idx % 5) * 220)
        band_idx += 1
        for k in ('valid', 'mu0', 'ca', 'u0', 'u', 'shadow', 'phase_tan'):
            links.new(g_outs[k], bn.inputs[k])
        for k in ('w', 'b', 'c', 'B_SH0', 'h_SH', 'B_CB0', 'h_CB'):
            val = bp[k]
            if isinstance(val, (int, float)): bn.inputs[k].default_value = val
            else: links.new(val, bn.inputs[k])
        links.new(io['Opposition strength'], bn.inputs['opposition'])
        links.new(K, bn.inputs['K'])
        links.new(io['Phase model'], bn.inputs['use_legendre'])
        links.new(io['Anisotropic MS'], bn.inputs['anisotropic_ms'])
        return bn.outputs['pi_f']

    bands_io = [
        dict(w=io['w_R'], b=io['b_R'], c=io['c_R'], B_SH0=io['B_SH0_R'], h_SH=io['h_SH_R'], B_CB0=io['B_CB0'], h_CB=io['h_CB']),
        dict(w=io['w'],   b=io['b'],   c=io['c'],   B_SH0=io['B_SH0'],   h_SH=io['h_SH'],   B_CB0=io['B_CB0'], h_CB=io['h_CB']),
        dict(w=io['w_B'], b=io['b_B'], c=io['c_B'], B_SH0=io['B_SH0_B'], h_SH=io['h_SH_B'], B_CB0=io['B_CB0'], h_CB=io['h_CB']),
    ]

    # 1. Direct 3-band spectral Hapke BRDF -> CIE 1931 Linear Rec.709
    shared_geom = eval_roughness(mu0, mu, cosalpha, io['theta'], 'Direct solar roughness')
    direct_bands = [eval_band(shared_geom, bp, f'Direct band {idx}') for idx, bp in enumerate(bands_io)]
    dir_r, dir_g, dir_b = apply_cie_rec709(m, direct_bands[0], direct_bands[1], direct_bands[2])

    # 2. Hemispherical-directional 3-band Hapke albedo r_hd(mu_e; lambda) -> CIE 1931 Linear Rec.709
    mu_c = m('MAXIMUM', 1e-4, m('MINIMUM', 1.0, mu))
    se = m('SQRT', m('MAXIMUM', 0.0, m('SUBTRACT', 1.0, m('MULTIPLY', mu_c, mu_c))))
    hem_totals = [None, None, None]
    for q_idx, (u0_val, si_val, cospsi_val, weight) in enumerate(HEMISPHERE_QUAD_2X2):
        ca_q = m('ADD', m('MULTIPLY', u0_val, mu_c), m('MULTIPLY', si_val * cospsi_val, se))
        g_q = eval_roughness(u0_val, mu_c, ca_q, io['theta'], f'Hemisphere quad {q_idx}')
        scale = weight / math.pi
        for b_i, bp in enumerate(bands_io):
            term = m('MULTIPLY', scale, eval_band(g_q, bp, f'Hem q{q_idx} b{b_i}'))
            hem_totals[b_i] = term if hem_totals[b_i] is None else m('ADD', hem_totals[b_i], term)
    hem_bands = [m('MAXIMUM', 0.0, m('MINIMUM', 0.995, t)) for t in hem_totals]
    hem_r, hem_g, hem_b = apply_cie_rec709(m, hem_bands[0], hem_bands[1], hem_bands[2])

    # 3. 5-Ray Solar-Disc Umbra Detector (center + 4 cardinal solar limb rays)
    ray_orig = vecop('ADD', geom.outputs['Position'], vecop('SCALE', geom.outputs['True Normal'], scale=2e-3).outputs['Vector'], label='Ray origin +2mm Ng').outputs['Vector']
    dx = vecop('SCALE', tx.outputs[0], scale=tan_half.outputs[0], label='+limb X').outputs['Vector']
    dy = vecop('SCALE', ty.outputs['Vector'], scale=tan_half.outputs[0], label='+limb Y').outputs['Vector']
    ray_dirs = [
        s.outputs[0],
        vecop('ADD', s.outputs[0], dx, label='Sun +X limb').outputs['Vector'],
        vecop('SUBTRACT', s.outputs[0], dx, label='Sun -X limb').outputs['Vector'],
        vecop('ADD', s.outputs[0], dy, label='Sun +Y limb').outputs['Vector'],
        vecop('SUBTRACT', s.outputs[0], dy, label='Sun -Y limb').outputs['Vector'],
    ]
    any_unoccluded = None
    for r_idx, rdir in enumerate(ray_dirs):
        rc = nodes.new('ShaderNodeRaycast')
        rc.location = (-1350 + r_idx * 190, -1950)
        rc.inputs['Length'].default_value = 200000.0
        links.new(ray_orig, rc.inputs['Position'])
        links.new(rdir, rc.inputs['Direction'])
        clear = m('SUBTRACT', 1.0, rc.outputs['Is Hit'], f'Clear ray {r_idx}')
        any_unoccluded = clear if any_unoccluded is None else m('MAXIMUM', any_unoccluded, clear, 'Any disc ray clear')

    ng_dot_s = vecop('DOT_PRODUCT', geom.outputs['True Normal'], s.outputs[0], label='TrueNormal dot Sun').outputs['Value']
    neg_lim = m('MULTIPLY', -1.0, tan_half.outputs[0])
    geom_facing = m('GREATER_THAN', ng_dot_s, neg_lim, 'Geom faces solar disc')
    shade_facing = m('GREATER_THAN', mu0, 1e-6, 'Shading normal faces Sun')
    sun_on = m('GREATER_THAN', sun_energy.outputs[0], 1e-7, 'Sun energy > 0')
    is_sun_lit = m('MULTIPLY', m('MULTIPLY', any_unoccluded, geom_facing), m('MULTIPLY', shade_facing, sun_on), 'Sun or penumbra visible')

    mix_fac = m('SUBTRACT', 1.0, m('MULTIPLY', io['Indirect bounce'], m('SUBTRACT', 1.0, is_sun_lit)), 'Direct vs Umbra selector')

    sep_tint = nodes.new('ShaderNodeSeparateColor'); sep_tint.mode = 'RGB'; sep_tint.location = (1600, 620)
    links.new(io['Tint'], sep_tint.inputs['Color'])

    comb_dir = nodes.new('ShaderNodeCombineColor'); comb_dir.mode = 'RGB'; comb_dir.location = (1900, 560)
    comb_hem = nodes.new('ShaderNodeCombineColor'); comb_hem.mode = 'RGB'; comb_hem.location = (1900, 220)
    comb_raw_hem = nodes.new('ShaderNodeCombineColor'); comb_raw_hem.mode = 'RGB'; comb_raw_hem.location = (1900, -60)
    for c_idx, (d_ch, h_ch) in enumerate([(dir_r, hem_r), (dir_g, hem_g), (dir_b, hem_b)]):
        links.new(m('MULTIPLY', sep_tint.outputs[c_idx], d_ch), comb_dir.inputs[c_idx])
        links.new(m('MULTIPLY', sep_tint.outputs[c_idx], h_ch), comb_hem.inputs[c_idx])
        links.new(h_ch, comb_raw_hem.inputs[c_idx])

    diffuse_sun = nodes.new('ShaderNodeBsdfDiffuse'); diffuse_sun.location = (2150, 480)
    diffuse_sun.label = 'Direct solar Hapke BRDF'
    diffuse_sun.inputs['Roughness'].default_value = 0.0
    links.new(comb_dir.outputs['Color'], diffuse_sun.inputs['Color'])
    links.new(n_shade, diffuse_sun.inputs['Normal'])

    diffuse_umbra = nodes.new('ShaderNodeBsdfDiffuse'); diffuse_umbra.location = (2150, 180)
    diffuse_umbra.label = 'Umbra hemispherical Hapke + Oren-Nayar'
    sigma_on = m('MINIMUM', 1.0, m('MAXIMUM', 0.0, m('DIVIDE', io['theta'], 45.0)), 'Oren-Nayar roughness')
    links.new(comb_hem.outputs['Color'], diffuse_umbra.inputs['Color'])
    links.new(sigma_on, diffuse_umbra.inputs['Roughness'])
    links.new(n_shade, diffuse_umbra.inputs['Normal'])

    mix_shader = nodes.new('ShaderNodeMixShader'); mix_shader.location = (2380, 340)
    links.new(mix_fac, mix_shader.inputs['Fac'])
    links.new(diffuse_umbra.outputs[0], mix_shader.inputs[1])
    links.new(diffuse_sun.outputs[0], mix_shader.inputs[2])

    links.new(mix_shader.outputs[0], out.inputs['BSDF'])
    links.new(alpha, out.inputs['Phase radians'])
    links.new(comb_raw_hem.outputs['Color'], out.inputs['Hemispherical albedo'])

    g['hapke_schema'] = SCHEMA
    g['equation'] = 'pi*f_lambda=K(phi)*w/4*mu0e/(mu0e+mue)*((1+Bsh)*P(alpha)+M(mu0e/K,mue/K))*(1+Bcb)*S/mu0; CIE Rec.709 + umbra r_hd(mue)'
    g['roughness_model'] = 'Hapke effective angles and shadowing; theta describes unresolved slopes; umbra uses 2x2 Gauss-Legendre r_hd + Oren-Nayar.'
    g['source'] = 'Hapke (2012); Sato et al. (2014) 7-band WAC_HAPKEPARAMMAP v1.1; USGS ISIS HapkeLROC; Wagner & Robinson (2025) PSR bounce.'
    return g


def tag_group_hierarchy(group, key, value):
    group[key] = value
    for n in group.nodes:
        if n.type == 'GROUP' and n.node_tree is not None:
            n.node_tree[key] = value
    return group


def material(group, name, rock=False, existing=None):
    mat = existing if existing is not None else bpy.data.materials.new(name)
    mat.diffuse_color = (0.22, 0.21, 0.20, 1.0)
    n, l = mat.node_tree.nodes, mat.node_tree.links
    n.clear()
    out = n.new('ShaderNodeOutputMaterial'); out.location = (720, 130)
    h = n.new('ShaderNodeGroup'); h.node_tree = group; h.location = (400, 100); h.name = 'HAPKE_CONTROLS'
    coord = n.new('ShaderNodeTexCoord'); coord.location = (-1100, 0)
    noise = n.new('ShaderNodeTexNoise'); noise.location = (-850, 200)
    noise.inputs['Scale'].default_value = 0.45 if rock else 0.035
    noise.inputs['Detail'].default_value = 3; noise.inputs['Roughness'].default_value = 0.75
    l.new(coord.outputs['Object'], noise.inputs['Vector'])
    ramp = n.new('ShaderNodeValToRGB'); ramp.location = (-550, 220); ramp.name = 'REGOLITH_TINT'
    ramp.color_ramp.elements[0].position = 0.12; ramp.color_ramp.elements[0].color = (0.84, 0.84, 0.84, 1.0)
    ramp.color_ramp.elements[1].position = 0.83; ramp.color_ramp.elements[1].color = (1.06, 1.06, 1.06, 1.0)
    l.new(noise.outputs['Fac'], ramp.inputs['Fac']); l.new(ramp.outputs['Color'], h.inputs['Tint'])
    medium = n.new('ShaderNodeTexNoise'); medium.location = (-850, -80)
    medium.inputs['Scale'].default_value = 9 if rock else 10
    medium.inputs['Detail'].default_value = 4; medium.inputs['Roughness'].default_value = 0.8
    l.new(coord.outputs['Object'], medium.inputs['Vector'])
    bump = n.new('ShaderNodeBump'); bump.name = 'METRIC_RELIEF'; bump.location = (-260, -80)
    bump.inputs['Strength'].default_value = 0.33 if rock else 0.5
    bump.inputs['Distance'].default_value = 0.022 if rock else 0.012
    l.new(medium.outputs['Fac'], bump.inputs['Height'])
    grain = n.new('ShaderNodeTexNoise'); grain.location = (-550, -400)
    grain.inputs['Scale'].default_value = 155 if rock else 220
    grain.inputs['Detail'].default_value = 2
    l.new(coord.outputs['Object'], grain.inputs['Vector'])
    bump2 = n.new('ShaderNodeBump'); bump2.name = 'METRIC_GRAIN'; bump2.location = (30, -90)
    bump2.inputs['Strength'].default_value = 0.28; bump2.inputs['Distance'].default_value = 0.0007
    l.new(grain.outputs['Fac'], bump2.inputs['Height']); l.new(bump.outputs['Normal'], bump2.inputs['Normal'])

    pits = n.new('ShaderNodeTexVoronoi'); pits.location = (-850, -1250)
    pits.inputs['Scale'].default_value = 20 if not rock else 32
    l.new(coord.outputs['Object'], pits.inputs['Vector'])
    profile = n.new('ShaderNodeMapRange'); profile.location = (-570, -1250)
    profile.clamp = True; profile.interpolation_type = 'SMOOTHERSTEP'
    profile.inputs['From Min'].default_value = 0.0; profile.inputs['From Max'].default_value = 0.30
    profile.inputs['To Min'].default_value = -1.0; profile.inputs['To Max'].default_value = 0.0
    l.new(pits.outputs['Distance'], profile.inputs['Value'])
    pitbump = n.new('ShaderNodeBump'); pitbump.name = 'METRIC_PITS'; pitbump.location = (-30, -400)
    pitbump.inputs['Distance'].default_value = 0.0045 if not rock else 0.004
    l.new(profile.outputs['Result'], pitbump.inputs['Height'])
    l.new(bump.outputs['Normal'], pitbump.inputs['Normal'])
    l.new(pitbump.outputs['Normal'], bump2.inputs['Normal'])
    if rock:
        metric = n.new('ShaderNodeNewGeometry'); metric.location = (-1400, -1100)
        for texture in (medium, grain, pits):
            l.new(metric.outputs['Position'], texture.inputs['Vector'])
        medium.inputs['Scale'].default_value = 65
        bump.inputs['Distance'].default_value = 0.008
        grain.inputs['Scale'].default_value = 280
        bump2.inputs['Distance'].default_value = 0.0012
        pits.inputs['Scale'].default_value = 38
        pitbump.inputs['Distance'].default_value = 0.002
        warp = n.new('ShaderNodeTexNoise'); warp.location = (-1450, -1550)
        warp.inputs['Scale'].default_value = 3.7; warp.inputs['Detail'].default_value = 3
        l.new(coord.outputs['Object'], warp.inputs['Vector'])
        offset = n.new('ShaderNodeVectorMath'); offset.operation = 'SCALE'; offset.location = (-1180, -1550)
        offset.inputs['Scale'].default_value = 0.18; l.new(warp.outputs['Color'], offset.inputs[0])
        warped = n.new('ShaderNodeVectorMath'); warped.operation = 'ADD'; warped.location = (-950, -1580)
        l.new(coord.outputs['Object'], warped.inputs[0]); l.new(offset.outputs['Vector'], warped.inputs[1])
        cracks = n.new('ShaderNodeTexVoronoi'); cracks.feature = 'DISTANCE_TO_EDGE'; cracks.location = (-720, -1580)
        cracks.name = 'ROCK_FRACTURE_NETWORK'; cracks.inputs['Scale'].default_value = 3.2
        l.new(warped.outputs['Vector'], cracks.inputs['Vector'])
        edge = n.new('ShaderNodeMapRange'); edge.clamp = True; edge.interpolation_type = 'SMOOTHERSTEP'; edge.location = (-470, -1640)
        edge.inputs['From Min'].default_value = 0.0; edge.inputs['From Max'].default_value = 0.022
        edge.inputs['To Min'].default_value = 1.0; edge.inputs['To Max'].default_value = 0.0
        l.new(cracks.outputs['Distance'], edge.inputs['Value'])
        broken = n.new('ShaderNodeMapRange'); broken.clamp = True; broken.interpolation_type = 'SMOOTHERSTEP'; broken.location = (-450, -1860)
        broken.inputs['From Min'].default_value = 0.40; broken.inputs['From Max'].default_value = 0.65
        l.new(warp.outputs['Fac'], broken.inputs['Value'])
        mask = n.new('ShaderNodeMath'); mask.operation = 'MULTIPLY'; mask.location = (-190, -1720)
        l.new(edge.outputs['Result'], mask.inputs[0]); l.new(broken.outputs['Result'], mask.inputs[1])
        crack_bump = n.new('ShaderNodeBump'); crack_bump.location = (180, -680); crack_bump.invert = True
        crack_bump.name = 'ROCK_FRACTURE_RELIEF'; crack_bump.inputs['Distance'].default_value = 0.005
        l.new(mask.outputs[0], crack_bump.inputs['Height']); l.new(bump2.outputs['Normal'], crack_bump.inputs['Normal'])
        shade = n.new('ShaderNodeMath'); shade.operation = 'MULTIPLY_ADD'; shade.location = (30, -1660)
        l.new(mask.outputs[0], shade.inputs[0]); shade.inputs[1].default_value = -0.28; shade.inputs[2].default_value = 1.0
        tint = n.new('ShaderNodeVectorMath'); tint.operation = 'SCALE'; tint.location = (240, 320)
        l.new(ramp.outputs['Color'], tint.inputs[0]); l.new(shade.outputs[0], tint.inputs['Scale'])
        l.new(tint.outputs['Vector'], h.inputs['Tint'])
        mineral = n.new('ShaderNodeTexNoise'); mineral.name = 'ROCK_MINERAL_GRAIN'; mineral.location = (-1000, -2240)
        mineral.inputs['Scale'].default_value = 115; mineral.inputs['Detail'].default_value = 2.5
        l.new(metric.outputs['Position'], mineral.inputs['Vector'])
        flecks = n.new('ShaderNodeMapRange'); flecks.clamp = True; flecks.interpolation_type = 'SMOOTHERSTEP'; flecks.location = (-730, -2240)
        flecks.inputs['From Min'].default_value = 0.30; flecks.inputs['From Max'].default_value = 0.70
        flecks.inputs['To Min'].default_value = 0.70; flecks.inputs['To Max'].default_value = 1.24
        l.new(mineral.outputs['Fac'], flecks.inputs['Value'])
        mineral_tint = n.new('ShaderNodeVectorMath'); mineral_tint.operation = 'SCALE'; mineral_tint.location = (440, 320)
        l.new(tint.outputs['Vector'], mineral_tint.inputs[0]); l.new(flecks.outputs['Result'], mineral_tint.inputs['Scale'])
        l.new(mineral_tint.outputs['Vector'], h.inputs['Tint'])

    cam = n.new('ShaderNodeCameraData'); cam.location = (-1100, -650)
    pixel = n.new('ShaderNodeMath'); pixel.operation = 'MULTIPLY'; pixel.location = (-830, -650)
    l.new(cam.outputs['View Distance'], pixel.inputs[0])
    dr = pixel.inputs[1].driver_add('default_value').driver
    dr.expression = 'sensor/max(lens*width*percent/100,1)'
    for nm, path in [('sensor', 'camera.data.sensor_width'), ('lens', 'camera.data.lens'), ('width', 'render.resolution_x'), ('percent', 'render.resolution_percentage')]:
        var = dr.variables.new(); var.name = nm; var.type = 'SINGLE_PROP'
        var.targets[0].id_type = 'SCENE'; var.targets[0].id = bpy.context.scene; var.targets[0].data_path = path
    for target, low, high, strength, yy in [(bump, 0.03, 0.25, 0.60 if rock else 0.50, -820), (bump2, 0.001, 0.008, 0.45 if rock else 0.22, -1050), (pitbump, 0.004, 0.025, 0.45, -1430)]:
        fade = n.new('ShaderNodeMapRange'); fade.location = (-530, yy); fade.clamp = True; fade.interpolation_type = 'SMOOTHERSTEP'
        fade.label = 'Fade unresolved bump by projected pixel footprint'
        l.new(pixel.outputs[0], fade.inputs['Value']); fade.inputs['From Min'].default_value = low; fade.inputs['From Max'].default_value = high
        fade.inputs['To Min'].default_value = strength; fade.inputs['To Max'].default_value = 0.0
        l.new(fade.outputs['Result'], target.inputs['Strength'])
    if rock:
        fade = n.new('ShaderNodeMapRange'); fade.clamp = True; fade.interpolation_type = 'SMOOTHERSTEP'
        fade.location = (0, -2050); fade.label = 'Fade subpixel rock fractures'
        l.new(pixel.outputs[0], fade.inputs['Value'])
        fade.inputs['From Min'].default_value = 0.002; fade.inputs['From Max'].default_value = 0.022
        fade.inputs['To Min'].default_value = 0.65; fade.inputs['To Max'].default_value = 0.0
        l.new(fade.outputs['Result'], crack_bump.inputs['Strength'])

    l.new((crack_bump if rock else bump2).outputs['Normal'], h.inputs['Normal'])
    l.new(h.outputs['BSDF'], out.inputs['Surface'])
    mat['Model'] = 'Hapke (2012) 3-band spectral rough-surface reflectance + 5-ray raycast umbra hemispherical bounce'
    mat['hapke_schema'] = SCHEMA
    mat['surface_schema'] = SURFACE_SCHEMA
    mat['lunar_rock'] = rock
    return mat


def set_controls(mat, cfg):
    h = mat.node_tree.nodes.get('HAPKE_CONTROLS')
    if h is None:
        return
    rock = bool(mat.get('lunar_rock', False))
    from .appearance import PARAMETER_FIELDS, current_bands_rgb

    bands = current_bands_rgb(cfg)
    ratio = cfg.rock_albedo_ratio if rock else 1.0

    for socket_name, field in dict(PARAMETER_FIELDS, **{'Opposition strength': 'opposition'}).items():
        value = getattr(cfg, field)
        if socket_name == 'w' and rock:
            value = min(0.95, value * ratio)
        h.inputs[socket_name].default_value = value

    if 'w_R' in h.inputs:
        for ch, suf in [('R', '_R'), ('B', '_B')]:
            bdict = bands[ch]
            for base in ('w', 'b', 'c', 'B_SH0', 'h_SH'):
                val = bdict[base]
                if base == 'w' and rock:
                    val = min(0.95, val * ratio)
                h.inputs[base + suf].default_value = val
        h.inputs['phi'].default_value = float(getattr(cfg, 'filling_factor', 0.0))
        h.inputs['Phase model'].default_value = 1.0 if getattr(cfg, 'phase_function', 'HG2') == 'LEGENDRE' else 0.0
        h.inputs['Anisotropic MS'].default_value = 1.0 if getattr(cfg, 'anisotropic_multiple_scattering', False) else 0.0
        h.inputs['Indirect bounce'].default_value = 1.0 if getattr(cfg, 'indirect_bounce', True) else 0.0

    ramp = mat.node_tree.nodes.get('REGOLITH_TINT')
    if ramp:
        for el, scale in zip(ramp.color_ramp.elements, (1.0 - cfg.albedo_variation, 1.0 + cfg.albedo_variation)):
            el.color = tuple(float(v) * scale for v in cfg.soil_tint) + (1.0,)
    if not rock:
        gain = getattr(cfg, 'regolith_relief', 1.0)
        for name, base in [('METRIC_RELIEF', 0.012), ('METRIC_GRAIN', 0.0007), ('METRIC_PITS', 0.0045)]:
            node = mat.node_tree.nodes.get(name)
            if node:
                node.inputs['Distance'].default_value = base * gain
    mat['appearance'] = cfg.appearance
    mat['spectral_mode'] = getattr(cfg, 'spectral_mode', 'MONOCHROME')
    mat['parameter_provenance'] = getattr(
        cfg, 'photometry_provenance',
        'LROC regional 566/7-band prior plus display appearance settings; not a calibrated fit to supplied photographs.',
    )
