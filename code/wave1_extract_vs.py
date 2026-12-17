#!/usr/bin/env python3
"""Extract phase-resolved COPE14/16 betas in a team-approved, fixed functional VS ROI."""
import argparse
import json
from pathlib import Path
import tempfile

import nibabel as nib
import numpy as np

from wave1_handoff import index, need, private_target, rows, sha, tsv


def extract(table, mask, note, out, dmn_table=None):
    """Estimate signed mean COPEs on one common support. No map-specific voxel sets."""
    need(note.read_text().strip(), "Missing VS localization/threshold/independence decision")
    tables = {"V": (table, "phase_resolved_activation", "localized_vs_activation")}
    if dmn_table:
        tables["K"] = (dmn_table, "phase_resolved_dmn_nppi", "smith_dmn_nppi_localized_vs_target")
    data = {key: index(rows(path), "participant_id", "contrast") for key, (path, _, _) in tables.items()}
    ids = sorted({pid for pid, _ in data["V"]})
    expected = {(pid, c) for pid in ids for c in ("FS", "FC")}
    need(ids and all(set(by) == expected for by in data.values()), "Require identical FS and FC participant sets")
    roi = nib.load(mask)
    raw = roi.get_fdata(dtype=np.float32)
    need(raw.ndim == 3 and set(np.unique(raw)) == {0, 1}, "Supply a nonempty binary localized VS mask")
    region = raw > 0

    def values(path):
        im = nib.load(path)
        need(im.shape == roi.shape and np.allclose(im.affine, roi.affine, rtol=0, atol=1e-4),
             f"ROI/image grid differs: {path}")
        v = im.get_fdata(dtype=np.float32)[region]
        need(np.isfinite(v).all(), f"Nonfinite value in localized VS: {path}")
        return v

    support = np.ones(int(region.sum()), dtype=bool)
    estimates, cov = {}, []
    for key, by in data.items():
        for pid in ids:
            for c, n in (("FS", "14"), ("FC", "16")):
                r = by[pid, c]
                need(r["family"] == tables[key][1] and r["session_id"] == "ses-01" and
                     r["cope"] == n and r["live_check"] == "passed" and
                     r["runs"] == data["V"][pid, "FS"]["runs"] and r["runs"] in ("1", "2", "1,2"),
                     f"Unverified source or different runs: {pid} {key}_{c}")
                v, m = values(r["varcope_path"]), values(r["mask_path"])
                need((v[m > 0] >= 0).all(), f"Negative in-mask variance: {pid} {key}_{c}")
                valid = (m > 0) & (v > 0)
                support &= valid
                estimates[pid, key, c] = values(r["cope_path"])
                cov.append(dict(participant_id=pid, session_id="ses-01", runs=r["runs"],
                                family=r["family"], contrast=c, localized_voxels=int(region.sum()),
                                participant_supported_voxels=int(valid.sum())))
    n = int(support.sum())
    for item in cov:
        item["common_voxels"] = n
    tsv(out / "vs_coverage.tsv", cov[0].keys(), cov)
    need(n > 0, "Empty common VS support; inspect coverage before extraction")
    common = np.zeros(roi.shape, np.uint8)
    common[region] = support
    support_path = out / "common_vs_support.nii.gz"
    nib.save(nib.Nifti1Image(common, roi.affine), support_path)
    observations = []
    for pid in ids:
        row = dict(participant_id=pid, session_id="ses-01", neural_runs=data["V"][pid, "FS"]["runs"])
        for key in data:
            for c in ("FS", "FC"):
                row[f"{key}_{c}"] = float(estimates[pid, key, c][support].mean(dtype=np.float64))
        observations.append(row)
    base = "neural_roi" if dmn_table else "activation_roi"
    provenance = (f"mask={mask.resolve()}; sha256={sha(mask)}; decision={note.resolve()}; sha256={sha(note)}; "
                  f"common_vs_support.nii.gz sha256={sha(support_path)}; mask and positive variance for "
                  f"all participants, contrasts and supplied families; {n} voxels")
    methods = {}
    for key, (path, _, method) in tables.items():
        for c in ("FS", "FC"):
            methods[f"{key}_{c}"] = dict(method=method, timing="phase_resolved_outcome", contrast=c,
                                         source=f"{path.resolve()}; sha256={sha(path)}",
                                         roi_provenance=provenance)
    tsv(out / f"{base}.tsv", observations[0].keys(), observations)
    (out / f"{base}_methods.json").write_text(json.dumps(methods, indent=2) + "\n")
    return len(ids), int(region.sum()), n


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--activation-inputs",required=True,type=Path)
    p.add_argument("--localized-vs-mask",required=True,type=Path)
    p.add_argument("--localizer-decision",required=True,type=Path)
    p.add_argument("--use-common-support",action="store_true",required=True,
                   help="Explicitly opt in to the same covered, positive-variance voxels across all subjects and both contrasts")
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args();a.output=private_target(a.output)
    need(not a.output.exists(),"Choose a new output directory");a.output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=a.output.parent) as tmp:
        out=Path(tmp)/"roi";out.mkdir(mode=0o700)
        total,region,common=extract(a.activation_inputs,a.localized_vs_mask,a.localizer_decision,out)
        need(not a.output.exists(),"Output appeared during build");out.rename(a.output)
    print(f"CHECK PASSED: {total} participants, two phase-resolved activation estimates each; shared support {common}/{region} VS voxels.")
