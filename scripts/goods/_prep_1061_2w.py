# -*- coding: utf-8 -*-
"""BHY 1061-2W 男士白色 2 件装长袖上衣：整目录 8 张图 + 独立 1:1 素材图。

- 主图：2Pack fishing shirts 白色长袖 去logo.jpg（无品牌词/功效词，展示两件装及模特）
- 全目录 8 张（含 .webp）统一转 3:4 / 1340x1785 JPEG
- 排除含品牌词 "NoFunNull" 的 .webp 图（违规词，跳过）
- 从主图裁 1000x1000 正方形素材图（material_image）
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\1061\1061-2W")
OUT = Path(r"D:\AI-workplace\TEMU\out\1061-2W-bhy")

MAIN = "2Pack fishing shirts 白色长袖 去logo.jpg"
# 含品牌词 NoFunNull / 促销中文横幅，按违规词跳过
SKIP = {"O1CN01hS2UkgkQPNE2vHAO_!!2812627216-0-picasso.jpg_.webp"}

# 首图为主图，其余按文件名排序，把 2 件装白底平铺图提到第 2 位
ORDER = [
    MAIN,
    "2PCS 长袖 白白.jpg",
    "2PCS 男模特 白色长袖 包包首饰.jpg",
    "男模特 白色长袖 书房相机.jpg",
    "男模特 白色长袖 别墅.jpg",
    "男模特 白色长袖 海边.jpg",
    "男模特 白色长袖 海边礁石 去logo.jpg",
]


def main():
    all_names = sorted(p.name for p in SRC.iterdir()
                       if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"})
    order = [n for n in ORDER if n in all_names]
    order += [n for n in all_names if n not in order and n not in SKIP]
    print("目录共 %d 张，跳过 %d 张（品牌词/促销横幅），上传 %d 张"
          % (len(all_names), len(all_names) - len(order), len(order)))
    img_dir = OUT / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    for old in img_dir.glob("*.jpg"):
        old.unlink()
    rows = []
    for idx, name in enumerate(order, 1):
        p = SRC / name
        dst = img_dir / ("%02d_%s.jpg" % (idx, p.stem.replace(" ", "_")[:45]))
        info = fit_to_34(p, dst)
        info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
        rows.append(info)
        print("  %02d %-46s %sx%s -> %d KB"
              % (idx, name, info["src_size"][0], info["src_size"][1], info["bytes"] // 1024))
    (img_dir / "manifest.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    # 1:1 素材图：从 1340x1785 主图居中裁 1340x1340 → 1000x1000
    im = Image.open(SRC / MAIN).convert("RGB")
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
