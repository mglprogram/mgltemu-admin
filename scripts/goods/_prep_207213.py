# -*- coding: utf-8 -*-
"""BHY 207213 女士宽松长袖上衣 4 件套：图片 + 独立 1:1 素材图。

6 张图整目录全传，主图用去logo长袖.jpg（干净产品图）。
新 pipeline 要求 material_image 独立 1:1（>=800x800, <=2MB）。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\207213\207213-4SetA")
OUT = Path(r"D:\AI-workplace\TEMU\out\207213")

ORDER = [
    "去logo长袖.jpg",
    "1969 拷贝.jpg",
    "1991 拷贝.jpg1.jpg",
    "1994 拷贝.jpg",
    "2000 拷贝.jpg",
    "BHY-1.jpg",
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
