# -*- coding: utf-8 -*-
"""批量检测 102105 图上是否有违规词（用 OCR 不可靠，这里按文件名判定）。

违规词出现在 `102105-通用_三块*.png` 这类图文拼图：
  TELALEO SPF / UPF protection / protect your head from wind
这些图**跳过不用**。

干净可用的图：
  · 各货号专属色卡：`102105-6Set*_去标.jpg`、`102105-通用2_*.jpg`、
    `102105-通用_三块*_去logo_v1.png` 中「去logo」的那批也需确认
  · 真人图：`通用-1.jpg`、`通用-2.jpg`、`通用-5.jpg`
  · 各货号专属：`3BHL.jpg`、`3C-1.jpg`、`BD-*.jpg`

⚠ 本脚本只做「文件筛选清单」，不改内容。
"""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\102105")

# 明确含违规文案的图（拼图带 UPF/wind/TELALEO 说明）
BLOCK = ("三块军绿红黑_去logo", "三块黑灰藏青_去logo", "三块换浅蓝绿棕")


def clean_images(folder: str) -> list[str]:
    d = SRC / ("102105-%s" % folder)
    out = []
    for p in sorted(d.iterdir()):
        if p.suffix.lower() not in (".png", ".jpg", ".jpeg"):
            continue
        if any(b in p.name for b in BLOCK):
            continue
        out.append(p.name)
    return out


def main() -> int:
    for folder in ("3BGR", "3BHL", "3SetC", "6SetA", "6SetB", "6SetC", "6SetD", "6SetE"):
        print("%-7s" % folder, ", ".join(clean_images(folder)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
