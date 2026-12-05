#!/bin/bash
# =============================================================================
#  fbcon-setup.sh — 给 C7 的 4.9 内核打开「屏幕上的内核日志」
#
#  背景：这台机器没有串口、没有 netconsole、DTB 里也没有 ramoops，
#  系统一死就什么都看不到（黑屏 → 十几秒后硬复位）。
#  把 VT + framebuffer console 打开后，内核和 init 的早期输出会直接打在屏幕上，
#  出问题时拍张照就能定位卡在哪一步。
#
#  用法: fbcon-setup.sh <kernel 树>
# =============================================================================
set -euo pipefail
K="${1:?用法: fbcon-setup.sh <kernel 树>}"
DEF="$K/arch/arm64/configs/c7ltechn_defconfig"
[ -f "$DEF" ] || { echo "[fbcon] 找不到 $DEF"; exit 1; }

log() { printf '[fbcon] %s\n' "$*"; }

# 文件末尾没换行时，printf >> 会把新行粘到上一行，kconfig 会静默丢掉
[ -n "$(tail -c 1 "$DEF" || true)" ] && printf '\n' >> "$DEF"

add_def() {
    local key="$1" val="$2"
    if grep -qE "^${key}=" "$DEF"; then
        sed -i "s|^${key}=.*|${key}=${val}|" "$DEF"
    else
        echo "${key}=${val}" >> "$DEF"
    fi
    log "  ${key}=${val}"
}

log "打开虚拟终端 / 帧缓冲控制台（让内核日志显示在屏幕上）"
add_def CONFIG_VT                       y
add_def CONFIG_VT_CONSOLE               y
add_def CONFIG_HW_CONSOLE               y
add_def CONFIG_DUMMY_CONSOLE            y
add_def CONFIG_FRAMEBUFFER_CONSOLE      y
add_def CONFIG_FRAMEBUFFER_CONSOLE_DETECT_PRIMARY y
add_def CONFIG_FONTS                    y
add_def CONFIG_FONT_8x16                y
add_def CONFIG_FONT_AUTOSELECT          y

# panic 之后就停住别重启，屏幕上的 panic 信息才能被拍下来
log "panic 后不重启（保留屏幕上的崩溃信息）"
add_def CONFIG_PANIC_TIMEOUT            0
add_def CONFIG_PSTORE                   y
add_def CONFIG_PSTORE_RAM               y
add_def CONFIG_PSTORE_CONSOLE           y

log "完成。defconfig 尾部："
tail -n 12 "$DEF" | sed 's/^/    /'
