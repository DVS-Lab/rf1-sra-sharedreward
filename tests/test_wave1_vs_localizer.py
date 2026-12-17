"""Wave 1 functional VS: selection cannot use a partner comparison or a different sample."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import nibabel as nib
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
import wave1_vs_localizer as vs
from wave1_handoff import rows, tsv, CONTRASTS

FSL = Path(os.environ.get("FSLDIR", "/missing"))


class Localizer(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.ref = nib.load(vs.pilot.REFERENCE)

    def test_signs_and_dm_interactions(self):
        local, fs, fc = vs.selected_contrasts()
        for n, _, task in (fs, fc):
            self.assertEqual(local[2] @ task, 0)
            vector = vs.design.weights(n, task, "real")
            self.assertEqual(set(np.flatnonzero(vector) + 1),
                             {39, 41, 43, 45} if n == 14 else {35, 37, 39, 41})
        local[2][0] = 1
        with patch.object(vs.design, "contract", return_value=[local, fs, fc]):
            with self.assertRaisesRegex(ValueError, "COPE10"):
                vs.selected_contrasts()

    @unittest.skipUnless((FSL / "bin/feat_model").exists(), "FSL unavailable")
    def test_installed_atlas_and_actual_intercept(self):
        limbic, _ = vs.limbic(FSL / "data/atlases", self.ref, self.tmp)
        self.assertTrue(0 < limbic.sum() < 1000)
        for side in ("left", "right"):
            self.assertGreater(vs.hemispheres(limbic, self.ref)[side], 0)
        fsf = vs.render(self.tmp, [self.tmp / str(i) for i in range(315)], self.ref)
        subprocess.run([FSL / "bin/feat_model", fsf.with_suffix("")], check=True, cwd=self.tmp)
        np.testing.assert_array_equal(vs.act.matrix(fsf.with_suffix(".mat")), np.ones((315, 1)))
        np.testing.assert_array_equal(vs.act.matrix(fsf.with_suffix(".con")), [[1]])

    def test_joint_support_and_export(self):
        cube = np.ones((3, 3, 3), dtype="f")
        roi = cube.copy()
        roi[0, 0, 0] = 0
        var = cube.copy()
        var[1, 1, 1] = 0

        def image(name, data):
            path = self.tmp / (name + ".nii.gz")
            nib.save(nib.Nifti1Image(data, np.eye(4)), path)
            return path

        mask = image("mask", roi)
        variance = image("positive", cube)
        note = self.tmp / "decision"
        note.write_text("synthetic")
        sources = []
        people = {"sub-10001": ("1", "2"), "sub-10002": ("2",)}
        for tag, family in (("V", "phase_resolved_activation"), ("K", "phase_resolved_dmn_nppi")):
            table = self.tmp / f"{tag}.tsv"
            sources.append(table)
            data = []
            for i, (pid, runs) in enumerate(people.items()):
                for n, (short, _) in CONTRASTS.items():
                    y = cube * ((n+i) if tag == "V" else -(n+i))
                    y[1, 1, 1] = 999
                    drop = i == 1 and tag == "K" and short == "FC"
                    data.append(dict(participant_id=pid, session_id="ses-01", runs=",".join(runs),
                                     contrast=short, cope=n, family=family, mask_path=mask, live_check="passed",
                                     varcope_path=image("drop", var) if drop else variance,
                                     cope_path=image(pid + tag + short, y)))
            tsv(table, data[0], data if tag == "V" else reversed(data))
        v, k = sources
        self.assertEqual(vs.extract(v, mask, note, self.tmp, k), (2, 26, 25))
        vs.verify_export(self.tmp, people)
        exported = rows(self.tmp / "neural_roi.tsv")
        self.assertEqual([r["neural_runs"] for r in exported], ["1,2", "2"])
        self.assertEqual([float(exported[1][x]) for x in ("V_FS", "V_FC", "K_FS", "K_FC")],
                         [15, 17, -15, -17])
        for key, wrong in (("runs", "1"), ("family", "fulltrial_vs_ppi"), ("cope", 35),
                           ("session_id", "ses-02"), ("live_check", "not_run")):
            path = self.tmp / f"bad-{key}.tsv"
            tsv(path, data[0], [dict(data[0], **{key: wrong})] + data[1:])
            with self.assertRaisesRegex(ValueError, "Unverified"):
                vs.extract(v, mask, note, self.tmp, path)
        with self.assertRaisesRegex(ValueError, "Empty"):
            vs.write_mask(self.tmp / "empty.nii.gz", roi * 0, self.ref)
        Path(data[0]["cope_path"]).unlink()
        with self.assertRaises(FileNotFoundError):
            vs.extract(v, mask, note, self.tmp, k)

    def test_production_manifest(self):
        people = {"sub-10001": ("1", "2"), "sub-10002": ("2",)}
        base = self.tmp / "nppi-dmn"
        report = base / "reports" / "release"
        report.mkdir(parents=True)
        env = dict(FSL_DERIVATIVES_ROOT="act", BIDS_ROOT="bids", HARMONIZED_ROOT="bold", CONFOUNDS_ROOT="conf")
        with patch.object(vs.dmn, "BASE", base), patch.dict(os.environ, env):
            outputs = {}
            for level in ("L1", "L2"):
                entries = []
                outputs[level] = {}
                for pid, runs in people.items():
                    for run in (runs if level == "L1" else (["1,2"] if len(runs) == 2 else [])):
                        unit = base / pid / "ses-01" / ("fixed-effects" if level == "L2" else "run-" + run)
                        unit.mkdir(parents=True)
                        vs.pilot.save(unit / "verified.json", {"tag": "release"})
                        path = vs.dmn.model_root(unit / "release", vs.dmn.paths(pid, run[0]), level == "L2")
                        model = path.with_suffix(".gfeat" if level == "L2" else ".feat")
                        outputs[level][pid, run] = model
                        entries.append(dict(participant_id=pid, runs=run, status="fitted", path=model))
                tsv(report / f"{level}.tsv", entries[0], entries)
            vs.pilot.save(report / "summary.json", dict(l1_passed=3, l1_expected=3, l2_passed=1, l2_expected=1,
                          verified_people=2, expected_people=2, images=4, blocked_pairs=0))
            maps = list(vs.dmn.resolve(people, outputs["L1"], outputs["L2"]))
            table = report / "dmn_nppi_inputs.tsv"
            tsv(table, maps[0], reversed(maps))
            vs.check_report(people, report)
            table.write_text(table.read_text().replace("cope14.feat", "cope10.feat"))
            with self.assertRaisesRegex(ValueError, "release"):
                vs.check_report(people, report)
