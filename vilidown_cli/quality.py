# -*- coding: utf-8 -*-
"""清晰度/音质解析与选择。

选择规则（对应 README）：
- 默认视频目标 1080p30；
- 原视频达不到目标时，退到“目标高度以内能拿到的最高画质”；
- 如果目标高度以内没有流，则取全站最高；
- 同高度/帧率下优先 HEVC > AVC > AV1；
- 音频默认取码率最高的一路。
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from .config import QN_MAP
from .errors import BiliError
from .i18n import t
from .models import Stream, media_urls
from .utils import is_none_spec, to_float, to_int


def _codec_priority(codec: str) -> int:
    """数字越小越优先（与 BilibiliDown 的默认编码优先级一致）。"""
    value = (codec or "").lower()
    if value.startswith(("hev1", "hvc1", "hevc")):
        return 0
    if value.startswith(("avc1", "avc3", "h264")):
        return 1
    if value.startswith("av01"):
        return 2
    return 3


def _collect_audio_items(obj: Any) -> Iterable[dict[str, Any]]:
    """递归收集 dash.audio / dash.flac / dash.dolby 里的音频条目。"""
    if isinstance(obj, dict):
        if obj.get("baseUrl") or obj.get("base_url") or obj.get("url"):
            yield obj
        else:
            for value in obj.values():
                yield from _collect_audio_items(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _collect_audio_items(value)


def collect_video_streams(data: dict[str, Any]) -> list[Stream]:
    """把 dash.video 数组转成统一的 Stream 列表。"""
    dash = data.get("dash") or {}
    streams: list[Stream] = []
    for item in dash.get("video") or []:
        urls = media_urls(item)
        if not urls:
            continue
        streams.append(Stream(
            kind="video",
            item=item,
            url=urls[0],
            height=to_int(item.get("height")) or 0,
            width=to_int(item.get("width")) or 0,
            fps=to_float(item.get("frameRate") or item.get("frame_rate")),
            bandwidth=to_int(item.get("bandwidth")) or 0,
            codec=item.get("codecs") or item.get("codec") or "",
            stream_id=to_int(item.get("id")) or 0,
        ))
    return streams


def collect_audio_streams(data: dict[str, Any]) -> list[Stream]:
    """收集普通音轨、Hi-Res 和杜比音轨，并去重。"""
    dash = data.get("dash") or {}
    items: list[dict[str, Any]] = []
    for key in ("audio", "flac", "dolby"):
        if key in dash:
            items.extend(_collect_audio_items(dash.get(key)))

    streams: list[Stream] = []
    seen: set[tuple[int, str]] = set()
    for item in items:
        urls = media_urls(item)
        if not urls:
            continue
        stream_id = to_int(item.get("id")) or 0
        dedupe_key = (stream_id, urls[0])
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        streams.append(Stream(
            kind="audio",
            item=item,
            url=urls[0],
            bandwidth=to_int(item.get("bandwidth")) or 0,
            codec=item.get("codecs") or item.get("codec") or "",
            stream_id=stream_id,
        ))
    return streams


def parse_video_spec(spec: str) -> tuple[int | None, int | None]:
    """把 -v 参数解析成 (目标高度, 目标帧率)。

    None 表示 best/不限制。支持 1080p30、1080p60、720p、4k、8k、
    best，也兼容 B 站 qn 编号（80、116 等）。
    """
    value = (spec or "best").strip().lower().replace("fps", "").replace(" ", "")
    if value in ("best", "max", "highest", "auto", "最高", "最佳"):
        return None, None

    # 兼容 B 站 qn：80 -> 1080P，116 -> 1080P60 ...
    if value.isdigit() and int(value) in QN_MAP:
        return QN_MAP[int(value)]

    match = re.fullmatch(r"(\d{3,4})p(\d{1,3})?", value)
    if match:
        height = int(match.group(1))
        fps = int(match.group(2)) if match.group(2) else None
        return height, fps

    match = re.fullmatch(r"(\d{3,4})", value)
    if match:
        return int(match.group(1)), None

    named = {
        "8k": 4320,
        "4k": 2160,
        "2k": 1440,
        "1080": 1080,
        "720": 720,
        "480": 480,
        "360": 360,
    }
    if value in named:
        return named[value], None

    raise BiliError(t("quality.video_spec_invalid", spec=spec))


def select_video(data: dict[str, Any], spec: str) -> Stream | None:
    """按 -v 选择视频轨；none 返回 None。"""
    if is_none_spec(spec):
        return None

    streams = collect_video_streams(data)
    if not streams:
        return None

    target_height, target_fps = parse_video_spec(spec)

    if target_height is None:
        pool = streams
    else:
        # 优先在目标高度以内选择；没有则退到全部流（即最高画质）。
        within_target = [stream for stream in streams if stream.height <= target_height]
        pool = within_target or streams

        max_height = max(stream.height for stream in pool)
        pool = [stream for stream in pool if stream.height == max_height]

        # 同高度下优先不超过目标帧率；如果只有更高帧率，就直接用。
        # B 站会返回 29.97 / 30.303 等近似值，允许 0.5 的误差。
        if target_fps:
            fps_ok = [stream for stream in pool if stream.fps <= target_fps + 0.5]
            if fps_ok:
                pool = fps_ok

    if target_height is None:
        pool.sort(
            key=lambda stream: (
                stream.height,
                stream.fps,
                -_codec_priority(stream.codec),
                stream.bandwidth,
            ),
            reverse=True,
        )
    else:
        pool.sort(
            key=lambda stream: (
                stream.fps,
                -_codec_priority(stream.codec),
                stream.bandwidth,
            ),
            reverse=True,
        )
    return pool[0]


def _audio_rank(stream_id: int) -> int:
    """同一码率下优先常见的高品质音轨。"""
    order = {30280: 5, 30232: 4, 30216: 3, 30251: 2, 30250: 1}
    return order.get(stream_id, 0)


def select_audio(data: dict[str, Any], spec: str) -> Stream | None:
    """按 -a 选择音频轨；none 返回 None。"""
    if is_none_spec(spec):
        return None

    streams = collect_audio_streams(data)
    if not streams:
        return None

    def best(candidates: list[Stream]) -> Stream:
        return max(
            candidates,
            key=lambda stream: (stream.bandwidth, _audio_rank(stream.stream_id)),
        )

    value = (spec or "").strip().lower()
    if value in ("best", "max", "highest", "auto", "最佳", "最高"):
        return best(streams)

    target_id: int | None = None
    target_bandwidth: int | None = None

    if value in ("flac", "hires", "hi-res", "无损"):
        target_id = 30251
    elif value in ("dolby", "杜比", "全景声"):
        target_id = 30250
    elif value.endswith("k"):
        try:
            target_bandwidth = int(float(value[:-1]) * 1000)
        except ValueError as exc:
            raise BiliError(t("quality.audio_spec_invalid", spec=spec)) from exc
    elif value.isdigit():
        number = int(value)
        if number in (30216, 30232, 30250, 30251, 30280):
            target_id = number
        elif number < 1000:
            target_bandwidth = number * 1000
        else:
            target_bandwidth = number
    else:
        raise BiliError(t("quality.audio_spec_invalid", spec=spec))

    if target_id is not None:
        matched = [stream for stream in streams if stream.stream_id == target_id]
        return best(matched) if matched else best(streams)

    if target_bandwidth is not None:
        within = [
            stream for stream in streams
            if stream.bandwidth <= target_bandwidth * 1.08
        ]
        if within:
            return best(within)
        return min(streams, key=lambda stream: stream.bandwidth)

    return best(streams)


def print_formats(info: dict[str, Any], page: dict[str, Any], data: dict[str, Any]) -> None:
    """--list-formats 的输出。"""
    print(t("quality.title", title=info.get("title")))
    print(t("quality.page", part=page.get("part"), cid=page.get("cid")))

    descriptions = data.get("accept_description") or []
    if descriptions:
        separator = t("common.list_separator")
        print(t(
            "quality.accept",
            items=separator.join(str(item) for item in descriptions),
        ))

    videos = collect_video_streams(data)
    if videos:
        print(t("quality.videos"))
        for stream in sorted(
            videos,
            key=lambda item: (item.height, item.fps, item.bandwidth),
            reverse=True,
        ):
            if stream.stream_id in QN_MAP:
                desc = t(f"qn.{stream.stream_id}")
            else:
                desc = str(stream.stream_id)
            print(
                f"  {desc:<10} {stream.width}x{stream.height} "
                f"{stream.fps:g}fps  {stream.codec:<18} "
                f"{stream.bandwidth / 1000:.0f} kbps"
            )
    else:
        print(t("quality.no_videos"))

    audios = collect_audio_streams(data)
    if audios:
        print(t("quality.audios"))
        for stream in sorted(audios, key=lambda item: item.bandwidth, reverse=True):
            print(
                f"  id={stream.stream_id:<6} {stream.codec:<20} "
                f"{stream.bandwidth / 1000:.0f} kbps"
            )
    else:
        print(t("quality.no_audios"))

    if data.get("durl"):
        print(t("quality.durl"))
    print()
