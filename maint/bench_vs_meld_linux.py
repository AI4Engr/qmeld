"""Open the same pair of files in Meld and in qmeld and compare the cost (Linux).

    python3 maint/bench_vs_meld_linux.py MB [MB ...]

MB may be fractional (1.2 is about 20,000 lines).

Needs a display (``DISPLAY``; WSLg is fine), ``xdotool``, and two commands in the
environment: ``BENCH_MELD`` (default ``meld``) and ``BENCH_QMELD`` (default
``python3 -m qmeld``). A change is put every BENCH_EVERY lines (default 75).

Prints, for each tool: time until a window is visible, time until the process has
been idle for 1.5 s (the comparison is done), CPU time and peak memory. A run is
stopped when it takes longer than BENCH_TIMEOUT seconds (default 900) or the
process grows beyond BENCH_MAX_GB (default 11), and is reported as such.
Temporary files go to BENCH_DIR (default ``/tmp/qmeld-bench``) and are removed.
"""
import os
import random
import shlex
import shutil
import signal
import subprocess
import sys
import time

TICK = os.sysconf("SC_CLK_TCK")


def make_files(folder: str, megabytes: float, every: int) -> tuple[str, str, int]:
    rng = random.Random(1)
    alphabet = "abcdefghij klmnop"
    a, b = os.path.join(folder, "a.txt"), os.path.join(folder, "b.txt")
    target = int(megabytes * 2**20)
    written, i = 0, 0
    with open(a, "w") as fa, open(b, "w") as fb:
        while written < target:
            block, other = [], []
            for _ in range(1000):
                line = f"line {i} " + "".join(rng.choices(alphabet, k=50))
                block.append(line)
                other.append(line + " CHANGED" if i % every == 0 else line)
                i += 1
            text = "\n".join(block) + "\n"
            fa.write(text)
            fb.write("\n".join(other) + "\n")
            written += len(text)
    return a, b, i


def stat(pid: int) -> tuple[float, int]:
    """CPU seconds used and peak resident memory in bytes (0, 0 when gone)."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            parts = f.read().rsplit(")", 1)[1].split()
        cpu = (int(parts[11]) + int(parts[12])) / TICK
        peak = 0
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith("VmHWM:"):
                    peak = int(line.split()[1]) * 1024
        return cpu, peak
    except (OSError, IndexError, ValueError):
        return 0.0, 0


def has_window(pid: int) -> bool:
    out = subprocess.run(["xdotool", "search", "--onlyvisible", "--pid", str(pid), "--name", "."],
                         capture_output=True, text=True)
    return bool(out.stdout.strip())


def run(command: list[str], timeout: float, max_bytes: int) -> dict:
    start = time.monotonic()
    proc = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
    shown = None
    last_cpu, idle_since = 0.0, None
    result = {"shown": None, "done": None, "cpu": 0.0, "peak": 0, "note": ""}
    try:
        while True:
            time.sleep(0.1)
            now = time.monotonic() - start
            if proc.poll() is not None:
                result["note"] = "exited"
                break
            if shown is None and has_window(proc.pid):
                shown = now
                result["shown"] = now
            cpu, peak = stat(proc.pid)
            result["cpu"], result["peak"] = cpu, max(peak, result["peak"])
            if peak > max_bytes:
                result["note"] = f"stopped at {peak / 2**30:.0f} GB"
                break
            if now > timeout:
                result["note"] = f"not done after {timeout:.0f} s"
                break
            if cpu - last_cpu > 0.05:
                last_cpu, idle_since = cpu, None
            elif cpu > 0.2:  # started working (a window may go unseen by xdotool)
                idle_since = idle_since if idle_since is not None else now
                if now - idle_since >= 1.5:
                    result["done"] = idle_since
                    break
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()
    return result


def fmt(r: dict) -> str:
    shown = f"{r['shown']:.1f} s" if r["shown"] is not None else "-"
    done = f"{r['done']:.1f} s" if r["done"] is not None else (r["note"] or "-")
    peak = f"{r['peak'] / 2**30:.1f} GB" if r["peak"] >= 2**30 else f"{r['peak'] / 2**20:.0f} MB"
    return f"window {shown:>8}   done {done:>22}   cpu {r['cpu']:7.1f} s   peak {peak:>8}"


def main() -> None:
    sizes = [float(x) for x in sys.argv[1:]] or [100.0]
    every = int(os.environ.get("BENCH_EVERY", "75"))
    timeout = float(os.environ.get("BENCH_TIMEOUT", "900"))
    max_bytes = int(float(os.environ.get("BENCH_MAX_GB", "11")) * 2**30)
    folder = os.environ.get("BENCH_DIR", "/tmp/qmeld-bench")
    os.makedirs(folder, exist_ok=True)
    tools = {
        "Meld": shlex.split(os.environ.get("BENCH_MELD", "meld")),
        "qmeld": shlex.split(os.environ.get("BENCH_QMELD", "python3 -m qmeld")),
    }
    only = os.environ.get("BENCH_ONLY")  # e.g. "qmeld" to leave Meld out
    if only:
        tools = {k: v for k, v in tools.items() if k.lower() == only.lower()}
    try:
        for mb in sizes:
            a, b, lines = make_files(folder, mb, every)
            print(f"\n{mb:g} MB, {lines:,} lines, a change every {every}", flush=True)
            for name, cmd in tools.items():
                print(f"  {name:6}", fmt(run(cmd + [a, b], timeout, max_bytes)), flush=True)
                time.sleep(3)  # let the memory go back to the system
            os.remove(a)
            os.remove(b)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    main()
