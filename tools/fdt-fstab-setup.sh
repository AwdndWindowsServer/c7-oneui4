#!/bin/bash
# fdt-fstab-setup.sh — 给 C7 的 4.9 板级 DTS 补 /firmware/android/fstab 节点
#
#   用法: bash tools/fdt-fstab-setup.sh [内核树路径]    # 默认 work/kernel-4.9
#
# 为什么需要这一步：
#   donor(mido) 的 boot ramdisk 里**没有 fstab 文件**，它是靠 DTB 里的
#   /firmware/android/fstab 节点告诉 first-stage init 怎么挂 /system 的：
#       &firmware { android { fstab { compatible="android,fstab";
#           vendor { dev = ".../by-name/cust"; fsmgr_flags="wait"; };
#           system { compatible="android,system"; dev=".../by-name/system";
#                    type="ext4"; mnt_flags="ro,barrier=1,discard";
#                    fsmgr_flags="wait"; status="okay"; }; }; };
#   C7 的 DTB（我们自己的 c7ltechn）里只有 /firmware/android/vbmeta，
#   **没有 fstab 节点** —— 三星 aboot 只会把我们 QCDT 里 C7 的 DTB 交给内核，
#   所以 first-stage init 拿不到 fstab，挂不上 /system，直接黑屏/重启。
#   这里补上同样的节点（vendor 不需要，donor 的 vendor 已并进 /system/vendor）。
set -euo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
K="${1:-$ROOT/work/kernel-4.9}"

DTS="$K/arch/arm64/boot/dts/qcom/msm8953-c7ltechn.dts"
[ -s "$DTS" ] || { echo "[fdt-fstab] 找不到板级 dts: $DTS" >&2; exit 1; }

if grep -q 'firmware/android/fstab\|android,fstab' "$DTS"; then
  echo "[fdt-fstab] dts 里已有 fstab 节点，跳过"
  exit 0
fi

# &firmware 标签必须存在（msm8953 dtsi 里定义），否则编译会失败
if ! grep -rqs 'firmware: firmware' "$K/arch/arm64/boot/dts/qcom/" ; then
  echo "[fdt-fstab] 警告: 内核树里找不到 &firmware 标签，跳过（ramdisk 里的 fstab.qcom 仍会生效）" >&2
  exit 0
fi

cat >> "$DTS" <<'DTSX'

/* ---------------------------------------------------------------
 * first-stage mount 用的 fstab（C7 的 DTB 里原本没有这个节点，
 * donor 的 ramdisk 也不带 fstab 文件 —— 不补就挂不上 /system）
 * --------------------------------------------------------------- */
&firmware {
	android {
		fstab {
			compatible = "android,fstab";
			system {
				compatible = "android,system";
				dev = "/dev/block/bootdevice/by-name/system";
				type = "ext4";
				mnt_flags = "ro,barrier=1,discard";
				fsmgr_flags = "wait,first_stage_mount";
				status = "okay";
			};
		};
	};
};
DTSX
echo "[fdt-fstab] 已把 /firmware/android/fstab 追加到 $(basename "$DTS")"
