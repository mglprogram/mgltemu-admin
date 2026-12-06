# -*- coding: utf-8 -*-
"""203220 孕妇短袖+长袖混装 8 件套图片准备（3:4）。

图位顺序：售卖品体现（8PCS 色卡）→ 真人 → 平铺 → 尺码表 → 补充
⚠ `2.jpg` 和 `3.png` 右侧有白边/黑边（原图带裁切残边），裁掉约 4.5%。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\203220\203220")
OUT = Path(r"D:\AI-workplace\TEMU\out\203220\img")
TW, TH, MAXB = 1340, 1785, 2 * 1024 * 1024

#: (文件名, 图位, 右侧裁掉比例)
ORDER = [
    ("1.jpg", "售卖品体现", 0.0),
    ("主图3尺寸1.jpg", "真人-长袖", 0.0),
    ("2.jpg", "平铺-短袖", 0.045),
    ("3.png", "平铺-背面", 0.045),
    ("203311.jpg", "尺码表", 0.0),
    ("207220.jpg", "尺码表-长袖", 0.0),
    ("4.jpg", "补充", 0.0),
    ("5.jpg", "补充2", 0.0),
    ("5.png", "补充3", 0.0),
    ("厨房孕妇照_高清.jpg", "场景", 0.0),
    ("孕妇衬衫海报_高清.jpg", "海报", 0.0),
]


def fit(src: Path, dst: Path, crop: float) -> dict:
    im = Image.open(src)
    if im.mode != "RGB":
        im = im.convert("RGB")
    if crop:
        w, h = im.size
        im = im.crop((0, 0, int(w * (1 - crop)), h))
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
    for idx, (name, slot, crop) in enumerate(ORDER, 1):
        p = SRC / name
        if not p.is_file():
            print("  !! 缺图", name, file=sys.stderr)
            continue
        dst = OUT / ("%02d_%s.jpg" % (idx, p.stem))
        info = fit(p, dst, crop)
        info["slot"] = slot
        rows.append(info)
    (OUT / "manifest.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("共", len(rows), "张 |", ", ".join(r["slot"] for r in rows))
    for r in rows:
        print("  ", Path(r["out"]).name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
