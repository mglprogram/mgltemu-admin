# -*- coding: utf-8 -*-
"""KLS 3 组青少年多复色链接：整目录 3:4 图片 + 独立 1:1 素材图。

102204-6SetA / 6SetC（7 张/目录）、102503-5SetA/B/C（6 张/目录）、
102104-5SetA / 5SetC（7 张/目录），按用户口径整目录全传、不挑不筛。
主图用本货号专属色卡/模特图；1:1 素材图从主图中心裁 1000x1000（<=2MB）。
新 pipeline 要求 material_image 必须显式独立 1:1，不能回退 3:4 轮播图。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库")
OUT = Path(r"D:\AI-workplace\TEMU\out\kls-youth")

# 货号 → (目录相对路径, 主图文件名)
MAIN = {
    "102204-6SetA": ("102204/102204-6SetA", "BS.jpg"),
    "102204-6SetC": ("102204/102204-6SetC", "藏青天蓝白酒红军绿黑男短袖.jpg"),
    "102503-5SetA": ("102503/102503-5SetA", "102503-5A.jpg"),
    "102503-5SetB": ("102503/102503-5SetB", "102503-5B.jpg"),
    "102503-5SetC": ("102503/102503-5SetC", "102503-5C.jpg"),
    "102104-5SetA": ("102104/102104-5SetA", "HU1H7824=(1)(1) 拷贝(1).jpg"),
    "102104-5SetC": ("102104/102104-5SetC", "微信图片_2025-04-11_144831_078.jpg"),
}


def main() -> int:
    for code, (rel, main_name) in MAIN.items():
        base = SRC / rel
        main_p = base / main_name
        if not main_p.is_file():
            raise SystemExit("缺主图: %s" % main_p)
        out_dir = OUT / code / "img"
        out_dir.mkdir(parents=True, exist_ok=True)
        ordered = [main_p]
        for p in sorted(base.iterdir()):
            if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp") \
                    and p != main_p:
                ordered.append(p)
        rows = []
        for idx, p in enumerate(ordered, 1):
            dst = out_dir / ("%02d_%s.jpg" % (idx, p.stem.replace(" ", "_")[:50]))
            info = fit_to_34(p, dst)
            info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
            rows.append(info)
        (out_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        im = Image.open(main_p).convert("RGB")
        w, h = im.size
        side = min(w, h)
        l, t = (w - side) // 2, (h - side) // 2
        mat = OUT / (code + "_material.jpg")
        im.crop((l, t, l + side, t + side)).resize((1000, 1000), Image.LANCZOS).save(
            mat, "JPEG", quality=92, optimize=True)
        print("%-14s %d 张 | 1:1 素材图 %dx%d %d bytes" % (
            code, len(rows), 1000, 1000, mat.stat().st_size))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
