"""Render and verify the historical Smith DMN nPPI against the current phase EVs."""
import re
from pathlib import Path

import nibabel as nib
import numpy as np

import l1_timing

import phase_resolved_activation as act
from phase_resolved_activation import ROOT, require

L1 = ROOT / "templates/L1_task-sharedreward_model-1_type-nppi.fsf"
L2 = ROOT / "templates/L2_task-sharedreward_model-1_type-nppi-dmn.fsf"
NETWORKS = (3, 7, 0, 1, 2, 4, 5, 6, 8, 9)  # zero-based Smith RSN10
TASKS = len(act.TITLES)
FIRST_NET = TASKS + 1
FIRST_PPI = FIRST_NET + len(NETWORKS)
N_ORIG = TASKS * 2 + len(NETWORKS)
N_REAL = TASKS + 2 * (len(NETWORKS) + TASKS)


def weights(number, task, mode, legacy=False):
    """Expand task-space weights on interaction columns only; skip derivatives."""
    n = TASKS
    if legacy:
        # The single historical miss and both modern misses have zero weight.
        task = np.delete(task, 10)
        n -= 1
    stride = 2 if mode == "real" else 1
    result = np.zeros(n + (len(NETWORKS) + n) * stride)
    if number == 35:
        result[n] = 1
    else:
        result[n + len(NETWORKS) * stride::stride] = task
    return result


def contract():
    _, contrasts = act.contract()
    contrasts.append((35, "mainnet", np.zeros(TASKS)))
    old = act.settings(L1)
    for i, name, vector in contrasts:
        for mode in ("orig", "real"):
            expected = weights(i, vector, mode, legacy=True)
            actual = [float(old[f"fmri(con_{mode}{i}.{k})"]) for k in range(1, len(expected)+1)]
            require(old[f"fmri(conname_{mode}.{i})"] == name and np.allclose(actual, expected, atol=1e-7),
                    f"Legacy {mode} COPE{i} disagrees with phase-resolved crosswalk")
    return contrasts


def acquisition_tr(p, bold):
    act.check_acquisition(p, bold)
    tr = float(bold.header.get_zooms()[3])
    l1_timing.check_fsf(p["feat"] / "design.fsf", bold.shape[3], tr)
    return tr


def render_l1(p, series, output, contrasts, bold):
    """Use the historical header, network EVs, interaction options and contrast masks."""
    text = L1.read_text()
    old = act.settings(L1)
    psych = act.settings(p["feat"] / "design.fsf")  # already verified against BIDS
    header, rest = text.split("set fmri(evtitle1)", 1)
    header = header.replace("set fmri(evs_orig) 36", f"set fmri(evs_orig) {N_ORIG}")
    header = header.replace("set fmri(evs_real) 59", f"set fmri(evs_real) {N_REAL}")
    for key, value in {"TR_INFO": acquisition_tr(p, bold), "NVOLUMES": bold.shape[3],
                       "TOTAL_VOXELS": int(np.prod(bold.shape)), "OUTPUT": output,
                       "CONFOUNDEVS": p["confounds"], "DATA": p["bold"]}.items():
        header = header.replace(key, str(value))
    lines = [header.rstrip()]

    def put(key, value):
        lines.append(f"set fmri({key}) {value}")

    for i in range(1, N_ORIG + 1):
        if i < FIRST_NET:
            source, j = psych, i
            title, custom = act.TITLES[i-1], psych[f"fmri(custom{i})"]
        elif i < FIRST_PPI:
            source, j = old, i-1
            title, custom = old[f"fmri(evtitle{j})"], series[NETWORKS[i-FIRST_NET]]
        else:
            task = i-FIRST_PPI+1
            # The added missed-outcome interaction inherits the old miss options.
            source, j = old, 23 + (task if task <= 10 else task-1)
            title, custom = act.TITLES[task-1].replace("_", "") + "_DMN", None
        put(f"evtitle{i}", f'"{title}"')
        for field in ("shape", "convolve", "convolve_phase", "tempfilt_yn", "deriv_yn"):
            put(f"{field}{i}", source[f"fmri({field}{j})"])
        if custom is not None:
            put(f"custom{i}", f'"{custom}"')
        else:
            for k in range(1, i):
                put(f"interactions{i}.{k}", int(k in (task, FIRST_NET)))
                put(f"interactionsd{i}.{k}", 2 if k == FIRST_NET else 0)
        for k in range(N_ORIG + 1):
            put(f"ortho{i}.{k}", 0)

    put("con_mode_old", "orig")
    put("con_mode", "orig")
    for mode in ("real", "orig"):
        for i, name, vector in contrasts:
            put(f"conpic_{mode}.{i}", 1)
            put(f"conname_{mode}.{i}", f'"{name}"')
            for k, value in enumerate(weights(i, vector, mode), 1):
                put(f"con_{mode}{i}.{k}", f"{value:.12g}")
    footer = "set fmri(conmask_zerothresh_yn)" + rest.split("set fmri(conmask_zerothresh_yn)", 1)[1]
    return "\n".join(lines + [footer])


def render_l2(parents, output):
    text = L2.read_text().replace("OUTPUT", str(output))
    for i, feat in enumerate(parents, 1):
        text = text.replace(f"INPUT{i}", str(feat))
    return text


def check_l2_settings(path, parents):
    s = act.settings(path)
    for key, value in {"level": 2, "analysis": 2, "mixed_yn": 3, "npts": 2, "ncopeinputs": 35,
                       "featwatcher_yn": 0, "robust_yn": 0, "smooth": 0}.items():
        require(float(s[f"fmri({key})"]) == value, f"Wrong L2 {key}")
    require([Path(s[f"feat_files({i})"]) for i in (1, 2)] == parents, "Wrong nPPI parents/order")
    require(all(s[f"fmri(copeinput.{i})"] == "1" for i in range(1, 36)), "Missing nPPI COPE")


def check_products(x, s):
    """Check the actual time courses. Centering changes products by lower-order terms."""
    for i in range(len(NETWORKS)):
        ts = np.loadtxt(s[f"fmri(custom{FIRST_NET+i})"])
        centered = ts - ts.mean()
        error = np.linalg.norm(x[:, TASKS+2*i] - centered)
        require(error <= 1e-5 * np.linalg.norm(centered), f"Wrong network column EV{FIRST_NET+i}")
    dmn = x[:, TASKS]
    for j in range(TASKS):
        psych = x[:, j]
        interaction = x[:, TASKS+2*len(NETWORKS)+2*j]
        if s[f"fmri(shape{j+1})"] == "10":
            require(not psych.any() and not interaction.any(), f"Nonempty zero EV{j+1}")
            continue
        # FSL prints demeaned columns to design.mat. Restore equivalence modulo
        # intercept/main effects; do not absorb a changed product or a sign flip.
        main = np.column_stack((np.ones(len(x)), psych, dmn))
        diff = interaction - psych * dmn
        residual = diff - main @ np.linalg.lstsq(main, diff, rcond=None)[0]
        require(np.linalg.norm(residual) < 1e-5 * np.linalg.norm(interaction),
                f"Interaction does not match DMN x {act.TITLES[j]}")


def check_design(root, contrasts, npts, nconfounds):
    """Check feat_model output, not just the source FSF or COPE labels."""
    s = act.settings(root.with_suffix(".fsf"))
    for field, value in {"evs_orig": N_ORIG, "evs_real": N_REAL, "ncon_real": 35, "ncon_orig": 35,
                         "npts": npts, "smooth": 0, "prewhiten_yn": 1, "featwatcher_yn": 0,
                         "temphp_yn": 0, "conmask1_1": 0, "regstandard_yn": 0}.items():
        require(float(s[f"fmri({field})"]) == value, f"Wrong nPPI {field}")
    for i in range(1, N_ORIG + 1):
        require(s[f"fmri(deriv_yn{i})"] == str(int(i >= FIRST_NET)) and
                s[f"fmri(tempfilt_yn{i})"] == "0", f"Changed derivative or filter EV{i}")
        if i >= FIRST_PPI:
            inputs = [k for k in range(1, i) if s[f"fmri(interactions{i}.{k})"] == "1"]
            require(s[f"fmri(shape{i})"] == "4" and inputs == [i-FIRST_PPI+1, FIRST_NET]
                    and s[f"fmri(interactionsd{i}.{FIRST_NET})"] == "2"
                    and s[f"fmri(interactionsd{i}.{inputs[0]})"] == "0", f"Wrong DMN interaction EV{i}")
    x, c = (act.matrix(root.with_suffix(ext)) for ext in (".mat", ".con"))
    require(x.shape == (npts, N_REAL+nconfounds) and c.shape == (35, x.shape[1]),
            f"Unexpected design dimensions {x.shape}, {c.shape} for {nconfounds} confounds")
    require(np.isfinite(x).all() and np.isfinite(c).all(), "Nonfinite design")
    check_products(x, s)
    names = dict(re.findall(r"^/ContrastName(\d+)\s+(.+)$", root.with_suffix(".con").read_text(), re.M))
    projection = np.linalg.pinv(x) @ x
    rank = np.linalg.matrix_rank(x)
    require(rank < npts, "No residual degrees of freedom")
    for number, name, task in contrasts:
        require(names.get(str(number), "").strip().strip('"') == name, f"Wrong COPE{number} name")
        expected = np.pad(weights(number, task, "real"), (0, nconfounds))
        # As in activation, FSL can zero a pure neutral contrast with no trials.
        if (number in (7, 8, 9) and s[f"fmri(shape{number})"] == "10"
                and not x[:, expected != 0].any() and not c[number-1].any()):
            continue
        require(np.allclose(c[number-1], expected, atol=1e-6, rtol=0), f"Wrong COPE{number} weights")
        if not task[6:9].any():
            require(np.max(np.abs(expected - expected @ projection)) < 1e-5,
                    f"Non-estimable nPPI COPE{number}: {name}")
    return dict(npts=npts, columns=x.shape[1], rank=int(rank), residual_df=int(npts-rank))
