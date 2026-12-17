#!/usr/bin/env bash
# One fresh group fit, then matched activation and DMN nPPI extraction.
set -euo pipefail
umask 077
source "$(dirname "${BASH_SOURCE[0]}")/dmn_nppi_env.sh"
[[ $# == 0 ]] || { echo "Usage: bash code/run_wave1_vs_linux2.sh" >&2; exit 2; }
command -v flameo >/dev/null
report=derivatives/fsl/nppi-dmn/reports/dmn-nppi-wave1-20261216-193346-440700
for path in "$report"/{dmn_nppi_inputs.tsv,L1.tsv,L2.tsv,summary.json} \
    derivatives/fsl/nppi-dmn/provenance.json \
    "$FSLDIR"/data/atlases/{Striatum-Connectivity-3sub.xml,Striatum/striatum-con-label-thr50-3sub-2mm.nii.gz} \
    ../sharedreward-aging/code/{run_L3stats,run_preliminary_age}.py; do
    [[ -s "$path" ]] || { echo "Missing $path" >&2; exit 1; }
done
"$py" -c 'import nibabel.processing, pandas, matplotlib'
tag=wave1-vs-$(date +%Y%m%d-%H%M%S)-$$
out="$project/derivatives/patel-wang-wave1/$tag"
mkdir -p logs/runs
export PYTHONDONTWRITEBYTECODE=1
nohup setsid -f -w bash code/run_logged.sh --label "$tag" --include-full-log -- \
    "$py" -u code/wave1_vs_localizer.py --handoff "$handoff" --output "$out" \
    >"logs/runs/$tag.nohup" 2>&1 </dev/null &
printf 'Detached. Monitor: tail -f logs/runs/%s.nohup\n' "$tag"
printf 'After CHECK PASSED and exit 0: %s/neural_roi.tsv\n' "$out"
printf 'Record only: git add -- logs/records/*_%s.md\n' "$tag"
