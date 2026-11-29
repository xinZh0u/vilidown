# -*- coding: utf-8 -*-
"""极简多语言支持。

支持三种界面语言：
- zh-Hans：简体中文
- zh-Hant：繁体中文
- en：英语

翻译文本存放在 ``locales/*.json``。默认根据系统环境变量
（LC_ALL / LC_MESSAGES / LANG / LANGUAGE）自动判断，也可以用
``--lang`` 手动指定。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

DEFAULT_LANGUAGE = "zh-Hans"
SUPPORTED_LANGUAGES = ("zh-Hans", "zh-Hant", "en")
LANGUAGE_LABELS = {
    "zh-Hans": "简体中文",
    "zh-Hant": "繁體中文",
    "en": "English",
}

_LOCALE_DIR = Path(__file__).resolve().parent / "locales"


def _load_catalogs() -> dict[str, dict[str, str]]:
    catalogs: dict[str, dict[str, str]] = {}
    for lang in SUPPORTED_LANGUAGES:
        path = _LOCALE_DIR / f"{lang}.json"
        try:
            with path.open("r", encoding="utf-8") as file_obj:
                data = json.load(file_obj)
            catalogs[lang] = {str(key): str(value) for key, value in data.items()}
        except (OSError, json.JSONDecodeError):
            # 某个语言文件损坏时仍保证程序能启动，空表会回退到默认语言。
            catalogs[lang] = {}
    return catalogs


_CATALOGS = _load_catalogs()
_current_language = DEFAULT_LANGUAGE


def normalize_language(value: str | None) -> str | None:
    """把 zh_CN / zh-TW / en_US.UTF-8 等写法统一成内部语言代码。"""
    if not value:
        return None

    text = str(value).strip()
    if not text:
        return None

    # LANGUAGE 可能是 "zh_CN:en_US" 这种冒号分隔列表。
    text = text.split(":", 1)[0]
    # 去掉 .UTF-8 之类的编码后缀，统一成下划线形式。
    text = text.split(".", 1)[0].replace("-", "_").lower()

    if text in ("zh_hans", "zh_cn", "zh_sg", "zh", "chinese", "simplified"):
        return "zh-Hans"
    if text in ("zh_hant", "zh_tw", "zh_hk", "zh_mo", "traditional"):
        return "zh-Hant"
    if text.startswith("zh_hant") or text.startswith("zh_tw") or text.startswith("zh_hk"):
        return "zh-Hant"
    if text.startswith("zh"):
        return "zh-Hans"
    if text == "en" or text.startswith("en_"):
        return "en"
    return None


def detect_language() -> str:
    """根据系统环境变量选择语言，找不到时回退到简体中文。"""
    for variable in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        lang = normalize_language(os.environ.get(variable))
        if lang:
            return lang
    return DEFAULT_LANGUAGE


def set_language(value: str | None) -> str:
    """切换当前语言；不支持时抛出 ValueError。"""
    global _current_language
    if value is None:
        _current_language = detect_language()
        return _current_language

    lang = normalize_language(value)
    if lang is None:
        raise ValueError(str(value))
    _current_language = lang
    return lang


def get_language() -> str:
    return _current_language


def extract_lang_arg(argv: list[str]) -> str | None:
    """在 argparse 之前预扫描 --lang/-l，让 --help 也能使用指定语言。"""
    for index, arg in enumerate(argv):
        if arg in ("--lang", "-l"):
            if index + 1 < len(argv):
                return argv[index + 1]
            return None
        if arg.startswith("--lang="):
            return arg.split("=", 1)[1]
    return None


def t(key: str, **kwargs: Any) -> str:
    """取当前语言的文本并填充占位符。

    如果当前语言缺少某个 key，会回退到简体中文；再找不到就返回 key，
    便于开发时快速发现遗漏。
    """
    catalog = _CATALOGS.get(_current_language, {})
    text = catalog.get(key)
    if text is None:
        text = _CATALOGS.get(DEFAULT_LANGUAGE, {}).get(key, key)

    if kwargs:
        try:
            text = text.format(**kwargs)
        except (KeyError, ValueError):
            # 翻译文件写错时不要把程序弄崩，直接展示原文。
            pass
    return text
