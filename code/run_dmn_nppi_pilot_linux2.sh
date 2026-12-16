#!/usr/bin/env bash
# Linux2: one paired RF1 baseline pilot. This launcher detaches itself.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/dmn_nppi_env.sh"
args=()
while (( $# )); do
    case "$1" in
        --design-only) args+=("$1"); shift ;;
        --subject) args+=("$1" "${2:?Expected RF1 ID}"); shift 2 ;;
        *) echo "Usage: $0 [--subject 10317] [--design-only]" >&2; exit 2 ;;
    esac
done
tag=dmn-nppi-pilot-$(date +%Y%m%d-%H%M%S)-$$
mkdir -p logs/runs
nohup setsid -f -w bash code/run_logged.sh --label "$tag" --include-full-log -- \
    "$py" -u code/run_dmn_nppi_pilot.py --handoff "$handoff" --tag "$tag" "${args[@]}" \
    >"logs/runs/$tag.nohup" 2>&1 </dev/null &
printf 'Launched detached pilot. Monitor: tail -f logs/runs/%s.nohup\n' "$tag"
printf 'Private output: derivatives/nppi-dmn-pilot/%s\nRun record after exit: logs/records/*_%s.md\n' "$tag" "$tag"
