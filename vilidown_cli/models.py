# -*- coding: utf-8 -*-
"""数据模型。

B 站接口返回的 JSON 结构层级很深，这里只抽取程序需要的字段，
并统一成 :class:`Stream` 和分 P 字典，后续模块不再直接处理原始 JSON。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


# 一个分 P / 一集番剧在程序内部统一用 dict 表示：
#   cid, page, part, bvid, aid, ep_id, duration
Page = dict[str, Any]

# 一个视频/番剧的整体信息：
#   kind, title, pages, multi, bvid, aid
MediaInfo = dict[str, Any]


def media_urls(item: dict[str, Any]) -> list[str]:
    """从 dash/durl 条目里取出主地址和备用地址。"""
    urls: list[str] = []
    base = item.get("baseUrl") or item.get("base_url") or item.get("url")
    if isinstance(base, str) and base:
        urls.append(base)

    backups = item.get("backupUrl") or item.get("backup_url") or []
    if isinstance(backups, str):
        backups = [backups]
    for url in backups:
        if isinstance(url, str) and url and url not in urls:
            urls.append(url)
    return urls


@dataclass
class Stream:
    """选中的一路媒体流（视频轨或音频轨）。"""

    kind: str
    item: dict[str, Any]
    url: str
    height: int = 0
    width: int = 0
    fps: float = 0.0
    bandwidth: int = 0
    codec: str = ""
    stream_id: int = 0

    @property
    def backup_urls(self) -> list[str]:
        return media_urls(self.item)[1:]
