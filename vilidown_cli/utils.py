# -*- coding: utf-8 -*-
"""与业务无关的小工具：类型转换、单位格式化、Cookie 处理。"""

from __future__ import annotations

from typing import Any

from .config import NONE_WORDS
from .errors import BiliError


def to_int(value: Any) -> int | None:
    """尽力把 B 站接口里的字符串/数字转换成 int，失败返回 None。"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def to_float(value: Any) -> float:
    """转换帧率等字段，兼容 "30.303" 和 "60/1" 这类写法。"""
    if isinstance(value, (int, float)):
        return float(value)
    if not value:
        return 0.0
    text = str(value).strip()
    try:
        if "/" in text:
            left, right = text.split("/", 1)
            return float(left) / float(right) if float(right) else 0.0
        return float(text)
    except (TypeError, ValueError):
        return 0.0


def is_none_spec(value: str | None) -> bool:
    """判断 -v/-a 是否表示“不要该路流”。"""
    return (value or "").strip().lower() in NONE_WORDS


def human_size(size: float) -> str:
    """把字节数格式化成人类可读的 B/KB/MB/GB。"""
    units = ["B", "KB", "MB", "GB", "TB"]
    idx = 0
    value = float(size)
    while value >= 1024 and idx + 1 < len(units):
        value /= 1024
        idx += 1
    if idx == 0:
        return f"{int(value)} {units[idx]}"
    return f"{value:.1f} {units[idx]}"


def merge_cookie_strings(*cookies: str) -> str:
    """合并多个 Cookie 字符串，同名 Cookie 以先出现的为准。"""
    pairs: list[str] = []
    seen: set[str] = set()
    for cookie in cookies:
        if not cookie:
            continue
        for part in cookie.split(";"):
            part = part.strip()
            if not part or "=" not in part:
                continue
            name, value = part.split("=", 1)
            name = name.strip()
            if not name or name in seen:
                continue
            seen.add(name)
            pairs.append(f"{name}={value.strip()}")
    return "; ".join(pairs)


def read_cookie_file(path: str) -> str:
    """读取 Netscape 格式的 cookie 文件，返回 Cookie 请求头字符串。"""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
    except OSError as exc:
        raise BiliError(f"无法读取 cookie 文件 {path}: {exc}") from exc

    cookies: list[str] = []
    for raw in lines:
        line = raw.strip("\r\n")
        if not line or line.startswith("#"):
            continue
        fields = line.split("\t")
        if len(fields) >= 7:
            name, value = fields[-2], fields[-1]
            if name:
                cookies.append(f"{name}={value}")
    return "; ".join(cookies)
