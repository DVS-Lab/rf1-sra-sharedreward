# 91k activation engineering pilot • opt-in only

**December 2026:** [technical validation and launch notes](https://github.com/DVS-Lab/sharedreward-aging/blob/main/docs/cifti/TECHNICAL_VALIDATION.md). The shared `code/cifti/technical-engine` is called only by the aging technical-pilot driver. Phase fits live under RF1 engineering-v3/technical-v1/{original,adaptive}/phase. They are not full-trial data or production-approved coverage. Keep design and coverage receipts intact. No upstream writes or cohort launch.

### Linux2 collaboration

See [AGENTS.md](../../AGENTS.md). Private means off GitHub, not owner-only.
Use the lab login shell and check its inherited umask before launching. Keep
sensitive scratch and secrets separate from published outputs. Do not copy
modes from a workstation. Use Git fast-forwards for code updates.

The RF1 `code/cifti/permission-compat.json` table maps **only** the exact file
hashes of the audited permissions patch to prior computation keys (RF1
`51cf68f4`, aging `da4ddb7e`). `source_sha256` records actual source hashes in
new project metadata. A further edit uses its own digest. All data, container,
configuration and result checks remain in force. Do not regenerate the table
to bypass stale inputs or rewrite an old completion receipt.

No FEAT/AFNI production writes. Only code/cifti, tests/cifti, docs/cifti and private, ignored derivatives/cifti-pilot/VERSION. The default is preview, --pilot opts into a bounded stage, --resume rechecks before skipping. No production switch. No invocation of run_logged, L1stats or the production fMRIPrep wrappers. Use python -B. Before deployment verify code/config checksums, remote, branch and local instructions. Do not push logs, data, plots with participant details, or manifests.

## Linux2 • engineering-v3

Use Bash after the pooled inventory. The RF1 runner knows no pooled paths. Its input is the approved filtered export of the baseline manifest and not a pre-QC directory glob.

```bash
cd /ZPOOL/data/projects/rf1-sra-sharedreward
conda activate sharedreward-phase0
export FSLDIR=/usr/local/fsl
export PATH="$PWD/code/cifti:$FSLDIR/share/fsl/bin:$PATH"
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1 FSLSUB_PARALLEL=1
rf=(python -B code/cifti/pilot.py --config code/cifti/example.json --manifest /ZPOOL/data/projects/sharedreward-aging/derivatives/cifti-pilot/engineering-v3/inventory/rf1.tsv)
python -B -m unittest discover -s tests/cifti -v
"${rf[@]}" --help
"${rf[@]}" fixture --pilot --resume
"${rf[@]}" design --dry-run
"${rf[@]}" design --pilot --resume
"${rf[@]}" coverage --pilot --resume
"${rf[@]}" wb-hole --pilot --resume
"${rf[@]}" status
"${rf[@]}" validate
```

The above stages were exercised on Linux2. All 7 retained runs (4 participants) matched the reference design and contrast matrices exactly. Signal proxy ranges: left 98.80–99.14%, right 98.89–99.12%. Neighbor-based baseline median (range) in mm: L 4.88 (3.91–5.79), R 5.19 (3.88–5.81); not a target recommendation. See phase/summary-rf1/{diagnostics.png,baseline.tsv,coverage-thresholds.tsv}. Workbench hole test: zero difference. Independent synthetic adaptive check in workbench-control/smoothing.json: four components 4.67–4.80 mm, 5 mm diagnostic target ±0.35. The prior failed synthetic attempt lacked the fixture meshes in the private mount. Use local copies in the working directory or real read-only RF1 surfaces. The adapter can see only the current pilot working directory and upstream fMRIPrep; future older-dataset smoothing needs isolated copies of the verified surfaces.

**Optional ribbon-proxy diagnostic**: call with --config, --manifest as above, --vm (binary MNI 2 mm ROI), --vs (positive MNI 2 mm seed), --pilot --resume. Requires the pilot Workbench adapter first on PATH. Do not run alongside another RF1 transaction. No reviewed support is emitted. Per-run geometry.png, proxy.dscalar.nii, regions.tsv, sources.json and method.json in ribbon-proxy/UNIT. Uses a static field of view and the boldref mask transformed to the anatomical grid by the ITK pull transform, native ribbon mapping (no dilation), MSMSulc sphere and ADAP_BARY_AREA with cortex mask and individual areas. Contrast with fMRIPrep's 10 mm nearest dilation before resampling. Field-of-view and mask fractions are weighted proxies, not percentages of directly measured vertices. ROI membership uses at least half mapped weight. OFC = aparc medial + lateral orbitofrontal, frontal pole = aparc frontalpole. The vmPFC label is inverse-warped via ANTs. VS = positive part of the provided mask intersected with CIFTI subcortex; mask support here is nearest-neighbor sampling of the MNI brain mask, not native projection. No replay of per-frame motion, susceptibility correction or exact interpolation. Confirm registration and mask provenance before inference.

Surface FILM uses the induced mesh of supported vertices, retaining only complete original triangles and storing original-vertices.txt. Isolated vertices stop the fit. On Linux2, zero-padded surface series produced a failed SVD during prewhitening. Never replace prewhitening with OLS to work around this.

Stop on any error; use the detached helper in the companion handoff for long stages. **Not run**: only after evidence review and with valid support configured (see below):

```bash
"${rf[@]}" l1 --variant original --pilot --resume
"${rf[@]}" l2 --variant original --pilot --resume
"${rf[@]}" smooth --pilot --resume
"${rf[@]}" l1 --variant adaptive --pilot --resume
"${rf[@]}" l2 --variant adaptive --pilot --resume
"${rf[@]}" validate
```

## Gates

- The parent inventory checks 91,282 brainordinates, cortex vertex indices, 32k counts, volume indices, affine, structure sequence, temporal axis and raw timing; the fingerprint includes the omitted-vertex complement. Review registration, source corrections and generating options against subject reports. The upstream container requests fsLR, MNI152NLin6Asym and 91k; these defaults are not proof of each file's origin. An existing midthickness pair is required. If absent, check native white/pial and registration spheres; derive subject-specific surfaces only after verifying the exact registration chain. Never replace them with a group mean.
- **No support inferred from the mesh.** coverage writes finite, mean, sample SD, tSNR, positive nonconstant signal proxy, acquisition, projection, valid and vertex area/voxel volume arrays. Without reviewed evidence the latter support sources are unknown (NaN) and valid is explicitly proxy-only. Missing scan FOV, susceptibility dropout and postprojection filling cannot be resolved from this proxy. The medial wall is outside the model axis. Summary thresholds show counts, not variable-N inference. Review native alignment and dropout separately.
- To advance, obtain the actual ribbon-sampling geometry, transformed acquired FOV, pre-fill valid weights, sampling transform chain and volume labels. Audit partial ribbon intersections, prior dilation, valid native vertex resampling to fsLR, and subcortical alignment. Workbench -volume-to-surface-mapping -ribbon-constrained supports -bad-vertices-out and -output-weights-text. **Source-specific reconstruction is pending Linux2 inventory**. Do not fabricate support. Supply a private support_root with one UNIT.dscalar.nii per inventory unit, exactly two binary maps acquisition, projection on that run's axis. UNIT.dscalar.json must record source_sha256, support_sha256, mapping_method, projection_method, reviewed=true and timing_nuisance_registration_reviewed=true after actual review. independent_rois maps region names to independently specified single-axis-matched mask paths (document source and registration first). vmPFC/OFC/frontal pole and VS definitions are not yet supplied. Never project the 6-mm images.
- Change the config version before replacing existing coverage or changing an input. For an independent kernel comparison use a separate version; repeat inventory/design/QC but never relaunch preprocessing just to change kernel. Resume never deletes or repairs a collision. A busy lock is a stop, not a request to remove the lock. verify checks artifact hashes, not whether every requested scientific stage has occurred. Commands inside logs may reference pre-rename private attempt paths.
- Mask-aware neighbor FWHM is an engineering estimate from demeaned lag correlations and physical edge lengths. Surface edges use subject midthickness, x/y/z face neighbors stay within each label. At least 40 edges and positive correlations are necessary but do not guarantee reliability. Subcortical target search uses the mean of available axes only when all three are estimable. Bounded initialization by variance subtraction, then bracketing; each candidate starts from the same masked input. No merged labels, zero-filling correction or sharpening. The 5-mm value is a diagnostic only. Review nonconvergence, excess, local variation and residual smoothness before interpretation. The unmodified scan is always referenced externally. Workbench estimation is probed, not an independent validation of the custom estimator.
- Activation uses real feat_model design generation, 14 EV / 34 contrast RF1 or caller-provided full-trial template, no temporal or spatial FEAT filtering. Compare generated design.mat and design.con with original FEAT; non-neutral nonestimability stops. One scaling factor 10,000 / median original valid grayordinate intensity per run, retained across variants (not necessarily FEAT's volumetric scale). FILM autocorrelation smoothing uses HCP-like surface --sa --ms=15 --epith=5 and volume --sa --ms=5, processing each volume label separately, no BOLD dilation. NiBabel splits/reassembles by explicit indices, not Workbench. Residuals, DOF, scalar names, positive VARCOPE support and original FILM outputs remain local. No unwhitened fallback. One-run passthrough is exact; fixed effects use inverse variance, reciprocal summed precision and summed run DOF on intersection only. Outside support is NaN, not a measured zero. Keep neutral slots but ignore 7–9 and 20–22.
- Pilot only. Prewhitening quality on participant data, normalization parity, a common reference atlas, full run costs and cohort targets remain unresolved. Nothing authorizes production, PPI or age/ratings inference.

References: [HCP task FILM](https://github.com/Washington-University/HCPpipelines/blob/master/TaskfMRIAnalysis/scripts/TaskfMRILevel1.sh), [Workbench smoothing](https://www.humanconnectome.org/software/workbench-command/-cifti-smoothing), [ribbon mapping](https://www.humanconnectome.org/software/workbench-command/-volume-to-surface-mapping).
