#!/bin/sh
# -*- coding: utf-8 -*-
#
# vilidown 卸载脚本
#
# 默认卸载：
#   /usr/local/lib/vilidown/
#   /usr/local/bin/vilidown
#
# 用法：
#   sudo ./uninstall.sh              # 卸载 /usr/local
#   ./uninstall.sh --user            # 卸载 ~/.local，无需 sudo
#   sudo PREFIX=/usr ./uninstall.sh  # 卸载自定义安装前缀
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

log() {
    printf '%s\n' "$*"
}

fail() {
    printf '错误: %s\n' "$*" >&2
    exit 1
}

if [ "$(id -u)" -ne 0 ]; then
    case "$PREFIX" in
        "$HOME"/*) ;;
        *)
            fail "需要 root 权限，请使用: sudo ./uninstall.sh 或 ./uninstall.sh --user"
            ;;
    esac
fi

log "卸载 vilidown ..."

# 先删除命令软链接，再删除程序目录。
if [ -e "$BINDIR/vilidown" ] || [ -L "$BINDIR/vilidown" ]; then
    rm -f "$BINDIR/vilidown"
    log "已删除: $BINDIR/vilidown"
else
    log "未找到: $BINDIR/vilidown（可能未安装）"
fi

if [ -d "$LIBDIR" ]; then
    rm -rf "$LIBDIR"
    log "已删除: $LIBDIR"
else
    log "未找到: $LIBDIR（可能未安装）"
fi

log "卸载完成。"
