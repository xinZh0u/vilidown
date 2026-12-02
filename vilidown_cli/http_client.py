# -*- coding: utf-8 -*-
"""HTTP 客户端：Cookie、风控 buvid、重试、接口 JSON 解析。

没有引入第三方 requests，全部使用标准库，方便直接运行。
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .config import API_BUVID, REFERER, UA
from .errors import BiliError
from .i18n import t


class HttpClient:
    """带 Cookie 和自动重试的简单 HTTP 客户端。"""

    def __init__(self, cookie: str = "", timeout: float = 30.0, retries: int = 3):
        self.timeout = timeout
        self.retries = max(1, retries)
        self._cookies: dict[str, str] = {}

        # Cookie 既可以从命令行来，也可以从 Netscape cookie 文件来。
        for part in (cookie or "").split(";"):
            if "=" in part:
                name, value = part.split("=", 1)
                name = name.strip()
                if name:
                    self._cookies[name] = value.strip()

        self._buvid_loaded = False

    # ------------------------------------------------------------------
    # Cookie
    # ------------------------------------------------------------------
    def add_cookie(self, name: str, value: str) -> None:
        if name and name not in self._cookies:
            self._cookies[name] = value

    def cookie_header(self) -> str:
        return "; ".join(f"{name}={value}" for name, value in self._cookies.items())

    def ensure_buvid(self) -> None:
        """自动获取 buvid3/buvid4，降低接口 412 风控的概率。

        如果用户已经提供 Cookie，则尊重用户提供的内容，不覆盖。
        """
        if self._buvid_loaded:
            return
        self._buvid_loaded = True
        if "buvid3" in self._cookies:
            return

        try:
            resp = self._open(API_BUVID, referer=False, retries=2)
            try:
                payload = json.loads(resp.read().decode("utf-8", "replace"))
            finally:
                resp.close()
            data = payload.get("data") or {}
            b3 = data.get("b_3")
            b4 = data.get("b_4")
            if b3:
                self._cookies["buvid3"] = str(b3)
            if b4:
                self._cookies["buvid4"] = str(b4)
        except Exception:
            # buvid 只是辅助，获取失败时继续用普通请求。
            pass

    # ------------------------------------------------------------------
    # HTTP
    # ------------------------------------------------------------------
    def _open(
        self,
        url: str,
        *,
        referer: bool | str = True,
        method: str = "GET",
        timeout: float | None = None,
        retries: int | None = None,
        extra_headers: dict[str, str] | None = None,
    ):
        """打开一个 URL 并返回响应对象，调用方负责 close()。"""
        attempts = self.retries if retries is None else max(1, retries)
        last_exc: Exception | None = None

        for attempt in range(attempts):
            headers = {
                "User-Agent": UA,
                "Accept": "*/*",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Cache-Control": "no-cache",
            }
            if referer:
                headers["Referer"] = REFERER if referer is True else str(referer)
                headers["Origin"] = "https://www.bilibili.com"
            cookie = self.cookie_header()
            if cookie:
                headers["Cookie"] = cookie
            if extra_headers:
                headers.update(extra_headers)

            req = urllib.request.Request(url, headers=headers, method=method)
            try:
                return urllib.request.urlopen(req, timeout=timeout or self.timeout)
            except urllib.error.HTTPError as exc:
                try:
                    body = exc.read(2048).decode("utf-8", "replace").strip()
                except Exception:
                    body = ""
                detail = body[:300].replace("\n", " ")
                if detail:
                    last_exc = BiliError(t(
                        "http.request_failed_detail",
                        code=exc.code, url=url, detail=detail,
                    ))
                else:
                    last_exc = BiliError(t(
                        "http.request_failed", code=exc.code, url=url,
                    ))

                # 风控/限流/服务端错误做短暂退避后重试。
                # 注意 B 站 CDN 有时会返回 567 等非标准 5xx 状态码。
                retryable = exc.code in (412, 425, 429) or 500 <= exc.code < 600
                if retryable and attempt + 1 < attempts:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                if exc.code == 412:
                    raise BiliError(t("http.risk_control")) from exc
                raise last_exc from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_exc = exc
                if attempt + 1 < attempts:
                    time.sleep(0.8 * (attempt + 1))
                    continue
                raise BiliError(t("http.network_failed", url=url, error=exc)) from exc

        if isinstance(last_exc, BiliError):
            raise last_exc
        raise BiliError(t("http.network_failed", url=url, error=last_exc))

    def api(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """请求 B 站 JSON 接口，并统一检查 code 字段。"""
        self.ensure_buvid()

        if params:
            query = urllib.parse.urlencode(
                {key: value for key, value in params.items() if value is not None}
            )
            url = url + ("&" if "?" in url else "?") + query

        resp = self._open(url, referer=True)
        try:
            raw = resp.read()
        finally:
            resp.close()

        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
        except json.JSONDecodeError as exc:
            raise BiliError(t("http.bad_json", url=url)) from exc

        code = payload.get("code")
        if code != 0:
            message = payload.get("message") or payload.get("msg") or "unknown error"
            extra = ""
            if code in (-403, -352):
                extra = t("http.hint.need_cookie")
            elif code == -10403:
                extra = t("http.hint.region")
            elif code == -404:
                extra = t("http.hint.not_found")
            raise BiliError(t(
                "http.api_error", code=code, message=message, extra=extra,
            ))
        return payload


def resolve_short_url(client: HttpClient, url: str) -> str:
    """展开 b23.tv / bili2233.cn 等短链。失败时返回原链接。"""
    host = urllib.parse.urlsplit(url).netloc.lower()
    if not (host.endswith("b23.tv") or host.endswith("bili2233.cn")):
        return url
    try:
        resp = client._open(url, referer=False)
        try:
            return resp.geturl()
        finally:
            resp.close()
    except Exception:
        return url
