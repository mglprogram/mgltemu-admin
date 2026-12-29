# -*- coding: utf-8 -*-
"""BHY 207202-5SetC 女士宽松短袖 T 恤 5 件套：图片 + 独立 1:1 素材图。

取自 图库\207202\207202-5SetC（共 8 张）：
  · 跳过带 TELALEO 品牌字的 C.jpg、浅紫绿米白粉黑女短袖.jpg
  · 主图用 主图五4.jpg；其余 5 张模特图 + Gemini 场景图
新 pipeline：material_image 独立 1:1（>=800x800, <=2MB），从主图中心裁 1000x1000。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\207202\207202-5SetC")
OUT = Path(r"D:\AI-workplace\TEMU\out\207202-5setc")

ORDER = [
    "主图五4.jpg",
    "1702ae3b-7f85-44ff-8313-dfffea5842bf.jpg",
    "8106 拷贝.jpg3(1).jpg",
    "8116 拷贝(1).jpg",
    "欧美女模特 粉色宽松短袖 木屋.jpg",
    "Gemini_Generated_Image_t2i7r0t2i7r0t2i7.png",
]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    img_dir = OUT / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for idx, name in enumerate(ORDER, 1):
        p = SRC / name
        if not p.is_file():
            print("  !! 缺图", name, file=sys.stderr)
            continue
        dst = img_dir / ("%02d_%s.jpg" % (idx, Path(name).stem.replace(" ", "_")[:50]))
        info = fit_to_34(p, dst)
        info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
        rows.append(info)
        print("  %2d %-46s %dx%d -> %dKB" % (idx, name[:46], info["src_size"][0], info["src_size"][1], info["bytes"] // 1024))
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
