# -*- coding: utf-8 -*-
"""207203 两个货号的图片准备（3:4 / 1340x1785）。

源目录：1 张专属人数色卡 + 5 张共用图。

图位顺序：
  售卖品体现（人数色卡）→ 真人正面 → 卖点 → 细节 → 多角度展示 → 版型

⚠ 图库图名是「2 拷贝.jpg」这种，按内容而非名字排：
  2 拷贝       = 真人正面（黑，戴白帽）
  3 拷贝       = 卖点四宫格（High Elastic / Ultra soft / Breathable / Lightweight）
  4 拷贝.jpg1  = 细节三段（CREW NECK / CROPPED DESIGN / LOOSE FIT）
  5 拷贝       = 多角度 Front / Side / Back
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\207203")
OUT = Path(r"D:\AI-workplace\TEMU\out\207203-spu")

#: 共用图（顺序即图位）
COMMON = [
    ("2 拷贝.jpg", "真人正面"),
    ("3 拷贝.jpg", "卖点"),
    ("4 拷贝.jpg1.jpg", "细节特写"),
    ("5 拷贝.jpg", "多角度展示"),
    ("2 拷贝.jpg1.jpg", "版型效果"),
]

MAIN = {
    "5SetA":  "五色短袖_印花换纯色_v1.jpg",
    "10SetA": "十件短袖_灰粉互换加角标_v3.jpg",
}


def main() -> int:
    for code, main_name in MAIN.items():
        out_dir = OUT / code / "img"
        out_dir.mkdir(parents=True, exist_ok=True)
        rows: list[dict] = []

        src = SRC / ("207203-%s" % code) / main_name
        if not src.is_file():
            raise SystemExit("缺主图: %s" % src)
        dst = out_dir / ("01_%s.jpg" % src.stem)
        info = fit_to_34(src, dst)
        info["slot"] = "售卖品体现"
        info["order"] = 1
        rows.append(info)

        idx = 2
        for name, slot in COMMON:
            p = SRC / ("207203-%s" % code) / name
            if not p.is_file():
                print("  !! 缺图 %s" % p, file=sys.stderr)
                continue
            dst = out_dir / ("%02d_%s.jpg" % (idx, p.stem))
            info = fit_to_34(p, dst)
            info["slot"] = slot
            info["order"] = idx
            rows.append(info)
            idx += 1

        (out_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print("%-8s %d 张 | %s" % (code, len(rows), ", ".join(r["slot"] for r in rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
