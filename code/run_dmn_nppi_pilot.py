#!/usr/bin/env python3
"""RF1 Wave 1 DMN nPPI pilot: exactly one retained pair, never a cohort launch."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess

import nibabel as nib
import numpy as np

import dmn_nppi_design as design
import phase_resolved_activation as act
from phase_resolved_activation import ROOT, require
from wave1_handoff import CONTRASTS, index, locations, rows, sha

MASKS = ROOT / "masks/networkmasks"
REFERENCE = ROOT / "resources/rf1_MNI152NLin6Asym_reference_grid.nii.gz"


def retained_runs(handoff):
    """Shared enrollment gate for the pilot and the full imaging cohort."""
    summary = json.loads((handoff / "summary.json").read_text())
    require(summary["live_image_checks"] is True, "Use a handoff built with --check-images")
    evidence = json.loads((handoff / "provenance.json").read_text())["source_files"]
    for key in ("retained", "decisions", "freeze", "status"):
        row = evidence[key]
        require(sha(Path(row["path"])) == row["sha256"], f"Cooper's {key} changed: refresh handoff")
    ledger = {("sub-"+r["subject"], r["run"]) for r in rows(Path(evidence["retained"]["path"]))
              if r["dataset"] == "rf1" and r["session"] == "01"}
    runs = index(rows(handoff / "run_exclusions.tsv"), "participant_id", "run")
    kept = {key for key, row in runs.items() if row["disposition"] == "retained" and row["session_id"] == "ses-01"}
    require(kept == ledger and len(kept) == summary["retained_runs"], "Handoff differs from retained runs")
    require(all(re.fullmatch(r"sub-\d{5}", pid) and r in ("1", "2") for pid, r in kept),
            "Unexpected RF1 participant or run")
    return kept


def select_pair(handoff, subject=None):
    kept = retained_runs(handoff)
    pairs = sorted(pid for pid, r in kept if r == "1" and (pid, "2") in kept)
    require(pairs, "No retained pair")
    pid = "sub-"+subject.removeprefix("sub-") if subject else pairs[0]
    require(pid in pairs and re.fullmatch(r"sub-\d{5}", pid), "Pilot needs both RF1 ses-01 runs retained")
    inputs = index(rows(handoff / "activation_inputs.tsv"), "participant_id", "contrast")
    for n, (short, name) in CONTRASTS.items():
        r = inputs[pid, short]
        require((r["session_id"], r["family"], r["cope"], r["contrast_name"], r["runs"],
                 r["strategy"], r["live_check"]) ==
                ("ses-01", "phase_resolved_activation", str(n), name, "1,2", "fixed_effects", "passed"),
                f"Unverified activation source: {short}")
    return pid[4:]


def grid(path, reference, ndim):
    im = nib.load(path)
    require(len(im.shape) == ndim and im.shape[:3] == reference.shape[:3] and
            np.allclose(im.affine, reference.affine, rtol=0, atol=1e-4), f"Off RF1 grid: {path}")
    return im


def atlas(reference):
    checksums = (MASKS / "RSN10.sha256").read_text().splitlines()
    require(len(checksums) == 10, "Expected ten Smith maps")
    maps = {}
    for k, line in enumerate(checksums):
        digest, name = line.split()
        path = MASKS / name
        require(name == f"nan_rPNAS_2mm_net{k:04d}.nii.gz" and sha(path) == digest,
                f"Wrong map or checksum for Smith component {k}")
        data = grid(path, reference, 3).get_fdata(dtype=np.float32)
        require(np.isfinite(data).all() and data.min() < 0 < data.max(), f"Not a signed map: {name}")
        maps[k] = path
    return maps


def command(folder, label, *args):
    log = folder / f"{label}.log"
    with log.open("x") as handle:
        print("COMMAND:", *args, file=handle, flush=True)
        proc = subprocess.run(args, cwd=folder, stdout=handle, stderr=subprocess.STDOUT)
    if proc.returncode:
        print("\n".join(log.read_text(errors="replace").splitlines()[-20:]))
        raise RuntimeError(f"{label} exited {proc.returncode}; inspect {log} and the FEAT logs")


def extract(folder, p, maps, npts):
    mask = p["feat"] / "mask.nii.gz"
    series, columns = {}, []
    for k, image in maps.items():
        out = folder / f"network-{k}.txt"
        command(folder, f"glm-{k}", "fsl_glm", "-i", p["bold"], "-d", image, "-o", out,
                "--demean", "-m", mask)
        column = np.loadtxt(out, ndmin=2)
        require(column.shape == (npts, 1) and np.isfinite(column).all() and column.std() > 0,
                f"Invalid time series: {out}")
        series[k] = out
        columns.append(column)
    require(np.linalg.matrix_rank(np.column_stack(columns)) == 10, "Dependent network time series")
    return series


def prepare(run, p, folder, maps, reference, contrasts):
    print(f"Run {run}: checking activation EVs, mask, BOLD and confounds", flush=True)
    act.check_l1(p, contrasts[:34], reference)
    bold = grid(p["bold"], reference, 4)
    design.acquisition_tr(p, bold)
    npts = bold.shape[3]
    conf = np.loadtxt(p["confounds"], ndmin=2)
    require(conf.shape[0] == npts and conf.shape[1] and np.isfinite(conf).all(), "Bad confounds")
    folder.mkdir()
    print(f"Run {run}: extracting 10 signed network time series", flush=True)
    series = extract(folder, p, maps, npts)
    output = folder / p["feat"].stem.replace("type-act_", "type-nppi-dmn_")
    fsf = output.with_suffix(".fsf")
    fsf.write_text(design.render_l1(p, series, output, contrasts, bold))
    check_inputs(fsf, p, series, bold)
    command(folder, "preflight", "feat_model", output, p["confounds"])
    report = design.check_design(output, contrasts, npts, conf.shape[1])
    print(f"Run {run}: feat_model verified {report}", flush=True)
    sources = [p["events"], p["confounds"], p["feat"] / "mask.nii.gz", p["feat"] / "design.fsf",
               *[Path(f"{p['ev']}_{label}.txt") for label in act.LABELS], *series.values(), fsf]
    save(folder / "inputs.json", dict(bold=act.fingerprint(p["bold"], image=True),
                                      files=[act.fingerprint(path) for path in sources], design=report))
    return dict(root=output, series=series, nconfounds=conf.shape[1], bold=bold, p=p)


def check_inputs(fsf, p, series, bold):
    s = act.settings(fsf)
    require(float(s["fmri(npts)"]) == bold.shape[3] and
            np.isclose(float(s["fmri(tr)"]), design.acquisition_tr(p, bold), rtol=0, atol=1e-5) and
            Path(s["feat_files(1)"]) == p["bold"] and
            Path(s["confoundev_files(1)"]) == p["confounds"], "BOLD, TR or confounds changed")
    for i, label in enumerate(act.LABELS, 1):
        ev = Path(f"{p['ev']}_{label}.txt")
        require(Path(s[f"fmri(custom{i})"]) == ev and s[f"fmri(convolve{i})"] == "3"
                and s[f"fmri(shape{i})"] == ("3" if ev.stat().st_size else "10"),
                f"Incorrect phase-resolved EV{i}")
    for i, k in enumerate(design.NETWORKS, design.FIRST_NET):
        require(Path(s[f"fmri(custom{i})"]) == series[k] and s[f"fmri(shape{i})"] == "2"
                and s[f"fmri(convolve{i})"] == "0", f"Incorrect network EV{i}")


def check_fit(info, contrasts, reference):
    root, bold = info["root"], info["bold"]
    feat = root.with_suffix(".feat")
    check_inputs(feat / "design.fsf", info["p"], info["series"], bold)
    report = design.check_design(feat / "design", contrasts, bold.shape[3], info["nconfounds"])
    act.check_maps(feat, [i for i, _, task in contrasts if not task[6:9].any()], reference)
    grid(feat / "mean_func.nii.gz", reference, 3)
    return report


def fit_run(info, contrasts, reference, ident):
    root = info["root"]
    feat = root.with_suffix(".feat")
    command(root.parent, "feat", "feat", root.with_suffix(".fsf"))
    report = check_fit(info, contrasts, reference)
    # Identical to the activation worker: images are already in standard space.
    reg = feat / "reg"
    reg.mkdir(exist_ok=True)
    for name in ("example_func2standard.mat", "standard2example_func.mat"):
        (reg / name).symlink_to(ident)
    (reg / "standard.nii.gz").symlink_to(feat / "mean_func.nii.gz")
    print(f"{root.parent.name}: L1 passed {report}", flush=True)
    return feat


def save(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n")


def fit_pair(root, parents, contrasts, reference):
    fsf, gfeat = root.with_suffix(".fsf"), root.with_suffix(".gfeat")
    fsf.write_text(design.render_l2(parents, root))
    design.check_l2_settings(fsf, parents)
    command(root.parent, "fixed-effects", "feat", fsf)
    design.check_l2_settings(gfeat / "design.fsf", parents)
    act.check_l2(gfeat, parents, contrasts, reference, ncopeinputs=35)
    return gfeat


def sources(handoff, maps):
    files = [handoff / f for f in ("summary.json", "provenance.json", "run_exclusions.tsv", "activation_inputs.tsv")]
    return files + [design.L1, design.L2, act.TEMPLATE, ROOT / "templates/CONTRAST_CROSSWALK.tsv",
                    ROOT / "code/l1_timing.py", REFERENCE, MASKS / "RSN10.sha256", *maps.values()]


def pilot(handoff, tag, subject, design_only):
    require(re.fullmatch(r"dmn-nppi-pilot-[0-9-]+", tag), "Invalid pilot tag")
    ident = Path(os.environ["FSLDIR"]) / "etc/flirtsch/ident.mat"
    require(ident.is_file() and os.environ["TARGET_FWHM_MM"] == "6", "Check FSLDIR and target")
    sub = select_pair(handoff, subject)
    reference = nib.load(REFERENCE)
    maps, contrasts = atlas(reference), design.contract()
    units = [act.paths((sub, "01", run), os.environ) for run in ("1", "2")]
    base = ROOT / "derivatives/nppi-dmn-pilot" / tag
    base.mkdir(parents=True, exist_ok=False)
    folder = base / f"sub-{sub}/ses-01"
    folder.mkdir(parents=True)
    print(f"Private pilot: {base}\nOne retained RF1 ses-01 pair; inputs: {handoff.name}", flush=True)
    print("DMN=3; ECN=7; ten independent spatial fits. COPE14=FS; COPE16=FC; 35=mainnet.")
    save(base / "provenance.json", dict(participant_id=f"sub-{sub}", session_id="ses-01", runs=[1, 2],
         fsl=(Path(os.environ["FSLDIR"]) / "etc/fslversion").read_text().strip(),
         network_order=design.NETWORKS, files=[act.fingerprint(path) for path in sources(handoff, maps)]))
    act.check_l2(units[0]["l2"], [p["feat"] for p in units],
                 [c for c in contrasts if c[0] in CONTRASTS], reference)
    planned = [prepare(i, p, folder / f"run-{i}", maps, reference, contrasts)
               for i, p in enumerate(units, 1)]
    if design_only:
        print("CHECK PASSED: two designs only. No FEAT fit or model completion.")
        return
    print("Both designs passed. Fitting two nPPI L1s in parallel.", flush=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(fit_run, info, contrasts, reference, ident) for info in planned]
        parents = [job.result() for job in jobs]
    root = folder / units[0]["l2"].stem.replace("type-act_", "type-nppi-dmn_")
    print("Both L1s passed. Fitting L2 fixed effects on runs 1 + 2.", flush=True)
    gfeat = fit_pair(root, parents, contrasts, reference)
    targets = {short: locations(gfeat, i, True) for i, (short, _) in CONTRASTS.items()}
    save(base / "completion.json", dict(status="pilot_only", l1=list(map(str, parents)), l2=str(gfeat),
         maps=targets, contrasts_checked=[i for i, _, task in contrasts if not task[6:9].any()]))
    print("CHECK PASSED: DMN nPPI pilot, two L1s and one fixed-effects L2; COPE14 FS and COPE16 FC verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--handoff", type=Path, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--subject", help="Optional retained RF1 pair; default first sorted pair")
    parser.add_argument("--design-only", action="store_true", help="Extract and run feat_model; no FEAT fit")
    args = parser.parse_args()
    pilot(args.handoff.resolve(), args.tag, args.subject, args.design_only)
