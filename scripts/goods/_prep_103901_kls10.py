# -*- coding: utf-8 -*-
"""KLS 103901 保暖内衣 10 件套两复色：图片 + 独立 1:1 素材图。

10SetA 全黑、10SetC 黑+白混，各 6 张图。
主图用各自「火焰标识」图（十件套色卡）。
新 pipeline 要求 material_image 独立 1:1（>=800x800, <=2MB）。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\103901")
OUT = Path(r"D:\AI-workplace\TEMU\out\103901-kls10")

PLAN = {
    "10SetA": ("全黑十件套火焰标识.jpg", [
        "f8547a80-32cd-4f9a-bdc1-d662851c9b89.jpg",
        "Gemini_Generated_Image_3c19jo3c19jo3c19.png",
        "微信图片_20240822191713(1)(2).jpg",
        "微信图片_20240822191716.jpg",
    ]),
    "10SetC": ("十件套火焰标识.jpg", [
        "f8547a80-32cd-4f9a-bdc1-d662851c9b89.jpg",
        "Gemini_Generated_Image_3c19jo3c19jo3c19.png",
        "微信图片_20240822191713(1)(2).jpg",
        "微信图片_20240822191716.jpg",
    ]),
}


def main():
    for code, (main_name, rest) in PLAN.items():
        base = SRC / ("103901-" + code)
        img_dir = OUT / code / "img"
        img_dir.mkdir(parents=True, exist_ok=True)
        rows = []
        for idx, name in enumerate([main_name] + rest, 1):
            p = base / name
            if not p.is_file():
                print("  !! 缺图 %s/%s" % (code, name), file=sys.stderr)
                continue
            dst = img_dir / ("%02d_%s.jpg" % (idx, Path(name).stem.replace(" ", "_")[:50]))
            info = fit_to_34(p, dst)
            info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
            rows.append(info)
        (img_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        # 1:1 素材图
        src = base / main_name
        im = Image.open(src).convert("RGB")
        w, h = im.size
        side = min(w, h)
        l, t = (w - side) // 2, (h - side) // 2
        mat = OUT / (code + "_material.jpg")
        im.crop((l, t, l + side, t + side)).resize((1000, 1000), Image.LANCZOS).save(
            mat, "JPEG", quality=92, optimize=True)
        print("%-7s %d 张 | 1:1 素材图 %d bytes" % (code, len(rows), mat.stat().st_size))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
