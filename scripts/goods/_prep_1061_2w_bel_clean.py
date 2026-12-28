# -*- coding: utf-8 -*-
"""BEL BEL-1061-2W：7 张干净图统一 3:4 / 1340×1785 + 独立 1:1 素材图。

2026-12-28 lead 指示：移除带「NoFunNull」品牌字的无关 .webp 毛衣图，
只保留 7 张干净 3:4 轮播图 + 1:1 素材图，原地更新草稿 47897067377。
输出目录仍是 BEL 原有的 out/bel-1061-2w（清理旧 08_*.jpg）。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\1061\1061-2W")
OUT = Path(r"D:\AI-workplace\TEMU\out\bel-1061-2w")

MAIN = "2Pack fishing shirts 白色长袖 去logo.jpg"
SKIP = {"O1CN01hS2UkgkQPNE2vHAO_!!2812627216-0-picasso.jpg_.webp"}

ORDER = [
    MAIN,
    "2PCS 长袖 白白.jpg",
    "2PCS 男模特 白色长袖 包包首饰.jpg",
    "男模特 白色长袖 海边礁石 去logo.jpg",
    "男模特 白色长袖 别墅.jpg",
    "男模特 白色长袖 海边.jpg",
    "男模特 白色长袖 书房相机.jpg",
]


def main() -> int:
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
        dst = img_dir / ("%02d_%s.jpg" % (idx, Path(name).stem.replace(" ", "_")[:45]))
        info = fit_to_34(p, dst)
        info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
        rows.append(info)
        print("  %02d %-46s %sx%s -> %d KB"
              % (idx, name, info["src_size"][0], info["src_size"][1], info["bytes"] // 1024))
    (img_dir / "manifest.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    # 1:1 素材图：从 2PCS 长袖 白白.jpg（1500x1500）中心裁 1000x1000
    im = Image.open(SRC / "2PCS 长袖 白白.jpg").convert("RGB")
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
