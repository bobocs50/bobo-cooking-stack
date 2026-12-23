#!/usr/bin/env python3
"""run_tests.py - every test of firstboat in one run, firstclaude's included. Exit 0 when all pass.

  python run_tests.py            all test_fb_*.py and test_fc_*.py beside this file, several jobs at once
  python run_tests.py boat land  only test_fb_boat.py and test_fb_land.py, and test_fc_boat.py / test_fc_land.py where they exist

The test_fb_* files are cut into one job per test (Class.test_name, run as `python test_fb_x.py -v Class.test_name`), so no
job is much longer than another; a file whose tests cannot be listed is one job. The test_fc_* jobs are those of
run_fc_tests.py. All jobs run in one pool, the way run_fc_tests.py runs them (run_job there): each in its own process group
and its own temp folder (TMPDIR), with its own FIRSTBOAT_HOME in it, so the fake boats, their tmux servers and the state of
two jobs never meet; what a job leaves running or in its folder goes with it.

A test that did not run is listed with its reason. A job that is red in the parallel phase is run once more ALONE, with no
other job running, and the output says so: green the second time = counted as passed but listed as flaky; still red = exit 1.

FC_TEST_WORKERS=n sets the number of jobs at once (default: twice the CPUs, at most 16, held back when memory is short:
most of a test's time is waiting for a fake boat, tmux or a child process; two jobs for each GB of free memory at most).
in_parts() runs the tests of one file in several processes at once when a test file is started by hand.
"""

import concurrent.futures
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run_fc_tests  # noqa: E402

# Lists the tests of each file given: {file name: [Class.test_name, ...]} or {file name: "error"}.
LIST_CODE = """
import importlib, json, os, sys, unittest
sys.path.insert(0, sys.argv[1])
def flat(suite):
    for one in suite:
        yield from (flat(one) if isinstance(one, unittest.TestSuite) else [one])
found = {}
for name in sys.argv[2:]:
    try:
        module = importlib.import_module(name[:-3])
        found[name] = [test.id().split(".", 1)[1] for test in flat(unittest.defaultTestLoader.loadTestsFromModule(module))]
    except BaseException as error:
        found[name] = "%s: %s" % (type(error).__name__, error)
print("\\nTESTS " + json.dumps(found))
"""


def in_parts(parts):
    """All tests of the running file in a few processes: each test has its own folders, and most of the time is waiting."""
    started, file = time.time(), os.path.abspath(sys.argv[0])
    every = [test.id().replace("__main__.", "") for suite in unittest.defaultTestLoader.loadTestsFromModule(sys.modules["__main__"])
             for test in suite]
    running = [subprocess.Popen([sys.executable, file, "-v"] + every[part::parts], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, encoding="utf-8", errors="replace") for part in range(min(parts, len(every)))]
    ran, good, skips = 0, True, []
    for child in running:
        out = child.communicate()[0]
        count = re.search(r"^Ran (\d+) tests? in", out, re.M)
        ran += int(count.group(1)) if count else 0
        skips += re.findall(r"^.*\.\.\. skipped .*$", out, re.M)
        if child.returncode != 0:
            good = False
            print(out[out.find("\n====="):] if "\n=====" in out else out)
    good = good and ran == len(every)
    print("\n".join(skips))
    print("Ran %d tests in %.3fs\n\n%s%s" % (ran, time.time() - started, "OK" if good else "FAILED", " (skipped=%d)" % len(skips) if skips else ""))
    return 0 if good else 1


def worker_count():
    """Jobs at once: FC_TEST_WORKERS, else twice the CPUs (at most 16), but no more than two for each GB of free memory
    (a job of one test needs well under half a GB; 8 CPUs: 8 at once 93 s, 12 at once 72 s, 16 at once 68 s)."""
    try:
        return max(1, int(os.environ["FC_TEST_WORKERS"]))
    except (KeyError, ValueError):
        pass
    workers = min(2 * (os.cpu_count() or 2), 16)
    free = run_fc_tests.free_memory_gb()
    if free is not None:
        workers = min(workers, max(1, int(2 * free)))
    return max(1, workers)


def list_tests(files):
    """{path: [Class.test_name, ...] or None}; None: the file is one job (its tests could not be listed)."""
    temp = tempfile.mkdtemp(prefix="fb-list-")
    env = dict(os.environ, TMPDIR=temp, TEMP=temp, TMP=temp, FIRSTBOAT_HOME=os.path.join(temp, "firstboat"))
    try:
        done = subprocess.run([sys.executable, "-c", LIST_CODE, HERE] + [os.path.basename(path) for path in files], cwd=HERE, env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                              timeout=300)
        found = json.loads(re.findall(r"^TESTS (.*)$", done.stdout, re.M)[-1])
    except (subprocess.SubprocessError, IndexError, ValueError):
        found = {}
    finally:
        run_fc_tests.shutil.rmtree(temp, ignore_errors=True)
    return {path: found.get(os.path.basename(path)) if isinstance(found.get(os.path.basename(path)), list) and found.get(os.path.basename(path))
            else None for path in files}


def fb_jobs(files):
    """[(label, command)]: one job per test, or one for the whole file."""
    jobs = []
    for path, tests in list_tests(files).items():
        name = os.path.basename(path)
        if tests:
            jobs += [("%s::%s" % (name, test), [sys.executable, path, "-v", test]) for test in tests]
        else:
            jobs.append((name, [sys.executable, path, "-v"]))
    return jobs


def run_job(job):
    """run_fc_tests.run_job with a FIRSTBOAT_HOME of the job's own: a test that does not set one cannot meet another job's state."""
    return run_fc_tests.run_job(job, extra_env=lambda temp: {"FIRSTBOAT_HOME": os.path.join(temp, "firstboat")})


def counted(label, out):
    """(tests ran, tests skipped, skip reasons) of one job's output; a test_fc_* job counts as one."""
    if not label.startswith("test_fb_"):
        return 1, 0, []
    ran = re.findall(r"^Ran (\d+) tests? in", out, re.M)
    skips = re.search(r"skipped=(\d+)", out)
    reasons = re.findall(r"\.\.\. skipped ['\"](.*)['\"]\s*$", out, re.M)
    return int(ran[-1]) if ran else 0, int(skips.group(1)) if skips else 0, reasons


def good(result):
    label, ok, _, out = result
    return ok and counted(label, out)[0] > 0


def main(names):
    files = sorted(glob.glob(os.path.join(HERE, "test_fb_*.py")))
    fc_files = sorted(glob.glob(os.path.join(run_fc_tests.TEST_DIR, "test_fc_*.py")))
    if names:
        files = [path for path in files if os.path.basename(path)[len("test_fb_"):-len(".py")] in names]
        fc_files = [path for path in fc_files if os.path.basename(path)[len("test_fc_"):-len(".py")] in names]
    if not files and not fc_files:
        print("no test found")
        return 2
    os.environ["BOAT_BIN"] = os.path.join(HERE, "fb_fake_boat.py")   # no test may find the real boat program: that costs money
    os.environ["FM_SUPERVISION_ENGINE_CLAUDE_BIN"] = os.path.join(HERE, "no-claude-in-tests")   # nor start a real claude
    started = time.time()
    fc, errors = run_fc_tests.make_jobs(fc_files)
    for line in errors:
        print(line)
    # The longest first, so the short ones fill the gaps: the whole test_fc_* files (bigger file, longer job), then the
    # tests of test_fb_*, then the cut cases of test_fc_watch.py.
    fc.sort(key=lambda job: ("::" in job[0], -os.path.getsize(os.path.join(run_fc_tests.TEST_DIR, job[0].split("::")[0]))))
    whole = [job for job in fc if "::" not in job[0]]
    jobs = whole + fb_jobs(files) + [job for job in fc if "::" in job[0]]
    workers = min(worker_count(), len(jobs))
    free = run_fc_tests.free_memory_gb()
    print("%d jobs from %d files, %d at once%s" % (len(jobs), len(files) + len(fc_files), workers, ", %.1f GB free" % free if free is not None else ""),
          flush=True)

    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for result in pool.map(run_job, jobs):
            results[result[0]] = result
            if not good(result):
                run_fc_tests.show(result, "  red in the parallel phase")
    red = [label for label, _ in jobs if not good(results[label])]
    flaky, still_red = [], []
    if red:
        print("\n%d job(s) red; each is run once more ALONE, nothing else running:" % len(red), flush=True)
    for label in red:
        again = run_job(next(job for job in jobs if job[0] == label))
        if good(again):
            flaky.append(label)
            run_fc_tests.show(again, "  passed on the second try (alone): FLAKY")
        else:
            still_red.append(label)
            run_fc_tests.show(again, "  red again when run alone")
            print(run_fc_tests.tail(again[3]))
        results[label] = again

    print()
    total = skipped = 0
    for path in files + fc_files:   # one line for each file: its tests, the seconds of its jobs together, what did not run
        name = os.path.basename(path)
        mine = [result for label, result in results.items() if label == name or label.startswith(name + "::")]
        ran = [counted(result[0], result[3]) for result in mine]
        count, skips, reasons = sum(one[0] for one in ran), sum(one[1] for one in ran), [r for one in ran for r in one[2]]
        total, skipped = total + (count if name.startswith("test_fb_") else 0), skipped + skips
        bad = any(result[0] in still_red for result in mine)
        print("%-4s %-24s %3d %s %6.1f s in %d job%s%s" % ("FAIL" if bad else "ok", name, count if name.startswith("test_fb_") else len(mine),
                                                           "tests" if name.startswith("test_fb_") else "jobs ", sum(r[2] for r in mine), len(mine),
                                                           "" if len(mine) == 1 else "s", ", %d skipped" % skips if skips else ""), flush=True)
        for reason in sorted(set(reasons)):
            print("       %d not run: %s" % (reasons.count(reason), reason))
    fb_bad = sum(1 for path in files if any(label.startswith(os.path.basename(path)) for label in still_red))
    fc_bad = [label for label in still_red if label.startswith("test_fc_")]
    print("\n%d files, %d tests, %d skipped, %d files failed" % (len(files), total, skipped, fb_bad))
    print("%d jobs, %d red in the parallel phase, %d flaky (green when run alone), %d red after the second try, %d errors" %
          (len(jobs), len(red), len(flaky), len(still_red), len(errors)))
    for label in flaky:
        print("FLAKY: " + label)
    print("%d files failed in the fb part, %d firstclaude jobs, firstclaude part %s; %.1f s in all" %
          (fb_bad, len(fc), "green" if not fc_bad and not errors else "RED", time.time() - started))
    return 1 if still_red or errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
