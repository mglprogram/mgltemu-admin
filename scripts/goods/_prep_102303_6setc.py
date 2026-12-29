# -*- coding: utf-8 -*-
"""BEL 102303-6SetC 男士休闲运动背心 6 件套：图片 + 独立 1:1 素材图。

图片取自 图库\102303\102303-6SetC：
  · 跳过 BD-.jpg（Dalavch 品牌）、BS-1.jpg（TELALEO 品牌）、BAN 6件套...（BAN 店主图）
  · 主图用 六背心_灰改卡其_v1.jpg（6 色 6 模特）
  · 其余 7 张：三模特 O1CN webp、微信模特图 x4、Gemini 篮球场景、细节拼图
新 pipeline：material_image 独立 1:1（>=800x800, <=2MB），从主图中心裁 1000x1000。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\102303\102303-6SetC")
OUT = Path(r"D:\AI-workplace\TEMU\out\102303-6setc")

ORDER = [
    "六背心_灰改卡其_v1.jpg",
    "O1CN01DkNOWM1QxkDYaPvVU_!!4008732043.jpg_.webp",
    "微信图片_20240621170841.jpg",
    "微信图片_20240621170844.jpg",
    "微信图片_20240621170847.jpg",
    "微信图片_20240621170850.jpg",
    "Gemini_Generated_Image_gdq7yhgdq7yhgdq7.png",
    "微信图片_20241024170141.jpg",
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
