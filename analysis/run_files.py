"""Helpers shared by the analysis scripts: the files of a run folder (the --outDir of one run, as the
scripts in scripts/ create them), its --scale and its relocation times."""
import glob
import os
import re


def find(folder, pattern):
    files = sorted(glob.glob(os.path.join(folder, pattern)))
    if not files:
        raise SystemExit(f"{folder}: no {pattern}")
    return files[0]


def queue_file(folder):
    return find(folder, "queue_stats/experiment4/queue_statisticsS*.csv")


def packet_file(folder):
    return find(folder, "packet_stats/experiment4/packet_statisticsS*.txt")


def scale(folder, default=1):
    """--scale of the run, from command.txt (written by scripts/common.sh)."""
    path = os.path.join(folder, "command.txt")
    if os.path.exists(path):
        m = re.search(r"--scale=(\d+(?:\.\d+)?)", open(path).read())
        if m:
            return float(m.group(1))
    return default


def switch_times(folder):
    """Relocation start times {'UP': [...], 'DOWN': [...]} from std_out.txt ('t=...s FIRE ring-UP/DOWN')."""
    out = {"UP": [], "DOWN": []}
    path = os.path.join(folder, "std_out.txt")
    if os.path.exists(path):
        for line in open(path, errors="replace"):
            m = re.search(r"t=([0-9.]+)s\s+FIRE ring-(UP|DOWN)", line)
            if m:
                out[m.group(2)].append(float(m.group(1)))
    return {k: sorted(set(v)) for k, v in out.items()}
