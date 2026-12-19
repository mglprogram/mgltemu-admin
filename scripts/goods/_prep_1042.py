# -*- coding: utf-8 -*-
"""BHY 1042 男士紧身长短袖 10 件套：图片 + 独立 1:1 素材图。

新 pipeline 要求 material_image 必须独立 1:1（>=800x800, <=2MB）。
从 10PCS 色卡裁 1000x1000 正方形素材图。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\1042\1042-10SetA")
OUT = Path(r"D:\AI-workplace\TEMU\out\1042")

ORDER = [
    "10PCS-男士紧身长袖10件套.jpg",
    "10PCS-男士紧身长短袖10件套-模特版.jpg",
    "06285695 拷贝.jpg",
    "tu3 拷贝.jpg",
    "生图专栏 (39).png",
    "16929898619af0b7c796d5c251ad08c5e6a4be96a2.jpg",
    "392903f0-733f-41c0-9ac5-144f55fe75ce.jpg",
    "06285701.jpg",
    "不好看.jpg",
]


def main():
    img_dir = OUT / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for idx, name in enumerate(ORDER, 1):
        p = SRC / name
        if not p.is_file():
            print("  !! 缺图", name, file=sys.stderr)
            continue
        dst = img_dir / ("%02d_%s.jpg" % (idx, Path(name).stem.replace(" ", "_")))
        info = fit_to_34(p, dst)
        info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
        rows.append(info)
    (img_dir / "manifest.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("共 %d 张" % len(rows))

    src = SRC / ORDER[0]
    im = Image.open(src).convert("RGB")
    w, h = im.size
    side = min(w, h)
    l, t = (w - side) // 2, (h - side) // 2
    mat = OUT / "material_1x1.jpg"
    im.crop((l, t, l + side, t + side)).resize((1000, 1000), Image.LANCZOS).save(
        mat, "JPEG", quality=92, optimize=True)
    print("1:1 素材图:", mat, mat.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
