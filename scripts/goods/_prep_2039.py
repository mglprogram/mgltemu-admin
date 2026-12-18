# -*- coding: utf-8 -*-
"""BHY 2039 孕妇瑜伽短裤 8 件套图片准备（3:4 / 1340x1785）。

三个货号各有专属色卡：
  8SetA: 175524-8件套_对角线.jpg
  8SetB: 175524-8件套_对角线.jpg（内容略不同）
  8SetC: c.jpg
其余共用图 7 张，按用户口径整目录全传。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\2039")
OUT = Path(r"D:\AI-workplace\TEMU\out\2039")
TW, TH, MAXB = 1340, 1785, 2 * 1024 * 1024

CODES = ["8SetA", "8SetB", "8SetC"]
MAIN = {
    "8SetA": "175524-8件套_对角线.jpg",
    "8SetB": "175524-8件套_对角线.jpg",
    "8SetC": "c.jpg",
}
REST = [
    "17552399606e4055955eda506bb8ffd0187b74caad.jpg",
    "61aEie2U-EL._AC_SY741_.jpg",
    "71De432C8-L._AC_SY741_.jpg",
    "aaae7780-a08a-4467-817f-69be6546e059.png",
    "生图专栏 (14).png",
    "生图专栏-(15).jpg",
    "生图专栏-(16).jpg",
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
    for code in CODES:
        base = SRC / ("2039-" + code)
        out_dir = OUT / code / "img"
        out_dir.mkdir(parents=True, exist_ok=True)
        main_p = base / MAIN[code]
        ordered = [main_p]
        for n in REST:
            p = base / n
            if p.is_file() and p != main_p:
                ordered.append(p)
        rows = []
        for idx, p in enumerate(ordered, 1):
            dst = out_dir / ("%02d_%s.jpg" % (idx, p.stem.replace(" ", "_")[:50]))
            info = fit(p, dst)
            info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
            rows.append(info)
        (out_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print("%-7s %d 张 | 主图 %s" % (code, len(rows), main_p.name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
