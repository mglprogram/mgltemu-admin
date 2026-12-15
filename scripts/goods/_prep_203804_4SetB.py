# -*- coding: utf-8 -*-
"""203804-4SetB 孕妇喇叭裤 4 件套图片准备（3:4 / 1340x1785）。

4SetB 目录共 8 张：
  专属色卡 `孕妇直筒裤_四件套_4PACK_纯粉.jpg`（4 PACK 黑黑粉棕）
  专属卖点 2 张 `Gemini_Generated_Image_kiln20kiln20kiln.png`（NON-SEE THROUGH）
            `Gemini_Generated_Image_n22a3gn22a3gn22a.png`（ACTIVE STYLISH）
  共用图 5 张（与 8SetA 相同：HEI / pf8n / vb54 / 图片修改(4) / 生图专栏(26)）

图位顺序：售卖品体现（4 PACK 色卡）→ 真人 → 卖点 → 材质 → 细节 → 场景
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\203804\203804-4SetB")
OUT = Path(r"D:\AI-workplace\TEMU\out\203804-4SetB\img")
TW, TH, MAXB = 1340, 1785, 2 * 1024 * 1024

#: 4SetB 目录实际 6 张图（`图片修改 (4).png`、`生图专栏 (26).png` 不在里面）
ORDER = [
    ("孕妇直筒裤_四件套_4PACK_纯粉.jpg", "售卖品体现"),
    ("HEI.png", "真人-黑色"),
    ("Gemini_Generated_Image_kiln20kiln20kiln.png", "卖点-NON-SEE THROUGH"),
    ("Gemini_Generated_Image_n22a3gn22a3gn22a.png", "卖点-ACTIVE STYLISH"),
    ("Gemini_Generated_Image_pf8n2rpf8n2rpf8n.png", "真人-居家"),
    ("Gemini_Generated_Image_vb54j4vb54j4vb54.png", "材质成分"),
]


def fit(src: Path, dst: Path) -> dict:
    im = Image.open(src)
    if im.mode != "RGB":
        im = im.convert("RGB")
    w, h = im.size
    scale = max(TW / w, TH / h)
    nw, nh = int(w * scale), int(h * scale)
    im = im.resize((nw, nh), Image.LANCZOS)
    l, t = (nw - TW) // 2, (nh - TH) // 2
    out = im.crop((l, t, l + TW, t + TH))
    dst.parent.mkdir(parents=True, exist_ok=True)
    for q in (92, 88, 84, 80, 75):
        out.save(dst, "JPEG", quality=q, optimize=True)
        if dst.stat().st_size <= MAXB:
            break
    return {"src": str(src), "out": str(dst), "bytes": dst.stat().st_size, "q": q}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for idx, (name, slot) in enumerate(ORDER, 1):
        p = SRC / name
        if not p.is_file():
            print("  !! 缺图", name, file=sys.stderr)
            continue
        dst = OUT / ("%02d_%s.jpg" % (idx, Path(name).stem.replace(" ", "_")))
        info = fit(p, dst)
        info["slot"] = slot
        rows.append(info)
        print("%2d %-60s %s KB" % (idx, dst.name, info["bytes"] // 1024))
    (OUT / "manifest.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("共 %d 张" % len(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
