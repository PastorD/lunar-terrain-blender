"""Camera-visible finite Sun (with Neckel & Labs 1994 photospheric limb darkening)
and optional phase-illuminated Earth disc in the lunar vacuum sky.

Camera rays only (world.cycles.sampling_method = 'NONE'): no atmospheric glow or
uncontrolled sky fill light is introduced; physical illumination comes exclusively
from the ray-traced Lunar Sun and optional Lunar Earthshine lamps.
"""
import bpy
from .illumination import SOLAR_LIMB_U_RGB, SOLAR_LIMB_NORM_RGB, EARTHSHINE_REC709


def _driven_direction(nodes, target_obj, name, loc):
    node = nodes.new('ShaderNodeCombineXYZ')
    node.name = name
    node.location = loc
    expressions = [
        'cos(rx)*sin(ry)*cos(rz)+sin(rx)*sin(rz)',
        'cos(rx)*sin(ry)*sin(rz)-sin(rx)*cos(rz)',
        'cos(rx)*cos(ry)',
    ]
    for i, expr in enumerate(expressions):
        dr = node.inputs[i].driver_add('default_value').driver
        dr.expression = expr
        for vname, axis in [('rx', 'ROT_X'), ('ry', 'ROT_Y'), ('rz', 'ROT_Z')]:
            v = dr.variables.new()
            v.name = vname
            v.type = 'TRANSFORMS'
            v.targets[0].id = target_obj
            v.targets[0].transform_type = axis
            v.targets[0].transform_space = 'WORLD_SPACE'
    return node


def add(world, sun, earth=None):
    n, l = world.node_tree.nodes, world.node_tree.links
    n.clear()
    out = n.new('ShaderNodeOutputWorld'); out.location = (1150, 0)
    bg = n.new('ShaderNodeBackground'); bg.location = (920, 0)
    bg.inputs['Strength'].default_value = 1.0
    geom = n.new('ShaderNodeNewGeometry'); geom.location = (-1100, 260)
    path = n.new('ShaderNodeLightPath'); path.location = (-400, -360)

    # Incoming points toward observer; negate for camera-to-sky unit ray direction d.
    rev = n.new('ShaderNodeVectorMath'); rev.operation = 'SCALE'; rev.inputs['Scale'].default_value = -1.0; rev.location = (-880, 260)
    l.new(geom.outputs['Incoming'], rev.inputs[0])

    # --- 1. Camera-visible Solar Disc with Neckel & Labs (1994) Limb Darkening ---
    sdir = _driven_direction(n, sun, 'SUN_DIRECTION', (-1100, -80))
    s_dot = n.new('ShaderNodeVectorMath'); s_dot.operation = 'DOT_PRODUCT'; s_dot.location = (-620, 80)
    l.new(rev.outputs['Vector'], s_dot.inputs[0]); l.new(sdir.outputs['Vector'], s_dot.inputs[1])
    s_front = n.new('ShaderNodeMath'); s_front.operation = 'GREATER_THAN'; s_front.inputs[1].default_value = 0.0; s_front.location = (-380, 240)
    l.new(s_dot.outputs['Value'], s_front.inputs[0])

    s_cross = n.new('ShaderNodeVectorMath'); s_cross.operation = 'CROSS_PRODUCT'; s_cross.location = (-620, 320)
    l.new(rev.outputs['Vector'], s_cross.inputs[0]); l.new(sdir.outputs['Vector'], s_cross.inputs[1])
    s_len = n.new('ShaderNodeVectorMath'); s_len.operation = 'LENGTH'; s_len.location = (-380, 380)
    l.new(s_cross.outputs['Vector'], s_len.inputs[0])

    s_sin = n.new('ShaderNodeValue'); s_sin.name = 'SOLAR_SIN_RADIUS'; s_sin.location = (-620, -180)
    dr = s_sin.outputs[0].driver_add('default_value').driver
    dr.expression = 'max(sin(angle/2), 1e-6)'
    var = dr.variables.new(); var.name = 'angle'; var.type = 'SINGLE_PROP'
    var.targets[0].id_type = 'LIGHT'; var.targets[0].id = sun.data; var.targets[0].data_path = 'angle'

    s_edge = n.new('ShaderNodeMath'); s_edge.operation = 'LESS_THAN'; s_edge.location = (-160, 180); s_edge.label = 'Angular solar radius'
    l.new(s_len.outputs['Value'], s_edge.inputs[0]); l.new(s_sin.outputs[0], s_edge.inputs[1])

    s_disc = n.new('ShaderNodeMath'); s_disc.operation = 'MULTIPLY'; s_disc.location = (60, 240)
    l.new(s_front.outputs[0], s_disc.inputs[0]); l.new(s_edge.outputs[0], s_disc.inputs[1])

    s_mask = n.new('ShaderNodeMath'); s_mask.operation = 'MULTIPLY'; s_mask.location = (240, 120)
    l.new(s_disc.outputs[0], s_mask.inputs[0]); l.new(path.outputs['Is Camera Ray'], s_mask.inputs[1])

    # Radial limb darkening profile mu_sun = sqrt(max(0, 1 - (sin_theta / sin_radius)^2))
    r_norm = n.new('ShaderNodeMath'); r_norm.operation = 'DIVIDE'; r_norm.use_clamp = True; r_norm.location = (-160, -40)
    l.new(s_len.outputs['Value'], r_norm.inputs[0]); l.new(s_sin.outputs[0], r_norm.inputs[1])
    r2 = n.new('ShaderNodeMath'); r2.operation = 'MULTIPLY'; r2.location = (10, -40)
    l.new(r_norm.outputs[0], r2.inputs[0]); l.new(r_norm.outputs[0], r2.inputs[1])
    omr2 = n.new('ShaderNodeMath'); omr2.operation = 'SUBTRACT'; omr2.use_clamp = True; omr2.inputs[0].default_value = 1.0; omr2.location = (170, -40)
    l.new(r2.outputs[0], omr2.inputs[1])
    mu_sun = n.new('ShaderNodeMath'); mu_sun.operation = 'SQRT'; mu_sun.location = (320, -40)
    l.new(omr2.outputs[0], mu_sun.inputs[0])
    om_mu = n.new('ShaderNodeMath'); om_mu.operation = 'SUBTRACT'; om_mu.inputs[0].default_value = 1.0; om_mu.location = (470, -40)
    l.new(mu_sun.outputs[0], om_mu.inputs[1])

    brightness = n.new('ShaderNodeMath'); brightness.operation = 'MULTIPLY'; brightness.location = (450, 160)
    brightness.name = 'SOLAR_DISPLAY_RADIANCE'
    brightness.inputs[1].default_value = 1000.0
    brightness.label = 'Display radiance (not calibrated exposure)'
    l.new(s_mask.outputs[0], brightness.inputs[0])

    s_comb = n.new('ShaderNodeCombineColor'); s_comb.mode = 'RGB'; s_comb.location = (660, -20)
    for idx, (u_l, norm_l) in enumerate(zip(SOLAR_LIMB_U_RGB, SOLAR_LIMB_NORM_RGB)):
        limb = n.new('ShaderNodeMath'); limb.operation = 'MULTIPLY_ADD'; limb.location = (480, -200 - idx * 100)
        l.new(om_mu.outputs[0], limb.inputs[0])
        limb.inputs[1].default_value = -norm_l * u_l
        limb.inputs[2].default_value = norm_l
        ch = n.new('ShaderNodeMath'); ch.operation = 'MULTIPLY'; ch.location = (640, 180 - idx * 70)
        l.new(brightness.outputs[0], ch.inputs[0]); l.new(limb.outputs[0], ch.inputs[1])
        l.new(ch.outputs[0], s_comb.inputs[idx])

    final_color = s_comb.outputs['Color']

    # --- 2. Optional Camera-Visible Phase-Illuminated Earth Disc (~1.9 deg) ---
    if earth is not None:
        edir = _driven_direction(n, earth, 'EARTH_DIRECTION', (-1100, -560))
        e_dot = n.new('ShaderNodeVectorMath'); e_dot.operation = 'DOT_PRODUCT'; e_dot.location = (-620, -520)
        l.new(rev.outputs['Vector'], e_dot.inputs[0]); l.new(edir.outputs['Vector'], e_dot.inputs[1])
        e_front = n.new('ShaderNodeMath'); e_front.operation = 'GREATER_THAN'; e_front.inputs[1].default_value = 0.0; e_front.location = (-380, -520)
        l.new(e_dot.outputs['Value'], e_front.inputs[0])

        e_cross = n.new('ShaderNodeVectorMath'); e_cross.operation = 'CROSS_PRODUCT'; e_cross.location = (-620, -700)
        l.new(rev.outputs['Vector'], e_cross.inputs[0]); l.new(edir.outputs['Vector'], e_cross.inputs[1])
        e_len = n.new('ShaderNodeVectorMath'); e_len.operation = 'LENGTH'; e_len.location = (-380, -700)
        l.new(e_cross.outputs['Vector'], e_len.inputs[0])

        e_sin = n.new('ShaderNodeValue'); e_sin.name = 'EARTH_SIN_RADIUS'; e_sin.location = (-620, -880)
        dr_e = e_sin.outputs[0].driver_add('default_value').driver
        dr_e.expression = 'max(sin(angle/2), 1e-6)'
        ve = dr_e.variables.new(); ve.name = 'angle'; ve.type = 'SINGLE_PROP'
        ve.targets[0].id_type = 'LIGHT'; ve.targets[0].id = earth.data; ve.targets[0].data_path = 'angle'

        e_edge = n.new('ShaderNodeMath'); e_edge.operation = 'LESS_THAN'; e_edge.location = (-160, -640)
        l.new(e_len.outputs['Value'], e_edge.inputs[0]); l.new(e_sin.outputs[0], e_edge.inputs[1])
        e_disc = n.new('ShaderNodeMath'); e_disc.operation = 'MULTIPLY'; e_disc.location = (40, -640)
        l.new(e_front.outputs[0], e_disc.inputs[0]); l.new(e_edge.outputs[0], e_disc.inputs[1])
        e_mask = n.new('ShaderNodeMath'); e_mask.operation = 'MULTIPLY'; e_mask.location = (220, -640)
        l.new(e_disc.outputs[0], e_mask.inputs[0]); l.new(path.outputs['Is Camera Ray'], e_mask.inputs[1])

        # 3D spherical normal of visible Earth hemisphere -> exact crescent/gibbous terminator dot(n_earth, sdir)!
        proj = n.new('ShaderNodeVectorMath'); proj.operation = 'SCALE'; proj.location = (-380, -900)
        l.new(edir.outputs['Vector'], proj.inputs[0]); l.new(e_dot.outputs['Value'], proj.inputs['Scale'])
        perp = n.new('ShaderNodeVectorMath'); perp.operation = 'SUBTRACT'; perp.location = (-180, -900)
        l.new(rev.outputs['Vector'], perp.inputs[0]); l.new(proj.outputs['Vector'], perp.inputs[1])
        inv_r = n.new('ShaderNodeMath'); inv_r.operation = 'DIVIDE'; inv_r.inputs[0].default_value = 1.0; inv_r.location = (-180, -1080)
        l.new(e_sin.outputs[0], inv_r.inputs[1])
        xy_n = n.new('ShaderNodeVectorMath'); xy_n.operation = 'SCALE'; xy_n.location = (20, -900)
        l.new(perp.outputs['Vector'], xy_n.inputs[0]); l.new(inv_r.outputs[0], xy_n.inputs['Scale'])

        er_n = n.new('ShaderNodeMath'); er_n.operation = 'DIVIDE'; er_n.use_clamp = True; er_n.location = (-160, -1220)
        l.new(e_len.outputs['Value'], er_n.inputs[0]); l.new(e_sin.outputs[0], er_n.inputs[1])
        er2 = n.new('ShaderNodeMath'); er2.operation = 'MULTIPLY'; er2.location = (20, -1220)
        l.new(er_n.outputs[0], er2.inputs[0]); l.new(er_n.outputs[0], er2.inputs[1])
        ez2 = n.new('ShaderNodeMath'); ez2.operation = 'SUBTRACT'; ez2.use_clamp = True; ez2.inputs[0].default_value = 1.0; ez2.location = (180, -1220)
        l.new(er2.outputs[0], ez2.inputs[1])
        ez = n.new('ShaderNodeMath'); ez.operation = 'SQRT'; ez.location = (330, -1220)
        l.new(ez2.outputs[0], ez.inputs[0])
        neg_ez = n.new('ShaderNodeMath'); neg_ez.operation = 'MULTIPLY'; neg_ez.inputs[1].default_value = -1.0; neg_ez.location = (470, -1220)
        l.new(ez.outputs[0], neg_ez.inputs[0])
        z_n = n.new('ShaderNodeVectorMath'); z_n.operation = 'SCALE'; z_n.location = (240, -980)
        l.new(edir.outputs['Vector'], z_n.inputs[0]); l.new(neg_ez.outputs[0], z_n.inputs['Scale'])
        n_earth = n.new('ShaderNodeVectorMath'); n_earth.operation = 'ADD'; n_earth.location = (440, -900)
        l.new(xy_n.outputs['Vector'], n_earth.inputs[0]); l.new(z_n.outputs['Vector'], n_earth.inputs[1])

        lit_cos = n.new('ShaderNodeVectorMath'); lit_cos.operation = 'DOT_PRODUCT'; lit_cos.location = (620, -900)
        l.new(n_earth.outputs['Vector'], lit_cos.inputs[0]); l.new(sdir.outputs['Vector'], lit_cos.inputs[1])
        lit_pos = n.new('ShaderNodeMath'); lit_pos.operation = 'MAXIMUM'; lit_pos.inputs[1].default_value = 0.0; lit_pos.location = (780, -900)
        l.new(lit_cos.outputs['Value'], lit_pos.inputs[0])

        e_rad = n.new('ShaderNodeMath'); e_rad.operation = 'MULTIPLY'; e_rad.name = 'EARTH_DISPLAY_RADIANCE'; e_rad.location = (450, -640)
        e_rad.inputs[1].default_value = 2.5
        l.new(e_mask.outputs[0], e_rad.inputs[0])
        e_term = n.new('ShaderNodeMath'); e_term.operation = 'MULTIPLY'; e_term.location = (640, -640)
        l.new(e_rad.outputs[0], e_term.inputs[0]); l.new(lit_pos.outputs[0], e_term.inputs[1])

        e_vec = n.new('ShaderNodeVectorMath'); e_vec.operation = 'SCALE'; e_vec.location = (800, -640)
        e_vec.inputs[0].default_value = EARTHSHINE_REC709
        l.new(e_term.outputs[0], e_vec.inputs['Scale'])

        sum_col = n.new('ShaderNodeVectorMath'); sum_col.operation = 'ADD'; sum_col.location = (800, -80)
        l.new(s_comb.outputs['Color'], sum_col.inputs[0]); l.new(e_vec.outputs['Vector'], sum_col.inputs[1])
        final_color = sum_col.outputs['Vector']

    l.new(final_color, bg.inputs['Color'])
    l.new(bg.outputs[0], out.inputs[0])
    world.cycles.sampling_method = 'NONE'
    world['Sun_disc'] = (
        'Camera-visible 0.53 deg Neckel & Labs (1994) limb-darkened solar disc '
        'and optional phase-illuminated Earth disc. No artificial sky fill.'
    )
    return world
