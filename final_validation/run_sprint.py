"""Windows sprint verification, using only the installed Python and Node environments.

Run from the repository root with system Python (psutil and Playwright).
All subprocesses and their artifacts are isolated from the working tree.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / "backend/.venv/Scripts/python.exe"
API = "http://127.0.0.1:18161"
SITE = "http://127.0.0.1:5173"
REFERENCE = "0059f44878425596be257cb94fe6202de231933f"


def hashes(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def stage(work):
    for name in ("backend", "frontend", "demo_contracts"):
        def ignore(folder, names):
            skipped = {".venv", ".vite", "__pycache__", ".pytest_cache", "screenshots"}
            if Path(folder) == ROOT / "frontend":
                skipped.add("dist")
            return skipped.union(n for n in names if n.startswith(".env"))
        shutil.copytree(ROOT / name, work / name, ignore=ignore)
    (work / "final_validation").mkdir()
    for script in ("run_demo_browser_audit.cjs", "run_demo_api_audit.py"):
        shutil.copy2(ROOT / "final_validation" / script, work / "final_validation" / script)
    original = work / "original"
    shutil.copytree(work / "backend", original, ignore=shutil.ignore_patterns("app"))
    for path in subprocess.check_output(
            ["git", "ls-tree", "-r", "--name-only", REFERENCE, "backend/app"], cwd=ROOT
    ).decode().splitlines():
        target = original / Path(path).relative_to("backend")
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(subprocess.check_output(["git", "show", f"{REFERENCE}:{path}"], cwd=ROOT))


def environment():
    env = {k:v for k,v in os.environ.items() if not k.startswith(
        ("GOOGLE", "GEMINI", "DOCKET", "LLM_", "VITE_", "PYTHONPATH"))}
    env.update(PYTHONHASHSEED="0", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", PYTHONPATH=".",
               DOCKET_EMBEDDING_BACKEND="off", HF_HUB_OFFLINE="1",
               OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1",
               DOCKET_AUDIT_URL=API, VITE_API_BASE_URL=API, DOCKET_AUDIT_FRONTEND=SITE,
               DOCKET_CHROME=os.getenv("DOCKET_CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
               DOCKET_PLAYWRIGHT=str(Path(playwright.__file__).parent / "driver/package"),
               SPRINT_PSUTIL_DIR=str(Path(psutil.__file__).parent.parent))
    return env


@contextmanager
def server(args, cwd, env, url, log):
    with log.open("wb") as out:
        p = subprocess.Popen(args, cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT)
        try:
            for _ in range(80):
                if p.poll() is not None:
                    raise RuntimeError(f"Server stopped. See {log}")
                try:
                    with urllib.request.urlopen(url, timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(.2)
            else:
                raise RuntimeError(f"Local server unavailable. See {log}")
            yield
        finally:
            if p.poll() is None:
                for child in psutil.Process(p.pid).children(recursive=True):
                    child.terminate()
                p.terminate()
                p.wait()


def serve_backend():
    import uvicorn

    def deny(event, args):
        if event == "socket.connect":
            if isinstance(args[1], tuple) and args[1][0] in {"127.0.0.1", "::1"}:
                return
            print("BLOCKED OUTBOUND CONNECTION", flush=True)
            raise PermissionError("Offline validation")

    sys.addaudithook(deny)
    uvicorn.run("app.main:app", host="127.0.0.1", port=18161, workers=1)


def verify(work, suites):
    backend, original, ui = work / "backend", work / "original", work / "frontend"
    out = work / "results"
    out.mkdir()
    env = environment()
    runs = {}

    def run(name, cmd, cwd, **extra):
        start = time.perf_counter()
        with (work / (name + ".log")).open("wb") as log:
            rc = subprocess.run(cmd, cwd=cwd, env={**env, **extra}, stdout=log,
                                stderr=subprocess.STDOUT).returncode
        runs[name] = dict(exit=rc, seconds=round(time.perf_counter() - start, 3),
                          free_ram=psutil.virtual_memory().available, free_disk=shutil.disk_usage(ROOT).free)
        (out / "runs.json").write_text(json.dumps(runs, indent=2))
        print(name, runs[name], flush=True)

    def benchmark(name, folder):
        run(name, [PYTHON, backend / "eval/sprint_benchmark.py", out / f"{name}.json"], folder)

    if "baseline" in suites:
        benchmark("baseline", original)
    if "reference-api" in suites:
        with server([PYTHON, "-m", "uvicorn", "app.main:app", "--port", "18161"],
                    original, env, API + "/api/health", work / "reference.log"):
            run("reference_api", [PYTHON, "final_validation/run_demo_api_audit.py"], work,
                DOCKET_API_RESULTS=str(out / "reference_api.json"))
    if "tests" in suites:
        for name, cwd in [("old_pairs", original), ("new_pairs", backend)]:
            run(name, [PYTHON, backend / "eval/sprint_differential.py", out / f"{name}.json"], cwd)
        if runs["old_pairs"]["exit"] or runs["new_pairs"]["exit"]:
            raise RuntimeError("See old_pairs.log and new_pairs.log")
        if (out / "old_pairs.json").read_bytes() != (out / "new_pairs.json").read_bytes():
            raise AssertionError("Differential failure")
        run("pytest", [PYTHON, "-m", "pytest", "tests", "-v", "--durations=8"], backend)
        run("vitest", ["node", "node_modules/vitest/vitest.mjs", "run"], ui)
        run("evaluation", [PYTHON, "-m", "eval.run_eval", "--split", "test", "--out-dir", "measured"], backend)
        run("ablation", [PYTHON, "-m", "eval.ablation_vector_vs_hybrid", "--out-dir", "measured"], backend)
    if "after" in suites:
        benchmark("after", backend)
    if "live" in suites:
        run("build", ["node", "node_modules/vite/bin/vite.js", "build"], ui)
        local = dict(env, DOCKET_PROFILE="1", GEMINI_API_KEY="sprint-synthetic-local-only",
                     DOCKET_EMBEDDING_BACKEND="gemini")
        # Use the venv for the server. The system-only tooling stays in the parent process.
        entry = [PYTHON, Path(__file__).resolve(), "--serve"]
        api_log = work / "server.log"
        with server(entry, backend, local, API + "/api/health", api_log):
            for i in range(1, 4):
                run(f"api{i}", [PYTHON, "final_validation/run_demo_api_audit.py"], work,
                    DOCKET_API_RESULTS=str(out / f"api{i}.json"))
            with server([PYTHON, "-m", "http.server", "5173", "--bind", "127.0.0.1"],
                        ui / "dist", env, SITE, work / "static.log"):
                run("chrome", ["node", "final_validation/run_demo_browser_audit.cjs"], work,
                    DOCKET_UI_RESULTS=str(out / "chrome.json"))
        attempts = api_log.read_text(errors="replace").count("BLOCKED OUTBOUND CONNECTION")
        (out / "outbound.json").write_text(json.dumps({"blocked_connections": attempts}))
        if attempts:
            raise AssertionError("Unexpected outbound attempts")
    return any(row["exit"] for name, row in runs.items() if name != "reference_api")


if __name__ == "__main__":
    if sys.argv[1:] == ["--serve"]:
        serve_backend()
        raise SystemExit()
    import playwright
    import psutil

    cli = argparse.ArgumentParser()
    cli.add_argument("suites", nargs="+", choices=["baseline", "reference-api", "tests", "after", "live"])
    options = cli.parse_args()
    work = Path(tempfile.mkdtemp(prefix="docket-sprint1-")).resolve()
    print(work, flush=True)
    before = hashes(ROOT / "backend/data")
    stage(work)
    try:
        failed = verify(work, options.suites)
    finally:
        unchanged = before == hashes(ROOT / "backend/data") == hashes(work / "backend/data")
        (work / "results/integrity.json").write_text(json.dumps({"files":len(before),"unchanged":unchanged}))
        if not unchanged:
            raise AssertionError("Unexpected legal data changes")
    raise SystemExit(int(failed))
