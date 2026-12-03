# -*- coding: utf-8 -*-
"""检查草稿的「尺码表」区块 DOM 状态（只读，跑完关标签页）。

判定口径（2026-12-03 修正）：
  · 真正挂上的表现是区块里出现「已添加 | 查看 | 编辑 | 删除」
  · 没挂上才会出现「+ 添加尺码表」按钮
  ⚠ 不能只搜整页有没有「添加尺码表」四个字 —— 页面其它位置也有同名文案，
    那样会误判成「没挂上」（已踩过）。

用法：
    python scripts/goods/verify_size_dom.py <draftId> [port]
"""
import asyncio
import json
import re
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_api as api  # noqa: E402
import websockets  # noqa: E402

DRAFT = int(sys.argv[1]) if len(sys.argv) > 1 else 41471051798
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else int(api.resolve_port("BHY"))


def new_tab(url: str) -> dict:
    q = urllib.parse.quote(url, safe=":/?=&%")
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/json/new?{q}", method="PUT")
    return json.loads(urllib.request.urlopen(req).read().decode())


def close_tab(tid: str) -> None:
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/close/{tid}").read()
    except Exception:
        pass


READ_JS = r"""
(function(){
  var all = document.body.innerText || '';
  // 找「尺码表」附近的那一段，只看局部，避免把别处的文案算进来
  var idx = all.indexOf('尺码表');
  var seg = idx >= 0 ? all.slice(idx, idx + 200) : '';
  return JSON.stringify({
    len: all.length,
    hasAdded: seg.indexOf('已添加') >= 0,
    seg: seg
  });
})()
"""


async def read_after(url: str, wait: float = 18.0) -> dict:
    tab = new_tab(url)
    tid = tab["id"]
    try:
        async with websockets.connect(tab["webSocketDebuggerUrl"],
                                      max_size=32 * 1024 * 1024,
                                      ping_interval=None, ping_timeout=None) as w:
            await w.send(json.dumps({"id": 1, "method": "Runtime.enable"}))
            end = time.time() + wait
            while time.time() < end:
                try:
                    await asyncio.wait_for(w.recv(), 2.0)
                except asyncio.TimeoutError:
                    pass
            await w.send(json.dumps({"id": 99, "method": "Runtime.evaluate",
                                     "params": {"expression": READ_JS,
                                                "returnByValue": True,
                                                "awaitPromise": False}}))
            while True:
                raw = await asyncio.wait_for(w.recv(), 30.0)
                m = json.loads(raw)
                if m.get("id") == 99:
                    return json.loads(m["result"]["result"]["value"])
    finally:
        close_tab(tid)


def main() -> int:
    s = api.TemuSession(PORT)
    s.mallid = s.get_mallid()
    d = s.draft_query(DRAFT)
    print("draft", DRAFT, "|", (d.get("productName") or "")[:50])
    print("  sizeTemplateIds:", d.get("sizeTemplateIds"))

    url = f"https://agentseller.temu.com/goods/edit?productDraftId={DRAFT}&from=productDraftList"
    res = asyncio.run(read_after(url))
    state = "已添加（挂上了）" if res["hasAdded"] else "【未挂上】仍是 + 添加尺码表"
    print("  尺码表状态:", state)
    seg = (res.get("seg") or "").replace("\n", " | ")
    print("  片段:", seg[:200])
    return 0 if res["hasAdded"] else 1


raise SystemExit(main())
