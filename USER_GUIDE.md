# Lunar Terrain 1.8.0

A Blender 5.2+ extension for choosing a lunar latitude and longitude, sampling real elevation data, and building continuous terrain with progressively coarser geometry toward the horizon. It adds angular rocks, degraded craters, granular regolith, 3-band spectral Hapke (2012) lunar illumination with secondary PSR bounce, UTC Sun/Earth ephemerides and Earthshine, and an optional editable rover and moon base.

The supplied Blue Ghost photos guide a separate cool, low-Sun reference appearance. The Apollo 17 reference supplied with the request guided the brighter gray soil, embedded fragments, shallow worn pits and restrained fine relief. This is an interpretation of its surface appearance, not a reconstruction of the photograph's camera position. The two example scenes use real Taurus–Littrow elevation data. A separate south-pole preset uses actual adjusted LOLA terrain and grazing illumination.

Version 1.3 adds native DEM selection, an offline coverage map and actual loaded-grid reporting. See [DEM_UPDATE.md](DEM_UPDATE.md). Version 1.2 introduced Blender 5.2 support and close-up rock detail. See [BLENDER_52_UPDATE.md](BLENDER_52_UPDATE.md) for upgrading and reproducing the checks.

Version 1.1 introduced separate Apollo and Chang’e appearances, actual regional LROC photometric priors, two-lobe scattering and a Hapke roughness correction. See [APPEARANCE_UPDATE.md](APPEARANCE_UPDATE.md) for parameters and upgrading existing scenes.

Version **1.3.1** fixes the `_RestrictData.scenes` registration error in Blender 5.2.1. Restart Blender after a failed 1.3.0 enable, then install the new ZIP. See [INSTALLATION_FIX.md](INSTALLATION_FIX.md).

Version **1.3.2** corrects extension-manifest validation and uses Blender’s official extension build tools. See [EXTENSION_INSTALL.md](EXTENSION_INSTALL.md) for installation and updating.

Version **1.4.0** adds **Blue Ghost 1 / Mare Crisium** and a **Blue Ghost references** appearance. It bundles a local 3 m LROC grid and wider SLDEM2015 context. See [BLUE_GHOST.md](BLUE_GHOST.md) for colour, illumination, parameters and the rendered study.

Version **1.5.0** adds **Chandrayaan-3 / Shiv Shakti**, a neutral **Pragyan NavCam** appearance, a linked public-photo catalogue, native 3 m terrain, and **Soil texture relief**. It corrects polar true-scale latitude handling. See [CHANDRAYAAN3.md](CHANDRAYAAN3.md).

Version **1.7.0** adds regional surface-age priors, diffusive crater ageing, crater-coupled rock placement and three-tier boulder detail. See [docs/Geology_Model.md](docs/Geology_Model.md).

Version **1.8.0** upgrades lighting to 3-band spectral Hapke (2012) photometry (`643/566/415 nm → CIE 1931 Rec.709`), 7-band LROC WAC and Chang'e-3/4/5 in-situ presets, porosity $K(\phi)$, Legendre & anisotropic multiple scattering, 5-ray raycast umbra secondary PSR bounce, Neckel & Labs solar limb darkening, analytical UTC Sun/Earth ephemerides, Glenar Earthshine, physical $\text{EV}_{100}$ exposure, and a reference OSL shader. See [docs/Hapke_Illumination.md](docs/Hapke_Illumination.md).

## Install and use

1. Use Blender **5.2 or newer** (tested in 5.2.1 LTS). Open **Edit → Preferences → Get Extensions**, open its menu, and choose **Install from Disk**. Select `lunar_terrain-1.8.0.zip` and enable Lunar Terrain.
2. Start with an empty scene for a clean view. In the 3D View, press **N** and open the **Lunar** tab.
3. Choose a preset and click **Apply location and look**, or enter planetocentric latitude and east-positive longitude. Negative west longitudes are accepted.
4. Set terrain radius, near detail radius and near mesh spacing. Click **Build / Rebuild Lunar Terrain**. Press **F12** to render.
5. Enable **Add concept rover and moon base** before building for the outpost. Change Sun controls and click **Update Lighting and Materials** to avoid rebuilding geometry.

The add-on needs only Blender's bundled Python and NumPy. No pip installation is needed for normal use. The optional GeoTIFF converter is an external Python tool with separate dependencies.

Rebuilding replaces objects tagged by this add-on. Existing user objects are retained, including user objects placed inside a generated collection. **Clear Generated Terrain** restores the original camera/world pointers when they were replaced. Render settings and unit settings are not automatically restored. Existing cubes or lights may affect the result; the add-on does not delete them.

The panel operates on Blender's main thread in stages. **Esc** cancels between stages or download strips; a large geometry stage can take several seconds. A failed or cancelled generation retains the last completed terrain. A memory or instance budget error asks for reduced detail instead of silently reducing the specified population.

## Locations and measured resolution

| Preset | Native local DEM | Distant / fallback data |
| --- | --- | --- |
| Apollo 17 | LROC NAC 2 m, bundled native crop | SLDEM2015 59.225 m |
| Chang’e-6 | LROC NAC 4 m, bundled native crop | LOLA 473.8 m and 1895 m offline; finer context downloads available |
| Connecting Ridge | LROC NAC 2 m where valid | Adjusted LOLA 5 m and 80 m context |
| Blue Ghost 1 | LROC NAC CRISHORSE01 3 m, bundled native crop | SLDEM2015 59.225 m |
| Chandrayaan-3 | LROC NAC VIKRAMSITE1 3 m, bundled native crop | LOLA 473.8 m context |
| Other coordinates | Smallest grid in supported catalog, downloaded near focus | Global LOLA offline fallback |

The **DEM and spatial resolution** panel distinguishes available catalog grid, actual loaded cells and procedural mesh spacing. **Native DEM radius** defaults to 2 km; terrain radius defaults to 20 km. Grid spacing is not effective resolving power. The 687 local footprints can contain missing pixels; JAXA SLDEM2013 supplies a nominal 7.403 m global grid with coarser effective detail. See [DEM_UPDATE.md](DEM_UPDATE.md) for map scope, transfer budget, native readers, coordinate frames and curvature limits.

New settings download finer data before building when Blender’s **Allow Online Access** is enabled. Offline builds use bundled and cached data and report it. Use **Open DEM Coverage Map** to query coordinates and **Show DEM Source Report** to inspect actual source weights and download errors. A 0.10 m mesh adds procedural detail below the DEM, not measured decimetre terrain.

## Continuous spatial resolution

The surface is one connected mesh with shared vertices and smooth normals. Concentric rings become gradually coarser with distance, and unequal rings are triangulated together. There are no overlapping square terrain tiles. All elevations and procedural relief use the same continuous local coordinates; DEM edges blend into coarser data, and textures are not reset per patch.

The terrain radius is measured around the detail focus. **Automatic** places near detail below the generated surface camera or outpost camera. **Location origin** keeps detail at the chosen location. **Active camera** retains the current perspective camera's world transform and lens and moves the detailed terrain below it. Move your camera and rebuild when exploring elsewhere: this is a static mesh, not a continuously retessellating viewport system. Active-camera focus is limited to 50 km from the location origin.

Local units are metres: **+X east, +Y north, +Z up**, relative to the DEM elevation at the selected location. Geodesy uses a 1,737,400 m lunar sphere and includes lunar curvature by default. This is terrain visualization, not a navigation or landing certification product.

## Rocks and crater populations

The **Geology, crater ages and rocks** panel resolves a regional surface-age prior at the detail focus, or accepts a custom resurfacing age in Myr. Individual crater ages are younger than that surface and limited by their modelled survival time. Radial diffusion changes rims and bowls with age; younger larger craters remove covered older centres. The published Zhang et al. (2026) diffusivity fits apply to 50–500 m craters, so the smaller generated craters explicitly extrapolate them. See [the complete model and references](docs/Geology_Model.md).

The starting size-frequency analogue remains the Chang'e-6 catalogue from Zhao et al. (2025), sampled within a 40 × 40 m window. Its survivor counts are adjusted for the destination residence time and **Crater abundance multiplier**. The maximum inserted diameter is limited to four native DEM postings and 10 m. Regional ages and transferred catalogue densities do not establish the exact local crater population. **Relief multiplier** is an artistic adjustment after diffusion; leave it at 1 for the model profile. The generated `Lunar_crater_catalog.json` text block records each synthetic crater's age and the assumptions.

For rocks, the cumulative projected-area analogue is

`F(>D) = k exp(-β D)`, with `β = 0.5648 + 0.01258/k`,

where D is in metres and k is a fraction. The sampler converts area abundance into differential number density using equivalent projected rock area: `n(D) = 4 k β exp(-β D)/(π D²)`. The panel displays k in percent. The Chang'e-6 starting value is **0.179%**; the Apollo appearance preset's **1%** is an artistic adjustment, not a measured Apollo 17 population. The exponential law is an approximation with published residuals, not a universal lunar distribution. Polar abundance varies with terrain and ejecta setting.

Rock density can follow the location prior or a custom CFA value. Fresh synthetic rims and ejecta receive more rocks, depleted floors receive fewer, and this contrast fades with crater degradation. **Rim / ejecta concentration** changes positions while retaining exactly the same sampled diameters and counts for the seed. It does not increase area-wide abundance. This spatial weighting is an engineering interpretation, not a fitted universal ejecta law.

Thirty-six fractured prototypes span three tiers: 42 vertices for small/far rocks, 2,562 for medium rocks, and 10,242 for resolved boulders above the editable 1 m threshold. Large rocks keep detailed joints and spalls farther away according to angular size. Fine pits, metric grain and mineral mottling remain in the rock material. **Upgrade Rock Detail** updates older scenes without moving rocks. Prototypes retain equivalent projected-area normalization and partial burial. The maximum sampled rock diameter is now editable, defaulting to 5 m; rare large rocks are not guaranteed.

Fine fragments (5–25 mm) and small craterlets (0.20–0.52 m) retain separate **artist-authored** controls because the catalogue does not establish completeness there. Set both to zero for the catalogue model alone. Their near-camera concentration is a rendering choice, not a geological discontinuity in the measured DEM.

Recent work on submetre lunar impact modification informs the restrained, degraded surface treatment. It does not supply a measured rock density for every selectable site. The exact local geology cannot be inferred from a DEM alone.

## Hapke lighting, ephemeris, Earthshine and visible Sun/Earth

The native Cycles node group (`Schema 3`) evaluates a 3-band (`643, 566, 415 nm → CIE 1931 Linear Rec.709`) rough-surface Hapke (2012) radiative-transfer model with shared macroscopic slope roughness $\bar{\theta}$, USGS ISIS-compatible top-layer porosity $K(\phi)$, shadow-hiding (`SHOE`) and coherent-backscatter (`CBOE`) opposition surges, selectable Two-lobe Henyey–Greenstein (`2HG`) or Two-term Legendre (`LEGENDRE`) single-particle phase functions, and isotropic (`IMSA`) or first-order anisotropic (`MIMSA`) multiple scattering. See [docs/Hapke_Illumination.md](docs/Hapke_Illumination.md) for equations, colorimetry and limits.

- **Spectral vs monochrome presets**: `APOLLO`, `CHANGE`, `BLUEGHOST`, and `CH3` retain their v1.1–1.7 monochrome 566 nm LROC regional priors and reference display tints. `LROC_SPECTRAL` applies un-tinted 3-band LROC WAC photometry (exact 7-band NASA PDS `WAC_HAPKEPARAMMAP_7BAND v1.1` cells at bundled sites, or anywhere in `70°S–70°N` after clicking **Download 7-Band LROC Map**). `POLAR_HIGHLAND` uses the `60°–68°S` LROC 7-band highland median across 1,496 valid tiles. `CE3_INSITU`, `CE4_INSITU`, and `CE5_INSITU` apply published in-situ rover/lander spectrophotometric fits (including CBOE at Chang'e-3 and $\phi = 0.21$ Legendre porosity at Chang'e-4).
- **Secondary PSR bounce and 5-ray solar umbra gate**: Five `ShaderNodeRaycast` probes across the solar disc keep 100% of direct sunlight and soft solar penumbrae on the exact directional 3-band Hapke BRDF, while switching strictly inside full umbra (cast shadows, anti-Sun slopes, PSR craters, lunar night) to 3-band hemispherical-directional Hapke reflectance $r_{hd}(\mu_e; \lambda)$ with Oren–Nayar roughness. This enables realistic multi-bounce crater-wall illumination (with double-bounce spectral reddening), Earthshine, and rover/habitat lights on both CPU and GPU. Toggle **Indirect PSR & Earthshine bounce** off for legacy single-Sun comparisons.
- **Solar limb darkening, UTC ephemeris, Earthshine & $\text{EV}_{100}$**: **Solar limb darkening** applies normalized Neckel & Labs (1994) wavelength-dependent darkening to both the `Lunar Sun` lamp and the camera-visible solar disc (`~0.53°`). Switching **Sun & Earth** to **UTC Selenographic Ephemeris** computes topocentric Sun and Earth azimuth, elevation, angular diameter, heliocentric distance, and Earth phase from an ISO-8601 UTC timestamp (`~0.05°–0.15°` analytical accuracy). **Earthshine** adds a phase- and distance-scaled directional Earthlight lamp (Glenar et al. 2019) and, when **Visible Sun / Earth discs** is enabled, a camera-visible `~1.9°` 3D phase-illuminated crescent/gibbous Earth disc. **Physical EV100** calibrates Cycles exposure directly in photographic $\text{EV}_{100}$ stops (`~14` sunlit noon, `~11.4` low-Sun morning, `2–8` PSR secondary bounce, `~1` full Earthshine).
- **Reference OSL shader**: Click **Install Reference OSL Shader** in the panel to write `Hapke_Lunar_Regolith.osl` into Blender's Text Editor for CPU OSL workflows.

## Example scenes and source

`examples/Chandrayaan3_Surface.blend` is the 1.5 neutral NavCam terrain study. `examples/BlueGhost_Surface.blend` is the 1.4 study; its render is generated by Cycles from the included scene. The earlier `.blend` files retain the 1.2 appearance studies. Click **Update Lighting and Materials** in 1.8 to upgrade older materials to Schema 3 in place.

`examples/Apollo17_Surface.blend` is the terrain study. `examples/Apollo17_Outpost.blend` adds the editable concept rover, habitats, solar panels and astronaut. `examples/ChangE6_Surface.blend` is an additional warm ground study. All three reopen and render without installing the add-on; the add-on is required to regenerate their terrain. All shader nodes and rock geometry are native Blender data. The rover is a simplified original concept inspired by the Toyota/JAXA reference, not an official engineering model.

`examples/Rock_Detail.blend` shows the generated material and three staged rocks at close range.

Run `tools/build_hapke_example.py` using Blender's Python runtime to render the 1.8 Apollo 17 down-Sun opposition vs cross-Sun phase-reddening pair and the South Pole Connecting Ridge grazing PSR bounce study. `tests/hapke_illumination.py` validates radiative-transfer invariants, USGS ISIS porosity agreement, Cycles vs analytical/OSL accuracy, secondary PSR bounce reddening, limb-darkened penumbrae, UTC ephemerides, and Earthshine.

To use an external lunar GeoTIFF:

```sh
python -m pip install numpy rasterio
python tools/convert_dem.py input.tif local_dem.npz
```

The converter accepts north-up lunar geographic, simple cylindrical and pole-centred stereographic grids on the same lunar sphere. Use `--window COL ROW WIDTH HEIGHT` for a crop or `--vertical-scale 1000` for kilometre elevations. Invalid/no-data pixels fall back to coarser bundled data. Unsupported Earth datums, rotated grids and incompatible projections are rejected. Select the resulting file in **Extra DEM pack**.

## Sources and attribution

- NASA/MIT [LOLA PDS cylindrical products](https://imbrium.mit.edu/DATA/LOLA_GDR/CYLINDRICAL/IMG/) and accompanying labels; global integer elevations are multiplied by **0.5 m**.
- NASA [SLDEM2015 product description](https://pgda.gsfc.nasa.gov/products/54), Barker et al. (2016), [doi:10.1016/j.icarus.2015.07.039](https://doi.org/10.1016/j.icarus.2015.07.039). Original float elevations in **kilometres** are converted to metres.
- NASA adjusted [Site01 5 m DEM](https://pgda.gsfc.nasa.gov/data/LOLA_5mpp/Site01/Site01_final_adj_5mpp_surf.tif) and [80 m south-pole DEM](https://pgda.gsfc.nasa.gov/data/LOLA_20mpp/LDEM_80S_80MPP_ADJ.TIF); float elevations are already metres.
- Hapke (2012), *Theory of Reflectance and Emittance Spectroscopy* (2nd ed.), [doi:10.1017/CBO9781139025683](https://doi.org/10.1017/CBO9781139025683); Sato et al. (2014), 7-band LROC WAC Hapke parameter maps (`WAC_HAPKEPARAMMAP_7BAND v1.1`), [doi:10.1002/2013JE004580](https://doi.org/10.1002/2013JE004580).
- Wagner & Robinson (2025), PSR secondary illumination and $\text{EV}_{100}$ benchmarks, [doi:10.5140/JASS.2025.42.4.97](https://doi.org/10.5140/JASS.2025.42.4.97); Glenar et al. (2019), lunar Earthshine irradiance, [doi:10.1016/j.icarus.2018.12.025](https://doi.org/10.1016/j.icarus.2018.12.025); Neckel & Labs (1994), solar limb darkening, [doi:10.1007/BF00712494](https://doi.org/10.1007/BF00712494).
- In-situ rover/lander spectrophotometry: Jin et al. (2015), [doi:10.1002/2015GL065789](https://doi.org/10.1002/2015GL065789) & Xu, Hapke et al. (2022), [doi:10.1051/0004-6361/202243412](https://doi.org/10.1051/0004-6361/202243412) (Chang'e-3); Lin et al. (2020), [doi:10.1051/0004-6361/201937327](https://doi.org/10.1051/0004-6361/201937327) & Yang et al. (2020), [doi:10.1029/2020GL087080](https://doi.org/10.1029/2020GL087080) (Chang'e-4); Wang et al. (2024), [doi:10.3390/rs16163053](https://doi.org/10.3390/rs16163053) (Chang'e-5).
- Zhao et al. (2025), [doi:10.1029/2025JE008960](https://doi.org/10.1029/2025JE008960); derived catalogue from [Zenodo 14920942](https://doi.org/10.5281/zenodo.14920942), **CC BY 4.0**. Window selection and field conversion are documented in `data/surface_reference.json`.
- Yan et al. (2025), [doi:10.1038/s41467-025-59443-5](https://www.nature.com/articles/s41467-025-59443-5), including the supplementary rock-area model and coordinate comparison.
- Liu et al. (2026), [doi:10.1038/s43247-026-03270-z](https://doi.org/10.1038/s43247-026-03270-z), submetre impacts and surface modification context; not a site density calibration.
- Kawashima et al. (2022), [LPSC 1312](https://www.hou.usra.edu/meetings/lpsc2022/pdf/1312.pdf), polar rock-population variability.
- [USGS ISIS Hapke documentation](https://isis.astrogeology.usgs.gov/8.1.0/Object/Programmer/class_isis_1_1_hapke.html), photometric model reference.
- [Toyota/JAXA Lunar Cruiser reference, 31 March 2025](https://global.toyota/en/mobility/technology/lunarcruiser/20250331.html).

Source code is GPL-3.0-or-later; see `lunar_terrain/LICENSE`. Derived Chang'e-6 catalogue data remain CC BY 4.0 with the attribution above. NASA elevation and LROC PDS photometric products retain their source attribution. No publisher figures or mission photographs are redistributed. Pack metadata and checksums are in `lunar_terrain/data/provenance.json` and `lunar_terrain/data/hapke_spectra.json`.
