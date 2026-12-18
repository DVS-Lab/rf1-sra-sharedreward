"""Fit each anatomical component separately with prewhitening; never flatten to voxels."""

import numpy as np
import nibabel as nb
from guards import run, check, write
from dense import axes, mesh, components, estimate, save, scalar


def metric(path, values):
    out = nb.gifti.GiftiImage()
    for a in np.atleast_2d(values):
        field = nb.gifti.GiftiDataArray(a.astype("float32"), intent="NIFTI_INTENT_TIME_SERIES")
        field.coordsys = None
        out.add_gifti_data_array(field)
    nb.save(out, path)


def compact_surface(source, vertices, dest):
    """Surface FILM prewhitens even zero-filled GIFTI columns. Induce a submesh,
    keeping only original faces. Never bridge a coverage gap or pad a time series.
    """
    g = nb.load(source)
    xyz = g.agg_data("pointset")
    triangles = g.agg_data("triangle")
    remap = np.full(len(xyz), -1, np.int32)
    remap[vertices] = np.arange(len(vertices))
    faces = remap[triangles]
    faces = faces[(faces >= 0).all(1)]
    check(len(np.unique(faces)) == len(vertices), "isolated vertices; review support")
    for arr in g.darrays:
        if arr.intent == 1008:
            arr.data = xyz[vertices]
        elif arr.intent == 1009:
            arr.data = faces
        else:
            raise ValueError("unexpected geometry field")
        arr.dims = list(arr.data.shape)
    nb.save(g, dest)
    points, index, _ = mesh(dest, len(vertices))
    check(np.array_equal(points, xyz[vertices]) and np.array_equal(index, faces), "remap drift")
    np.savetxt(dest.parent / "original-vertices.txt", vertices, fmt="%d")


def unpack(folder, stem, is_surface, ix):
    if is_surface:
        paths = list(folder.glob(stem + ".*.gii")) + list(folder.glob(stem + ".gii"))
        check(len(paths) == 1, f"expected one {stem} GIFTI in {folder}")
        a = np.vstack([x.data for x in nb.load(paths[0]).darrays])
        return a[:, ix]
    a = nb.load(folder / (stem + ".nii.gz")).get_fdata()
    return a[ix].reshape(len(ix[0]), -1).T


def fit(img, surfaces, valid, design, labels, d, normalizer):
    t, b = axes(img)
    y = img.get_fdata(dtype=np.float32)
    check(valid.dtype == bool and valid.any() and np.isfinite(y[:, valid]).all(), "invalid mask")
    check(np.isfinite(normalizer) and normalizer > 0, "bad normalization")
    y = np.where(valid, y * (10000 / normalizer), 0.0)
    maps = {k: np.full((len(labels), len(b)), np.nan) for k in ["cope", "varcope", "tstat", "zstat"]}
    res = np.full_like(y, np.nan)
    nu = np.full(len(b), np.nan)
    stats = {}
    for name, sl, w, spec in components(b, surfaces):
        use = valid[sl]
        if not use.any():
            continue
        piece = d / name
        piece.mkdir()
        surf = name in b.nvertices
        folder = piece / "stats"
        cmd = [
            "film_gls",
            "--rn=stats",
            "--sa",
            f"--pd={design}/design.mat",
            f"--con={design}/design.con",
        ]
        if surf:
            original = b.vertex[sl][use]
            compact_surface(surfaces[name], original, piece / "subset.surf.gii")
            ix = np.arange(len(original))
            a = y[:, sl][:, use]
            metric(piece / "input.func.gii", a)
            cmd += [
                "--in=input.func.gii",
                "--mode=surface",
                "--ms=15",
                "--epith=5",
                "--in2=subset.surf.gii",
            ]
        else:
            xyz = b.voxel[sl][use]
            lo = xyz.min(0)
            ix = tuple((xyz - lo).T)
            a = np.zeros((*((xyz - lo).max(0) + 1), len(t)), "float32")
            a[ix] = y[:, sl][:, use].T
            aff = b.affine.copy()
            aff[:3, 3] = nb.affines.apply_affine(aff, lo)
            nb.save(nb.Nifti1Image(a, aff), piece / "input.nii.gz")
            cmd += ["--in=input.nii.gz", "--mode=volumetric", "--thr=1", "--ms=5"]
        run(cmd, piece)
        df = float((folder / "dof").read_text().strip())
        check(np.isfinite(df) and df > 0, "bad DOF")
        nu[sl][use] = df
        for key, out in maps.items():
            for i in range(len(labels)):
                out[i, sl][use] = unpack(folder, key + str(i + 1), surf, ix)[0]
        res[:, sl][:, use] = unpack(folder, "res4d", surf, ix)
        check(np.isfinite(res[:, sl][:, use]).all(), "bad residuals")
        stats[name] = dict(dof=df, residual_mm=estimate(res[:, sl], use, spec))
    mask = np.broadcast_to(valid, maps["cope"].shape).copy()
    for data in maps.values():
        mask &= np.isfinite(data)
    mask &= maps["varcope"] > 0
    for key, data in maps.items():
        scalar(d / (key + ".dscalar.nii"), b, labels, np.where(mask, data, np.nan))
    scalar(d / "valid.dscalar.nii", b, labels, mask)
    scalar(d / "dof.dscalar.nii", b, ["dof"], nu)
    save(d / "residual.dtseries.nii", t, b, res)
    write(
        d / "film.json",
        dict(stats=stats, valid_counts=mask.sum(1).tolist(), normalizer=float(normalizer)),
    )
    return maps, mask
