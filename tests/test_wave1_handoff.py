import csv
import importlib.util
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"code"))
import wave1_handoff as h
from wave1_image_inventory import connectivity_inventory, check_image_set, check_phase_parents


class Handoff(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.tmp=Path(tmp.name)

    def test_one_run_two_run_and_signed_ratings(self):
        pair=h.phase_container("10001",{"1","2"}); one=h.phase_container("10001",{"2"})
        self.assertTrue(h.locations(pair,14,True)["cope_path"].endswith(".gfeat/cope14.feat/stats/cope1.nii.gz"))
        self.assertTrue(h.locations(one,16,False)["varcope_path"].endswith("run-2_smTo-6.feat/stats/varcope16.nii.gz"))
        d=dict(zip(h.CELLS,[3,3,4,-2,-1,-2]),X_FS="-6",X_FC="-1",ratings_status="complete",n_responses="6",ratings_qc_pass="true")
        self.assertTrue(h.rating_check(d))
        with self.assertRaisesRegex(ValueError,"Signed"): h.rating_check(dict(d,X_FS="6"))
        d.update(friend_loss=4,X_FS="-7",X_FC="-2",ratings_qc_pass="false")
        self.assertFalse(h.rating_check(d))

    def test_measures_reject_repeat_visit_bad_ios_and_unproven_roi(self):
        p=self.tmp/"survey"; j=self.tmp/"methods"; j.write_text('{"IOS_friend":"Wave 1 source and scoring"}')
        def write(data):
            p.write_text("participant_id\tsession_id\tIOS_friend\n"+data)
        for text in ["sub-1\tses-02\t1\n","sub-1\tses-01\t0\n","sub-1\tses-01\t3\nsub-1\tses-01\t4\n"]:
            write(text)
            with self.assertRaises(ValueError): h.approved(p,j,{"sub-1"})
        write("sub-1\tses-01\t1\n"); self.assertEqual(h.approved(p,j,{"sub-1"})[0]["sub-1"]["IOS_friend"],"1")
        p.write_text("participant_id\tsession_id\tK_FS\tneural_runs\nsub-1\tses-01\t0\t2\n")
        for meth in ["has PPI",dict(method="smith_dmn_nppi_localized_vs_target",timing="fulltrial",contrast="FS",source="a",roi_provenance="b")]:
            j.write_text(json.dumps({"K_FS":meth}))
            with self.assertRaisesRegex(ValueError,"ROI imports"): h.approved(p,j,{"sub-1"})
        j.write_text(json.dumps({"K_FS":dict(method="smith_dmn_nppi_localized_vs_target",timing="phase_resolved_outcome",
                                              contrast="FS",source="a",roi_provenance="b")}))
        self.assertEqual(h.approved(p,j,{"sub-1"})[0]["sub-1"]["K_FS"],"0")

    def test_bounded_inventory_not_completion(self):
        z=self.tmp/"sub-10001"/"ses-01"/"L2_task-sharedreward_type-nppi-dmn.gfeat"
        for i in (14,16):
            stats=z/f"cope{i}.feat"/"stats";stats.mkdir(parents=True)
            (stats/"cope1.nii.gz").touch()
        (z/"cope14.feat/stats/varcope1.nii.gz").touch()
        (self.tmp/"sub-111"/"L1_type-ppi.feat").mkdir(parents=True)
        r=connectivity_inventory([self.tmp]); self.assertEqual(len(r),1)
        self.assertEqual([r[0][k] for k in ["family","evidence","design","contrast14_files","contrast16_files"]],
                         ["dmn_nppi_candidate","discovered_not_approved","false","true","false"])
        unnamed=self.tmp/"sub-10002"/"ses-01"/"run-2.feat";unnamed.mkdir(parents=True)
        (unnamed/"design.fsf").write_text('set fmri(evtitle20) "Frew_DMN"\nset fmri(shape20) 4\n')
        r=connectivity_inventory([self.tmp])
        self.assertEqual(r[1]["detected_by"],"design_signature");self.assertEqual(r[1]["family"],"dmn_nppi_candidate")
        with self.assertRaises(ValueError): connectivity_inventory([self.tmp/"missing"])

    def test_mriqc_same_reference_not_upstream_flags(self):
        path=self.tmp/"mriqc.tsv"
        d=[dict(subject=str(i),session="01",task="sharedreward",run="1",fd_mean=x,tsnr=10,mriqc_json="source")
           for i,x in enumerate([1,1,1,1,99])]
        d.append(dict(d[0],session="02",fd_mean=200))
        h.tsv(path,d[0],d);keys={(str(i),"1") for i in range(5)}
        v,f=h.compare_mriqc(path,keys);self.assertEqual(f["upper_fd_mean"],1)
        self.assertEqual(v["4","1"]["mriqc_high_fd"],"true");self.assertEqual(v["0","1"]["mriqc_high_fd"],"false")
        with self.assertRaises(ValueError):h.compare_mriqc(path,keys|{("200","1")})

    @unittest.skipUnless(importlib.util.find_spec("nibabel"),"requires imaging Python")
    def test_live_images_and_fixed_support(self):
        import nibabel as nib
        import numpy as np
        from wave1_extract_vs import extract
        def save(name,data,affine=None):
            path=self.tmp/(name+".nii.gz");im=nib.Nifti1Image(np.asarray(data,dtype="float32"),np.eye(4) if affine is None else affine)
            nib.save(im,str(path));return str(path)
        cube=np.ones((3,3,3));mask=cube.copy();mask[0,0,0]=0
        ref=save("ref",mask);note=self.tmp/"decision";note.write_text("synthetic test")
        maps=[]
        for p in ("sub-10001","sub-10002"):
            for c,n in [("FS",14),("FC",16)]:
                variance=cube.copy()
                if p.endswith("2") and n==16: variance[1,1,1]=0
                v=cube*n; v[1,1,1]=2000
                r=dict(cope_path=save(p+c,v),varcope_path=save(p+c+"var",variance),mask_path=ref)
                check_image_set(r,ref,set())
                maps.append(dict(r,participant_id=p,session_id="ses-01",runs="2",family="phase_resolved_activation",
                                 contrast=c,cope=str(n),live_check="passed"))
        table=self.tmp/"images";h.tsv(table,maps[0],maps)
        out=self.tmp/"roi";out.mkdir();self.assertEqual(extract(table,Path(ref),note,out),(2,26,25))
        self.assertEqual(h.rows(out/"activation_roi.tsv")[0]["V_FS"],"14.0")
        r=dict(maps[0],varcope_path=save("zero",cube*0))
        with self.assertRaisesRegex(ValueError,"variance"):check_image_set(r,ref,set())
        r=dict(maps[0],cope_path=save("offgrid",cube,np.diag([2,1,1,1])))
        with self.assertRaisesRegex(ValueError,"grid"):check_image_set(r,ref,set())

    @unittest.skipUnless(importlib.util.find_spec("nibabel"),"requires imaging Python")
    def test_live_wrong_contrast_or_parent_stops(self):
        import numpy as np
        parents=[self.tmp/"r1",self.tmp/"r2"]
        for parent in parents:
            parent.mkdir(); v=np.zeros((34,15));v[13,3]=1
            with (parent/"design.con").open("w") as f:
                f.write("/ContrastName14 F-S\n/Matrix\n");np.savetxt(f,v)
        l2=self.tmp/"l2";l2.mkdir()
        lines=['set fmri(mixed_yn) 3','set fmri(npts) 2','set fmri(copeinput.14) 1']+[
            f'set feat_files({i+1}) "{p}"' for i,p in enumerate(parents)]
        (l2/"design.fsf").write_text("\n".join(lines))
        check_phase_parents(l2,parents,{14:("F-S",[0,0,0,1])})
        with self.assertRaisesRegex(ValueError,"parents"):check_phase_parents(l2,parents[::-1],{14:("F-S",[0,0,0,1])})
        with self.assertRaisesRegex(ValueError,"contrast"):check_phase_parents(l2,parents,{14:("F-S",[0,0,1,-1])})

    def test_actual_freeze_if_siblings_present(self):
        # Optional real integration, never writes into the source checkouts; pure fixtures above run anywhere.
        g=ROOT.parent;args=SimpleNamespace(upstream_root=g/"rf1-sra-linux2",cooper_root=g/"sharedreward-aging",
             approved_measures=None,methods_json=None,roi_measures=None,roi_methods_json=None,historical_ios=None,
             imaging_policy_note=None,check_images=False,connectivity_root=[])
        fs=h.evidence_files(ROOT,args.cooper_root,args.upstream_root)
        if not all(p.is_file() for p in fs.values()): self.skipTest("Requires adjacent private data and Cooper's checkout")
        out=self.tmp/"bundle";out.mkdir(); result=h.build(args,out)
        self.assertEqual([result[k] for k in ("roster","ratings_qc","retained_runs","retained_people","both","two_to_one")],
                         [352,286,581,315,260,22])
        self.assertEqual(result["mriqc_sensitivity"]["retained_flagged"],0)
        people=h.index(h.rows(out/"participants.tsv"),"participant_id")
        imgs=h.rows(out/"activation_inputs.tsv")
        self.assertEqual(len(imgs),630)
        rewritten=[r for r in imgs if people[r["participant_id"]]["disposition"]=="runs_removed"]
        self.assertEqual(len(rewritten),44)
        self.assertTrue(all(f"_run-{r['runs']}_smTo-6.feat/" in r["cope_path"] and ".gfeat/" not in r["cope_path"] for r in rewritten))
        self.assertFalse(any(r["eligible"]=="true" for r in h.rows(out/"model_membership.tsv")))
        # Source fingerprints and downstream selection fail closed if a ledger was replaced after resolution.
        bad=self.tmp/"freeze.json";bad.write_text(json.dumps(dict(json.loads(fs["freeze"].read_text()),ledger_sha256="bad")))
        with patch.object(h,"evidence_files",return_value=dict(fs,freeze=bad)),self.assertRaisesRegex(ValueError,"ledger"):
            h.build(args,self.tmp)

    @unittest.skipUnless(shutil.which("Rscript"),"R required")
    def test_model_families_keying_and_rank(self):
        rng=random.Random(61); people=[];member=[];images=[]
        families=["H1_experience","H1_vulnerability","H2_VS_ROI","H3_VS_DMN_ROI","H4_nested_common","H2_activation_maps"]
        for i in range(55):
            pid=f"sub-{10000+i}"
            row=dict(participant_id=pid,session_id="ses-01",age=23+i,
                     E=rng.gauss(0,1),C=rng.uniform(-4,4),FEVS=rng.uniform(1,30),retained_runs="1")
            for c in ("FS","FC"):
                for k in ("X","V","K"):row[k+"_"+c]=rng.uniform(-1,1)
                images.append(dict(participant_id=pid,session_id="ses-01",family="phase_resolved_activation",
                                   live_check="passed",runs="1",contrast=c))
                for f in families:
                    member.append(dict(participant_id=pid,session_id="ses-01",model=f,contrast=c,eligible="true"))
            people.append(row)
        for name,data in [("participants",people),("model_membership",member),("activation_inputs",images[::-1])]:
            h.tsv(self.tmp/(name+".tsv"),data[0],data)
        for f in families:
            dest=self.tmp/f;cmd=["Rscript",str(ROOT/"code/wave1_group_models.R"),str(self.tmp),f,str(dest)]
            if f in ("H1_vulnerability","H4_nested_common"): cmd.append("--four-way-baseline")
            if f=="H4_nested_common":cmd.append("--neural-interactions")
            run=subprocess.run(cmd,capture_output=True,text=True);self.assertEqual(run.returncode,0,run.stderr)
            self.assertEqual(len(h.rows(dest/"FS"/"ordered-subjects.tsv")),55)
        z=h.rows(self.tmp/"H2_activation_maps"/"FC"/"ordered-images.tsv");self.assertEqual(z[0]["participant_id"],"sub-10000")
        self.assertIn("/NumWaves 8",(self.tmp/"H2_activation_maps"/"FC"/"design.mat").read_text())
        self.assertEqual(len(h.rows(self.tmp/"H4_nested_common"/"FS"/"nested-comparison.tsv")),3)
        dest=self.tmp/"H4-default"
        simple=subprocess.run(["Rscript",str(ROOT/"code/wave1_group_models.R"),str(self.tmp),
                               "H4_nested_common",str(dest),"--four-way-baseline"],capture_output=True,text=True)
        self.assertEqual(simple.returncode,0,simple.stderr);self.assertNotIn("Warning",simple.stderr)
        self.assertEqual(len(h.rows(dest/"FS"/"nested-comparison.tsv")),2)
        for row in people: row["E"]=0
        path=self.tmp/"participants.tsv"
        with path.open("w") as f:
            w=csv.DictWriter(f,fieldnames=people[0],delimiter="\t");w.writeheader();w.writerows(people)
        dest=self.tmp/"rank-test"
        bad=subprocess.run(["Rscript",str(ROOT/"code/wave1_group_models.R"),str(self.tmp),families[0],str(dest)],capture_output=True,text=True)
        self.assertNotEqual(bad.returncode,0);self.assertFalse(dest.exists())


if __name__=="__main__":unittest.main()
