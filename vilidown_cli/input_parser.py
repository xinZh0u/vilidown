# -*- coding: utf-8 -*-
"""输入网址解析与分 P 选择。

负责三件事：
1. 识别 BV/av/番剧 ep/ss、普通链接、短链；
2. 解析链接里的 ``?p=N``；
3. 实现 CLI 的 ``-p``（单个 / 范围 / all）。
"""

from __future__ import annotations

import re
import sys
import urllib.parse
from typing import Any

from .errors import BiliError
from .http_client import HttpClient, resolve_short_url
from .i18n import t
from .models import Page
from .utils import to_int

_BV_RE = re.compile(r"BV[0-9A-Za-z]{10}")
_AV_RE = re.compile(r"av(\d+)", re.IGNORECASE)
_EP_RE = re.compile(r"ep(\d+)", re.IGNORECASE)
_SS_RE = re.compile(r"ss(\d+)", re.IGNORECASE)


def parse_input(client: HttpClient, text: str) -> dict[str, Any]:
    """解析 -i 参数，返回 bvid/aid/ep_id/season_id 等定位信息。"""
    text = (text or "").strip()
    if not text:
        raise BiliError(t("input.empty"))

    # 用户可能省略 https://
    if text.startswith(("www.", "b23.tv", "bili2233.cn")):
        text = "https://" + text

    # 允许直接输入编号，不一定是完整链接。
    if not text.startswith(("http://", "https://")):
        if _BV_RE.fullmatch(text):
            return {"kind": "video", "bvid": text}
        match = _AV_RE.fullmatch(text)
        if match:
            return {"kind": "video", "aid": int(match.group(1))}
        match = _EP_RE.fullmatch(text)
        if match:
            return {"kind": "bangumi", "ep_id": int(match.group(1))}
        match = _SS_RE.fullmatch(text)
        if match:
            return {"kind": "bangumi", "season_id": int(match.group(1))}
        raise BiliError(t("input.unrecognized"))

    text = resolve_short_url(client, text)
    parsed = urllib.parse.urlsplit(text)
    path = urllib.parse.unquote(parsed.path)
    query = urllib.parse.parse_qs(parsed.query)

    # 视频链接：/video/BVxxxx 或 /video/av123
    match = _BV_RE.search(path)
    if match:
        page = to_int((query.get("p") or [None])[0])
        return {"kind": "video", "bvid": match.group(0), "page": page}

    bvid_query = (query.get("bvid") or [None])[0]
    if bvid_query and _BV_RE.fullmatch(bvid_query):
        page = to_int((query.get("p") or [None])[0])
        return {"kind": "video", "bvid": bvid_query, "page": page}

    match = _AV_RE.search(path)
    if match:
        page = to_int((query.get("p") or [None])[0])
        return {"kind": "video", "aid": int(match.group(1)), "page": page}

    aid_query = (query.get("aid") or [None])[0]
    if aid_query and str(aid_query).isdigit():
        page = to_int((query.get("p") or [None])[0])
        return {"kind": "video", "aid": int(aid_query), "page": page}

    # 番剧链接：/bangumi/play/ep123 或 /bangumi/play/ss123
    match = _EP_RE.search(path)
    if match:
        return {"kind": "bangumi", "ep_id": int(match.group(1))}
    ep_query = (query.get("ep_id") or [None])[0]
    if ep_query and str(ep_query).isdigit():
        return {"kind": "bangumi", "ep_id": int(ep_query)}

    match = _SS_RE.search(path)
    if match:
        return {"kind": "bangumi", "season_id": int(match.group(1))}
    ss_query = (query.get("season_id") or [None])[0]
    if ss_query and str(ss_query).isdigit():
        return {"kind": "bangumi", "season_id": int(ss_query)}

    raise BiliError(t("input.unrecognized_url", url=text))


def parse_page_spec(spec: str | None) -> set[int] | None:
    """解析 -p 参数。返回 None 表示全部分 P。

    支持：
        -p 1
        -p 4-26
        -p all
    另外也兼容 ``-p 1,3,5-7`` 这样的写法。
    """
    if spec is None:
        return None

    text = str(spec).strip().lower()
    if not text or text == "all":
        return None

    pages: set[int] = set()
    for token in re.split(r"[,，]", text):
        token = token.strip()
        if not token:
            continue
        if token == "all":
            return None

        match = re.fullmatch(r"(\d+)\s*[-~至]\s*(\d+)", token)
        if match:
            start, end = int(match.group(1)), int(match.group(2))
            if start < 1 or end < 1:
                raise BiliError(t("page.bad_start"))
            if end < start:
                raise BiliError(t("page.bad_range", token=token))
            pages.update(range(start, end + 1))
            continue

        match = re.fullmatch(r"(\d+)", token)
        if match:
            page = int(match.group(1))
            if page < 1:
                raise BiliError(t("page.bad_start"))
            pages.add(page)
            continue

        raise BiliError(t("page.bad_spec", spec=spec))

    if not pages:
        raise BiliError(t("page.bad_spec", spec=spec))
    return pages


def select_pages(
    pages: list[Page],
    page_spec: str | None = None,
    ep_id: int | None = None,
) -> list[Page]:
    """按 -p / 链接中的 ?p=N / 番剧 ep 编号筛选分 P。

    优先级：
        -p 参数 > 链接中的 ?p=N / ep 编号 > 全部分 P
    """
    # 没有 -p 时，番剧链接带 ep 则只下载该集。
    if page_spec is None and ep_id is not None:
        selected = [page for page in pages if page.get("ep_id") == ep_id]
        if not selected:
            raise BiliError(t("page.ep_not_found", ep_id=ep_id))
        return selected

    wanted = parse_page_spec(page_spec)
    if wanted is None:
        return list(pages)

    selected = [page for page in pages if page.get("page") in wanted]
    if not selected:
        available = ", ".join(str(page.get("page")) for page in pages)
        raise BiliError(t(
            "page.not_found", available=available or t("common.none"),
        ))

    existing = {page.get("page") for page in pages}
    missing = sorted(wanted - existing)
    if missing:
        shown = ", ".join(str(number) for number in missing[:12])
        suffix = " ..." if len(missing) > 12 else ""
        print(t("page.missing_warning", pages=shown + suffix), file=sys.stderr)
    return selected
