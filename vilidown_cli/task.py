# -*- coding: utf-8 -*-
"""单个分 P 的完整处理流程：取播放地址 -> 下载 -> 合并/转码 -> 落盘。

这里只做编排，具体网络、选流、ffmpeg 细节分别在各自模块中。
"""

from __future__ import annotations

import argparse
import os
import shutil
import tempfile

from .api import fetch_playurl
from .downloader import download_durl, download_stream
from .errors import BiliError
from .ffmpeg_utils import (
    build_audio_cmd,
    build_video_container_cmd,
    run_with_copy_fallback,
)
from .http_client import HttpClient
from .i18n import t
from .models import MediaInfo, Page
from .naming import dedupe_path, sanitize_name
from .quality import print_formats, select_audio, select_video
from .utils import is_none_spec


def process_page(
    client: HttpClient,
    ffmpeg: str,
    info: MediaInfo,
    page: Page,
    args: argparse.Namespace,
    output_kind: str,
    output_ext: str,
    out_path: str,
    show_progress: bool,
) -> None:
    """下载并输出一个分 P。"""
    data = fetch_playurl(client, page)

    # --list-formats 只打印信息，不下载。
    if args.list_formats:
        print_formats(info, page, data)
        return

    requested_video = not is_none_spec(args.video)
    requested_audio = not is_none_spec(args.audio)

    # 输出到音频格式时，无论 -v 写了什么，都只下载音轨。
    need_video = requested_video and output_kind == "video"
    need_audio = requested_audio

    video_stream = select_video(data, args.video) if need_video else None
    audio_stream = select_audio(data, args.audio) if need_audio else None
    durl_segments = data.get("durl") or []

    # DASH 缺少所需轨道时，回退到 durl（音视频合并流）。
    use_durl = False
    if durl_segments:
        if need_video and video_stream is None:
            use_durl = True
        if need_audio and audio_stream is None:
            use_durl = True

    # 临时文件放在输出目录下，保证最后 os.replace 不跨文件系统。
    output_dir = os.path.dirname(out_path)
    os.makedirs(output_dir, exist_ok=True)
    temp_dir = tempfile.mkdtemp(prefix=".vilidown-", dir=output_dir)
    used_paths: set[str] = getattr(args, "_used_paths", set())
    args._used_paths = used_paths
    out_path = dedupe_path(out_path, used_paths)

    try:
        if os.path.exists(out_path) and args.no_overwrite:
            print(t("download.skip_existing", path=out_path))
            return

        inputs: list[str] = []
        has_video = False
        has_audio = False
        vcodec: str | None = None
        acodec: str | None = None
        video_input: int | None = None
        audio_input: int | None = None

        if use_durl:
            # 整段音视频合并流，后续按需剥离视频或音频。
            print(t("download.info_durl", part=page.get("part")))
            label = sanitize_name(page.get("part") or info.get("title") or t("common.video"))
            combined = download_durl(
                client, data, temp_dir, label,
                show_progress=show_progress,
                ffmpeg=ffmpeg,
            )
            inputs = [combined]
            has_video = output_kind == "video" and requested_video
            has_audio = need_audio
            if has_video:
                video_input = 0
            if has_audio:
                audio_input = 0
            if not has_video and not has_audio:
                raise BiliError(t("download.no_streams"))

        else:
            # 分离的 DASH 视频轨/音频轨。
            label = sanitize_name(page.get("part") or info.get("title") or t("common.video"))
            file_index = 0

            if need_video:
                if video_stream is None:
                    print(t("download.warn_no_video", part=page.get("part")))
                else:
                    dest = os.path.join(temp_dir, f"video_{file_index}.m4s")
                    file_index += 1
                    video_label = t("download.video_track", label=label)
                    if video_stream.height:
                        video_label += f" {video_stream.height}p"
                    download_stream(
                        client, video_stream, dest, video_label,
                        show_progress=show_progress,
                    )
                    video_input = len(inputs)
                    inputs.append(dest)
                    has_video = True
                    vcodec = video_stream.codec

            if need_audio:
                if audio_stream is None:
                    if output_kind == "audio":
                        raise BiliError(t("download.no_audio"))
                    print(t("download.warn_no_audio", part=page.get("part")))
                else:
                    dest = os.path.join(temp_dir, f"audio_{file_index}.m4s")
                    file_index += 1
                    audio_label = t("download.audio_track", label=label)
                    if audio_stream.bandwidth:
                        audio_label += f" {audio_stream.bandwidth // 1000}kbps"
                    download_stream(
                        client, audio_stream, dest, audio_label,
                        show_progress=show_progress,
                    )
                    audio_input = len(inputs)
                    inputs.append(dest)
                    has_audio = True
                    acodec = audio_stream.codec

            if not has_video and not has_audio:
                raise BiliError(t("download.no_streams"))

        # 写入临时输出文件，成功后再原子替换到最终路径。
        tmp_out = os.path.join(temp_dir, "output" + output_ext)
        title = info.get("title") or page.get("part") or t("common.video")
        if info.get("multi"):
            title = f"{title} - {page.get('part')}" if page.get("part") else title

        if output_kind == "audio":
            if not has_audio:
                raise BiliError(t("download.audio_output_no_audio"))
            input_path = inputs[audio_input] if audio_input is not None else inputs[0]
            copy_cmd = build_audio_cmd(
                ffmpeg, input_path, tmp_out, output_ext, acodec, title,
                force_encode=False,
            )
            encode_cmd = build_audio_cmd(
                ffmpeg, input_path, tmp_out, output_ext, acodec, title,
                force_encode=True,
            )
            run_with_copy_fallback(copy_cmd, encode_cmd, tmp_out)
        else:
            copy_cmd = build_video_container_cmd(
                ffmpeg, inputs, tmp_out, output_ext,
                has_video=has_video, has_audio=has_audio,
                video_input=video_input, audio_input=audio_input,
                vcodec=vcodec, acodec=acodec, title=title,
                force_encode=False,
            )
            encode_cmd = build_video_container_cmd(
                ffmpeg, inputs, tmp_out, output_ext,
                has_video=has_video, has_audio=has_audio,
                video_input=video_input, audio_input=audio_input,
                vcodec=vcodec, acodec=acodec, title=title,
                force_encode=True,
            )
            run_with_copy_fallback(copy_cmd, encode_cmd, tmp_out)

        if not os.path.exists(tmp_out) or os.path.getsize(tmp_out) == 0:
            raise BiliError(t("download.empty_output"))

        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        os.replace(tmp_out, out_path)
        print(t("download.complete", path=out_path))

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
