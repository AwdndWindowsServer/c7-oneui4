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

echo "[panel-dts] 打开 CONFIG_PANEL_S6E3FA3_AMS568HN31_FHD"
if ! grep -q '^CONFIG_PANEL_S6E3FA3_AMS568HN31_FHD=y' "$DEFCONFIG"; then
  echo 'CONFIG_PANEL_S6E3FA3_AMS568HN31_FHD=y' >> "$DEFCONFIG"
fi
# 只留一个面板：AMS598KH01 那版不是 chn 的屏，别把它一起编进去
sed -i '/^CONFIG_PANEL_S6E3FA3_AMS598KH01_FHD=y/d' "$DEFCONFIG"
sed -i '/^CONFIG_PANEL_S6E3FA3_AMS520MV01_FHD=y/d' "$DEFCONFIG"

echo "[panel-dts] 完成："
grep -n 'PANEL_S6E3FA3\|FB_MSM_MDSS_SAMSUNG' "$DEFCONFIG" | sed 's/^/    /'
