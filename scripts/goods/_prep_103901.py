# -*- coding: utf-8 -*-
"""103901 两个货号图片准备（3:4 / 1340x1785）。

  BEL-103901-5BBBBhBh  专属色卡：保暖衣_左男模特右五件套_去logo_v2.jpg
  BEL-103901-5SetC     专属色卡：103901新 拷贝.jpg2(1).jpg

共用图：dm_男模特 / decathlon_男女 / f8547a80 / 微信图 x2 / Gemini 图
⚠ .avif 不支持，跳过。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\103901")
OUT = Path(r"D:\AI-workplace\TEMU\out\103901")
TW, TH, MAXB = 1340, 1785, 2 * 1024 * 1024

MAIN = {
    "5BBBBhBh": "保暖衣_左男模特右五件套_去logo_v2.jpg",
    "5SetC": "103901新 拷贝.jpg2(1).jpg",
}
COMMON = [
    "dm_男模特_换黑保暖衣_去横幅.jpg",
    "f8547a80-32cd-4f9a-bdc1-d662851c9b89.jpg",
    "微信图片_20240822191713(1)(2).jpg",
    "微信图片_20240822191716.jpg",
    "Gemini_Generated_Image_3c19jo3c19jo3c19.png",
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
    for code, main_name in MAIN.items():
        base = SRC / ("103901-" + code)
        out_dir = OUT / code / "img"
        out_dir.mkdir(parents=True, exist_ok=True)
        rows = []
        for idx, name in enumerate([main_name] + COMMON, 1):
            p = base / name
            if not p.is_file():
                # 5SetC 没有 dm_ 图，试 decathlon_ 版
                alt = base / "decathlon_男女换黑保暖衣_去logo去横幅.jpg"
                if "dm_" in name and alt.is_file():
                    p = alt
                else:
                    print("  !! 缺图 %s/%s" % (code, name), file=sys.stderr)
                    continue
            dst = out_dir / ("%02d_%s.jpg" % (idx, p.stem))
            info = fit(p, dst)
            info["slot"] = "售卖品体现" if idx == 1 else "共用图%d" % (idx - 1)
            rows.append(info)
        (out_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print("%-9s %d 张 | %s" % (code, len(rows), ", ".join(Path(r["out"]).name for r in rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
