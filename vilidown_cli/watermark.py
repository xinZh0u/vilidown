# -*- coding: utf-8 -*-
"""右上角默认水印检测与去除。

B 站默认水印通常位于画面右上角，内容是 UP 主名称 + bilibili 标识。
本项目不引入 OpenCV/PyTorch，而是用 ffmpeg 抽取少量低分辨率帧，
在纯 Python 中分析：

1. 多帧中持续出现的边缘（水印文字/Logo）
2. 边缘附近的时间稳定性
3. 区域是否靠近右上角、尺寸和宽高比是否合理

检测到后得到矩形，再交给 ffmpeg 的 ``delogo`` 滤镜处理。
"""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from typing import Any

# 检测参数
SEARCH_LEFT_RATIO = 0.55       # 只分析画面右侧 45%
SEARCH_TOP_RATIO = 0.15        # 只分析顶部 15%
FRAME_WIDTH = 480              # 抽帧缩放宽度
FRAME_LIMIT = 30               # 最多分析 30 帧
FRAME_INTERVAL_SECONDS = 0.5   # 大约每 0.5 秒抽一帧
EDGE_THRESHOLD = 24            # 亮度梯度阈值
PERSIST_THRESHOLD = 0.45       # 边缘至少出现在多少比例的帧中
BRIGHTNESS_EXCESS_THRESHOLD = 4  # 比 5x5 局部均值亮多少才算水印像素
CONFIDENCE_THRESHOLD = 0.55    # 低于此值视为未检测到


class WatermarkError(Exception):
    """水印检测失败。"""


@dataclass
class WatermarkBox:
    x: int
    y: int
    w: int
    h: int
    confidence: float = 1.0


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def probe_dimensions(ffmpeg: str, video_path: str) -> tuple[int, int]:
    """获取视频原始宽高，优先用 ffprobe，失败时解析 ffmpeg 输出。"""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        sibling = os.path.join(os.path.dirname(ffmpeg) or ".", "ffprobe")
        if os.path.isfile(sibling):
            ffprobe = sibling

    if ffprobe:
        proc = _run([
            ffprobe, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height", "-of", "csv=p=0",
            video_path,
        ])
        if proc.returncode == 0:
            match = re.search(r"(\d+)\s*,\s*(\d+)", proc.stdout)
            if match:
                return int(match.group(1)), int(match.group(2))

    # 没有 ffprobe 时，用 ffmpeg 解码一帧并从日志里抓分辨率。
    proc = _run([
        ffmpeg, "-hide_banner", "-i", video_path,
        "-frames:v", "1", "-f", "null", "-",
    ])
    match = re.search(r"(\d{2,5})x(\d{2,5})", proc.stderr or "")
    if match:
        return int(match.group(1)), int(match.group(2))
    raise WatermarkError("无法获取视频分辨率")


def _next_token(data: bytes, index: int) -> tuple[bytes, int]:
    while index < len(data) and data[index] in b" \t\r\n":
        index += 1
    start = index
    while index < len(data) and data[index] not in b" \t\r\n":
        index += 1
    return data[start:index], index


def _read_ppm(path: str) -> tuple[int, int, bytes]:
    """读取 ffmpeg 输出的 P6 PPM。"""
    with open(path, "rb") as file_obj:
        data = file_obj.read()

    if not data.startswith(b"P6"):
        raise WatermarkError(f"不是 PPM 文件: {path}")

    index = 2
    tokens: list[bytes] = []
    while len(tokens) < 3:
        token, index = _next_token(data, index)
        if not token:
            raise WatermarkError(f"PPM 头部不完整: {path}")
        if token.startswith(b"#"):
            while index < len(data) and data[index] not in b"\r\n":
                index += 1
            continue
        tokens.append(token)

    width, height, maxval = (int(token) for token in tokens)
    if maxval > 255:
        raise WatermarkError("不支持 16 位 PPM")
    if index < len(data) and data[index:index + 2] == b"\r\n":
        index += 2
    elif index < len(data) and data[index] in b" \t\r\n":
        index += 1

    expected = width * height * 3
    pixels = data[index:index + expected]
    if len(pixels) != expected:
        raise WatermarkError(f"PPM 像素数据不完整: {path}")
    return width, height, pixels


def _extract_frames(ffmpeg: str, video_path: str, tmpdir: str) -> tuple[int, int, list[bytes]]:
    pattern = os.path.join(tmpdir, "wm_%03d.ppm")
    cmd = [
        ffmpeg, "-v", "error", "-nostdin", "-i", video_path,
        "-t", "15", "-an", "-sn",
        "-vf", f"fps={1.0 / FRAME_INTERVAL_SECONDS:g},scale={FRAME_WIDTH}:-2",
        "-frames:v", str(FRAME_LIMIT),
        "-pix_fmt", "rgb24",
        pattern,
    ]
    proc = _run(cmd)
    if proc.returncode != 0:
        raise WatermarkError((proc.stderr or proc.stdout or "ffmpeg 抽帧失败").strip())

    paths = sorted(
        os.path.join(tmpdir, name)
        for name in os.listdir(tmpdir)
        if name.startswith("wm_") and name.endswith(".ppm")
    )
    if not paths:
        raise WatermarkError("没有抽取到用于检测的帧")

    frames: list[bytes] = []
    width = height = 0
    for path in paths:
        width, height, pixels = _read_ppm(path)
        frames.append(pixels)
    return width, height, frames


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _analyze_frames(
    frames: list[bytes],
    frame_width: int,
    frame_height: int,
) -> tuple[WatermarkBox | None, dict[str, Any]]:
    """分析抽帧，返回相对原始帧的候选矩形和调试指标。"""
    if not frames:
        return None, {}

    frame_count = len(frames)
    sx = int(frame_width * SEARCH_LEFT_RATIO)
    ex = frame_width
    sy = 0
    ey = max(8, int(frame_height * SEARCH_TOP_RATIO))
    rw = ex - sx
    rh = ey - sy
    if rw < 20 or rh < 8:
        return None, {}

    size = rw * rh
    lum_sum = [0] * size
    lum_sq = [0] * size
    edge_counts = [0] * size
    excess_sum = [0.0] * size
    bright_counts = [0] * size

    for pixels in frames:
        lum = [0] * size
        for y in range(rh):
            row = ((sy + y) * frame_width + sx) * 3
            offset = y * rw
            for x in range(rw):
                idx = row + x * 3
                r = pixels[idx]
                g = pixels[idx + 1]
                b = pixels[idx + 2]
                # 快速亮度：0.299R + 0.587G + 0.114B
                value = (r * 77 + g * 150 + b * 29) >> 8
                lum[offset + x] = value
                lum_sum[offset + x] += value
                lum_sq[offset + x] += value * value

        # 用积分图快速计算 5x5 局部均值，突出“比周围更亮”的文字/Logo。
        integral = [0] * ((rw + 1) * (rh + 1))
        for y in range(rh):
            row_sum = 0
            base = (y + 1) * (rw + 1)
            prev = y * (rw + 1)
            src = y * rw
            for x in range(rw):
                row_sum += lum[src + x]
                integral[base + x + 1] = integral[prev + x + 1] + row_sum

        for y in range(2, rh - 2):
            base = y * rw
            for x in range(2, rw - 2):
                idx = base + x
                x0, x1 = x - 2, x + 3
                y0, y1 = y - 2, y + 3
                total = (
                    integral[y1 * (rw + 1) + x1]
                    - integral[y0 * (rw + 1) + x1]
                    - integral[y1 * (rw + 1) + x0]
                    + integral[y0 * (rw + 1) + x0]
                )
                excess = lum[idx] - total / 25.0
                excess_sum[idx] += excess
                if excess >= BRIGHTNESS_EXCESS_THRESHOLD:
                    bright_counts[idx] += 1

        # 简单梯度，检测文字/Logo 边缘。
        for y in range(1, rh - 1):
            base = y * rw
            for x in range(1, rw - 1):
                idx = base + x
                horizontal = abs(lum[idx - 1] - lum[idx + 1])
                vertical = abs(lum[idx - rw] - lum[idx + rw])
                if horizontal >= EDGE_THRESHOLD or vertical >= EDGE_THRESHOLD:
                    edge_counts[idx] += 1

    mask = bytearray(size)
    stability_map = [0.0] * size
    for idx in range(size):
        persist = edge_counts[idx] / frame_count
        mean = lum_sum[idx] / frame_count
        mean_excess = excess_sum[idx] / frame_count
        bright_ratio = bright_counts[idx] / frame_count
        variance = max(0.0, lum_sq[idx] / frame_count - mean * mean)
        std = math.sqrt(variance)
        stability = _clamp(1.0 - std / 70.0)
        stability_map[idx] = stability
        # 同时要求边缘持续、且该像素比周围更亮，避免把普通背景纹理当成水印。
        if (
            persist >= PERSIST_THRESHOLD
            and mean >= 40
            and (mean_excess >= 3.0 or bright_ratio >= 0.30)
        ):
            mask[idx] = 1

    # 先用最右侧区域的边缘确定水印所在的水平条带。
    # 只看右边缘可以避免左侧背景把条带撑得过高。
    right_start = max(0, int(frame_width * 0.72) - sx)
    row_scores = [0] * rh
    for y in range(rh):
        base = y * rw
        row_scores[y] = sum(mask[base + right_start:base + rw])
    smoothed_rows = [
        (
            row_scores[max(0, y - 1)]
            + row_scores[y] * 2
            + row_scores[min(rh - 1, y + 1)]
        ) / 4.0
        for y in range(rh)
    ]

    peak_y = max(range(rh), key=lambda y: smoothed_rows[y])
    peak_score = smoothed_rows[peak_y]
    if peak_score < 2:
        return None, {
            "frames": frame_count,
            "reason": "no persistent edge band",
            "peak": peak_score,
        }

    band_threshold = max(1.5, peak_score * 0.25)
    top = peak_y
    while top > 0 and smoothed_rows[top - 1] >= band_threshold:
        top -= 1
    bottom = peak_y
    while bottom + 1 < rh and smoothed_rows[bottom + 1] >= band_threshold:
        bottom += 1
    band_height = bottom - top + 1
    if band_height < 3 or band_height > rh * 0.80:
        return None, {
            "frames": frame_count,
            "reason": "band too large or too small",
            "band_height": band_height,
        }

    # 在条带内按列寻找水印。水印是右对齐的，所以先找最右侧的强列，
    # 再向左扫描，直到遇到一段持续空白。这样可以把左侧背景纹理排除掉。
    col_scores = [0] * rw
    for y in range(top, bottom + 1):
        base = y * rw
        for x in range(rw):
            if mask[base + x]:
                col_scores[x] += 1

    smooth_cols = [
        sum(col_scores[max(0, x - 2):min(rw, x + 3)])
        / max(1, min(rw, x + 3) - max(0, x - 2))
        for x in range(rw)
    ]
    strong_threshold = max(3.0, band_height * 0.18)
    # 只从画面右侧 28% 开始找左边界，避免把左侧背景纹理并进水印框。
    # UP 主名称特别长时可以手动使用 --watermark-box 覆盖。
    search_left = max(0, int(frame_width * 0.72) - sx)

    right: int | None = None
    for x in range(rw - 1, search_left - 1, -1):
        if smooth_cols[x] >= strong_threshold:
            right = x
            break
    if right is None:
        return None, {
            "frames": frame_count,
            "reason": "no right-edge cluster",
            "band": (top, bottom),
        }

    left = right
    for x in range(search_left, right + 1):
        if smooth_cols[x] >= strong_threshold:
            left = x
            break

    width = right - left + 1
    if width < max(8, int(rw * 0.08)) or width > rw * 0.95:
        return None, {
            "frames": frame_count,
            "reason": "candidate width invalid",
            "band": (top, bottom),
            "run": (left, right),
        }

    pad = 3
    box_left = max(0, sx + left - pad)
    box_top = max(0, top - pad)
    box_right = min(frame_width, sx + right + 1 + pad)
    box_bottom = min(frame_height, bottom + 1 + pad)
    box_w = max(1, box_right - box_left)
    box_h = max(1, box_bottom - box_top)

    mask_count = 0
    stability_sum = 0.0
    for y in range(max(0, box_top), min(frame_height, box_bottom)):
        local_y = y - sy
        if not (0 <= local_y < rh):
            continue
        base = local_y * rw
        for x in range(max(sx, box_left), min(frame_width, box_right)):
            local_x = x - sx
            if 0 <= local_x < rw:
                idx = base + local_x
                mask_count += mask[idx]
                stability_sum += stability_map[idx]

    area = max(1, box_w * box_h)
    edge_density = mask_count / area
    stability = stability_sum / area

    right_edge_ratio = (box_left + box_w) / frame_width
    top_ratio = box_top / frame_height
    position_score = (
        0.7 * _clamp((right_edge_ratio - 0.70) / 0.25)
        + 0.3 * _clamp(1.0 - top_ratio / 0.15)
    )

    aspect = box_w / max(1, box_h)
    if 2.0 <= aspect <= 8.0:
        aspect_score = 1.0
    else:
        aspect_score = _clamp(
            1.0 - min(abs(aspect - 2.0), abs(aspect - 8.0)) / 8.0
        )
    width_ratio = box_w / frame_width
    height_ratio = box_h / frame_height
    size_ok = 0.05 <= width_ratio <= 0.45 and 0.015 <= height_ratio <= 0.18
    shape_score = 0.5 * aspect_score + (0.5 if size_ok else 0.1)

    confidence = (
        0.45 * _clamp(edge_density / 0.18)
        + 0.25 * stability
        + 0.15 * position_score
        + 0.15 * shape_score
    )
    confidence = round(_clamp(confidence), 4)

    metrics = {
        "frames": frame_count,
        "frame_size": (frame_width, frame_height),
        "run": (left, right),
        "band": (top, bottom),
        "box_scaled": (box_left, box_top, box_w, box_h),
        "edge_density": round(edge_density, 4),
        "stability": round(stability, 4),
        "position": round(position_score, 4),
        "shape": round(shape_score, 4),
        "aspect": round(aspect, 2),
        "confidence": confidence,
    }
    box = WatermarkBox(box_left, box_top, box_w, box_h, confidence)
    return box, metrics


def detect_watermark(
    ffmpeg: str,
    video_path: str,
    width: int | None = None,
    height: int | None = None,
    debug: bool = False,
) -> WatermarkBox | None:
    """检测视频右上角水印；返回原始帧坐标下的矩形。"""
    if width is None or height is None:
        width, height = probe_dimensions(ffmpeg, video_path)

    with tempfile.TemporaryDirectory(prefix="vilidown-wm-") as tmpdir:
        frame_width, frame_height, frames = _extract_frames(ffmpeg, video_path, tmpdir)

    box, metrics = _analyze_frames(frames, frame_width, frame_height)
    if debug:
        print(f"[watermark-debug] {metrics}")
    if box is None:
        return None

    scale_x = width / frame_width
    scale_y = height / frame_height
    result = WatermarkBox(
        x=round(box.x * scale_x),
        y=round(box.y * scale_y),
        w=max(1, round(box.w * scale_x)),
        h=max(1, round(box.h * scale_y)),
        confidence=box.confidence,
    )
    return clamp_box(result, width, height)


def parse_manual_box(value: str) -> WatermarkBox:
    """解析 ``X,Y,W,H`` 形式的手动水印区域。"""
    parts = re.split(r"[,，:：\s]+", (value or "").strip())
    if len(parts) != 4 or not all(part.isdigit() for part in parts):
        raise ValueError(value)
    x, y, w, h = (int(part) for part in parts)
    if w <= 0 or h <= 0:
        raise ValueError(value)
    return WatermarkBox(x=x, y=y, w=w, h=h, confidence=1.0)


def clamp_box(box: WatermarkBox, width: int, height: int) -> WatermarkBox:
    x = max(0, min(box.x, max(0, width - 1)))
    y = max(0, min(box.y, max(0, height - 1)))
    w = max(1, min(box.w, width - x))
    h = max(1, min(box.h, height - y))
    return WatermarkBox(x, y, w, h, box.confidence)


def delogo_filter(box: WatermarkBox, width: int, height: int) -> str:
    """生成 ffmpeg delogo 滤镜，并向外扩少量像素避免残留。"""
    pad = max(2, int(min(width, height) * 0.008))
    x = max(1, box.x - pad)
    y = max(1, box.y - pad)
    right = min(width - 1, box.x + box.w + pad)
    bottom = min(height - 1, box.y + box.h + pad)
    w = max(2, right - x)
    h = max(2, bottom - y)
    return f"delogo=x={x}:y={y}:w={w}:h={h}"


def save_preview(
    ffmpeg: str,
    video_path: str,
    box: WatermarkBox,
    out_path: str,
) -> None:
    """抽一帧并画出检测框，方便人工确认。"""
    parent = os.path.dirname(out_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    draw = (
        f"drawbox=x={box.x}:y={box.y}:w={box.w}:h={box.h}:"
        "color=red@0.9:t=4"
    )
    proc = _run([
        ffmpeg, "-y", "-v", "error", "-nostdin",
        "-ss", "1", "-i", video_path, "-frames:v", "1",
        "-vf", draw, out_path,
    ])
    if proc.returncode != 0:
        raise WatermarkError(
            (proc.stderr or proc.stdout or "生成水印预览图失败").strip()
        )
