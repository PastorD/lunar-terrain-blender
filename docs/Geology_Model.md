# Age-aware crater and rock generation — 1.7.0

The extension now resolves a regional geology prior at the **actual detail focus**, samples individual crater ages, diffuses their profiles, and redistributes rocks around surviving rims and ejecta. Large boulders receive a third geometry tier. Rebuild terrain to use the new population model; **Upgrade Rock Detail** also updates older scenes without moving existing rocks.

## Choosing the inputs

In **N → Lunar → Geology, crater ages and rocks**, choose **Location prior** or **Custom surface age**. Ages are in **Myr**, with 1000 Myr = 1 Ga. A regional surface age is an upper limit; it does not make every crater equally old. The following lookup defaults are deliberately bounded to 5 km of the four landing coordinates. That radius is an engineering lookup guard, not a mapped geological-unit boundary.

| Location | Regional age used | Density k | Evidence and limits |
| --- | ---: | ---: | --- |
| Apollo 17, Taurus–Littrow | 3750 Myr | 1.000% | Mare samples span 3.7–3.8 Ga [4]; valley deposits are mixed. Density remains a photographic prior. |
| Chang’e-6, Apollo basin | 2800 Myr | 0.179% | Regional basalt age [5]; measured local rock CFA [2], transferred outside its sampled window. |
| Blue Ghost, Mare Crisium | 3500 Myr | 0.120% | Age is a working prior within ancient mare: LROC establishes >3 Ga [6], not an exact 3.5 Ga age. Density is photographic. |
| Chandrayaan-3, Shiv Shakti | 3700 Myr | 0.070% | Regional crater chronology [7]; centimetre rock density remains photographic. |
| Polar presets / latitude beyond ±80° | 4000 Myr | 0.179% | Explicit highland age prior and CE6 density analogue, not local measurements. |
| Other coordinates | User age/class | User k | No global geology or centimetre-rock map is implied. |

**Custom area abundance** accepts a locally measured CFA parameter or an explicit target. Zero disables modelled rocks. Fine fragments and sub-catalogue craterlets are separate artistic populations; set their controls to zero for the documented catalogue model alone. Changing coordinates resolves the prior again at build time. The panel describes the origin; the saved generation report describes the actual detail focus.

## Crater ageing and population

Zhang et al. (2026) constrain size-dependent topographic diffusion using 56,229 craters of **50–500 m diameter** [1]. We use their Table 2 values:

| Diffusion analogue | κ800 (m²/Myr) | Exponent φ | Used for |
| --- | ---: | ---: | --- |
| Chang’e-6 | 6.0 | 0.925 | CE6 |
| Apollo 15 mare | 3.5 | 0.775 | Apollo 17, Blue Ghost, manual mare |
| Apollo 16 highlands | 6.5 | 0.55 | CH3, polar and manual highlands |

Their diffusion law is κ(D) = κ800 (D / 800 m)^φ. **Applying it below 50 m is an extrapolation**, not a newly measured metre-scale calibration. Apollo 17 itself was excluded from that study because of secondary-crater contamination. The addon therefore labels its diffusion parameters as a mare analogue.

Our implementation solves the radial heat equation using conservative finite volumes, normalized radius q = r/R and diffusion time τ = κt/R². The initial analytic bowl and rim have d/D = 0.18. This is our shape template, not a recovered mission crater. Diffusion lowers rims and fills bowls. An assumed visibility threshold d/D = 0.025 defines lifetime T(D). Both initial shape and threshold are modelling choices.

The bundled CE6 catalogue contains an interior 40 × 40 m sample [2]. At each catalogue diameter, the model estimates a stationary recent formation rate from observed survivors divided by the reference residence time. Destination density is proportional to:

`N_CE6(D) × min(A_site, T_site(D)) / min(2800 Myr, T_CE6(D))`.

Individual ages are uniform on `[0, min(A_site, T_site)]`, corresponding to constant birth rate and a visibility cut-off. This is **not a Neukum chronology inversion or an early bombardment simulation**. Old surfaces reach equilibrium instead of accumulating unlimited small craters. Multiplying abundance remains an explicit user adjustment. A younger, larger crater removes an older centre inside its rim; surviving partial overlaps are additive relief, not a full ejecta excavation solver. Rejection slightly reduces the candidate density and is recorded.

The measured DEM remains the broad terrain source. New crater diameters are limited to less than four native grid postings and 10 m. This is a conservative ownership heuristic, **not detection of every existing crater**. We do not infer ages for craters already in the DEM or erase them. Finer mesh spacing does not increase measured DEM resolution. Sub-completeness 0.20–0.52 m craterlets remain explicitly artistic, although their sampled ages are bounded too.

## Rock density, craters and geometry

Li & Wu’s cumulative fractional area relation [3] is `F(>D) = k exp(-qD)`, where `q = 0.5648 + 0.01258/k`, k is a fraction and D is in metres. Differentiating area and dividing by πD²/4 gives the number-density integrand `n(D) = 4kq exp(-qD)/(πD²)`. We integrate each size band, draw a Poisson count over its circular support, and sample diameters from that distribution. Changing the maximum size extends a statistical tail; it does not guarantee a boulder at the cut-off.

Rock populations evolve through crater excavation, fragmentation and removal [8]. Our positional model is an **engineering interpretation** of that association: a bounded rim/ejecta enhancement and floor depletion fade with the parent’s relative degradation. Larger rock bands only receive enhancement from correspondingly larger synthetic parents. Background rocks remain possible, including material from older or distant events. The enhancement redistributes a fixed set of sampled diameters and counts; it does not multiply the measured area-wide abundance. Set **Rim / ejecta concentration** to zero for uniform placement. No extra lifetime multiplier is applied to k, which already describes a surviving rock population.

The report records expected and realized **nominal additive projected area**, not exact visible coverage after burial, occlusion and overlap. It also reports each size band's support radius. There is no universal fine-particle density or mineral texture assigned from rock k. No Diviner thermal boulder map is silently converted to centimetre-rock abundance. Coupling currently uses the synthetic crater catalogue; mapped DEM craters require an external geological interpretation to set local abundance.

The instancing bank contains 12 shapes at each of three geometry levels:

| Tier | Vertices per prototype | Selection |
| --- | ---: | --- |
| Small / distant | 42 | Diameter <0.15 m or angular diameter <1.5 mrad |
| Medium | 2562 | Resolved rocks below the boulder criterion |
| Large boulder | 10242 | Diameter ≥1 m by default and angular diameter ≥3 mrad |

Large meshes add intersecting broken joints, spalls and silhouette roughness. All tiers retain equivalent projected-diameter normalization. Mineral variation, dust, pits and fine grains use the existing Hapke-linked rock material. These are procedural interpretations, not scans. Detail choice is made at build/upgrade time; it does not update continuously when the camera moves.

## Inspecting and reproducing

Every build stores `Lunar_crater_catalog.json` in Blender's Text Editor, including crater coordinates relative to the detail focus, synthetic age, diameter, diffusion time, regional provenance and limitations. The location metadata object's `generation_report` includes density, counts, LOD totals and the catalogue text name. These survive saving the blend file and are removed with generated terrain.

Run `python tests/geology_model.py` with the official `bpy==5.2.1` wheel. It checks diffusion mass conservation and monotonic degradation, published units, age bounds, young-surface depletion, CE6 normalization, crater obliteration, fixed-count spatial conditioning, nine site priors, real terrain builds, mesh normalization, legacy rock upgrades and transactional cleanup. The install test additionally installs the actual ZIP through Blender's extension operator. Validation covers Linux CPU, not interactive GUI, GPU or other operating systems.

The example generator `tools/build_geology_example.py` creates a real-DEM Apollo 17 scene and renders its surface and a selected large boulder. It uses the same stochastic population without inserting a showcase rock. Older release examples are unchanged; rebuild them with 1.7 to update their populations.

## References

1. Zhang, Fa, Tong & Liu (2026), *Degradation Rate and Lifetime of Small Impact Craters on the Moon*, AGU Advances. [10.1029/2026AV002542](https://doi.org/10.1029/2026AV002542).
2. Zhao et al. (2025), *Characterization of Meter-to Hectometer-Scale Craters and Centimeter-Sized Rocks in the Chang’e-6 Landing Site Measured From Descent Imagery*. [10.1029/2025JE008960](https://doi.org/10.1029/2025JE008960). The derived catalogue retains its CC BY 4.0 attribution in the bundled provenance.
3. Li & Wu (2018), *Analysis of Rock Abundance on Lunar Surface From Orbital and Descent Images Using Automatic Rock Detection*. [10.1029/2017JE005496](https://doi.org/10.1029/2017JE005496).
4. Lunar and Planetary Institute, [Apollo 17 samples](https://www.lpi.usra.edu/lunar/missions/apollo/apollo_17/samples/).
5. *Lunar farside volcanism 2.8 billion years ago from Chang’e-6 basalts*. [10.1038/s41586-024-08382-0](https://doi.org/10.1038/s41586-024-08382-0).
6. LROC, [Blue Ghost landing region](https://lroc.im-ldi.com/images/1400).
7. *Geological mapping of Chandrayaan-3 landing area: New insights into provenance of materials, crater chronology and origin of rocks* (2025). [Publisher article](https://www.sciencedirect.com/science/article/pii/S0273117725000377).
8. Rüsch & Aussel (2024), rock fragmentation and population evolution. [10.1029/2024JE008626](https://doi.org/10.1029/2024JE008626).
