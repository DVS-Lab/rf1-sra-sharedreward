"""Read-only Linux2 verification and discovery; never relabel an old model as current."""
import os
import re
from pathlib import Path


def check_phase_parents(model, parents, vectors):
    """Recheck the live L2 parent identity and retained L1 design.con rows (including nuisance zeros)."""
    import numpy as np
    from phase_resolved_activation import settings, matrix
    if len(parents)==2:
        fsf=settings(model/"design.fsf")
        if (fsf.get("fmri(mixed_yn)")!="3" or fsf.get("fmri(npts)")!="2" or
                [Path(fsf.get(f"feat_files({i})","")).resolve() for i in (1,2)]!=[p.resolve() for p in parents] or
                any(fsf.get(f"fmri(copeinput.{n})")!="1" for n in vectors)):
            raise ValueError(f"Live fixed-effects activation parents/settings disagree: {model}")
    for parent in parents:
        design=parent/"design.con"; c=matrix(design)
        names=dict(re.findall(r"^/ContrastName(\d+)\s+(.+)$",design.read_text(),re.M))
        for n,(label,v) in vectors.items():
            if (c.shape[0]!=34 or c.shape[1]<len(v) or names.get(str(n),"").strip().strip('"')!=label or
                    not np.allclose(c[n-1],np.pad(v,(0,c.shape[1]-len(v))),atol=1e-6,rtol=0)):
                raise ValueError(f"Live activation contrast {n} differs: {parent}")


def check_image_set(locs, reference, cache):
    import nibabel as nib
    import numpy as np

    ref = nib.load(str(reference))
    def values(p):
        im = nib.load(str(p))
        if im.shape != ref.shape[:3] or not np.allclose(im.affine, ref.affine, rtol=0, atol=1e-4):
            raise ValueError(f"Image off reference grid: {p}")
        data = im.get_fdata(dtype=np.float32)
        if not np.isfinite(data).all():
            raise ValueError(f"Nonfinite image: {p}")
        return data
    key = tuple(locs[k] for k in ("cope_path","varcope_path","mask_path"))
    if key in cache:
        return
    mask = values(key[2]) > 0
    if not mask.any():
        raise ValueError(f"Empty mask: {key[2]}")
    values(key[0])
    var = values(key[1])[mask]
    if np.any(var < 0) or not np.any(var > 0):
        raise ValueError(f"Invalid in-mask variance: {key[1]}")
    cache.add(key)


def connectivity_inventory(roots):
    """List participant model directories; never follow symlinks or descend into FEAT results."""
    results, seen = [], set()
    def fail(err):
        raise err
    for root in roots:
        root = root.resolve()
        if not root.is_dir():
            raise ValueError(f"Inventory root unavailable: {root}")
        if root.parent == root or len(root.parts) < 3:
            raise ValueError("Pass specific derivative directories, not a system root")
        found = 0
        for directory, dirs, _ in os.walk(root, onerror=fail):
            for name in sorted(dirs.copy()):
                folder = Path(directory)/name; low = name.lower()
                if not low.endswith((".feat",".gfeat")):
                    continue
                dirs.remove(name)
                if "l3" in low or low.startswith("cope"):
                    continue
                text=str(folder)
                sid=re.search(r"(?:^|[/_])sub-(\d+)(?=[/_.]|$)",text,re.I)
                # RF1 IDs are five digits. Do not silently attribute other studies or unlinked models.
                if sid and len(sid[1])!=5: continue
                if not sid and not re.search(r"(?:^|_)l[12](?:_|$)",low): continue
                if folder in seen: continue
                signature=low; detected="directory_name"
                if "ppi" not in signature:
                    design=folder/"design.fsf"
                    if not design.is_file(): continue
                    fsf=design.read_text(errors="replace").lower()
                    titles=re.findall(r"^set fmri\(evtitle\d+\)\s+(.+)$",fsf,re.M)
                    parents=re.findall(r"^set feat_files\(\d+\)\s+(.+)$",fsf,re.M)
                    # Bare FEAT names occur in older trees. Use model EVs or L2 parent model names only,
                    # not arbitrary explanatory comments or the location of the parent project directory.
                    signature=" ".join(titles+[Path(p.strip('"')).name for p in parents])
                    if any("dmn" in t for t in titles) and re.search(r"^set fmri\(shape\d+\)\s+4\s*$",fsf,re.M):
                        signature+=" nppi-dmn"
                    if "ppi" not in signature: continue
                    detected="design_signature"
                seen.add(folder);found+=1
                ses=re.search(r"(?:^|[/_])ses-(\d+)(?=[/_.]|$)",text,re.I)
                run=re.search(r"(?:^|[/_])run-(\d+)(?=[/_.]|$)",text,re.I)
                if "nppi" in signature and "dmn" in signature: family="dmn_nppi_candidate"
                elif "nppi" in signature: family="network_unspecified_candidate"
                elif "fulltrial" in signature and "seed-vs" in signature: family="fulltrial_vs_ppi"
                elif "seed-vs" in signature: family="vs_ppi_candidate"
                else: family="other_ppi_candidate"
                paired=low.endswith(".gfeat")
                def present(i):
                    stats=(folder/f"cope{i}.feat" if paired else folder)/"stats"
                    return str(all((stats/f"{k}{1 if paired else i}.nii.gz").is_file()
                                   for k in ("cope","varcope"))).lower()
                results.append(dict(root=str(root),path=text,family=family,participant_id="sub-"+sid[1] if sid else "unknown",
                                    session="ses-"+ses[1] if ses else "unknown",run=run[1] if run else "unknown",
                                    level="gfeat" if paired else "feat",detected_by=detected,evidence="discovered_not_approved",
                                    design=str((folder/"design.fsf").is_file()).lower(),
                                    contrast14_files=present(14),contrast16_files=present(16)))
        if not found:
            results.append(dict(root=str(root),path="n/a",family="no_new_matching_dirs",evidence="bounded_search_only"))
    return sorted(results,key=lambda r:(r["root"],r["path"]))
