# -*- coding: utf-8 -*-
"""媒体文件下载与 durl 分段合并。

支持：
- 断点续传（服务器返回 206 时追加写 .part 文件）；
- 主地址失败后自动尝试 backupUrl；
- 大文件进度条；
- durl 多分段先用 ffmpeg concat 合并，失败后退化为二进制拼接。
"""

from __future__ import annotations

import os
import shutil
import sys
import time
from typing import Any

from .errors import BiliError, FfmpegError
from .ffmpeg_utils import run_ffmpeg
from .http_client import HttpClient
from .i18n import t
from .models import Stream, media_urls
from .utils import human_size, to_int


def _download_one(
    client: HttpClient,
    url: str,
    dest: str,
    label: str,
    show_progress: bool = True,
) -> None:
    """下载单个 URL 到 dest，先写 dest.part 再原子替换。"""
    part = dest + ".part"
    existing = os.path.getsize(part) if os.path.exists(part) else 0
    headers: dict[str, str] = {}
    if existing:
        headers["Range"] = f"bytes={existing}-"

    resp = client._open(url, referer=True, extra_headers=headers, timeout=60)
    try:
        status = getattr(resp, "status", 200)
        content_length = to_int(resp.headers.get("Content-Length")) or 0

        # 服务器支持 Range 才追加，否则从头覆盖。
        if status != 206:
            existing = 0
            mode = "wb"
        else:
            mode = "ab"

        total = existing + content_length if content_length else 0
        done = existing
        last_report = 0.0

        with open(part, mode) as file_obj:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                file_obj.write(chunk)
                done += len(chunk)

                now = time.monotonic()
                if show_progress and (now - last_report >= 0.2 or (total and done >= total)):
                    last_report = now
                    if total:
                        percent = min(100.0, done * 100.0 / total)
                        sys.stderr.write(
                            f"\r  {label}: {percent:5.1f}% "
                            f"({human_size(done)}/{human_size(total)})"
                        )
                    else:
                        sys.stderr.write(f"\r  {label}: {human_size(done)}")
                    sys.stderr.flush()

        if show_progress:
            sys.stderr.write("\n")
            sys.stderr.flush()
    finally:
        resp.close()

    if not os.path.exists(part) or os.path.getsize(part) == 0:
        raise BiliError(t("download.empty_content", url=url))
    os.replace(part, dest)


def download_stream(
    client: HttpClient,
    stream: Stream,
    dest: str,
    label: str,
    show_progress: bool = True,
) -> None:
    """下载一路流，按“主地址 -> 备用地址”的顺序尝试。"""
    urls = [stream.url] + stream.backup_urls
    errors: list[str] = []

    for url in urls:
        try:
            _download_one(client, url, dest, label, show_progress=show_progress)
            return
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
            # 0 字节的 .part 没有续传价值，直接删除。
            part = dest + ".part"
            if os.path.exists(part) and os.path.getsize(part) == 0:
                try:
                    os.remove(part)
                except OSError:
                    pass

    raise BiliError(t(
        "download.failed",
        label=label,
        errors="\n  ".join(errors[-3:]),
    ))


def download_durl(
    client: HttpClient,
    data: dict[str, Any],
    tmpdir: str,
    label: str,
    show_progress: bool = True,
    ffmpeg: str = "ffmpeg",
) -> str:
    """下载 durl 合并流；若有多段则合并成一个文件后返回路径。"""
    segments = data.get("durl") or []
    if not segments:
        raise BiliError(t("download.durl_no_url"))

    parts: list[str] = []
    for index, segment in enumerate(segments, start=1):
        urls = media_urls(segment)
        if not urls:
            continue
        dest = os.path.join(tmpdir, f"durl_{index:03d}.bin")
        segment_label = (
            label if len(segments) == 1
            else t(
                "download.segment",
                label=label, index=index, total=len(segments),
            )
        )
        stream = Stream(kind="durl", item=segment, url=urls[0])
        download_stream(
            client, stream, dest, segment_label,
            show_progress=show_progress,
        )
        parts.append(dest)

    if not parts:
        raise BiliError(t("download.durl_empty"))
    if len(parts) == 1:
        return parts[0]

    # 优先使用 ffmpeg concat，能正确处理 FLV/MP4 分段。
    list_file = os.path.join(tmpdir, "durl_concat.txt")
    with open(list_file, "w", encoding="utf-8") as file_obj:
        for part in parts:
            escaped = part.replace("'", "'\\''")
            file_obj.write(f"file '{escaped}'\n")

    combined = os.path.join(tmpdir, "durl_combined.bin")
    cmd = [
        ffmpeg, "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", list_file,
        "-c", "copy", combined,
    ]
    try:
        run_ffmpeg(cmd)
        return combined
    except FfmpegError:
        # 有些片段本身可直接字节拼接（FLV/TS），作为最后兜底。
        with open(combined, "wb") as out:
            for part in parts:
                with open(part, "rb") as inp:
                    shutil.copyfileobj(inp, out, length=1024 * 1024)
        return combined
