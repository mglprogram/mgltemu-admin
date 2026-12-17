# -*- coding: utf-8 -*-
"""KLS 204605 女士抽绳阔腿裤 3 件套图片准备（3:4 / 1340x1785）。

源目录 6 张：
  Gemini_Generated_Image_cwqn42cwqn42cwqn.png  画面海报（4场景）
  bd9e657b95e9e3a5f56336be4b7cb037.jpg        待看
  96c18ecc1a90b7c27310b2790a490178.png        卖点（WOMEN'S DRAWSTRING）
  a864d8582f4bd5ffbfb6ca5e7f35e0f3.jpg        真人模特
  Gemini_Generated_Image_2588zu2588zu2588.png  三色腰头细节
  Gemini_Generated_Image_xlt6thxlt6thxlt6.jpg   待看

图位：售卖品体现（三色腰头）→ 真人 → 卖点 → 海报 → 场景
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\204605")
OUT = Path(r"D:\AI-workplace\TEMU\out\204605-kls\img")
TW, TH, MAXB = 1340, 1785, 2 * 1024 * 1024

# 用所有 6 张（用户偏好：整目录全传，按内容排顺序）
ORDER = [
    ("Gemini_Generated_Image_2588zu2588zu2588.png", "售卖品体现"),
    ("a864d8582f4bd5ffbfb6ca5e7f35e0f3.jpg", "真人正面"),
    ("96c18ecc1a90b7c27310b2790a490178.png", "卖点细节"),
    ("Gemini_Generated_Image_cwqn42cwqn42cwqn.png", "场景海报"),
    ("bd9e657b95e9e3a5f56336be4b7cb037.jpg", "补充"),
    ("Gemini_Generated_Image_xlt6thxlt6thxlt6.jpg", "补充2"),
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
        dst = OUT / ("%02d_%s.jpg" % (idx, Path(name).stem))
        info = fit(p, dst)
        info["slot"] = slot
        rows.append(info)
        print("%2d %-58s %s KB" % (idx, dst.name, info["bytes"] // 1024))
    (OUT / "manifest.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("共 %d 张" % len(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
