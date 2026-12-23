#!/usr/bin/env python3
"""Ported from firstmate (https://github.com/kunchenguid/firstmate), Copyright (c) 2026 Kun Chen, MIT License.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

fc_session_lock.py - acquire or inspect the per-home session lock of firstboat, so that two firstboat sessions
never run the same home; the second one gets the diagnostic and stays read-only.

  python fc_session_lock.py           acquire; exit 1 unless ownership is verified (the diagnostic is on stderr)
  python fc_session_lock.py status    print holder and liveness; always exits 0

A translation of firstmate's bin/fm-session-lock-lib.sh, bin/fm-lock-lib.sh and bin/fm-lock.sh, with the process
identity rules those files source (fm-cursor-lib.sh, fm-omp-process-lib.sh, fm-agy-process-lib.sh). The function names,
the lock files and their fields, the order of the steps, the stale rules and the diagnostics are firstmate's.

Files in the home (fb_common.home()):
  .lock           line 1 is the owning session's anchor pid (on Windows "win:<pid>")
  .lock-session   the trusted Claude session id of that owner, written only here and only under the claim lock
  .lock.acquire   the claim lock that serializes acquisition

Two signals decide ownership, either one is enough: the recorded pid is a member of this process's contiguous harness
ancestry, or the trusted Claude session id matches the id recorded beside a live lock. Neither ever fails open.

What is not bash here: a bash function that sets globals returns them; the claim lock is the system's own file lock
(fcntl, msvcrt) instead of firstmate's symlink with an owner folder, so a dead holder's hold ends with its process;
on native Windows the process table is read with the Windows API instead of Cygwin's ps. Left out, because firstboat has
nothing they serve: the task leases and the auto-arm ledger, agy's rewaker delegate, the ps-free provider for macOS.
Python 3, standard library only.
"""

import collections
import contextlib
import errno
import filecmp
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- process identity (fm-session-lock-lib.sh)

# Known harness command names. omp, pi and agy are anchored: a substring match would claim ompd or comp.
FM_HARNESS_RE = re.compile(r"claude|codex|opencode|grok|kimi|^pi$|^pi-signed$|^omp$|^agy$|^antigravity$")
# The same harnesses as exact executable names, for the stricter path evidence.
FM_HARNESS_NAMES = ("claude", "codex", "opencode", "grok", "kimi", "pi-signed", "pi", "omp", "agy")
DIGITS = re.compile(r"[0-9]+")

ProcInfo = collections.namedtuple("ProcInfo", "comm args ppid argv0")   # FM_PROC_COMM, _ARGS, _PPID ("" when unread), _ARGV0


def uname():
    """uname -s."""
    return os.uname().sysname if hasattr(os, "uname") else "Windows"


def ps(*args):
    """Run ps; (exit code, stdout without its last line ends). 126 and 127 as bash gives them: refused, missing."""
    try:
        done = subprocess.run(["ps"] + list(args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        return 127, ""
    except OSError:
        return 126, ""
    return done.returncode, done.stdout.decode("utf-8", "surrogateescape").rstrip("\n")


def kill_0(pid):
    """kill -0: True when this session may signal pid. Never called on native Windows, where os.kill ends the process."""
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, OverflowError, ValueError):
        return False


def _basename(path):
    return path.rstrip("/").rsplit("/", 1)[-1]


def _tail(path):
    """${path##*/}"""
    return path.rsplit("/", 1)[-1]


def fm_omp_daemon_worker(args):
    """True for one of omp's daemon workers (`omp __omp_worker_daemon_broker`): shared by every omp of a project folder,
    so neither it nor anything above it identifies the session that asked."""
    return " " in args and args.split(" ", 2)[1].startswith("__omp_worker_")


def fm_harness_path_name(path):
    """The exact harness name carried by an executable path (a whole component of it), or None."""
    if not path:
        return None
    for name in FM_HARNESS_NAMES:
        if "/%s/" % name in "/%s/" % path:
            return name
    # The Claude desktop app runs a version-named executable under ~/.claude/remote/ccd-cli/: a bare version, or a version
    # plus "-" and a lowercase hex build hash. Only that install tree counts.
    if re.fullmatch(r"(?s:.*)/\.claude/remote/ccd-cli/[0-9](?:[0-9.]*[0-9])?(?:-[0-9a-f]+)?", path):
        return "claude"
    return None


def fm_cursor_path_is_cursor(path):
    if not path:
        return False
    canonical = os.path.realpath(path).replace("\\", "/")
    return _tail(canonical) == "cursor-agent" or re.search(r"/cursor-agent/versions/[^/]*/", canonical) is not None


def fm_cursor_argv0_is_cursor(argv0):
    if argv0 in ("", "MainThread"):
        return False
    return argv0 == "cursor-agent" or fm_cursor_path_is_cursor(argv0)


def fm_cursor_process_matches(comm, argv0=""):
    """Cursor: an exact cursor-agent name, or an interpreter or the generic alias `agent` with Cursor's install path."""
    if not comm and not argv0:
        return False
    argv0 = argv0 or comm
    base = _basename(comm)
    base = base[1:] if base.startswith("-") else base
    if base == "cursor-agent":
        return True
    if re.fullmatch(r"agent|MainThread|node|node-.*|node[0-9].*|python|python[0-9].*", base):
        return fm_cursor_argv0_is_cursor(argv0) or fm_cursor_path_is_cursor(comm)
    return "/" in comm and fm_cursor_path_is_cursor(comm)


def fm_omp_process_matches(comm, args):
    """omp: the compiled binary `omp`, or bun whose very next argument is a script named exactly omp."""
    if _tail(comm) == "omp":
        return True
    if _tail(comm) != "bun":
        return False
    words = args.split()
    if len(words) < 2 or _tail(words[0]) != "bun":
        return False
    script = words[1]
    for word in words[2:]:   # ps joins argv with spaces: rebuild a script path that holds some
        if os.path.isfile(script):
            break
        script += " " + word
    if not os.path.isfile(script):
        script = words[1]
    return _tail(script) == "omp"


def fm_agy_process_matches(comm, argv0=""):
    """agy: its two exact names, or its sandbox init `exe` with the CLI's evidence in argv[0]."""
    if _tail(comm) in ("agy", "antigravity"):
        return True
    if _tail(comm) != "exe" or not argv0:
        return False
    return _tail(argv0) == "agy" or "/antigravity-cli/" in "/%s/" % argv0


def fm_harness_process_matches(comm, args, argv0=""):
    """None, or what the process is: "claude" (FM_HARNESS_IS_CLAUDE=1) or "harness"."""
    if fm_omp_daemon_worker(args):
        return None
    base = _basename(comm).lower()
    if FM_HARNESS_RE.search(base):
        return "claude" if "claude" in base else "harness"
    first = args.split(" ", 1)[0]
    name = fm_harness_path_name(comm) or fm_harness_path_name(first)
    if name:
        return "claude" if name == "claude" else "harness"
    # Bare interpreter (e.g. node): match the harness name in its script path.
    if ("node" in comm or "python" in comm) and FM_HARNESS_RE.search(args):
        return "claude" if "claude" in args else "harness"
    if fm_cursor_process_matches(comm, first) or fm_omp_process_matches(comm, args) or fm_agy_process_matches(comm, argv0 or first):
        return "harness"
    return None


# ---------------------------------------------------------------- the Windows process boundary

# A Windows pid is tagged in the lock: Cygwin pids are another namespace, and a bare number would be ambiguous.
FM_WIN_PID_PREFIX = "win:"
# Variables through which a verified harness publishes the pid of its own session process. The Windows parent chain is not
# walked: a dead parent's id stays on the child and Windows may give it to an unrelated process.
FM_WIN_HARNESS_PID_VARS = ("CLAUDE_PID",)


def fm_win_boundary_applies():
    return uname().startswith(("CYGWIN", "MINGW", "MSYS", "Windows"))


def fm_win_native():
    """Native Windows Python: no ps of Git Bash may be asked, it would read a Windows pid as a Cygwin pid."""
    return uname() == "Windows"


def fm_win_untag_pid(pid):
    """The Windows pid behind the tag, or None. Off Windows a tag is like any other value that is no number."""
    if not pid.startswith(FM_WIN_PID_PREFIX):
        return None
    winpid = pid[len(FM_WIN_PID_PREFIX):]
    return winpid if DIGITS.fullmatch(winpid) and fm_win_boundary_applies() else None


def fm_session_pid_valid(value):
    """True for a well-formed session-lock identity: a local pid, or a tagged Windows pid."""
    return fm_win_untag_pid(value) is not None or DIGITS.fullmatch(value) is not None


def fm_win_normalize_command(path):
    path = path.replace("\\", "/")
    return path[:-4] if path.endswith(".exe") else path


def _win_image(winpid):
    """(0, path) of a live Windows process, (1, "") when Windows says there is none, (2, "") when it cannot be told."""
    import ctypes
    from ctypes import wintypes
    if int(winpid) > 0xFFFFFFFF:
        return 1, ""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x1000, False, int(winpid))   # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return (1 if ctypes.get_last_error() == 87 else 2), ""   # ERROR_INVALID_PARAMETER: no such process
    try:
        code = wintypes.DWORD()
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
            return 2, ""
        if code.value != 259:   # STILL_ACTIVE; an ended process stays openable while somebody holds a handle
            return 1, ""
        size = wintypes.DWORD(32768)
        text = ctypes.create_unicode_buffer(size.value)
        if not kernel.QueryFullProcessImageNameW(handle, 0, text, ctypes.byref(size)):
            return 2, ""
        return 0, text.value
    finally:
        kernel.CloseHandle(handle)


def fm_win_command(winpid):
    """(0, normalized executable path) of a live Windows process; 1: a readable table proves it absent; 2: unknown."""
    if not DIGITS.fullmatch(winpid):
        return 2, ""
    if fm_win_native():
        code, out = _win_image(winpid)
        return code, fm_win_normalize_command(out)
    code, table = ps("-W")
    if code != 0 or "WINPID" not in table:
        return 2, ""
    for line in table.split("\n"):
        fields = line.split()
        if len(fields) >= 8 and fields[3] == winpid:
            return 0, fm_win_normalize_command(" ".join(fields[7:]))
    return 1, ""


def fm_win_harness_ancestry_pids():
    """This session's harness as one tagged pid. The published pid is a claim: it counts only when that process is live and
    its executable is a verified harness, and CLAUDE_PID only together with CLAUDE_CODE_SESSION_ID."""
    for var in FM_WIN_HARNESS_PID_VARS:
        winpid = os.environ.get(var, "")
        if not DIGITS.fullmatch(winpid):
            continue
        if var == "CLAUDE_PID" and not re.fullmatch(r"[^\r\n]+", os.environ.get("CLAUDE_CODE_SESSION_ID", "")):
            continue
        code, comm = fm_win_command(winpid)
        if code == 0 and fm_harness_process_matches(comm, comm):
            return [FM_WIN_PID_PREFIX + winpid]
    return []


# ---------------------------------------------------------------- one field reader, ps first

def _fixed_columns(pid, full, first):
    """Cygwin's ps has no -o: the fields of its one row from column `first` on (counted from 1), or None."""
    _, out = ps(*(("-f",) if full else ()), "-p", pid)
    rows = out.split("\n")
    return rows[1].split()[first - 1:] if len(rows) > 1 else None


def _ps_field(pid, field, full, first, last=None):
    code, out = ps("-o", field + "=", "-p", pid)
    if code == 0 and out:
        return out
    return " ".join((_fixed_columns(pid, full, first) or [])[:last]) or None


def fm_ps_comm(pid):
    return _ps_field(pid, "comm", False, 8)


def fm_ps_args(pid):
    return _ps_field(pid, "args", True, 6)


def fm_ps_ppid(pid):
    out = _ps_field(pid, "ppid", True, 3, 1)
    return out.replace(" ", "") if out else None


_shown = {"diag": False, "denied": None}   # FM_OS_PROC_DIAG_SHOWN and _FM_PS_EXEC_DENIED


def fm_os_proc_diag_once(message):
    if not _shown["diag"]:
        _shown["diag"] = True
        print("fm-session-lock: %s" % message, file=sys.stderr)


def _flatten(raw):
    """Control bytes as ps shows them: a line end is a space, any other one "?"; UTF-8 stays as it is."""
    return re.sub(rb"[\x00-\x1f\x7f]", b"?", raw.replace(b"\n", b" ")).decode("utf-8", "surrogateescape")


def fm_linux_stat_triple(line, args):
    """"<ppid>TAB<comm>TAB<args>" from one /proc/<pid>/stat line (bytes) and the flattened command line, or None."""
    if not re.search(rb"(?s)\(.*\) ", line):
        return None
    comm, rest = line.split(b"(", 1)[1].rsplit(b") ", 1)   # comm may hold spaces and brackets: cut at the last ") "
    fields = rest.split()
    if len(fields) < 2 or not re.fullmatch(rb"[0-9]+", fields[1]):
        return None
    return "%s\t%s\t%s" % (fields[1].decode("ascii"), _flatten(comm), args)


def fm_os_proc_triple(pid):
    """The system's own answer for one pid, asked only when the ps program itself cannot run."""
    if uname() == "Darwin":
        fm_os_proc_diag_once("ps cannot execute and there is no ps-free identity provider for macOS here; identity reads fail closed")
        return None
    if uname() != "Linux":
        return None
    root = os.path.join(os.environ.get("FM_PROC_ROOT_OVERRIDE") or "/proc", pid)
    try:
        with open(os.path.join(root, "stat"), "rb") as handle:
            stat_line = handle.read()
        with open(os.path.join(root, "cmdline"), "rb") as handle:
            argv = handle.read().split(b"\0")[:-1]
    except OSError:
        return None
    while argv and not argv[-1]:
        argv.pop()
    return fm_linux_stat_triple(stat_line, _flatten(b" ".join(argv)))


def _fm_ps_exec_denied():
    """Asked once per process: a ps that also refuses `ps -V` is the blocked program, one refused call is not."""
    if _shown["denied"] is None:
        _shown["denied"] = ps("-V")[0] in (126, 127)
    return _shown["denied"]


def _fm_proc_info_fields(pid):
    """(comm, args, ppid) or None: no route can read this pid."""
    if fm_win_native():
        return None
    code, comm = ps("-o", "comm=", "-p", pid)
    if code == 1:   # Linux and macOS: ps ran and named nothing. Cygwin: ps refused -o
        if not fm_win_boundary_applies():
            return None
        comm, args, ppid = fm_ps_comm(pid), fm_ps_args(pid), fm_ps_ppid(pid)
        return (comm, args, ppid) if comm and args and ppid and DIGITS.fullmatch(ppid) else None
    if code in (126, 127):
        if not _fm_ps_exec_denied():
            return None
        triple = fm_os_proc_triple(pid)
        if triple is None:
            _shown["diag"] = True
            return None
        # One line, exactly three fields; an empty comm or args is a real answer about a live process
        triple = triple.rstrip("\n")
        fields = triple.split("\t")
        if "\n" in triple or len(fields) != 3 or not DIGITS.fullmatch(fields[0]):
            return None
        return fields[1], fields[2], fields[0]
    if code != 0:
        return None
    # An empty comm with exit 0 is a live process without a name: present, never "gone".
    code, args = ps("-o", "args=", "-p", pid)
    if code != 0:
        return None
    # The ppid is only the walk's next step: unread, the walk ends one hop early.
    ppid = ps("-o", "ppid=", "-p", pid)[1].replace(" ", "")
    return comm, args, ppid if DIGITS.fullmatch(ppid) else ""


def fm_proc_info(pid):
    """The ProcInfo of one pid, or None. Nothing here ever makes a field up."""
    fields = _fm_proc_info_fields(pid)
    if fields is None:
        return None
    argv0 = ""
    with contextlib.suppress(OSError):
        with open(os.path.join(os.environ.get("FM_PROC_ROOT_OVERRIDE") or "/proc", pid, "cmdline"), "rb") as handle:
            argv0 = handle.read().split(b"\0", 1)[0].decode("utf-8", "surrogateescape")
    return ProcInfo(fields[0], fields[1], fields[2], argv0)


# ---------------------------------------------------------------- the ancestry

def _is_agy(info):
    return fm_agy_process_matches(info.comm, info.argv0 or info.args.split(" ", 1)[0])


def fm_agy_sandbox_session_pid(pid, info):
    """agy's sandbox init can sit between a command and the session: then its direct agy parent is the session."""
    while _tail(info.comm) == "exe" and _is_agy(info) and info.ppid:
        parent, info = info.ppid, fm_proc_info(info.ppid)
        if info is None or not _is_agy(info):
            break
        pid = parent
    return pid


def _own_script(pid, info):
    """firstboat's own Python scripts are never the harness. firstmate's are bash, which the interpreter rule above does not
    read; a python that runs ~/.claude/skills/firstboat/scripts/... would be taken for Claude by its path."""
    return pid == str(os.getpid()) or ("python" in info.comm.lower() and HERE + os.sep in info.args)


def fm_harness_ancestry_pids():
    """This session's contiguous verified-harness ancestry, innermost first; [] when there is none. It climbs freely to the
    first harness, then stops at the first other process, so it never crosses into an unrelated harness further up. Every
    harness but Claude is its innermost match; which pid of a Claude run is the session, the callers decide."""
    found, pid = [], str(os.getpid())
    for _ in range(0 if fm_win_native() else 16):
        info = fm_proc_info(pid)
        if info is None or fm_omp_daemon_worker(info.args):
            break
        kind = None if _own_script(pid, info) else fm_harness_process_matches(info.comm, info.args, info.argv0)
        if kind == "harness":
            found.append(fm_agy_sandbox_session_pid(pid, info))
            break
        if kind:
            found.append(pid)
        elif found:
            break
        pid = info.ppid
        if not pid or int(pid) < 1:   # pid 1 itself is looked at: in a container it can be the harness
            break
    if not found and fm_win_boundary_applies():
        return fm_win_harness_ancestry_pids()
    return found


def fm_harness_ancestry_under_omp_worker():
    """True when the ancestry reaches an omp daemon worker before any harness."""
    pid = str(os.getpid())
    for _ in range(16):
        info = fm_proc_info(pid)
        if info is None:
            return False
        if fm_omp_daemon_worker(info.args):
            return True
        if not _own_script(pid, info) and fm_harness_process_matches(info.comm, info.args):
            return False
        pid = info.ppid
        if not pid or int(pid) < 1:
            return False
    return False


def fm_harness_ancestry_pid():
    """The outermost pid of the run, or None."""
    return _fm_harness_outermost_pid(fm_harness_ancestry_pids())


def _fm_harness_outermost_pid(pids):
    return pids[-1] if pids else None


def fm_harness_pid_listed(pid, pids):
    return pid in pids


def fm_pid_is_secondary_thread(pid):
    """True only when the kernel proves the id is a thread that does not lead its group."""
    with contextlib.suppress(OSError):
        with open("/proc/%s/status" % pid, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if line.startswith("Tgid:"):
                    tgid = "".join(line[5:].split())
                    return bool(DIGITS.fullmatch(tgid)) and tgid != pid
    return False


# ---------------------------------------------------------------- the verdict on a recorded pid

def fm_session_lock_pid_verdict(pid):
    """(verdict, ProcInfo or None). readable: the identity was read. dead: nothing can see the pid. unknown: it exists, but
    this session may not signal it. unreadable: it may be alive, its identity could not be read."""
    winpid = fm_win_untag_pid(pid)
    if winpid is not None:
        code, comm = fm_win_command(winpid)
        if code == 0:
            return "readable", ProcInfo(comm, comm, "", "")
        return ("dead" if code == 1 else "unreadable"), None
    if not DIGITS.fullmatch(pid) or pid == "0":
        return "unreadable", None
    if fm_win_native():   # an untagged pid is never written here; the table still tells whether it is gone
        return ("dead" if fm_win_command(pid)[0] == 1 else "unreadable"), None
    if kill_0(pid):
        if fm_pid_is_secondary_thread(pid):
            return "dead", None
        info = fm_proc_info(pid)
        return ("readable", info) if info else ("unreadable", None)
    info = fm_proc_info(pid)
    return ("unknown", info) if info else ("dead", None)


def fm_harness_pid_alive(pid):
    """None, or "claude" / "harness" when pid is a live process that looks like a verified harness."""
    verdict, info = fm_session_lock_pid_verdict(pid)
    return fm_harness_process_matches(info.comm, info.args, info.argv0) if verdict == "readable" else None


def fm_session_lock_pid_blocks_reclaim(pid):
    """True when the recorded owner must not be reclaimed: a live harness, or a live owner whose identity cannot be read. A dead
    record, a reused pid that is no harness, a malformed or all-zero record and an owner that cannot be signalled are reclaimable."""
    if not fm_session_pid_valid(pid):
        return False
    if not pid.startswith(FM_WIN_PID_PREFIX) and not re.search(r"[1-9]", pid):
        return False
    verdict, info = fm_session_lock_pid_verdict(pid)
    if verdict == "readable":
        return fm_harness_process_matches(info.comm, info.args, info.argv0) is not None
    return verdict == "unreadable"


# ---------------------------------------------------------------- the trusted session id

def fm_session_lock_trusted_session_id(pids=None):
    """The Claude session id this process may own with, or None: CLAUDE_PID must be a Claude-shaped member of this process's
    own harness ancestry, so an id that only stands in an inherited environment is ignored."""
    ident, claude_pid = os.environ.get("CLAUDE_CODE_SESSION_ID", ""), os.environ.get("CLAUDE_PID", "")
    if not ident or "\n" in ident or "\r" in ident or not DIGITS.fullmatch(claude_pid):
        return None
    for pid in pids or fm_harness_ancestry_pids():
        if pid == claude_pid:
            info = fm_proc_info(pid)
            kind = fm_harness_process_matches(info.comm, info.args, info.argv0) if info else None
        elif pid == FM_WIN_PID_PREFIX + claude_pid:
            kind = fm_harness_pid_alive(pid)
        else:
            continue
        return ident if kind == "claude" else None
    return None


def fm_session_lock_recorded_session_id(state):
    """The session id recorded beside the lock, or None: missing, a link, unreadable, empty, or with a carriage return."""
    path = os.path.join(state, ".lock-session")
    if not os.path.isfile(path) or os.path.islink(path):
        return None
    try:
        with open(path, "rb") as handle:
            recorded = handle.readline().decode("utf-8", "surrogateescape").rstrip("\n")
    except OSError:
        return None
    return recorded if recorded and "\r" not in recorded else None


def fm_session_lock_same_session(state, pids=None):
    trusted = fm_session_lock_trusted_session_id(pids)
    return trusted is not None and fm_session_lock_recorded_session_id(state) == trusted


def fm_session_lock_anchor_pid():
    """The pid for line 1: CLAUDE_PID (the model loop) for a Claude session with a trusted id, else the outermost of the run."""
    pids = fm_harness_ancestry_pids()
    if pids and fm_session_lock_trusted_session_id(pids) and fm_harness_pid_listed(os.environ["CLAUDE_PID"], pids):
        return os.environ["CLAUDE_PID"]
    return _fm_harness_outermost_pid(pids)


# ---------------------------------------------------------------- the questions about a lock

def _read(path):
    """$(cat path): the text without its last line ends, or None when it cannot be read."""
    try:
        with open(path, "rb") as handle:
            return handle.read().decode("utf-8", "surrogateescape").rstrip("\n")
    except OSError:
        return None


def fm_session_lock_owned_by_self(state):
    """True when this process's session owns the lock: by ancestry, or by the same trusted id with the recorded pid alive."""
    lock_pid = _read(os.path.join(state, ".lock")) or ""
    if not fm_session_pid_valid(lock_pid):
        return False
    pids = fm_harness_ancestry_pids()
    if not pids:
        return False
    if fm_harness_pid_listed(lock_pid, pids):
        return True
    return fm_session_lock_same_session(state, pids) and fm_harness_pid_alive(lock_pid) is not None


def fm_session_lock_foreign_owner_live(state):
    """The pid of a live owner that is not this session (FM_SESSION_LOCK_FOREIGN_OWNER_PID), or None. A malformed, missing or
    dead lock and an ancestry that cannot be told are no evidence of a foreign owner."""
    lock = os.path.join(state, ".lock")
    if not os.path.isfile(lock) or os.path.islink(lock):
        return None
    lock_pid = _read(lock) or ""
    if not fm_session_pid_valid(lock_pid) or not fm_session_lock_pid_blocks_reclaim(lock_pid):
        return None
    pids = fm_harness_ancestry_pids()
    if not pids or fm_harness_pid_listed(lock_pid, pids) or fm_session_lock_same_session(state, pids):
        return None
    return lock_pid


def fm_session_lock_inspect(state):
    """(state, pid, live harness): free|held|stale|unreadable|unknown, the recorded pid, true|false|unknown. Reads only."""
    lock = os.path.join(state, ".lock")
    if not os.path.exists(lock):
        return "free", "", "false"
    if not os.path.isfile(lock) or os.path.islink(lock):
        return "unreadable", "", "unknown"
    pid = _read(lock)
    if pid is None:
        return "unreadable", "", "unknown"
    pid = pid.split("\n", 1)[0]
    if not fm_session_pid_valid(pid):
        return "unknown", pid, "unknown"
    verdict, info = fm_session_lock_pid_verdict(pid)
    if verdict == "dead":
        return "stale", pid, "false"
    if verdict == "readable":
        if fm_harness_process_matches(info.comm, info.args, info.argv0):
            return "held", pid, "true"
        return "unknown", pid, "false"
    return "unknown", pid, "unknown"


# ---------------------------------------------------------------- "is this git lock file abandoned?" (fm-lock-lib.sh)
# ANY uncertainty (no lsof, an lsof error, an unreadable mtime) says not stale: never remove a lock that is not proven dead.

def fm_lock_log(text):
    print("%s: %s" % (os.environ.get("FM_LOCK_LOG_PREFIX") or "fm-lock", text), file=sys.stderr)


def fm_lock_path_mtime(path):
    """Epoch seconds, or None."""
    try:
        return int(os.stat(path).st_mtime)
    except OSError:
        return None


def fm_lock_lsof_holder(target):
    """0 a process holds it, 1 provably none, 2 lsof failed (cannot tell)."""
    try:
        done = subprocess.run(["lsof", "--", target], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except OSError as error:
        fm_lock_log("lsof check failed: %s" % error)
        return 2
    output = done.stdout.decode("utf-8", "replace").rstrip("\n")
    if done.returncode == 0:
        return 0
    if done.returncode == 1 and not output:
        return 1
    if output:
        for line in output.split("\n"):
            fm_lock_log("lsof check failed: %s" % line)
    else:
        fm_lock_log("lsof check failed for %s with exit %d" % (target, done.returncode))
    return 2


def fm_lock_has_live_holder(lock, folder):
    """False only when lsof shows that nobody holds the lock file or the folder beside it."""
    if shutil.which("lsof") is None:
        return True
    return any(fm_lock_lsof_holder(target) != 1 for target in (lock, folder) if target)


def fm_lock_age(lock):
    mtime = fm_lock_path_mtime(lock)
    return None if mtime is None else int(time.time()) - mtime


def fm_lock_is_provably_stale(lock, folder, min_age):
    if not lock or not os.path.exists(lock) or fm_lock_has_live_holder(lock, folder):
        return False
    age = fm_lock_age(lock)
    if age is None:
        fm_lock_log("cannot read mtime for git lock %s; leaving it in place" % lock)
        return False
    return age >= min_age


# ---------------------------------------------------------------- the claim lock (fm-wake-lib.sh's, on the system's file lock)

class Refused(Exception):
    """exit 1 with this text on stderr."""


class ClaimLock:
    """Held from a successful fm_lock_try_acquire to fm_lock_release, or to the end of this process, however it ends."""
    OFFSET = 1 << 30   # msvcrt locks bytes: one far behind the pid, so that the pid stays readable

    def __init__(self, path):
        self.path, self.handle = path, None
        self.failed = ""   # why no wait can help (FM_LOCK_RECLAIM_FAILED_PATH); "" when a live process holds it

    def fm_lock_try_acquire(self):
        self.failed = ""
        if os.path.isdir(self.path):
            try:
                os.rmdir(self.path)
            except OSError:
                self.failed = "error: cannot reclaim lock directory %s; inspect its contents and permissions" % self.path
                return False
        try:
            handle = os.fdopen(os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600), "r+b", buffering=0)
        except OSError:
            self.failed = "error: cannot write session lock; operate read-only until resolved"
            return False
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(self.OFFSET)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            handle.close()
            if error.errno not in (errno.EAGAIN, errno.EACCES, errno.EDEADLK):
                self.failed = "error: cannot write session lock; operate read-only until resolved"
            return False
        self.handle = handle
        handle.seek(0)
        handle.truncate()
        handle.write(b"%d\n" % os.getpid())
        return True

    def fm_lock_acquire_wait(self):
        """Wait without a deadline for a live holder; Refused when it can never be had."""
        while not self.fm_lock_try_acquire():
            if self.failed:
                raise Refused(self.failed)
            time.sleep(0.1)

    def fm_lock_release(self):
        if self.handle:
            if os.name == "nt":
                import msvcrt
                self.handle.seek(self.OFFSET)
                with contextlib.suppress(OSError):
                    msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            self.handle.close()
            self.handle = None


# ---------------------------------------------------------------- acquire (fm-lock.sh)

class Confirmed(Exception):
    """exit 0: this session holds the lock already."""


def live_owner_text(state, pid):
    recorded = fm_session_lock_recorded_session_id(state)
    return ("another live firstmate session holds the lock (pid %s%s); operate read-only until resolved"
            % (pid, ", session " + recorded if recorded else ""))


def _remove(path):
    with contextlib.suppress(OSError):
        os.remove(path)


def _present(path):
    return os.path.lexists(path)


class Acquire:
    """One run of fm-lock.sh; run() returns the pid of the owner (this session) or raises Refused."""

    def __init__(self, state):
        self.state = state
        self.lock, self.lock_session = os.path.join(state, ".lock"), os.path.join(state, ".lock-session")
        self.claim = ClaimLock(os.path.join(state, ".lock.acquire"))
        self.me = None
        self.reanchor = ""   # the live line-1 pid a same-session confirmation is moving off
        # PHASE 0: committed/none. 1: sidecar changed, line 1 not written. 2: line 1 written, not verified.
        # KIND 0: no backup. 1: restore .lock-session.prev. 2: the sidecar was absent.
        self.phase = self.kind = 0
        self.lock_session_prev = os.path.join(state, ".lock-session.prev")
        self.lock_line_pre = None

    def run(self):
        try:
            os.makedirs(self.state, exist_ok=True)
        except OSError:
            raise Refused("error: cannot create session-lock state directory %s; operate read-only until resolved" % self.state)
        self.me = fm_session_lock_anchor_pid()
        if self.me is None:
            if fm_win_boundary_applies():
                raise Refused("error: cannot identify this harness session on Windows: it publishes no session pid this build recognizes "
                              "(see FM_WIN_HARNESS_PID_VARS in scripts/fc_session_lock.py; CLAUDE_PID is taken only together with "
                              "CLAUDE_CODE_SESSION_ID); operate read-only until resolved")
            if fm_harness_ancestry_under_omp_worker():
                raise Refused("error: cannot locate harness process in ancestry: this command runs under an omp daemon worker (a bash call "
                              "with `name`), whose ancestry belongs to whichever omp started that shared worker; rerun it as an ordinary "
                              "bash call without `name`")
            raise Refused("error: cannot locate harness process in ancestry")
        try:
            handle, probe = tempfile.mkstemp(prefix=".lock-write.", dir=self.state)
            os.close(handle)
        except OSError:
            raise Refused("error: cannot write session lock; operate read-only until resolved")
        try:
            os.remove(probe)
        except OSError:
            raise Refused("error: cannot clean session-lock publication probe; operate read-only until resolved")
        try:
            self.take()
            return self.me
        except Confirmed as done:
            return str(done)
        finally:
            self.on_lock_exit()

    # ---- the sidecar: published first, restored when line 1 could not be written
    def restore_uncommitted_lock_session(self):
        if self.phase == 1 and self.kind == 1:
            with contextlib.suppress(OSError):
                os.replace(self.lock_session_prev, self.lock_session)
        elif self.phase == 2 or (self.phase == 1 and self.kind == 2):
            _remove(self.lock_session)
            _remove(self.lock_session_prev)
        self.phase = self.kind = 0

    def commit_lock_session(self):
        self.phase = self.kind = 0
        _remove(self.lock_session_prev)

    def on_lock_exit(self):
        self.restore_uncommitted_lock_session()
        if self.lock_line_pre:
            _remove(self.lock_line_pre)
        self.claim.fm_lock_release()

    def remember_lock_session(self):
        if self.phase != 0:
            return
        if _present(self.lock_session):
            _remove(self.lock_session_prev)
            shutil.copy2(self.lock_session, self.lock_session_prev, follow_symlinks=False)
            self.kind = 1
        else:
            self.kind = 2
        self.phase = 1

    def publish_lock_session(self):
        """Record the trusted id beside the lock, or remove a sidecar that no trusted id backs. Only under the claim lock; a
        sidecar that names this id already is left untouched. OSError: it could not be done."""
        trusted = fm_session_lock_trusted_session_id()
        if trusted:
            if fm_session_lock_recorded_session_id(self.state) == trusted:
                return
            self.remember_lock_session()
            handle, tmp = tempfile.mkstemp(prefix=".lock-session.", dir=self.state)
            try:
                with os.fdopen(handle, "wb") as out:
                    out.write(trusted.encode("utf-8", "surrogateescape") + b"\n")
                os.replace(tmp, self.lock_session)
            except OSError:
                _remove(tmp)
                raise
        elif _present(self.lock_session):
            self.remember_lock_session()
            os.remove(self.lock_session)

    def publish_lock_session_or_die(self):
        try:
            self.publish_lock_session()
        except OSError:
            raise Refused("error: cannot record the session identity beside the lock; operate read-only until resolved")

    # ---- the steps
    def confirm_own_lock(self):
        """This session holds the lock. Line 1 stays while its pid is alive and in this ancestry; only the sidecar is refreshed
        (a /clear gives a new id). A live line 1 outside the ancestry is re-anchored by the guarded write in take()."""
        waited = self.claim.handle is None
        if waited:
            self.claim.fm_lock_acquire_wait()
        recorded = _read(self.lock) or ""
        if recorded == self.me or fm_session_lock_owned_by_self(self.state):
            if recorded != self.me:
                pids = fm_harness_ancestry_pids()
                if pids and not fm_harness_pid_listed(recorded, pids):
                    self.reanchor = recorded
                    return
            self.publish_lock_session_or_die()
            self.commit_lock_session()
            self.claim.fm_lock_release()
            raise Confirmed(recorded)
        if waited:
            self.claim.fm_lock_release()

    def refuse_live_owner(self, pid):
        raise Refused("error: " + live_owner_text(self.state, pid))

    def take(self):
        lock, me = self.lock, self.me
        if os.path.isfile(lock) and not os.path.islink(lock):
            old = _read(lock) or ""
            if old == me or fm_session_lock_owned_by_self(self.state):
                self.confirm_own_lock()
                old = _read(lock) or ""
            if not self.reanchor and fm_session_lock_pid_blocks_reclaim(old):
                self.refuse_live_owner(old)

        if self.claim.handle is None:
            self.claim.fm_lock_acquire_wait()

        if _present(lock):
            if not os.path.isfile(lock) or os.path.islink(lock):
                raise Refused("error: session lock is not a regular file; operate read-only until resolved")
            old = _read(lock)
            if old is None:
                raise Refused("error: session lock is unreadable; operate read-only until resolved")
            if not self.reanchor and old != me and fm_session_lock_pid_blocks_reclaim(old):
                if fm_session_lock_owned_by_self(self.state):
                    self.confirm_own_lock()
                old = _read(lock) or ""
                if not self.reanchor and old != me and fm_session_lock_pid_blocks_reclaim(old):
                    self.refuse_live_owner(old)

        # The sidecar goes first: a fresh pid beside a previous session's id would let that session's resume own this lock.
        self.publish_lock_session_or_die()
        cannot_write = "error: cannot write session lock; operate read-only until resolved"
        if os.path.isfile(lock):
            try:
                handle, self.lock_line_pre = tempfile.mkstemp(prefix=".lock.pre.", dir=self.state)
                os.close(handle)
                shutil.copyfile(lock, self.lock_line_pre)
            except OSError:
                raise Refused(cannot_write)
        kind, self.phase = self.kind, 2
        try:
            with open(lock, "wb") as out:
                out.write(me.encode("ascii") + b"\n")
        except OSError:
            unchanged = not _present(lock)
            if self.lock_line_pre:
                try:
                    unchanged = filecmp.cmp(self.lock_line_pre, lock, shallow=False)
                except OSError:
                    unchanged = False
            if unchanged:
                self.phase = 1 if kind != 0 else 0
            raise Refused(cannot_write)
        written = _read(lock)
        if written is None:
            raise Refused("error: cannot verify session lock ownership; operate read-only until resolved")
        if not os.path.isfile(lock) or os.path.islink(lock) or written != me:
            raise Refused("error: session lock ownership verification failed; operate read-only until resolved")
        self.commit_lock_session()
        self.claim.fm_lock_release()


def fm_lock_acquire(state):
    """(True, "lock acquired: ...") or (False, firstmate's diagnostic). For the callers inside firstboat; it never raises OSError."""
    try:
        return True, "lock acquired: harness pid %s" % Acquire(state).run()
    except Refused as error:
        return False, str(error)


def fm_lock_status(state):
    held, pid, _ = fm_session_lock_inspect(state)
    return {"free": "lock: free", "unreadable": "lock: unreadable", "held": "lock: held by live harness pid %s" % pid}.get(
        held, "lock: stale (pid %s dead or not a harness)" % pid)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv not in ([], ["status"]):
        print(__doc__[__doc__.index("fc_session_lock.py - "):] if argv in (["-h"], ["--help"]) else "usage: fc_session_lock.py [status]")
        return 0 if argv in (["-h"], ["--help"]) else 2
    import fb_common
    state = fb_common.home()
    if argv == ["status"]:
        print(fm_lock_status(state))
        return 0
    for name in ("SIGHUP", "SIGINT", "SIGTERM"):   # so that a stopped run still puts the sidecar back
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: sys.exit(1))
    done, text = fm_lock_acquire(state)
    print(text, file=sys.stdout if done else sys.stderr)
    return 0 if done else 1


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    sys.exit(main())
