"""Build and render real-DEM CPU Cycles examples of v1.8 spectral Hapke illumination.

Produces in build/hapke-release/:
- Apollo17_DownSun_Opposition.png: Historical Apollo 17 landing ephemeris
  (1972-12-11T19:54:57Z) with exact 7-band LROC WAC spectral photometry looking
  down-Sun into the opposition surge.
- Apollo17_CrossSun_Phase.png: Same untouched scene & material viewed oblique to
  the Sun, demonstrating physical lunar phase reddening and secondary shadow bounce.
- SouthPole_Grazing_PSR_Bounce.png: Connecting Ridge / South Pole 2 m DEM with
  60-68S LROC 7-band highland median, Neckel & Labs limb-darkened 1.6-deg grazing
  Sun, and secondary bounce inside shadowed polar depressions.
- Apollo17_Hapke_1_8.blend & Hapke_Example_Report.json.
"""
from pathlib import Path
import json
import math
import os
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import bpy
from mathutils import Vector
import lunar_terrain as addon
from lunar_terrain import builder


def _configure_cycles(scene, samples=36, width=1024, height=640):
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = samples
    scene.cycles.max_bounces = 4
    scene.cycles.diffuse_bounces = 4
    scene.render.threads_mode = 'FIXED'
    scene.render.threads = 8
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'


def _aim_camera(cam, origin_xy, z_ground, heading_deg, pitch_deg, height_m=1.8, lens_mm=32.0):
    cam.location = (origin_xy[0], origin_xy[1], z_ground + height_m)
    hr = math.radians(heading_deg)
    pr = math.radians(pitch_deg)
    forward = Vector((math.sin(hr) * math.cos(pr), math.cos(hr) * math.cos(pr), math.sin(pr)))
    cam.rotation_euler = forward.to_track_quat('-Z', 'Y').to_euler()
    cam.data.lens = lens_mm
    cam.data.clip_end = 160000.0


def run():
    out = ROOT / 'build/hapke-release'
    out.mkdir(parents=True, exist_ok=True)

    # 1. Apollo 17 Historical Ephemeris: Down-Sun Opposition vs Oblique Cross-Sun Phase
    bpy.ops.wm.read_factory_settings(use_empty=True)
    addon.register()
    s = bpy.context.scene
    p = s.lunar_terrain
    p.site = 'APOLLO17'
    assert bpy.ops.lunar.apply_preset() == {'FINISHED'}
    p.appearance = 'LROC_SPECTRAL'
    assert bpy.ops.lunar.apply_appearance() == {'FINISHED'}
    p.illumination_mode = 'EPHEMERIS'
    p.utc_time = '1972-12-11T19:54:57Z'
    p.solar_limb_darkening = True
    p.indirect_bounce = True
    p.earthshine = True
    p.visible_sun = True
    p.download_first = False
    p.outer_radius = 18000.0
    p.detail_radius = 24.0
    p.mesh_spacing = 0.16
    p.seed = 171972
    p.samples = 36
    p.micro_density = 10.0
    p.micro_craters = 0.3
    p.include_outpost = False
    assert bpy.ops.lunar.build() == {'FINISHED'}

    _configure_cycles(s, samples=36, width=1024, height=640)
    apollo_stats = json.loads(p.stats)
    apollo_illum = apollo_stats['illumination_model']
    eph_a17 = apollo_illum['ephemeris']
    sun_az = eph_a17['sun_azimuth_deg']  # ~95.9 deg (eastern morning Sun)
    apollo_prov = p.photometry_provenance

    base_cam = s.camera
    z0 = base_cam.location.z - p.camera_height

    # Camera 1: Down-Sun opposition view (anti-solar point inside lower frame!)
    opp_cam = bpy.data.objects.new('Lunar • down-Sun opposition', bpy.data.cameras.new('Down-Sun lens'))
    s.collection.objects.link(opp_cam)
    opp_cam['example_only'] = True
    _aim_camera(opp_cam, (0.0, 0.0), z0, heading_deg=(sun_az + 180.0) % 360.0, pitch_deg=-13.5, height_m=1.9, lens_mm=28.0)

    # Camera 2: Cross-Sun oblique view (phase ~ 75 deg, crisp massif & boulder shadows + secondary bounce)
    cross_cam = bpy.data.objects.new('Lunar • cross-Sun oblique', bpy.data.cameras.new('Cross-Sun lens'))
    s.collection.objects.link(cross_cam)
    cross_cam['example_only'] = True
    _aim_camera(cross_cam, (0.0, 0.0), z0, heading_deg=(sun_az - 68.0) % 360.0, pitch_deg=-8.0, height_m=1.9, lens_mm=32.0)

    s.camera = opp_cam
    s.render.filepath = str(out / 'Apollo17_DownSun_Opposition.png')
    bpy.ops.render.render(write_still=True)

    s.camera = cross_cam
    s.render.filepath = str(out / 'Apollo17_CrossSun_Phase.png')
    bpy.ops.render.render(write_still=True)

    s.camera = base_cam
    s.render.filepath = '//Apollo17_CrossSun_Phase.png'
    note = bpy.data.texts.new('START_HERE.md')
    note.write(
        'Apollo 17 — Spectral Hapke (2012) Illumination, Lunar Terrain 1.8.0\n\n'
        'Exact LROC WAC 7-band (643/566/415 nm -> CIE 1931 Linear Rec.709) photometry\n'
        'at the Apollo 17 touchdown UTC ephemeris (1972-12-11T19:54:57Z).\n'
        'Switch active camera between:\n'
        '- Lunar • down-Sun opposition (anti-solar shadow-hiding surge)\n'
        '- Lunar • cross-Sun oblique (phase reddening & secondary shadow bounce)\n'
        'Model: https://github.com/PastorD/lunar-terrain-blender/blob/hapke-illumination/docs/Hapke_Illumination.md\n'
    )
    bpy.ops.wm.save_as_mainfile(filepath=str(out / 'Apollo17_Hapke_1_8.blend'), compress=True)

    # 2. Lunar South Pole (Connecting Ridge): Grazing Limb-Darkened Sun & PSR Secondary Bounce
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if not hasattr(bpy.types.Scene, 'lunar_terrain'):
        addon.register()
    s2 = bpy.context.scene
    p2 = s2.lunar_terrain
    p2.site = 'SOUTH'
    assert bpy.ops.lunar.apply_preset() == {'FINISHED'}
    p2.appearance = 'POLAR_HIGHLAND'
    assert bpy.ops.lunar.apply_appearance() == {'FINISHED'}
    p2.illumination_mode = 'MANUAL'
    p2.sun_elevation = 1.8
    p2.sun_azimuth = 58.0
    p2.solar_limb_darkening = True
    p2.indirect_bounce = True
    p2.earthshine = True
    p2.earth_elevation = 5.2
    p2.earth_azimuth = 0.0
    p2.earth_phase = 55.0
    p2.exposure = 4.6
    p2.download_first = False
    p2.outer_radius = 16000.0
    p2.detail_radius = 24.0
    p2.mesh_spacing = 0.18
    p2.seed = 89460
    p2.samples = 36
    p2.micro_density = 8.0
    p2.micro_craters = 0.35
    assert bpy.ops.lunar.build() == {'FINISHED'}

    _configure_cycles(s2, samples=36, width=1024, height=640)
    polar_stats = json.loads(p2.stats)
    polar_illum = polar_stats['illumination_model']
    polar_prov = p2.photometry_provenance
    s2.render.filepath = str(out / 'SouthPole_Grazing_PSR_Bounce.png')
    bpy.ops.render.render(write_still=True)

    report = dict(
        blender=bpy.app.version_string,
        version='1.8.0',
        apollo17=dict(
            utc=eph_a17['utc'],
            sun_azimuth_deg=eph_a17['sun_azimuth_deg'],
            sun_elevation_deg=eph_a17['sun_elevation_deg'],
            earth_elevation_deg=eph_a17['earth_elevation_deg'],
            radiometry=apollo_illum,
            photometry_provenance=apollo_prov,
        ),
        south_pole=dict(
            sun_elevation_deg=p2.sun_elevation,
            earth_elevation_deg=p2.earth_elevation,
            radiometry=polar_illum,
            photometry_provenance=polar_prov,
        ),
    )
    (out / 'Hapke_Example_Report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print('HAPKE EXAMPLES COMPLETE', json.dumps(report['apollo17']['radiometry']), flush=True)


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
