"""历史测序分析记录轻量单删 / 批量删除与限流归档回归测试"""

import hashlib
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src", "backend"))

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.rate_limit import classify_endpoint
from app.routes import sequencing_endpoints, sequencing_routes as sr
from app import sequencing_store


def _make_client():
    app = FastAPI()
    app.include_router(sequencing_endpoints.router)
    return TestClient(app)


def test_delete_endpoints_classified_as_default_not_upload():
    assert classify_endpoint("DELETE", "/api/sequencing/analyses/seq_abc123") == "default"
    assert classify_endpoint("POST", "/api/sequencing/analyses/batch-delete") == "default"


def test_batch_delete_deletes_authorized_only_and_skips_trace_decompression(monkeypatch):
    client = _make_client()
    tok_a = "tok_secret_a_123456"
    tok_b = "tok_secret_b_123456"

    with sr._STORE_LOCK:
        sr._ANALYSES.clear()
        sr._ANALYSES["seq_ok_1"] = {
            "analysis_id": "seq_ok_1",
            "owner_id": None,
            "access_token_hash": hashlib.sha256(tok_a.encode("utf-8")).hexdigest(),
            "_created_ts": time.time(),
        }
        sr._ANALYSES["seq_ok_2"] = {
            "analysis_id": "seq_ok_2",
            "owner_id": None,
            "access_token_hash": hashlib.sha256(tok_b.encode("utf-8")).hexdigest(),
            "_created_ts": time.time(),
        }
        sr._ANALYSES["seq_forbid"] = {
            "analysis_id": "seq_forbid",
            "owner_id": "other_user_id",
            "_created_ts": time.time(),
        }

    # 若删除误走重型回灌解压峰图路径，立刻报错
    def _boom(_aid):
        raise AssertionError("删除路径不应解压或加载峰图")

    monkeypatch.setattr(sequencing_store, "load_trace", _boom)
    deleted_db_batches = []
    monkeypatch.setattr(sequencing_store, "delete_records", lambda ids: deleted_db_batches.append(list(ids)) or len(ids))
    monkeypatch.setattr(sequencing_store, "load_record_meta", lambda _aid: None)

    resp = client.post(
        "/api/sequencing/analyses/batch-delete",
        json={
            "ids": ["seq_ok_1", "seq_ok_2", "seq_forbid", "seq_missing", "seq_ok_1"],
            "tokens": {"seq_ok_1": tok_a, "seq_ok_2": tok_b},
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["deleted_ids"] == ["seq_ok_1", "seq_ok_2"]
    assert data["deleted_count"] == 2
    assert {f["analysis_id"] for f in data["failed"]} == {"seq_forbid", "seq_missing"}
    assert deleted_db_batches == [["seq_ok_1", "seq_ok_2"]]
    assert "seq_ok_1" not in sr._ANALYSES
    assert "seq_ok_2" not in sr._ANALYSES
    assert "seq_forbid" in sr._ANALYSES

    with sr._STORE_LOCK:
        sr._ANALYSES.clear()


def test_single_delete_uses_meta_only_without_trace_load(monkeypatch):
    client = _make_client()
    tok = "tok_single_999"
    meta_record = {
        "analysis_id": "seq_db_only",
        "owner_id": None,
        "access_token_hash": hashlib.sha256(tok.encode("utf-8")).hexdigest(),
    }
    with sr._STORE_LOCK:
        sr._ANALYSES.clear()

    monkeypatch.setattr(sequencing_store, "load_record_meta", lambda aid: meta_record if aid == "seq_db_only" else None)
    monkeypatch.setattr(sequencing_store, "load_trace", lambda _aid: (_ for _ in ()).throw(AssertionError("不应加载峰图")))
    removed = []
    monkeypatch.setattr(sequencing_store, "delete_record", lambda aid: removed.append(aid))

    r_bad = client.delete("/api/sequencing/analyses/seq_db_only")
    assert r_bad.status_code == 403
    assert removed == []

    r_ok = client.delete("/api/sequencing/analyses/seq_db_only", headers={"X-Access-Token": tok})
    assert r_ok.status_code == 200
    assert removed == ["seq_db_only"]
