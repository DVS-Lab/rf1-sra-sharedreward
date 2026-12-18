"""Bounded component processing, with input-dependent restart keys."""

from pathlib import Path
import json
import os
import shutil
import numpy as np
import nibabel as nb
from guards import RF, computation_digest, check, digest, write, table, signature, verified, transaction
from dense import axes, coverage, adaptive, scalar, LEFT, RIGHT
from design import render, contract, fixed, IGNORE
from film import fit
from inspect_runs import unit, surfaces


def key(stage, cfg, files, extra):
    settings = {}
    if stage == "smooth":
        settings = {x: cfg[x] for x in ("diagnostic_target_mm", "max_iterations", "tolerance_mm")}
    return signature([stage, settings, extra, {str(f): digest(f) for f in files}])


def process(stage, base, selected, cfg, template, evdir, variant, resume, sourcehash, preview):
    phase = len(contract(template)) == 34
    family = "phase" if phase else "fulltrial"
    names = [f"{i+1}: {v[0]}" for i, v in enumerate(contract(template))]
    root = base / family
    subjects = {}
    common = None
    inputs = {}
    check(selected and len(selected) <= 12, "pilot size")
    for r in selected:
        who = unit(r).rsplit("_run-", 1)[0]
        subjects.setdefault(who, []).append(r)
        if preview:
            print(stage, family, unit(r), variant, "preview only")
            continue
        paths = root / unit(r)
        conf = Path(r["confounds"])
        ref = Path(r["reference_feat"] if phase else r["fulltrial_feat"])
        design = paths / "design"
        qc = paths / "coverage"
        smooth = paths / "smooth"
        out = paths / ("L1-" + variant)
        ev = evdir(r)
        files = [
            conf,
            Path(r["source_events"]),
            ref / "design.mat",
            ref / "design.con",
            ref / "design.fsf",
        ]
        if not phase:
            files.append(Path(r["ev_source"]))
        files.extend(sorted(ev.parent.glob(ev.name + "_*.txt") if phase else ev.glob("*.txt")))
        keys = {}
        if stage in ("design", "l1", "l2", "mean"):
            keys[design] = key(
                "design",
                cfg,
                files,
                [sourcehash, r["n"], r["tr"], template, digest(shutil.which("feat_model"))],
            )
            if stage == "design":
                transaction(
                    design,
                    keys[design],
                    lambda d: render(template, ev, conf, int(r["n"]), float(r["tr"]), d, ref),
                    resume,
                )
                continue
            verified(design, keys[design])
        check(
            r["state"] in ("header_passed", "review")
            and r["axis"]
            and "raw newer" not in r["problems"]
            and "reviewed repair" not in r["problems"],
            "review run inventory",
        )
        if common is None:
            common = r["axis"]
        check(common == r["axis"], "pilot axes differ")
        source = Path(r["cifti"])
        img = nb.load(source)
        t, b = axes(img, True)
        from dense import fingerprint

        check(
            fingerprint(b) == common and len(t) == int(r["n"]) and abs(t.step - float(r["tr"])) < 1e-5,
            "header changed",
        )
        surf = surfaces(r)
        proof = None
        evidence = [source, *surf.values(), *map(Path, cfg["independent_rois"].values())]
        if cfg.get("support_root"):
            proof = Path(cfg["support_root"]) / (unit(r) + ".dscalar.nii")
            meta = proof.with_suffix(".json")
            m = json.loads(meta.read_text())
            check(
                m["source_sha256"] == digest(source)
                and m["support_sha256"] == digest(proof)
                and m["reviewed"] is True
                and m["mapping_method"]
                and m["projection_method"],
                "support provenance",
            )
            evidence.extend([proof, meta])
        keys[qc] = key("coverage", cfg, evidence, [sourcehash, cfg["independent_rois"]])
        if stage == "coverage":
            transaction(
                qc, keys[qc], lambda d: coverage(img, surf, d, proof, cfg["independent_rois"]), resume
            )
            continue
        verified(qc, keys[qc])
        check(
            proof,
            "signal-only proxy: supply reviewed acquisition/projection evidence before smoothing or fitting",
        )
        check(
            m.get("timing_nuisance_registration_reviewed") is True,
            "confirm nonsteady frames, nuisance and registration before modeling",
        )
        support = nb.load(qc / "support.dscalar.nii")
        valid = support.get_fdata()[7] == 1
        check(valid.any() and support.header.get_axis(1) == b, "invalid support")
        if stage == "smooth" or variant == "adaptive":
            verified(
                base / "wb-hole",
                signature({p.name: computation_digest(p) for p in sorted((RF / "code/cifti").glob("*.py"))}),
            )
            wb = shutil.which("wb_command")
            check(wb, "Workbench missing")
            from guards import probe

            helptext = probe([wb, "-cifti-smoothing"], base)["text"]
            check("-cifti-roi" in helptext and "-fwhm" in helptext, "unsupported Workbench")
            keys[smooth] = key("smooth", cfg, [wb], keys[qc])
            if stage == "smooth":
                transaction(smooth, keys[smooth], lambda d: adaptive(img, surf, valid, d, cfg), resume)
                continue
            verified(smooth, keys[smooth])
            img = nb.load(smooth / "adaptive.dtseries.nii")
        check(
            shutil.which("film_gls")
            and "--mode" in __import__("guards").probe(["film_gls", "--help"], base)["text"],
            "verify surface FILM",
        )
        k = key("l1", cfg, [shutil.which("film_gls")], [variant, list(keys.values())])
        if stage == "l1":
            factor = float(np.median(nb.load(source).get_fdata(dtype=np.float32)[:, valid]))

            def model(d):
                _, m = fit(img, surf, valid, design, names, d, factor)
                check(all(x.any() or i + 1 in IGNORE for i, x in enumerate(m)), "empty main contrast")

            transaction(out, k, model, resume)
        else:
            verified(out, k)
            inputs[unit(r)] = (out, k)
    if not preview and stage == "coverage":
        from diagnostics import summary

        for dataset in sorted({r["dataset"] for r in selected}):
            files = [root / unit(r) / "coverage" for r in selected if r["dataset"] == dataset]
            k = signature([verified(p)["input"] for p in files])
            transaction(root / ("summary-" + dataset), k, lambda d: summary(d, files), resume)
    if preview or stage not in ("l2", "mean"):
        return
    if stage == "mean":
        check(not phase and len({r["dataset"] for r in selected}) == 2, "descriptive pooled mean only")
    group = []
    for who, rr in sorted(subjects.items()):
        paths, keys = zip(*(inputs[unit(r)] for r in rr))
        out = root / "L2" / variant / who
        k = signature([who, keys])

        def combine(d):
            def stack(name):
                a = [nb.load(p / (name + ".dscalar.nii")) for p in paths]
                check(all(x.header.get_axis(1) == b for x in a), "L2 axis mismatch")
                if name != "dof":
                    check(
                        all(list(x.header.get_axis(0).name) == names for x in a), "L2 contrast mismatch"
                    )
                return np.stack([x.get_fdata() for x in a])

            e = stack("cope")
            ce, cv, nu, count = fixed(
                e, stack("varcope"), np.broadcast_to(stack("dof"), e.shape), stack("valid")
            )
            for name, a in [("cope", ce), ("varcope", cv), ("dof", nu), ("run_count", count)]:
                scalar(d / (name + ".dscalar.nii"), b, names, a)
            write(d / "runs.json", list(map(str, paths)))

        if stage == "l2":
            transaction(out, k, combine, resume)
        else:
            verified(out, k)
            group.append((who, out, k))
    if stage == "mean":

        def mean(d):
            table(d / "order.tsv", [dict(id=i, path=p, intercept=1) for i, p, _ in group])
            check(len(set(i for i, _, _ in group)) == len(group) > 1, "invalid order")
            effects = np.stack([nb.load(p / "cope.dscalar.nii").get_fdata() for _, p, _ in group])
            var = np.stack([nb.load(p / "varcope.dscalar.nii").get_fdata() for _, p, _ in group])
            support = (np.isfinite(effects) & np.isfinite(var) & (var > 0)).all(0)
            check(support[9].any(), "empty reward support")
            scalar(d / "common.dscalar.nii", b, names, support)
            scalar(d / "descriptive.dscalar.nii", b, names, np.where(support, effects.mean(0), np.nan))

        transaction(root / ("descriptive-" + variant), signature(group), mean, resume)
