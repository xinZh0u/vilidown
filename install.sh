#!/bin/sh
# -*- coding: utf-8 -*-
#
# vilidown 安装脚本
#
# 默认安装到：
#   /usr/local/lib/vilidown/       程序与 Python 包
#   /usr/local/bin/vilidown        可执行命令
#
# 用法：
#   sudo ./install.sh              # 安装到 /usr/local
#   ./install.sh --user            # 安装到 ~/.local，无需 sudo
#   sudo PREFIX=/usr ./install.sh  # 自定义安装前缀
#
set -eu

PREFIX="${PREFIX:-}"
USER_INSTALL=0
for arg in "$@"; do
    case "$arg" in
        --user)
            USER_INSTALL=1
            ;;
        --prefix=*)
            PREFIX="${arg#*=}"
            ;;
        -h|--help)
            sed -n '2,16p' "$0"
            exit 0
            ;;
        *)
            printf '错误: 未知参数 %s\n' "$arg" >&2
            exit 1
            ;;
    esac
done

if [ "$USER_INSTALL" -eq 1 ]; then
    PREFIX="${HOME}/.local"
fi
PREFIX="${PREFIX:-/usr/local}"
BINDIR="${PREFIX}/bin"
LIBDIR="${PREFIX}/lib/vilidown"

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SOURCE_ENTRY="${SCRIPT_DIR}/vilidown"
SOURCE_PKG="${SCRIPT_DIR}/vilidown_cli"
SOURCE_LOCALES="${SOURCE_PKG}/locales"

log() {
    printf '%s\n' "$*"
}

fail() {
    printf '错误: %s\n' "$*" >&2
    exit 1
}

# 系统目录需要 root；安装到自己的 HOME 下则允许普通用户执行。
if [ "$(id -u)" -ne 0 ]; then
    case "$PREFIX" in
        "$HOME"/*) ;;
        *)
            fail "需要 root 权限，请使用: sudo ./install.sh 或 ./install.sh --user"
            ;;
    esac
fi

# 基础环境检查。
command -v python3 >/dev/null 2>&1 || fail "找不到 python3，请先安装 Python 3.10+"
[ -f "$SOURCE_ENTRY" ] || fail "找不到程序入口: $SOURCE_ENTRY"
[ -d "$SOURCE_PKG" ] || fail "找不到 Python 包目录: $SOURCE_PKG"
[ -d "$SOURCE_LOCALES" ] || fail "找不到语言文件目录: $SOURCE_LOCALES"

if ! command -v ffmpeg >/dev/null 2>&1; then
    log "警告: 找不到 ffmpeg，下载后合并/转码会失败。"
    log "      请先安装 ffmpeg，例如: sudo apt install ffmpeg"
fi

log "安装 vilidown 到 ${LIBDIR} ..."

# 创建目标目录。
install -d -m 755 "$BINDIR"
install -d -m 755 "$LIBDIR"
install -d -m 755 "$LIBDIR/vilidown_cli"
install -d -m 755 "$LIBDIR/vilidown_cli/locales"

# 复制入口、Python 包和语言文件。只复制 .py/.json，避免把 __pycache__ 带进系统目录。
install -m 755 "$SOURCE_ENTRY" "${LIBDIR}/vilidown"
for file in "$SOURCE_PKG"/*.py; do
    [ -f "$file" ] || continue
    install -m 644 "$file" "${LIBDIR}/vilidown_cli/"
done
for file in "$SOURCE_LOCALES"/*.json; do
    [ -f "$file" ] || continue
    install -m 644 "$file" "${LIBDIR}/vilidown_cli/locales/"
done

# 创建命令软链接。入口使用 realpath 定位包，所以软链后仍能正常工作。
ln -sfn "${LIBDIR}/vilidown" "${BINDIR}/vilidown"

log ""
if "${BINDIR}/vilidown" --version >/dev/null 2>&1; then
    log "安装完成: ${BINDIR}/vilidown"
    "${BINDIR}/vilidown" --version
    log ""
    log "使用示例:"
    log "  vilidown -i 'BVxxxxxxxxxx' -o './videos/*.mp4'"
    if [ "$USER_INSTALL" -eq 1 ]; then
        log ""
        log "提示: 请确认 ${BINDIR} 已在 PATH 中。"
    fi
else
    fail "安装后无法执行 ${BINDIR}/vilidown，请检查 Python 环境"
fi
