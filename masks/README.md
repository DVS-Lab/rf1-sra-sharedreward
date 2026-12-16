# Masks

This directory retains historical Shared Reward seed and network masks. Filenames alone are not provenance. A mask may be used in production only after its coordinate space, source/citation, thresholding, resampling history, and checksum are documented.

`seed-VS.nii.gz` is the historical ventral-striatum seed. PPI validation is intentionally downstream of the activation and Phase 0 harmonization work.

## Smith RSN10 maps used by the Wave 1 DMN pilot

The ten signed, unthresholded `networkmasks/nan_rPNAS_2mm_net000[0-9].nii.gz`
maps are already on the RF1 grid (57 × 70 × 54, 2.70 × 2.70 × 2.97 mm),
despite the 2mm filenames. Use the stored weights directly; do not threshold,
binarize, flip or resample them again. [Checksums](networkmasks/RSN10.sha256)
are verified before extraction. Their affine matches the RF1 reference;
the legacy maps' transform codes (2/2) differ from the reference (4/4).

Provenance check (2026-12-16): the native `vol0000.nii` … `vol0009.nii`
arrays exactly match the corresponding zero-based volumes of the lab's
[Smith 2009 RSN10 file](https://github.com/DVS-Lab/sharedreward-aging/blob/1b6f377/masks/PNAS_Smith09_rsn10.nii.gz)
(SHA-256 `dc0e5213014476e460f7badd8f027c28177186c8346717ddc1b740f42c54fca7`).
Resampling each native component to the RF1 affine/shape with nibabel
`resample_from_to(..., order=1)` for comparison gave whole-array Pearson
r > 0.999999 for each matching pair and |r| < 0.087 for all other pairs.
This verifies order and sign, not the exact historical reslicing command
(see commits `2443a9e` and `d538199`). The original worker selects index 3
as DMN, 7 as ECN. These are **not** functional VS localizer masks.
