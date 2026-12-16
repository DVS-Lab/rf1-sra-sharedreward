# RF1 Wave 1: outcome-phase DMN nPPI pilot

This is a **technical pilot**, not a new group analysis. The
[December 16 inventory](../logs/records/20261216-080108_wave1-group-inputs-20261216-080108-3641317.md)
verified retained imaging inputs (315 participants, 581 runs), not a
current DMN nPPI cohort. We test the direction used in the historical
DMN analysis: **DMN physiology → whole-brain interaction maps**. The arrow
denotes model setup, not causal direction. Later extraction in an approved
functional VS ROI would yield the two K measures in the
[paper handoff](WAVE1_GROUP_MODELS.md). This pilot does not define the VS
mask, extract K, refit activation, or use the full-trial VS-seeded PPI.

## Run on Linux2

```bash
cd /ZPOOL/data/projects/rf1-sra-sharedreward
git pull --ff-only origin main && bash code/run_dmn_nppi_pilot_linux2.sh
```

The launcher sets thread limits, unsets DISPLAY, uses the sharedreward-phase0
Python and FSL, and detaches with `nohup setsid` under `run_logged.sh`. Follow
the exact `tail -f` command printed by the launcher. Ctrl-C stops tail only.
The launcher returning is **not** completion. Wait for `CHECK PASSED: DMN nPPI
pilot`, `COMMAND EXIT: 0` and the saved record path. Share only the final
`logs/records/*_dmn-nppi-pilot-*.md` for that attempt.

Default input: `derivatives/patel-wang-wave1/wave1-group-inputs-20261216-080108-3641317`.
Set `WAVE1_HANDOFF` to the absolute directory of a newer live-verified
handoff if needed. The pilot checks Cooper's ledger hashes, retained runs
and both activation entries, then uses the first sorted retained pair. No
ratings filter or extra MRIQC exclusions. Optional `--subject 10317` must
also pass the pair checks. `--design-only` stops after the two independent
preflights; the ordinary command includes these preflights automatically.

## What changes and what stays the same

- Start from the [previous worker](https://github.com/DVS-Lab/rf1-sra-sharedreward/blob/2e8f87e/code/L1stats.sh)
  and [network FSF](../templates/L1_task-sharedreward_model-1_type-nppi.fsf).
  Use ten **separate** `fsl_glm -i BOLD -d MAP -o TS --demean -m MASK`
  spatial regressions on [signed Smith RSN10 maps](../masks/README.md),
  masked by that run's verified activation FEAT mask. The DMN is index 3
  (zero-based). ECN 7 and the other eight networks are main effects only.
- Use the same harmonized 6-mm total-target BOLD for extraction and FEAT.
  The header supplies TR and volume count. Do not add the old 6-mm blur.
  Use the current TEDANA-plus-confounds matrix, double-gamma task HRFs,
  prewhitening, no temporal filtering, no FEAT watcher or time-series plots.
- Recheck the activation timing files against the canonical BIDS events.
  The [renderer](../code/dmn_nppi_design.py) uses 14 psychological EVs
  (including distinct missed decision and missed outcome), 10 network EVs
  and 14 task × DMN interactions. Absent optional events use empty EVs.
  Preserve the historical derivatives of networks and interactions, with
  no orthogonalization: 38 original / 62 real columns before confounds.
- Verify both original and real historical vectors against the activation
  crosswalk, transferring the weights to **interaction** columns. Confirm
  the generated FSL matrices before each fit and again in its output.
  Check the networks, actual interaction products modulo lower-order terms,
  contrast names, weights, estimability and residual degrees of freedom.

| COPE | DMN interaction | Nonzero real columns, one-based |
|---|---|---|
| 14 (FS) | (friend win − loss) − (stranger win − loss) | −39, +41, +43, −45 |
| 16 (FC) | (friend win − loss) − (computer win − loss) | +35, −37, −39, +41 |

Keep all 35 slots. COPE35 is physiology, not connectivity. Ignore neutral
contrasts 7–9 and 20–22 for substantive checks and interpretation. FSL can
zero a pure absent neutral contrast; that exception never applies to FS or FC.

## Outputs and decision

Each attempt gets a fresh ignored `derivatives/nppi-dmn-pilot/<tag>/` tree.
The two L1 fits run concurrently **after** the serial preflights. Only verified
L1 parents with identity standard-space links go to the
[fixed-effects L2](../templates/L2_task-sharedreward_model-1_type-nppi-dmn.fsf)
(`mixed_yn=3`). Check actual L2 parent order, two-row mean design, RF1 grid,
masks, finite estimates, z statistics and in-mask variances. See
`completion.json` for the FS/FC maps only after success. For problems, keep
the attempt and inspect the failing step's log, FEAT `report_log.html` and
`logs/` under the private tree.

The [Linux2 pilot passed](../logs/records/20261216-113439_dmn-nppi-pilot-20261216-113439-2177967.md).
The [cohort launcher](DMN_NPPI_WAVE1.md) follows retained runs, using the
actual L1 for one-run cases and L2 only for retained pairs. No pilot file
is promoted to the manuscript or the general activation workflow.
