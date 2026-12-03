#!/bin/bash
# =============================================================================
#  pack-system.sh — 从 donor 卡刷包还原并组装 C7 的 system.img
#
#  donor（mido LineageOS 19.1 / Android 12）里 vendor 是写在 cust 分区的，
#  C7 没有 cust，所以把 donor 的 vendor 并进 /system/vendor（system-as-root），
#  顺手清掉 C7 上不存在的分区挂载行，再把系统字体换成三星 One UI Sans。
#
#  用法: bash tools/pack-system.sh
#  前置: t tools 里要有 sdat2img.py；需要 root（loop mount）
#  产物: work/build/system.img（3,770,679,296 B 的 ext4）
# =============================================================================
set -euo pipefail
PROJ_ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
source "$PROJ_ROOT/port/config.sh"

D="$WORK/donor"
BUILD="$WORK/build"
MNT="$WORK/mnt"
MNT_VEN="$WORK/mnt_ven"
FONT_SRC="${FONT_SRC:-$PROJ_ROOT/assets/fonts/OneUISans-VF.ttf}"

mkdir -p "$D" "$BUILD"

log() { echo "==> $*"; }

# ---------------------------------------------------------------- 1. donor
log "[1/5] 取 donor: $DONOR_NAME"
cd "$D"
if [ ! -s "$DONOR_NAME" ]; then
  curl -fL --retry 3 -o "$DONOR_NAME.part" "$DONOR_URL"
  mv -f "$DONOR_NAME.part" "$DONOR_NAME"
fi
mkdir -p x
unzip -o -q "$DONOR_NAME" -d x

for p in system vendor; do
  [ -s "x/$p.new.dat" ] || { log "    解压 $p.new.dat.br …"; brotli -d -f "x/$p.new.dat.br" -o "x/$p.new.dat"; }
  [ -s "x/$p.img" ]     || { log "    sdat2img $p …";        python3 "$TOOLS/sdat2img.py" "x/$p.transfer.list" "x/$p.new.dat" "x/$p.img"; }
  log "    $p.img = $(stat -c%s "x/$p.img") B"
done

# donor boot.img 拆包：40-make-bootimg.sh 要 $WORK/donor/donor-boot/ramdisk.cpio
if [ ! -s "$D/donor-boot/ramdisk.cpio" ]; then
  log "    拆 donor boot.img → $D/donor-boot"
  python3 "$TOOLS/bootimg.py" unpack "$D/x/boot.img" "$D/donor-boot" >/dev/null
fi

# ---------------------------------------------------------------- 2. 扩到 C7 分区大小
SYS="$BUILD/system.img"
log "[2/5] 还原到 $SYS（目标 $SYSTEM_IMG_SIZE B）"
rm -f "$SYS"
cp --sparse=always "$D/x/system.img" "$SYS"
truncate -s "$SYSTEM_IMG_SIZE" "$SYS"
e2fsck -fy "$SYS" >/dev/null 2>&1 || true
resize2fs "$SYS"

# ---------------------------------------------------------------- 3. 并 vendor
log "[3/5] 把 donor 的 vendor 并进 /system/vendor"
umount "$MNT" 2>/dev/null || true
umount "$MNT_VEN" 2>/dev/null || true
mkdir -p "$MNT" "$MNT_VEN"
mount -o loop,rw "$SYS" "$MNT"
mount -o loop,ro "$D/x/vendor.img" "$MNT_VEN"
mkdir -p "$MNT/vendor"
rsync -a --delete "$MNT_VEN/" "$MNT/vendor/"
log "    vendor 大小: $(du -sh "$MNT/vendor" | cut -f1)"

# ---------------------------------------------------------------- 4. C7 化的修补
log "[4/5] fstab / 字体修补"
for f in "$MNT/system/etc/fstab.qcom" "$MNT/vendor/etc/fstab.qcom" "$MNT/system/vendor/etc/fstab.qcom"; do
  [ -f "$f" ] || continue
  cp -a "$f" "$f.orig"
  # C7 没有 vendor/product/odm/cust 分区，这些挂载行会让 first-stage init 卡住
  awk '!/by-name\/(cust|product|odm|config)|^[[:space:]]*\/(vendor|product|odm|cust)[[:space:]]/' "$f.orig" > "$f"
  log "    $f 行数 $(wc -l < "$f.orig") -> $(wc -l < "$f")"
done

# 无屏幕时的救命通道：让 adbd 默认就在 USB 上起来、不用点授权
BP="$MNT/system/build.prop"
if [ -f "$BP" ] && ! grep -q '^# C7 debug$' "$BP"; then
  cat >> "$BP" <<'EOF'

# C7 debug
persist.sys.usb.config=adb
persist.adb.notify=0
ro.adb.secure=0
EOF
  log "    build.prop 追加 adb 默认开启"
fi

if [ -f "$FONT_SRC" ] && [ -f "$MNT/system/fonts/Roboto-Regular.ttf" ]; then
  cp -f "$FONT_SRC" "$MNT/system/fonts/Roboto-Regular.ttf"
  log "    系统字体换成 $(basename "$FONT_SRC")"
else
  log "    ! 没换字体（$FONT_SRC 或 Roboto-Regular.ttf 不存在）"
fi

sync
umount "$MNT_VEN"
umount "$MNT"

log "[5/5] 完成: $SYS ($(stat -c%s "$SYS") B)"
