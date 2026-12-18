#!/usr/bin/env python3
"""Isolated RF1 phase-resolved pilot. Use -B. Defaults to read-only preview."""
import argparse
import os
import sys
from pathlib import Path
import json
from guards import (
    RF,
    BASE,
    check,
    project,
    location,
    signature,
    transaction,
    lock,
    rows,
    verified,
    digest,
)


def arguments(aging=False):
    stages = ["status", "validate", "fixture", "wb-hole", "coverage", "smooth", "design", "l1", "l2"]
    if aging:
        stages += ["inventory", "preprocess", "mean", "synthetic-l3", "palm"]
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", choices=stages)
    p.add_argument("--config", required=True, type=Path)
    p.add_argument("--manifest", type=Path, help="reviewed run list")
    p.add_argument("--variant", choices=["original", "adaptive"], default="original")
    flag = p.add_mutually_exclusive_group()
    flag.add_argument("--pilot", action="store_true", help="allow bounded execution; no production mode")
    flag.add_argument("--dry-run", action="store_true")
    p.add_argument(
        "--resume", action="store_true", help="verify matching inputs and outputs before skip"
    )
    p.add_argument(
        "--offline", action="store_true", help="manifest-only inventory or fixture, not participant work"
    )
    if aging:
        p.add_argument("--dataset", choices=["rf1", "ds003745", "both"], default="both")
        p.add_argument("--participant-index", type=int, choices=[1, 2])
        p.add_argument("--resources-reviewed", action="store_true")
        p.add_argument("--first-registration-reviewed", action="store_true")
    args = p.parse_args()
    cfg = json.loads(args.config.read_text())
    os.umask(0o077)
    for name in [
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
    ]:
        os.environ[name] = str(cfg["threads"])
    os.environ.update(FSLSUB_PARALLEL="1", FSLOUTPUTTYPE="NIFTI_GZ")
    return args, cfg


def status(base, validate):
    done = 0
    check(base.resolve() == base, "invalid output")
    for p in sorted(base.rglob("complete.json")):
        if any(x.startswith(".") for x in p.relative_to(base).parts):
            continue
        record = json.loads(p.read_text())
        if not isinstance(record, dict) or "input" not in record or "outputs" not in record:
            continue
        if validate:
            verified(p.parent)
        print("artifacts verified" if validate else "recorded", p.parent.relative_to(base))
        done += 1
    print("record count:", done, "; failed/interrupted attempts:", len(list(base.rglob(".*-[0-9]*"))))
    check(done or not validate, "no completed stages to verify")


def main():
    a, cfg = arguments()
    meta = project(RF, "rf1-sra-sharedreward")
    base = location(RF, cfg)
    if a.stage in ("status", "validate"):
        return status(base, a.stage == "validate")
    from design import PHASE

    if a.stage == "wb-hole":
        from diagnostics import wb_hole

        if not a.pilot:
            return print("Preview: synthetic WB test only")
        with lock(base):
            return transaction(base / "wb-hole", signature(meta["code"]), wb_hole, a.resume)
    if a.stage == "fixture":
        from fixture import fixture

        if not a.pilot:
            return print("Preview synthetic phase only:", base)
        with lock(base):
            return transaction(
                base / "fixture",
                signature([meta["code"], digest(PHASE)]),
                lambda d: fixture(d, PHASE.read_text()),
                a.resume,
            )
    check(a.manifest is not None, "provide reviewed RF1 inventory export")
    from inspect_runs import unit, rf_source
    from stages import process

    q = [r for r in rows(a.manifest) if r["selection"]]
    check(
        len(q) <= 8
        and all(
            r["dataset"] == "rf1"
            and r["session"] == "01"
            and r["retained"] == "1"
            and r["subject"].isdecimal()
            and r["run"] in ["1", "2"]
            for r in q
        ),
        "RF1 scope",
    )
    check(
        signature(sorted(unit(r) for r in q))
        == "69375c477f6fa8dc4d90809b033e0e43a7699ec4e26bb486e65906dfbeb3650c",
        "not the bounded RF1 pilot export",
    )
    check(all(rf_source(r)[3] == Path(r["reference_feat"]) for r in q), "reference drift")

    def ev(r):
        return RF / f"derivatives/fsl/EVfiles/sub-{r['subject']}/ses-01/sharedreward/run-{r['run']}"

    def go():
        process(
            a.stage,
            base,
            q,
            cfg,
            PHASE.read_text(),
            ev,
            a.variant,
            a.resume,
            signature([meta["code"], digest(a.manifest)]),
            not a.pilot,
        )

    if not a.pilot:
        return go()
    check(RF == BASE / "rf1-sra-sharedreward" and not a.offline, "live Linux2 only")
    verified(a.manifest.parent)
    check(
        a.manifest.name == "rf1.tsv"
        and a.manifest.resolve() == a.manifest
        and a.manifest.parent.name == "inventory",
        "use verified inventory export",
    )
    with lock(base):
        go()


if __name__ == "__main__":
    main()
