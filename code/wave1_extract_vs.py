#!/usr/bin/env python3
"""Extract phase-resolved COPE14/16 betas in a team-approved, fixed functional VS ROI."""
import argparse
import json
from pathlib import Path
import tempfile

import nibabel as nib
import numpy as np

from wave1_handoff import index, need, private_target, rows, sha, tsv


def extract(table, mask, note, out):
    need(note.read_text().strip(), "Missing VS localization/threshold/independence decision")
    by=index(rows(table), "participant_id","contrast")
    ids=sorted({pid for pid,_ in by});need(ids and len(by)==2*len(ids),"Require FS and FC for every participant")
    roi=nib.load(str(mask));raw=roi.get_fdata(dtype=np.float32)
    need(raw.ndim==3 and set(np.unique(raw))=={0,1},"Supply a nonempty, binary localized VS mask")
    region=raw>0
    def values(path):
        im=nib.load(str(path))
        need(im.shape==roi.shape and np.allclose(im.affine,roi.affine,rtol=0,atol=1e-4),"ROI/image grid differs; do not silently resample")
        return im.get_fdata(dtype=np.float32)[region]
    support=np.ones(int(region.sum()),dtype=bool); cov=[]; counts={}
    for pid in ids:
        for c,n in [("FS","14"),("FC","16")]:
            r=by[pid,c]
            need(r["family"]=="phase_resolved_activation" and r["session_id"]=="ses-01" and
                 r["cope"]==n and r["live_check"]=="passed" and r["runs"]==by[pid,"FS"]["runs"],
                 "Need live-verified RF1 activation and consistent runs for each pair")
            v=values(r["varcope_path"]); m=values(r["mask_path"])
            need(np.isfinite(v).all() and np.isfinite(m).all(),"Nonfinite ROI variance or mask")
            valid=(m>0)&(v>0)
            counts[pid,c]=int(valid.sum()); support &= valid
    n=int(support.sum());need(n>0,"Empty common VS support; inspect coverage before extraction")
    observations=[]
    for pid in ids:
        row=dict(participant_id=pid,session_id="ses-01",neural_runs=by[pid,"FS"]["runs"])
        for c in ("FS","FC"):
            y=values(by[pid,c]["cope_path"])[support]
            need(np.isfinite(y).all(),"Nonfinite COPE within ROI")
            row["V_"+c]=float(y.mean(dtype=np.float64))
            cov.append(dict(participant_id=pid,contrast=c,localized_voxels=int(region.sum()),
                            participant_supported_voxels=counts[pid,c],common_voxels=n))
        observations.append(row)
    tsv(out/"activation_roi.tsv",observations[0].keys(),observations)
    tsv(out/"vs_coverage.tsv",cov[0].keys(),cov)
    common=np.zeros(roi.shape,np.uint8);common[region]=support
    nib.save(nib.Nifti1Image(common,roi.affine,roi.header.copy()),str(out/"common_vs_support.nii.gz"))
    provenance={k:{"method":"localized_vs_activation","timing":"phase_resolved_outcome","contrast":k[2:],
                   "source":f"{table.resolve()}; sha256={sha(table)}",
                   "roi_provenance":f"{mask.resolve()}; sha256={sha(mask)}; decision={note.resolve()}; sha256={sha(note)}; "
                                    f"common mask + positive VARCOPE over both contrasts/all retained participants, {n} voxels"}
                for k in ("V_FS","V_FC")}
    (out/"activation_roi_methods.json").write_text(json.dumps(provenance,indent=2)+"\n")
    return len(ids),int(region.sum()),n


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
