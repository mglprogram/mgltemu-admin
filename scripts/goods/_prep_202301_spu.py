# -*- coding: utf-8 -*-
"""202301 七个货号的图片准备（3:4 / 1340x1785）。

每个货号目录里：
  · 1 张**专属色卡**（文件名因货号而异，见 MAIN 映射）
  · 5 张共用图（正面/背面/模特/场景/面料），MD5 与其它货号相同

顺序口径（沿用 207310 的图位经验）：
  色卡/售卖品体现 → 真人正面 → 真人背面 → 细节特写 → 场景
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC_ROOT = Path(r"D:\together\货号\运动户外\运动户外\图库\202301")
OUT_ROOT = Path(r"D:\AI-workplace\TEMU\out\202301-spu")

#: 货号 → 专属色卡文件名
MAIN = {
    "7SetA":  "102105-7Set_inset黑_v2.png",
    "10SetA": "102105-10Set_无Logo_v2.png",
    "10SetB": "102105-10Set_酒红白蓝灰黑x2_v8.png",
    "10SetC": "102105-10Set_浅蓝绿粉亮灰黑x2_v7.png",
    "12SetA": "102105-12Set_七加五_v2.jpg",
    "12SetB": "102105-12Set_七加浅蓝绿粉卡其黑_v1.jpg",
    "14SetA": "102105-14Set_七色x2_v2.jpg",
}

#: 共用图的固定顺序（内容已人工辨认）
COMMON = [
    ("微信图片_20231226114513.jpg", "真人正面"),
    ("微信图片_20231226114526.jpg", "真人背面"),
    ("微信图片_20240410204353.jpg", "细节特写"),
    ("微信图片_20240410204355.jpg", "场景"),
    ("微信图片_20240527171256.jpg", "适用场景合集"),
]


def main() -> int:
    for code, main_name in MAIN.items():
        src_dir = SRC_ROOT / ("202301-%s" % code)
        if not src_dir.is_dir():
            print("!! 源目录不存在: %s" % src_dir, file=sys.stderr)
            return 2
        out_dir = OUT_ROOT / code / "img"
        rows: list[dict] = []
        items = [(main_name, "售卖品体现")] + COMMON
        for idx, (name, slot) in enumerate(items, 1):
            src = src_dir / name
            if not src.is_file():
                print("  !! 缺图 %s / %s" % (code, name), file=sys.stderr)
                continue
            dst = out_dir / ("%02d_%s.jpg" % (idx, src.stem))
            info = fit_to_34(src, dst)
            info["slot"] = slot
            info["order"] = idx
            rows.append(info)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print("%-8s %d 张 | %s" % (code, len(rows),
                                   ", ".join(r["slot"] for r in rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
