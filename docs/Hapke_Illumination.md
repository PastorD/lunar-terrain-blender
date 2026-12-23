# Spectral Hapke (2012) lunar illumination — 1.8.0

Version **1.8.0** upgrades Lunar Terrain from a single-band (566 nm) direct-Sun shader weight to a **3-band spectral Hapke (2012) radiative-transfer and lunar illumination system** in native Blender 5.2+ Cycles Shader Nodes, accompanied by an inspectable reference Open Shading Language (OSL) shader (`lunar_terrain/hapke_osl.py`), analytical selenographic UTC Sun/Earth ephemerides, Neckel & Labs (1994) solar limb darkening, Glenar et al. (2019) Earthshine, and physical luminance ($\text{cd/m}^2$) / $\text{EV}_{100}$ exposure calibration.

Existing v1.1–1.7 `.blend` scenes, monochrome mission look presets (`APOLLO`, `CHANGE`, `BLUEGHOST`, `CH3`), and offline 566 nm parameter lookups remain backwards-compatible; clicking **Update Lighting and Materials** automatically upgrades Schema 1–2 materials in place to Schema 3.

---

## 1. Why upgrade the v1.1–1.7 shader?

Planetary image simulators such as **USGS ISIS3** (`HapkeLROC`) [2, 3], **CORTO** [14], **SurRender** [15], **PANGU** [16], **SISPO** [17], **Villa et al. (2023)** [18], and **ShadowNav** [19] highlight four physical regimes that standard single-band Blender node approximations miss:

1. **Multi-bounce illumination in permanently shadowed regions (PSRs) and anti-Sun slopes**: When a Hapke BRDF $f_r(\mathbf{s}, \mathbf{v})$ is wired directly into a `Diffuse BSDF` colour socket and gated by $\mu_0 = \mathbf{n}\cdot\mathbf{s} > 0$, every slope facing away from the Sun receives **zero surface albedo** (`Color = 0`). That extinguishes 100% of secondary crater-wall bounce light on anti-Sun slopes, lunar-night Earthshine, and rover/habitat spotlights, while over-brightening cast shadows on Sun-facing floors with the Sun's zero-phase opposition surge.
2. **Spectral phase reddening and double-bounce shadow reddening**: Lunar regolith single-scattering albedo $w(\lambda)$ rises steeply from 415 nm to 643 nm, increasing multiple scattering at longer wavelengths and causing lunar reflectance to redden with phase angle $\alpha$ [2, 5]. Inside shadowed craters illuminated by sunlit walls, solar irradiance multiplies the regolith reflectance **twice** ($S(\lambda)\,M_1(\lambda)\,M_2(\lambda)$), shifting secondary light toward noticeably warmer/redder hues [4].
3. **Grazing polar penumbrae and solar limb darkening**: Near the lunar poles, a $0.53^\circ$ solar disc skimming crater rims produces kilometre-scale penumbrae where only the outer solar photosphere is visible. Because photospheric limb darkening is stronger in blue light than in red light [7, 8], deep penumbrae both dim and redden relative to a uniform solar disc.
4. **Selenographic Sun/Earth geometry, Earthshine, and physical radiometry**: Polar and nearside illumination studies depend simultaneously on topocentric Sun azimuth/elevation, optical + physical libration of the Earth (`~1.9°` disc), phase-dependent Earthshine irradiance [6], and physical sensor exposure ($\text{EV}_{100}$) [4].

Unlike OSL-only planetary shaders (which disable Cycles GPU rendering and cannot compile inside official headless `bpy` wheels lacking `oslquery`), Schema 3 builds modular native Cycles `ShaderNodeTree` sub-groups (`HAPKE • roughness geometry` and `HAPKE • band kernel`) plus Blender 5.2's native `ShaderNodeRaycast`, running on both **CPU and GPU**. `lunar_terrain/hapke_osl.py` is bundled alongside for CPU OSL pipelines and independent code inspection.

---

## 2. Multi-band Hapke (2012) radiative transfer

For each spectral band $\lambda \in \{643\text{ nm (R)}, 566\text{ nm (G)}, 415\text{ nm (B)}\}$, the bidirectional reflectance distribution function $f_{r,\lambda}(i, e, \alpha)$ ($\text{sr}^{-1}$) follows Hapke (1981, 1984, 2002, 2008, 2012) [1] and the LROC Wide Angle Camera (WAC) convention of Sato et al. (2014) [2] and USGS ISIS3 `HapkeLROC.cpp` [3]:

$$
f_{r,\lambda}(i, e, \alpha) = K(\phi)\,\frac{w_\lambda}{4\pi}\,\frac{\mu_{0e}}{\mu_{0e} + \mu_e}\,\Big[\big(1 + B_{SH,\lambda}(\alpha)\big)\,P_\lambda(\alpha) + M_\lambda\!\left(\frac{\mu_{0e}}{K(\phi)}, \frac{\mu_e}{K(\phi)}\right)\Big]\,\big(1 + B_{CB}(\alpha)\big)\,\frac{S(i, e, \psi; \bar{\theta})}{\mu_0}
$$

where $\mu_0 = \cos i = \mathbf{n}\cdot\mathbf{s}$, $\mu = \cos e = \mathbf{n}\cdot\mathbf{v}$, $\cos\alpha = \mathbf{s}\cdot\mathbf{v}$, and $\psi$ is the azimuthal angle between the incidence and emergence planes.

### Shared achromatic roughness and top-layer porosity

- **Macroscopic roughness $S(i, e, \psi; \bar{\theta})$**: Unresolved sub-pixel slope roughness $\bar{\theta}$ transforms $(\mu_0, \mu)$ into effective cosines $(\mu_{0e}, \mu_e)$ and mutual shadowing $S(i, e, \psi; \bar{\theta})$ using Hapke (1984; 2012 Ch. 12) [1]. Because $\bar{\theta}$ is a geometric surface property, `HAPKE • roughness geometry` is evaluated once per ray and shared across all three spectral channels.
- **Porosity factor $K(\phi)$**: When top-layer filling factor $\phi = 0$ (the LROC WAC orbital inversion convention [2]), $K = 1$. When $\phi > 0$ (such as in-situ Chang'e-4 rover inversions with $\phi \approx 0.21$ [11]), equant-grain porosity follows Hapke (2008) and USGS ISIS3 `HapkeLROC.cpp` [3]:
  $$K(\phi) = \frac{-\ln\!\big(1 - 1.209\,\phi^{2/3}\big)}{1.209\,\phi^{2/3}}$$
  scaling both the prefactor $K(\phi)$ and the $H$-function arguments $\mu_{0e}/K(\phi)$ and $\mu_e/K(\phi)$.

### Opposition surges, phase functions, and multiple scattering

- **Shadow-hiding (`SHOE`) and coherent backscatter (`CBOE`)**:
  $$B_{SH,\lambda}(\alpha) = \frac{B_{SH0,\lambda}}{1 + \tan(\alpha/2)/h_{SH,\lambda}}, \qquad B_{CB}(\alpha) = \frac{B_{CB0}}{2(1 + x)^2}\left(1 + \frac{1 - e^{-x}}{x}\right), \quad x = \frac{\tan(\alpha/2)}{h_{CB}}$$
  with a regular Taylor branch $1 - \frac{9}{4}x$ for $x < 10^{-3}$.
- **Single-particle phase function $P_\lambda(\alpha)$**:
  - *Two-lobe Henyey–Greenstein (`2HG`, default)*: $c_\lambda \in [-1, 1]$ (positive backward, negative forward, matching Sato et al. 2014 Eq. 6 [2]):
    $$P_{\text{2HG}}(\alpha) = \frac{1 + c_\lambda}{2}\frac{1 - b_\lambda^2}{(1 - 2b_\lambda\cos\alpha + b_\lambda^2)^{3/2}} + \frac{1 - c_\lambda}{2}\frac{1 - b_\lambda^2}{(1 + 2b_\lambda\cos\alpha + b_\lambda^2)^{3/2}}$$
  - *Two-term Legendre polynomial (`LEGENDRE`, for in-situ rover fits [10, 12])*:
    $$P_{\text{Leg}}(\alpha) = \max\!\left(0,\; 1 + b_{1,\lambda}\cos\alpha + b_{2,\lambda}\,\tfrac{1}{2}(3\cos^2\alpha - 1)\right)$$
- **Multiple scattering $M_\lambda(x_0, x_1)$**:
  - *Isotropic (`IMSA`, default)*: $M(x_0, x_1) = H(x_0, w_\lambda)\,H(x_1, w_\lambda) - 1$ using Hapke's (1993, 2002) logarithmic $H$-function approximation ($<0.8\%$ error across $w \le 0.99$).
  - *First-order anisotropic (`MIMSA`, optional, Hapke 2002 Eq. 23 [1])*: Retains exact Helmholtz reciprocity under interchange $x_0 \leftrightarrow x_1$ using first Legendre moment $a_1 = 3 b_\lambda c_\lambda$ (for `2HG`) or $a_1 = b_{1,\lambda}$ (for `LEGENDRE`):
    $$M_{\text{aniso}}(x_0, x_1) = \left(1 - \tfrac{1}{2}a_1 x_0\right)(H_1 - 1) + \left(1 - \tfrac{1}{2}a_1 x_1\right)(H_0 - 1) + \left(1 + \tfrac{1}{4}a_1\right)(H_0 - 1)(H_1 - 1)$$

### CIE 1931 Linear Rec.709 colorimetry and phase-colour behaviour

Piecewise-linear integration of the LROC WAC `(643, 566, 415 nm)` bands against the CIE 1931 $2^\circ$ standard observer under D65 white-point adaptation yields the row-normalized Linear Rec.709 transform (`lunar_terrain/photometric_math.py`):

$$
\begin{bmatrix} R_{\text{709}} \\ G_{\text{709}} \\ B_{\text{709}} \end{bmatrix}
=
\begin{bmatrix}
+0.752901 & +0.338235 & -0.091136 \\
-0.001291 & +0.860558 & +0.140733 \\
-0.015219 & +0.184118 & +0.831101
\end{bmatrix}
\begin{bmatrix} f_{643} \\ f_{566} \\ f_{415} \end{bmatrix}
$$

Each row sums to `1.000000`, guaranteeing exact monochrome identity whenever the three bands are equal, while matching full 7-band `(321–689 nm)` CIE tristimulus integration within `< 0.63%` across LROC mare and highland spectra. Because LROC WAC blue bands frequently have wider shadow-hiding widths $h_{SH,415} > h_{SH,643}$ and lower $w_{415} < w_{643}$, the evaluated 3-band reflectance reproduces both the subtle **small-phase opposition bluing regime** ($\alpha \lesssim 15^\circ$) and **monotonic post-opposition phase reddening** across $\alpha = 15^\circ \to 75^\circ$ reported by Sato et al. (2014, Sec. 5.4) [2] and Shkuratov et al. (2011) [5].

---

## 3. 5-ray solar umbra gate and secondary PSR bounce

To preserve 100% exact direct-Sun Hapke photometry on lit terrain and throughout soft solar penumbrae while restoring physically valid multi-bounce reflectance inside full shadows, Schema 3 casts **five `ShaderNodeRaycast` visibility probes** from $\mathbf{p} + 2\text{ mm}\,\mathbf{n}_g$ toward the solar disc center and four orthonormal solar limb points at $1.05\tan(\theta_\odot / 2)$:

- **Direct solar & penumbra branch** (`any ray unoccluded`, $\mathbf{n}_g\cdot\mathbf{s} > -1.05\tan(\theta_\odot/2)$, $\mu_0 > 0$, `Sun energy > 0`): Evaluates `DiffuseBSDF(Roughness = 0, Color = Tint * pi * f_Hapke_Rec709)`. Every Monte Carlo shadow ray Cycles shoots across the finite solar disc is weighted seamlessly without any penumbra boundary seam.
- **Full umbra / PSR / Earthshine / spotlight branch** (`all 5 solar disc rays occluded`, anti-Sun slopes $\mu_0 \le 0$, or lunar night): Switches cleanly to `DiffuseBSDF(Roughness = theta / 45°, Color = Tint * r_hd_Rec709)`, where $r_{hd}(\mu_e; \lambda)$ is the hemispherical-directional reflectance integrated via $2 \times 2$ Gauss–Legendre quadrature over the incident hemisphere:
  $$r_{hd}(\mu_e; \lambda) = \int_{2\pi} f_{r,\lambda}(i', e, \alpha')\,\cos i'\,d\Omega_i' \approx \sum_{q=1}^{4} w_q\,f_{r,\lambda}(i_q, e, \alpha_q)\,\mu_{0,q}$$
  Using four shared-geometry quadrature nodes matches 24×24 Gauss–Legendre integration within `0.6%–4.2%` across LROC spectra, obeys $0 \le r_{hd} < 1$, and automatically produces **directional-Hapke-first-bounce $\times$ hemispherical-Hapke-second-bounce** illumination inside shadowed craters with double-bounce spectral reddening ($R/B_{\text{shadow}} \approx 2.08$ vs $R/B_{\text{sunlit}} \approx 1.53$ at Apollo 17), consistent with Wagner & Robinson (2025, Eq. 3) [4].

Setting **Indirect PSR & Earthshine bounce** off (`0`) reverts strictly to the single-Sun direct closure for ablation comparisons.

---

## 4. Limb darkening, selenographic ephemeris, Earthshine, and $\text{EV}_{100}$

- **Neckel & Labs (1994) solar limb darkening**: On the Blender 5.2 `Lunar Sun` light node tree (and the camera-visible world solar disc), radial photospheric darkening follows $I_\lambda(\mu_\odot) / I_\lambda(1) = 1 - u_\lambda(1 - \mu_\odot)$ with $u_{\text{RGB}} = (0.52, 0.60, 0.74)$ [7, 8], normalized per channel by $1 / (1 - u_\lambda/3)$ so full-disc solar irradiance is unchanged (`0.10%` rendered difference) while deep grazing penumbrae redden by `~8.5%`.
- **UTC selenographic Sun & Earth ephemeris**: `lunar_terrain/illumination.py` implements Meeus (1998, Ch. 25, 47, 53) [13] solar/lunar orbital elements and Cassini's laws with major optical and physical libration terms ($\rho, \sigma, \tau$) and topocentric parallax. Entering any ISO-8601 UTC timestamp (e.g. Apollo 17 landing `1972-12-11T19:54:57Z`, Chandrayaan-3 `2023-08-23T12:33:00Z`, Chang'e-6 `2024-06-01T22:23:00Z`) sets topocentric Sun and Earth azimuth, elevation, angular diameter, heliocentric distance (AU), and Earth phase angle (`~0.05°–0.15°` analytical precision). Farside sites correctly place Earth below the horizon (`-42.7°` at Chang'e-6) and zero Earthshine.
- **Glenar et al. (2019) Earthshine & visible Earth disc**: Diurnal-average visible Earthshine peaks at `0.085 W/m²` (`10.8 lx`, yielding `~0.25 cd/m²` or $\text{EV}_{100} \approx 1$ on highland regolith at full Earth) and follows a cloud/ocean forward-scattering-adjusted phase curve with inverse-square Earth–Moon distance scaling [6, 4]. When **Visible Sun / Earth discs** is enabled, the world shader renders a camera-only `~1.9°` 3D phase-illuminated crescent/gibbous Earth disc at the computed topocentric Earth vector without adding artificial sky fill.
- **Physical $\text{EV}_{100}$ radiometry mode**: Using 1 AU AMO solar illuminance $E_v = 127{,}500\text{ lx}$ ($1{,}361\text{ W/m}^2$) and ISO 2720 middle-gray calibration ($\text{EV}_{100} = \log_2(L / 0.125\text{ cd m}^{-2})$) [4], **Physical EV100** locks `Sun energy = 1 / r_AU²` and maps target camera $\text{EV}_{100}$ directly to Cycles exposure stops (`14–15` for sunlit surfaces, `3–7` for ShadowCam-like PSR secondary bounce, `0–2` for lunar-night Earthshine). Every build writes predicted luminances, $\text{EV}_{100}$ values, Bond albedo, hemispherical albedo, and phase-reddening ratios into `Lunar_photometry_report.json`.

---

## 5. Photometric data provenance, presets, and explicit limitations

| Appearance / mode | Spectral basis | Parameters & conventions | Provenance and limits |
| --- | --- | --- | --- |
| `LROC_SPECTRAL` | 3-band CIE Rec.709 (`643/566/415 nm`) | Exact 7-band NASA PDS `WAC_HAPKEPARAMMAP_7BAND v1.1` cell at bundled mission sites (or full cube after **Download 7-Band LROC Map**); exact 566 nm + offline LROC mare–highland slope elsewhere in `70°S–70°N` | Regional $1^\circ \times 1^\circ$ (`~30 km`) orbital inversion ($K=1$, $B_{CB0}=0$) [2]; not centimetre-scale local grain photometry. |
| `POLAR_HIGHLAND` | 3-band CIE Rec.709 (`643/566/415 nm`) | Median across 1,496 valid high-latitude southern highland tiles (`60°S–68°S`) from `WAC_HAPKEPARAMMAP_7BAND v1.1` | Explicit polar highland analogue; LROC orbital maps terminate at `70°S/N`. |
| `CE3_INSITU` | 3-band CIE Rec.709 | Chang'e-3 Yutu PCAM mare regolith (`2HG`, $B_{CB0} = 0.36$ CBOE) | In-situ rover photometry (Jin et al. 2015; Xu, Hapke et al. 2022) [9]. |
| `CE4_INSITU` | 3-band CIE Rec.709 | Chang'e-4 Yutu-2 VNIS Von Kármán regolith (`LEGENDRE`, $\phi = 0.21$ porosity) | In-situ rover spectrophotometry (Lin et al. 2020; Yang et al. 2020) [10, 11]. |
| `CE5_INSITU` | 3-band CIE Rec.709 | Chang'e-5 LMS young Em4 mare regolith (`LEGENDRE`, $K=1$) | In-situ lander multispectral fit (Wang et al. 2024) [12]. |
| `APOLLO`, `CHANGE`, `BLUEGHOST`, `CH3` | Monochrome 566 nm + display tint | Exact 566 nm LROC WAC regional prior + reference exposure/tint | Preserves v1.1–1.7 art-directed reference studies [2]. Note: in `CH3` (`69.5°S`, row 139, col 32), raw PDS 604/643 nm `h_SH = 0.0` boundary clamping is regularized from adjacent `68.5°S` row 138 and flagged in `hapke_spectra.json`. |

### Scope and limitations

- **Cycles BSDF closure architecture**: Because Cycles does not expose arbitrary custom C++ BSDF importance samplers to Python extensions, Schema 3 combines an exact direct-Sun 3-band Hapke closure (across sunlit terrain and 100% of the solar penumbra) with an Oren–Nayar-weighted 3-band hemispherical Hapke closure in full umbra. Under secondary bounce or multiple artificial lamps, first-bounce sunlit emission is exact directional Hapke while umbra reception uses $r_{hd}(\mu_e; \lambda)$, not full 4D bidirectional Hapke per arbitrary point light.
- **3-band RGB vs hyperspectral transport**: Cycles renders three RGB colour channels rather than $N$-wavelength spectral hero rays; double-bounce RGB multiplication agrees closely with 3-channel tristimulus transport across smooth lunar Vis–NIR slopes (`415–643 nm`) but does not model UV (`< 360 nm`) or thermal IR (`> 2 µm`) self-heating.
- **Analytical ephemeris precision**: The built-in Meeus/Cassini ephemeris achieves `~0.05°–0.15°` topocentric accuracy without external dependencies; precision spacecraft landing/navigation analysis should supply JPL SPICE (`DE440` / `MOON_PA_DE440`) azimuth and elevation directly in Manual mode.

---

## 6. Validation summary

Run `.venv/bin/python tests/hapke_illumination.py` (plus `tests/photometry.py`, `tests/roughness.py`, `tests/geology_model.py`, `tests/registration_restriction.py`, and `tests/install_extension.py`) on Blender 5.2.1 (`bpy==5.2.1`):

- **Helmholtz reciprocity**: `< 6.3e-16` relative error across 2HG, porosity + CBOE, and 2-term Legendre + MIMSA through $89.9^\circ$.
- **USGS ISIS3 `HapkeLROC.cpp` agreement**: `< 5.2e-16` relative error across $\phi \in [0, 0.41]$ and CBOE.
- **Cycles Schema 3 rendered radiance vs `spectral_analytic`**: `0.29%` max RGB relative error across 5 spectral/porous/Legendre/MIMSA geometries (`4.36e-5` on `tests/photometry.py`; `1.43e-6` across 8 extreme oblique geometries in `tests/roughness.py`).
- **Secondary PSR bounce & penumbra**: Zero anti-Sun bounce when disabled (`0.0`), positive secondary bounce with $+36.4\%$ double-bounce $R/B$ reddening when enabled, `0.10%` limb-darkening full-disc irradiance conservation, and `+8.5%` deep-penumbra limb reddening without step seams.

---

## 7. Primary references

1. Hapke, B. (1981, 1984, 2002, 2008, 2012), *Theory of Reflectance and Emittance Spectroscopy* (2nd ed.), Cambridge University Press. [10.1017/CBO9781139025683](https://doi.org/10.1017/CBO9781139025683); anisotropic multiple scattering: *Icarus* 157, 523–534, [10.1006/icar.2002.6853](https://doi.org/10.1006/icar.2002.6853); porosity: *Icarus* 195, 918–926, [10.1016/j.icarus.2008.01.003](https://doi.org/10.1016/j.icarus.2008.01.003).
2. Sato, H., Robinson, M. S., Hapke, B., Boyd, A. K., & Denevi, B. W. (2014), *Resolved Hapke parameter maps of the Moon*, J. Geophys. Res. Planets 119, 1775–1805. [10.1002/2013JE004580](https://doi.org/10.1002/2013JE004580). NASA PDS product `WAC_HAPKEPARAMMAP_7BAND v1.1`.
3. USGS Astrogeology Science Center, *ISIS3 `HapkeLROC` & `PhotoModel` implementation* (`isis/src/lro/apps/lrowacphomap/HapkeLROC.cpp`). [ISIS Documentation](https://isis.astrogeology.usgs.gov/).
4. Wagner, R. V., & Robinson, M. S. (2025), *Illumination Conditions in Lunar Permanently Shadowed Regions*, J. Astron. Space Sci. 42(4), 97–118. [10.5140/JASS.2025.42.4.97](https://doi.org/10.5140/JASS.2025.42.4.97).
5. Shkuratov, Y., Kaydash, V., Korokhin, V., Velikodsky, Y., Opanasenko, N., & Videen, G. (2011), *Optical measurements of the Moon as a tool to study its surface*, Planet. Space Sci. 59, 1326–1371. [10.1016/j.pss.2011.06.011](https://doi.org/10.1016/j.pss.2011.06.011).
6. Glenar, D. A., Stubbs, T. J., Schwieterman, E. W., Robinson, T. D., & Livengood, T. A. (2019), *Earthshine as an illumination source at the Moon*, Icarus 321, 841–856. [10.1016/j.icarus.2018.12.025](https://doi.org/10.1016/j.icarus.2018.12.025).
7. Neckel, H., & Labs, D. (1994), *Solar limb darkening 1986–1990 ($\lambda\lambda$ 303 to 1099 nm)*, Solar Physics 153, 91–114. [10.1007/BF00712494](https://doi.org/10.1007/BF00712494).
8. Mazarico, E., Neumann, G. A., Smith, D. E., Zuber, M. T., & Torrence, M. H. (2011), *Illumination conditions of the lunar polar regions using LOLA topography*, Icarus 211, 1066–1081. [10.1016/j.icarus.2010.10.030](https://doi.org/10.1016/j.icarus.2010.10.030).
9. Jin, W., Zhang, H., Yuan, Y., Yang, Y., Shkuratov, Y. G., et al. (2015), *In situ optical measurements of Chang'e-3 landing site in Mare Imbrium: 2. Photometric properties of the regolith*, Geophys. Res. Lett. 42, 8312–8319, [10.1002/2015GL065789](https://doi.org/10.1002/2015GL065789); Xu, X., Hapke, B., Zhang, H., et al. (2022), *Astron. Astrophys.* 665, A15, [10.1051/0004-6361/202243412](https://doi.org/10.1051/0004-6361/202243412).
10. Lin, H., Lin, Y., Yang, W., He, Z., Hu, S., Wei, Y., et al. (2020), *New insight into lunar regolith from Chang'e-4 lunar penetrating radar and Visible and Near-Infrared Imaging Spectrometer*, Astron. Astrophys. 638, A35. [10.1051/0004-6361/201937327](https://doi.org/10.1051/0004-6361/201937327).
11. Yang, Y., Lin, H., Liu, Y., Lin, Y., Wei, Y., Hu, S., et al. (2020), *Space weathering and porous properties of lunar regolith at the Chang'e-4 landing site*, Geophys. Res. Lett. 47, e2020GL087080. [10.1029/2020GL087080](https://doi.org/10.1029/2020GL087080).
12. Wang, X., Chen, J., Ling, Z., Zhang, J., Li, B., Qiao, L., et al. (2024), *Photometric Analysis and Mineralogical Characterization of Lunar Regolith at the Chang'e-5 Landing Site*, Remote Sensing 16(16), 3053. [10.3390/rs16163053](https://doi.org/10.3390/rs16163053).
13. Meeus, J. (1998), *Astronomical Algorithms* (2nd ed.), Willmann-Bell (Ch. 25, 47, 53).
14. Pugliatti, M., Piccolo, C., Franzese, V., & Topputo, F. (2023), *CORTO: The Celestial Object Rendering TOol at DART Lab*, Sensors 23(23), 9595. [10.3390/s23239595](https://doi.org/10.3390/s23239595).
15. Lebreton, J., Brochard, R., Baudry, M., Jonniaux, G., Salah, A. H., Kanani, K., et al. (2021), *Image simulation for space applications with the SurRender software*, arXiv:2106.11322. [10.48550/arXiv.2106.11322](https://doi.org/10.48550/arXiv.2106.11322).
16. Parkes, S., Martin, I., Dunstan, M., & Matthews, D. (2004–2024), *Planet Surface Simulation with PANGU*, Space Technology Centre, University of Dundee.
17. Pajusalu, M., Iakubivskyi, I., Schwarzkopf, G. J., Knuuttila, O., Väisänen, T., et al. (2022), *SISPO: Space Imaging Simulator for Proximity Operations*, PLOS ONE 17(3), e0263882. [10.1371/journal.pone.0263882](https://doi.org/10.1371/journal.pone.0263882).
18. Villa, J., McMahon, J., & Nesnas, I. A. D. (2023), *Physically-Based Rendering for Planetary Exploration using Blender*, IEEE Aerospace Conference. [10.1109/AERO55745.2023.10115794](https://doi.org/10.1109/AERO55745.2023.10115794).
19. Cauligi, A., Swan, R. M., Ono, M., & Nesnas, I. A. D. (2023), *ShadowNav: Crater-Based Localization for Nighttime and Permanently Shadowed Region Lunar Navigation*, IEEE Aerospace Conference. [10.1109/AERO55745.2023.10115984](https://doi.org/10.1109/AERO55745.2023.10115984).
