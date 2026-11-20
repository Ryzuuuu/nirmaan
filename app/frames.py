from __future__ import annotations

import hashlib
import io
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import cv2
import numpy as np

from app.models import Quality


@dataclass
class SampledFrame:
    index: int
    timestamp_s: float
    timestamp_str: str  # MM:SS
    frame: np.ndarray
    mean_grey: float
    laplacian_var: float
    is_dark: bool
    is_blurry: bool

    def to_jpeg(self, quality: int = 80) -> bytes:
        return to_jpeg(self.frame, quality=quality)


def parse_ts(ts: str | float | int) -> float:
    """Parses MM:SS, HH:MM:SS, or seconds into float seconds."""
    if isinstance(ts, (int, float)):
        return float(ts)
    s = str(ts).strip()
    if not s:
        return 0.0
    parts = s.split(":")
    try:
        if len(parts) == 1:
            return float(parts[0])
        elif len(parts) == 2:
            return float(parts[0]) * 60.0 + float(parts[1])
        elif len(parts) >= 3:
            return float(parts[0]) * 3600.0 + float(parts[1]) * 60.0 + float(parts[2])
    except ValueError:
        return 0.0
    return 0.0


def format_ts(seconds: float) -> str:
    """Formats seconds into MM:SS string."""
    total_sec = max(0, int(round(seconds)))
    mins = total_sec // 60
    secs = total_sec % 60
    return f"{mins:02d}:{secs:02d}"


def to_jpeg(frame: np.ndarray, quality: int = 80) -> bytes:
    """Encodes a BGR OpenCV image array to JPEG bytes."""
    success, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not success:
        raise ValueError("Failed to encode frame to JPEG")
    return buf.tobytes()


def recompress(image_bytes: bytes, max_dim: int = 1280, quality: int = 80) -> bytes:
    """Resizes image so max dimension does not exceed max_dim and recompresses to JPEG."""
    nparr = np.frombuffer(image_bytes, np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    if img is None:
        return image_bytes

    h, w = img.shape[:2]
    if max(h, w) > max_dim:
        scale = max_dim / float(max(h, w))
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        img = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_AREA)

    return to_jpeg(img, quality=quality)


def label_frame(image_bytes: bytes, label: str, element: str = "") -> bytes:
    """Draws a local caption bar on an image using OpenCV as a fallback for annotation."""
    nparr = np.frombuffer(image_bytes, np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    if img is None:
        return image_bytes

    h, w = img.shape[:2]
    overlay = img.copy()

    # Draw bright orange rectangle box if element specified
    box_color = (0, 140, 255)  # BGR for bright orange
    margin_x = int(w * 0.15)
    margin_y = int(h * 0.20)
    cv2.rectangle(
        overlay,
        (margin_x, margin_y),
        (w - margin_x, h - margin_y),
        box_color,
        thickness=3,
    )

    # Caption bar at bottom
    bar_h = max(40, int(h * 0.08))
    cv2.rectangle(overlay, (0, h - bar_h), (w, h), (0, 0, 0), -1)

    # Blend overlay with original for slight transparency
    cv2.addWeighted(overlay, 0.85, img, 0.15, 0, img)

    # Put text
    text = label or element or "Identified Element"
    font = cv2.FONT_HERSHEY_SIMPLEX
    font_scale = max(0.5, bar_h / 65.0)
    thickness = max(1, int(font_scale * 2))
    cv2.putText(
        img,
        text,
        (15, h - int(bar_h * 0.3)),
        font,
        font_scale,
        (255, 255, 255),
        thickness,
        cv2.LINE_AA,
    )

    return to_jpeg(img, quality=80)


def local_embedding(image_bytes: bytes, dims: int = 768) -> list[float]:
    """Generates a deterministic 768-dim normalized embedding for MockAI."""
    h = hashlib.sha256(image_bytes).digest()
    nparr = np.frombuffer(image_bytes, np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_GRAYSCALE)

    if img is not None:
        small = cv2.resize(img, (24, 24)).flatten()  # 576 floats
        stats = [float(np.mean(img)), float(np.std(img))]
    else:
        small = np.zeros(576, dtype=np.float32)
        stats = [0.0, 0.0]

    # Combine seed and visual stats
    raw = []
    seed_ints = list(h)
    for i in range(dims):
        s_val = float(seed_ints[i % len(seed_ints)]) / 255.0
        v_val = float(small[i % len(small)]) / 255.0 if len(small) > 0 else 0.0
        st_val = stats[i % len(stats)] / 255.0
        raw.append(s_val * 0.5 + v_val * 0.3 + st_val * 0.2)

    norm = math.sqrt(sum(x * x for x in raw))
    if norm == 0.0:
        return [0.0] * dims
    return [x / norm for x in raw]


def sample_video(
    video_path: Path | str, target_fps: float = 1.0
) -> tuple[list[SampledFrame], Quality]:
    """Samples frames from a video file at 1 frame per second.
    Handles browser WebM videos that lack duration metadata by trusting frame timestamps.
    """
    path_str = str(video_path)
    cap = cv2.VideoCapture(path_str)
    if not cap.isOpened():
        raise ValueError(f"Could not open video file: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS)
    if fps <= 0 or math.isnan(fps):
        fps = 30.0

    frames: list[SampledFrame] = []
    last_sampled_sec = -1.0
    frame_idx = 0
    max_duration = 0.0

    dark_count = 0
    blurry_count = 0

    while True:
        ret, frame = cap.read()
        if not ret or frame is None:
            break

        pos_ms = cap.get(cv2.CAP_PROP_POS_MSEC)
        if pos_ms > 0:
            ts_s = pos_ms / 1000.0
        else:
            ts_s = frame_idx / fps

        if ts_s > max_duration:
            max_duration = ts_s

        # Sample if 1s elapsed since last sample or first frame
        if last_sampled_sec < 0 or ts_s >= last_sampled_sec + (1.0 / target_fps) - 0.05:
            last_sampled_sec = ts_s

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            mean_grey = float(np.mean(gray))
            lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())

            is_dark = mean_grey < 45.0
            is_blurry = lap_var < 40.0

            if is_dark:
                dark_count += 1
            if is_blurry:
                blurry_count += 1

            sampled = SampledFrame(
                index=len(frames),
                timestamp_s=round(ts_s, 2),
                timestamp_str=format_ts(ts_s),
                frame=frame.copy(),
                mean_grey=round(mean_grey, 2),
                laplacian_var=round(lap_var, 2),
                is_dark=is_dark,
                is_blurry=is_blurry,
            )
            frames.append(sampled)

        frame_idx += 1

    cap.release()

    total_sampled = len(frames)
    dark_ratio = (dark_count / total_sampled) if total_sampled > 0 else 0.0
    blurry_ratio = (blurry_count / total_sampled) if total_sampled > 0 else 0.0

    quality = Quality(
        duration_s=round(max_duration, 1),
        frames_sampled=total_sampled,
        dark_ratio=round(dark_ratio, 3),
        blurry_ratio=round(blurry_ratio, 3),
    )
    return frames, quality


def select_keyframes(frames: list[SampledFrame], count: int = 6) -> list[SampledFrame]:
    """Selects evenly distributed representative keyframes from sampled frames."""
    if not frames:
        return []
    if len(frames) <= count:
        return list(frames)

    # Distribute evenly across video timeline
    indices = [int(round(i * (len(frames) - 1) / (count - 1))) for i in range(count)]
    # Filter to avoid duplicate indices
    seen = set()
    result = []
    for idx in indices:
        if idx not in seen and 0 <= idx < len(frames):
            seen.add(idx)
            result.append(frames[idx])

    # If count not reached, fill in from remaining non-dark non-blurry
    if len(result) < count:
        for f in frames:
            if f.index not in seen:
                seen.add(f.index)
                result.append(f)
                if len(result) == count:
                    break

    result.sort(key=lambda f: f.timestamp_s)
    return result


def select_sceptic_stills(frames: list[SampledFrame], count: int = 4) -> list[bytes]:
    """Selects 4 full-resolution JPEG stills for sceptic analysis."""
    keyframes = select_keyframes(frames, count=count)
    return [to_jpeg(kf.frame, quality=90) for kf in keyframes]


def nearest_frame(
    frames: Sequence[SampledFrame], timestamp: str | float | int
) -> SampledFrame | None:
    """Finds the nearest sampled frame for a given timestamp."""
    if not frames:
        return None
    target_s = parse_ts(timestamp)
    return min(frames, key=lambda f: abs(f.timestamp_s - target_s))

