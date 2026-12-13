"""Open the same pair of files in Meld and in qmeld and compare the cost (Windows only).

    python maint/bench_vs_meld.py PYTHON_OF_MELD MELD_SCRIPT [LINES ...]

Set BENCH_EVERY=N to put a change every N lines (default 75). About 165,000
lines make a 10 MB file.

for example, with Meld from MSYS2:

    python maint/bench_vs_meld.py C:/msys64/mingw64/bin/python.exe C:/msys64/mingw64/bin/meld-script.py

Prints, for each tool: time until a window with a title is visible, time until
the process has been idle for 1.5 s (the comparison is done), CPU time used, and
peak memory. Start Meld through its Python script, not through meld.exe, which is
only a launcher. Temporary files go to the system temp folder.
"""
import ctypes, ctypes.wintypes as wt, os, random, subprocess, sys, time

u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
psapi = ctypes.windll.psapi
k32.OpenProcess.restype = wt.HANDLE
PROCESS_QUERY = 0x0400 | 0x0010  # query information + vm read

class PMC(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD)] + [(n, ctypes.c_size_t) for n in (
        "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
        "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]

def make_files(d, n, seed=1, every=75):
    rng = random.Random(seed)
    base = [f"line {i} " + "".join(rng.choice("abcdefghij klmnop") for _ in range(50)) for i in range(n)]
    other = list(base)
    for i in range(0, n, every):
        other[i] = other[i] + " CHANGED"
    a, b = os.path.join(d, f"a{n}.txt"), os.path.join(d, f"b{n}.txt")
    open(a, "w").write("\n".join(base) + "\n")
    open(b, "w").write("\n".join(other) + "\n")
    return a, b

def visible_window(pid):
    found = []
    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, _):
        p = wt.DWORD()
        u32.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and u32.IsWindowVisible(h) and u32.GetWindowTextLengthW(h) > 0:
            found.append(h)
        return True
    u32.EnumWindows(cb, 0)
    return bool(found)

def cpu_seconds(handle):
    c, e, k, u = (wt.FILETIME() for _ in range(4))
    k32.GetProcessTimes(handle, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u))
    t = lambda f: ((f.dwHighDateTime << 32) | f.dwLowDateTime) / 1e7
    return t(k) + t(u)

def run(cmd, label):
    t0 = time.perf_counter()
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    h = k32.OpenProcess(PROCESS_QUERY, False, p.pid)
    shown = None
    while time.perf_counter() - t0 < 120:
        if visible_window(p.pid):
            shown = time.perf_counter() - t0
            break
        time.sleep(0.02)
    # wait until the CPU goes quiet (the diff has finished), at most 60 s
    last, quiet_since, settled = cpu_seconds(h), time.perf_counter(), None
    while time.perf_counter() - t0 < 180:
        time.sleep(0.25)
        now = cpu_seconds(h)
        if now - last > 0.05:
            last, quiet_since = now, time.perf_counter()
        elif time.perf_counter() - quiet_since > 1.5:
            settled = quiet_since - t0
            break
    pmc = PMC(); pmc.cb = ctypes.sizeof(PMC)
    psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb)
    cpu = cpu_seconds(h)
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True); p.wait()
    fmt = lambda x: "n/a" if x is None else f"{x:5.2f}s"
    print(f"{label:34s} window {fmt(shown)}  settled {fmt(settled)}  cpu {cpu:5.2f}s  peak mem {pmc.PeakWorkingSetSize/2**20:6.0f} MB", flush=True)

if __name__ == "__main__":
    import tempfile

    if len(sys.argv) < 3:
        sys.exit(__doc__)
    sizes = [int(x) for x in sys.argv[3:]] or [1000, 20000, 100000]
    d = tempfile.mkdtemp(prefix="qmeld-bench-")
    meld = [sys.argv[1], sys.argv[2]]
    qmeld = [sys.executable, "-m", "qmeld"]
    every = int(os.environ.get("BENCH_EVERY", "75"))
    for n in sizes:
        a, b = make_files(d, n, every=every)
        print(f"--- {n} lines ({os.path.getsize(a) / 2**20:.1f} MB), a change every {every} lines")
        for rep in range(2):
            run(meld + [a, b], f"Meld ({rep+1})")
            run(qmeld + [a, b], f"qmeld ({rep+1})")
