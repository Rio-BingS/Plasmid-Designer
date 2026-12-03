"""批量设计历史列表与删除、测序落库并发槽剥离及工程观察项回归测试"""

import asyncio
import io
import uuid

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.adhoc_vector import overhang_bases
from app.auth.jwt_auth import User, get_current_user, hash_password
from app.database import SessionLocal
from app.database.crud import create_user
from app.database.models import BatchDesignDB, BatchJobDB, DesignDB, UserDB
from app.main import app
from app.rate_limit import classify_endpoint
from app.routes import batch_routes, design_routes
from app.routes import sequencing_routes as sr
from app.schemas import DesignRequest, DesignStatus, DesignVectorInput
from app.storage.memory_store import MemoryBatchStore, MemoryDesignStore


SYNTH_DNA_1 = "ATGGTGAGCAAGGGCGAGGAGCTGTTCACCGGGGTGGTGCCCATCCTGGTCGAGCTGGACGGCGACGTAAACGGCCACAAGTTCAGCGTGTCCGGCGAGGGCGAGGGCGATGCCACCTAC"
SYNTH_DNA_2 = "ATGGTGAGCAAGGGCGAGGAGGATAACATGGCCATCATCAAGGAGTTCATGCGCTTCAAGGTGCACATGGAGGGCTCCGTGAACGGCCACGAGTTCGAGATCGAGGGCGAGGGCGAGGGC"


@pytest.fixture()
def auth_users():
    """在真实 SessionLocal 测试库内创建普通用户 A、普通用户 B 与管理员（覆盖真实外键约束）"""
    db = SessionLocal()
    created_ids = []
    try:
        suf = uuid.uuid4().hex[:8]
        ua = create_user(
            db,
            email=f"batch_hist_a_{suf}@example.org",
            username=f"batch_a_{suf}",
            hashed_password=hash_password("Passw0rd123!"),
            is_admin=False,
            email_verified=True,
        )
        ub = create_user(
            db,
            email=f"batch_hist_b_{suf}@example.org",
            username=f"batch_b_{suf}",
            hashed_password=hash_password("Passw0rd123!"),
            is_admin=False,
            email_verified=True,
        )
        admin = create_user(
            db,
            email=f"batch_hist_adm_{suf}@example.org",
            username=f"batch_adm_{suf}",
            hashed_password=hash_password("Passw0rd123!"),
            is_admin=True,
            email_verified=True,
        )
        created_ids = [ua.id, ub.id, admin.id]
        users = {
            "a": User(id=ua.id, email=ua.email, username=ua.username, is_admin=False),
            "b": User(id=ub.id, email=ub.email, username=ub.username, is_admin=False),
            "admin": User(id=admin.id, email=admin.email, username=admin.username, is_admin=True),
        }
    finally:
        db.close()

    yield users

    app.dependency_overrides.pop(get_current_user, None)
    db = SessionLocal()
    try:
        for uid in created_ids:
            for job in db.query(BatchJobDB).filter(BatchJobDB.user_id == uid).all():
                db.delete(job)
            db.flush()
            for d in db.query(DesignDB).filter(DesignDB.user_id == uid).all():
                db.delete(d)
            u = db.query(UserDB).filter(UserDB.id == uid).first()
            if u is not None:
                db.delete(u)
        db.commit()
    finally:
        db.close()


def _as_user(user_obj):
    if user_obj is None:
        app.dependency_overrides[get_current_user] = lambda: None
    else:
        app.dependency_overrides[get_current_user] = lambda: user_obj


def _batch_payload(names=("GFP_synth", "mCherry_synth")):
    seqs = [SYNTH_DNA_1, SYNTH_DNA_2][: len(names)]
    return {
        "sequences": seqs,
        "sequence_names": list(names),
        "sequence_type": "dna",
        "optimize_codons": False,
        "cloning_method": "restriction",
        "enzyme_5": "EcoRI",
        "enzyme_3": "HindIII",
        "vector_id": "pET-28a",
    }


class TestBatchHistoryAndDelete:
    def test_rate_limit_classification_for_batch_history_and_delete(self):
        assert classify_endpoint("GET", "/api/design/batch") == "default"
        assert classify_endpoint("DELETE", "/api/design/batch/batch_abc123") == "default"
        assert classify_endpoint("POST", "/api/design/batch") == "batch"

    def test_list_and_delete_batch_owner_isolation_and_db_cascade(self, auth_users):
        client = TestClient(app)

        # 匿名列举返回空列表，匿名删除拒绝 401
        _as_user(None)
        r_anon = client.get("/api/design/batch")
        assert r_anon.status_code == 200
        assert r_anon.json() == {"items": []}
        assert client.delete("/api/design/batch/batch_nonexistent").status_code == 401

        # 用户 A 提交批量任务
        _as_user(auth_users["a"])
        r_create = client.post("/api/design/batch", json=_batch_payload(("GeneAlpha", "GeneBeta")))
        assert r_create.status_code == 200, r_create.text
        batch_id = r_create.json()["batch_id"]

        # 清空内存镜像模拟换设备 / 进程重启后从 DB 回载
        batch_routes.batch_jobs.clear()
        design_routes.designs_db.clear()

        r_list_a = client.get("/api/design/batch")
        assert r_list_a.status_code == 200
        items_a = r_list_a.json()["items"]
        matched = [x for x in items_a if x["batch_id"] == batch_id]
        assert len(matched) == 1
        entry = matched[0]
        assert entry["status"] == "completed"
        assert entry["total"] == 2
        assert entry["completed"] == 2
        assert entry["failed"] == 0
        assert entry["created_at"] is not None
        assert entry["completed_at"] is not None
        assert "GeneAlpha" in entry["sequence_preview"]
        assert "GeneBeta" in entry["sequence_preview"]

        # 记录子设计 ID，确认已在数据库中
        prog = client.get(f"/api/design/batch/{batch_id}").json()
        child_ids = [row["design_id"] for row in prog["results"]]
        assert len(child_ids) == 2

        # 用户 B 看不到用户 A 的批次，也不能删除（403）
        _as_user(auth_users["b"])
        r_list_b = client.get("/api/design/batch")
        assert all(x["batch_id"] != batch_id for x in r_list_b.json()["items"])
        assert client.delete(f"/api/design/batch/{batch_id}").status_code == 403

        # 用户 A 删除自己的批量任务：主表、关联表与同属主子设计一并清除
        _as_user(auth_users["a"])
        r_del = client.delete(f"/api/design/batch/{batch_id}")
        assert r_del.status_code == 200, r_del.text
        assert r_del.json() == {
            "deleted": True,
            "batch_id": batch_id,
            "deleted_designs": 2,
        }
        assert client.get(f"/api/design/batch/{batch_id}").status_code == 404
        for cid in child_ids:
            assert client.get(f"/api/design/{cid}").status_code == 404

        db = SessionLocal()
        try:
            assert db.query(BatchJobDB).filter_by(id=batch_id).first() is None
            assert db.query(BatchDesignDB).filter_by(batch_id=batch_id).count() == 0
            assert db.query(DesignDB).filter(DesignDB.id.in_(child_ids)).count() == 0
        finally:
            db.close()

    def test_anonymous_batch_cannot_be_deleted_by_regular_user_but_admin_can(self, auth_users):
        client = TestClient(app)
        _as_user(None)
        r_create = client.post("/api/design/batch", json=_batch_payload(("AnonGene",)))
        assert r_create.status_code == 200
        anon_batch_id = r_create.json()["batch_id"]

        # 普通登录用户不可删除无属主匿名批次
        _as_user(auth_users["a"])
        assert client.delete(f"/api/design/batch/{anon_batch_id}").status_code == 403

        # 管理员可清理无属主匿名批次
        _as_user(auth_users["admin"])
        r_adm = client.delete(f"/api/design/batch/{anon_batch_id}")
        assert r_adm.status_code == 200
        assert r_adm.json()["deleted"] is True

    def test_memory_store_list_and_delete_batch(self, monkeypatch):
        mem_batch = MemoryBatchStore()
        mem_design = MemoryDesignStore()
        monkeypatch.setattr(batch_routes, "get_batch_store", lambda: mem_batch)
        monkeypatch.setattr(batch_routes, "get_design_store", lambda: mem_design)

        mem_design.save("design_mem_1", {"design_id": "design_mem_1", "user_id": "u_mem"})
        mem_design.save("design_mem_fail", {"design_id": "design_mem_fail", "user_id": "u_mem"})
        mem_batch.save(
            "batch_mem_1",
            {
                "batch_id": "batch_mem_1",
                "user_id": "u_mem",
                "total": 2,
                "completed": 1,
                "failed": 1,
                "status": "completed",
                "results": ["design_mem_1"],
                "errors": [{"index": 1, "sequence_name": "BadSeq", "design_id": "design_mem_fail", "error": "err"}],
            },
        )
        listed = mem_batch.list_batches_by_user("u_mem")
        assert len(listed) == 1
        assert listed[0]["batch_id"] == "batch_mem_1"
        assert mem_batch.list_batches_by_user("other_user") == []

        deleted, child_ids = mem_batch.delete_batch("batch_mem_1")
        assert deleted is True
        assert child_ids == ["design_mem_1", "design_mem_fail"]


class TestSequencingPersistOutsideHeavySlot:
    def test_batch_persists_records_outside_heavy_slot_and_preserves_traces(self, monkeypatch):
        """KNOWN_ISSUES #18：批量分析落库在 _heavy_slot 释放后走 _persist_slot，且待落库记录不被容量淘汰提前清空峰图"""
        from app import sequencing_store
        from tests.abif_utils import make_ab1

        monkeypatch.setattr(sr, "MAX_CONCURRENT_ALIGNMENTS", 1)
        monkeypatch.setattr(sr, "MAX_CONCURRENT_PERSISTS", 1)
        monkeypatch.setattr(sr, "MAX_TRACE_STORED", 1)
        sr._HEAVY_SEMAPHORES.clear()
        sr._PERSIST_SEMAPHORES.clear()

        persist_observations = []
        real_persist = sequencing_store.persist_record

        def spy_persist(record):
            in_heavy = any(s.locked() for s in list(sr._HEAVY_SEMAPHORES.values()))
            in_persist = any(s.locked() for s in list(sr._PERSIST_SEMAPHORES.values()))
            try:
                asyncio.get_running_loop()
                on_loop = True
            except RuntimeError:
                on_loop = False
            has_trace = bool(record.get("_trace_data"))
            persist_observations.append((in_heavy, in_persist, on_loop, has_trace))
            return real_persist(record)

        monkeypatch.setattr(sequencing_store, "persist_record", spy_persist)

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["质粒名称", "克隆号", "测序引物", "测序结果"])
        ws.append(["ConstructP", "C1", "C1-F", None])
        ws.append(["ConstructP", "C2", "C2-F", None])
        buf = io.BytesIO()
        wb.save(buf)

        ref = "ATGAAACGT" * 14 + "TAA"
        files = [
            ("files", ("ConstructP.fasta", f">ConstructP\n{ref}\n".encode(), "application/octet-stream")),
            ("files", ("C1-F.ab1", make_ab1(ref, [40] * len(ref)), "application/octet-stream")),
            ("files", ("C2-F.ab1", make_ab1(ref, [40] * len(ref)), "application/octet-stream")),
            ("excel", ("info.xlsx", buf.getvalue(), "application/octet-stream")),
        ]
        client = TestClient(app)
        resp = client.post("/api/sequencing/analyze-batch", files=files, data={"min_q": "20"})
        assert resp.status_code == 200, resp.text
        assert len(persist_observations) == 2
        # 两条记录落库时 _heavy_slot 均已释放，且即使 MAX_TRACE_STORED=1，落库前 _trace_data 均完好保留
        assert persist_observations == [
            (False, True, False, True),
            (False, True, False, True),
        ]
        assert not sr._PENDING_PERSIST_IDS


class TestP3ObservationItems:
    def test_run_design_task_crash_fallback_populates_names(self, monkeypatch):
        def boom(*_args, **_kwargs):
            raise RuntimeError("unexpected internal crash")

        monkeypatch.setattr(design_routes, "run_design", boom)
        req = DesignRequest(
            sequence=SYNTH_DNA_1,
            sequence_name="MyTargetInsert",
            sequence_type="dna",
            vector_id="custom_vec_1",
            vector=DesignVectorInput(
                id="custom_vec_1",
                name="pCustomBackbone",
                sequence="A" * 2000 + "GAATTC" + "C" * 50 + "AAGCTT" + "G" * 500,
                topology="circular",
            ),
            cloning_method="restriction",
            enzyme_5="EcoRI",
            enzyme_3="HindIII",
        )
        did = f"design_{uuid.uuid4().hex[:12]}"
        design_routes.run_design_task(did, req, user_id=None)
        saved = design_routes._load(did)
        assert saved is not None
        assert saved.status == DesignStatus.FAILED
        assert saved.plasmid_name == "MyTargetInsert"
        assert saved.vector_name == "pCustomBackbone"

    def test_overhang_bases_rejects_short_and_out_of_bounds_coordinates(self):
        bamhi_site = lambda cf: {"name": "BamHI", "cut_fwd": cf}
        # 长度不足 4 bp 的序列（即使环状）不得返回残缺粘端
        assert overhang_bases("", bamhi_site(0), circular=True) == ""
        assert overhang_bases("ATG", bamhi_site(0), circular=True) == ""
        assert overhang_bases("ATG", bamhi_site(2), circular=True) == ""
        assert overhang_bases("ATG", bamhi_site(3), circular=True) == ""

        # 越界 cut_fwd（负数或大于序列长度）一律拒绝，不得切出残缺末端
        seq10 = "AAGGATCCTT"
        assert overhang_bases(seq10, bamhi_site(-1), circular=True) == ""
        assert overhang_bases(seq10, bamhi_site(11), circular=True) == ""
        assert overhang_bases(seq10, bamhi_site(18), circular=True) == ""

        # 合法环状跨原点切口（cut_fwd 在 [len-3, len]）返回完整 4 nt，线性序列同位置返回空串
        assert overhang_bases("TCGAAAGG", bamhi_site(6), circular=True) == "GGTC"
        assert overhang_bases("TCGAAAGG", bamhi_site(6), circular=False) == ""
        assert overhang_bases("GATCAAAA", bamhi_site(8), circular=True) == "GATC"
        assert overhang_bases("GATCAAAA", bamhi_site(8), circular=False) == ""
