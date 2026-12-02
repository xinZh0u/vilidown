# -*- coding: utf-8 -*-
"""ffmpeg 封装：探测编码、构建合并/转码命令、执行命令。

B 站 DASH 会把视频和音频拆成两个文件，最终需要用 ffmpeg 合并；
如果目标容器/编码不兼容，则退化为重新编码。
"""

from __future__ import annotations

import os
import subprocess

from .errors import FfmpegError
from .i18n import t


def run_ffmpeg(cmd: list[str]) -> None:
    """执行 ffmpeg，失败时抛出带 stderr 摘要的 FfmpegError。"""
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            # ffmpeg 的日志始终是 UTF-8。Python 3.10-3.14 在中文 Windows 上
            # 默认按 GBK 解码，遇到中文路径会抛 UnicodeDecodeError，导致
            # copy 失败后的转码回退失效，所以这里显式指定 UTF-8。
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise FfmpegError(t("ffmpeg.not_found")) from exc

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        if len(detail) > 4000:
            detail = detail[-4000:]
        raise FfmpegError(t("ffmpeg.failed", detail=detail))


# ---------------------------------------------------------------------------
# 编码探测
# ---------------------------------------------------------------------------


def is_aac(codec: str | None) -> bool:
    value = (codec or "").lower()
    return value.startswith("mp4a") or "aac" in value


def is_mp3(codec: str | None) -> bool:
    return "mp3" in (codec or "").lower()


def is_opus(codec: str | None) -> bool:
    return "opus" in (codec or "").lower()


def is_vorbis(codec: str | None) -> bool:
    return "vorbis" in (codec or "").lower()


def is_avc(codec: str | None) -> bool:
    value = (codec or "").lower()
    return value.startswith(("avc1", "avc3", "h264"))


def is_hevc(codec: str | None) -> bool:
    value = (codec or "").lower()
    return value.startswith(("hev1", "hvc1", "hevc"))


def is_av1(codec: str | None) -> bool:
    return (codec or "").lower().startswith("av01")


def is_vp9(codec: str | None) -> bool:
    value = (codec or "").lower()
    return value.startswith("vp9") or value.startswith("vp09")


def is_mp4_video(codec: str | None) -> bool:
    return is_avc(codec) or is_hevc(codec) or is_av1(codec)


def is_known_video(codec: str | None) -> bool:
    return is_mp4_video(codec) or is_vp9(codec)


# ---------------------------------------------------------------------------
# 构建命令
# ---------------------------------------------------------------------------


def build_video_container_cmd(
    ffmpeg: str,
    inputs: list[str],
    out_path: str,
    ext: str,
    *,
    has_video: bool,
    has_audio: bool,
    video_input: int | None,
    audio_input: int | None,
    vcodec: str | None,
    acodec: str | None,
    title: str,
    force_encode: bool = False,
    video_filter: str | None = None,
) -> list[str]:
    """构建输出到视频容器（mp4/mkv/webm...）的命令。

    force_encode=False 时尽量 -c copy；True 时强制重新编码，作为 copy 失败后的回退。
    设置 video_filter 时会自动强制重新编码，因为滤镜不能与 -c:v copy 同时使用。
    """
    if video_filter:
        force_encode = True

    cmd = [ffmpeg, "-y", "-nostdin", "-hide_banner", "-loglevel", "error"]
    for path in inputs:
        cmd.extend(["-i", path])

    # 显式 map，避免 ffmpeg 自动选择到错误的流。
    if has_video and video_input is not None:
        cmd.extend(["-map", f"{video_input}:v:0"])
    else:
        cmd.append("-vn")
    if has_audio and audio_input is not None:
        cmd.extend(["-map", f"{audio_input}:a:0"])
    else:
        cmd.append("-an")

    cmd.extend(["-metadata", f"title={title}"])
    if video_filter:
        cmd.extend(["-vf", video_filter])

    # 没有视频，只把音频放进视频容器（-v none 且输出 *.mp4 等情况）。
    if not has_video:
        if ext in (".mp4", ".m4v", ".mov"):
            copy_audio = not force_encode and (
                acodec is None or is_aac(acodec) or is_mp3(acodec)
            )
            cmd.extend(["-c:a", "copy"] if copy_audio else ["-c:a", "aac", "-b:a", "192k"])
            cmd.extend(["-movflags", "+faststart"])
        elif ext == ".mkv":
            cmd.extend(["-c:a", "copy"] if not force_encode else ["-c:a", "aac", "-b:a", "192k"])
        elif ext == ".webm":
            copy_audio = not force_encode and is_opus(acodec)
            cmd.extend(["-c:a", "copy"] if copy_audio else ["-c:a", "libopus", "-b:a", "160k"])
        else:
            cmd.extend(["-c:a", "aac", "-b:a", "192k"])
        cmd.append(out_path)
        return cmd

    # 有视频的情况，按目标容器选择兼容的 copy/转码策略。
    if ext in (".mp4", ".m4v", ".mov"):
        copy_video = not force_encode and (vcodec is None or is_mp4_video(vcodec))
        if copy_video:
            cmd.extend(["-c:v", "copy"])
            if is_hevc(vcodec):
                cmd.extend(["-tag:v", "hvc1"])
        else:
            cmd.extend([
                "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                "-pix_fmt", "yuv420p",
            ])
        if has_audio:
            copy_audio = not force_encode and (
                acodec is None or is_aac(acodec) or is_mp3(acodec)
            )
            cmd.extend(["-c:a", "copy"] if copy_audio else ["-c:a", "aac", "-b:a", "192k"])
        cmd.extend(["-movflags", "+faststart"])

    elif ext == ".mkv":
        if not force_encode and (vcodec is None or is_known_video(vcodec)):
            cmd.extend(["-c:v", "copy"])
        else:
            cmd.extend(["-c:v", "libx264", "-preset", "medium", "-crf", "20"])
        if has_audio:
            audio_copy_ok = (
                acodec is None
                or is_aac(acodec)
                or is_opus(acodec)
                or is_mp3(acodec)
                or "flac" in (acodec or "").lower()
                or "ec-3" in (acodec or "").lower()
            )
            if not force_encode and audio_copy_ok:
                cmd.extend(["-c:a", "copy"])
            else:
                cmd.extend(["-c:a", "aac", "-b:a", "192k"])

    elif ext == ".webm":
        if not force_encode and (is_av1(vcodec) or is_vp9(vcodec)):
            cmd.extend(["-c:v", "copy"])
        else:
            cmd.extend([
                "-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0",
                "-row-mt", "1", "-cpu-used", "4",
            ])
        if has_audio:
            if not force_encode and (is_opus(acodec) or is_vorbis(acodec)):
                cmd.extend(["-c:a", "copy"])
            else:
                cmd.extend(["-c:a", "libopus", "-b:a", "160k"])

    elif ext == ".flv":
        copy_video = not force_encode and (vcodec is None or is_avc(vcodec))
        cmd.extend(
            ["-c:v", "copy"] if copy_video
            else ["-c:v", "libx264", "-preset", "medium", "-crf", "20"]
        )
        if has_audio:
            copy_audio = not force_encode and (acodec is None or is_aac(acodec))
            cmd.extend(["-c:a", "copy"] if copy_audio else ["-c:a", "aac", "-b:a", "192k"])

    else:
        # avi/ts/wmv 等：统一转成兼容性更好的 H.264 + AAC。
        cmd.extend(["-c:v", "libx264", "-preset", "medium", "-crf", "20"])
        if has_audio:
            cmd.extend(["-c:a", "aac", "-b:a", "192k"])

    cmd.append(out_path)
    return cmd


def build_audio_cmd(
    ffmpeg: str,
    input_path: str,
    out_path: str,
    ext: str,
    acodec: str | None,
    title: str,
    force_encode: bool = False,
) -> list[str]:
    """构建纯音频输出命令（mp3/m4a/flac...）。"""
    cmd = [
        ffmpeg, "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-i", input_path,
        "-map", "0:a:0", "-vn",
        "-metadata", f"title={title}",
    ]
    copy = not force_encode

    if ext == ".mp3":
        cmd.extend(["-c:a", "libmp3lame", "-q:a", "0"])
    elif ext == ".m4a":
        if copy and (acodec is None or is_aac(acodec)):
            cmd.extend(["-c:a", "copy"])
        else:
            cmd.extend(["-c:a", "aac", "-b:a", "256k"])
        cmd.extend(["-movflags", "+faststart"])
    elif ext == ".aac":
        if copy and (acodec is None or is_aac(acodec)):
            cmd.extend(["-c:a", "copy"])
        else:
            cmd.extend(["-c:a", "aac", "-b:a", "256k"])
        cmd.extend(["-f", "adts"])
    elif ext == ".flac":
        if copy and "flac" in (acodec or "").lower():
            cmd.extend(["-c:a", "copy"])
        else:
            cmd.extend(["-c:a", "flac"])
    elif ext == ".wav":
        cmd.extend(["-c:a", "pcm_s16le"])
    elif ext == ".opus":
        if copy and is_opus(acodec):
            cmd.extend(["-c:a", "copy"])
        else:
            cmd.extend(["-c:a", "libopus", "-b:a", "192k"])
    elif ext in (".ogg", ".oga"):
        cmd.extend(["-c:a", "libvorbis", "-q:a", "6"])
    elif ext == ".wma":
        cmd.extend(["-c:a", "wmav2", "-b:a", "192k"])
    elif ext in (".aiff", ".aif"):
        cmd.extend(["-c:a", "pcm_s16be"])
    elif ext == ".alac":
        cmd.extend(["-c:a", "alac"])
    else:
        if copy and (acodec is None or is_aac(acodec)):
            cmd.extend(["-c:a", "copy"])
        else:
            cmd.extend(["-c:a", "aac", "-b:a", "192k"])

    cmd.append(out_path)
    return cmd


def run_with_copy_fallback(
    copy_cmd: list[str] | None,
    encode_cmd: list[str] | None,
    out_path: str,
) -> None:
    """先尝试 copy 命令，失败后清理半成品并执行转码命令。"""
    if copy_cmd is not None:
        try:
            run_ffmpeg(copy_cmd)
            return
        except FfmpegError:
            if encode_cmd is None:
                raise
            try:
                if os.path.exists(out_path):
                    os.remove(out_path)
            except OSError:
                pass

    if encode_cmd is None:
        raise FfmpegError(t("ffmpeg.no_command"))
    run_ffmpeg(encode_cmd)
