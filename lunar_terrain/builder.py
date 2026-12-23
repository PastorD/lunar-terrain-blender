"""Staged Blender construction: replace only tagged generated objects."""
import bpy, math, json, uuid
import numpy as np
from mathutils import Vector, Matrix
from .dem import TerrainDEM, status_text
from .surface import Surface, radial_mesh, rock_samples
from . import hapke, solar_disc, rocks, illumination, appearance

OWNER = '_lunar_owner'


def direction(azimuth, elevation):
    a, e = math.radians(azimuth), math.radians(elevation)
    return Vector((math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e)))


def remove_owned(owner, scene):
    for col in list(bpy.data.collections):
        if col.get(OWNER) == owner:
            for obj in list(col.objects):
                if obj.get(OWNER) != owner and scene.collection not in obj.users_collection:
                    scene.collection.objects.link(obj)
            for child in list(col.children):
                if child.get(OWNER) != owner and child.name not in scene.collection.children:
                    scene.collection.children.link(child)
    for o in list(bpy.data.objects):
        if o.get(OWNER) == owner:
            bpy.data.objects.remove(o, do_unlink=True)
    for c in list(bpy.data.collections):
        if c.get(OWNER) == owner:
            bpy.data.collections.remove(c)
    for container in (bpy.data.meshes, bpy.data.curves, bpy.data.cameras, bpy.data.lights, bpy.data.worlds, bpy.data.materials):
        for block in list(container):
            if block.get(OWNER) == owner and block.users == 0:
                container.remove(block)
    for _ in range(3):
        removed = False
        for block in list(bpy.data.node_groups):
            if block.get(OWNER) == owner and block.users == 0:
                bpy.data.node_groups.remove(block)
                removed = True
        if not removed:
            break
    # Text blocks can have a fake user even when no scene/editor references them.
    for block in list(bpy.data.texts):
        if block.get(OWNER) == owner:
            bpy.data.texts.remove(block, do_unlink=True)


def clear_scene(scene):
    p = scene.lunar_terrain
    ids = [c.get(OWNER) for c in scene.collection.children if c.get('_lunar_root')]
    if scene.world and scene.world.get(OWNER) in ids:
        scene.world = p.previous_world
    if scene.camera and scene.camera.get(OWNER) in ids:
        scene.camera = p.previous_camera
    for owner in ids:
        remove_owned(owner, scene)
    p.last_owner = ''
    p.status = 'Generated terrain cleared'


def _resolve_illumination_state(cfg):
    eph = None
    if getattr(cfg, 'illumination_mode', 'MANUAL') == 'EPHEMERIS':
        eph = illumination.ephemeris(cfg.utc_time, cfg.latitude, cfg.longitude)
        cfg.sun_azimuth = eph['sun_azimuth_deg']
        cfg.sun_elevation = eph['sun_elevation_deg']
        cfg.sun_diameter = eph['sun_diameter_deg']
        cfg.earth_azimuth = eph['earth_azimuth_deg']
        cfg.earth_elevation = eph['earth_elevation_deg']
        cfg.earth_phase = eph['earth_phase_deg']
        cfg.earth_diameter = eph['earth_diameter_deg']
    r_au = eph['sun_distance_au'] if eph else 1.0
    if getattr(cfg, 'radiometry_mode', 'ARTISTIC') == 'PHYSICAL':
        base_energy = 1.0 / (r_au * r_au)
        cfg.sun_energy = base_energy if cfg.sun_elevation > -0.5 * cfg.sun_diameter else 0.0
        cfg.exposure = illumination.ev100_to_blender_exposure(cfg.target_ev100, sun_energy=base_energy, sun_distance_au=r_au)
    return eph, r_au


def _sync_earthshine_lamp(owner, lights_col, sun, cfg, eph=None):
    earth = next((o for o in bpy.data.objects if o.get(OWNER) == owner and o.get('_lunar_light_role') == 'EARTHSHINE'), None)
    if not getattr(cfg, 'earthshine', False):
        if earth is not None:
            light_data = earth.data
            bpy.data.objects.remove(earth, do_unlink=True)
            if light_data and light_data.users == 0:
                bpy.data.lights.remove(light_data)
        return None
    if lights_col is None and sun is not None and sun.users_collection:
        lights_col = sun.users_collection[0]
    if earth is None and lights_col is not None:
        ld = bpy.data.lights.new('Lunar Earthshine', 'SUN')
        ld[OWNER] = owner
        earth = bpy.data.objects.new('Lunar Earthshine', ld)
        earth[OWNER] = owner
        earth['_lunar_light_role'] = 'EARTHSHINE'
        lights_col.objects.link(earth)
    if earth is not None:
        earth_az = float(getattr(cfg, 'earth_azimuth', 240.9))
        earth_el = float(getattr(cfg, 'earth_elevation', 45.25))
        earth_diam = float(getattr(cfg, 'earth_diameter', 1.90))
        earth_phase = float(getattr(cfg, 'earth_phase', 66.7))
        earth_dist = eph['earth_distance_km'] if eph else illumination.MEAN_EARTH_MOON_KM
        es = illumination.earthshine_flux(earth_phase, earth_dist)
        ref_sun_energy = cfg.sun_energy if cfg.sun_energy > 1e-6 else (1.0 if getattr(cfg, 'radiometry_mode', 'ARTISTIC') == 'PHYSICAL' else 3.8)
        earth.rotation_euler = direction(earth_az, earth_el).to_track_quat('Z', 'Y').to_euler()
        earth.data.angle = math.radians(earth_diam)
        earth.data.color = illumination.EARTHSHINE_REC709
        earth.data.energy = ref_sun_energy * es['ratio_to_1au_sun'] if earth_el > -0.5 * earth_diam else 0.0
    return earth


def apply_lighting(scene, cfg, materials_only=False):
    owner = scene.lunar_terrain.last_owner
    eph = None
    if not materials_only:
        eph, _ = _resolve_illumination_state(cfg)
    sun = None
    lights_col = None
    for o in list(bpy.data.objects):
        if o.get(OWNER) == owner and o.type == 'LIGHT' and o.data.type == 'SUN' and o.get('_lunar_light_role', 'SUN') == 'SUN':
            sun = o
            if o.users_collection:
                lights_col = o.users_collection[0]
            if not materials_only:
                o.rotation_euler = direction(cfg.sun_azimuth, cfg.sun_elevation).to_track_quat('Z', 'Y').to_euler()
                o.data.angle = math.radians(cfg.sun_diameter)
                o.data.energy = cfg.sun_energy
                illumination.configure_sun_limb_darkening(
                    o,
                    enabled=getattr(cfg, 'solar_limb_darkening', True),
                    warm_amo=(getattr(cfg, 'radiometry_mode', 'ARTISTIC') == 'PHYSICAL'),
                )
    earth = None
    if not materials_only and sun is not None:
        earth = _sync_earthshine_lamp(owner, lights_col, sun, cfg, eph=eph)

    for w in bpy.data.worlds:
        if not materials_only and w.get(OWNER) == owner and w.node_tree is not None:
            if sun is not None:
                solar_disc.add(w, sun, earth=earth)
            node = w.node_tree.nodes.get('SOLAR_DISPLAY_RADIANCE')
            if node:
                node.inputs[1].default_value = 1000.0 if cfg.visible_sun else 0.0

    replacement_group = None
    old_group_names = set()
    for mat in bpy.data.materials:
        if mat.get(OWNER) == owner and mat.node_tree is not None:
            n = mat.node_tree.nodes.get('HAPKE_CONTROLS')
            if n:
                if (mat.get('hapke_schema', 0) < hapke.SCHEMA or mat.get('surface_schema', 0) < hapke.SURFACE_SCHEMA) and sun is not None:
                    group = n.node_tree
                    if mat.get('hapke_schema', 0) < hapke.SCHEMA:
                        if group:
                            old_group_names.add(group.name)
                            for subn in group.nodes:
                                if subn.type == 'GROUP' and subn.node_tree is not None:
                                    old_group_names.add(subn.node_tree.name)
                        if replacement_group is None:
                            replacement_group = hapke.tag_group_hierarchy(hapke.build_group(sun), OWNER, owner)
                        group = replacement_group
                    rock = bool(mat.get('lunar_rock', 'fractures' in mat.name))
                    hapke.material(group, mat.name, rock, existing=mat)
                hapke.set_controls(mat, cfg)
    for _ in range(3):
        for gname in list(old_group_names):
            group = bpy.data.node_groups.get(gname)
            if group is None:
                old_group_names.discard(gname)
            elif group.users == 0 and group.get(OWNER) == owner:
                bpy.data.node_groups.remove(group)
                old_group_names.discard(gname)

    bands_rgb = appearance.current_bands_rgb(cfg)
    rad_report = illumination.radiometric_report(cfg, bands_rgb, eph=eph)
    phot_text = next((t for t in bpy.data.texts if t.get(OWNER) == owner and t.name.startswith('Lunar_photometry_report')), None)
    if phot_text is not None:
        phot_text.clear()
        phot_text.write(json.dumps(dict(bands_rgb=bands_rgb, radiometry=rad_report), indent=2))

    settings_keys = (
        'appearance', 'spectral_mode', 'single_scattering_albedo', 'phase_b', 'phase_c',
        'w_red', 'b_red', 'c_red', 'w_blue', 'b_blue', 'c_blue',
        'photometric_roughness', 'filling_factor', 'phase_function',
        'anisotropic_multiple_scattering', 'indirect_bounce', 'solar_limb_darkening',
        'illumination_mode', 'utc_time', 'radiometry_mode', 'target_ev100', 'earthshine',
        'shoe_amplitude', 'shoe_width', 'cboe_amplitude', 'cboe_width',
        'soil_tint', 'exposure', 'regolith_relief',
    )
    for o in scene.objects:
        if o.get(OWNER) == owner and 'generation_report' in o:
            o['appearance_settings'] = json.dumps({k: getattr(cfg, k) for k in settings_keys if hasattr(cfg, k)}, indent=2)
            o['illumination_report'] = json.dumps(rad_report, indent=2)
    bpy.context.view_layer.update()
    scene.view_settings.exposure = cfg.exposure
    if not materials_only:
        p = scene.lunar_terrain
        if eph is not None:
            p.sun_azimuth = cfg.sun_azimuth; p.sun_elevation = cfg.sun_elevation; p.sun_diameter = cfg.sun_diameter
            p.earth_azimuth = cfg.earth_azimuth; p.earth_elevation = cfg.earth_elevation
            p.earth_phase = cfg.earth_phase; p.earth_diameter = cfg.earth_diameter
        if getattr(cfg, 'radiometry_mode', 'ARTISTIC') == 'PHYSICAL':
            p.sun_energy = cfg.sun_energy; p.exposure = cfg.exposure


def upgrade_rocks(scene, cfg):
    """Update only owned, instanced prototypes using their original scene seed."""
    owner = scene.lunar_terrain.last_owner
    if not owner:
        raise ValueError('Build terrain or open an existing Lunar Terrain scene first')
    seed = scene.lunar_terrain.seed
    for o in scene.objects:
        if o.get(OWNER) == owner and 'generation_report' in o:
            seed = int(json.loads(o['generation_report']).get('seed', seed))
            break
    count = 0
    for col in bpy.data.collections:
        if col.get(OWNER) != owner or 'rock prototypes' not in col.name:
            continue
        template = next((o for o in col.objects if o.type == 'MESH' and o.get(OWNER) == owner), None)
        if template is None:
            continue
        existing = {o.get('lunar_prototype_index') for o in col.objects}
        for index in range(24, rocks.PROTOTYPE_COUNT):
            if index in existing:
                continue
            me = bpy.data.meshes.new(f'Fractured rock {index:02d}'); me[OWNER] = owner
            obj = bpy.data.objects.new(f'Rock {index:02d} | boulder', me); obj[OWNER] = owner
            obj['lunar_prototype_index'] = index; col.objects.link(obj)
            for material in template.data.materials:
                me.materials.append(material)
        for obj in col.objects:
            if obj.get(OWNER) != owner or obj.type != 'MESH':
                continue
            index = obj.get('lunar_prototype_index')
            if index is None:
                try:
                    index = int(obj.name.split(' | ', 1)[0].split()[-1])
                except ValueError:
                    continue
            if not 0 <= index < rocks.PROTOTYPE_COUNT:
                continue
            if obj.data.get('lunar_rock_schema', 0) < rocks.SCHEMA:
                rocks.populate_mesh(obj.data, seed, index)
                count += 1
            obj['lunar_prototype_index'] = index
    from .geology import select_rock_lod
    for obj in scene.objects:
        if obj.get(OWNER) != owner or obj.type != 'MESH':
            continue
        me = obj.data
        if not all(n in me.attributes for n in ('diameter', 'prototype')):
            continue
        d = np.empty(len(me.vertices), np.float32); me.attributes['diameter'].data.foreach_get('value', d)
        xyz = np.empty((len(d), 3), np.float32); me.vertices.foreach_get('co', xyz.ravel())
        idx = np.empty(len(d), np.int32); me.attributes['prototype'].data.foreach_get('value', idx)
        eye = np.asarray(scene.camera.location) if scene.camera else np.array([cfg.focus_x, cfg.focus_y, 0.0])
        tier = select_rock_lod(d, np.linalg.norm(xyz - eye, axis=1), getattr(cfg, 'large_rock_threshold', 1.0))
        me.attributes['prototype'].data.foreach_set('value', (idx % 12 + 12 * tier).astype(np.int32)); me.update()
    cfg.exposure = scene.view_settings.exposure
    apply_lighting(scene, cfg, materials_only=True)
    return count


class Build:
    def __init__(self, scene, cfg, cache_dir):
        self.scene, self.cfg, self.cache_dir = scene, cfg, cache_dir
        self.owner = uuid.uuid4().hex
        self.committed = False
        self.root = None
        self.surface = None
        self.stats = {}

    def tag(self, data):
        data[OWNER] = self.owner
        return data

    def collection(self, name, parent=None):
        c = self.tag(bpy.data.collections.new(name))
        if parent is not None:
            parent.children.link(c)
        return c

    def object(self, name, data, col):
        o = self.tag(bpy.data.objects.new(name, data))
        col.objects.link(o)
        if data is not None:
            self.tag(data)
        return o

    def camera(self, name, loc, heading, pitch, lens, col):
        o = self.object(name, bpy.data.cameras.new(name), col)
        o.location = loc
        o.rotation_euler = direction(heading, pitch).to_track_quat('-Z', 'Y').to_euler()
        o.data.lens = lens; o.data.sensor_width = 36; o.data.clip_start = 0.03; o.data.clip_end = 150000
        return o

    def abort(self):
        if not self.committed:
            remove_owned(self.owner, self.scene)

    def prototypes(self, material):
        col = self.collection('Lunar • rock prototypes (instanced)')
        for i in range(rocks.PROTOTYPE_COUNT):
            me = self.tag(bpy.data.meshes.new(f'Fractured rock {i:02d}'))
            rocks.populate_mesh(me, self.cfg.seed, i)
            o = self.object(f'Rock {i:02d} | ' + ('detailed', 'light', 'boulder')[i // 12], me, col)
            me.materials.append(material)
            o['lunar_prototype_index'] = i
            o['normalization'] = 'Unit equivalent projected diameter; instance scale is diameter in metres'
        return col

    def scatter(self, xyz, diameter, rotation, indices, prototypes, col):
        me = self.tag(bpy.data.meshes.new('Rock distribution points'))
        me.vertices.add(len(xyz)); me.vertices.foreach_set('co', xyz.ravel())
        for name, kind, values, field in [('diameter', 'FLOAT', diameter, 'value'), ('rotation', 'FLOAT_VECTOR', rotation, 'vector'), ('prototype', 'INT', indices, 'value')]:
            a = me.attributes.new(name, kind, 'POINT'); a.data.foreach_set(field, values.ravel())
        o = self.object('Lunar • angular rocks and fine fragments', me, col)
        ng = self.tag(bpy.data.node_groups.new('Lunar rock instancing', 'GeometryNodeTree'))
        for io in ('INPUT', 'OUTPUT'):
            ng.interface.new_socket(name='Geometry', in_out=io, socket_type='NodeSocketGeometry')
        n, l = ng.nodes, ng.links
        inp = n.new('NodeGroupInput'); out = n.new('NodeGroupOutput'); inp.location = (-600, 150); out.location = (400, 150)
        ci = n.new('GeometryNodeCollectionInfo'); ci.location = (-600, -40)
        ci.inputs['Collection'].default_value = prototypes; ci.inputs['Separate Children'].default_value = True; ci.inputs['Reset Children'].default_value = True
        inst = n.new('GeometryNodeInstanceOnPoints'); inst.location = (100, 150); inst.inputs['Pick Instance'].default_value = True
        l.new(inp.outputs['Geometry'], inst.inputs['Points']); l.new(ci.outputs['Instances'], inst.inputs['Instance'])
        for i, (name, typ, socket) in enumerate([('diameter', 'FLOAT', 'Scale'), ('rotation', 'FLOAT_VECTOR', 'Rotation'), ('prototype', 'INT', 'Instance Index')]):
            a = n.new('GeometryNodeInputNamedAttribute'); a.data_type = typ; a.inputs['Name'].default_value = name; a.location = (-280, -100 - i * 150)
            l.new(a.outputs['Attribute'], inst.inputs[socket])
        l.new(inst.outputs['Instances'], out.inputs['Geometry'])
        o.modifiers.new('Instances (editable point attributes)', 'NODES').node_group = ng
        o['instances'] = len(xyz)
        return o

    def steps(self):
        try:
            cfg, scene = self.cfg, self.scene
            eph, _ = _resolve_illumination_state(cfg)
            self.root = self.collection('Lunar Terrain • generating', scene.collection); self.root['_lunar_root'] = True
            yield 'Reading real lunar DEMs'
            dem = TerrainDEM(cfg.latitude, cfg.longitude, self.cache_dir, cfg.custom_dem)
            self.surface = surface = Surface(dem, cfg)
            self.stats['dem_sources_at_origin'] = dem.description()
            self.stats['warnings'] = dem.warnings
            self.stats['dem_resolution'] = dem.resolution_report(cfg.outer_radius, cfg.focus_x, cfg.focus_y)
            yield from surface.prepare()
            g = radial_mesh(surface, cfg)
            while True:
                try:
                    yield next(g)
                except StopIteration as e:
                    vertices, faces, lod = e.value
                    break
            me = self.tag(bpy.data.meshes.new('Joined multiresolution lunar surface'))
            me.vertices.add(len(vertices)); me.vertices.foreach_set('co', vertices.ravel())
            me.loops.add(faces.size); me.loops.foreach_set('vertex_index', faces.ravel()); me.polygons.add(len(faces))
            me.polygons.foreach_set('loop_start', np.arange(len(faces), dtype=np.int32) * 3)
            me.polygons.foreach_set('loop_total', np.full(len(faces), 3, np.int32))
            me.polygons.foreach_set('use_smooth', np.ones(len(faces), bool))
            a = me.attributes.new('lod_band', 'INT', 'POINT'); a.data.foreach_set('value', lod); me.update()
            ground = self.object('Lunar • real DEM + synthetic regolith', me, self.collection('01 • Continuous terrain', self.root))
            self.stats.update(
                vertices=len(vertices), triangles=len(faces), craters=surface.crater_count,
                artist_micro_craters=surface.micro_crater_count, latitude=cfg.latitude,
                longitude_east=cfg.longitude % 360, origin_elevation_m=dem.h0,
                near_spacing_m=cfg.mesh_spacing, outer_radius_m=cfg.outer_radius,
                seed=cfg.seed, detail_focus_xy_m=[cfg.focus_x, cfg.focus_y],
            )
            self.stats['geology_model'] = surface.population_report
            cat = self.tag(bpy.data.texts.new('Lunar_crater_catalog.json'))
            cat.write(json.dumps(dict(**surface.population_report, craters=surface.crater_rows), indent=2))
            self.stats['crater_catalog_text'] = cat.name
            del vertices, faces, lod

            yield 'Building spectral Hapke regolith and lunar illumination'
            lights = self.collection('03 • Sun and cameras', self.root)
            sun = self.object('Lunar Sun', bpy.data.lights.new('Lunar Sun', 'SUN'), lights)
            sun['_lunar_light_role'] = 'SUN'
            sun.rotation_euler = direction(cfg.sun_azimuth, cfg.sun_elevation).to_track_quat('Z', 'Y').to_euler()
            sun.data.energy = cfg.sun_energy
            sun.data.angle = math.radians(cfg.sun_diameter)
            illumination.configure_sun_limb_darkening(
                sun,
                enabled=getattr(cfg, 'solar_limb_darkening', True),
                warm_amo=(getattr(cfg, 'radiometry_mode', 'ARTISTIC') == 'PHYSICAL'),
            )
            earth = _sync_earthshine_lamp(self.owner, lights, sun, cfg, eph=eph)

            group = hapke.tag_group_hierarchy(hapke.build_group(sun), OWNER, self.owner)
            soil = self.tag(hapke.material(group, 'Lunar • granular regolith'))
            rock = self.tag(hapke.material(group, 'Lunar • dust-coated fractures', True))
            for mat in (soil, rock):
                hapke.set_controls(mat, cfg)
            me.materials.append(soil)
            ground['coordinate_frame'] = 'Metres; +X east, +Y north, +Z up at the selected location'
            ground['sub_DEM_detail'] = 'Synthetic age-dependent CE6 SFD analogue; see generation_report and Lunar_crater_catalog.json'

            bands_rgb = appearance.current_bands_rgb(cfg)
            rad_report = illumination.radiometric_report(cfg, bands_rgb, eph=eph)
            self.stats['illumination_model'] = rad_report
            phot = self.tag(bpy.data.texts.new('Lunar_photometry_report.json'))
            phot.write(json.dumps(dict(
                hapke_schema=hapke.SCHEMA,
                spectral_mode=getattr(cfg, 'spectral_mode', 'MONOCHROME'),
                provenance=getattr(cfg, 'photometry_provenance', ''),
                bands_rgb=bands_rgb,
                radiometry=rad_report,
            ), indent=2))
            self.stats['photometry_report_text'] = phot.name

            yield 'Constructing angular rock prototypes'
            prototypes = self.prototypes(rock)
            xyz, diam, rot, index, stats = rock_samples(surface, cfg)
            self.scatter(xyz, diam, rot, index, prototypes, self.collection('02 • Rock field', self.root))
            self.stats.update(
                rocks=len(xyz), rock_coverage_k=surface.geology['k'], rock_zones=stats,
                rock_lod_counts={name: int(np.sum(index // 12 == i)) for i, name in enumerate(('medium', 'small_or_far', 'large_boulder'))},
            )
            del xyz, diam, rot, index

            yield 'Placing camera and optional outpost'
            camera = self.camera('Lunar • surface camera', (0, 0, float(surface.height(0, 0)) + cfg.camera_height), cfg.camera_heading, cfg.camera_pitch, cfg.camera_lens, lights)
            if cfg.focus_camera_matrix:
                camera.matrix_world = Matrix(cfg.focus_camera_matrix)
                camera.data.lens = cfg.focus_camera_lens
            self.camera('Lunar • look at Sun', (0, 0, float(surface.height(0, 0)) + cfg.camera_height), cfg.sun_azimuth, cfg.sun_elevation, 100, lights)
            if earth is not None and getattr(cfg, 'earth_elevation', -10.0) > 0.0:
                self.camera('Lunar • look at Earth', (0, 0, float(surface.height(0, 0)) + cfg.camera_height), cfg.earth_azimuth, cfg.earth_elevation, 85, lights)
            if cfg.include_outpost:
                from . import outpost
                col = self.collection('04 • Concept rover and moon base', self.root)
                containers = [bpy.data.objects, bpy.data.meshes, bpy.data.curves, bpy.data.materials]
                before = [set(c) for c in containers]
                try:
                    outpost.materials(); outpost.rover(col, surface); outpost.base(col, surface); outpost.astronaut(col, surface, 0, 16)
                finally:
                    for container, old in zip(containers, before):
                        for block in set(container) - old:
                            self.tag(block)
                oc = self.camera('Lunar • outpost camera', (13, -43, float(surface.height(13, -43)) + 3.2), 350, 0.5, 36, lights)
                if cfg.focus_mode == 'AUTO':
                    camera = oc

            world = self.tag(bpy.data.worlds.new('Lunar • vacuum and visible solar disc'))
            solar_disc.add(world, sun, earth=earth)
            world.node_tree.nodes['SOLAR_DISPLAY_RADIANCE'].inputs[1].default_value = 1000.0 if cfg.visible_sun else 0.0
            anchor = self.object('Lunar location • metadata', None, self.root)
            anchor.empty_display_type = 'PLAIN_AXES'; anchor.empty_display_size = 2
            anchor['generation_report'] = json.dumps(self.stats, indent=2)
            anchor['illumination_report'] = json.dumps(rad_report, indent=2)
            anchor['settings'] = json.dumps(vars(cfg), indent=2)
            ground['dem_sources'] = json.dumps(self.stats['dem_sources_at_origin'])

            yield 'Committing completed terrain'
            previous = [c.get(OWNER) for c in scene.collection.children if c != self.root and c.get('_lunar_root')]
            if not previous:
                scene.lunar_terrain.previous_camera = scene.camera
                scene.lunar_terrain.previous_world = scene.world
            if cfg.setup_scene:
                scene.camera = camera; scene.world = world; scene.render.engine = 'CYCLES'
                scene.cycles.samples = cfg.samples; scene.cycles.use_denoising = True
                scene.cycles.diffuse_bounces = max(getattr(scene.cycles, 'diffuse_bounces', 4), 4)
                scene.cycles.max_bounces = max(getattr(scene.cycles, 'max_bounces', 8), 8)
                scene.view_settings.view_transform = 'AgX'; scene.view_settings.look = 'AgX - Medium High Contrast'
                scene.view_settings.exposure = cfg.exposure
                scene.render.resolution_x = 1600; scene.render.resolution_y = 1200; scene.render.resolution_percentage = 100
                scene.unit_settings.system = 'METRIC'; scene.unit_settings.scale_length = 1
            else:
                if scene.camera and scene.camera.get(OWNER) in previous:
                    scene.camera = camera
                if scene.world and scene.world.get(OWNER) in previous:
                    scene.world = world

            p = scene.lunar_terrain
            if eph is not None:
                p.sun_azimuth = cfg.sun_azimuth; p.sun_elevation = cfg.sun_elevation; p.sun_diameter = cfg.sun_diameter
                p.earth_azimuth = cfg.earth_azimuth; p.earth_elevation = cfg.earth_elevation
                p.earth_phase = cfg.earth_phase; p.earth_diameter = cfg.earth_diameter
            if getattr(cfg, 'radiometry_mode', 'ARTISTIC') == 'PHYSICAL':
                p.sun_energy = cfg.sun_energy; p.exposure = cfg.exposure
            p.last_owner = self.owner
            self.root.name = f'Lunar Terrain • {cfg.latitude:.4f}, {cfg.longitude % 360:.4f} E'
            p.stats = json.dumps(self.stats)
            p.dem_status = status_text(self.stats['dem_resolution'])
            p.dem_report = json.dumps(self.stats['dem_resolution'])
            for old in previous:
                remove_owned(old, scene)
            self.committed = True
            p.status = f"Ready: {self.stats['triangles']:,} triangles, {self.stats['rocks']:,} rocks"
            for screen in bpy.data.screens:
                for area in screen.areas:
                    if area.type == 'VIEW_3D':
                        area.spaces.active.clip_end = 150000; area.spaces.active.show_region_ui = True
                        if cfg.setup_scene:
                            area.spaces.active.region_3d.view_perspective = 'CAMERA'
            yield p.status
        finally:
            if not self.committed:
                self.abort()
