"""Joins the raw demo recordings into one MP4 (1440x900, H.264 + AAC).

Usage: python scripts/edit_demo.py raw_dir out.mp4 [guide_voice.wav]

Lender scenes play a little faster, the borrower's live walkaround plays in real time inside a phone frame with
the guide's real voice, and the analysis wait is shown sped up instead of being cut.
"""
from __future__ import annotations

import json
import subprocess
import sys
import wave
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageChops, ImageDraw

FF = imageio_ffmpeg.get_ffmpeg_exe()
RAW, OUT = Path(sys.argv[1]), Path(sys.argv[2])
VOICE = Path(sys.argv[3]) if len(sys.argv) > 3 else None
BRAW = Path(sys.argv[4]) if len(sys.argv) > 4 else RAW  # borrower scenes may come from a separate take
W, H, NAVY = 1440, 900, (14, 26, 43)
LENDER_SPEED = 1.45
WAIT_SECONDS = 4.0
RATE = 24000


def longest(folder: Path) -> Path:
    return max(folder.glob("*.webm"), key=lambda f: f.stat().st_size)


def phone_frame(path: Path) -> tuple[int, int, int, int]:
    """Navy canvas with a phone bezel and a transparent screen hole. Returns the screen box."""
    sh = 860
    sw = round(390 * sh / 844 / 2) * 2
    x0, y0 = (W - sw) // 2, (H - sh) // 2
    img = Image.new("RGBA", (W, H), NAVY + (255,))
    d = ImageDraw.Draw(img)
    b = 13
    d.rounded_rectangle((x0 - b - 3, y0 - b - 3, x0 + sw + b + 3, y0 + sh + b + 3), radius=62, fill=(48, 58, 74, 255))
    d.rounded_rectangle((x0 - b, y0 - b, x0 + sw + b, y0 + sh + b), radius=58, fill=(6, 9, 14, 255))
    hole = Image.new("L", (W, H), 0)
    ImageDraw.Draw(hole).rounded_rectangle((x0, y0, x0 + sw, y0 + sh), radius=44, fill=255)
    img.putalpha(ImageChops.invert(hole))
    img.save(path)
    return x0, y0, sw, sh


t = json.loads((RAW / "timeline.json").read_text())
tb = json.loads((BRAW / "timeline.json").read_text())
lender, phone = longest(RAW / "lender"), longest(BRAW / "borrower")
lo, bo = t["lender_start"], tb["borrower_start"]
live = "borrower_live" in tb
up = tb["borrower_uploading"] - bo + 2.0
wait_end = tb["borrower_result"] - bo - 0.5

segments = [  # (source, start, end, speed)
    ("L", 0.0, t["lender_link_ready"] - lo + 0.4, LENDER_SPEED),
    ("B", 0.3, up, 1.0),
    ("B", up, wait_end, max(1.0, (wait_end - up) / WAIT_SECONDS)),
    ("B", wait_end, tb["borrower_end"] - bo, 1.0),
    ("L", t["lender_review_start"] - lo + 0.3, t["lender_end"] - lo, LENDER_SPEED),
]

frame_png = RAW / "phone_frame.png"
x0, y0, sw, sh = phone_frame(frame_png)


def run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(chr(10).join(r.stderr.splitlines()[-25:]))


# Pass 1: the borrower scenes, joined, then placed once inside the phone frame.
b_segs = [s for s in segments if s[0] == "B"]
parts = [f"[0:v]split={len(b_segs)}" + "".join(f"[b{k}]" for k in range(len(b_segs)))]
for k, (_, a, b, sp) in enumerate(b_segs):
    parts.append(f"[b{k}]trim=start={a:.2f}:end={b:.2f},setpts=(PTS-STARTPTS)/{sp:.4f},fps=30[c{k}]")
parts.append("".join(f"[c{k}]" for k in range(len(b_segs))) + f"concat=n={len(b_segs)}:v=1:a=0[bc]")
parts.append(f"[bc]scale={sw}:{sh},setsar=1,pad={W}:{H}:{x0}:{y0}:color=0x0e1a2b[bp]")
parts.append("[bp][1:v]overlay=0:0:shortest=1,format=yuv420p[v]")
phone_mp4 = RAW / "phone_part.mp4"
run([FF, "-y", "-i", str(phone), "-loop", "1", "-i", str(frame_png), "-filter_complex", ";".join(parts),
     "-map", "[v]", "-c:v", "libx264", "-preset", "medium", "-crf", "18", str(phone_mp4)])

# Pass 2: lender scene, phone part, lender scene.
l_segs = [s for s in segments if s[0] == "L"]
graph = ";".join([
    "[0:v]split=2[l0][l1]",
    f"[l0]trim=start={l_segs[0][1]:.2f}:end={l_segs[0][2]:.2f},setpts=(PTS-STARTPTS)/{LENDER_SPEED},scale={W}:{H},setsar=1,fps=30,format=yuv420p[s0]",
    "[1:v]setpts=PTS-STARTPTS,setsar=1,fps=30,format=yuv420p[s1]",
    f"[l1]trim=start={l_segs[1][1]:.2f}:end={l_segs[1][2]:.2f},setpts=(PTS-STARTPTS)/{LENDER_SPEED},scale={W}:{H},setsar=1,fps=30,format=yuv420p[s2]",
    "[s0][s1][s2]concat=n=3:v=1:a=0[v]",
])

# Soundtrack: silence, plus the guide's real voice under the live walkaround, placed where the phone played it.
durations = [(b - a) / sp for _, a, b, sp in segments]
total = sum(durations)
track = np.zeros(int(total * RATE) + RATE, dtype=np.int16)
if VOICE and live:
    meta = json.loads(VOICE.with_suffix(".json").read_text())
    with wave.open(str(VOICE)) as w:
        voice = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    offset = meta["start_epoch"] - (tb["t0_epoch"] + bo)  # voice start, in borrower video time
    seg_a, seg_b = segments[1][1], segments[1][2]
    out0 = int(durations[0] * RATE)
    idx = np.arange(int((seg_b - seg_a) * RATE))
    src = ((seg_a - offset) * RATE + idx).astype(np.int64)
    ok = (src >= 0) & (src < len(voice))
    track[out0 + idx[ok]] = voice[src[ok]]
audio = RAW / "soundtrack.wav"
with wave.open(str(audio), "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(RATE)
    w.writeframes(track.tobytes())

run([FF, "-y", "-i", str(lender), "-i", str(phone_mp4), "-i", str(audio), "-filter_complex", graph,
     "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-c:a", "aac", "-b:a", "128k",
     "-shortest", "-movflags", "+faststart", str(OUT)])
print(f"wrote {OUT}  about {total:.0f} s")
