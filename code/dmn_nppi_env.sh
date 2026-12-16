#!/usr/bin/env bash
# Shared Linux2 setup for the detached DMN pilot and production launchers.
cd "$(dirname "${BASH_SOURCE[0]}")/.."
project=$(pwd)
source code/project_config.sh
handoff=${WAVE1_HANDOFF:-"$project/derivatives/patel-wang-wave1/wave1-group-inputs-20261216-080108-3641317"}
py=${IMAGING_PYTHON:-/ZPOOL/data/tools/anaconda/tug87422/envs/sharedreward-phase0/bin/python}
export FSLDIR=${FSLDIR:-/usr/local/fsl}
export PATH="$FSLDIR/share/fsl/bin:$PATH"
export FSLOUTPUTTYPE=NIFTI_GZ FSLSUB_PARALLEL=1
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export TARGET_FWHM_MM=6 FSL_DERIVATIVES_ROOT="$project/derivatives/fsl"
export HARMONIZED_ROOT="$project/derivatives/harmonized" BIDS_ROOT CONFOUNDS_ROOT
unset DISPLAY
"$py" -c 'import nibabel, numpy'
for tool in setsid nohup feat feat_model fsl_glm; do
    command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
for file in "$handoff"/{summary.json,provenance.json,run_exclusions.tsv,activation_inputs.tsv} \
            "$FSLDIR/etc/flirtsch/ident.mat" "$REFERENCE_GRID"; do
    [[ -s "$file" ]] || { echo "Missing $file" >&2; exit 1; }
done
