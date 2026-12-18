import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "code/cifti"))
import numpy as np
import nibabel as nb
from fixture import phantom
from guards import location, lock, transaction, verified
from dense import (
    axes,
    estimate,
    components,
    fingerprint,
    save,
    scalar,
    search,
    adaptive,
    quality,
    LEFT,
    RIGHT,
)
from design import fixed, contract, PHASE

CFG = json.loads((ROOT / "code/cifti/example.json").read_text())


class Pilot(unittest.TestCase):
    def test_film_submesh(self):
        from film import compact_surface
        src = self.surf[LEFT]
        path = self.d / "masked.surf.gii"
        original = nb.load(src)
        selected = self.b.vertex[(self.b.name == LEFT) & ~self.hole]
        compact_surface(src, selected, path)
        out = nb.load(path)
        np.testing.assert_array_equal(out.agg_data("pointset"), original.agg_data("pointset")[selected])
        faces = original.agg_data("triangle")
        np.testing.assert_array_equal(selected[out.agg_data("triangle")],
                                      faces[np.isin(faces, selected).all(1)])
        with self.assertRaises(ValueError):
            compact_surface(src, np.array([0, 1, 143]), self.d / "orphan.surf.gii")

    def test_session_surfaces(self):
        from inspect_runs import geometry
        for ident in ("sub-1", "sub-1_ses-01"):
            surf = self.d / ident / "surf"
            surf.mkdir(parents=True)
            for h in ["lh", "rh"]:
                for k in ["white", "pial", "sphere.reg"]:
                    (surf / (h + "." + k)).touch()
        for session, ident in [("01", "sub-1_ses-01"), ("", "sub-1")]:
            result = geometry("sub-1", session, self.d, self.d)
            self.assertEqual(len(result["native"]), 6)
            self.assertTrue(all(Path(i).parent.parent.name == ident for i in result["native"]))

    def setUp(self):
        base = location(ROOT, dict(CFG, version="test"))
        with lock(base):
            self.tmp = tempfile.TemporaryDirectory(dir=base)
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.t, self.b, self.surf, self.y, self.hole = phantom(self.d)

    def test_roundtrip(self):
        t, b = self.t, self.b
        p = self.d / "raw.dtseries.nii"
        save(p, t, b, self.y)
        im = nb.load(p)
        self.assertEqual(axes(im), (t, b))
        out = np.empty_like(self.y)
        for name, sl, w, spec in components(b, self.surf):
            self.assertTrue((w > 0).all())
            self.assertTrue(all((e < len(w)).all() for e, _ in spec.values()))
            out[:, sl] = im.dataobj[:, sl]
        np.testing.assert_array_equal(out, self.y)
        idx = np.arange(len(b))
        idx[:2] = [1, 0]
        self.assertNotEqual(fingerprint(b), fingerprint(b[idx]))
        self.assertNotEqual(fingerprint(b), fingerprint(b[::-1]))
        with self.assertRaises(ValueError):
            axes(im, True)

    def test_restart(self):
        d = self.d / "qc"

        def job(p):
            (p / "result").write_text("good")

        transaction(d, "a", job)
        transaction(d, "a", self.fail, True)
        with self.assertRaises(ValueError):
            transaction(d, "b", job, True)
        (d / "result").write_text("bad")
        with self.assertRaises(ValueError):
            verified(d, "a")
        (self.d / "link").symlink_to(d)
        with self.assertRaises(ValueError):
            transaction(self.d / "link", "a", job, True)
        for v in ("../x", ".", "/tmp"):
            with self.assertRaises(ValueError):
                location(ROOT, dict(CFG, version=v))
        with self.assertRaises(ValueError):
            location(ROOT, dict(CFG, production=True))

    def test_gaps(self):
        ok = np.array([[1, 1, 1, 0], [1, 0, 1, 1]])
        c, v, df, n = fixed(
            [[1, 5, 9, 8], [6, 3, 7, 8]], [[1, 1, 1, 2], [4, 4, 0, 1]], [[40] * 4, [50] * 4], ok
        )
        self.assertTrue(np.isnan(c[1:]).all())
        np.testing.assert_array_equal(n, [2, 1, 1, 1])
        np.testing.assert_allclose([c[0], v[0], df[0]], [2, 0.8, 90])
        c, v, *_ = fixed([[1, 2]], [[2, 4]], [[11, 11]], [[1, 1]])
        np.testing.assert_array_equal(c, [1, 2])
        np.testing.assert_array_equal(v, [2, 4])
        with self.assertRaises(ValueError):
            fixed([[1]], [[0]], [[10]], [[1]])

    def test_neighbor_formula(self):
        # Independent paired samples with known Gaussian lag covariance.
        z = np.random.default_rng(452).normal(size=(500, 200))
        r = 2 ** (-2 * (2 / 5) ** 2)
        z[:, 1::2] = r * z[:, ::2] + np.sqrt(1 - r * r) * z[:, 1::2]
        spec = {"x": (np.arange(200).reshape(-1, 2), np.full(100, 2))}
        self.assertAlmostEqual(estimate(z, np.ones(200, bool), spec)["x"], 5, delta=0.12)
        self.assertIsNone(estimate(z, np.zeros(200, bool), spec)["x"])

    def test_search(self):
        f = lambda x: np.sqrt(9 + x * x)
        self.assertEqual(search(3, f, 5, 0.1, 5)[:2], (4, "within"))
        self.assertEqual(search(7, self.fail, 5, 0.1, 5)[:2], (0, "excess"))
        self.assertEqual(search(None, self.fail, 5, 0.1, 5)[1], "unreliable")
        self.assertEqual(search(3, lambda x: 3, 5, 0.1, 3)[1], "not_converged")

    def test_masked_adapter(self):
        # Stub checks orchestration and numerical isolation; not a Workbench test.
        y = self.y
        t, b = self.t, self.b
        y += np.random.default_rng(1).normal(0, 30, (len(t), 1))
        calls = []

        def backend(args, d):
            self.assertIn("-fwhm", args)
            self.assertNotIn("-merged-volume", args)
            roi = nb.load(args[args.index("-cifti-roi") + 1]).get_fdata()[0] > 0
            self.assertEqual(len(set(b.name[roi])), 1)
            self.assertFalse(roi[self.hole].any())
            data = nb.load(args[2]).get_fdata()
            self.assertFalse(data[:, self.hole].any())
            calls.append(b.name[roi][0])
            data[:, roi] = 0.5 * (data[:, roi] + data[:, roi].mean(1, keepdims=True))
            save(args[6], t, b, data)

        results = []
        with patch("dense.run", backend):
            for i, value in enumerate([1e9, -1e9]):
                d = self.d / str(i)
                d.mkdir()
                y[:, self.hole] = value
                p = d / "raw.dtseries.nii"
                save(p, t, b, y)
                adaptive(nb.load(p), self.surf, ~self.hole, d, CFG)
                results.append(nb.load(d / "adaptive.dtseries.nii").get_fdata())
        self.assertEqual(set(calls), set(b.name))
        np.testing.assert_array_equal(*results)
        self.assertFalse(results[0][:, self.hole].any())
        self.assertEqual(len(contract(PHASE.read_text())), 34)
