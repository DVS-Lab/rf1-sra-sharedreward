# FEAT templates

`L1_task-sharedreward_model-1_type-act.fsf` is the authoritative activation template. It has 14 EVs and 34 contrasts, uses the double-gamma HRF, prewhitening, no FEAT registration, and `fmri(smooth) = 0`. Inputs must already be on the RF1 grid and smoothed to the approved measured target.

The two optional miss nuisance EVs use shape 3 when their files exist and shape 10 otherwise. Both are convolved like task regressors and carry zero weight in substantive contrasts.

`CONTRAST_CROSSWALK.tsv` maps names and cope numbers across the historical RF1, `r01-soi`, and aging templates. The aging vectors marked as different must not be treated as equivalent solely because their names or cope numbers match.

The [DMN pilot](../docs/DMN_NPPI_PILOT.md) uses `L1_task-sharedreward_model-1_type-nppi.fsf`
as a **source**, not a runnable FSF. `code/dmn_nppi_design.py` checks the old
matrix, expands the single historical miss and its interaction, and renders
38 original / 62 real EVs before confounds. The two-run
`L2_task-sharedreward_model-1_type-nppi-dmn.fsf` keeps all 35 COPE numbers.
Other PPI and L3 templates remain historical.
