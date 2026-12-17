# RF1 Wave 1 functional VS for Pari and Shenghan

## Which analyses to run

Use the existing [live activation handoff](../logs/records/20261216-080108_wave1-group-inputs-20261216-080108-3641317.md)
and [December 16 production nPPI cohort](../logs/records/20261216-193346_dmn-nppi-wave1-20261216-193346-440700.md).
Only a single activation group mean is new. This step does not fit another
participant model, decide exclusions, test a hypothesis against covariates,
or use the prior full-trial VS-seeded analysis.

[OSF F5TV6](https://doi.org/10.17605/OSF.IO/F5TV6), Dependent variable (H2/H3):
first localize reward > loss outcomes and constrain the result to limbic
striatum in the Oxford-GSK-Imanova Striatal Connectivity Atlas. Use the
Smith et al. (2009) DMN for connectivity. Compare the win-minus-loss effect
with a friend to the same effect with a stranger and with a computer.

**Implementation choices, not additional preregistered requirements** (2026-12-17):

1. Use the 315 imaging participants retained in Cooper's Wave 1 snapshot,
   regardless of ratings, age, IOS, cognitive or FEVS availability. The handoff
   reported zero retained runs flagged on its MRIQC sensitivity check. This
   is the existing imaging selection, not a claim that every exclusion in it
   was preregistered. Of 581 runs, 266 pairs enter as one fixed-effects
   estimate each; 37 run-1-only and 12 run-2-only participants use the
   retained L1. Never substitute an excluded run or an incomplete pair.
2. Localize on **activation COPE10**, the sum of the three reward-minus-loss
   effects (equal weights, no decision, neutral or missed EVs). One positive
   FLAME 1 intercept, no additional smoothing, deweighting or covariates.
   Follow the [historical n93 COPE10 settings](../derivatives/fsl/L3_task-sharedreward_model-1_type-act_n93/L3_task-sharedreward_type-act_cnum-10_cname-rew-pun_onegroup.gfeat/design.fsf):
   cluster-forming Z = 3.1 and cluster-corrected p < .05 over the whole-brain
   group support. This is a new [RF1 design](../templates/L3_template_wave1_vs_localizer_flame1.fsf),
   not the old sample. Group support requires every mask and positive COPE10
   VARCOPE; check DOF there. Reuse the sibling sharedreward-aging FEAT
   adapters for already aligned L1/L2 images, not its participants or model.
3. Intersect all surviving positive voxels with the bilateral limbic label
   (1, XML index 0) of FSL OISCA3, striatum-con-label-thr50-3sub-2mm.nii.gz,
   nearest-neighbor in MNI coordinates to the RF1 grid. Do not select peaks
   from the partner contrasts. This is a same-sample main-effect localizer;
   its weights are orthogonal to the two partner differences in task space,
   which does not guarantee statistical independence. Do not test the defining
   reward > loss effect in this ROI as independent confirmation.
4. Keep the **same** localized voxels with mask coverage and positive
   variance for both partner contrasts, both model families and every
   participant. Inspect counts in each hemisphere before interpretation.
   No fallback to an old seed, anatomical mask or looser threshold if empty.
   Use arithmetic means of signed COPEs, including zeros, not z statistics.
   H3 uses DMN physiology with a localized VS target; this is a modeling
   direction, not a causal direction. DMN-TPJ is a separate secondary analysis.

## Linux2

From a fresh shell, with the sibling checkouts used for the December handoff:

```bash
cd /ZPOOL/data/projects/rf1-sra-sharedreward
git pull --ff-only origin main && bash code/run_wave1_vs_linux2.sh
```

Launch once. The wrapper uses the sharedreward-phase0 Python and FSL, detaches
and prints the monitor command and private output path. It checks the original
production inputs (commit 171054f), not a new pilot. The newer BIDS timing
check runs read-only against each live pair of activation and DMN designs.
The script checks the actual design matrices and retained parent paths before
fitting. Wait for CHECK PASSED, COMMAND EXIT: 0 and the saved record path.
Commit only that aggregate Markdown record, never the private derivative.
On failure, inspect failure.txt and feat.log in the new directory. Do not
use partial results.

## Private outputs

Under `derivatives/patel-wang-wave1/wave1-vs-<timestamp>-<pid>/`:

- `completion.json` records the verified row count, mask counts and TSV hash.
- `neural_roi.tsv` joins by participant_id and session_id. neural_runs
  must match retained_runs. V_FS and K_FS are activation and DMN nPPI
  (friend win − friend loss) − (stranger win − stranger loss), COPE14.
  V_FC and K_FC replace stranger with computer, COPE16. A positive K
  means the win-minus-loss modulation of coupling is greater for friend,
  not that absolute coupling is positive. V and K have different units.
- `localizer.json`, `localizer.gfeat/`, `limbic.nii.gz`,
  `localized_vs.nii.gz`, `common_vs_support.nii.gz` and `vs_coverage.tsv`
  record the selection, actual extraction mask and participant coverage.
- For the [group builder](WAVE1_GROUP_MODELS.md), use
  `--roi-measures "$out/neural_roi.tsv" --roi-methods-json "$out/neural_roi_methods.json"`.
  This does not supply IOS, E or FEVS or sign off the imaging policy. Share
  only the approved output files through restricted lab access.
