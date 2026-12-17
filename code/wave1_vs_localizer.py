#!/usr/bin/env python3
"""RF1 Wave 1: localize VS from activation alone, then extract matched V and K."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import traceback
import xml.etree.ElementTree as ET

import nibabel as nib
from nibabel.processing import resample_from_to
import numpy as np

import dmn_nppi_design as design
import phase_resolved_activation as act
import run_dmn_nppi as dmn
import run_dmn_nppi_pilot as pilot
from wave1_extract_vs import extract
from wave1_handoff import ROOT, approved, index, locations, need, private_target, rows, sha, tsv

TEMPLATE = ROOT / "templates/L3_template_wave1_vs_localizer_flame1.fsf"
REPORT = dmn.BASE / "reports/dmn-nppi-wave1-20261216-193346-440700"
AGING = ROOT.parent / "sharedreward-aging/code"
LABEL = "striatum-con-label-thr50-3sub-2mm.nii.gz"
# First six EVs: C loss/win, F loss/win, S loss/win. No other EVs.
SIGNS = {10: [-1, 1, -1, 1, -1, 1], 14: [0, 0, -1, 1, 1, -1], 16: [1, -1, -1, 1, 0, 0]}


def write_mask(path, data, ref):
    need(data.any(), f"Empty {path.name}; no fallback permitted")
    nib.save(nib.Nifti1Image(data.astype(np.uint8), ref.affine), path)


def limbic(atlases, ref, out):
    """The FSL summary labels are one-based; do not sample a 4D probability map."""
    xml = atlases / "Striatum-Connectivity-3sub.xml"
    path = atlases / "Striatum" / LABEL
    tree = ET.parse(xml)
    need(tree.findtext("header/shortname") == "OISCA3" and
         tree.findtext("data/label[@index='0']") == "limbic" and
         "/Striatum/" + LABEL[:-7] in [e.text for e in tree.findall("header/images/summaryimagefile")],
         "Unexpected Oxford-Imanova limbic label or atlas")
    image = nib.load(path)
    need(image.ndim == 3 and set(np.unique(image.get_fdata())) == {0, 1, 2, 3},
         "Not the three-region striatal label image")
    atlas = resample_from_to(image, (ref.shape[:3], ref.affine), order=0).get_fdata() == 1
    write_mask(out / "limbic.nii.gz", atlas, ref)
    return atlas, {str(p): sha(p) for p in (xml, path)}


def group_tools():
    # Reuse the tested single-run / fixed-effects adapters, not the pooled sample or design.
    sys.path.insert(0, str(AGING))
    try:
        import run_L3stats as group
        need(Path(group.__file__).resolve() == (AGING / "run_L3stats.py").resolve(), "Wrong L3 adapter")
        return group
    finally:
        sys.path.pop(0)


def render(out, inputs, reference):
    fsf = out / "localizer.fsf"
    text = TEMPLATE.read_text()
    for key, value in dict(N=len(inputs), OUTPUT=out / "localizer.gfeat", STANDARD=pilot.REFERENCE,
                           VOXELS=np.prod(reference.shape[:3])).items():
        text = text.replace(f"@{key}@", str(value))
    for i, path in enumerate(inputs, 1):
        text += (f'set feat_files({i}) "{path}"\nset fmri(groupmem.{i}) 1\n'
                 f'set fmri(evg{i}.1) 1\n')
    need("@" not in text and all(re.fullmatch(r"[/a-zA-Z0-9_.-]+", str(p))
                                 for p in [out, pilot.REFERENCE, *inputs]), "Invalid FEAT path or placeholder")
    fsf.write_text(text)
    return fsf


def fit(out, sources, reference):
    """One participant per input. Allow zero DOF outside, never inside, effective FLAME support."""
    import pandas as pd

    group = group_tools()
    tsv(out / "cope10_inputs.tsv", sources[0].keys(), sources)
    directory, common = group.analysis_support(pd.DataFrame(sources), reference)
    print(f"Localizer: {len(sources)} inputs; positive-variance support "
          f"{common.sum()}/{directory.sum()} group-mask voxels.")
    inputs = [group.stage_input(row, out / "inputs" / f"p{i:04d}.feat", reference, common)
              for i, row in enumerate(sources, 1)]
    fsf = render(out, inputs, reference)
    x, c = np.ones((len(inputs), 1)), np.ones((1, 1))
    print("Checking one-sample design and starting one FEAT/FLAME 1 model (positive COPE10).")
    with (out / "feat.log").open("x") as log:
        subprocess.run(["feat_model", fsf.with_suffix("")], cwd=out, check=True, stdout=log, stderr=subprocess.STDOUT)
        need(np.array_equal(act.matrix(fsf.with_suffix(".mat")), x) and
             np.array_equal(act.matrix(fsf.with_suffix(".con")), c), "Wrong rendered intercept or contrast")
        subprocess.run(["feat", fsf], cwd=out, check=True, stdout=log, stderr=subprocess.STDOUT)
    gfeat = out / "localizer.gfeat"
    group.audit_fit(gfeat, x, c, reference, common)
    cfg = act.settings(gfeat / "design.fsf")
    for k, v in dict(thresh=3, z_thresh=3.1, prob_thresh=.05, robust_yn=0, mixed_yn=2, smooth=0).items():
        need(float(cfg[f"fmri({k})"]) == v, f"Unexpected FEAT setting {k}")
    feat = gfeat / "cope1.feat"
    z = group.image_values(feat / "stats/zstat1.nii.gz", reference)
    thresholded = group.image_values(feat / "thresh_zstat1.nii.gz", reference)
    clusters = group.image_values(feat / "cluster_mask_zstat1.nii.gz", reference)
    keep = thresholded > 0
    need(np.array_equal(keep, clusters > 0) and not (keep & ~common).any() and
         (z[keep] >= 3.1 - 1e-5).all() and np.allclose(z[keep], thresholded[keep], atol=1e-5),
         "Inconsistent cluster-corrected activation map")
    return keep, common


def selected_contrasts():
    selected = [item for item in design.contract() if item[0] in SIGNS]
    need([i for i, _, _ in selected] == [10, 14, 16], "Missing activation contrast")
    for n, _, vector in selected:
        need(np.array_equal(vector, SIGNS[n] + [0]*8), f"Changed activation weights: COPE{n}")
        if n != 10:
            interaction = np.zeros(62)
            interaction[34:46:2] = SIGNS[n]
            need(np.array_equal(design.weights(n, vector, "real"), interaction), f"Changed DMN COPE{n}")
    return selected


def check_report(people, report):
    l1, l2 = {}, {}
    for level, target in (("L1", l1), ("L2", l2)):
        entries = index(rows(report / f"{level}.tsv"), "participant_id", "runs")
        expected = {(pid, r) for pid, runs in people.items()
                    for r in (runs if level == "L1" else (["1,2"] if len(runs) == 2 else []))}
        need(set(entries) == expected, f"DMN {level} roster changed")
        for (pid, r), row in entries.items():
            paired = level == "L2"
            unit = dmn.BASE / pid / "ses-01" / ("fixed-effects" if paired else f"run-{r}")
            need(row["status"] == "fitted" and dmn.read(unit / "verified.json")["tag"] == report.name,
                 f"Wrong DMN attempt for {pid} {r}")
            root = dmn.model_root(unit / report.name, dmn.paths(pid, r[0]), paired)
            model = root.with_suffix(".gfeat" if paired else ".feat")
            need(Path(row["path"]) == model, f"DMN {level} path differs for {pid} {r}")
            target[pid, r] = model
    s = dmn.read(report / "summary.json")
    need(s["l1_passed"] == s["l1_expected"] == len(l1) and s["l2_passed"] == s["l2_expected"] == len(l2)
         and s["blocked_pairs"] == 0 and s["verified_people"] == s["expected_people"] == len(people)
         and s["images"] == 2*len(people), "Incomplete DMN production")
    table = index(rows(report / "dmn_nppi_inputs.tsv"), "participant_id", "contrast")
    expected = {(r["participant_id"], r["contrast"]): {k: str(v) for k, v in r.items()}
                for r in dmn.resolve(people, l1, l2)}
    need(table == expected, "DMN release does not match verified models/contrasts")
    return l1, l2


def verify_sources(handoff, ref, ident):
    """Check the inputs actually frozen at production, not current pilot source lists."""
    saved = dmn.read(dmn.BASE / "provenance.json")
    maps = pilot.atlas(ref)
    hashes = {str(path.resolve()): sha(path) for path in pilot.sources(handoff, maps)
              if path != ROOT / "code/l1_timing.py"}
    # December 16 provenance precedes the separate raw timing validator.
    need(saved["files"] == hashes and saved["network_order"] == list(design.NETWORKS)
         and saved["ident_sha256"] == sha(ident)
         and saved["design_sha256"] == "505cb1bc698ffac0927a35fdd1b418d679789b9f9b46a5fe9debbe0838b43e49",
         "DMN production inputs/design differ from the 171054f freeze")
    return saved["fsl"]


def check_person(pid, runs, l1, l2, contrasts, ref, ident):
    parents, networks = [], []
    for r in runs:
        p = dmn.paths(pid, r)
        act.check_l1(p, contrasts, ref)
        parents.append(p["feat"])
        # Includes saved L1 input hashes, raw vs harmonized timing, the activation
        # parent FSF, actual nPPI time courses, matrix weights and estimability.
        networks.append(dmn.audit_run(l1[pid, r].with_suffix(""), p, contrasts[1:], ref, ident))
    paired = len(runs) == 2
    model = p["l2"] if paired else parents[0]
    if paired:
        act.check_l2(model, parents, contrasts, ref)
        network = l2[pid, "1,2"]
        design.check_l2_settings(network / "design.fsf", networks)
        act.check_l2(network, networks, contrasts[1:], ref, ncopeinputs=35)
    return dict(participant_id=pid, session_id="ses-01", runs=",".join(runs), cope=10,
                strategy="fixed_effects" if paired else "l1_passthrough", **locations(model, 10, paired))


def hemispheres(mask, ref):
    xyz = nib.affines.apply_affine(ref.affine, np.argwhere(mask))
    return {"voxels": int(len(xyz)), "left": int((xyz[:, 0] < 0).sum()),
            "right": int((xyz[:, 0] > 0).sum())}


def verify_export(out, people):
    path = out / "neural_roi.tsv"
    data, methods = approved(path, out / "neural_roi_methods.json", set(people))
    need(set(data) == set(people) and set(methods) == {"V_FS", "V_FC", "K_FS", "K_FC"},
         "Missing neural rows or columns")
    for pid, runs in people.items():
        need(data[pid]["neural_runs"] == ",".join(runs) and
             all(np.isfinite(float(data[pid][field])) for field in methods), f"Bad measures for {pid}")
    return sha(path)


def run(handoff, out):
    reference = nib.load(pilot.REFERENCE)
    fsl = Path(os.environ["FSLDIR"])
    ident = fsl / "etc/flirtsch/ident.mat"
    activation = handoff / "activation_inputs.tsv"
    connectivity = REPORT / "dmn_nppi_inputs.tsv"
    people = dmn.cohort(handoff)
    contrasts = selected_contrasts()
    production_fsl = verify_sources(handoff, reference, ident)
    l1, l2 = check_report(people, REPORT)
    atlas, files = limbic(fsl / "data/atlases", reference, out)
    for p in (activation, connectivity, TEMPLATE, pilot.REFERENCE, dmn.BASE / "provenance.json",
              REPORT / "summary.json", REPORT / "L1.tsv", REPORT / "L2.tsv",
              AGING / "run_L3stats.py", AGING / "run_preliminary_age.py",
              Path(__file__), ROOT / "code/wave1_extract_vs.py", ROOT / "code/l1_timing.py"):
        files[str(p)] = sha(p)
    print(f"RF1 ses-01: {len(people)} participants, {len(l1)} retained runs and {len(l2)} pairs.")
    print("Checking timing, parents, actual design matrices and images (no refits).")
    sources = []
    for i, (pid, runs) in enumerate(people.items(), 1):
        sources.append(check_person(pid, runs, l1, l2, contrasts, reference, ident))
        if i % 25 == 0 or i == len(people):
            print(f"Verified {i}/{len(people)} participants")
    keep, support = fit(out, sources, reference)
    localized = atlas & keep
    mask = out / "localized_vs.nii.gz"
    counts = {key: hemispheres(m, reference) for key, m in (
        ("limbic", atlas), ("limbic_on_group_support", atlas & support), ("localized", localized))}
    print("Voxel counts:", counts)
    write_mask(mask, localized, reference)
    note = out / "localizer.json"
    pilot.save(note, dict(registration="https://doi.org/10.17605/OSF.IO/F5TV6",
                          derivative="RF1 Wave 1 activation COPE10, participant intercept; same sample",
                          implementation="FLAME1 positive Z=3.1, whole-brain cluster p=.05, then OISCA3 "
                                         "thr50 2mm limbic label 1 nearest-neighbor; all surviving voxels",
                          support="Same in-mask positive-variance voxels over all participants, V/K, FS/FC",
                          participants=len(people), runs=len(l1), pairs=len(l2), counts=counts,
                          fsl=(fsl / "etc/fslversion").read_text().strip(), dmn_fsl=production_fsl,
                          files_sha256=files, localized_sha256=sha(mask),
                          inputs_sha256=sha(out / "cope10_inputs.tsv"), design_sha256=sha(out / "localizer.fsf")))
    print("Extracting signed activation and DMN interaction COPEs on shared support.")
    n, total, common = extract(activation, mask, note, out, connectivity)
    counts["extraction"] = hemispheres(nib.load(out / "common_vs_support.nii.gz").get_fdata() > 0, reference)
    need(n == len(people) and all(sha(Path(f)) == digest for f, digest in files.items()) and
         dmn.cohort(handoff) == people, "Sources or cohort changed during extraction")
    digest = verify_export(out, people)
    print(f"Shared extraction support {common}/{total} localized voxels:", counts["extraction"])
    pilot.save(out / "completion.json", dict(complete=True, participants=n, counts=counts, neural_roi_sha256=digest))
    print(f"CHECK PASSED: {n} RF1 participants × 4 finite V/K estimates; {common}/{total} common VS voxels.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--handoff", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    dest = private_target(args.output)
    dest.mkdir(mode=0o700, parents=True)
    try:
        run(args.handoff.resolve(), dest)
    except Exception:
        (dest / "failure.txt").write_text(traceback.format_exc())
        sys.exit(f"CHECK FAILED: inspect private diagnosis {dest}/failure.txt and feat.log if present")
