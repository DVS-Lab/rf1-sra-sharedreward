"""Wave 1 pilot safeguards, including optional real FSL tests on synthetic inputs."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import nibabel as nib
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
import dmn_nppi_design as design
import phase_resolved_activation as act
import run_dmn_nppi_pilot as pilot

FSL = Path(os.environ.get("FSLDIR", "/missing")) / "bin"


class DMNPilot(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.contrasts = design.contract()

    def test_selection_requires_a_live_retained_pair_not_ratings(self):
        x = self.tmp
        ledger = x / "retained.tsv"
        ledger.write_text("dataset\tsubject\tsession\trun\nrf1\t10100\t01\t2\n"
                          "rf1\t10101\t01\t1\nrf1\t10101\t01\t2\nds003745\t104\t\t1\n")
        records = {k: dict(path=str(ledger), sha256=pilot.sha(ledger))
                   for k in ("retained", "decisions", "freeze", "status")}
        pilot.save(x / "provenance.json", dict(source_files=records))
        (x / "run_exclusions.tsv").write_text(
            "participant_id\tsession_id\trun\tdisposition\nsub-10100\tses-01\t1\texcluded\n"
            "sub-10100\tses-01\t2\tretained\nsub-10101\tses-01\t1\tretained\nsub-10101\tses-01\t2\tretained\n")
        act.write_tsv(x / "activation_inputs.tsv",
                      "participant_id session_id family contrast cope contrast_name runs strategy live_check".split(),
                      [["sub-10101", "ses-01", "phase_resolved_activation", key, i, name, "1,2", "fixed_effects", "passed"]
                       for i, (key, name) in pilot.CONTRASTS.items()])
        for live in (False, True):
            pilot.save(x / "summary.json", dict(live_image_checks=live, retained_runs=3))
            if not live:
                with self.assertRaisesRegex(ValueError, "check-images"):
                    pilot.select_pair(x)
        self.assertEqual(pilot.select_pair(x), "10101")
        with self.assertRaisesRegex(ValueError, "both RF1"):
            pilot.select_pair(x, "10100")
        ledger.write_text("different ledger\n")
        with self.assertRaisesRegex(ValueError, "changed"):
            pilot.select_pair(x)

    def test_smith_components_signed_and_on_grid(self):
        self.assertEqual(list(pilot.atlas(nib.load(pilot.REFERENCE))), list(range(10)))

    def test_l2_fixed_all_copes(self):
        parents = [self.tmp/f"model-{i}.feat" for i in (1, 2)]
        fsf = self.tmp / "paired.fsf"
        fsf.write_text(design.render_l2(parents, self.tmp / "paired"))
        design.check_l2_settings(fsf, parents)
        with self.assertRaisesRegex(ValueError, "parents"):
            design.check_l2_settings(fsf, parents[::-1])
        fsf.write_text(fsf.read_text().replace("fmri(copeinput.16) 1", "fmri(copeinput.16) 0"))
        with self.assertRaisesRegex(ValueError, "Missing"):
            design.check_l2_settings(fsf, parents)

    def synthetic(self, missing):
        rng = np.random.default_rng(119)
        run = self.tmp / ("empty" if missing else "populated")
        run.mkdir()
        p = dict(feat=run, bold=run / "bold.nii.gz", ev=run / "run-1", confounds=run / "confounds.tsv")
        bold = nib.Nifti1Image(rng.normal(500, 12, (6, 6, 6, 255)).astype("f"), np.eye(4))
        bold.header.set_zooms((1, 1, 1, 1.72))
        nib.save(bold, p["bold"])
        p["events"] = run / "test_events.tsv"
        nib.save(bold, run / "test_echo-2_part-mag_bold.nii.gz")
        (run / "test_echo-2_part-mag_bold.json").write_text('{"RepetitionTime":1.72}')
        np.savetxt(p["confounds"], rng.normal(size=(255, 6)))
        text = act.TEMPLATE.read_text().replace("EVDIR", str(p["ev"]))
        for i, label in enumerate(act.LABELS, 1):
            ev = Path(f"{p['ev']}_{label}.txt")
            if i in missing:
                ev.touch()
                text = text.replace(f"fmri(shape{i}) 3", f"fmri(shape{i}) 10")
            else:
                np.savetxt(ev, [[t, 1, 1] for t in sorted(rng.choice(388, 6, replace=False))])
            if i in (10, 11):
                text = text.replace("SHAPE_"+label.upper(), "10" if i in missing else "3")
        (run / "design.fsf").write_text(text.replace("TR_INFO", "1.72").replace("NVOLUMES", "255"))
        series = {k: run / f"map-{k}.txt" for k in range(10)}
        for path in series.values():
            np.savetxt(path, rng.normal(size=255))
        output = run / "model"
        fsf = output.with_suffix(".fsf")
        fsf.write_text(design.render_l1(p, series, output, self.contrasts, bold))
        pilot.check_inputs(fsf, p, series, bold)
        return output, p, series, bold

    def test_remapping(self):
        output, p, series, bold = self.synthetic({7, 10})
        fsf = output.with_suffix(".fsf")
        settings = act.settings(fsf)
        self.assertEqual([settings[f"fmri(shape{i})"] for i in (7, 10, 11)], ["10", "10", "3"])
        self.assertAlmostEqual(float(settings["fmri(tr)"]), 1.72, 5)
        self.assertEqual(settings["fmri(smooth)"], "0")
        self.assertEqual(settings["fmri(featwatcher_yn)"], "0")
        for i, signs in {14: {39:-1, 41:1, 43:1, 45:-1}, 16: {35:1, 37:-1, 39:-1, 41:1},
                         35: {15:1}}.items():
            actual = {j: float(settings[f"fmri(con_real{i}.{j})"]) for j in range(1, 63)}
            self.assertEqual({k:v for k,v in actual.items() if v}, signs)
        series[3] = series[7]
        with self.assertRaisesRegex(ValueError, "network EV15"):
            pilot.check_inputs(fsf, p, series, bold)

    @unittest.skipUnless((FSL / "feat_model").is_file(), "FSL feat_model unavailable")
    def test_actual_fsl_design_and_wrong_product(self):
        for absent in (set(), {7, 10, 11}):
            with self.subTest(absent=absent):
                output, p, _, _ = self.synthetic(absent)
                subprocess.run([FSL / "feat_model", output, p["confounds"]], cwd=output.parent,
                               check=True, capture_output=True)
                result = design.check_design(output, self.contrasts, 255, 6)
                self.assertEqual(result["columns"], 68)
                x = act.matrix(output.with_suffix(".mat"))
                x[:, 38] = x[:, 40]  # wrong psychological regressor
                with self.assertRaisesRegex(ValueError, "Interaction"):
                    design.check_products(x, act.settings(output.with_suffix(".fsf")))

    @unittest.skipUnless((FSL / "fsl_glm").is_file(), "FSL fsl_glm unavailable")
    def test_ten_independent_fsl_extractions(self):
        output, p, _, bold = self.synthetic(set())
        folder = output.parent
        nib.save(nib.Nifti1Image(np.ones(bold.shape[:3], dtype="f"), bold.affine), folder / "mask.nii.gz")
        rng = np.random.default_rng(2026)
        maps = {k:folder/f"network-{k}.nii.gz" for k in range(10)}
        for path in maps.values():
            signed = rng.normal(size=bold.shape[:3]).astype("f")
            nib.save(nib.Nifti1Image(signed, bold.affine), path)
        original = os.environ["PATH"]
        self.addCleanup(os.environ.__setitem__, "PATH", original)
        os.environ["PATH"] = str(FSL) + os.pathsep + original
        series = pilot.extract(folder, p, maps, 255)
        self.assertEqual(len(series), 10)
        self.assertEqual(np.loadtxt(series[3], ndmin=2).shape, (255, 1))


if __name__ == "__main__":
    unittest.main()
