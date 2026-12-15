"""TEMU BHY waybill-download pipeline: env -> plan -> download -> verify.

One command runs all stages. Default is dry-run; --apply enables actual download+archive.
State is persisted to --state so --resume can skip already archived labels.
"""
from __future__ import annotations
import argparse, asyncio, json, os, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bhy_waybill as W

STAGES = ["env", "plan", "download", "verify"]


def log(stage, msg, **kw):
    payload = {"at": W.now(), "stage": stage, "msg": msg, **kw}
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def load_state(path):
    p = Path(path)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"version": 1, "store_id": W.STORE_ID, "orders": [], "records": [], "archived": [], "port": 0}


def save_state(path, state):
    W.save_json(path, state)


async def run_env(args, state):
    if not state.get("orders"):
        raise RuntimeError("还没有订单清单，请先传 --orders / --orders-inline")
    port = args.port or W.probe_bhy_port()
    if not port:
        raise RuntimeError("现场探测不到 BHY CDP 端口；不重启窗口")
    async with W.BrowserSession(port) as sess:
        await sess.ensure_login()
    state["port"] = port
    log("env", "BHY 登录态与面单页就绪", port=port, orders=len(state["orders"]))
    return state


async def run_plan(args, state):
    port = args.port or state.get("port") or W.probe_bhy_port()
    async with W.BrowserSession(port) as sess:
        records = await W.discover(sess, state["orders"])
    plan = W.plan_only(state["orders"], records)
    if plan["skipped"]:
        log("plan", "部分订单跳过", skipped=plan["skipped"])
    state["records"] = plan["to_download"]
    state["port"] = port
    state["plan"] = {"packages": len(plan["to_download"]), "skipped": plan["skipped"]}
    log("plan", "候选包裹已确定", packages=len(plan["to_download"]), skipped=len(plan["skipped"]))
    return state


async def run_download(args, state):
    if not state.get("records"):
        raise RuntimeError("没有可下载包裹，请先跑 plan 阶段")
    out = Path(args.output).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    port = args.port or state.get("port") or W.probe_bhy_port()
    from playwright.async_api import TimeoutError as PWTimeoutError, Error as PWError
    async with W.BrowserSession(port) as sess:
        for item in state["records"]:
            po, track = item["po"], item["tracking"]
            name = f"{po}-{track}.pdf"; dest = out / name
            if args.resume and dest.exists():
                W.pdf_info(dest.read_bytes())
                log("download", "已存在有效文件，跳过", po=po, tracking=track, path=str(dest))
                continue
            if not args.apply:
                log("download", "dry-run，不下载", po=po, tracking=track, dest=str(dest))
                continue
            rounds = 0; raw = None; error = ""
            while rounds < 3:
                rounds += 1
                if rounds > 1:
                    await asyncio.sleep(1)
                    try:
                        await W.reload_same_page(sess)
                    except Exception as ex:
                        error = str(ex)[:180]; continue
                try:
                    raw, info, _ = await W.fetch_verified_label(sess, item, retry_80007=True)
                    break
                except Exception as ex:
                    error = str(ex)[:220]
                    if any(k in error for k in ("不一致", "未唯一", "不再", "登录", "授权", "禁止", "不允许", "确认下载弹窗")):
                        break
                    raw = None
            if raw is None:
                log("download", "下载失败", po=po, tracking=track, error=error, rounds=rounds)
                continue
            report = W.archive_pdf(out, item, raw)
            report.update(po=po, tracking=track, recovery_rounds=rounds, dest=str(dest))
            state.setdefault("archived", []).append({k: report.get(k) for k in ("po", "tracking", "path", "bytes", "sha256", "recovery_rounds")})
            log("download", "已归档", **report)
    save_state(args.state, state)
    return state


async def run_verify(args, state):
    out = Path(args.output).expanduser()
    records = state.get("records", [])
    missing, bad, ok = [], [], []
    for item in records:
        name = f'{item["po"]}-{item["tracking"]}.pdf'; p = out / name
        if not p.exists(): missing.append(name); continue
        try:
            info = W.pdf_info(p.read_bytes())
            if info["pages"] != 1: raise ValueError(f'页数 {info["pages"]}')
            if info["text"] and item["tracking"].replace("-", "") not in info["text"].replace("-", "").replace(" ", ""):
                raise ValueError("内文运单号不匹配")
            ok.append(name)
        except Exception as ex:
            bad.append({"name": name, "error": str(ex)[:120]})
    result = {"ok": len(ok), "missing": missing, "bad": bad, "expected": len(records)}
    log("verify", "验收完成", **result)
    state["verify"] = result
    save_state(args.state, state)
    return state


async def run_pipeline(args):
    state = load_state(args.state)
    if args.orders or args.orders_inline:
        order_text = args.orders_inline if args.orders_inline else Path(args.orders).read_text(encoding="utf-8-sig")
        state["orders"] = W.parse_orders(order_text)
    if args.output:
        state["output"] = str(Path(args.output).expanduser())
    stages = STAGES
    if args.stage:
        stages = [args.stage]
    elif args.start or args.end:
        i = STAGES.index(args.start) if args.start else 0
        j = STAGES.index(args.end) if args.end else len(STAGES) - 1
        stages = STAGES[i:j + 1]
    for stage in stages:
        if stage == "env": await run_env(args, state)
        elif stage == "plan": await run_plan(args, state)
        elif stage == "download": await run_download(args, state)
        elif stage == "verify": await run_verify(args, state)
        save_state(args.state, state)
    log("pipeline", "完成", stages=stages, state=str(args.state))
    return 0


def main():
    if hasattr(sys.stdout, "reconfigure"): sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--orders", help="订单清单文件")
    ap.add_argument("--orders-inline", help="直接给完整 PO-211 订单号，空格/逗号分隔")
    ap.add_argument("--output", help="PDF 归档目录")
    ap.add_argument("--state", default=str(Path(__file__).resolve().parent.parent / "pipeline_state.json"))
    ap.add_argument("--stage", choices=STAGES, help="只跑一个阶段")
    ap.add_argument("--from", dest="start", choices=STAGES)
    ap.add_argument("--to", dest="end", choices=STAGES)
    ap.add_argument("--resume", action="store_true", help="跳过已归档有效 PDF")
    ap.add_argument("--apply", action="store_true", help="真正下载并归档；默认只预览")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--version", action="version", version="pipeline 1.0")
    args = ap.parse_args()
    try: return asyncio.run(run_pipeline(args))
    except Exception as ex:
        print(json.dumps({"at": W.now(), "stage": "error", "error": str(ex)[:400]}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__": raise SystemExit(main())
