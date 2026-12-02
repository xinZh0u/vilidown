# -*- coding: utf-8 -*-
"""命令行入口：参数定义、整体流程和错误处理。"""

from __future__ import annotations

import argparse
import os
import shutil
import sys

from .api import fetch_bangumi_pages, fetch_playurl, fetch_video_pages
from .config import __version__
from .errors import BiliError
from .http_client import HttpClient
from .i18n import (
    DEFAULT_LANGUAGE,
    extract_lang_arg,
    set_language,
    t,
)
from .input_parser import parse_input, select_pages
from .naming import classify_output, make_output_path
from .quality import print_formats
from .task import process_page
from .utils import (
    is_none_spec,
    merge_cookie_strings,
    read_cookie_file,
)
from .watermark import parse_manual_box


class LocalizedArgumentParser(argparse.ArgumentParser):
    """把 argparse 自带的 usage 前缀也替换成当前语言。"""

    def format_usage(self) -> str:
        text = super().format_usage()
        prefix = t("cli.usage") + ": "
        if text.startswith("usage: "):
            return prefix + text[len("usage: "):]
        return text

    def format_help(self) -> str:
        text = super().format_help()
        prefix = t("cli.usage") + ": "
        if text.startswith("usage: "):
            return prefix + text[len("usage: "):]
        return text

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(
            2,
            f"{self.prog}: {t('common.error')}: {message}\n",
        )


def build_parser() -> argparse.ArgumentParser:
    """构造 argparse 解析器。所有参数说明都集中在这里。"""
    parser = LocalizedArgumentParser(
        prog="vilidown",
        description=t("cli.description"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=t("cli.epilog"),
        add_help=False,
    )
    # 把 "options:" 分组标题也本地化。
    parser._optionals.title = t("cli.options")  # noqa: SLF001
    parser.add_argument(
        "-h", "--help", action="help", help=t("cli.arg.help"),
    )
    parser.add_argument(
        "-i", "--input", metavar="URL",
        help=t("cli.arg.input"),
    )
    parser.add_argument(
        "-v", "--video", default="1080p30", metavar="QUALITY",
        help=t("cli.arg.video"),
    )
    parser.add_argument(
        "-a", "--audio", default="best", metavar="QUALITY",
        help=t("cli.arg.audio"),
    )
    parser.add_argument(
        "-o", "--output", metavar="PATTERN",
        help=t("cli.arg.output"),
    )
    parser.add_argument(
        "-p", "--page", default=None, metavar="PAGE",
        help=t("cli.arg.page"),
    )
    parser.add_argument(
        "--cookie", default=os.environ.get("BILIBILI_COOKIE", ""),
        help=t("cli.arg.cookie"),
    )
    parser.add_argument(
        "--cookie-file", default="", metavar="FILE",
        help=t("cli.arg.cookie_file"),
    )
    parser.add_argument(
        "--ffmpeg", default="ffmpeg", metavar="PATH",
        help=t("cli.arg.ffmpeg"),
    )
    parser.add_argument(
        "--list-formats", action="store_true",
        help=t("cli.arg.list_formats"),
    )
    parser.add_argument(
        "--no-overwrite", action="store_true",
        help=t("cli.arg.no_overwrite"),
    )
    parser.add_argument(
        "--no-progress", action="store_true",
        help=t("cli.arg.no_progress"),
    )
    parser.add_argument(
        "--watermark", choices=("auto", "none"), default="none",
        help=t("cli.arg.watermark"),
    )
    parser.add_argument(
        "--watermark-box", default=None, metavar="X,Y,W,H",
        help=t("cli.arg.watermark_box"),
    )
    parser.add_argument(
        "--watermark-preview", action="store_true",
        help=t("cli.arg.watermark_preview"),
    )
    parser.add_argument(
        "-l", "--lang", default=None, metavar="LANG",
        help=t("cli.arg.lang"),
    )
    parser.add_argument(
        "--version", action="version", version=f"vilidown {__version__}",
    )
    return parser


def _fetch_media_info(client: HttpClient, ref: dict) -> dict:
    """根据输入类型获取视频或番剧信息。"""
    if ref["kind"] == "video":
        return fetch_video_pages(client, ref)
    return fetch_bangumi_pages(client, ref)


def _setup_language(raw_argv: list[str]) -> int | None:
    """在 argparse 之前确定语言；返回非 None 表示应直接退出。"""
    lang_arg = extract_lang_arg(raw_argv)
    try:
        set_language(lang_arg)
    except ValueError:
        # 语言代码无效时先回到默认语言，再用默认语言提示错误。
        set_language(DEFAULT_LANGUAGE)
        print(
            f"{t('common.error')}: "
            f"{t('cli.error.unsupported_lang', lang=lang_arg)}",
            file=sys.stderr,
        )
        return 2
    return None


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(argv if argv is not None else sys.argv[1:])

    # 必须在 build_parser 之前设置语言，这样 --help 也会使用指定语言。
    setup_result = _setup_language(raw_argv)
    if setup_result is not None:
        return setup_result

    parser = build_parser()
    args = parser.parse_args(raw_argv)

    # 把 -i / -o 设为非 argparse 必填，便于给出本地化的“缺少参数”提示。
    missing = []
    if not args.input:
        missing.append("-i/--input")
    if not args.output:
        missing.append("-o/--output")
    if missing:
        print(
            f"{t('common.error')}: "
            f"{t('cli.error.missing_required', args=', '.join(missing))}",
            file=sys.stderr,
        )
        parser.print_usage(sys.stderr)
        return 2

    # ---- 参数校验 -----------------------------------------------------
    output_kind, output_ext = classify_output(args.output)
    video_none = is_none_spec(args.video)
    audio_none = is_none_spec(args.audio)

    if video_none and audio_none:
        print(
            f"{t('common.error')}: {t('cli.error.video_audio_none')}",
            file=sys.stderr,
        )
        return 2
    if output_kind == "audio" and audio_none:
        print(
            f"{t('common.error')}: "
            f"{t('cli.error.audio_output_none', ext=output_ext)}",
            file=sys.stderr,
        )
        return 2
    if args.watermark_box:
        try:
            parse_manual_box(args.watermark_box)
        except ValueError:
            print(
                f"{t('common.error')}: "
                f"{t('watermark.invalid_box', box=args.watermark_box)}",
                file=sys.stderr,
            )
            return 2

    # ---- 准备网络客户端和 ffmpeg -------------------------------------
    cookie = merge_cookie_strings(
        args.cookie,
        read_cookie_file(args.cookie_file) if args.cookie_file else "",
    )
    client = HttpClient(cookie=cookie)

    ffmpeg = args.ffmpeg or "ffmpeg"
    if (
        not args.list_formats
        and shutil.which(ffmpeg) is None
        and not os.path.isfile(ffmpeg)
    ):
        print(
            f"{t('common.error')}: "
            f"{t('cli.error.ffmpeg_missing', ffmpeg=ffmpeg)}",
            file=sys.stderr,
        )
        return 2

    show_progress = not args.no_progress

    # ---- 解析输入、获取媒体信息 --------------------------------------
    try:
        ref = parse_input(client, args.input)
        info = _fetch_media_info(client, ref)
    except BiliError as exc:
        print(f"{t('common.error')}: {exc}", file=sys.stderr)
        return 1

    all_pages = info["pages"]
    if not all_pages:
        print(
            f"{t('common.error')}: {t('cli.error.no_pages')}",
            file=sys.stderr,
        )
        return 1

    # -p 优先；未指定 -p 时兼容链接中的 ?p=N；番剧链接带 ep 时默认只下载该集。
    page_spec = args.page
    if page_spec is None and ref.get("page"):
        page_spec = str(ref["page"])
    try:
        pages = select_pages(all_pages, page_spec, ref.get("ep_id"))
    except BiliError as exc:
        print(f"{t('common.error')}: {exc}", file=sys.stderr)
        return 1

    # ---- 仅列出清晰度 ------------------------------------------------
    if args.list_formats:
        page = pages[0]
        try:
            data = fetch_playurl(client, page)
            print_formats(info, page, data)
        except BiliError as exc:
            print(f"{t('common.error')}: {exc}", file=sys.stderr)
            return 1
        return 0

    # ---- 逐个分 P 下载 -----------------------------------------------
    default_ext = output_ext or ".mp4"
    used_paths: set[str] = set()
    args._used_paths = used_paths  # type: ignore[attr-defined]

    failures = 0
    for index, page in enumerate(pages, start=1):
        # 单 P 用视频标题；多 P 用分 P 名。
        name = info.get("title") if not info.get("multi") else page.get("part")
        name = name or info.get("title") or page.get("part") or t("common.video")
        out_path = make_output_path(
            args.output, name, index, len(pages), default_ext,
            page_no=page.get("page"),
        )

        if len(pages) > 1:
            print("\n" + t(
                "cli.status.page",
                index=index,
                total=len(pages),
                title=page.get("part") or info.get("title"),
            ))
        else:
            print("\n" + t("cli.status.download", title=info.get("title")))

        try:
            process_page(
                client, ffmpeg, info, page, args,
                output_kind, default_ext, out_path, show_progress,
            )
        except KeyboardInterrupt:
            print("\n" + t("cli.status.cancelled"), file=sys.stderr)
            return 130
        except BiliError as exc:
            failures += 1
            print(f"{t('common.error')}: {exc}", file=sys.stderr)
            if len(pages) == 1:
                return 1
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"{t('common.error')}: {exc}", file=sys.stderr)
            if len(pages) == 1:
                return 1

    if failures:
        print(
            "\n" + t("cli.status.failures", count=failures),
            file=sys.stderr,
        )
        return 1
    return 0
