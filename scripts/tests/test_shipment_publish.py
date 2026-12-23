import importlib.util
import json
from pathlib import Path
import sys
from unittest.mock import Mock
import pytest

spec = importlib.util.spec_from_file_location("shipment_check", Path(__file__).resolve().parents[1] / "goods/fetch_shipment_track.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def page(*ids):
    return {"data": {"total": "2", "records": [{"inboundOrderNo": n} for n in ids]}}


def test_overlap():
    client = Mock()
    client.post.side_effect = [page("a"), page("a", "b"), {"data": page("a","b")["data"]["records"]}]
    assert len(m._read_account(client, "LM739")) == 2
    assert client.post.call_args.args[1]["inboundOrderNoList"] == ["a","b"]


@pytest.mark.parametrize("responses", [
    [page("a"), page("a")], [page("a"), page()],
    [page("a","b"), {"data": [{"inboundOrderNo":"a"}]}],
    [page("a","b"), {"data": page("a","c")["data"]["records"]}],
    [page("a"), TimeoutError()],
])
def test_incomplete(responses):
    client = Mock()
    client.post.side_effect = responses
    with pytest.raises((ValueError, TimeoutError)):
        m._read_account(client, "LM739")


@pytest.fixture
def run(monkeypatch, tmp_path):
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "OUT_DIR", tmp_path / "out")
    monkeypatch.setattr(m, "PUBLIC_JSON", tmp_path / "public.json")
    m.PUBLIC_JSON.write_bytes(b"{}")
    monkeypatch.setattr(sys, "argv", ["test"])
    monkeypatch.setitem(sys.modules, "snapshot_guard", Mock())
    monkeypatch.setattr(m, "fetch_inbound", Mock(return_value=[
        {"inboundOrderNo": n, "_account":"LM739"} for n in ("a","b")]))
    monkeypatch.setattr(m, "track_no_of", lambda d: "shared")
    monkeypatch.setattr(m, "http_json", Mock(return_value={"status":0}))
    monkeypatch.setattr(m, "excel_samples", lambda: {})
    monkeypatch.setattr(m, "pw_rows", Mock(return_value=([{"account":"14450"}], {})))
    monkeypatch.setattr(m, "prune_rows", lambda rows, **kw: rows[:-1])
    return m.main


@pytest.mark.parametrize("args", [["--limit","1"], ["--account","LM739"], ["--no-track"]])
def test_preview(run, args):
    sys.argv.extend(args)
    assert run() == 0
    assert m.PUBLIC_JSON.read_bytes() == b"{}"
    assert not (m.OUT_DIR / "last.json").exists()
    assert json.loads((m.OUT_DIR / "preview.json").read_bytes())["rows"]
    sys.modules["snapshot_guard"].check_and_alert.assert_not_called()


def test_shared_alias(run):
    assert run() == 0
    assert m.http_json.call_count == 1
    assert m.PUBLIC_JSON.read_bytes() == (m.OUT_DIR / "last.json").read_bytes()


@pytest.mark.parametrize("rc", [2,3,7])
def test_abort(run,rc):
    if rc == 2:
        m.fetch_inbound.side_effect = TimeoutError()
    if rc == 3:
        m.http_json.return_value = None
    if rc == 7:
        m.pw_rows.return_value = ([], {})
    assert run() == rc
    assert m.PUBLIC_JSON.read_bytes() == b"{}"


def test_replace_failure(run, monkeypatch):
    monkeypatch.setattr(Path, "replace", Mock(side_effect=PermissionError()))
    assert run() == 4
    assert m.PUBLIC_JSON.read_bytes() == b"{}"
    assert not list(m.OUT_DIR.iterdir())

