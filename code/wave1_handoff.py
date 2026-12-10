#!/usr/bin/env python3
"""Build private, keyed RF1 Wave 1 inputs. No FEAT, REDCap writes or new exclusions."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile
from collections import defaultdict
from statistics import mean, quantiles

from wave1_image_inventory import check_image_set, check_phase_parents, connectivity_inventory

ROOT = Path(__file__).resolve().parents[1]
PHASE = "logs/records/phase-resolved-20261005-144746"
AUDIT = "logs/records/L3-preliminary/L3-FLAME1-age-interactions-20261019-091356/readiness"
LEDGER = "logs/records/exclusion-ledger"
NA = "n/a"
CONTRASTS = {14: ("FS", "F-S (rew-pun)"), 16: ("FC", "F-C (rew-pun)")}
CELLS = [f"{p}_{o}" for p in ("friend", "stranger", "computer") for o in ("win", "loss")]
EXTRA = ("IOS_friend", "IOS_stranger", "E", "FEVS", "V_FS", "V_FC", "K_FS", "K_FC")


def need(condition, message):
    if not condition:
        raise ValueError(message)


def rows(path, fields=(), sep="\t"):
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f, delimiter=sep)
        keys = reader.fieldnames or []
        need(len(keys) == len(set(keys)) and set(fields) <= set(keys), f"Wrong headers: {path.name}")
        result = list(reader)
        need(all(None not in row and None not in row.values() for row in result), f"Ragged table: {path.name}")
        return result


def index(data, *keys):
    result = {}
    for row in data:
        key = tuple(row[k] for k in keys)
        key = key[0] if len(key) == 1 else key
        need(key not in result, f"Duplicate key in {','.join(keys)}")
        result[key] = row
    return result


def tsv(path, fields, data):
    with path.open("x", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        for r in data:
            writer.writerow({k: r.get(k, NA) for k in fields})


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def private_target(path):
    """Allow an external private directory or a Git-ignored derivative, never a tracked report path."""
    dest=path.resolve()
    ancestor=next(p for p in dest.parents if p.is_dir())
    repo=subprocess.run(["git","-C",str(ancestor),"rev-parse","--show-toplevel"],capture_output=True,text=True)
    if repo.returncode==0:
        root=Path(repo.stdout.strip())
        checked=subprocess.run(["git","-C",str(root),"check-ignore","-q","--",
                                str((dest/"participants.tsv").relative_to(root))])
        need(checked.returncode==0,"Participant-level output in Git must be inside an ignored directory (e.g., derivatives/)")
    return dest


def runset(text):
    if not text:
        return set()
    items = text.split(",")
    need(len(set(items)) == len(items) and set(items) <= {"1", "2"}, "Bad Wave 1 run list")
    return set(items)


def finite(value):
    n = float(value)
    need(math.isfinite(n), "Nonfinite measurement")
    return n


def rating_check(row):
    need(row["ratings_qc_pass"] in ("true", "false"), "Bad ratings flag")
    vals = {k: finite(row[k]) for k in CELLS if row[k] != NA}
    need(all(n.is_integer() and -5 <= n <= 5 for n in vals.values()), "Invalid PsychoPy rating")
    if row["ratings_status"] == "complete":
        need(len(vals) == 6 and row["n_responses"] == "6", "Incomplete raw cells")
    keep = len(vals) == 6 and len(set(vals.values())) > 1 and all(
        vals[p+"_win"] >= vals[p+"_loss"] for p in ("friend", "stranger", "computer"))
    need(keep == (row["ratings_qc_pass"] == "true"), "Source ratings rule disagrees")
    for contrast, partner in (("FS", "stranger"), ("FC", "computer")):
        cols = ["friend_win", "friend_loss", partner+"_win", partner+"_loss"]
        supplied = row["X_"+contrast]
        if set(cols) <= vals.keys():
            a, b, c, d = (vals[k] for k in cols)
            need(finite(supplied) == a-b-c+d, "Signed sharing contrast differs")
        else:
            need(supplied == NA, "Contrast with missing rating")
    return keep


def approved(path, methods, roster):
    if path is None and methods is None:
        return {}, {}
    need(path and methods, "Supply both --approved-measures and --methods-json")
    data = rows(path, ["participant_id", "session_id"])
    need(data, "Empty approved measures")
    evidence = json.loads(methods.read_text())
    cols = set(data[0]) - {"participant_id", "session_id", "neural_runs"}
    need(cols and cols <= set(EXTRA) and cols == set(evidence), "Document each and only supplied measure")
    for k, detail in evidence.items():
        if k.startswith(("V_","K_")):
            modes = {"localized_vs_activation"} if k.startswith("V_") else {
                "localized_vs_seed_smith_dmn_target","smith_dmn_nppi_localized_vs_target"}
            need("neural_runs" in data[0] and isinstance(detail,dict) and detail.get("method") in modes and
                 detail.get("timing")=="phase_resolved_outcome" and detail.get("contrast")==k[2:] and
                 all(isinstance(detail.get(f),str) and detail[f].strip() for f in ("source","roi_provenance")),
                 "ROI imports require retained neural_runs, correct contrast, outcome timing, method and ROI provenance")
        else:
            need(isinstance(detail, str) and detail.strip(), "Missing score/visit provenance")
    if "K_FS" in evidence and "K_FC" in evidence:
        need(evidence["K_FS"]["method"]==evidence["K_FC"]["method"], "Mixed connectivity directions")
    by = index(data, "participant_id")
    need(set(by) <= roster and all(r["session_id"] == "ses-01" for r in data), "Unlinked/ambiguous Wave 1 measure")
    for r in data:
        for k in cols:
            if r[k] not in ("", NA):
                n = finite(r[k])
                if k.startswith("IOS_"):
                    need(n.is_integer() and 1 <= n <= 7, "Invalid IOS score")
            else:
                r[k] = NA
    return by, evidence


def evidence_files(root, aging, up):
    return dict(demo=up/"bids/participants.tsv", ratings=up/"derivatives/behavioral/sharedreward/ses-01/ratings_summary.tsv",
                mriqc=up/"qc/run_qc.tsv",
                phase=root/PHASE/"verified-subject-outputs.tsv", l1=root/PHASE/"L1-all.tsv",
                phase_audit=root/PHASE/"summary.json",phase_design=root/PHASE/"provenance.json",
                cross=root/"templates/CONTRAST_CROSSWALK.tsv", qc=aging/"logs/records/analysis-qc-run-level.tsv",
                task=aging/"logs/records/analysis-run-dispositions.tsv", decisions=aging/"docs/exclusion_ledger.tsv",
                freeze=aging/LEDGER/"provenance.json", status=aging/LEDGER/"subject-status.tsv",
                retained=aging/LEDGER/"retained-L1.tsv", candidates=aging/LEDGER/"candidates.tsv",
                vscheck=aging/AUDIT/"subject-audit.tsv")


def phase_container(sub, selected):
    base = Path("/ZPOOL/data/projects/rf1-sra-sharedreward/derivatives/fsl")/("sub-"+sub)/"ses-01"
    if selected == {"1", "2"}:
        return base/"L2_task-sharedreward_ses-01_model-1_type-act_smTo-6.gfeat"
    need(len(selected) == 1, "Cannot select phase model without retained runs")
    return base/f"L1_task-sharedreward_ses-01_model-1_type-act_run-{next(iter(selected))}_smTo-6.feat"


def locations(model, number, paired):
    feat = model/f"cope{number}.feat" if paired else model
    i = 1 if paired else number
    return dict(cope_path=str(feat/f"stats/cope{i}.nii.gz"), varcope_path=str(feat/f"stats/varcope{i}.nii.gz"),
                mask_path=str(feat/"mask.nii.gz"))


def compare_mriqc(path, l1):
    """Sensitivity only: conventional fences on this same task-ready RF1 baseline reference population."""
    source=index([r for r in rows(path,("subject","session","task","run","tsnr","fd_mean","mriqc_json"))
                  if r["session"]=="01" and r["task"]=="sharedreward"],"subject","run")
    need(set(l1)<=source.keys(),"MRIQC table does not cover all task-ready RF1 runs; resolve source first")
    values={}
    for k in l1:
        r=source[k]
        need(r["mriqc_json"] not in ("",NA),"Missing MRIQC source path")
        values[k]=(finite(r["fd_mean"]),finite(r["tsnr"]))
        need(values[k][0]>=0 and values[k][1]>0,"Invalid MRIQC IQM")
    fd=quantiles([v[0] for v in values.values()],n=4,method="inclusive")
    ts=quantiles([v[1] for v in values.values()],n=4,method="inclusive")
    high=fd[2]+1.5*(fd[2]-fd[0]);low=ts[0]-1.5*(ts[2]-ts[0])
    return {k:{"mriqc_fd_mean":fd,"mriqc_tsnr":ts,"mriqc_high_fd":str(fd>high).lower(),
               "mriqc_low_tsnr":str(ts<low).lower()} for k,(fd,ts) in values.items()},dict(
               reference_task_ready_runs=len(values),upper_fd_mean=high,lower_tsnr=low)


def build(args, out):
    files = evidence_files(ROOT, args.cooper_root, args.upstream_root)
    def rf(k):
        return [r for r in rows(files[k], ("dataset", "subject", "session")) if r["dataset"] == "rf1" and r["session"] == "01"]
    demo = index(rows(files["demo"], ("participant_id", "age", "sex")), "participant_id")
    ratings = index(rows(files["ratings"], CELLS+["X_FS","X_FC","participant_id","session_id","ratings_status",
                                                "n_responses","ratings_qc_pass","ratings_qc_reason"]), "participant_id")
    need(set(demo) == set(ratings) and all(re.fullmatch(r"sub-\d+", p) and r["session_id"] == "ses-01"
                                          for p,r in ratings.items()), "Ratings and baseline roster do not agree")
    extra, methods = approved(args.approved_measures, args.methods_json, set(demo))
    if methods:
        files.update(approved_measures=args.approved_measures, methods=args.methods_json)
    roi, roi_methods = approved(args.roi_measures, args.roi_methods_json, set(demo))
    if roi_methods:
        need(set(roi_methods) <= {"V_FS","V_FC","K_FS","K_FC"} and not (methods.keys() & roi_methods.keys()),
             "Separate ROI input may only add new neural measures")
        for pid,r in roi.items():
            base=extra.setdefault(pid,{})
            if base.get("neural_runs") not in (None,"",NA):
                need(base["neural_runs"]==r["neural_runs"],"ROI collections disagree on retained runs")
            base.update(r)
        files.update(roi_measures=args.roi_measures,roi_methods=args.roi_methods_json)
        methods.update(roi_methods)
        if "K_FS" in methods and "K_FC" in methods:
            need(methods["K_FS"]["method"]==methods["K_FC"]["method"], "Mixed connectivity directions")
    if args.imaging_policy_note:
        need(args.imaging_policy_note.read_text().strip(),"Empty imaging-policy decision record")
        files["imaging_policy_note"]=args.imaging_policy_note
    # Legacy IOS values are for reconciling an updated visit-linked export, never for silently filling C.
    legacy = {}
    if args.historical_ios:
        files["historical_ios"] = args.historical_ios
        seen = set()
        for r in rows(args.historical_ios, ("sub_id_rf1_data", "ios_friend_score", "ios_stranger_score"), ","):
            pid = "sub-"+r["sub_id_rf1_data"].strip()
            if pid not in demo:
                continue
            need(pid not in seen, "Duplicate directly matched legacy ID"); seen.add(pid)
            try:
                v = [float(r[k]) for k in ("ios_friend_score", "ios_stranger_score")]
            except ValueError:
                continue
            if all(x.is_integer() and 1 <= x <= 7 for x in v):
                legacy[pid] = v
    freeze = json.loads(files["freeze"].read_text())
    need(freeze["pending_as"] == "fail" and freeze["n_pending_imaging_rows"] == 0 and
         freeze["ledger_sha256"] == sha(files["decisions"]), "Unresolved or changed Cooper ledger; rebuild with Cooper")
    status = index(rf("status"), "subject"); rr = index(rf("retained"), "subject", "run")
    qc = index([r for r in rf("qc") if r["stage"] == "post_target_blur"], "subject", "run")
    task = index(rf("task"), "subject", "run")
    need(all(r["disposition"] in ("task_ready","task_excluded","review_hold") for r in task.values()),
         "Unknown upstream task disposition")
    ph = index([r for r in rows(files["phase"]) if r["session"]=="01"], "subject")
    l1 = index([r for r in rows(files["l1"]) if r["session"]=="01"], "subject", "run")
    phase_done=json.loads(files["phase_audit"].read_text()); prov=json.loads(files["phase_design"].read_text())
    need(phase_done["verified"] is True and phase_done["type"]=="activation" and phase_done["runs"]==len(l1) and
         phase_done["subjects"]==len(ph) and all(r["source_repo_commit"]==phase_done["source_repo_commit"] for r in ph.values()),
         "Incomplete or mismatched RF1 phase-resolved production record")
    recorded=index(prov["contrast_map"],"cope")
    vectors={14:[0,0,-1,1,1,-1]+[0]*8,16:[1,-1,-1,1,0,0]+[0]*8}
    need(all(recorded[n]["vector"]==v and recorded[n]["name"]==CONTRASTS[n][1] and recorded[n]["nonneutral"]
             for n,v in vectors.items()),"Recorded phase activation coefficient vector differs")
    rawiqm, fences=compare_mriqc(files["mriqc"],l1)
    need(set(ph)==set(status) and set(l1)=={k for k,r in task.items() if r["disposition"]=="task_ready"},
         "Activation and Cooper task-ready evidence disagree")
    need(set(rr) <= set(l1) & set(qc), "Retained run absent from L1 or post-smoothing QC")
    need({s for s, _ in rr} <= set(status) and all("sub-"+s in demo for s,_ in task), "Subject absent from roster")
    reasons = defaultdict(list)
    for r in rf("decisions"):
        if r["applies_to"] == "imaging_all" and r["disposition"] == "exclude":
            need(r["scope"]=="run" and r["evidence_status"]=="current" and r["run"] in ("1","2"), "Unsupported exclusion")
            reasons[r["subject"], r["run"]].append(r["criterion"])
    need(not (set(rr) & reasons.keys()), "Excluded run in retained manifest")
    cross=index(rows(files["cross"]), "authoritative_cope")
    for n, (_,label) in CONTRASTS.items():
        need(cross[str(n)]["contrast_name"] == label, "Changed phase contrast identity")
    vs = index([r for r in rf("candidates") if r["type"]=="ppi_seed-vs" and r["cope"] in ("14","16")], "subject","cope")
    audits = index([r for r in rf("vscheck") if r["type"]=="ppi_seed-vs"], "subject")
    has = {s for s,_ in rr}
    need(set(vs)=={(s,str(n)) for s in has for n in CONTRASTS} and set(audits)==has, "Incomplete VS evidence")
    people, runs, images, ppi, memberships = [], [], [], [], []
    checked = set()
    for pid in sorted(demo):
        sub=pid[4:]; rt=ratings[pid]; good=rating_check(rt); eligible={r for r in ("1","2") if (sub,r) in rr}
        pre={r for r in ("1","2") if (sub,r) in l1}; st=status.get(sub)
        if st:
            need(not st["pending_reviews"] and runset(st["frozen_runs"])==pre==runset(ph[sub]["runs"]) and
                 runset(st["retained_runs"])==eligible and (st["ratings_eligible"]=="true")==good and
                 Path(ph[sub]["output"])==phase_container(sub,pre), "Conflicting participant evidence")
        elif pre or eligible:
            raise ValueError("Missing frozen subject")
        key=dict(participant_id=pid,session_id="ses-01")
        for r in ("1","2"):
            k=(sub,r); t=task.get(k,{}); why=list(reasons[k])
            if t.get("disposition")=="task_excluded":
                why.extend(t["task_exclusion_reasons"].split(";"))
            if t.get("disposition")=="review_hold":
                why.extend(t["review_hold_reasons"].split(";"))
                flag="review_hold"
            else:
                flag="retained" if r in eligible else ("excluded" if any(why) else "not_in_task_inventory")
            need(r not in pre-eligible or any(why), "Dropped task-ready run has no exclusion reason")
            runs.append(dict(**key,run=r,disposition=flag,**rawiqm.get(k,{}),reason=";".join(sorted(set(filter(None,why)))) or
                             ("no_task_ready_input_recorded" if flag=="not_in_task_inventory" else NA)))
        run_list=",".join(sorted(eligible)); pair=len(eligible)==2
        strat="fixed_effects" if pair else ("l1_passthrough" if eligible else "none")
        if st:
            need((st["strategy"] or "none")==strat, "Retained strategy disagrees")
        p=dict(**key,age=demo[pid]["age"],sex=demo[pid]["sex"],**{k:rt[k] for k in
               CELLS+["X_FS","X_FC","ratings_status","ratings_qc_pass","ratings_qc_reason"]},
               retained_runs=run_list or NA,n_runs=len(eligible),subject_strategy=strat,
               disposition=st["change"] if st else "not_in_task_ready_roster")
        if p["age"] not in (NA,""):
            need(finite(p["age"])>0,"Invalid baseline age")
        for k in EXTRA:
            p[k]=extra.get(pid,{}).get(k,NA)
        if any(p[k]!=NA for k in ("V_FS","V_FC","K_FS","K_FC")):
            need(bool(eligible) and runset(extra[pid]["neural_runs"])==eligible,"ROI does not use Cooper's retained runs")
        p["C"]=finite(p["IOS_friend"])-finite(p["IOS_stranger"]) if NA not in (p["IOS_friend"],p["IOS_stranger"]) else NA
        for k,output in (("mean_fd_mm","retained_mean_fd_mm"),("median_tsnr","retained_mean_median_tsnr"),
                         ("coverage_pct","retained_mean_coverage_pct")):
            p[output] = mean(finite(qc[sub,r][k]) for r in eligible) if eligible else NA
        people.append(p)
        if eligible:
            if args.check_images:
                check_phase_parents(phase_container(sub,eligible),[phase_container(sub,{r}) for r in sorted(eligible)],
                                    {n:(CONTRASTS[n][1],v) for n,v in vectors.items()})
            au=audits[sub]
            need(au["status"]=="verified" and runset(au["runs"])==eligible and au["strategy"]==strat,
                 "VS audit does not verify retained inputs")
            vpath=Path(au["path"])
            vsdir=Path("/ZPOOL/data/projects/sharedreward-aging/derivatives/fsl/rf1")/pid/"ses-01"
            vsname=("L2_task-sharedreward_model-fulltrial_type-ppi_seed-vs_sm-6.gfeat" if pair else
                    f"L1_task-sharedreward_model-fulltrial_type-ppi_seed-vs_run-{next(iter(eligible))}_sm-6.feat")
            need(vpath == vsdir/vsname, "Wrong VS dataset, seed or parent")
            for n,(short,label) in CONTRASTS.items():
                base=dict(**key,contrast=short,cope=n,contrast_name=label,runs=run_list,strategy=strat)
                v=vs[sub,str(n)]
                loc=locations(vpath,n,pair)
                need(v["contrast"]==label and runset(v["runs"])==eligible and v["strategy"]==strat and
                     all(v[k]==val for k,val in loc.items()) and v["input_status"] in ("frozen_valid","l1_passthrough_verified"),
                     "Wrong full-trial VS contrast/paths")
                for family, locs, dest in [("phase_resolved_activation",locations(phase_container(sub,eligible),n,pair),images),
                                            ("fulltrial_vs_ppi",loc,ppi)]:
                    if args.check_images:
                        check_image_set(locs, ROOT/"resources/rf1_MNI152NLin6Asym_reference_grid.nii.gz", checked)
                    dest.append(dict(**base,family=family,**locs,live_check="passed" if args.check_images else "not_run"))
        for label in ("FS","FC"):
            for name,fields,imaging,use_ratings in [
                ("H1_experience",["X_"+label],False,True),("H1_vulnerability",["X_"+label,"FEVS"],False,True),
                ("H2_activation_maps",[],True,False),("H2_VS_ROI",["V_"+label],True,False),
                ("H3_VS_DMN_ROI",["K_"+label],True,False),
                ("H4_nested_common",["FEVS","X_"+label,"V_"+label,"K_"+label],True,True)]:
                why=[]
                if imaging and not eligible: why.append("no_retained_imaging_run")
                if imaging and not args.imaging_policy_note: why.append("paper_imaging_policy_not_frozen")
                if use_ratings and not good: why.append("ratings_qc_not_passed")
                why += ["missing_"+f for f in ["age","E","C"]+fields if p[f] in (NA,"")]
                if name=="H2_activation_maps" and not args.check_images: why.append("live_maps_not_checked")
                memberships.append(dict(**key,model=name,contrast=label,eligible="false" if why else "true",
                                        reason=";".join(why) or NA))
    tsv(out/"participants.tsv",people[0].keys(),people)
    tsv(out/"run_exclusions.tsv","participant_id session_id run disposition reason mriqc_fd_mean mriqc_tsnr mriqc_high_fd mriqc_low_tsnr".split(),runs)
    tsv(out/"model_membership.tsv",memberships[0].keys(),memberships)
    imcols="participant_id session_id family contrast cope contrast_name runs strategy cope_path varcope_path mask_path live_check".split()
    tsv(out/"activation_inputs.tsv",imcols,images)
    tsv(out/"fulltrial_vs_ppi_inputs.tsv",imcols,ppi)
    if args.historical_ios:
        tsv(out/"historical_ios_reconciliation_only.tsv",["participant_id","IOS_friend_legacy","IOS_stranger_legacy"],
            [dict(participant_id=p,IOS_friend_legacy=v[0],IOS_stranger_legacy=v[1]) for p,v in sorted(legacy.items())])
    tsv(out/"approved_measures_template.tsv",["participant_id","session_id","neural_runs",*EXTRA],[])
    found = connectivity_inventory(args.connectivity_root or [])
    tsv(out/"connectivity_inventory.tsv","root path family session participant_id run level detected_by evidence design contrast14_files contrast16_files".split(),found)
    summary=dict(roster=len(people),complete_ratings=sum(p["ratings_status"]=="complete" for p in people),
                 ratings_qc=sum(p["ratings_qc_pass"]=="true" for p in people),retained_runs=len(rr),retained_people=len(has),
                 both=sum(p["ratings_qc_pass"]=="true" and p["n_runs"]>0 for p in people),
                 two_to_one=sum(st["change"]=="runs_removed" for st in status.values()),phase_activation_images=len(images),
                 separate_fulltrial_vs_images=len(ppi),live_image_checks=bool(args.check_images),
                 historical_ios_pairs=len(legacy),approved_fields=sorted(methods),
                 mriqc_sensitivity=dict(**fences,reference_flagged=sum(
                     any(v[f]=="true" for f in ("mriqc_high_fd","mriqc_low_tsnr")) for v in rawiqm.values()),retained_flagged=sum(
                     any(rawiqm[k][f]=="true" for f in ("mriqc_high_fd","mriqc_low_tsnr")) for k in rr)),
                 paper_imaging_policy_documented=bool(args.imaging_policy_note),
                 model_eligible={r["model"]+"_"+r["contrast"]:sum(x["eligible"]=="true" for x in memberships
                         if x["model"]==r["model"] and x["contrast"]==r["contrast"]) for r in memberships[:12]},
                 connectivity_inventory_counts={k:sum(z["family"]==k for z in found) for k in sorted({z["family"] for z in found})},
                 connectivity_retained_ids_with_explicit_baseline={k:len({z.get("participant_id") for z in found
                     if z["family"]==k and z.get("session")=="ses-01" and z.get("participant_id","")[4:] in has})
                     for k in sorted({z["family"] for z in found})})
    (out/"summary.json").write_text(json.dumps(summary,indent=2)+"\n")
    (out/"provenance.json").write_text(json.dumps(dict(source_files={k:{"path":str(v.resolve()),"sha256":sha(v)}
        for k,v in files.items()}, code_sha256={f:sha(ROOT/"code"/f) for f in
        ("wave1_handoff.py","wave1_image_inventory.py","wave1_group_models.R","wave1_extract_vs.py","run_wave1_handoff_linux2.sh")}, approved_methods=methods,
        roots_scanned=[str(p) for p in args.connectivity_root or []]),indent=2)+"\n")
    return summary


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--upstream-root",type=Path,default=ROOT.parent/"rf1-sra-linux2")
    cli.add_argument("--cooper-root",type=Path,default=ROOT.parent/"sharedreward-aging")
    cli.add_argument("--output",type=Path,required=True,help="New private directory; refuses overwrite")
    cli.add_argument("--approved-measures",type=Path)
    cli.add_argument("--methods-json",type=Path)
    cli.add_argument("--roi-measures",type=Path,help="Optional matched ROI estimates, separate from the survey export")
    cli.add_argument("--roi-methods-json",type=Path)
    cli.add_argument("--imaging-policy-note",type=Path,help="Dated team decision to use this exact Cooper roster for the paper after MRIQC comparison")
    cli.add_argument("--historical-ios",type=Path,help="Optional 2024 comparison only; never fills model covariates")
    cli.add_argument("--check-images",action="store_true",help="Read retained activation and full-trial VS NIfTIs on Linux2")
    cli.add_argument("--connectivity-root",type=Path,action="append",help="Inventory a specific derivative tree; repeat as needed")
    args=cli.parse_args(); dest=private_target(args.output)
    need(not dest.exists(),"Output already exists; choose a new snapshot directory")
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent,prefix=".wave1-") as tmp:
        out=Path(tmp)/"release";out.mkdir(mode=0o700)
        summary=build(args,out)
        need(not dest.exists(),"Output appeared during build")
        out.rename(dest)
    print(json.dumps(summary,indent=2))
    print("CHECK PASSED: RF1 membership and retained inputs reconciled. Live image checks:",
          "passed" if args.check_images else "not run (records only)")


if __name__=="__main__":
    try:
        main()
    except (ValueError,KeyError,OSError) as e:
        raise SystemExit(f"ERROR: {e}") from e
