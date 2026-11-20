"""Joins the raw demo recordings into one MP4 (1440x900, H.264), cutting the waiting time.

Usage: python scripts/edit_demo.py raw_dir out.mp4 [speed]
speed > 1 plays the whole video slightly faster to stay under three minutes.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg

FF = imageio_ffmpeg.get_ffmpeg_exe()
RAW, OUT = Path(sys.argv[1]), Path(sys.argv[2])
SPEED = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
NAVY = "0x0e1a2b"


def longest(folder: Path) -> Path:
    return max(folder.glob("*.webm"), key=lambda f: f.stat().st_size)


t = json.loads((RAW / "timeline.json").read_text())
lender, phone = longest(RAW / "lender"), longest(RAW / "borrower")
lo, bo = t["lender_start"], t["borrower_start"]

segments = [
    ("L", 0.0, t["lender_link_ready"] - lo + 0.4),
    ("B", 0.3, t["borrower_waiting"] - bo + 3.0),
    ("B", t["borrower_result"] - bo - 0.5, t["borrower_end"] - bo),
    ("L", t["lender_review_start"] - lo + 0.3, t["lender_end"] - lo),
]

n_l = sum(1 for s in segments if s[0] == "L")
n_b = len(segments) - n_l
parts = [f"[0:v]split={n_l}" + "".join(f"[l{k}]" for k in range(n_l)),
         f"[1:v]split={n_b}" + "".join(f"[b{k}]" for k in range(n_b))]
used = {"L": 0, "B": 0}
for i, (src, a, b) in enumerate(segments):
    inp = f"l{used['L']}" if src == "L" else f"b{used['B']}"
    used[src] += 1
    chain = f"[{inp}]trim=start={a:.2f}:end={b:.2f},setpts=PTS-STARTPTS"
    if src == "B":
        chain += f",scale=-2:860,pad=1440:900:(ow-iw)/2:(oh-ih)/2:color={NAVY}"
    else:
        chain += ",scale=1440:900"
    chain += f",setsar=1,fps=30,format=yuv420p[s{i}]"
    parts.append(chain)
concat = "".join(f"[s{i}]" for i in range(len(segments))) + f"concat=n={len(segments)}:v=1:a=0[cat]"
speed = f";[cat]setpts=PTS/{SPEED}[v]" if SPEED != 1.0 else ";[cat]null[v]"
graph = ";".join(parts) + ";" + concat + speed

cmd = [FF, "-y", "-i", str(lender), "-i", str(phone), "-filter_complex", graph, "-map", "[v]",
       "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-movflags", "+faststart", str(OUT)]
r = subprocess.run(cmd, capture_output=True, text=True)
if r.returncode:
    sys.exit(r.stderr[-1500:])
total = sum(b - a for _, a, b in segments) / SPEED
print(f"wrote {OUT}  about {total:.0f} s")
