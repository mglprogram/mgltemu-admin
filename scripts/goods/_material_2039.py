# -*- coding: utf-8 -*-
"""为 2039 生成独立 1:1 主图素材图（新 pipeline 要求）。

新 temu_publish_build.py 要求：
  material_image 必须是独立 1:1 图（>=800x800, <=2MB），不能回退 3:4 轮播图。
本脚本从各复色主图居中裁切 1000x1000 正方形素材图。
"""
import sys
from pathlib import Path

from PIL import Image

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\2039")
CODES = ["8SetA", "8SetB", "8SetC"]
SIZE = (1000, 1000)


def main():
    for code in CODES:
        imgs = sorted((OUT / code / "img").glob("01_*.jpg"))
        src = imgs[0]
        im = Image.open(src).convert("RGB")
        w, h = im.size
        side = min(w, h)
        l = (w - side) // 2
        t = (h - side) // 2
        im.crop((l, t, l + side, t + side)).resize(SIZE, Image.LANCZOS).save(
            OUT / ("%s_material.jpg" % code), "JPEG", quality=92, optimize=True)
        p = OUT / ("%s_material.jpg" % code)
        print("%-7s %s -> %s %d bytes" % (code, src.name, p.name, p.stat().st_size))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
