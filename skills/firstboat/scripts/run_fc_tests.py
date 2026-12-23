#!/usr/bin/env python3
"""run_fc_tests.py - every test_fc_* of the firstclaude part of firstboat in one run. Exit 0 when all pass.
run_tests.py runs these jobs and the test_fb_* tests in one pool (with run_job of this file), so one command runs all.

  python run_fc_tests.py              all test_fc_*.py beside this file, several at once
  python run_fc_tests.py clean task   only test_fc_clean.py and test_fc_task.py

test_fc_watch.py is the long one, so it is cut by its case_ functions: each case_ runs on its own in a child process
(the module is imported there and the one function called), and what the case leaves behind is removed after it.
A case_ function that main() of that file never calls is an ERROR (the file would silently not test it).

A job that is red in the parallel phase is run once more ALONE, with no other job running. Green the second time: exit 0,
but it is listed as flaky. Red again: exit 1.

FC_TEST_WORKERS=n sets the number of jobs at once (default: by CPUs and free memory). FC_TEST_DIR=folder runs the
test_fc_*.py of that folder instead of the one beside this file (used to try the runner itself).
"""

import ast
import concurrent.futures
import glob
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TEST_DIR = os.path.abspath(os.environ.get("FC_TEST_DIR") or HERE)
CUT_FILE = "test_fc_watch.py"
LIMIT = 900   # seconds for one job; a hung test must not hang the run

# What one case does in its child process: import the test module, call the one function, always clean up, fail on any FAILS.
CASE_CODE = """
import importlib, sys
sys.path.insert(0, sys.argv[1])
mod = importlib.import_module(sys.argv[2])
try:
    getattr(mod, sys.argv[3])()
finally:
    mod.cleanup()
for label in mod.FAILS:
    print("FAILED: " + label)
sys.exit(1 if mod.FAILS else 0)
"""


def free_memory_gb():
    """Available memory in GB, or None when it cannot be found (then nobody is held back)."""
    try:
        if sys.platform.startswith("linux"):
            with open("/proc/meminfo") as fh:
                return int(re.search(r"^MemAvailable:\s+(\d+) kB", fh.read(), re.M).group(1)) / 1048576
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("avail", ctypes.c_ulonglong), ("totalpage", ctypes.c_ulonglong), ("availpage", ctypes.c_ulonglong),
                            ("totalvirt", ctypes.c_ulonglong), ("availvirt", ctypes.c_ulonglong), ("ext", ctypes.c_ulonglong)]
            status = Status()
            status.length = ctypes.sizeof(Status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return status.avail / 2 ** 30
        elif sys.platform == "darwin":
            out = subprocess.run(["vm_stat"], stdout=subprocess.PIPE, encoding="utf-8", timeout=10).stdout
            size = int(re.search(r"page size of (\d+) bytes", out).group(1))
            pages = sum(int(re.search(name + r":\s+(\d+)", out).group(1)) for name in ("Pages free", "Pages inactive"))
            return pages * size / 2 ** 30
    except Exception:
        pass
    return None


def worker_count():
    """Jobs at once: by CPUs, held back when memory is short (a job with git and several processes needs about a GB)."""
    try:
        return max(1, int(os.environ["FC_TEST_WORKERS"]))
    except (KeyError, ValueError):
        pass
    workers = min(os.cpu_count() or 2, 6)
    free = free_memory_gb()
    if free is not None:
        workers = min(workers, max(1, int(free)))   # little free memory: fewer workers (under 2 GB: one)
    return max(1, workers)


def uncalled_cases(path):
    """(all case_ names defined in the file, those main() never calls)."""
    tree = ast.parse(open(path, encoding="utf-8").read())
    defined = [node.name for node in tree.body if isinstance(node, ast.FunctionDef) and node.name.startswith("case_")]
    main = next((node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "main"), None)
    called = {call.func.id for call in ast.walk(main) if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)} if main else set()
    return defined, [name for name in defined if name not in called]


def make_jobs(files):
    """[(label, command)] and the list of errors. The cut file gives one job per case, the others one job per file."""
    jobs, errors = [], []
    for path in files:
        name = os.path.basename(path)
        if name == CUT_FILE:
            defined, missing = uncalled_cases(path)
            for case in missing:
                errors.append("ERROR: %s defines %s but main() never calls it" % (name, case))
            jobs += [("%s::%s" % (name, case), [sys.executable, "-c", CASE_CODE, os.path.dirname(path), name[:-3], case]) for case in defined]
        else:
            jobs.append((name, [sys.executable, path]))
    return jobs, errors


def kill_tree(proc):
    """The job and everything it started (watchers, git, servers) - a case must leave nothing running."""
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass


def run_job(job, extra_env=None):
    """Run one job in its own process group and its own temp folder; return (label, ok, seconds, output).
    extra_env(temp folder) gives more environment for the job, e.g. a home inside its temp folder."""
    label, command = job
    started = time.time()
    temp = tempfile.mkdtemp(prefix="fc-run-")   # whatever the job leaves in its temp folder goes with it
    env = dict(os.environ, TMPDIR=temp, TEMP=temp, TMP=temp, PYTHONUNBUFFERED="1", **(extra_env(temp) if extra_env else {}))
    extra = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {"start_new_session": True}
    proc = subprocess.Popen(command, cwd=TEST_DIR, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding="utf-8", errors="replace", **extra)
    try:
        out = proc.communicate(timeout=LIMIT)[0]
        code = proc.returncode
    except subprocess.TimeoutExpired:
        kill_tree(proc)
        out = (proc.communicate()[0] or "") + "\nTIMEOUT after %d s" % LIMIT
        code = -1
    kill_tree(proc)   # also after a normal end: a child of the job may still run
    shutil.rmtree(temp, ignore_errors=True)
    return label, code == 0, time.time() - started, out


def show(result, note=""):
    label, ok, seconds, out = result
    print("%-4s %-46s %6.1f s%s" % ("ok" if ok else "FAIL", label, seconds, note), flush=True)


def tail(out):
    return out[-4000:].encode("ascii", "replace").decode("ascii")


def main(names):
    os.environ.setdefault("BOAT_BIN", os.path.join(HERE, "fb_fake_boat.py"))   # no test may find the real boat program: that costs money
    os.environ["FM_SUPERVISION_ENGINE_CLAUDE_BIN"] = os.path.join(HERE, "no-claude-in-tests")   # nor start a real claude
    files = sorted(glob.glob(os.path.join(TEST_DIR, "test_fc_*.py")))
    if names:
        files = [path for path in files if os.path.basename(path)[len("test_fc_"):-len(".py")] in names]
    if not files:
        print("no test found")
        return 2
    jobs, errors = make_jobs(files)
    for line in errors:
        print(line)
    # The cut file's cases first: they are the longest, so the others fill the gaps.
    jobs.sort(key=lambda job: "::" not in job[0])
    workers = min(worker_count(), len(jobs))
    free = free_memory_gb()
    print("%d jobs from %d files, %d at once%s" % (len(jobs), len(files), workers, ", %.1f GB free" % free if free is not None else ""), flush=True)

    red = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for result in pool.map(run_job, jobs):
            show(result)
            if not result[1]:
                red.append(result)

    still_red, flaky = [], []
    if red:
        print("\n%d job(s) red; each is run once more ALONE, nothing else running:" % len(red), flush=True)
    for first in red:
        job = next(job for job in jobs if job[0] == first[0])
        again = run_job(job)
        if again[1]:
            flaky.append(first[0])
            show(again, "  passed on the second try (alone): FLAKY")
        else:
            still_red.append(again)
            show(again, "  red again when run alone")
            print(tail(again[3]))

    print("\n%d jobs, %d red in the parallel phase, %d flaky (green when run alone), %d red after the second try, %d errors" %
          (len(jobs), len(red), len(flaky), len(still_red), len(errors)))
    for label in flaky:
        print("FLAKY: " + label)
    return 1 if still_red or errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
