# -*- coding: utf-8 -*-
"""B 站业务接口封装。

界面层只关心“拿到某个分 P 的播放地址”，不直接拼 API 参数。
"""

from __future__ import annotations

from typing import Any

from .config import API_PGC_PLAYURL, API_PGC_SEASON, API_PLAYURL, API_VIEW
from .errors import BiliError
from .http_client import HttpClient
from .i18n import t
from .models import MediaInfo, Page
from .utils import to_int


def fetch_video_pages(client: HttpClient, ref: dict[str, Any]) -> MediaInfo:
    """获取普通视频的标题和所有分 P。"""
    params: dict[str, Any] = {}
    if ref.get("bvid"):
        params["bvid"] = ref["bvid"]
    elif ref.get("aid"):
        params["aid"] = ref["aid"]
    else:
        raise BiliError(t("api.missing_video_id"))

    payload = client.api(API_VIEW, params)
    data = payload.get("data") or {}
    if not data:
        raise BiliError(t("api.no_video_info"))

    bvid = data.get("bvid")
    aid = data.get("aid")
    title = data.get("title") or "video"

    # 极少数接口只返回 cid，没有 pages 数组。
    raw_pages = data.get("pages") or []
    if not raw_pages:
        raw_pages = [{"cid": data.get("cid"), "page": 1, "part": title}]

    pages: list[Page] = []
    for index, raw in enumerate(raw_pages, start=1):
        cid = raw.get("cid")
        if not cid:
            continue
        pages.append({
            "cid": int(cid),
            "page": to_int(raw.get("page")) or index,
            "part": raw.get("part") or title,
            "bvid": bvid,
            "aid": aid,
            "ep_id": None,
            "duration": to_int(raw.get("duration")),
        })

    if not pages:
        raise BiliError(t("api.no_pages"))

    return {
        "kind": "video",
        "title": title,
        "pages": pages,
        "multi": len(pages) > 1,
        "bvid": bvid,
        "aid": aid,
    }


def fetch_bangumi_pages(client: HttpClient, ref: dict[str, Any]) -> MediaInfo:
    """获取番剧/seasons 的剧集列表。"""
    params: dict[str, Any] = {}
    if ref.get("ep_id"):
        params["ep_id"] = ref["ep_id"]
    elif ref.get("season_id"):
        params["season_id"] = ref["season_id"]
    else:
        raise BiliError(t("api.missing_bangumi_id"))

    payload = client.api(API_PGC_SEASON, params)
    result = payload.get("result") or {}
    if not result:
        raise BiliError(t("api.no_bangumi_info"))

    episodes = result.get("episodes") or []
    if not episodes:
        raise BiliError(t("api.no_episodes"))

    pages: list[Page] = []
    for index, episode in enumerate(episodes, start=1):
        cid = episode.get("cid")
        if not cid:
            continue
        ep_id = episode.get("ep_id") or episode.get("id")
        part = episode.get("long_title") or episode.get("title") or f"EP{ep_id or index}"
        pages.append({
            "cid": int(cid),
            "page": to_int(episode.get("title")) or index,
            "part": part,
            "bvid": None,
            "aid": episode.get("aid"),
            "ep_id": ep_id,
            "duration": to_int(episode.get("duration")),
        })

    if not pages:
        raise BiliError(t("api.no_bangumi_streams"))

    return {
        "kind": "bangumi",
        "title": result.get("title") or result.get("season_title") or "bangumi",
        "pages": pages,
        "multi": len(pages) > 1,
        "bvid": None,
        "aid": None,
    }


def fetch_playurl(client: HttpClient, page: Page) -> dict[str, Any]:
    """获取单个分 P 的 playurl 数据（包含 dash 或 durl）。

    这里固定请求最高 qn，让程序自己在返回的 dash 列表里按用户要求选择。
    """
    common: dict[str, Any] = {
        "qn": 127,
        "fnval": 4048,  # DASH + 4K + HDR + 杜比 + 8K + AV1
        "fnver": 0,
        "fourk": 1,
    }

    if page.get("ep_id"):
        params = {
            **common,
            "ep_id": page["ep_id"],
            "cid": page["cid"],
            "avid": page.get("aid"),
        }
        payload = client.api(API_PGC_PLAYURL, params)
        data = payload.get("result") or payload.get("data") or {}
    else:
        params = {
            **common,
            "bvid": page.get("bvid"),
            "cid": page["cid"],
        }
        payload = client.api(API_PLAYURL, params)
        data = payload.get("data") or {}

    if not data:
        raise BiliError(t("api.no_playurl"))
    return data
