#!/usr/bin/env bash
# Launch from a normal Linux2 shell. No interactive shell settings are changed.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/dmn_nppi_env.sh"
jobs=50
l2_jobs=5
mode=()
while (( $# )); do
    case "$1" in
        --jobs) jobs=${2:?Expected L1 concurrency}; shift 2 ;;
        --l2-jobs) l2_jobs=${2:?Expected L2 concurrency}; shift 2 ;;
        --resume|--audit-only) mode+=("$1"); shift ;;
        *) echo "Usage: $0 [--jobs 50] [--l2-jobs 5] [--resume|--audit-only]" >&2; exit 2 ;;
    esac
done
[[ "$jobs" =~ ^([1-9]|[1-4][0-9]|50)$ && "$l2_jobs" =~ ^[1-5]$ && ${#mode[@]} -le 1 ]] ||
    { echo "Use 1–50 L1 workers, 1–5 L2 workers and at most one mode." >&2; exit 2; }
tag=dmn-nppi-wave1-$(date +%Y%m%d-%H%M%S)-$$
mkdir -p logs/runs
nohup setsid -f -w bash code/run_logged.sh --label "$tag" --include-full-log -- \
    "$py" -u code/run_dmn_nppi.py --handoff "$handoff" --tag "$tag" \
    --jobs "$jobs" --l2-jobs "$l2_jobs" "${mode[@]}" \
    >"logs/runs/$tag.nohup" 2>&1 </dev/null &
printf 'Detached launcher started. Monitor: tail -f logs/runs/%s.nohup\n' "$tag"
printf 'Private reports: derivatives/fsl/nppi-dmn/reports/%s/\n' "$tag"
printf 'After exit: git add -- logs/records/*_%s.md\n' "$tag"
