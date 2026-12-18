"""Small reproducible anatomical phantom. No real images or effect estimates."""

from pathlib import Path
import shutil
import numpy as np
import nibabel as nb
from guards import check, write
from dense import LEFT, RIGHT, ax, save, axes, coverage, adaptive, scalar
from design import settings, contract, render, fixed
from film import fit


def phantom(d, n=120, width=12):
    rng = np.random.default_rng(951)
    vertices = np.array([[i, j, 0] for i in range(width) for j in range(width)], "float32") * 2
    faces = []
    for i in range(width - 1):
        for j in range(width - 1):
            a = i * width + j
            faces.extend([(a, a + 1, a + width), (a + 1, a + width + 1, a + width)])
    surfaces = {}
    for side in [LEFT, RIGHT]:
        surf = nb.gifti.GiftiImage(
            darrays=[
                nb.gifti.GiftiDataArray(vertices, intent="pointset"),
                nb.gifti.GiftiDataArray(np.array(faces, "int32"), intent="triangle"),
            ]
        )
        surf.darrays[1].coordsys = None
        surfaces[side] = d / (side + ".surf.gii")
        nb.save(surf, surfaces[side])
    left, right = [
        ax.BrainModelAxis.from_surface(np.arange(width**2 - 1), width**2, name=s) for s in (LEFT, RIGHT)
    ]
    aa = np.indices((10, 6, 6))[0]
    parts = [
        ax.BrainModelAxis.from_mask(a, affine=np.diag([2, 2, 2, 1]), name=s)
        for a, s in [(aa < 5, "CaudateLeft"), (aa >= 5, "CaudateRight")]
    ]
    b = left + right + parts[0] + parts[1]
    t = ax.SeriesAxis(0, 2, n)
    y = rng.normal(10000, 30, (n, len(b))).astype("float32")
    y[1:] += 0.25 * (y[:-1] - 10000)
    hole = (vertices[b.vertex, :2][:, 1] >= 16) & (b.name == LEFT)
    return t, b, surfaces, y, hole


def fixture(d, template, with_film=True):
    n = 210
    t, b, surfaces, y, hole = phantom(d, n)
    phase = len(contract(template)) == 34
    ev = d / "ev"
    ev.mkdir()
    prefix = ev / "run-1" if phase else ev
    rng = np.random.default_rng(843)
    z = settings(
        template.replace("EVDIR", str(prefix) if phase else str(prefix) + "/").replace(
            "MISSED_TRIAL", str(ev / "missed_trial.txt")
        )
    )
    for i in range(1, int(z["evs_real"]) + 1):
        if i in [7, 10, 11]:
            continue
        dest = Path(z[f"custom{i}"])
        onset = np.sort(rng.choice(390, size=9, replace=False))
        np.savetxt(dest, np.c_[onset, np.ones((9, 2))])
    conf = d / "conf.tsv"
    np.savetxt(conf, rng.normal(size=(n, 3)))
    x, c = render(template, prefix, conf, n, 2, d)
    check(not c[6].any() and not x[:, 6].any(), "unhandled empty neutral")
    y += x[:, 0, None] * 700
    y[:, hole] = 1e6
    save(d / "synthetic.dtseries.nii", t, b, y)
    img = nb.load(d / "synthetic.dtseries.nii")
    check(axes(img) == (t, b), "round trip")
    scalar(d / "evidence.dscalar.nii", b, ["acquisition", "projection"], [~hole, ~hole])
    valid = coverage(img, surfaces, d, d / "evidence.dscalar.nii")
    check(np.array_equal(valid, ~hole), "support drift")
    report = dict(
        fixture=True,
        family="phase" if phase else "fulltrial",
        n_ev=int(z["evs_real"]),
        n_con=len(c),
        surface_film="not_run",
    )
    if with_film:
        check(shutil.which("film_gls"), "FILM not installed")
        out = d / "fit"
        out.mkdir()
        maps, mask = fit(img, surfaces, valid, d, [v[0] for v in contract(template)], out, 10000.0)
        check(not mask[:, hole].any(), "coverage hole reentered")
        for name, sl, _ in b.iter_structures():
            use = mask[0, sl]
            check(
                use.any() and np.median(maps["cope"][0, sl][use]) > 0, f"wrong planted direction {name}"
            )
        median = float(np.nanmedian(maps["cope"][0]))
        check(abs(median - 700) < 50, "planted signal recovery")
        report.update(surface_film="passed", median_planted=median)
        # Deliberately vary the precision and the missingness of run two.
        e = maps["cope"][0]
        v = maps["varcope"][0]
        u = np.full(len(e), 180.0)
        ok = mask[0]
        ce, cv, df, count = fixed([e, e + 10], [v, 4 * v], [u, u], [ok, np.ones_like(ok)])
        check(
            np.allclose(ce[ok], e[ok] + 2)
            and np.allclose(cv[ok], 0.8 * v[ok])
            and (df[ok] == 360).all()
            and np.isnan(ce[hole]).all(),
            "fixed effects",
        )
        oe, ov, _, _ = fixed([e], [v], [u], [ok])
        check(np.array_equal(oe[ok], e[ok]) and np.array_equal(ov[ok], v[ok]), "passthrough")
        scalar(d / "fixed.dscalar.nii", b, ["cope", "varcope", "dof", "count"], [ce, cv, df, count])
        report["synthetic_l2"] = "passed"
    from diagnostics import summary

    summary(d, [d], fixture=True)
    write(d / "synthetic.json", report)
