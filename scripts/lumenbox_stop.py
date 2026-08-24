import subprocess
import sys


def pids_on_8787() -> list[int]:
    try:
        raw = subprocess.check_output(
            ["netstat", "-ano", "-p", "tcp"],
            creationflags=0x08000000,
            text=True,
            errors="replace",
        )
    except Exception:
        return []
    found: list[int] = []
    for line in raw.splitlines():
        if "8787" not in line or "LISTENING" not in line.upper():
            continue
        parts = line.split()
        if not parts:
            continue
        try:
            pid = int(parts[-1])
        except ValueError:
            continue
        if pid > 0 and pid not in found:
            found.append(pid)
    return found


def stop() -> int:
    n = 0
    for pid in pids_on_8787():
        subprocess.run(
            ["taskkill", "/F", "/PID", str(pid)],
            creationflags=0x08000000,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        n += 1
    return n


if __name__ == "__main__":
    stop()
    sys.exit(0)
