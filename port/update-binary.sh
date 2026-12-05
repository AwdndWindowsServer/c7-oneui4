#!/sbin/sh
# =============================================================================
#  C7 (c7ltechn / SM-C7000) 卡刷包 update-binary
#
#  用 shell 直接 dd 写 boot / system，不依赖 recovery 自带的 libc 版本
#  （A12 出来的 updater 二进制在 TWRP 3.x 上常常跑不起来）。
#  TWRP 会以:  update-binary <api> <outfd> <zipfile>  调用本脚本。
# =============================================================================
set -u

OUTFD="${2:-1}"
ZIPFILE="${3:-}"
BYNAME=/dev/block/bootdevice/by-name
BOOTPART="$BYNAME/boot"
SYSPART="$BYNAME/system"

ui_print() {
    echo "ui_print $*" >&"$OUTFD" 2>/dev/null || echo "$*"
    echo "ui_print " >&"$OUTFD" 2>/dev/null || true
}

set_progress() {
    echo "set_progress $1" >&"$OUTFD" 2>/dev/null || true
}

fail() {
    ui_print "!! 失败: $*"
    echo "ROM 刷入失败: $*" >&"$OUTFD" 2>/dev/null || true
    exit 1
}

[ -n "$ZIPFILE" ] || fail "没有拿到 zip 路径（\$3 为空）"
[ -f "$ZIPFILE" ] || fail "找不到 zip: $ZIPFILE"
[ -e "$BOOTPART" ] || fail "找不到 boot 分区: $BOOTPART"
[ -e "$SYSPART" ] || fail "找不到 system 分区: $SYSPART"

UNZIP=unzip
command -v unzip >/dev/null 2>&1 || UNZIP="busybox unzip"

ui_print "=================================================="
ui_print " Samsung Galaxy C7  SM-C7000 / c7ltechn"
ui_print " LineageOS 19.1 (Android 12) · One UI 风格移植版"
ui_print "=================================================="
ui_print ""

set_progress 0.02

ui_print ">> 写入 boot 分区（内核 + ramdisk，约 15 MB）"
$UNZIP -p "$ZIPFILE" boot.img 2>/dev/null | dd of="$BOOTPART" bs=1M || fail "写 boot 失败"
sync
set_progress 0.10

ui_print ">> 写入 system 分区（约 3.5 GB，需要 3~8 分钟，请勿断电）"
$UNZIP -p "$ZIPFILE" system.img 2>/dev/null | dd of="$SYSPART" bs=4M || fail "写 system 失败"
sync
set_progress 0.95

ui_print ""
ui_print ">> 完成。"
ui_print ""
ui_print "重要：第一次进系统前请【格式化 Data】"
ui_print "      否则旧数据会让系统起不来。"
ui_print "      事先备份 EFS / modemst1 / modemst2 / persist。"
ui_print "首次开机 3~10 分钟属正常。"
set_progress 1.0
exit 0
