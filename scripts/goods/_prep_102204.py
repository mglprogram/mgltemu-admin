# -*- coding: utf-8 -*-
"""102204 男士速干短袖图片准备（3:4 / 1340x1785）。

每个货号目录 7 张图（含一个 webp）。
按用户口径：整个文件夹全传，不挑不筛。
主图：专属色卡（七件套短袖_卡其最前_去logo.jpg）优先，否则用 6c.jpg。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\102204")
OUT = Path(r"D:\AI-workplace\TEMU\out\102204")
TW, TH, MAXB = 1340, 1785, 2 * 1024 * 1024

CODES = ["7SetA", "13SetA", "13SetB", "14SetA"]
MAIN_PREFER = "七件套短袖_卡其最前_去logo.jpg"

#: 非主图按内容排序（各目录都有这些）
REST = [
    "0e6a78ab9920e8460612069579e6541.jpg",
    "205bec38e68008985433f7bae5c292e.jpg",
    "341d93670ffb89d6a1ec076d76c2080.jpg",
    "4.jpg",
    "685bd100b5c7fcc6a6278732e377a99.jpg",
    "6c.jpg",
    "2f197439cc3e60a7bcddda976ad489cf86b8e0c5918d0-5XJBRZ_fw658webp.webp",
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
        base = SRC / ("102204-" + code)
        out_dir = OUT / code / "img"
        out_dir.mkdir(parents=True, exist_ok=True)
        # 主图
        main = base / MAIN_PREFER
        if not main.is_file():
            main = base / "6c.jpg"
        ordered = [main]
        for n in REST:
            p = base / n
            if p.is_file() and p != main:
                ordered.append(p)
        rows = []
        for idx, p in enumerate(ordered, 1):
            dst = out_dir / ("%02d_%s.jpg" % (idx, p.stem.replace(" ", "_")[:50]))
            info = fit(p, dst)
            info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
            rows.append(info)
        (out_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print("%-7s %d 张 | 主图 %s" % (code, len(rows), main.name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
