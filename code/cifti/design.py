"""Isolated feat_model parity. Never run feat or legacy scripts."""

import re
from pathlib import Path
import numpy as np
from guards import RF, check, digest, write, run

PHASE = RF / "templates/L1_task-sharedreward_model-1_type-act.fsf"
IGNORE = {7, 8, 9, 20, 21, 22}


def settings(text):
    return {k: v.strip().strip('"') for k, v in re.findall(r"^set fmri\(([^)]+)\)\s+(.+)$", text, re.M)}


def contract(text):
    z = settings(text)
    n = int(z["evs_real"])
    nc = int(z["ncon_real"])
    check((n, nc) in [(10, 28), (14, 34)], "wrong contract")
    check(
        all(
            float(z[p]) == 0
            for p in ["smooth", "temphp_yn", "templp_yn", "ndelete"]
            + [f"{prefix}{i+1}" for prefix in ["tempfilt_yn", "deriv_yn"] for i in range(n)]
        ),
        "smoothing/filter/derivative policy drift",
    )
    return [
        (z[f"conname_real.{i}"], [float(z[f"con_real{i}.{j}"]) for j in range(1, n + 1)])
        for i in range(1, nc + 1)
    ]


def matrix(f):
    return np.loadtxt(f.read_text().split("/Matrix", 1)[1].splitlines(), ndmin=2)


def render(template, evbase, conf, n, tr, d, ref=None):
    exp = contract(template)
    phase = len(exp) == 34
    text = template.replace("OUTPUT", str(d / "unused")).replace("DATA", str(d / "unused.nii.gz"))
    text = text.replace("CONFOUNDEVS", str(conf)).replace("NVOLUMES", str(n)).replace("TR_INFO", str(tr))
    text = text.replace("EVDIR", str(evbase) if phase else str(evbase) + "/")
    text = text.replace("MISSED_TRIAL", str(evbase / "missed_trial.txt"))
    meta = settings(text)
    sources = {str(conf): digest(conf)}
    for i in range(1, len(exp[0][1]) + 1):
        path = Path(meta["custom" + str(i)])
        has = path.is_file() and path.stat().st_size > 0
        if has:
            vals = np.loadtxt(path, ndmin=2)
            check(vals.shape[1] == 3 and np.isfinite(vals).all(), "bad EV")
            sources[str(path)] = digest(path)
        else:
            check(7 <= i <= (11 if phase else 10), f"missing required EV {path}")
        text = re.sub(
            rf"^set fmri\(shape{i}\).*$", f"set fmri(shape{i}) {3 if has else 10}", text, flags=re.M
        )
    confvals = np.loadtxt(conf, ndmin=2)
    check(confvals.shape[0] == n and np.isfinite(confvals).all(), "nuisance rows")
    (d / "design.fsf").write_text(text)
    run(["feat_model", "design", conf], d)
    x, c = matrix(d / "design.mat"), matrix(d / "design.con")
    check(
        x.shape == (n, len(exp[0][1]) + confvals.shape[1]) and c.shape == (len(exp), x.shape[1]),
        "design dimensions",
    )
    check(np.isfinite(x).all() and np.isfinite(c).all(), "nonfinite matrix")
    for i, (_, v) in enumerate(exp):
        if i + 1 in {7, 8, 9} and not x[:, i].any() and not c[i].any():
            continue
        check(
            np.allclose(c[i], np.pad(v, (0, x.shape[1] - len(v))), rtol=0, atol=1e-6), f"contrast {i+1}"
        )
    rank = int(np.linalg.matrix_rank(x))
    estimable = np.max(abs(c - c @ np.linalg.pinv(x) @ x), axis=1) < 1e-5
    estimable &= (c != 0).any(1)
    report = dict(
        rank=rank,
        algebraic_residual_dimension=n - rank,
        estimable=estimable.tolist(),
        sources=sources,
        n=n,
        tr=tr,
        names=[p[0] for p in exp],
        reference="synthetic" if not ref else str(ref),
    )
    if ref:
        z = settings((ref / "design.fsf").read_text())
        check(int(z["npts"]) == n and abs(float(z["tr"]) - tr) < 1e-5, "reference timing")
        for ext, a in [("mat", x), ("con", c)]:
            actual = matrix(ref / f"design.{ext}")
            check(a.shape == actual.shape, "matrix dimensions")
            report[ext + "_max_abs_by_column"] = np.max(abs(a - actual), axis=0).tolist()
    write(d / "design-audit.json", report)
    check(n > rank and all(yes or i + 1 in IGNORE for i, yes in enumerate(estimable)), "nonestimable")
    if ref:
        check(
            all(max(report[k + "_max_abs_by_column"]) <= 1e-6 for k in ["mat", "con"]),
            "reference mismatch",
        )
    return x, c


def fixed(estimates, variances, dofs, valid):
    """Require every intended run, keep support counts and sum fixed-effects DOF."""
    e, v, nu, ok = map(np.asarray, (estimates, variances, dofs, valid))
    check(len(e) in [1, 2] and e.shape == v.shape == nu.shape == ok.shape, "invalid stack")
    ok = (ok == 1) & np.isfinite(e) & np.isfinite(v) & np.isfinite(nu) & (v > 0) & (nu > 0)
    mask = ok.all(0)
    check(mask.any(), "no common support")
    if len(e) == 1:
        out = [a[0] for a in (e, v, nu)]
    else:
        w = np.divide(1.0, v, where=ok, out=np.zeros_like(v, dtype=float))
        with np.errstate(invalid="ignore", divide="ignore"):
            out = [(w * e).sum(0) / w.sum(0), 1 / w.sum(0), nu.sum(0)]
    return tuple(np.where(mask, a, np.nan) for a in out) + (ok.sum(0),)
