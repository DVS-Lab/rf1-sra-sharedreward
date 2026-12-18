"""Static engineering diagnostics. Do not interpret synthetic values as brain data."""

import json
from pathlib import Path
import os
import numpy as np
import nibabel as nb
from guards import check, write, run, table
from dense import save, scalar, LEFT, RIGHT, axes, components, estimate


def summary(d, files, fixture=False):
    # Caller supplies exactly one file per run for a *single* dataset and family.
    check(files and len(files) <= 8, "pilot diagnostic only")
    results = []
    fractions = []
    b = None
    measured = True
    for p in files:
        s = nb.load(p / "support.dscalar.nii")
        if b is None:
            b = s.header.get_axis(1)
        check(s.header.get_axis(1) == b, "unmatched axis")
        m = json.loads((p / "coverage.json").read_text())
        measured &= m["mode"] == "external_support"
        fractions.append(s.get_fdata()[7])
        for name, rec in m["metrics"].items():
            for axis, value in rec.get("baseline_mm", {}).items():
                results.append(dict(run=p.parent.name, structure=name, axis=axis, estimate_mm=value))
    check(len(fractions) == len(files), "missing runs")
    f = np.mean(fractions, axis=0)
    scalar(d / "frequency.dscalar.nii", b, ["run fraction"], f)
    table(d / "baseline.tsv", results)
    measures = []
    w = s.get_fdata()[8]
    for name, sl, _ in b.iter_structures():
        # For multiple subjects, counts are interpretable; do not assign one person's areas to all.
        for target in [0.90, 0.95, 0.98, 1.0]:
            selected = f[sl] >= target
            measures.append(
                dict(
                    structure=name,
                    threshold=target,
                    denominator=len(f[sl]),
                    retained=int(selected.sum()),
                    units=("mm2" if name in b.nvertices else "mm3"),
                    valid_measure=w[sl][selected].sum() if len(files) == 1 else "not_pooled",
                )
            )
    table(d / "coverage-thresholds.tsv", measures)
    os.environ["MPLCONFIGDIR"] = str(d / "mpl")
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    fig, axs = plt.subplots(1, 2, figsize=(11, 4.5), layout="constrained")
    measures = [r for r in measures if r["threshold"] == 1]
    labels = [r["structure"].replace("CIFTI_STRUCTURE_", "").replace("_", " ").title() for r in measures]
    if len(labels) > 6:
        fig.set_size_inches(12, 8)
    axs[0].barh(labels, [100 * r["retained"] / r["denominator"] for r in measures], color="#007d83")
    axs[0].set(xlim=(0, 102), xlabel="Locations supported in every run (%)")
    axs[1].set_yticks(np.arange(len(labels)), labels)
    for i, row in enumerate(measures):
        vals = [
            r["estimate_mm"]
            for r in results
            if r["structure"] == row["structure"] and r["estimate_mm"] is not None
        ]
        axs[1].scatter(vals, np.full(len(vals), i), alpha=0.65, color="#b75021")
    axs[1].set(xlabel="Demeaned neighbor estimate (mm), available axes")
    for a in axs:
        a.invert_yaxis()
        a.spines[["top", "right"]].set_visible(False)
    title = (
        "SYNTHETIC • deliberate left coverage hole"
        if fixture
        else "PILOT • " + ("reviewed support" if measured else "signal proxy only")
    )
    fig.suptitle(f"{title}  |  {len(files)} run(s)", fontweight="bold")
    fig.savefig(d / "diagnostics.png", dpi=160)
    plt.close(fig)


def wb_hole(d):
    """Run the installed Workbench on two extreme hole values, plus zero-add reference."""
    from fixture import phantom

    t, b, surf, y, hole = phantom(d)
    roi = d / "valid.dscalar.nii"
    scalar(roi, b, ["valid"], ~hole)
    observed = []
    for i, val in enumerate([1e7, -1e7]):
        y[:, hole] = val
        src = d / f"in{i}.dtseries.nii"
        dest = d / f"out{i}.dtseries.nii"
        save(src, t, b, y)
        z = nb.load(src)
        check(np.array_equal(z.get_fdata(), y), "no-add identity")
        run(
            [
                "wb_command",
                "-cifti-smoothing",
                src,
                "4",
                "4",
                "COLUMN",
                dest,
                "-fwhm",
                "-cifti-roi",
                roi,
                "-left-surface",
                surf[LEFT],
                "-right-surface",
                surf[RIGHT],
            ],
            d,
        )
        z = nb.load(dest)
        check(axes(z) == (t, b), "WB geometry change")
        observed.append(z.get_fdata()[:, ~hole])
    check(np.isfinite(observed).all() and np.allclose(*observed, atol=1e-5, rtol=0), "WB hole leaked")
    write(
        d / "wb-hole.json",
        dict(checked=True, kernel_fwhm=4, max_difference=float(np.max(abs(observed[0] - observed[1])))),
    )
