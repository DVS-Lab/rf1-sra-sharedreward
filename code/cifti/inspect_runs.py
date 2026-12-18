"""Header-only census; no participant data loads outside the approved pilot."""

from pathlib import Path
import json
import re
import nibabel as nb
import numpy as np
from dense import axes, fingerprint, LEFT, RIGHT, mesh
from guards import check, digest, UP, RF


def unit(r):
    return f"{r['dataset']}_sub-{r['subject']}_ses-{r['session'] or 'none'}_run-{r['run']}"


def rf_source(r):
    s = "sub-" + r["subject"]
    ses = "ses-" + r["session"]
    stem = f"{s}_{ses}_task-sharedreward_run-{r['run']}"
    raw = UP / "bids" / s / ses / "func" / (stem + "_echo-2_part-mag_bold.nii.gz")
    ref = (
        RF
        / "derivatives/fsl"
        / s
        / ses
        / f"L1_task-sharedreward_ses-01_model-1_type-act_run-{r['run']}_smTo-6.feat"
    )
    return UP / "derivatives/fmriprep", UP / "derivatives/freesurfer", raw, ref


def geometry(subject, ses, prep, fs):
    sub = prep / subject
    anatomies = [sub / "anat"]
    if ses:
        anatomies.append(sub / ("ses-" + ses) / "anat")
    native = fs / subject / "surf"
    if ses and (fs / f"{subject}_ses-{ses}" / "surf").is_dir():
        native = fs / f"{subject}_ses-{ses}" / "surf"

    def matches(pattern):
        return sorted({str(p) for a in anatomies for p in a.glob(pattern) if p.is_file()})

    out = dict(
        native=[
            str(native / f"{side}.{kind}")
            for side in ("lh", "rh")
            for kind in ("white", "pial", "sphere.reg")
            if (native / f"{side}.{kind}").is_file()
        ],
        reg_spheres=matches("*sphere*.surf.gii"),
        native_gifti=matches("*white*.surf.gii") + matches("*pial*.surf.gii"),
        transforms=matches("*xfm*"),
        labels=matches("*dseg.nii.gz"),
        area_metrics=matches("*area*.gii"),
    )
    for h, name in [("L", LEFT), ("R", RIGHT)]:
        out[name] = [
            p
            for p in matches("*midthickness*.surf.gii")
            if f"hemi-{h}" in p and "fsLR" in p and "32k" in p
        ]
    return out


def surfaces(info):
    data = json.loads(info["geometry"])
    check(
        all(len(data[s]) == 1 for s in (LEFT, RIGHT)),
        "need unambiguous subject fsLR 32k midthickness pair",
    )
    return {s: Path(data[s][0]) for s in (LEFT, RIGHT)}


def inspect(row, prep, fs, raw, ref, expected_axis, offline=False):
    s = "sub-" + row["subject"]
    loc = prep / s
    if row["session"]:
        loc = loc / ("ses-" + row["session"])
    func = loc / "func"
    stem = raw.name.split("_echo-")[0].split("_bold.nii")[0]
    g = geometry(s, row["session"], prep, fs) if not offline else {}
    out = dict(
        raw_bold=str(raw),
        reference_feat=str(ref),
        geometry=json.dumps(g),
        transforms=json.dumps(sorted(str(x) for x in func.glob(stem + "_*xfm*")) if not offline else []),
        cifti="",
        axis="",
        structures="",
        series="",
        generating="",
        sidecar="",
        reference_evs="",
        mapping_report=(
            str(prep / (s + ".html")) if not offline and (prep / (s + ".html")).is_file() else ""
        ),
        state="not_run",
        problems="",
        provenance="unverified",
        discarded="unknown",
        echo="unknown",
    )
    if offline:
        out["problems"] = "Linux2 paths not inspected"
        return out
    issues = []
    try:
        desc = prep / "dataset_description.json"
        gen = json.loads(desc.read_text()).get("GeneratedBy", []) if desc.is_file() else []
        out["generating"] = json.dumps(gen)
        if not any(str(x.get("Version", "")).startswith("25.2.5") for x in gen):
            issues.append("check generating version")
        matches = [
            p
            for p in func.glob(stem + "*_space-fsLR_den-91k_bold.dtseries.nii")
            if re.fullmatch(
                re.escape(stem) + r"(?:_part-mag)?_space-fsLR_den-91k_bold.dtseries.nii", p.name
            )
        ]
        out["cifti"] = ";".join(map(str, matches))
        if not raw.is_file():
            issues.append("raw BOLD missing")
        if not Path(row["mask"]).is_file():
            issues.append("reference mask missing")
        for field in ["source_events", "confounds", "ev_source"]:
            if row["task_ready"] and not Path(row[field]).is_file():
                issues.append(field + " missing")
        if row["retained"]:
            for file in ["design.mat", "design.con", "design.fsf"]:
                if not (ref / file).is_file():
                    issues.append("missing " + file)
            if (ref / "design.fsf").exists():
                fsf = (ref / "design.fsf").read_text()
                out["reference_evs"] = json.dumps(
                    re.findall(r'^set fmri\(custom\d+\) "([^"]+)"', fsf, re.M)
                )
                delmatch = re.search(r'fmri\(ndelete\) "?(\d+)', fsf)
                if delmatch:
                    out["discarded"] = delmatch[1]
        if len(matches) != 1:
            out.update(
                state="missing" if not matches else "ambiguous",
                problems=";".join(issues + ["series count " + str(len(matches))]),
            )
            return out
        p = matches[0]
        t, b = axes(nb.load(p), True)
        out["axis"] = fingerprint(b)
        out["structures"] = json.dumps({str(name): len(m) for name, _, m in b.iter_structures()})
        out["series"] = json.dumps([len(t), t.step, t.start, t.unit])
        if expected_axis:
            check(expected_axis == out["axis"], "axis order/geometry mismatch")
        check(len(t) == row["n"] and abs(t.step - float(row["tr"])) < 1e-5, "series vs frozen timing")
        rawjson = raw.with_name(raw.name[:-7] + ".json")
        if raw.is_file():
            x = nb.load(raw)
            check(
                x.shape[3] == len(t) and abs(x.header.get_zooms()[3] - t.step) < 1e-5,
                "raw timing mismatch",
            )
            if raw.stat().st_mtime_ns > p.stat().st_mtime_ns:
                issues.append("raw newer than CIFTI; inspect provenance")
        if rawjson.is_file():
            check(
                abs(float(json.loads(rawjson.read_text())["RepetitionTime"]) - t.step) < 1e-5,
                "BIDS TR mismatch",
            )
        else:
            issues.append("check inherited TR metadata")
        if row["subject"] == "10668":
            issues.append("confirm regenerated after reviewed repair; header alone insufficient")
        side = p.with_name(p.name.replace(".dtseries.nii", ".json"))
        if side.is_file():
            meta = json.loads(side.read_text())
            out["sidecar"] = str(side)
            out["echo"] = str(meta.get("EchoCombinationMethod", meta.get("EchoTime", "unknown")))
        if not all(len(g[x]) == 1 for x in [LEFT, RIGHT]):
            issues.append("missing or ambiguous individual midthickness")
        if len(g["native"]) < 6:
            issues.append("native geometry incomplete")
        out.update(
            state="review" if issues else "header_passed",
            problems=";".join(issues),
            provenance="header only; inspect report for registration, echo and dilation",
        )
    except Exception as exc:
        out.update(state="failed", problems=";".join(issues + [str(exc)]))
    return out
