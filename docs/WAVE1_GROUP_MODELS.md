# RF1 Wave 1 group models for Pari and Shenghan

Use `rf1-sra-sharedreward` for this RF1-only paper. The builder **reads** the
verified ratings and Cooper's adjudications from the sibling checkouts. It
does not edit BIDS, select new exclusions, refit FEAT, or write to REDCap.
Participant-level releases belong in an access-controlled, Git-ignored
derivative, not in a run record or the public repository.

## What already ran

| Quantity | Evidence and use |
|---|---|
| RF1 outcome-phase activation | [Production audit](../logs/records/phase-resolved-20261005-144746/audit.md): 655 runs, 346 people before imaging exclusions. For the retained sample use **COPE14** for friend minus stranger and **COPE16** for friend minus computer, each comparing win minus loss. COPE17 is a different, win-only contrast. |
| Full-trial VS-seeded PPI | This ran on Linux2. The [October run record](https://github.com/DVS-Lab/sharedreward-aging/blob/edda83a3597e8d1f168abf11ba000fe55318939c/logs/records/20261019-091356_L3-FLAME1-age-interactions-20261019-091356.md) and its retained-subject readiness table document activation and PPI. The handoff selects its RF1 rows only. The provisional VS seed, full-trial events, and earlier group models are not the registered outcome-phase VS–DMN estimates. |
| DMN network PPI (nPPI) | There is evidence of actual historical analysis, not just templates. The [SANS extractions](../derivatives/group_means/SANS) contain four nPPI cluster series and five nPPI series extracted in a thresholded VS mask, each with 93 values. The VS extracts include COPE14; there is no corresponding COPE16 VS extract in that set. [L1](../templates/L1_task-sharedreward_model-1_type-nppi.fsf) and [example L2](../templates/archive/L2_nppi_10402.fsf) document the historical model. Those extracts do not establish a participant/visit/run join, the current 315-person roster, or today's seed, timing and preprocessing. Do not join them by row position. No current audited outcome-phase connectivity cohort was found in the two repositories. |

The [registration](https://doi.org/10.17605/OSF.IO/F5TV6) specifies outcome-related
VS–DMN coupling, a Smith et al. (2009) DMN, and a reward > loss functional VS
localizer constrained to Oxford–GSK–Imanova limbic striatum. It does not
unambiguously pick a seed direction. A DMN physiological regressor with
extraction in VS and a VS physiological regressor with extraction in DMN are
different models. The former most closely follows the legacy VS extracts;
neither is a substitute for the other. DMN–TPJ is secondary.

## Build a dated release on Linux2

A records-only build uses Python 3.9+ and Git. `--check-images` additionally
uses NumPy/nibabel and reads Linux2 NIfTIs. Use the existing Phase 0 Python.
From a fresh bash SSH session the short launcher detaches this exact audit,
prints its output/log paths and accepts optional additional legacy derivative
directories as positional arguments:

```bash
cd /ZPOOL/data/projects/rf1-sra-sharedreward
git pull --ff-only origin main && bash code/run_wave1_handoff_linux2.sh
```

Equivalent expanded command (run **one**, not both):

```bash
(
  set -e
  cd /ZPOOL/data/projects/rf1-sra-sharedreward
  git pull --ff-only origin main
  py=/ZPOOL/data/tools/anaconda/tug87422/envs/sharedreward-phase0/bin/python
  "$py" -c 'import nibabel, numpy'
  test -s ../rf1-sra-linux2/derivatives/behavioral/sharedreward/ses-01/ratings_summary.tsv
  test -s ../sharedreward-aging/logs/records/exclusion-ledger/subject-status.tsv
  tag="wave1-group-inputs-$(date +%Y%m%d-%H%M%S)"
  out="$PWD/derivatives/patel-wang-wave1/$tag"
  nohup setsid -f -w bash code/run_logged.sh --label "$tag" --include-full-log -- \
    "$py" code/wave1_handoff.py --output "$out" --check-images \
      --connectivity-root "$PWD/derivatives/fsl" \
      --connectivity-root /ZPOOL/data/projects/sharedreward-aging/derivatives/fsl/rf1 \
      >"logs/$tag.nohup" 2>&1 </dev/null &
  printf 'Handoff: %s\nMonitor: tail -f %s/logs/%s.nohup\n' "$out" "$PWD" "$tag"
)
```

Add another `--connectivity-root` for a *specific*, known legacy RF1
derivative tree if it lives elsewhere. Missing roots and unreadable
directories fail rather than being reported as zero runs. The discovery
table identifies candidate FEAT directories, session if encoded, design
file, and presence of COPE/VARCOPE 14 and 16. A directory hit is not an
approval. Scans are bounded; an empty search is not proof that no other
copy exists. To investigate separately from any failed live image check,
run the same builder into a **new** output directory without
`--check-images` and with the desired search roots.

On success share the **aggregate** Markdown record in `logs/records/`.
The release directory is private by default. Grant read/traverse access to
the two approved researchers through the lab's project ACL or place a copy
in the approved restricted collaboration area. Do not make it world-readable.
Do not commit the tables, survey exports or localizer scores.

## Files to use

| File in the release | How to use it |
|---|---|
| `participants.tsv` | One row per Wave 1 `participant_id,session_id`; raw PsychoPy cells and signed `X_FS/X_FC`, ratings eligibility/reason, age, recorded sex, retained runs and run strategy. Motion, median whole-brain tSNR and coverage are arithmetic means over **retained runs only**. Scientific columns remain `n/a` until supplied. |
| `run_exclusions.tsv` | Both planned runs for every baseline ID, including absent inputs. Distinguishes explicit task/QC exclusions and reasons from runs outside the frozen inventory. The additional MRIQC columns are diagnostic only. |
| `model_membership.tsv` | One row per participant, hypothesis family and contrast; `eligible` and individual reasons. Imaging alone never requires valid post-task ratings. FEVS is only required in vulnerability models. Combined models require their specific contrast's measures. |
| `activation_inputs.tsv` | Phase-resolved COPE, VARCOPE and mask per participant × FS/FC. Two retained runs use fixed effects; one uses that actual L1. In the current release 22 previously paired participants are re-pointed to L1. |
| `fulltrial_vs_ppi_inputs.tsv` | Separate paths for the **comparison** PPI family, not the manuscript's H3/H4 neural scores. No model runner reads this as activation or as `K`. |
| `connectivity_inventory.tsv` | Discovery results for the explicitly scanned Linux2 roots. |
| `summary.json`, `provenance.json` | Aggregate counts, readiness by hypothesis, source names/hashes, scripts, and scoring evidence. Records-only output says `live_image_checks: false`; a live pass reads actual masks, COPEs and VARCOPEs and checks activation parents and signed L1 contrast rows. |

On the December 10 records build: **352** on the baseline roster, **330**
complete six-cell ratings, **286** pass behavioral QC, **315** retain
imaging (581 runs), **260** meet both. These are not the Ns for all models.
The ratings rule requires all six items, variation across them, and loss ≤ win
for *each* partner. A within-partner tie passes. Neither an absent rating
nor a behavioral reversal is a reason to throw out an imaging-only run.
Use the [verified upstream source policy](https://github.com/DVS-Lab/rf1-sra-linux2/blob/0971f7b324063bbe049330c859d20acf7ba3f59f/docs/sharedreward-wave1-ratings.md);
do not average duplicate REDCap/PsychoPy administrations, reinterpret an empty REDCap
field as noncollection, or shift scores based on the Slack description.
−5…+5 is 11 values; 0…11 inclusive is 12. Any transfer needs the actual
REDCap value labels, occasion, partner/stimulus crosswalk and duplicate policy.
REDCap migration is separate and unnecessary for using the verified ratings.

### Imaging exclusions and the registration

Cooper's [rule and metric definitions](https://github.com/DVS-Lab/sharedreward-aging/blob/edda83a3597e8d1f168abf11ba000fe55318939c/docs/EXCLUSION_POLICY.md)
use fMRIPrep FD, tSNR from the smoothed FEAT input and a coverage rule, in addition
to source validity and >25% missed trials. They are not literally the MRIQC IQMs
named in F5TV6. As an explicit comparison, the handoff takes the original MRIQC
`fd_mean` and `tsnr` in upstream `qc/run_qc.tsv` and recomputes Q3+1.5×IQR and
Q1−1.5×IQR, respectively, over the same 655 task-ready RF1 Wave 1 runs (inclusive
quartiles, strict inequalities). It does not use another project's outlier flags
or change any exclusion. In the December snapshot 34 of 655 task-ready runs cross a
comparison fence; none of those 34 is among the 581 retained runs. Document the reference population, metric difference, extra
coverage criterion, and the decision to use this roster before fitting imaging
models, via `--imaging-policy-note`. If the decision is a different roster, do
not use that switch as an override: generate reviewed, consistently re-pointed
manifests first.

## Supply the scientific covariates

Start from the header in `approved_measures_template.tsv`. Supply a private TSV
with unique BIDS `participant_id`, `session_id=ses-01` and **only the columns
that have been verified**. Subsets are allowed. Missing values are empty or
`n/a`; zero is a value. An accompanying JSON maps each supplied column to its
documented source/visit, scale, scoring procedure and freeze version:

```json
{
  "IOS_friend": "<confirmed Wave 1 friend IOS item, version, date/linkage and source>",
  "IOS_stranger": "<confirmed Wave 1 stranger IOS item, version, date/linkage and source>",
  "E": "<approved outcome-blind composite; indicators, scoring units/direction, weights and missingness>",
  "FEVS": "<approved Financial Exploitation Vulnerability Scale scoring, visit and source>"
}
```

These are example fields, **not** approvals or scores. IOS uses 1–7; the
builder computes `C = IOS_friend − IOS_stranger`. It never substitutes
`X_FS` for closeness. The known December cognitive workbook covers adults
55+ only. Obtain younger participants' data or document the administration
limits before calling an E-adjusted analysis a lifespan model. Verify
assessment occasion, duplicates, and raw versus age-normed scores.
To compare with the 2024 Social Doors export, add
`--historical-ios ../rf1-sra-socdoors/code/rf1_covariates_2024_09_09.csv`.
Its exact-ID, paired values go to a separate reconciliation table; they never
populate primary covariates or apply Social Doors exclusions.

Add these flags to the build, always using a new dated output:

```bash
--approved-measures "$wave1_survey_tsv" --methods-json "$scoring_json" \
--imaging-policy-note "$dated_decision"
```

## Neural outcomes

**H2:** freeze the localized VS mask (reward > loss, anatomical constraint,
localizer provenance, threshold/independence, grid and support policy) before
examining partner or age associations. No historical mask is the default.
If the team selects a **common** within-ROI support (run mask and positive
VARCOPE across both contrasts and all retained participants), extract as follows.
Inspect the number of voxel locations retained and `vs_coverage.tsv`; do not
assume all of the localized VS survived. This command makes subject-level
mean *COPE betas*, not means of z statistics:

```bash
"$py" code/wave1_extract_vs.py --activation-inputs "$handoff/activation_inputs.tsv" \
  --localized-vs-mask "$localized_vs" --localizer-decision "$localizer_note" \
  --use-common-support --output "$new_roi_dir"
```

Rebuild with `--roi-measures "$new_roi_dir/activation_roi.tsv"
--roi-methods-json "$new_roi_dir/activation_roi_methods.json"`.
If a different extraction/support is approved, supply its provenance and
values explicitly. Participant-specific `neural_runs` must match Cooper's
retained runs exactly.

**H3:** the [Linux2 inventory](../logs/records/20261216-080108_wave1-group-inputs-20261216-080108-3641317.md)
found the existing full-trial VS PPI, not a verified phase-resolved DMN cohort.
The [technical pilot passed](../logs/records/20261216-113439_dmn-nppi-pilot-20261216-113439-2177967.md).
Use the [RF1-only production workflow](DMN_NPPI_WAVE1.md) for DMN physiology
and whole-brain interaction maps. Its audited input table is not a VS extraction.
For a candidate,
verify subject/session/retained L1 parents, canonical outcome and decision
timing, 6-mm harmonized input/no additional smoothing, confounds, WM/CSF or
network nuisance treatment as applicable, physiological time series, exact
DMN component/derivation and VS localization, interaction vectors in actual
`design.con`, and COPE/VARCOPE, grid and estimability. Before extracting K,
freeze the VS localizer and support rule. Do not
use the physiology/main-network contrast or substitute vmPFC for the DMN.

After verification, import the signed connectivity estimates as `K_FS` and
`K_FC`, with retained `neural_runs` and separate metadata for each column:
`method` = `smith_dmn_nppi_localized_vs_target` or
`localized_vs_seed_smith_dmn_target`, `timing` = `phase_resolved_outcome`,
`contrast` = `FS` or `FC`, plus specific `source` and `roi_provenance`.
For externally derived V use `localized_vs_activation` and the same fields.
For example, combine separately verified V and K using the participant/visit
keys (never row position); K can accompany the surveys while V is supplied
as a separate ROI table. Estimates must represent the same retained runs.

## Run group models after the corresponding inputs are approved

All commands take a handoff directory, model family and **new, private**
results directory. Use the existing run logger around major Linux2 runs.
`wave1_group_models.R` uses base R, aligns images by ID, checks full rank
and residual df, and stops if a required contrast has no eligible rows.
It does not fall back to a reduced model when a measure is unavailable.

```bash
Rscript code/wave1_group_models.R "$handoff" H1_experience "$results/h1-experience"
Rscript code/wave1_group_models.R "$handoff" H2_VS_ROI "$results/h2-vs"
Rscript code/wave1_group_models.R "$handoff" H3_VS_DMN_ROI "$results/h3-vs-dmn"
Rscript code/wave1_group_models.R "$handoff" H2_activation_maps "$results/h2-wholebrain-design"
# Only after freezing the proposed four-way baseline:
Rscript code/wave1_group_models.R "$handoff" H1_vulnerability "$results/h1-fevs" --four-way-baseline
Rscript code/wave1_group_models.R "$handoff" H4_nested_common "$results/h4" --four-way-baseline
```

H1 experience and H2/H3 ROI use separately signed FS and FC outcomes and
centered age × E × C with all lower-order terms. H1.3 uses FEVS as the
outcome. H4 compares the behavioral baseline with the same model plus V and K
on **identical cases within contrast**, and reports adjusted R² and its change.
`--neural-interactions` optionally adds the proposed A×E×V and A×E×K
expansion to H4. Confirm its purpose and estimability first. Age, E, C and
predictors entering interactions are centered on that model's retained cases.
Sex and FD/tSNR are available for prespecified sensitivity analyses; these
single-dataset primary formulas do not silently add a dataset dummy.

For H2 whole-brain follow-up, the R command writes an FSL design matrix,
contrasts, group file, column names and matched ordered COPE/VARCOPE/mask
list. **It does not run FLAME or perform whole-brain correction.** ROI and
behavior tables give two-sided 95% intervals and *uncorrected* p-values.
Freeze the specific tests, multiple-comparison families and whole-brain
inference settings before reporting results. The registration distinguishes
ROI hypotheses and corrected whole-brain follow-ups.
