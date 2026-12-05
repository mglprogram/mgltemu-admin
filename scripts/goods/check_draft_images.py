# -*- coding: utf-8 -*-
"""检查草稿里所有图片 URL 是否 404（失效）。

背景（2026-12-05）：
  提交报「素材图 <url> 校验失败，应符合图片宽高比例为1:1，宽>=800px，
  高>=800px, <=2M」—— 这是**通用提示文案**，真正原因是该 fancy URL **404 失效**。
  平台本身支持 3:4（用户实测：从文件夹重新上传 3:4 图就能提交）。

  queryByMd5 命中会复用旧 URL，若旧 URL 已失效就一直带着坏 URL。
  所以提交前必须体检一遍。

用法：
  python scripts/goods/check_draft_images.py <draftId> [port]
"""
import sys
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from temu_publish_api import TemuSession  # noqa: E402

DRAFT = int(sys.argv[1]) if len(sys.argv) > 1 else 0
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 0


def main() -> int:
    if not DRAFT:
        print("用法: check_draft_images.py <draftId> [port]")
        return 2
    s = TemuSession(PORT or 51309)
    s.mallid = s.get_mallid()
    d = s.draft_query(DRAFT)
    print("草稿:", (d.get("productName") or "")[:50])

    urls: list[tuple[str, str]] = []
    if d.get("materialImgUrl"):
        urls.append(("商品主图", d["materialImgUrl"]))
    for i, u in enumerate(d.get("carouselImageUrls") or []):
        urls.append((f"轮播[{i}]", u))
    for skc in d.get("productSkcList") or []:
        ext = skc.get("extCode") or ""
        if skc.get("colorImageUrl"):
            urls.append((f"{ext} colorImageUrl", skc["colorImageUrl"]))
        for i, u in enumerate(skc.get("previewImgUrls") or []):
            urls.append((f"{ext} preview[{i}]", u))

    bad = []
    seen = set()
    for label, u in urls:
        if not u or u in seen:
            continue
        seen.add(u)
        short = u.split("/")[-1]
        try:
            req = urllib.request.Request(u, method="HEAD")
            r = urllib.request.urlopen(req, timeout=10)
            code = r.status
        except Exception as e:
            code = getattr(e, "code", str(e)[:30])
        if code != 200:
            bad.append((label, short, code))
            print(f"  ✗ {label:32s} {short}  HTTP {code}")
        else:
            print(f"  ✓ {label:32s} {short}")

    print(f"\n共检查 {len(seen)} 张，失效 {len(bad)} 张")
    if bad:
        print("\n⚠️ 有失效 URL！提交会报「宽高比例应为1:1…」（误导性文案）。")
        print("   修法：把失效图从本地**强制重新上传**生成新 URL，再原地更新草稿。")
        print("   注意 material_ensure_uploaded 按 MD5 命中会复用旧 URL，")
        print("   需先重新编码图片（改 quality）让 MD5 变化，绕过缓存。")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
