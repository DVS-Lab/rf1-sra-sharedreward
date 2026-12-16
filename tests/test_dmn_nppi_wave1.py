"""Synthetic retained-run enrollment, recovery and release checks for Wave 1."""
from collections import Counter
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import nibabel as nib
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
import run_dmn_nppi as full
from wave1_handoff import CONTRASTS, locations, sha, tsv


class Wave1Production(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.base = self.root / "dmn"
        self.report = self.base / "reports/dmn-nppi-wave1-20261216-141516-1234"
        (self.report / "workers").mkdir(parents=True)
        self.people = {"sub-10101": ("1", "2"), "sub-10102": ("1",), "sub-10103": ("2",)}
        for change in (patch.object(full, "BASE", self.base),
                       patch.object(full, "EXPECTED", Counter(self.people.values())),
                       patch.dict(os.environ, {k: str(self.root / k) for k in
                                  ("FSL_DERIVATIVES_ROOT", "BIDS_ROOT", "HARMONIZED_ROOT", "CONFOUNDS_ROOT")})):
            change.start()
            self.addCleanup(change.stop)
        handoff = self.root / "handoff"
        handoff.mkdir()
        self.args = SimpleNamespace(jobs=2, l2_jobs=1, handoff=handoff, audit_only=False)
        ledger, exclusions, inputs = [], [], []
        for pid, runs in self.people.items():
            for r in ("1", "2"):
                status = "retained" if r in runs else "excluded"
                exclusions.append(dict(participant_id=pid, session_id="ses-01", run=r, disposition=status))
                if r in runs:
                    ledger.append(dict(dataset="rf1", subject=pid[4:], session="01", run=r))
            paired = len(runs) == 2
            p = full.paths(pid, runs[0])
            for i, (short, name) in CONTRASTS.items():
                inputs.append(dict(participant_id=pid, session_id="ses-01", family="phase_resolved_activation",
                                   cope=i, contrast=short, contrast_name=name, runs=",".join(runs),
                                   strategy="fixed_effects" if paired else "l1_passthrough", live_check="passed",
                                   **locations(p["l2" if paired else "feat"], i, paired)))
        source = self.root / "ledger.tsv"
        tsv(source, ledger[0].keys(), ledger)
        tsv(handoff / "activation_inputs.tsv", inputs[0].keys(), inputs)
        tsv(handoff / "run_exclusions.tsv", exclusions[0].keys(), exclusions)
        evidence = {k: dict(path=str(source), sha256=sha(source)) for k in ("retained", "decisions", "freeze", "status")}
        full.pilot.save(handoff / "provenance.json", dict(source_files=evidence))
        full.pilot.save(handoff / "summary.json", dict(live_image_checks=True, retained_runs=4))

    def test_enrollment_including_run_two_only_and_changed_inputs(self):
        self.assertEqual(full.cohort(self.args.handoff), self.people)
        path = self.args.handoff / "activation_inputs.tsv"
        path.write_text(path.read_text().replace("type-act_run-2", "type-act_run-1"))
        with self.assertRaisesRegex(ValueError, "Wrong activation"):
            full.cohort(self.args.handoff)

    def test_incomplete_pair_cannot_fall_back_or_publish(self):
        good = {(pid, runs[0]): self.root / pid / "single.feat" for pid, runs in self.people.items()}
        with patch.object(full, "batch", side_effect=[good, {}]) as batch, \
                self.assertRaisesRegex(ValueError, "Incomplete cohort"):
            full.run(self.people, self.report, self.args, {}, [], None, None)
        self.assertEqual(batch.call_args_list[1].args[1], {})
        self.assertEqual(full.read(self.report / "summary.json")["blocked_pairs"], 1)
        self.assertFalse((self.report / "dmn_nppi_inputs.tsv").exists())

    def test_live_final_check_and_image_numbering(self):
        l1 = {(pid, r): self.root / pid / f"run-{r}.feat" for pid, runs in self.people.items() for r in runs}
        l2 = {("sub-10101", "1,2"): self.root / "paired.gfeat"}
        rows = list(full.resolve(self.people, l1, l2))
        self.assertEqual(len(rows), 6)
        self.assertTrue(rows[0]["cope_path"].endswith("cope14.feat/stats/cope1.nii.gz"))
        self.assertTrue(rows[-1]["cope_path"].endswith("run-2.feat/stats/cope16.nii.gz"))
        image = nib.Nifti1Image(np.ones((3, 3, 3), dtype="f"), np.eye(4))
        ref = self.root / "reference.nii.gz"
        nib.save(image, ref)
        for row in rows:
            for field in ("cope_path", "varcope_path", "mask_path"):
                path = Path(row[field])
                path.parent.mkdir(parents=True, exist_ok=True)
                nib.save(image, path)
        with patch.object(full, "batch", side_effect=[l1, l2, l1, l2]) as batch, \
                patch.object(full.pilot, "REFERENCE", ref):
            # A bad variance in one run-2-only case must block the entire release.
            path = Path(rows[-1]["varcope_path"])
            nib.save(nib.Nifti1Image(np.zeros(image.shape, dtype="f"), image.affine), path)
            with self.assertRaisesRegex(ValueError, "variance"):
                full.run(self.people, self.report, self.args, {}, [], image, None)
            self.assertFalse((self.report / "dmn_nppi_inputs.tsv").exists())
            nib.save(image, path)
            full.run(self.people, self.report, self.args, {}, [], image, None)
        self.assertEqual(batch.call_args_list[1].args[1][("sub-10101", "1,2")],
                         [l1["sub-10101", "1"], l1["sub-10101", "2"]])
        self.assertEqual(len(full.rows(self.report / "dmn_nppi_inputs.tsv")), 6)

    def test_complete_run_is_rechecked_not_refit(self):
        args = (("sub-10103", "2"), [], self.report, False, {}, [], None, None)
        root = self.base / "sub-10103/ses-01/run-2"
        root.mkdir(parents=True)
        full.pilot.save(root / "verified.json", dict(tag=self.report.name))
        with patch.object(full, "audit_run", side_effect=ValueError("changed input")), \
                patch.object(full.pilot, "fit_run") as fit, self.assertRaisesRegex(ValueError, "changed input"):
            full.execute(*args)
        fit.assert_not_called()

    def test_audit_only_process_pool_never_starts_missing_work(self):
        tasks = {("sub-10102", "1"): [], ("sub-10103", "2"): []}
        ref = nib.load(full.pilot.REFERENCE)
        result = full.batch("L1", tasks, 2, self.report, True, {}, full.design.contract(), ref, None)
        self.assertEqual(result, {})
        self.assertTrue(all(row["status"] == "failed:ValueError" for row in full.rows(self.report / "L1.tsv")))
        self.assertFalse((self.base / "sub-10102").exists())

    def test_unapproved_change_and_mixed_pilot_block_production(self):
        with patch.object(full, "read", side_effect=[dict(participant_id="sub-10103"), dict(status="pilot_only")]), \
                self.assertRaisesRegex(ValueError, "pilot cohort"):
            full.verify_pilot(self.args.handoff, self.people, {}, [], None, None)

    def test_checkpoint_written_only_after_success(self):
        pid = "sub-10101"
        parents = [self.root / "run1.feat", self.root / "run2.feat"]
        unit = self.base / pid / "ses-01/fixed-effects"
        with patch.object(full.pilot, "fit_pair", side_effect=[RuntimeError("interruption"), Path("ok.gfeat")]):
            with self.assertRaisesRegex(RuntimeError, "interruption"):
                full.execute((pid, "1,2"), parents, self.report, False, {}, [], None, None)
            self.assertFalse((unit / "verified.json").exists())
            retry = self.report.parent / "dmn-nppi-wave1-20261216-152000-5678"
            full.execute((pid, "1,2"), parents, retry, False, {}, [], None, None)
            self.assertTrue((unit / self.report.name).exists())
            self.assertEqual(full.read(unit / "verified.json")["tag"], retry.name)
