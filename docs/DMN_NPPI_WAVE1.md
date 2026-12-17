# RF1 Wave 1 DMN nPPI cohort

The [Linux2 pilot](../logs/records/20261216-113439_dmn-nppi-pilot-20261216-113439-2177967.md)
passed both L1s, fixed-effects L2 and the signed FS/FC checks. The production
launcher uses the [same model](DMN_NPPI_PILOT.md) and the live-checked
[December 16 imaging handoff](../logs/records/20261216-080108_wave1-group-inputs-20261216-080108-3641317.md).
It fits the pilot pair again in the production tree. The pilot, activation,
upstream inputs and pooled full-trial VS PPI stay in place.

## Launch once on Linux2

```bash
cd /ZPOOL/data/projects/rf1-sra-sharedreward
git pull --ff-only origin main &&
  bash code/run_dmn_nppi_linux2.sh --jobs 50 --l2-jobs 5
```

Use the default handoff and FSL installation from the pilot. No Conda
activation required. The launcher detaches with `nohup setsid` and prints a
`tail -f` command. Ctrl-C stops tail only. A launcher PID is not proof of
success. The job first rechecks the private pilot, source checksums, FSL
version, atlas, Cooper's ledger, and activation input paths. It estimates
space from pilot file sizes and requires that estimate plus 10% free.
This is an estimate, not a quota reservation.

- L1: up to 50 **runs**, including each run's 10 spatial regressions, design
  validation, one FEAT fit and output checks. Not 50 pairs. No ratings,
  survey, additional motion or new neutral-condition exclusions.
- L2: after L1s finish, up to 5 fixed-effects jobs for retained pairs whose
  **two** L1s passed. FSL submission and numerical-library parallelism are
  limited per worker. A failed L1 blocks its pair, never a silent downgrade.
- Expected: 581 L1s; 266 paired L2s; 37 run-1-only and 12 run-2-only cases
  using the retained L1. The same identities/runs must be present on resume.

## Verify and hand off

Wait for `CHECK PASSED: DMN nPPI 581 L1, 266 fixed-effects L2, 49 single runs;
630 FS/FC maps for 315 participants.` and `COMMAND EXIT: 0`. Push only the
specific Markdown record printed by the launcher, including on failure.

Models, checksums and reports are private under
`derivatives/fsl/nppi-dmn/`. Each successful attempt has
`reports/<tag>/dmn_nppi_inputs.tsv` with participant, session, runs, strategy,
contrast, COPE number, COPE/VARCOPE and mask paths. The manifest is published
only after a final read of both contrasts for every participant. COPE14 is
friend vs stranger and COPE16 friend vs computer, both win minus loss.
For a pair, the selected map is `copeN.feat/stats/cope1.nii.gz`; for a
single run it is `stats/copeN.nii.gz`. Use the manifest, not directory
counts. These are whole-brain interactions. The [December 16 production](../logs/records/20261216-193346_dmn-nppi-wave1-20261216-193346-440700.md)
passed. Next use [VS localization and extraction](WAVE1_VS.md) for K_FS and K_FC.
That workflow reads the original production snapshot and checks timing with
the new validator. Do not resume or refit the completed production to extract ROIs.

## After an interruption or failure

Inspect `reports/<tag>/summary.json`, `L1.tsv`, `L2.tsv`, and `workers/`.
If the launcher failed before creating production provenance, fix the reported
preflight problem and use the original command. Otherwise, once the previous
job and its children are idle, run:

```bash
bash code/run_dmn_nppi_linux2.sh --resume --jobs 50 --l2-jobs 5
```

This revalidates checked models and retries unfinished units in new attempt
directories. Changed or corrupt *verified* models stop release for review;
they are not overwritten. A lock prevents overlapping cohort jobs. To check
existing fits without fitting anything, use
`bash code/run_dmn_nppi_linux2.sh --audit-only`.
