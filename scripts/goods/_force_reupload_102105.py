# -*- coding: utf-8 -*-
"""强制重新上传 3BHL / 3SetC 的首图，生成全新 fancy URL。

背景：
  material_ensure_uploaded 按 MD5 命中素材库会复用旧 URL，
  但旧 URL 404 失效（报错根因）。必须绕过 MD5 复用，强制重新上传。

做法：把图片重新编码（改 quality）生成新文件 → MD5 变化 →
      走完整 签名→store_image→create→edit 链路拿新 URL。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from temu_publish_api import TemuSession  # noqa: E402

PORT = 51309
ROOT = Path(r"D:\AI-workplace\TEMU")
OUT = ROOT / "out/102105-plus/reupload"
CODES = ["3BHL", "3SetC"]


def main() -> int:
    s = TemuSession(PORT)
    s.mallid = s.get_mallid()
    OUT.mkdir(parents=True, exist_ok=True)
    result = {}

    for code in CODES:
        cands = sorted((ROOT / f"out/102105-plus/{code}/img").glob("01_*.jpg"))
        src = cands[0]
        im = Image.open(src).convert("RGB")
        # 改 quality 重新编码 → MD5 变化 → 绕过素材库复用
        dst = OUT / f"{code}_reupload.jpg"
        im.save(dst, "JPEG", quality=91, optimize=True)
        sign = s.get_upload_signature()
        up = s.upload_store_image(dst, sign)
        origin = up.get("url")
        etag = up.get("etag") or ""
        created = s.material_create(etag, dst.stem[:80])
        mat_id = created.get("id")
        if not mat_id:
            print(f"  {code} material/create 失败: {created}")
            continue
        edited = s.material_edit(int(mat_id), origin, dst.stem[:80])
        fancy = edited.get("imgUrl")
        result[code] = fancy
        print(f"  {code}: {fancy}")

    p = OUT / "new_urls.json"
    p.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print("写出:", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
