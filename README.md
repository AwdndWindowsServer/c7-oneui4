# c7-oneui4

把一台三星 Galaxy C7（SM-C7000 / c7ltechn，MSM8953）刷成「One UI 4 味道」的 TWRP 卡刷包。

## 先说清楚这是什么

**不是 One UI 4 真移植。** 真移植做不到，原因写死在硬件上：

| 卡点 | 说明 |
|---|---|
| Android 12 强制 Treble | 需要独立 `/vendor` 分区和 VNDK 30；C7 是 Android 8 时代的分区表，没有 vendor 分区，`system` 只有 3.6 GB |
| 内核版本 | One UI 4 的 vendor HAL / SystemUI / Knox 绑 4.19+，C7 原厂是 3.18，主线 4.9 |
| 没有同 SoC 的 One UI 4 donor | 三星**没有** msm8953（SD625/450）的 Android 12 机型（A20s / M02s 停在 Android 11 One UI 3.1），找不到可借的 vendor |

所以做法是：**Android 12 AOSP 底座 + One UI 4 的用户态与外观**。

- 底座：红米 Note 4（mido，同 MSM8953）的 Android 12 卡刷包
- 内核：C7 自己的 4.9 内核（面板 / 触摸 / 电池 / 音频补丁沿用已验证的那套）
- 系统图标：鸿蒙图标（`HarmonyOSIcons.sketch` 里 674 个矢量，已转成 SVG）
- 应用图标：三星原厂（从 SM-S938Z 固件里提取）
- **不带 Google 服务（无 GMS）**

## 目录

```
.github/workflows/fetch-s25.yml   从三星 FUS 拉 SM-S938Z 固件（校验/解包用）
tools/sketch2svg.py               .sketch -> SVG（鸿蒙图标包，674 个）
tools/samfetch.py                 三星 FUS 查询/下载的薄封装（备用）
tools/samloader/                  samloader（GPL-3.0+，nlscc）vendored 副本
docs/                             笔记
```

## 固件

目标：`SM-S938Z` / 区域 `SBM` / `S938ZSCU1AYC1/S938ZQBM1AYC1/S938ZSCU1AYC1`（Galaxy S25 Ultra，Android 15）。

三星 FOTA 的版本清单只公布升级包体积（该版本 818.6 MiB），完整 Odin 包要大得多。本机到 GitHub / 三星 CDN 只有几十 KB/s，所以下载放到 CI 里跑，见 `fetch-s25.yml`。
