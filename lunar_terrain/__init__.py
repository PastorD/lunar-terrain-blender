"""Lunar Terrain: real DEMs, spatial LOD, surface analogues and spectral Hapke lighting."""
# Extension metadata lives in blender_manifest.toml.
import bpy, traceback, json
from pathlib import Path
from types import SimpleNamespace
from bpy.props import FloatProperty, IntProperty, BoolProperty, StringProperty, EnumProperty, PointerProperty, FloatVectorProperty
from bpy_extras.io_utils import ImportHelper
from . import dem, builder, appearance, catalog, sites, geology, illumination, hapke_osl

_active_job = None
FIELDS = (
    'appearance spectral_mode regolith_relief phase_b phase_c '
    'w_red b_red c_red shoe_amplitude_red shoe_width_red '
    'w_blue b_blue c_blue shoe_amplitude_blue shoe_width_blue '
    'photometric_roughness filling_factor phase_function '
    'anisotropic_multiple_scattering indirect_bounce photometry_provenance '
    'shoe_amplitude shoe_width cboe_amplitude cboe_width '
    'soil_tint albedo_variation rock_albedo_ratio '
    'latitude longitude custom_dem outer_radius detail_radius mesh_spacing focus_mode curvature seed '
    'rock_coverage min_rock micro_density max_rocks crater_density micro_craters crater_depth roughness '
    'illumination_mode utc_time radiometry_mode target_ev100 solar_limb_darkening '
    'sun_azimuth sun_elevation sun_diameter sun_energy visible_sun '
    'earthshine earth_azimuth earth_elevation earth_phase earth_diameter '
    'opposition single_scattering_albedo exposure '
    'camera_height camera_heading camera_pitch camera_lens include_outpost setup_scene samples '
    'native_radius dem_budget_mb'
).split()
FIELDS += ('geology_mode surface_age_myr terrain_class degradation_scale rock_density_mode max_rock crater_rock_coupling large_rock_threshold').split()

MISSION_UTC_DEFAULTS = {
    'APOLLO17': '1972-12-11T19:54:57Z',
    'CE6': '2024-06-01T22:23:00Z',
    'BLUEGHOST': '2025-03-02T08:34:00Z',
    'CH3': '2023-08-23T12:33:00Z',
    'SOUTH': '2027-01-10T12:00:00Z',
    'MOONBASE': '2027-01-10T12:00:00Z',
    'VIPER': '2027-01-10T12:00:00Z',
    'NOBILE2': '2027-01-10T12:00:00Z',
    'MALAPERT': '2027-01-10T12:00:00Z',
}


def cache_path():
    if __package__.startswith('bl_ext.'):
        return bpy.utils.extension_path_user(__package__, path='dem_cache', create=True)
    return bpy.utils.user_resource('DATAFILES', path='lunar_terrain/dem_cache', create=True)


def snapshot(p):
    v = {k: getattr(p, k) for k in FIELDS}
    v['soil_tint'] = list(p.soil_tint)
    v['rock_coverage'] /= 100
    v['custom_dem'] = bpy.path.abspath(p.custom_dem) if p.custom_dem else ''
    if p.outer_radius < 1.8 * p.detail_radius:
        raise ValueError('Terrain radius must be at least 1.8 times near detail radius')
    v['focus_x'], v['focus_y'] = (13.0, -43.0) if p.include_outpost and p.focus_mode == 'AUTO' else (0.0, 0.0)
    v['focus_camera_matrix'] = []
    v['focus_camera_lens'] = p.camera_lens
    if p.focus_mode == 'CAMERA':
        c = p.id_data.camera
        if c is None or c.data.type != 'PERSP':
            raise ValueError('Active-camera focus needs an active perspective camera')
        v['focus_x'], v['focus_y'] = float(c.matrix_world.translation.x), float(c.matrix_world.translation.y)
        if max(abs(v['focus_x']), abs(v['focus_y'])) > 50000:
            raise ValueError('Active camera must be within 50 km of the location origin')
        v['focus_camera_matrix'] = [list(row) for row in c.matrix_world]
        v['focus_camera_lens'] = c.data.lens
    return SimpleNamespace(**v)


def location_changed(self, context):
    self.dem_status = 'Location changed; inspect cache or rebuild'
    self.dem_report = '{}'
    self.dem_download_report = '{}'
    self.download_status = ''


class LUNAR_PG_settings(bpy.types.PropertyGroup):
    site: EnumProperty(
        name='Location preset',
        items=[
            ('APOLLO17', 'Apollo 17 / Taurus–Littrow', 'LROC NAC 2 m native grid available; Apollo-style surface'),
            ('SOUTH', 'South pole / Connecting Ridge', 'LROC NAC 2 m where valid, adjusted LOLA 5 m and coarser context'),
            ('CE6', 'Chang’e-6 / Apollo basin', 'LROC NAC 4 m native grid available and published analogue abundance'),
            ('BLUEGHOST', 'Blue Ghost 1 / Mare Crisium', 'LROC NAC 3 m grid; cool reference appearance, low Sun and a view toward the shadow direction'),
            ('CH3', 'Chandrayaan-3 / Shiv Shakti', 'LROC NAC 3 m grid; neutral Pragyan NavCam appearance, sparse fragments and rover-height framing'),
        ] + [(key, v['name'], v['role']) for key, v in sites.POLAR_SITES.items()],
        default='APOLLO17',
    )
    latitude: FloatProperty(name='Latitude', description='Planetocentric degrees; north positive', default=20.1908, min=-90, max=90, precision=5, update=location_changed)
    longitude: FloatProperty(name='Longitude E', description='East-positive degrees; negative west longitudes accepted', default=30.7717, min=-360, max=360, precision=5, update=location_changed)
    custom_dem: StringProperty(name='Extra DEM pack', description='Optional georeferenced .npz from the supplied converter', subtype='FILE_PATH')
    download_first: BoolProperty(name='Download finer DEM before building', default=True, description='Finest supported native grid near the detail focus; respects Blender Allow Online Access and download budget')
    native_radius: FloatProperty(name='Native DEM radius', description='Finest supported DEM grid within this radius of the detail focus; distant terrain retains coarser context', default=2000, min=100, max=50000, subtype='DISTANCE', unit='LENGTH')
    dem_budget_mb: IntProperty(name='Download budget (MiB)', description='Maximum elevation transfer per operation; a JAXA tile may require 32 MiB', default=1024, min=16, max=32768)
    dem_report: StringProperty(default='{}')
    dem_download_report: StringProperty(default='{}')
    download_status: StringProperty(default='')
    outer_radius: FloatProperty(name='Terrain radius', default=20000, min=100, max=50000, subtype='DISTANCE', unit='LENGTH')
    detail_radius: FloatProperty(name='Near detail radius', default=30, min=10, max=150, subtype='DISTANCE', unit='LENGTH')
    mesh_spacing: FloatProperty(name='Near mesh spacing', description='Geometry posting, not measured DEM resolution', default=0.10, min=0.06, max=2, subtype='DISTANCE', unit='LENGTH', precision=3)
    focus_mode: EnumProperty(name='Near detail focus', items=[('AUTO', 'Automatic', 'Surface camera or optional outpost camera'), ('LOCATION', 'Location origin', 'Fine terrain at local X=0, Y=0'), ('CAMERA', 'Active camera', 'Retain the active camera view and build fine terrain below it')], default='AUTO')
    curvature: BoolProperty(name='Lunar curvature', default=True)
    seed: IntProperty(name='Random seed', default=170017, min=0, max=2147480000)
    geology_mode: EnumProperty(name='Crater age source', items=[('AUTO', 'Location prior', 'Use regional age and diffusion analogue at the actual detail focus'), ('MANUAL', 'Custom surface age', 'Specify exposure/resurfacing age and substrate analogue')], default='AUTO')
    surface_age_myr: FloatProperty(name='Surface age (Myr)', description='Maximum crater age, NOT the age of every crater; 1000 Myr = 1 Ga', default=3750, min=0, max=4500, precision=2)
    terrain_class: EnumProperty(name='Diffusion analogue', items=[('MARE', 'Mare / Apollo 15', 'Zhang et al. 2026 Apollo 15 parameters'), ('HIGHLAND', 'Highlands / Apollo 16', 'Zhang et al. 2026 Apollo 16 parameters'), ('CE6', 'Chang’e-6', 'Zhang et al. 2026 Chang’e-6 parameters')], default='MARE')
    degradation_scale: FloatProperty(name='Diffusion rate multiplier', description='Sensitivity control; the published 50–500 m fit is extrapolated for metre craters', default=1, min=0.1, max=5)
    rock_density_mode: EnumProperty(name='Rock density source', items=[('AUTO', 'Location prior', 'CE6 measured abundance; other presets explicitly use analogues or photographic priors'), ('MANUAL', 'Custom area abundance', 'Set k from a local measured CFA fit or chosen target')], default='AUTO')
    rock_coverage: FloatProperty(name='Rock area k (%)', description='Total projected-area parameter, not number per m²; zero always disables modelled rocks', default=1, min=0, max=5, precision=3)
    min_rock: FloatProperty(name='Smallest rock', default=0.025, min=0.01, max=0.19, subtype='DISTANCE', unit='LENGTH', precision=3)
    max_rock: FloatProperty(name='Largest rock', description='Upper cut-off; a statistical model may draw no rocks this large', default=5, min=0.2, max=20, subtype='DISTANCE', unit='LENGTH')
    crater_rock_coupling: FloatProperty(name='Rim / ejecta concentration', description='Redistribute fixed area-wide counts toward fresh crater rims; zero gives uniform positions', default=1, min=0, max=2)
    large_rock_threshold: FloatProperty(name='Boulder detail from', description='Extra joint and spall geometry above this diameter when angular size exceeds 3 mrad', default=1, min=0.3, max=5, subtype='DISTANCE', unit='LENGTH')
    micro_density: FloatProperty(name='Fine fragments / m²', description='Artist-authored 5–25 mm fragments within 20 m; separate from measured analogue', default=20, min=0, max=150)
    max_rocks: IntProperty(name='Instance cap', default=200000, min=1000, max=1000000)
    crater_density: FloatProperty(name='Crater abundance multiplier', description='CE6 survivor counts corrected for local residence time; 1 is the analogue model, not a measured local population', default=1, min=0, max=2)
    micro_craters: FloatProperty(name='Small craterlets / m²', description='Artistic 0.20–0.52 m pits, below catalogue completeness; 0 disables', default=0.8, min=0, max=2)
    crater_depth: FloatProperty(name='Relief multiplier (artistic)', description='Post-diffusion depth scale; use 1 for model depths, use age/rate controls for physical degradation', default=1, min=0.1, max=1.5)
    roughness: FloatProperty(name='Fine ground relief', default=1, min=0, max=3)

    # Illumination, ephemeris, radiometry & Earthshine
    illumination_mode: EnumProperty(
        name='Sun & Earth source',
        items=[
            ('MANUAL', 'Manual angles', 'Art-directed Sun (and optional Earth) azimuth and elevation'),
            ('EPHEMERIS', 'UTC ephemeris', 'Compute selenographic Sun and Earth azimuth, elevation, angular size and phase from UTC'),
        ],
        default='MANUAL',
    )
    utc_time: StringProperty(name='UTC timestamp', description='ISO-8601 UTC date-time, e.g. 1972-12-11T19:54:57Z', default='1972-12-11T19:54:57Z')
    radiometry_mode: EnumProperty(
        name='Radiometric scale',
        items=[
            ('ARTISTIC', 'Reference display exposure', 'Art-directed Sun strength and display exposure stops'),
            ('PHYSICAL', 'Physical luminance / EV100', 'Unit 1-AU solar irradiance (EXR = I/(pi*F)) and ISO-100 photographic EV100 exposure (Wagner & Robinson 2025)'),
        ],
        default='ARTISTIC',
    )
    target_ev100: FloatProperty(name='Camera EV100', description='Photographic ISO-100 Exposure Value (EV 13-14 sunlit Apollo, EV 12 polar sunlit, EV 3-8 summer PSR, EV 1 Earthshine)', default=13.0, min=-4.0, max=18.0, precision=2)
    solar_limb_darkening: BoolProperty(name='Solar limb darkening', description='Neckel & Labs (1994) wavelength-dependent photospheric limb darkening across penumbrae and solar disc', default=True)
    sun_azimuth: FloatProperty(name='Sun azimuth', description='Clockwise from north toward east, degrees', default=300, min=0, max=360)
    sun_elevation: FloatProperty(name='Sun elevation', description='Elevation above local spherical horizon, degrees', default=18, min=-10, max=90)
    sun_diameter: FloatProperty(name='Sun diameter (°)', default=0.53, min=0.05, max=2, precision=3)
    sun_energy: FloatProperty(name='Sun strength', default=3.8, min=0, max=30)
    visible_sun: BoolProperty(name='Camera-visible Sun', default=True)
    earthshine: BoolProperty(name='Earthshine', description='Add Glenar et al. (2019) ~1.9° Earthshine source and camera-visible phase-lit Earth disc', default=False)
    earth_azimuth: FloatProperty(name='Earth azimuth', default=240.9, min=0, max=360)
    earth_elevation: FloatProperty(name='Earth elevation', default=45.25, min=-90, max=90)
    earth_phase: FloatProperty(name='Earth phase (°)', description='0° = full Earth (~10.8 lx), 180° = new Earth', default=66.7, min=0, max=180)
    earth_diameter: FloatProperty(name='Earth diameter (°)', default=1.90, min=1.5, max=2.2, precision=3)

    # Spectral & Hapke (2012) photometric controls
    opposition: FloatProperty(name='Opposition effect', description='Strength of Hapke shadow-hiding and coherent-backscatter surges', default=1, min=0, max=1)
    indirect_bounce: BoolProperty(name='Secondary PSR & shadow bounce', description='Enable 5-ray solar-disc raycast umbra hemispherical Hapke + Oren-Nayar reflectance for crater shadows, PSRs, Earthshine and rover lights', default=True)
    spectral_mode: EnumProperty(
        name='Spectral mode',
        items=[
            ('SPECTRAL', '3-band Spectral (CIE Rec.709)', 'Evaluate 643/566/415 nm Hapke channels with CIE 1931 Linear Rec.709 conversion and physical lunar phase reddening'),
            ('MONOCHROME', 'Single-band 566 nm + tint', 'Evaluate 566 nm Hapke reflectance scaled by artistic soil tint'),
        ],
        default='MONOCHROME',
    )
    appearance: EnumProperty(
        name='Reference appearance',
        items=[
            ('APOLLO', 'Apollo references', 'Neutral and brighter; Apollo 17 regional prior'),
            ('CHANGE', 'Chang’e references', 'Warm and darker; Chang’e-6 regional prior'),
            ('BLUEGHOST', 'Blue Ghost references', 'Cool, bright regolith and deep shadows; Mare Crisium regional prior with artistic colour balance'),
            ('CH3', 'Chandrayaan-3 / Pragyan NavCam', 'Neutral grayscale surface references and local regional Hapke prior'),
            ('LROC_SPECTRAL', 'Calibrated LROC 3-band Spectral', 'Un-tinted CIE Rec.709 color and phase reddening from local LROC WAC 643/566/415 nm Hapke maps'),
            ('POLAR_HIGHLAND', 'Polar Highland 7-band (60°–68°S)', 'Calibrated anorthositic south-polar highland median from 1,496 LROC WAC tiles'),
            ('CE3_INSITU', 'Chang’e-3 Yutu PCAM In-Situ', 'Jin et al. (2015) / Xu et al. (2022) in-situ mare RGB phase curve with active CBOE + SHOE'),
            ('CE4_INSITU', 'Chang’e-4 Yutu-2 VNIS In-Situ', 'Lin et al. (2020) / Yang et al. (2020) in-situ SPA Legendre phase function and porosity φ=0.18'),
            ('CE5_INSITU', 'Chang’e-5 LMS In-Situ', 'Wang et al. (2024) in-situ young mare two-term Legendre phase function'),
        ],
        default='APOLLO',
    )
    phase_function: EnumProperty(
        name='Phase function',
        items=[
            ('HG2', 'Two-lobe Henyey–Greenstein', 'Sato et al. (2014) / USGS ISIS HAPKEHEN; c in [-1, 1] positive backward'),
            ('LEGENDRE', 'Two-term Legendre', 'Hapke (2012) / Chang’e-4 & Chang’e-5 in-situ spectroscopy; 1 + b*cos(alpha) + c*P2(cos(alpha))'),
        ],
        default='HG2',
    )
    filling_factor: FloatProperty(name='Porosity filling factor φ', description='Equant-grain top-layer filling factor for K(φ) (Hapke 2008; USGS ISIS HapkeLROC). Keep 0 (K=1) with Sato et al. (2014) LROC maps', default=0.0, min=0.0, max=0.55, precision=3)
    anisotropic_multiple_scattering: BoolProperty(name='Anisotropic multiple scattering', description='Use Hapke (2002) first-order MIMSA instead of isotropic IMSA', default=False)

    # 566 nm Green / Primary parameters
    single_scattering_albedo: FloatProperty(name='Single-scattering albedo (566 nm)', default=0.19069648, min=0.001, max=0.99, precision=4)
    phase_b: FloatProperty(name='Phase b / b1 (566 nm)', default=0.26402950, min=-0.98, max=0.95, precision=4)
    phase_c: FloatProperty(name='Phase c / b2 (566 nm)', description='2HG backward balance c in [-1,1] (weight (1+c)/2), or Legendre P2 coefficient', default=0.07014839, min=-1, max=1, precision=4)
    shoe_amplitude: FloatProperty(name='SHOE amplitude (566 nm)', default=2.18679166, min=0, max=5, precision=4)
    shoe_width: FloatProperty(name='SHOE width h (566 nm)', description='Dimensionless tangent half-angle width; not degrees', default=0.07088306, min=0.0001, max=1, precision=5)

    # 643 nm Red channel parameters
    w_red: FloatProperty(name='Red w (643 nm)', default=0.22179027, min=0.001, max=0.99, precision=4)
    b_red: FloatProperty(name='Red b (643 nm)', default=0.24691032, min=-0.98, max=0.95, precision=4)
    c_red: FloatProperty(name='Red c (643 nm)', default=0.23085430, min=-1, max=1, precision=4)
    shoe_amplitude_red: FloatProperty(name='Red SHOE amplitude', default=1.95314705, min=0, max=5, precision=4)
    shoe_width_red: FloatProperty(name='Red SHOE width h', default=0.06334433, min=0.0001, max=1, precision=5)

    # 415 nm Blue channel parameters
    w_blue: FloatProperty(name='Blue w (415 nm)', default=0.13172024, min=0.001, max=0.99, precision=4)
    b_blue: FloatProperty(name='Blue b (415 nm)', default=0.24912474, min=-0.98, max=0.95, precision=4)
    c_blue: FloatProperty(name='Blue c (415 nm)', default=0.20937300, min=-1, max=1, precision=4)
    shoe_amplitude_blue: FloatProperty(name='Blue SHOE amplitude', default=2.49904442, min=0, max=5, precision=4)
    shoe_width_blue: FloatProperty(name='Blue SHOE width h', default=0.08560260, min=0.0001, max=1, precision=5)

    photometric_roughness: FloatProperty(name='Photometric roughness (°)', description='Unresolved facet slopes in the Hapke correction', default=23.656601, min=0, max=45, precision=3)
    cboe_amplitude: FloatProperty(name='CBOE amplitude', description='Keep zero with LROC priors; active in Chang’e-3 PCAM in-situ fit', default=0, min=0, max=2, precision=4)
    cboe_width: FloatProperty(name='CBOE width h', default=1, min=0.0001, max=1, precision=5)
    photometry_provenance: StringProperty(default='Exact LROC WAC_HAPKEPARAMMAP_7BAND v1.1 cell (Apollo 17 / Taurus-Littrow; row 49, col 30)')

    exposure: FloatProperty(name='Exposure (stops)', default=4.4, min=-6, max=18)
    soil_tint: FloatVectorProperty(name='Soil color balance', description='Broadband appearance color; keep (1,1,1) for calibrated spectral modes', subtype='COLOR', size=3, default=(0.95, 0.95, 0.95), min=0, max=1)
    albedo_variation: FloatProperty(name='Soil color variation', default=0.10, min=0, max=0.5, precision=3)
    regolith_relief: FloatProperty(name='Soil texture relief', description='Gain on centimetre and millimetre soil bump detail; independent of measured DEM and rock geometry', default=1, min=0, max=4, precision=2)
    rock_albedo_ratio: FloatProperty(name='Rock / soil albedo', default=1.08, min=0.5, max=2, precision=2)
    camera_height: FloatProperty(name='Eye height', default=1.65, min=0.2, max=100, subtype='DISTANCE', unit='LENGTH')
    camera_heading: FloatProperty(name='Camera heading', default=60, min=0, max=360)
    camera_pitch: FloatProperty(name='Camera pitch', description='Positive up, negative down, degrees', default=-8, min=-89, max=89)
    camera_lens: FloatProperty(name='Lens (mm)', default=40, min=12, max=200)
    include_outpost: BoolProperty(name='Add concept rover and moon base', default=False)
    setup_scene: BoolProperty(name='Set camera, world and Cycles', default=True)
    samples: IntProperty(name='Render samples', default=64, min=8, max=4096)
    busy: BoolProperty(default=False, options={'SKIP_SAVE'})
    status: StringProperty(default='Choose a location and build terrain')
    dem_status: StringProperty(default='Inspect DEM to see the loaded grid at this location')
    stats: StringProperty(default='{}')
    last_owner: StringProperty(default='')
    previous_world: PointerProperty(type=bpy.types.World)
    previous_camera: PointerProperty(type=bpy.types.Object)


class LUNAR_OT_preset(bpy.types.Operator):
    bl_idname = 'lunar.apply_preset'; bl_label = 'Apply location and look'; bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _active_job is None

    def execute(self, context):
        p = context.scene.lunar_terrain
        p.camera_height, p.camera_lens = 1.65, 40
        p.roughness = 1.0
        p.illumination_mode = 'MANUAL'
        p.radiometry_mode = 'ARTISTIC'
        p.utc_time = MISSION_UTC_DEFAULTS.get(p.site, '1972-12-11T19:54:57Z')
        if p.site == 'APOLLO17':
            p.latitude, p.longitude = 20.1908, 30.7717; p.rock_coverage, p.crater_density, p.crater_depth = 1, 0.5, 0.65; p.micro_density, p.micro_craters = 20, 0.8
            p.sun_elevation, p.sun_azimuth, p.exposure = 18, 300, 1.9; p.camera_heading, p.camera_pitch = 60, -8
        elif p.site == 'SOUTH':
            p.latitude, p.longitude = -89.438788, 222.844980; p.rock_coverage, p.crater_density, p.crater_depth = 0.179, 0.65, 0.8; p.micro_density, p.micro_craters = 8, 0.35
            p.sun_elevation, p.sun_azimuth, p.exposure = 1.7, 110, 1.3; p.camera_heading, p.camera_pitch = 350, -5
        elif p.site == 'BLUEGHOST':
            p.latitude, p.longitude = 18.5623, 61.8103
            p.rock_coverage, p.crater_density, p.crater_depth = 0.12, 0.65, 0.85
            p.micro_density, p.micro_craters = 10, 0.5
            p.sun_elevation, p.sun_azimuth = 2.5, 90
            p.sun_energy, p.sun_diameter, p.visible_sun = 3.8, 0.53, True
            p.roughness = 1.0
            p.camera_heading, p.camera_pitch = 270, 1
            p.camera_height, p.camera_lens = 2.0, 20
        elif p.site == 'CH3':
            p.latitude, p.longitude = -69.373, 32.319
            p.rock_coverage, p.crater_density, p.crater_depth = 0.07, 0.35, 0.60
            p.micro_density, p.micro_craters = 12, 0.65
            p.roughness = 2.0
            p.sun_elevation, p.sun_azimuth = 18, 355
            p.sun_energy, p.sun_diameter, p.visible_sun = 3.8, 0.53, True
            p.camera_heading, p.camera_pitch = 90, -6
            p.camera_height, p.camera_lens = 0.65, 51
        elif p.site in sites.POLAR_SITES:
            sites.apply(p, p.site)
        else:
            p.latitude, p.longitude = -41.6385, 206.0148; p.rock_coverage, p.crater_density, p.crater_depth = 0.179, 1, 1; p.micro_density, p.micro_craters = 0, 0
            p.sun_elevation, p.sun_azimuth, p.exposure = 15, 300, 1.3; p.camera_heading, p.camera_pitch = 60, -8

        eph = illumination.ephemeris(p.utc_time, p.latitude, p.longitude)
        p.earth_azimuth, p.earth_elevation = eph['earth_azimuth_deg'], eph['earth_elevation_deg']
        p.earth_phase, p.earth_diameter = eph['earth_phase_deg'], eph['earth_diameter_deg']

        p.geology_mode, p.rock_density_mode = 'AUTO', 'AUTO'
        p.degradation_scale, p.crater_density, p.crater_depth = 1.0, 1.0, 1.0
        prior = geology.resolve(SimpleNamespace(latitude=p.latitude, longitude=p.longitude, rock_coverage=p.rock_coverage / 100))
        p.surface_age_myr, p.terrain_class = prior['age'], prior['terrain']
        p.rock_coverage = 100 * prior['k']
        appearance.apply(
            p,
            'APOLLO' if p.site in sites.POLAR_SITES else {'APOLLO17': 'APOLLO', 'BLUEGHOST': 'BLUEGHOST', 'CH3': 'CH3'}.get(p.site, 'CHANGE'),
            cache_dir=cache_path(),
        )
        p.status = sites.POLAR_SITES[p.site]['role'] if p.site in sites.POLAR_SITES else 'Preset applied; build terrain to use it'
        return {'FINISHED'}


class LUNAR_OT_ephemeris(bpy.types.Operator):
    bl_idname = 'lunar.apply_ephemeris'; bl_label = 'Compute Sun & Earth from UTC'; bl_options = {'REGISTER', 'UNDO'}
    bl_description = 'Calculate selenographic topocentric Sun and Earth angles, angular diameters and Earthshine phase from UTC'

    @classmethod
    def poll(cls, c):
        return _active_job is None

    def execute(self, c):
        p = c.scene.lunar_terrain
        try:
            eph = illumination.ephemeris(p.utc_time, p.latitude, p.longitude)
        except ValueError as err:
            self.report({'ERROR'}, str(err))
            return {'CANCELLED'}
        p.utc_time = eph['utc']
        p.sun_azimuth = eph['sun_azimuth_deg']
        p.sun_elevation = eph['sun_elevation_deg']
        p.sun_diameter = eph['sun_diameter_deg']
        p.earth_azimuth = eph['earth_azimuth_deg']
        p.earth_elevation = eph['earth_elevation_deg']
        p.earth_phase = eph['earth_phase_deg']
        p.earth_diameter = eph['earth_diameter_deg']
        if p.last_owner:
            builder.apply_lighting(c.scene, snapshot(p))
        p.status = f"UTC {eph['utc']}: Sun el {eph['sun_elevation_deg']:+.2f}°, Earth el {eph['earth_elevation_deg']:+.2f}°"
        return {'FINISHED'}


class LUNAR_OT_appearance(bpy.types.Operator):
    bl_idname = 'lunar.apply_appearance'; bl_label = 'Apply Reference Appearance'; bl_options = {'REGISTER', 'UNDO'}
    bl_description = 'Update existing Hapke materials and exposure without rebuilding terrain or moving the Sun'

    @classmethod
    def poll(cls, c):
        return _active_job is None

    def execute(self, c):
        p = c.scene.lunar_terrain
        appearance.apply(p, p.appearance, cache_dir=cache_path())
        if p.last_owner:
            builder.apply_lighting(c.scene, snapshot(p), materials_only=True)
        p.status = 'Reference appearance applied; exposure remains editable'
        return {'FINISHED'}


class LUNAR_OT_photometry(bpy.types.Operator):
    bl_idname = 'lunar.load_photometry'; bl_label = 'Use LROC Parameters at Location'; bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, c):
        return _active_job is None

    def execute(self, c):
        p = c.scene.lunar_terrain
        p.exposure = c.scene.view_settings.exposure
        try:
            appearance.set_photometry(p, p.latitude, p.longitude, cache_dir=cache_path())
        except ValueError as e:
            self.report({'WARNING'}, str(e))
            return {'CANCELLED'}
        if p.last_owner:
            builder.apply_lighting(c.scene, snapshot(p), materials_only=True)
        p.status = 'LROC regional prior applied'
        return {'FINISHED'}


class LUNAR_OT_download_photometry(bpy.types.Operator):
    bl_idname = 'lunar.download_photometry'; bl_label = 'Download Full 7-Band LROC Map'; bl_options = {'REGISTER'}
    bl_description = 'Download and SHA-256-verify NASA PDS WAC_HAPKEPARAMMAP_7BAND.IMG (12.1 MiB) for exact 3-band spectral lookups anywhere in 70°S–70°N'

    @classmethod
    def poll(cls, c):
        return _active_job is None

    def execute(self, c):
        if not bpy.app.online_access:
            self.report({'ERROR'}, 'Enable Allow Online Access in Preferences > System to download LROC 7-band cube')
            return {'CANCELLED'}
        try:
            path = appearance.download_7band_cube(cache_path())
        except (OSError, ValueError) as err:
            self.report({'ERROR'}, str(err))
            return {'CANCELLED'}
        c.scene.lunar_terrain.status = f'Verified 7-band LROC cube cached ({path.name})'
        self.report({'INFO'}, c.scene.lunar_terrain.status)
        return {'FINISHED'}


class LUNAR_OT_osl_shader(bpy.types.Operator):
    bl_idname = 'lunar.install_osl_shader'; bl_label = 'Save Reference OSL Shader'; bl_options = {'REGISTER', 'UNDO'}
    bl_description = 'Write the standalone 3-band Hapke (2012) Open Shading Language (.osl) reference shader into Blender Text Editor'

    def execute(self, c):
        text = hapke_osl.install_text_block(bpy)
        self.report({'INFO'}, f'Saved {text.name} in Blender Text Editor')
        return {'FINISHED'}


class LUNAR_OT_build(bpy.types.Operator):
    bl_idname = 'lunar.build'; bl_label = 'Build / Rebuild Lunar Terrain'; bl_options = {'REGISTER', 'UNDO'}
    bl_description = 'Create terrain from real DEMs and replace only previous generated objects'
    download_only: BoolProperty(default=False, options={'HIDDEN'})

    @classmethod
    def poll(cls, context):
        return context.scene is not None and _active_job is None

    def _steps(self):
        p = self._scene.lunar_terrain; cfg = snapshot(p)
        if p.download_first or self.download_only:
            if not bpy.app.online_access:
                if self.download_only:
                    raise RuntimeError('Enable Allow Online Access in Preferences > System to download DEMs')
                p.download_status = 'Offline: using bundled and cached native cells'
            else:
                lat, lon = cfg.latitude, cfg.longitude
                if cfg.focus_x or cfg.focus_y:
                    local = dem.TerrainDEM(lat, lon, cache_path(), cfg.custom_dem)
                    a, b = local.geodetic([cfg.focus_x], [cfg.focus_y]); lat, lon = float(a[0]), float(b[0])
                report = {}
                for _, message in dem.download_region(lat, lon, cfg.outer_radius, cache_path(), native_radius_m=cfg.native_radius, budget_mb=cfg.dem_budget_mb, report=report):
                    yield message
                p.dem_download_report = json.dumps(report); p.dem_report = json.dumps(report['loaded'])
                p.dem_status = dem.status_text(report['loaded'], 'Cached')
                p.download_status = ('Complete' if report['complete'] else 'Partial: see DEM report') + f'; native radius {min(cfg.native_radius, cfg.outer_radius) / 1000:g} km'
        if self.download_only:
            p.status = p.download_status + '; rebuild terrain to use cached data'; yield p.status
        else:
            self._build = builder.Build(self._scene, cfg, cache_path()); yield from self._build.steps()

    def _start(self, context):
        global _active_job
        self._scene = context.scene; self._build = None; self._timer = None; self._gen = self._steps(); _active_job = self; self._scene.lunar_terrain.busy = True

    def _finish(self, context, cancelled=False):
        global _active_job
        self._gen.close()
        if self._build and not self._build.committed:
            self._build.abort()
        if self._timer:
            context.window_manager.event_timer_remove(self._timer); self._timer = None
        self._scene.lunar_terrain.busy = False
        if cancelled:
            self._scene.lunar_terrain.status = 'Cancelled; previous terrain retained'
        _active_job = None

    def execute(self, context):
        self._start(context)
        try:
            for message in self._gen:
                self._scene.lunar_terrain.status = message
                if bpy.app.background:
                    print('LUNAR:', message, flush=True)
            self.report({'INFO'}, self._scene.lunar_terrain.status); return {'FINISHED'}
        except Exception as e:
            traceback.print_exc(); self._scene.lunar_terrain.status = str(e); self.report({'ERROR'}, str(e)); return {'CANCELLED'}
        finally:
            self._finish(context)

    def invoke(self, context, event):
        self._start(context); self._timer = context.window_manager.event_timer_add(0.03, window=context.window); context.window_manager.modal_handler_add(self); return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'ESC':
            committed = bool(self._build and self._build.committed); self._finish(context, not committed); return {'FINISHED'} if committed else {'CANCELLED'}
        if event.type == 'TIMER' and event.timer == self._timer:
            try:
                self._scene.lunar_terrain.status = next(self._gen)
                if context.area:
                    context.area.tag_redraw()
            except StopIteration:
                self._finish(context); return {'FINISHED'}
            except Exception as e:
                traceback.print_exc(); self._scene.lunar_terrain.status = str(e); self._finish(context); self.report({'ERROR'}, str(e)); return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        self._finish(context, True)


class LUNAR_OT_light(bpy.types.Operator):
    bl_idname = 'lunar.update_light'; bl_label = 'Update Lighting and Materials'; bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, c):
        return _active_job is None and bool(c.scene.lunar_terrain.last_owner)

    def execute(self, c):
        builder.apply_lighting(c.scene, snapshot(c.scene.lunar_terrain)); return {'FINISHED'}


class LUNAR_OT_clear(bpy.types.Operator):
    bl_idname = 'lunar.clear'; bl_label = 'Clear Generated Terrain'; bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, c):
        return _active_job is None and bool(c.scene.lunar_terrain.last_owner)

    def execute(self, c):
        builder.clear_scene(c.scene); return {'FINISHED'}


class LUNAR_OT_rocks(bpy.types.Operator):
    bl_idname = 'lunar.update_rocks'; bl_label = 'Upgrade Rock Detail'; bl_options = {'REGISTER', 'UNDO'}
    bl_description = 'Add detailed rock surfaces to an existing scene while retaining terrain, rock placements and camera'

    @classmethod
    def poll(cls, c):
        return _active_job is None and bool(c.scene.lunar_terrain.last_owner)

    def execute(self, c):
        count = builder.upgrade_rocks(c.scene, snapshot(c.scene.lunar_terrain))
        self.report({'INFO'}, f'Rock surfaces updated; {count} prototypes upgraded'); return {'FINISHED'}


class LUNAR_OT_inspect_dem(bpy.types.Operator):
    bl_idname = 'lunar.inspect_dem'; bl_label = 'Inspect Cached DEM Resolution'

    @classmethod
    def poll(cls, c):
        return _active_job is None

    def execute(self, c):
        p = c.scene.lunar_terrain; cfg = snapshot(p)
        report = dem.TerrainDEM(p.latitude, p.longitude, cache_path(), cfg.custom_dem).resolution_report(p.outer_radius, cfg.focus_x, cfg.focus_y)
        p.dem_report = json.dumps(report); p.dem_status = dem.status_text(report, 'Cached')
        return {'FINISHED'}


class LUNAR_OT_dem_map(bpy.types.Operator):
    bl_idname = 'lunar.dem_map'; bl_label = 'Open DEM Coverage Map'

    def execute(self, c):
        bpy.ops.wm.url_open(url=Path(__file__).with_name('data').joinpath('Lunar_DEM_Map.html').as_uri()); return {'FINISHED'}


class LUNAR_OT_photo_references(bpy.types.Operator):
    bl_idname = 'lunar.photo_references'; bl_label = 'Chandrayaan-3 photo references'
    bl_description = 'Open the reviewed photo catalogue; original images need internet access'

    def execute(self, c):
        bpy.ops.wm.url_open(url=Path(__file__).with_name('data').joinpath('Chandrayaan3_References.html').as_uri()); return {'FINISHED'}


class LUNAR_OT_atlas(bpy.types.Operator):
    bl_idname = 'lunar.atlas'; bl_label = 'Open Lunar Atlas'
    bl_description = 'Interactive location map, photographs and renders; images need internet'

    def execute(self, c):
        bpy.ops.wm.url_open(url=Path(__file__).with_name('data').joinpath('Lunar_Atlas.html').as_uri()); return {'FINISHED'}


class LUNAR_OT_import_location(bpy.types.Operator, ImportHelper):
    bl_idname = 'lunar.import_location'; bl_label = 'Import Atlas Location'; bl_options = {'REGISTER', 'UNDO'}
    filename_ext = '.json'
    filter_glob: StringProperty(default='*.json', options={'HIDDEN'})

    @classmethod
    def poll(cls, c):
        return _active_job is None

    def execute(self, c):
        try:
            path = Path(self.filepath)
            if path.stat().st_size > 16384:
                raise ValueError('Location JSON is too large')
            known = {v.identifier for v in c.scene.lunar_terrain.bl_rna.properties['site'].enum_items}
            key = sites.location_from_json(json.loads(path.read_text()), known)
        except (OSError, ValueError, TypeError) as error:
            self.report({'ERROR'}, str(error)); return {'CANCELLED'}
        c.scene.lunar_terrain.site = key
        return bpy.ops.lunar.apply_preset()


class LUNAR_OT_dem_report(bpy.types.Operator):
    bl_idname = 'lunar.dem_report'; bl_label = 'Show DEM Source Report'

    def execute(self, c):
        p = c.scene.lunar_terrain
        t = bpy.data.texts.get('Lunar_DEM_Report.json') or bpy.data.texts.new('Lunar_DEM_Report.json'); t.clear()
        t.write(json.dumps(dict(available_sources=catalog.at(p.latitude, p.longitude), last_inspection_or_build=json.loads(p.dem_report), download_details=json.loads(p.dem_download_report)), indent=2))
        if c.area:
            c.area.type = 'TEXT_EDITOR'; c.area.spaces.active.text = t
        self.report({'INFO'}, 'DEM report saved in Lunar_DEM_Report.json text block'); return {'FINISHED'}


class LUNAR_PT_main(bpy.types.Panel):
    bl_label = 'Lunar Terrain'; bl_idname = 'LUNAR_PT_main'; bl_space_type = 'VIEW_3D'; bl_region_type = 'UI'; bl_category = 'Lunar'

    def draw(self, c):
        p = c.scene.lunar_terrain; l = self.layout; col = l.column(); col.enabled = not p.busy
        row = col.row(align=True); row.operator('lunar.atlas', icon='WORLD'); row.operator('lunar.import_location', text='Import Location', icon='IMPORT')
        if p.site in sites.POLAR_SITES:
            col.label(text='Polar Hapke: choose Polar Highland or Apollo analogue', icon='INFO')
        col.prop(p, 'site'); col.operator('lunar.apply_preset', icon='WORLD'); col.prop(p, 'latitude'); col.prop(p, 'longitude'); col.separator(); col.operator('lunar.build', icon='MESH_GRID'); col.prop(p, 'download_first')
        if p.site == 'CH3':
            col.operator('lunar.photo_references', icon='IMAGE_DATA')
        l.label(text=p.status[:70], icon='TIME' if p.busy else 'INFO')
        if p.busy:
            l.label(text='Esc cancels between stages / strips')


class Subpanel:
    bl_space_type = 'VIEW_3D'; bl_region_type = 'UI'; bl_category = 'Lunar'; bl_parent_id = 'LUNAR_PT_main'

    def fields(self, c, names):
        col = self.layout.column(); col.enabled = not c.scene.lunar_terrain.busy; col.use_property_split = True; col.use_property_decorate = False
        for name in names:
            col.prop(c.scene.lunar_terrain, name)
        return col


class LUNAR_PT_dem(Subpanel, bpy.types.Panel):
    bl_idname = 'LUNAR_PT_dem'; bl_label = 'DEM and spatial resolution'

    def draw(self, c):
        p = c.scene.lunar_terrain; best = catalog.best(p.latitude, p.longitude)
        self.layout.label(text=f"Catalog at origin: {best['posting_m']:.3g} m grid")
        self.layout.label(text=best['title'])
        col = self.fields(c, ['native_radius', 'dem_budget_mb', 'outer_radius', 'detail_radius', 'mesh_spacing', 'focus_mode', 'curvature', 'custom_dem'])
        op = col.operator('lunar.build', text='Download DEM for this location', icon='IMPORT'); op.download_only = True
        col.operator('lunar.inspect_dem', icon='VIEWZOOM'); col.operator('lunar.dem_map', icon='WORLD'); col.operator('lunar.dem_report', icon='TEXT')
        col.label(text='Mesh finer than the DEM adds procedural detail')
        col.label(text='Grid spacing is not effective resolving power')
        for line in p.dem_status.split('|'):
            col.label(text=line.strip())
        if p.download_status:
            col.label(text=p.download_status)


class LUNAR_PT_ground(Subpanel, bpy.types.Panel):
    bl_idname = 'LUNAR_PT_ground'; bl_label = 'Geology, crater ages and rocks'

    def draw(self, c):
        import textwrap
        p = c.scene.lunar_terrain
        cfg = SimpleNamespace(**{k: getattr(p, k) for k in ('latitude', 'longitude', 'geology_mode', 'surface_age_myr', 'terrain_class', 'degradation_scale', 'rock_density_mode')}, rock_coverage=p.rock_coverage / 100)
        prior = geology.resolve(cfg)
        col = self.fields(c, ['geology_mode'])
        if p.geology_mode == 'MANUAL':
            col.prop(p, 'surface_age_myr'); col.prop(p, 'terrain_class')
        col.label(text=f"Regional age prior: {prior['age']:g} Myr")
        for line in textwrap.wrap(prior['age_basis'], 44):
            col.label(text=line)
        col.label(text='Individual crater ages are sampled below this age')
        for name in ('degradation_scale', 'crater_density', 'crater_depth', 'micro_craters', 'rock_density_mode'):
            col.prop(p, name)
        if p.rock_density_mode == 'MANUAL':
            col.prop(p, 'rock_coverage')
        col.label(text=f"Rock k at origin: {100 * prior['k']:.3g}%")
        for line in textwrap.wrap(prior['rock_basis'], 44):
            col.label(text=line)
        for name in ('min_rock', 'max_rock', 'crater_rock_coupling', 'large_rock_threshold', 'micro_density', 'max_rocks', 'roughness', 'seed'):
            col.prop(p, name)
        col.label(text='Sub-50 m crater diffusion is an extrapolation')
        col.label(text='Build report uses the actual detail focus')
        col.operator('lunar.update_rocks', icon='MOD_DISPLACE')


class LUNAR_PT_light(Subpanel, bpy.types.Panel):
    bl_idname = 'LUNAR_PT_light'; bl_label = 'Sun, Earthshine and Hapke lighting'; bl_options = {'DEFAULT_CLOSED'}

    def draw(self, c):
        p = c.scene.lunar_terrain
        col = self.fields(c, ['illumination_mode'])
        if p.illumination_mode == 'EPHEMERIS':
            col.prop(p, 'utc_time')
            col.operator('lunar.apply_ephemeris', icon='TIME')
        for name in ['sun_azimuth', 'sun_elevation', 'sun_diameter', 'solar_limb_darkening', 'visible_sun']:
            col.prop(p, name)
        col.prop(p, 'radiometry_mode')
        if p.radiometry_mode == 'PHYSICAL':
            col.prop(p, 'target_ev100')
        else:
            col.prop(p, 'sun_energy')
            col.prop(p, 'exposure')
        col.prop(p, 'earthshine')
        if p.earthshine:
            for name in ['earth_azimuth', 'earth_elevation', 'earth_phase', 'earth_diameter']:
                col.prop(p, name)
        col.separator()
        col.prop(p, 'appearance'); col.operator('lunar.apply_appearance', icon='MATERIAL')
        col.prop(p, 'spectral_mode')
        for name in ['soil_tint', 'albedo_variation', 'rock_albedo_ratio', 'regolith_relief', 'opposition', 'indirect_bounce']:
            col.prop(p, name)
        col.operator('lunar.update_light', icon='LIGHT_SUN')


class LUNAR_PT_photometry(Subpanel, bpy.types.Panel):
    bl_idname = 'LUNAR_PT_photometry'; bl_label = 'Advanced Hapke & spectral parameters'; bl_options = {'DEFAULT_CLOSED'}

    def draw(self, c):
        p = c.scene.lunar_terrain
        col = self.fields(c, ['phase_function', 'filling_factor', 'anisotropic_multiple_scattering', 'photometric_roughness'])
        col.separator()
        col.label(text='566 nm Green / Primary channel:')
        for name in ['single_scattering_albedo', 'phase_b', 'phase_c', 'shoe_amplitude', 'shoe_width', 'cboe_amplitude', 'cboe_width']:
            col.prop(p, name)
        if p.spectral_mode == 'SPECTRAL':
            col.separator()
            col.label(text='643 nm Red & 415 nm Blue channels:')
            for name in ['w_red', 'b_red', 'c_red', 'shoe_amplitude_red', 'shoe_width_red', 'w_blue', 'b_blue', 'c_blue', 'shoe_amplitude_blue', 'shoe_width_blue']:
                col.prop(p, name)
        col.operator('lunar.load_photometry', icon='WORLD')
        col.operator('lunar.download_photometry', icon='IMPORT')
        col.operator('lunar.install_osl_shader', icon='SCRIPT')
        col.operator('lunar.update_light', icon='MATERIAL')
        col.label(text='Regional LROC fits: 70°S–70°N (7 bands)')


class LUNAR_PT_scene(Subpanel, bpy.types.Panel):
    bl_idname = 'LUNAR_PT_scene'; bl_label = 'Camera and outpost'; bl_options = {'DEFAULT_CLOSED'}

    def draw(self, c):
        self.fields(c, ['camera_height', 'camera_heading', 'camera_pitch', 'camera_lens', 'include_outpost', 'setup_scene', 'samples']).operator('lunar.clear', icon='TRASH')


CLASSES = (
    LUNAR_PG_settings,
    LUNAR_OT_inspect_dem,
    LUNAR_OT_dem_map,
    LUNAR_OT_photo_references,
    LUNAR_OT_atlas,
    LUNAR_OT_import_location,
    LUNAR_OT_dem_report,
    LUNAR_OT_preset,
    LUNAR_OT_ephemeris,
    LUNAR_OT_appearance,
    LUNAR_OT_photometry,
    LUNAR_OT_download_photometry,
    LUNAR_OT_osl_shader,
    LUNAR_OT_build,
    LUNAR_OT_light,
    LUNAR_OT_clear,
    LUNAR_OT_rocks,
    LUNAR_PT_main,
    LUNAR_PT_dem,
    LUNAR_PT_ground,
    LUNAR_PT_light,
    LUNAR_PT_photometry,
    LUNAR_PT_scene,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.lunar_terrain = PointerProperty(type=LUNAR_PG_settings)
    # Registration runs with restricted bpy.data/context. Runtime flags have
    # property defaults; scene access belongs in operators after registration.


def unregister():
    if _active_job:
        _active_job._finish(bpy.context, True)
    del bpy.types.Scene.lunar_terrain
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == '__main__':
    register()
