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
#   sudo ./uninstall.sh
#   sudo PREFIX=/usr ./uninstall.sh   # 卸载自定义安装前缀
#
set -eu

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
    fail "需要 root 权限，请使用: sudo ./uninstall.sh"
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
