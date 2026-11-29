# -*- coding: utf-8 -*-
"""输出文件名处理。

核心规则来自 README：
- ``-o`` 里的 ``*`` 替换为视频名 / 分 P 名；
- 根据扩展名判断输出是音频还是视频；
- 多 P 且用户没有写 ``*`` 时自动加 ``_pN`` 防止互相覆盖。
"""

from __future__ import annotations

import os
import re

from .config import AUDIO_EXTS, VIDEO_EXTS


def sanitize_name(name: str, limit: int = 160) -> str:
    """去掉文件名中跨平台不允许的字符，并限制长度。"""
    name = re.sub(r"[\x00-\x1f\x7f<>:\"/\\|?*]", "_", name or "")
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        name = "video"
    if len(name) > limit:
        name = name[: limit].rstrip(" .")
    return name or "video"


def classify_output(pattern: str) -> tuple[str, str]:
    """根据 -o 的扩展名返回 (audio/video, 扩展名)。"""
    ext = os.path.splitext(pattern)[1].lower()
    if ext in AUDIO_EXTS:
        return "audio", ext
    if ext in VIDEO_EXTS:
        return "video", ext
    if ext:
        # 未知扩展名交给 ffmpeg 决定容器，按视频流程处理。
        return "video", ext
    return "video", ".mp4"


def make_output_path(
    pattern: str,
    name: str,
    index: int,
    total: int,
    default_ext: str,
    page_no: int | None = None,
) -> str:
    """把 -o 模板展开成绝对路径。"""
    if "*" in pattern:
        path = pattern.replace("*", sanitize_name(name))
    else:
        path = pattern

    root, ext = os.path.splitext(path)
    if not ext:
        ext = default_ext

    # 多 P 且模板里没有 * 时，用实际分 P 编号避免覆盖。
    if total > 1 and "*" not in pattern:
        path = f"{root}_p{page_no or index}{ext}"
    else:
        path = f"{root}{ext}"
    return os.path.abspath(path)


def dedupe_path(path: str, used: set[str]) -> str:
    """如果多个分 P 生成了同一个文件名，追加 (2)、(3)..."""
    if path not in used:
        used.add(path)
        return path

    root, ext = os.path.splitext(path)
    index = 2
    while f"{root} ({index}){ext}" in used:
        index += 1
    new_path = f"{root} ({index}){ext}"
    used.add(new_path)
    return new_path
