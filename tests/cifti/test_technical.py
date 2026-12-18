import runpy
import sys
import tempfile
import unittest
from pathlib import Path

import nibabel as nb
import numpy as np

LIB = Path(__file__).resolve().parents[2] / "code/cifti"
sys.path.insert(0, str(LIB))
from dense import scalar
from fixture import phantom

ENGINE = runpy.run_path(str(LIB / "technical-engine"))


class Technical(unittest.TestCase):
    def test_passthrough_weighting_and_common_support(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, b, _, _, _ = phantom(root)
            names = list(map(str, range(1, 29)))
            people = {}
            for i in range(6):
                paths = []
                for j in range(1 if i == 0 else 2):
                    d = root / f"{i}-{j}"
                    d.mkdir()
                    paths.append(d)
                    a = np.ones((28, len(b)))
                    scalar(d/"cope.dscalar.nii", b, names, a*(1+2*j))
                    scalar(d/"varcope.dscalar.nii", b, names, a*(1+3*j))
                    scalar(d/"dof.dscalar.nii", b, ["df"], a[0]*80)
                    if i == 5 and j == 1:
                        a[:, 1] = 0
                    scalar(d/"valid.dscalar.nii", b, names, a)
                p = root / str(i)
                p.mkdir()
                ENGINE["combine"](p, paths, b, names)
                people[str(i)] = p
                self.assertAlmostEqual(nb.load(p/"cope.dscalar.nii").get_fdata()[9,0], 1 if not i else 1.4)
                self.assertAlmostEqual(nb.load(p/"varcope.dscalar.nii").get_fdata()[9,0], 1 if not i else .8)
                self.assertEqual(nb.load(p/"dof.dscalar.nii").get_fdata()[9,0], 80 if not i else 160)
            with self.assertRaises(ValueError):
                ENGINE["descriptive"](root, {"one": p}, b, names)
            ENGINE["descriptive"](root, people, b, names)
            y = nb.load(root/"descriptive.dscalar.nii").get_fdata()
            self.assertTrue(np.isnan(y[6]).all())
            self.assertTrue(np.isnan(y[9,1]))
            np.testing.assert_allclose(y[9,0], 8/6, rtol=np.finfo(np.float32).eps)
            with self.assertRaises(ValueError):
                ENGINE["load"](p/"cope.dscalar.nii", b, names[::-1])
