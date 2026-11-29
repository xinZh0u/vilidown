# -*- coding: utf-8 -*-
"""项目内统一使用的异常类型。

所有可以给用户看的错误都继承 :class:`BiliError`，由 CLI 在最外层统一捕获，
避免把 Python traceback 直接抛给用户。
"""


class BiliError(Exception):
    """可预期的业务错误，例如接口报错、参数不合法、下载失败。"""


class FfmpegError(BiliError):
    """ffmpeg 执行失败或找不到 ffmpeg。"""
