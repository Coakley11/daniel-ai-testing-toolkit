"""Process helpers: run with a timeout that stops the whole process tree, and measure memory without dependencies."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Sequence

MB = 1024 * 1024


@dataclass
class Result:
    returncode: int
    output: str
    seconds: float
    timed_out: bool
    peak_mb: float  # 0 when memory was not sampled


def kill_tree(proc: subprocess.Popen) -> None:
    """Stop a process started by :func:`run` and everything it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    proc.kill()


def run(cmd: Sequence[str], *, timeout: float | None = None, cwd: str | None = None, sample_memory: bool = False,
        capture: bool = True, max_mb: float | None = None) -> Result:
    """Run ``cmd``. With ``max_mb`` the tree is stopped as soon as it uses more memory than that."""
    import tempfile

    started = time.monotonic()
    peak = 0.0
    timed_out = False
    sample_memory = sample_memory or max_mb is not None
    # A file, not a pipe: a chatty child can never block on a full buffer while we are sampling.
    with tempfile.TemporaryFile() as log:
        proc = subprocess.Popen(list(cmd), cwd=cwd, stdout=log if capture else None,
                                stderr=subprocess.STDOUT if capture else None, start_new_session=os.name != "nt")
        try:
            while proc.poll() is None:
                if sample_memory:
                    peak = max(peak, tree_rss_mb(proc.pid))
                    if max_mb is not None and peak > max_mb:
                        kill_tree(proc)
                        break
                if timeout is not None and time.monotonic() - started > timeout:
                    timed_out = True
                    kill_tree(proc)
                    break
                time.sleep(0.05)
            proc.wait()
        except BaseException:
            kill_tree(proc)
            raise
        log.seek(0)
        output = log.read().decode("utf-8", "replace")
    return Result(proc.returncode, output, round(time.monotonic() - started, 2), timed_out, round(peak, 1))


# --- memory ------------------------------------------------------------------------------------------


def _processes() -> dict[int, tuple[int, float]]:
    """{pid: (parent pid, resident MB)} for every process that can be read."""
    if sys.platform.startswith("linux"):
        return _processes_linux()
    if os.name == "nt":
        return _processes_windows()
    out: dict[int, tuple[int, float]] = {}
    text = subprocess.run(["ps", "-axo", "pid=,ppid=,rss="], capture_output=True, text=True).stdout
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 3:
            out[int(parts[0])] = (int(parts[1]), int(parts[2]) / 1024)
    return out


def _processes_linux() -> dict[int, tuple[int, float]]:
    page = os.sysconf("SC_PAGE_SIZE")
    out: dict[int, tuple[int, float]] = {}
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat", "rb") as fh:
                fields = fh.read().rsplit(b")", 1)[1].split()
        except OSError:
            continue  # ended while we were looking
        out[int(name)] = (int(fields[1]), int(fields[21]) * page / MB)
    return out


def _processes_windows() -> dict[int, tuple[int, float]]:
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_char * 260)]

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                           "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                           "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.Process32First.argtypes = k32.Process32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    out: dict[int, tuple[int, float]] = {}
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)
    try:
        entry = Entry()
        entry.dwSize = ctypes.sizeof(Entry)
        ok = k32.Process32First(snap, ctypes.byref(entry))
        while ok:
            rss = 0.0
            handle = k32.OpenProcess(0x1000, False, entry.th32ProcessID)  # query limited information
            if handle:
                counters = Counters()
                counters.cb = ctypes.sizeof(Counters)
                if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                    rss = counters.WorkingSetSize / MB
                k32.CloseHandle(handle)
            out[entry.th32ProcessID] = (entry.th32ParentProcessID, rss)
            ok = k32.Process32Next(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    return out


def tree_rss_mb(pid: int) -> float:
    """Resident memory of ``pid`` and all its descendants, in MB."""
    table = _processes()
    children: dict[int, list[int]] = {}
    for child, (parent, _rss) in table.items():
        children.setdefault(parent, []).append(child)
    total, todo, seen = 0.0, [pid], set()
    while todo:
        current = todo.pop()
        if current in seen or current not in table:
            continue
        seen.add(current)
        total += table[current][1]
        todo.extend(children.get(current, []))
    return total


def available_mb() -> float | None:
    """Memory available to new processes, or None when it cannot be read."""
    try:
        if sys.platform.startswith("linux"):
            with open("/proc/meminfo") as fh:
                for line in fh:
                    if line.startswith("MemAvailable:"):
                        return int(line.split()[1]) / 1024
        elif os.name == "nt":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [
                    (n, ctypes.c_ulonglong) for n in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile",
                                                      "ullAvailPageFile", "ullTotalVirtual", "ullAvailVirtual",
                                                      "ullAvailExtendedVirtual")]

            status = Status()
            status.dwLength = ctypes.sizeof(Status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return status.ullAvailPhys / MB
        else:
            text = subprocess.run(["vm_stat"], capture_output=True, text=True).stdout
            size = int(text.split("page size of ")[1].split()[0])
            pages = sum(int(line.split(":")[1].strip().rstrip(".")) for line in text.splitlines()
                        if line.startswith(("Pages free", "Pages inactive", "Pages speculative")))
            return pages * size / MB
    except (OSError, ValueError, IndexError):
        return None
    return None
