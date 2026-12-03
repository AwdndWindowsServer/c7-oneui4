#!/bin/bash
# panel-dts-setup.sh — 把 C7 的 S6E3FA3 AMS568HN31 面板节点接进 4.9 板级 DTS
#
#   用法: bash tools/panel-dts-setup.sh [内核树路径]    # 默认 work/kernel-4.9
#
# 为什么需要这一步：
#   4.9 的 msm8953-c7ltechn.dts 只有 scaffold（pinctrl/i2c/触摸/电池…），
#   mdss_dsi0 / mdss_mdp 的控制器节点来自 msm8953-mdss.dtsi（有的），
#   但**面板节点本身没人加** —— 面板驱动按 qcom,mdss-dsi-panel-name 在
#   DT 里找自己，找不到就 probe 不上，屏幕永远是黑的。
#   面板 dtsi 原本在三星 3.18 驱动目录里（drivers/video/fbdev/msm/samsung/
#   S6E3FA3_AMS568HN31/dsi_panel_*_fhd_octa_cmd.dtsi），由
#   panel-framework-setup.sh 一起拷进内核树，这里把它 include 进板级 DTS，
#   并把 mdss_dsi0 的 qcom,dsi-pref-prim-pan 指过去。
#
#   取值全部照抄三星 3.18 的 msm8953-sec-c7lte_chn-r04.dts：
#     qcom,platform-te-gpio      = &tlmm 24 0
#     qcom,platform-reset-gpio   = &tlmm 50 0
#     qcom,platform-enable-gpio  = &tlmm 94 0
#     samsung,esd-irq-gpio1      = &tlmm 65 0
#   pinctrl 用 C7 scaffold 里的 c7_mdss_dsi_active/suspend + pinctrl.dtsi 的
#   mdss_te_active/suspend（三星原厂用的也是这两组）。
set -euo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
K="${1:-$ROOT/work/kernel-4.9}"

DTS="$K/arch/arm64/boot/dts/qcom/msm8953-c7ltechn.dts"
PANEL_DIR="$K/drivers/video/fbdev/msm/samsung/S6E3FA3_AMS568HN31"
PANEL_DTSI="$PANEL_DIR/dsi_panel_S6E3FA3_AMS568HN31_fhd_octa_cmd.dtsi"
DEFCONFIG="$K/arch/arm64/configs/c7ltechn_defconfig"

[ -d "$K" ]  || { echo "找不到内核树: $K"; exit 1; }
[ -f "$DTS" ] || { echo "找不到板级 DTS: $DTS"; exit 1; }
[ -f "$PANEL_DTSI" ] || { echo "找不到面板 dtsi: $PANEL_DTSI（先跑 panel-framework-setup.sh）"; exit 1; }

if grep -q 'ss_dsi_panel_S6E3FA3_AMS568HN31_FHD' "$DTS"; then
  echo "[panel-dts] $DTS 已经接过面板节点，跳过"
else
  echo "[panel-dts] 把 AMS568HN31 面板节点接进 $DTS"
  cat >> "$DTS" <<'EOF'

/* ---------------- C7 面板：三星 S6E3FA3 AMS568HN31（1080x1920 命令模式） ----------------
 * 面板节点在驱动目录里（3.18 原厂自动生成的 dtsi），挂在 &mdss_mdp 下面；
 * 谁的名字对上 qcom,mdss-dsi-panel-name，三星面板框架就 probe 谁。
 */
#include "../../../../../drivers/video/fbdev/msm/samsung/S6E3FA3_AMS568HN31/dsi_panel_S6E3FA3_AMS568HN31_fhd_octa_cmd.dtsi"

&ss_dsi_panel_S6E3FA3_AMS568HN31_FHD {
	samsung,esd-irq-gpio1 = <&tlmm 65 0>;
};

&mdss_mdp {
	qcom,mdss-pref-prim-intf = "dsi";
};

&mdss_dsi {
	hw-config = "single_dsi";
};

&mdss_dsi0 {
	/delete-property/ lab-supply;
	/delete-property/ ibb-supply;

	qcom,dsi-pref-prim-pan = <&ss_dsi_panel_S6E3FA3_AMS568HN31_FHD>;

	pinctrl-names = "mdss_default", "mdss_sleep";
	pinctrl-0 = <&c7_mdss_dsi_active &mdss_te_active>;
	pinctrl-1 = <&c7_mdss_dsi_suspend &mdss_te_suspend>;

	qcom,platform-te-gpio = <&tlmm 24 0>;
	qcom,platform-reset-gpio = <&tlmm 50 0>;
	qcom,platform-enable-gpio = <&tlmm 94 0>;
};

&mdss_dsi1 {
	/delete-property/ lab-supply;
	/delete-property/ ibb-supply;
	status = "disabled";
};
EOF
fi

# ---------------------------------------------------------------------------
# 配置自检：必须确保 samsung/ 面板框架真的被编进来
#
# 踩过的坑：第 7 次内核构建在这里挂了
#   ld.lld: error: undefined symbol: get_lcd_attached
#   >>> referenced by abov_touchkey_16xx.c:1515
# 说明 drivers/video/fbdev/msm/samsung/ 整个目录没参与编译（日志里连一条
# samsung/ 的 CC 都没有），即 CONFIG_FB_MSM_MDSS_SAMSUNG 在 .config 里不是 y。
# defconfig 里写了却没生效的常见原因：文件末尾没有换行，printf >> 把新行粘到
# 上一行尾部，kconfig 认不出来直接丢弃。所以这里先补换行，再写配置。
echo "[panel-dts] 修 defconfig 并强制打开面板框架"
DEFCONFIG="$DEFCONFIG"
[ -n "$(tail -c 1 "$DEFCONFIG")" ] && printf '\n' >> "$DEFCONFIG"

add_def() {
  grep -qxF "$1" "$DEFCONFIG" || printf '%s\n' "$1" >> "$DEFCONFIG"
}
add_def 'CONFIG_FB_MSM_MDSS=y'
add_def 'CONFIG_FB_MSM_MDSS_SAMSUNG=y'
add_def 'CONFIG_PANEL_S6E3FA3_AMS568HN31_FHD=y'
# 只留一个面板：AMS598KH01 / AMS520MV01 那两版不是 chn 的屏，别一起编
sed -i '/^CONFIG_PANEL_S6E3FA3_AMS598KH01_FHD=y/d' "$DEFCONFIG"
sed -i '/^CONFIG_PANEL_S6E3FA3_AMS520MV01_FHD=y/d' "$DEFCONFIG"

# Kconfig 必须 source 到 samsung/Kconfig，否则 FB_MSM_MDSS_SAMSUNG 是未知符号，
# 写进 defconfig 也会被 kconfig 静默丢掉。
KCONF="$K/drivers/video/fbdev/msm/Kconfig"
if [ -f "$KCONF" ] && ! grep -q 'fbdev/msm/samsung/Kconfig' "$KCONF"; then
  printf '\nsource "drivers/video/fbdev/msm/samsung/Kconfig"\n' >> "$KCONF"
  echo "[panel-dts] 给 $KCONF 补上 samsung/Kconfig 的 source"
fi

# 双保险：把目录强制编进来（obj-y），不再依赖 CONFIG 变量。
# 面板框架的 .c 内部有自己的 #ifdef 开关，无条件编进去是安全的。
SMK="$K/drivers/video/fbdev/msm/samsung/Makefile"
if [ -f "$SMK" ]; then
  sed -i 's/^obj-\$(CONFIG_FB_MSM_MDSS_SAMSUNG)[[:space:]]*+= samsung\/.*$//' "$K/drivers/video/fbdev/msm/Makefile"
  grep -q '^obj-y += samsung/' "$K/drivers/video/fbdev/msm/Makefile" || \
    printf 'obj-y += samsung/\n' >> "$K/drivers/video/fbdev/msm/Makefile"
  sed -i 's/^obj-\$(CONFIG_PANEL_S6E3FA3_AMS568HN31_FHD)[[:space:]]*+= S6E3FA3_AMS568HN31\/.*$/obj-y += S6E3FA3_AMS568HN31\//' "$SMK"
  grep -q '^obj-y += S6E3FA3_AMS568HN31/' "$SMK" || \
    printf 'obj-y += S6E3FA3_AMS568HN31/\n' >> "$SMK"
  # 目录里其它面板（A9/C5 PRO/Elite/HX…）一律不编，省时间也避免重复符号
  python3 - "$SMK" <<'PYEOF'
import re, sys
p = sys.argv[1]
out = []
for ln in open(p):
    m = re.match(r'obj-\$\(CONFIG_PANEL_[A-Z0-9_]+\)\s*\+=\s*(\S+)/', ln)
    if m and 'S6E3FA3_AMS568HN31' not in m.group(1):
        out.append('# ' + ln)
    else:
        out.append(ln)
open(p, 'w').write(''.join(out))
PYEOF
  echo "[panel-dts] Makefile 已强制: $(grep -c '^obj-y' "$SMK") 条 obj-y"
fi

echo "[panel-dts] 完成："
grep -n 'PANEL_S6E3FA3\|FB_MSM_MDSS' "$DEFCONFIG" | sed 's/^/    /'
echo "[panel-dts] samsung/ 是否会被编："
grep -n 'samsung/' "$K/drivers/video/fbdev/msm/Makefile" | sed 's/^/    /'
