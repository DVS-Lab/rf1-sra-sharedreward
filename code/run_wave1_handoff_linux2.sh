#!/usr/bin/env bash
# Launch the read-only map audit and private RF1 paper handoff; never launch a GLM.
set -euo pipefail
project=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$project"
aging=$(cd ../sharedreward-aging && pwd)
up=$(cd ../rf1-sra-linux2 && pwd)
py=${IMAGING_PYTHON:-/ZPOOL/data/tools/anaconda/tug87422/envs/sharedreward-phase0/bin/python}
"$py" -c 'import nibabel, numpy'
command -v setsid >/dev/null
for f in "$up/derivatives/behavioral/sharedreward/ses-01/ratings_summary.tsv" "$up/qc/run_qc.tsv" \
         "$aging/logs/records/exclusion-ledger/subject-status.tsv"; do
    [[ -s "$f" ]] || { echo "Missing required input: $f" >&2; exit 1; }
done
tag=wave1-group-inputs-$(date +%Y%m%d-%H%M%S)-$$
out="$project/derivatives/patel-wang-wave1/$tag"
args=(--output "$out" --check-images)
for tree in "$project/derivatives/fsl" "$aging/derivatives/fsl/rf1" "$@"; do
    [[ -d "$tree" ]] || { echo "Derivative root not available: $tree" >&2; exit 1; }
    args+=(--connectivity-root "$tree")
done
nohup setsid -f -w bash code/run_logged.sh --label "$tag" --include-full-log -- \
    "$py" code/wave1_handoff.py "${args[@]}" >"logs/$tag.nohup" 2>&1 </dev/null &
printf 'Started detached audit, not a model fit.\nHandoff: %s\nMonitor: tail -f %s/logs/%s.nohup\n' "$out" "$project" "$tag"
