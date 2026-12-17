#!/usr/bin/env python3
"""run_tests.py - every test of firstboat in one run, firstclaude's included. Exit 0 when all pass.

  python run_tests.py            all test_fb_*.py beside this file, one after another, then run_fc_tests.py for the test_fc_* files
  python run_tests.py boat land  only test_fb_boat.py and test_fb_land.py, and test_fc_boat.py / test_fc_land.py where they exist

A test that did not run is listed with its reason.
A file that is red is run once more at the end, alone, and the output says so: passed the second time = counted as passed but
listed as flaky; still red = exit 1. in_parts() runs the tests of one file in several processes at once.
"""

import glob
import os
import re
import subprocess
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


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


def run_file(path):
    """One test file in its own process, with its line of output. Returns (passed, tests ran, tests skipped, whole output)."""
    started = time.time()
    whole = "in_parts(" in open(path, encoding="utf-8").read()   # it lists its skips by itself
    done = subprocess.run([sys.executable, path] + ([] if whole else ["-v"]), cwd=HERE, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", timeout=900)
    ran = re.findall(r"^Ran (\d+) tests? in", done.stdout, re.M)   # the last one: in_parts() shows a failed part before it
    skips = re.search(r"skipped=(\d+)", done.stdout)
    reasons = re.findall(r"\.\.\. skipped ['\"](.*)['\"]\s*$", done.stdout, re.M)
    count = int(ran[-1]) if ran else 0
    good = done.returncode == 0 and count > 0
    print("%-4s %-22s %3d tests %5.1f s%s" % ("ok" if good else "FAIL", os.path.basename(path), count, time.time() - started,
                                              ", %s skipped" % skips.group(1) if skips else ""), flush=True)
    for reason in sorted(set(reasons)):
        print("       %d not run: %s" % (reasons.count(reason), reason))
    return good, count, int(skips.group(1)) if skips else 0, done.stdout


def main(names):
    files = sorted(glob.glob(os.path.join(HERE, "test_fb_*.py")))
    fc_files = sorted(glob.glob(os.path.join(HERE, "test_fc_*.py")))
    fc_names = []
    if names:
        files = [path for path in files if os.path.basename(path)[len("test_fb_"):-len(".py")] in names]
        fc_names = [os.path.basename(path)[len("test_fc_"):-len(".py")] for path in fc_files if os.path.basename(path)[len("test_fc_"):-len(".py")] in names]
    if not files and not (fc_names or (not names and fc_files)):
        print("no test found")
        return 2
    os.environ["BOAT_BIN"] = os.path.join(HERE, "fb_fake_boat.py")   # no test may find the real boat program: that costs money
    red = []
    total = skipped = 0
    for path in files:
        good, count, skips, output = run_file(path)
        total += count
        skipped += skips
        if not good:
            red.append(path)
            print(output[-6000:].encode("ascii", "replace").decode("ascii"))
    failed, flaky = [], []
    for path in red:   # a red file gets one more run, alone: nothing else is running now
        print("%s was red, run again alone:" % os.path.basename(path), flush=True)
        good, count, skips, output = run_file(path)
        if good:
            flaky.append(path)
        else:
            failed.append(path)
            print(output[-6000:].encode("ascii", "replace").decode("ascii"))
        print("%s was red, run again alone: %s" % (os.path.basename(path), "passed (flaky)" if good else "still red"), flush=True)
    print("%d files, %d tests, %d skipped, %d files failed" % (len(files), total, skipped, len(failed)))
    if flaky:
        print("flaky (red once, then passed alone): %s" % ", ".join(os.path.basename(path) for path in flaky))
    fc_bad = 0
    if fc_names or (not names and fc_files):   # the firstclaude part: its own runner, parallel, with its case_ split
        print("\nfirstclaude part (run_fc_tests.py):", flush=True)
        done = subprocess.run([sys.executable, os.path.join(HERE, "run_fc_tests.py")] + fc_names, cwd=HERE, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", timeout=3600)
        print(done.stdout.encode("ascii", "replace").decode("ascii"), end="")
        count = re.findall(r"^(\d+) jobs, ", done.stdout, re.M)
        fc_bad = 0 if done.returncode == 0 else 1
        print("%d files failed in the fb part, %d firstclaude jobs, firstclaude part %s" % (len(failed), int(count[-1]) if count else 0, "green" if not fc_bad else "RED"))
    return 1 if failed or fc_bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
