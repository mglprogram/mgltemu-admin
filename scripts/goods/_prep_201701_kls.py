# -*- coding: utf-8 -*-
"""KLS 201701-1B / 201701-2B：全目录 6 张图统一 3:4（1340x1785），主图置顶；
从主图裁 1000x1000 独立 1:1 素材图（material_image）。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC_ROOT = Path(r"D:\together\货号\运动户外\运动户外\图库\201701")
OUT_ROOT = Path(r"D:\AI-workplace\TEMU\out\201701-kls")
MAIN = "a7469d0474087785e9cc9c380bd5c7d4.jpg"
# 目录里后来多出的工厂尺码表图，不在用户指定的 6 张商品图内
SKIP = {"束腰尺码表 201701 五尺码.jpg"}

CODES = ("201701-1B", "201701-2B")


def main():
    for code in CODES:
        src = SRC_ROOT / code
        out = OUT_ROOT / code
        img_dir = out / "img"
        img_dir.mkdir(parents=True, exist_ok=True)
        for old in img_dir.glob("*.jpg"):
            old.unlink()
        all_names = sorted(p.name for p in src.iterdir()
                           if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"})
        order = [MAIN] + [n for n in all_names if n != MAIN and n not in SKIP]
        assert len(order) == 6, "应上传 6 张图，实际 %d" % len(order)
        print("%s: 目录共 %d 张，跳过 %d 张尺码表，全传 %d 张（主图 %s）"
              % (code, len(all_names), len(all_names) - len(order), len(order), MAIN))
        rows = []
        for idx, name in enumerate(order, 1):
            p = src / name
            dst = img_dir / ("%02d_%s.jpg" % (idx, p.stem.replace(" ", "_")[:45]))
            info = fit_to_34(p, dst)
            info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
            rows.append(info)
            print("  %02d %-46s %sx%s -> %d KB"
                  % (idx, name, info["src_size"][0], info["src_size"][1], info["bytes"] // 1024))
        (img_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

        # 1:1 素材图：从主图居中裁正方形 → 1000x1000
        im = Image.open(src / MAIN).convert("RGB")
        w, h = im.size
        side = min(w, h)
        l, t = (w - side) // 2, (h - side) // 2
        mat = out / "material_1x1.jpg"
        im.crop((l, t, l + side, t + side)).resize((1000, 1000), Image.LANCZOS).save(
            mat, "JPEG", quality=92, optimize=True)
        print("  1:1 素材图:", mat, mat.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
