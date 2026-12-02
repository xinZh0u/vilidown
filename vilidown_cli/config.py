# -*- coding: utf-8 -*-
"""全局常量：版本号、B 站接口、支持的文件扩展名、清晰度编号等。"""

from __future__ import annotations

__version__ = "1.0.1"

# B 站接口对 User-Agent 和 Referer 比较敏感，下载 CDN 文件时也必须带上。
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
REFERER = "https://www.bilibili.com/"

# 用到的 B 站接口地址。
API_VIEW = "https://api.bilibili.com/x/web-interface/view"
API_PLAYURL = "https://api.bilibili.com/x/player/playurl"
API_PGC_SEASON = "https://api.bilibili.com/pgc/view/web/season"
API_PGC_PLAYURL = "https://api.bilibili.com/pgc/player/web/playurl"
API_BUVID = "https://api.bilibili.com/x/frontend/finger/spi"

# 根据输出扩展名判断用户想要音频还是视频。
AUDIO_EXTS = {
    ".mp3", ".m4a", ".aac", ".flac", ".wav", ".opus", ".ogg", ".oga",
    ".wma", ".alac", ".aiff", ".aif", ".ape",
}
VIDEO_EXTS = {
    ".mp4", ".m4v", ".mkv", ".webm", ".mov", ".flv", ".avi", ".ts",
    ".wmv", ".mpg", ".mpeg", ".3gp",
}

# qn -> (目标高度, 目标帧率)。仅用于兼容 B 站清晰度编号（-v 80 等写法）。
QN_MAP: dict[int, tuple[int, int | None]] = {
    127: (4320, None),   # 8K
    126: (2160, None),   # 杜比视界
    125: (2160, None),   # HDR
    120: (2160, None),   # 4K
    116: (1080, 60),     # 1080P60
    80: (1080, None),    # 1080P
    74: (720, 60),       # 720P60
    64: (720, None),     # 720P
    32: (480, None),     # 480P
    16: (360, None),     # 360P
}

# 用户输入 none/no/false/0/无 时统一视为“不要这一路”。
NONE_WORDS = {"none", "no", "false", "0", "无"}
