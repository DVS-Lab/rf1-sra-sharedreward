#!/usr/bin/env python3
"""Run and audit RF1 Wave 1 DMN nPPI on Cooper's retained imaging runs only."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import redirect_stderr, redirect_stdout
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import traceback

import nibabel as nib
import numpy as np

import dmn_nppi_design as design
import phase_resolved_activation as act
import run_dmn_nppi_pilot as pilot
from phase_resolved_activation import ROOT, require
from wave1_image_inventory import check_image_set
from wave1_handoff import CONTRASTS, index, locations, rows, sha, tsv

BASE = ROOT / "derivatives/fsl/nppi-dmn"
PILOT = ROOT / "derivatives/nppi-dmn-pilot/dmn-nppi-pilot-20261216-113439-2177967"
EXPECTED = {("1", "2"): 266, ("1",): 37, ("2",): 12}
TAG = r"dmn-nppi-wave1-\d{8}-\d{6}-\d+"


def read(path):
    return json.loads(path.read_text())


def cohort(handoff):
    kept = pilot.retained_runs(handoff)
    people = {pid: tuple(r for r in ("1", "2") if (pid, r) in kept)
              for pid in sorted({pid for pid, _ in kept})}
    inputs = index(rows(handoff / "activation_inputs.tsv"), "participant_id", "contrast")
    require(set(inputs) == {(pid, short) for pid in people for short, _ in CONTRASTS.values()},
            "Missing or extra activation entries")
    for pid, runs in people.items():
        paired = len(runs) == 2
        p = paths(pid, runs[0])
        model = p["l2" if paired else "feat"]
        for n, (short, name) in CONTRASTS.items():
            row = inputs[pid, short]
            expected = dict(session_id="ses-01", family="phase_resolved_activation", cope=str(n),
                            contrast_name=name, runs=",".join(runs), live_check="passed",
                            strategy="fixed_effects" if paired else "l1_passthrough",
                            **locations(model, n, paired))
            require(all(row[k] == v for k, v in expected.items()), f"Wrong activation input: {pid} {short}")
    require(Counter(people.values()) == EXPECTED, "Wave 1 freeze changed; review before launching")
    return people


def paths(pid, run):
    return act.paths((pid[4:], "01", run), os.environ)


def model_root(folder, p, paired):
    return folder / p["l2" if paired else "feat"].stem.replace("type-act_", "type-nppi-dmn_")


def audit_run(root, p, contrasts, reference, ident):
    """Revalidate a completed fit, including source fingerprints and identity registration."""
    saved = read(root.parent / "inputs.json")
    require(saved["bold"] == act.fingerprint(p["bold"], image=True), "BOLD changed since fitting")
    series = {k: root.parent / f"network-{k}.txt" for k in range(10)}
    required = [p["events"], p["confounds"], p["feat"] / "mask.nii.gz", p["feat"] / "design.fsf",
                *[Path(f"{p['ev']}_{label}.txt") for label in act.LABELS], *series.values(),
                root.with_suffix(".fsf")]
    hashes = {entry["path"]: entry["sha256"] for entry in saved["files"]}
    require(hashes == {str(path.resolve()): sha(path) for path in required}, "Changed L1 inputs")
    bold = pilot.grid(p["bold"], reference, 4)
    conf = np.loadtxt(p["confounds"], ndmin=2)
    info = dict(root=root, bold=bold, p=p, series=series, nconfounds=conf.shape[1])
    pilot.check_fit(info, contrasts, reference)
    feat = root.with_suffix(".feat")
    reg = feat / "reg"
    require(all((reg / name).samefile(ident) for name in
                ("example_func2standard.mat", "standard2example_func.mat")) and
            (reg / "standard.nii.gz").samefile(feat / "mean_func.nii.gz"), "Wrong L1 registration")
    return feat


def verify_pilot(handoff, people, maps, contrasts, reference, ident):
    """Check the actual Linux2 pilot, not just the Git log, before scaling."""
    prov = read(PILOT / "provenance.json")
    done = read(PILOT / "completion.json")
    pid = prov["participant_id"]
    require(done["status"] == "pilot_only" and people.get(pid) == ("1", "2") and
            prov["session_id"] == "ses-01" and prov["runs"] == [1, 2] and
            prov["network_order"] == list(design.NETWORKS), "Wrong pilot cohort or design")
    version = (Path(os.environ["FSLDIR"]) / "etc/fslversion").read_text().strip()
    require(prov["fsl"] == version, "FSL version differs from pilot")
    hashes = {str(path.resolve()): sha(path) for path in pilot.sources(handoff, maps)}
    require(hashes == {entry["path"]: entry["sha256"] for entry in prov["files"]},
            "Handoff, reference, maps or templates differ from pilot")
    folder = PILOT / pid / "ses-01"
    parents = []
    for run in people[pid]:
        p = paths(pid, run)
        root = model_root(folder / f"run-{run}", p, False)
        parents.append(audit_run(root, p, contrasts, reference, ident))
    gfeat = model_root(folder, p, True).with_suffix(".gfeat")
    require(done["l1"] == list(map(str, parents)) and done["l2"] == str(gfeat), "Wrong pilot paths")
    design.check_l2_settings(gfeat / "design.fsf", parents)
    act.check_l2(gfeat, parents, contrasts, reference, ncopeinputs=35)
    print(f"Linux2 pilot reverified against handoff and FSL {version}: 2 L1, 1 L2.", flush=True)
    return dict(fsl=version, files=hashes, network_order=list(design.NETWORKS),
                design_sha256=sha(Path(design.__file__)), ident_sha256=sha(ident))


def execute(key, parents, report, audit_only, maps, contrasts, reference, ident):
    """One run OR one pair per worker. Failed attempts stay separate from verified ones."""
    pid, run = key
    paired = run == "1,2"
    p = paths(pid, run[0])
    unit = BASE / pid / "ses-01" / ("fixed-effects" if paired else f"run-{run}")
    stamp = unit / "verified.json"
    if stamp.exists():
        tag = read(stamp)["tag"]
        require(re.fullmatch(TAG, tag), "Invalid checkpoint")
        root = model_root(unit / tag, p, paired)
        if paired:
            model = root.with_suffix(".gfeat")
            design.check_l2_settings(model / "design.fsf", parents)
            act.check_l2(model, parents, contrasts, reference, ncopeinputs=35)
        else:
            model = audit_run(root, p, contrasts, reference, ident)
        return "reverified", model
    require(not audit_only, "Missing verified model")
    folder = unit / report.name
    root = model_root(folder, p, paired)
    unit.mkdir(parents=True, exist_ok=True)
    if paired:
        folder.mkdir()
        model = pilot.fit_pair(root, parents, contrasts, reference)
    else:
        info = pilot.prepare(run, p, folder, maps, reference, contrasts)
        model = pilot.fit_run(info, contrasts, reference, ident)
    pending = folder / "passed.json"
    pilot.save(pending, dict(tag=report.name))
    pending.rename(stamp)
    return "fitted", model


def worker(key, parents, report, *args):
    label = f"{key[0]}_{key[1].replace(',', '-')}.log"
    with (report / "workers" / label).open("x", buffering=1) as log, redirect_stdout(log), redirect_stderr(log):
        try:
            return execute(key, parents, report, *args)
        except Exception as exc:
            traceback.print_exc()
            return "failed:" + type(exc).__name__, None


def batch(level, tasks, jobs, report, *args):
    results, counts = {}, Counter()
    print(f"{level}: {len(tasks)} scheduled; up to {jobs} workers.", flush=True)
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(worker, k, parents, report, *args): k for k, parents in tasks.items()}
        for i, future in enumerate(as_completed(futures), 1):
            key = futures[future]
            results[key] = status, model = future.result()
            counts[status] += 1
            if not model or i == 1 or i % 25 == 0 or i == len(tasks):
                print(f"{level} {i}/{len(tasks)} checked: {dict(counts)}", flush=True)
    tsv(report / f"{level}.tsv", ["participant_id", "runs", "status", "path"],
        (dict(participant_id=key[0], runs=key[1], status=status, path=model or "")
         for key, (status, model) in sorted(results.items())))
    return {k: model for k, (_, model) in results.items() if model}


def resolve(people, l1, l2):
    """Never substitute a surviving L1 for a participant retained as a pair."""
    for pid, runs in people.items():
        paired = len(runs) == 2
        model = l2.get((pid, "1,2")) if paired else l1.get((pid, runs[0]))
        if not model or not all((pid, r) in l1 for r in runs):
            continue
        for n, (short, name) in CONTRASTS.items():
            yield dict(participant_id=pid, session_id="ses-01", family="phase_resolved_dmn_nppi",
                       contrast=short, cope=n, contrast_name=name, runs=",".join(runs),
                       strategy="fixed_effects" if paired else "l1_passthrough", live_check="passed",
                       **locations(model, n, paired))


def run(people, report, args, maps, contrasts, reference, ident):
    jobs = (report, args.audit_only, maps, contrasts, reference, ident)
    tasks = {(pid, r): [] for pid, runs in people.items() for r in runs}
    l1 = batch("L1", tasks, args.jobs, *jobs)
    pairs = {pid for pid, runs in people.items() if len(runs) == 2}
    ready = {(pid, "1,2"): [l1[pid, "1"], l1[pid, "2"]] for pid in sorted(pairs)
             if (pid, "1") in l1 and (pid, "2") in l1}
    l2 = batch("L2", ready, args.l2_jobs, *jobs)
    outputs = list(resolve(people, l1, l2))
    summary = dict(l1_passed=len(l1), l1_expected=len(tasks), l2_passed=len(l2),
                   l2_expected=len(pairs), blocked_pairs=len(pairs)-len(ready),
                   verified_people=len(outputs)//2, expected_people=len(people), images=len(outputs))
    print("Run audit:", summary, flush=True)
    pilot.save(report / "summary.json", summary)
    require(len(l1) == len(tasks) and len(l2) == len(pairs) and len(outputs) == 2*len(people),
            "Incomplete cohort; inspect private L1.tsv, L2.tsv and workers/ before --resume")
    require(cohort(args.handoff) == people, "Handoff changed during run")
    # Verify every selected image triplet again at release; never publish a partial manifest.
    print("Rechecking final FS and FC images, masks and in-mask variances.", flush=True)
    cache = set()
    for row in outputs:
        check_image_set(row, pilot.REFERENCE, cache)
    require(len(cache) == len(outputs), "Duplicate image assignments")
    tmp = report / "pending.tsv"
    tsv(tmp, outputs[0].keys(), outputs)
    tmp.rename(report / "dmn_nppi_inputs.tsv")
    print(f"CHECK PASSED: DMN nPPI {len(l1)} L1, {len(l2)} fixed-effects L2, "
          f"{len(people)-len(pairs)} single runs; {len(outputs)} FS/FC maps for {len(people)} participants.")


def capacity(people):
    # Project from the actual pilot tree, including L1 reg_standard files created by FEAT.
    done = read(PILOT / "completion.json")
    def size(folder):
        return sum(p.stat().st_size for p in folder.rglob("*") if not p.is_symlink() and p.is_file())
    per_run = max(size(Path(path).parent) for path in done["l1"])
    per_pair = size(Path(done["l2"]))
    estimate = 0
    for pid, runs in people.items():
        root = BASE / pid / "ses-01"
        estimate += per_run * sum(not (root / f"run-{r}/verified.json").exists() for r in runs)
        if len(runs) == 2 and not (root / "fixed-effects/verified.json").exists():
            estimate += per_pair
    free = shutil.disk_usage(BASE).free
    print(f"Estimated new output: {estimate/2**30:.1f} GiB from pilot; free: {free/2**30:.1f} GiB.")
    require(free >= estimate * 1.1, "Insufficient projected space with 10% headroom; no fits launched")


def launch(args):
    require(re.fullmatch(TAG, args.tag), "Invalid run tag")
    require(1 <= args.jobs <= 50 and 1 <= args.l2_jobs <= 5, "Use 1–50 L1 and 1–5 L2 workers")
    ident = Path(os.environ["FSLDIR"]) / "etc/flirtsch/ident.mat"
    require(ident.is_file() and os.environ["TARGET_FWHM_MM"] == "6"
            and os.environ.get("FSLSUB_PARALLEL") == "1", "Use the Linux2 launcher")
    BASE.mkdir(parents=True, exist_ok=True)
    with (BASE / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Another Wave 1 DMN job is active") from None
        frozen = BASE / "provenance.json"
        require(frozen.exists() == (args.resume or args.audit_only),
                "Use --resume or --audit-only for existing production outputs; no flag for the first run")
        people = cohort(args.handoff)
        print("Retained RF1 Wave 1 runs:", dict(Counter(people.values())), flush=True)
        reference = nib.load(pilot.REFERENCE)
        maps, contrasts = pilot.atlas(reference), design.contract()
        signature = verify_pilot(args.handoff, people, maps, contrasts, reference, ident)
        if frozen.exists():
            require(read(frozen) == signature, "Cohort, FSL or model inputs changed since initial launch")
        else:
            require(not any(BASE.glob("sub-*")), "Unexpected models without production provenance")
        if not args.audit_only:
            capacity(people)
        report = BASE / "reports" / args.tag
        (report / "workers").mkdir(parents=True)
        if not frozen.exists():
            pilot.save(frozen, signature)
        print(f"Private reports: {report}", flush=True)
        run(people, report, args, maps, contrasts, reference, ident)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--handoff", type=Path, required=True)
    cli.add_argument("--tag", required=True)
    cli.add_argument("--jobs", type=int, default=50)
    cli.add_argument("--l2-jobs", type=int, default=5)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--resume", action="store_true", help="Recheck verified units; fit only gaps")
    mode.add_argument("--audit-only", action="store_true", help="Recheck without fitting any models")
    try:
        launch(cli.parse_args())
    except Exception as exc:
        print(f"CHECK FAILED: {exc}", flush=True)
        raise
