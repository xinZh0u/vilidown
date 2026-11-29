# -*- coding: utf-8 -*-
"""vilidown 的内部实现包。

入口在上一级目录的 ``vilidown`` 可执行文件，真正的命令行逻辑位于
:mod:`vilidown_cli.cli`。
"""

from .cli import main
from .config import __version__

__all__ = ["main", "__version__"]
