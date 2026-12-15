#!/usr/bin/env python3
"""run_tests.py - every test of firstboat in one run. Exit 0 when all pass.

  python run_tests.py            all test_*.py beside this file, one after another
  python run_tests.py boat land  only test_fb_boat.py and test_fb_land.py
"""

import glob
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def main(names):
    files = sorted(glob.glob(os.path.join(HERE, "test_*.py")))
    if names:
        files = [path for path in files if os.path.basename(path)[len("test_fb_"):-len(".py")] in names]
    if not files:
        print("no test found")
        return 2
    failed = []
    total = skipped = 0
    for path in files:
        started = time.time()
        done = subprocess.run([sys.executable, path], cwd=HERE, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", timeout=900)
        ran = re.search(r"^Ran (\d+) tests? in", done.stdout, re.M)
        skips = re.search(r"skipped=(\d+)", done.stdout)
        count = int(ran.group(1)) if ran else 0
        total += count
        skipped += int(skips.group(1)) if skips else 0
        good = done.returncode == 0 and count > 0
        print("%-4s %-22s %3d tests %5.1f s%s" % ("ok" if good else "FAIL", os.path.basename(path), count, time.time() - started,
                                                  ", %s skipped" % skips.group(1) if skips else ""), flush=True)
        if not good:
            failed.append(path)
            print(done.stdout[-6000:].encode("ascii", "replace").decode("ascii"))
    print("%d files, %d tests, %d skipped, %d files failed" % (len(files), total, skipped, len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
