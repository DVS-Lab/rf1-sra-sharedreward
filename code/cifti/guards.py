"""I/O and run guards shared by the two opt-in pilots. Python >=3.10."""

import csv
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import shutil
import subprocess
import sys
import time

RF = Path(__file__).resolve().parents[2]
BASE = Path("/ZPOOL/data/projects")
UP = BASE / "rf1-sra-linux2"


def check(condition, why):
    if not condition:
        raise ValueError(why)


def digest(p):
    with Path(p).open("rb") as src:
        h = hashlib.sha256()
        for b in iter(lambda: src.read(1024 * 1024), b""):
            h.update(b)
        return h.hexdigest()


def computation_digest(path):
    """Retain restart keys only for the exact audited permission-only edits."""
    path = Path(path).resolve()
    actual = digest(path)
    key = str(path.relative_to(RF.parent))
    pairs = json.loads((RF / "code/cifti/permission-compat.json").read_text())
    pair = pairs.get(key)
    if pair and actual == pair["after"]:
        return pair["before"]
    return actual


def signature(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def write(p, data):
    with p.open("x") as f:
        json.dump(data, f, default=str, allow_nan=False, sort_keys=True, indent=2)
        f.write("\n")


def rows(p):
    with p.open(newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def table(p, data):
    check(data, f"empty table {p}")
    with p.open("x", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(data[0]), delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(data)


def git(repo, *args):
    return subprocess.check_output(
        ["git", "--no-optional-locks", "-C", str(repo), *args], text=True
    ).strip()


def project(root, name):
    check(
        root.name == name
        and root == root.resolve()
        and git(root, "rev-parse", "--show-toplevel") == str(root),
        "unexpected project path",
    )
    origin = git(root, "remote", "get-url", "origin")
    check(
        origin.removesuffix(".git")
        in (f"https://github.com/DVS-Lab/{name}", f"git@github.com:DVS-Lab/{name}"),
        "unexpected origin",
    )
    cfg = root / "code/project_config.sh"
    check(str(UP) in cfg.read_text() and "PROJECT_ROOT=" in cfg.read_text(), "inspect project_config.sh")
    check(git(root, "check-ignore", "derivatives/cifti-pilot/v1/a.tsv"), "pilot is not ignored")
    return dict(
        root=root,
        sha=git(root, "rev-parse", "HEAD"),
        branch=git(root, "branch", "--show-current"),
        changes=git(root, "status", "--short"),
        origin=origin,
        config_sha=digest(cfg),
        source_sha256={p.name: digest(p) for p in sorted((root / "code/cifti").glob("*.py"))},
        code={p.name: computation_digest(p) for p in sorted((root / "code/cifti").glob("*.py"))},
    )


def location(root, cfg):
    v = cfg["version"]
    check(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]{0,50}", v), "unsafe version")
    check(cfg["production"] is False and cfg["final_target_mm"] is None, "production disabled")
    check(1 <= cfg["threads"] <= 4 and 1 <= cfg["max_iterations"] <= 10, "pilot limits")
    check(0 < cfg["tolerance_mm"] <= 1 and 0 < cfg["diagnostic_target_mm"] <= 6, "pilot bounds")
    p = root / "derivatives/cifti-pilot" / v
    check(
        p == p.resolve() and not any(x.is_symlink() for x in (p, p.parent, p.parent.parent)),
        "redirected output",
    )
    return p


def fresh_parent(path):
    check(path.resolve() == path and not path.is_symlink(), f"unsafe path {path}")
    path.mkdir(parents=True, exist_ok=True)
    check(path.resolve() == path, "redirected parent")


def lock(base):
    import contextlib

    @contextlib.contextmanager
    def held():
        fresh_parent(base)
        with os.fdopen(
            os.open(base / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o666), "r+"
        ) as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield

    return held()


def artifacts(d):
    out = {}
    for p in sorted(d.rglob("*")):
        check(not p.is_symlink(), f"unexpected link {p}")
        if p.is_file() and p != d / "complete.json":
            out[str(p.relative_to(d))] = digest(p)
    return out


def verified(d, key=None):
    check(d.resolve() == d and not (d / "complete.json").is_symlink(), "unsafe completion path")
    record = json.loads((d / "complete.json").read_text())
    check(record["status"] == "passed" and (key is None or record["input"] == key), f"stale {d}")
    check(record["outputs"] and artifacts(d) == record["outputs"], f"changed or missing outputs: {d}")
    return record


def transaction(d, key, fun, resume=False):
    """Run under a project lock. Never replace prior work, including failures."""
    check(d == d.resolve() and not d.is_symlink(), "redirected stage")
    if d.exists():
        check(resume, f"existing stage {d}; use --resume to verify")
        verified(d, key)
        print("verified, skipped:", d)
        return
    fresh_parent(d.parent)
    tmp = d.with_name("." + d.name + "-" + str(time.time_ns()))
    tmp.mkdir()
    start = time.monotonic()
    try:
        fun(tmp)
        products = artifacts(tmp)
        check(products, "no evidence")
        write(
            tmp / "complete.json",
            dict(
                status="passed",
                input=key,
                outputs=products,
                seconds=time.monotonic() - start,
                peak_rss_native=resource.getrusage(0).ru_maxrss,
                child_maxrss_native=resource.getrusage(-1).ru_maxrss,
                platform=sys.platform,
            ),
        )
        check(not d.exists() and not d.is_symlink(), "destination collision")
        tmp.rename(d)
        print("passed:", d)
    except Exception as e:
        print("incomplete; preserved attempt:", tmp, str(e), file=sys.stderr)
        raise


def probe(args, cwd, timeout=15):
    try:
        env = scratch(cwd)
        r = subprocess.run(
            args,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            text=True,
            errors="replace",
            env=env,
        )
        return dict(exit=r.returncode, text=r.stdout[:60000])
    except (OSError, subprocess.TimeoutExpired) as e:
        return dict(exit=None, text=str(e))


def environment(d):
    tools = [
        "wb_command -version",
        "wb_command -cifti-smoothing",
        "wb_command -cifti-estimate-fwhm",
        "wb_command -cifti-separate",
        "wb_command -volume-to-surface-mapping",
        "film_gls --help",
        "feat_model",
        "palm -help",
        "octave --version",
        "matlab -help",
        "apptainer --version",
        "apptainer run --help",
        "free -m",
        "quota -s",
        "df -h .",
    ]
    import nibabel, numpy

    return dict(
        python=sys.version,
        executable=sys.executable,
        nibabel=nibabel.__version__,
        numpy=numpy.__version__,
        commands={c: probe(c.split(), d) for c in tools},
        fsl=os.environ.get("FSLDIR"),
        threads=os.environ.get("OMP_NUM_THREADS"),
        load=os.getloadavg(),
        jobs=probe(["ps", "-u", str(os.getuid()), "-o", "pid,etime,pcpu,rss,comm"], d),
    )


def scratch(d):
    env = os.environ.copy()
    for var in ["TMPDIR", "XDG_CACHE_HOME", "MPLCONFIGDIR", "APPTAINER_CACHEDIR", "APPTAINER_TMPDIR"]:
        p = d / ("local-" + var)
        fresh_parent(p)
        env[var] = str(p)
    return env


def run(args, d):
    with (d / "commands.log").open("a") as log:
        print(json.dumps(list(map(str, args))), file=log, flush=True)
        subprocess.run(args, cwd=d, stdout=log, stderr=subprocess.STDOUT, check=True, env=scratch(d))
