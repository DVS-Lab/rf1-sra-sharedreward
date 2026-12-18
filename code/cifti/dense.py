"""CIFTI geometry and masked, per-structure engineering diagnostics."""

import math
import numpy as np
import nibabel as nb
from nibabel.cifti2 import cifti2_axes as ax
from guards import check, signature, run, write

LEFT, RIGHT = ("CIFTI_STRUCTURE_CORTEX_" + side for side in ("LEFT", "RIGHT"))


def fingerprint(b):
    """Includes medial wall by complement, full structure order and voxel frame."""
    check(isinstance(b, ax.BrainModelAxis), "not brain models")
    return signature(
        [
            b.name.tolist(),
            b.vertex.tolist(),
            b.voxel.tolist(),
            b.nvertices,
            b.volume_shape,
            None if b.affine is None else b.affine.tolist(),
        ]
    )


def axes(img, real=False):
    check(isinstance(img, nb.Cifti2Image) and img.ndim == 2, "not dense CIFTI")
    t, b = map(img.header.get_axis, [0, 1])
    check(
        isinstance(t, ax.SeriesAxis) and t.unit == "SECOND" and t.start == 0 and t.step > 0,
        "invalid time axis",
    )
    if real:
        check(len(b) == 91282 and b.nvertices == {LEFT: 32492, RIGHT: 32492}, "not fsLR 91k")
        check(b.affine is not None and abs(np.linalg.det(b.affine[:3, :3])) > 0, "invalid affine")
        xyz = b.voxel[b.volume_mask]
        check(
            (xyz >= 0).all()
            and (xyz < b.volume_shape).all()
            and len(np.unique(xyz, axis=0)) == len(xyz),
            "invalid subcortex",
        )
        for side in [LEFT, RIGHT]:
            v = b.vertex[b.name == side]
            check(
                len(v) > 0 and (v >= 0).all() and (v < 32492).all() and np.all(np.diff(v) > 0),
                "invalid vertex order",
            )
        names = [s for s, _, _ in b.iter_structures()]
        check(names[:2] == [LEFT, RIGHT] and len(names) == len(set(names)), "structure order")
    return t, b


def save(path, a, b, y):
    img = nb.Cifti2Image(np.asarray(y, "float32"), header=nb.Cifti2Header.from_axes((a, b)))
    img.nifti_header.set_intent("ConnDenseSeries" if isinstance(a, ax.SeriesAxis) else "ConnDenseScalar")
    nb.save(img, path)
    read = nb.load(path)
    check(read.header.get_axis(0) == a and read.header.get_axis(1) == b, "axis changed")


def scalar(path, b, labels, y):
    save(path, ax.ScalarAxis(labels), b, np.atleast_2d(y))


def mesh(path, n):
    g = nb.load(path)
    xyz = np.asarray(g.agg_data("pointset"), float)
    faces = np.asarray(g.agg_data("triangle"), int)
    check(
        xyz.shape == (n, 3)
        and np.isfinite(xyz).all()
        and faces.ndim == 2
        and faces.shape[1] == 3
        and faces.min() >= 0
        and faces.max() < n,
        "invalid mesh",
    )
    u, v, w = xyz[faces].transpose(1, 0, 2)
    area = np.linalg.norm(np.cross(v - u, w - u), axis=1) / 2
    weights = np.bincount(faces.ravel(), np.repeat(area / 3, 3), minlength=n)
    check((weights > 0).all(), "invalid vertex areas")
    return xyz, faces, weights


def components(b, surfaces):
    """Return physical edges and area/volume, never adjacency of packed indices."""
    for name, sl, m in b.iter_structures():
        if name in b.nvertices:
            xyz, f, weight = mesh(surfaces[name], b.nvertices[name])
            e = np.unique(np.sort(np.vstack([f[:, [i, (i + 1) % 3]] for i in range(3)]), 1), axis=0)
            ix = np.full(len(xyz), -1)
            ix[m.vertex] = np.arange(len(m))
            edges = ix[e]
            edges = edges[(edges >= 0).all(axis=1)]
            coords = xyz[m.vertex]
            yield name, sl, weight[m.vertex], {
                "mesh": (edges, np.linalg.norm(coords[edges[:, 0]] - coords[edges[:, 1]], axis=1))
            }
        else:
            lookup = {tuple(p): i for i, p in enumerate(m.voxel)}
            spec = {}
            for j, unit in enumerate(np.eye(3, dtype=int)):
                edges = np.array(
                    [
                        (i, lookup[tuple(p + unit)])
                        for i, p in enumerate(m.voxel)
                        if tuple(p + unit) in lookup
                    ],
                    int,
                ).reshape((-1, 2))
                spec["xyz"[j]] = edges, np.full(len(edges), np.linalg.norm(b.affine[:3, j]))
            yield name, sl, np.full(len(m), abs(np.linalg.det(b.affine[:3, :3]))), spec


def estimate(y, valid, spec, minimum=40):
    """Gaussian-equivalent FWHM from demeaned edge correlations. Not WB ACF."""
    values = {}
    for label, (edges, dist) in spec.items():
        use = valid[edges].all(1) & (dist > 0)
        e = edges[use]
        if len(e) < minimum:
            values[label] = None
            continue
        prod = []
        for i in range(0, len(e), 2048):
            a, b = (y[:, idx].astype(float) for idx in e[i : i + 2048].T)
            a -= a.mean(0)
            b -= b.mean(0)
            denom = np.linalg.norm(a, axis=0) * np.linalg.norm(b, axis=0)
            prod.extend(np.divide((a * b).sum(0), denom, out=np.zeros_like(denom), where=denom > 0))
        rho = np.mean(prod)
        if not 0 < rho < 1:
            values[label] = None
            continue
        # Solve mean exp(-2 log(2) d^2 / FWHM^2) = measured correlation.
        lo, hi = 0.0, 100.0
        for _ in range(32):
            w = (lo + hi) / 2
            if np.exp(-2 * math.log(2) * (dist[use] / w) ** 2).mean() < rho:
                lo = w
            else:
                hi = w
        values[label] = (lo + hi) / 2 if hi < 100 else None
    return values


def quality(y):
    check(y.shape[0] > 2, "too few frames")
    finite = np.isfinite(y).all(0)
    safe = np.where(finite, y, 0.0)
    mu = safe.mean(0, dtype=float)
    sd = safe.std(0, ddof=1, dtype=float)
    tsnr = np.divide(mu, sd, out=np.zeros_like(sd), where=sd > 0)
    return finite, mu, sd, tsnr, finite & (sd > 0) & (mu > 0)


def coverage(img, surfaces, d, proof=None, rois=None):
    t, b = axes(img)
    y = img.get_fdata(dtype=np.float32)
    finite, mu, sd, tsnr, signal = quality(y)
    labels = [
        "finite",
        "mean",
        "sd",
        "tsnr",
        "signal_proxy",
        "acquisition",
        "projection",
        "valid",
        "weight",
    ]
    weights = np.zeros(len(b))
    acq = proj = np.full(len(b), np.nan)
    if proof is not None:
        p = nb.load(proof)
        check(
            p.header.get_axis(1) == b
            and list(p.header.get_axis(0).name) == ["acquisition", "projection"],
            "wrong evidence axis/labels",
        )
        acq, proj = p.get_fdata()
        check(np.isin([acq, proj], [0, 1]).all(), "support must be binary")
    valid = signal & (acq == 1) & (proj == 1) if proof else signal
    stats = {}
    for name, sl, w, spec in components(b, surfaces):
        weights[sl] = w
        stats[name] = dict(
            total=len(w),
            valid=int(valid[sl].sum()),
            measure="mm2" if name in b.nvertices else "mm3",
            measure_total=w.sum(),
            measure_valid=w[valid[sl]].sum(),
            baseline_mm=estimate(y[:, sl], valid[sl], spec),
        )
    for label, path in (rois or {}).items():
        roi = nb.load(path)
        check(roi.shape == (1, len(b)) and roi.header.get_axis(1) == b, "ROI alignment")
        inside = roi.get_fdata()[0] > 0
        check(
            inside.any() and (b.surface_mask[inside].all() or b.volume_mask[inside].all()),
            "ambiguous ROI",
        )
        stats["roi_" + label] = dict(
            total=int(inside.sum()),
            valid=int((inside & valid).sum()),
            measure_total=weights[inside].sum(),
            measure_valid=weights[inside & valid].sum(),
            fraction=weights[inside & valid].sum() / weights[inside].sum(),
        )
    scalar(
        d / "support.dscalar.nii", b, labels, [finite, mu, sd, tsnr, signal, acq, proj, valid, weights]
    )
    write(
        d / "coverage.json",
        dict(
            metrics=stats,
            mode="external_support" if proof else "signal_proxy_only",
            unknown="partial ribbon/dilation and low signal not certified by signal proxy",
        ),
    )
    return valid


def search(baseline, measure, target, tolerance, iterations):
    if baseline is None or not np.isfinite(baseline):
        return 0.0, "unreliable", []
    if baseline >= target - tolerance:
        return 0.0, "excess" if baseline > target + tolerance else "within", []
    low, high = 0.0, None
    k = math.sqrt(target**2 - baseline**2)
    attempts = []
    best = (abs(baseline - target), 0.0)
    for _ in range(iterations):
        achieved = measure(k)
        attempts.append([k, achieved])
        if achieved is None or not np.isfinite(achieved):
            return best[1], "unreliable", attempts
        best = min(best, (abs(achieved - target), k))
        if best[0] <= tolerance:
            return best[1], "within", attempts
        if achieved > target:
            high = k
        else:
            low = k
        k = (low + high) / 2 if high is not None else min(2 * target, 1.5 * k)
    return best[1], "not_converged", attempts


def adaptive(img, surfaces, valid, d, cfg):
    t, b = axes(img)
    y = img.get_fdata(dtype=np.float32)
    check(np.isfinite(y[:, valid]).all() and valid.any(), "bad input")
    output = np.where(valid, y, 0.0)
    original = d / "input.dtseries.nii"
    save(original, t, b, output)
    report = {}
    for name, sl, _, spec in components(b, surfaces):

        def fwhm(arr):
            vals = list(estimate(arr[:, sl], valid[sl], spec).values())
            return None if None in vals else float(np.mean(vals))

        start = fwhm(y)
        mask = np.zeros(len(b), bool)
        mask[sl] = valid[sl]
        roi = d / (name + ".dscalar.nii")
        scalar(roi, b, ["valid"], mask)
        candidates = {}

        def measure(k):
            dest = d / (name + str(len(candidates)) + ".dtseries.nii")
            cortical = name in b.nvertices
            cmd = [
                "wb_command",
                "-cifti-smoothing",
                original,
                str(k if cortical else 0),
                str(0 if cortical else k),
                "COLUMN",
                dest,
                "-fwhm",
                "-cifti-roi",
                roi,
                "-left-surface",
                surfaces[LEFT],
                "-right-surface",
                surfaces[RIGHT],
            ]
            run(cmd, d)
            z = nb.load(dest)
            u, m = axes(z)
            check(t == u and m == b, "Workbench axis drift")
            arr = z.get_fdata(dtype=np.float32)
            check(np.isfinite(arr[:, mask]).all(), "bad smoothing")
            candidates[k] = arr[:, mask].copy()
            value = fwhm(arr)
            dest.unlink()  # our unique, transient candidate only
            return value

        k, status, history = search(
            start, measure, cfg["diagnostic_target_mm"], cfg["tolerance_mm"], cfg["max_iterations"]
        )
        if k:
            output[:, mask] = candidates[k]
        end = fwhm(output)
        report[name] = dict(
            kernel=k,
            status=status,
            history=history,
            baseline=start,
            achieved=end,
            error=None if end is None else end - cfg["diagnostic_target_mm"],
        )
    check(not output[:, ~valid].any(), "invalid support filled")
    save(d / "adaptive.dtseries.nii", t, b, output)
    scalar(d / "valid.dscalar.nii", b, ["valid"], valid)
    write(d / "smoothing.json", report)
