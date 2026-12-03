"""P2：批量测序目的基因（CDS）范围模式与本账号历史设计缺图谱自动补全回归测试。

验证要点：
1. 开启 cds_mode 时全质粒按真实拓扑比对（不裁剪参考），范围锁定目标 CDS ± 30 bp 接合区
   （scope_source == "cds_target"），骨架远端差异归入附带发现而不误判目标 CDS 不合格；
   支持显式 cds_name 覆盖与信息表「验证范围」列优先（user > cds_target）。
2. 多 CDS 歧义或无 CDS 的分组降级按未声明口径继续完成比对，并在结论前追加提示，不阻断整批。
3. 缺图谱兜底：当上传批次缺少 .gb/.dna 图谱时，已登录用户自动从本账号已完成同名历史设计
   补全 GenBank 参考并纳入整理包归档；严格隔离多租户（不可匹配他户设计，匿名请求不补全），
   同名不同序列设计歧义不猜；分块会话 finalize 入口同口径生效。
"""

import io
import json
import os
import random
import sys
import uuid
import zipfile

import openpyxl
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from abif_utils import make_trace_ab1  # noqa: E402
from app.auth.jwt_auth import create_access_token, db_user_to_user, hash_password  # noqa: E402
from app.database import SessionLocal, create_user, delete_user  # noqa: E402
from app.main import app  # noqa: E402
from app.routes.design_routes import _persist, designs_db  # noqa: E402
from app.routes.models import CloningMethod, DesignResult, DesignStatus  # noqa: E402
from app.timeutil import utcnow_naive  # noqa: E402
from core.genbank_format import (  # noqa: E402
    format_feature_line,
    format_locus_line,
    format_qualifier,
    render_origin_block,
)


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


@pytest.fixture(autouse=True)
def _all_features_open(monkeypatch):
    from app import site_settings
    from app.features import ALL_FEATURES as _ALL

    state = {
        "registration_open": True,
        "email_verification_required": False,
        "anonymous_features": list(_ALL),
        "user_features": list(_ALL),
    }
    monkeypatch.setattr(
        site_settings, "get_settings", lambda force_refresh=False: json.loads(json.dumps(state))
    )


def _rand_dna(n: int, seed: int) -> str:
    rng = random.Random(seed)
    return "".join(rng.choice("ACGT") for _ in range(n))


def _add_lines(dst: list[str], item) -> None:
    if isinstance(item, list):
        dst.extend(item)
    else:
        dst.append(str(item))


def _make_gb(locus: str, seq: str, cds_list: list[tuple[str, int, int, str]], circular: bool = True) -> bytes:
    lines: list[str] = []
    _add_lines(lines, format_locus_line(locus, len(seq), topology="circular" if circular else "linear"))
    _add_lines(lines, f"DEFINITION  {locus}")
    _add_lines(lines, "FEATURES             Location/Qualifiers")
    _add_lines(lines, f"     source          1..{len(seq)}")
    for name, start, end, strand in cds_list:
        loc = f"complement({start}..{end})" if strand == "-" else f"{start}..{end}"
        _add_lines(lines, format_feature_line("CDS", loc))
        _add_lines(lines, format_qualifier("label", name))
    lines.append("ORIGIN")
    _add_lines(lines, render_origin_block(seq))
    lines.append("//")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _xlsx_with_scope(rows: list[tuple[str, list[str], str]]) -> tuple:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["质粒名称", "测序引物", "验证范围", "测序结果"])
    for name, primers, scope in rows:
        ws.append([name, ";".join(primers), scope, None])
    buf = io.BytesIO()
    wb.save(buf)
    return ("测序信息表.xlsx", buf.getvalue(), "application/octet-stream")


def _build_plasmid_with_two_cds():
    # 2400 bp 环状质粒：AmpR (201..560, 360bp) + AlphaGene (1101..1460, 360bp)
    flank1 = _rand_dna(200, 11)
    amp_cds = "ATG" + (_rand_dna(354, 12).replace("TAA", "TAC").replace("TAG", "TAC").replace("TGA", "TGC")) + "TAA"
    # 确保内部无提前终止密码子：按密码子构造更稳妥
    codons_a = ["GCT", "GGT", "CTG", "AAC", "TTC", "GAC", "CAG", "GTG"]
    amp_cds = "ATG" + "".join(codons_a[i % len(codons_a)] for i in range(118)) + "TAA"  # 360 bp
    mid = _rand_dna(540, 13)
    codons_b = ["AAA", "GAG", "ATC", "TCC", "TAC", "CAC", "ATG", "CCG"]
    alpha_cds = "ATG" + "".join(codons_b[i % len(codons_b)] for i in range(118)) + "TGA"  # 360 bp
    tail = _rand_dna(940, 14)
    full_seq = flank1 + amp_cds + mid + alpha_cds + tail
    assert len(full_seq) == 2400
    feats = [
        ("AmpR", 201, 560, "+"),
        ("AlphaGene", 1101, 1460, "+"),
    ]
    return full_seq, feats


def test_batch_cds_mode_full_plasmid_and_explicit_cds_override(client):
    """开启 cds_mode：全质粒比对不裁参考，仅以目标 CDS ± 30bp 为判定范围；显式 cds_name 可覆盖目标。"""
    full_seq, feats = _build_plasmid_with_two_cds()
    gb_bytes = _make_gb("pVec_AlphaGene", full_seq, feats, circular=True)

    # read1 完整覆盖 AlphaGene 及其两侧接合区 (980..1600, 620bp)，序列完全一致
    read_alpha = full_seq[979:1600]
    # read2 落在骨架远端 (1800..2150) 且携带 1 处替换（在 AlphaGene 范围之外）
    backbone_seg = list(full_seq[1799:2150])
    backbone_seg[150] = "A" if backbone_seg[150] != "A" else "G"
    read_backbone_mut = "".join(backbone_seg)

    files = [
        ("files", ("pVec_AlphaGene.gb", gb_bytes, "application/octet-stream")),
        ("files", ("pVec_AlphaGene_F1.ab1", make_trace_ab1(read_alpha, q=45), "application/octet-stream")),
        ("files", ("pVec_AlphaGene_BB.ab1", make_trace_ab1(read_backbone_mut, q=45), "application/octet-stream")),
    ]

    # 1) 自动匹配 AlphaGene：目标区完整无误 → pass，且参考长度保持完整 2400 bp
    resp = client.post(
        "/api/sequencing/analyze-batch",
        files=files,
        data={"min_q": "20", "cds_mode": "true"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["cds_mode"] is True
    assert len(data["items"]) == 1
    it = data["items"][0]
    assert it["status"] == "analyzed"
    assert it["reference_length"] == 2400  # W8：全质粒比对不裁参考
    assert it["target_cds"] == "AlphaGene"
    assert it["scope_source"] == "cds_target"
    assert it["verdict_status"] == "pass", it["conclusion"]

    # 2) 显式传 cds_name="AmpR"：AmpR 未被任何 read 覆盖 → 不得判 pass
    resp_amp = client.post(
        "/api/sequencing/analyze-batch",
        files=files,
        data={"min_q": "20", "cds_mode": "true", "cds_name": "AmpR"},
    )
    assert resp_amp.status_code == 200, resp_amp.text
    it_amp = resp_amp.json()["items"][0]
    assert it_amp["target_cds"] == "AmpR"
    assert it_amp["scope_source"] == "cds_target"
    assert it_amp["verdict_status"] != "pass"


def test_batch_cds_mode_excel_scope_priority_and_ambiguous_cds_graceful_degrade(client):
    """信息表「验证范围」列优先于 cds_mode（user > cds_target）；无法唯一定位 CDS 的组优雅降级不阻断整批。"""
    full_seq, feats = _build_plasmid_with_two_cds()
    gb_p1 = _make_gb("ConstructOne", full_seq, feats, circular=True)
    gb_p2 = _make_gb("ConstructTwo", full_seq, [("GeneX", 201, 560, "+"), ("GeneY", 1101, 1460, "+")], circular=True)

    read_seg = full_seq[979:1600]
    ab1_1 = make_trace_ab1(read_seg, q=45)
    ab1_2 = make_trace_ab1(read_seg, q=45)

    excel = _xlsx_with_scope([
        ("ConstructOne", ["C1_F"], "1101-1460"),  # 显式范围 → user
        ("ConstructTwo", ["C2_F"], ""),           # GeneX / GeneY 均与名称无关 → 歧义降级
    ])
    files = [
        ("files", ("ConstructOne.gb", gb_p1, "application/octet-stream")),
        ("files", ("ConstructTwo.gb", gb_p2, "application/octet-stream")),
        ("files", ("C1_F.ab1", ab1_1, "application/octet-stream")),
        ("files", ("C2_F.ab1", ab1_2, "application/octet-stream")),
        ("excel", excel),
    ]
    resp = client.post(
        "/api/sequencing/analyze-batch",
        files=files,
        data={"min_q": "20", "cds_mode": "true"},
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 2

    assert items[0]["scope_source"] == "user"
    assert items[0]["target_cds"] is None
    assert items[0]["verdict_status"] == "pass"

    assert items[1]["status"] == "analyzed"
    assert "目的基因未定位" in items[1]["conclusion"]
    assert "GeneX" in items[1]["conclusion"] and "GeneY" in items[1]["conclusion"]


def test_batch_cds_mode_missing_map_rescued_from_user_design_with_tenant_isolation(client):
    """缺图谱优先兜底：从当前登录用户已完成设计自动补全构建体参考与目的基因，严格隔离他户与匿名，并写入整理包。"""
    full_seq, _ = _build_plasmid_with_two_cds()
    read_alpha = full_seq[979:1600]
    ab1_alpha = make_trace_ab1(read_alpha, q=45)

    db = SessionLocal()
    uid_a = uid_b = None
    did_a = f"design_{uuid.uuid4().hex[:10]}"
    did_b = f"design_{uuid.uuid4().hex[:10]}"
    did_dup1 = f"design_{uuid.uuid4().hex[:10]}"
    did_dup2 = f"design_{uuid.uuid4().hex[:10]}"
    try:
        user_a = create_user(
            db, email=f"seqa-{uuid.uuid4().hex[:6]}@example.com",
            username="seq_user_a", hashed_password=hash_password("Pass1234!!"), email_verified=True,
        )
        user_b = create_user(
            db, email=f"seqb-{uuid.uuid4().hex[:6]}@example.com",
            username="seq_user_b", hashed_password=hash_password("Pass1234!!"), email_verified=True,
        )
        uid_a, uid_b = user_a.id, user_b.id
        tok_a = create_access_token(db_user_to_user(user_a), user_a.token_version)
        hdr_a = {"Authorization": f"Bearer {tok_a}"}

        # 用户 A 的已完成设计：pET28a-AlphaGene
        res_a = DesignResult(
            design_id=did_a,
            user_id=uid_a,
            status=DesignStatus.COMPLETED,
            plasmid_name="pET28a-AlphaGene",
            vector_id="pET-28a",
            vector_name="pET-28a",
            cloning_method=CloningMethod.GIBSON,
            topology="circular",
            input_sequence=full_seq[1100:1460],
            optimized_sequence=full_seq[1100:1460],
            construct_sequence=full_seq,
            insert_start=1101,
            insert_end=1460,
            construct_features=[
                {"name": "AmpR", "type": "CDS", "start": 201, "end": 560, "strand": "+"},
                {"name": "AlphaGene", "type": "CDS", "start": 1101, "end": 1460, "strand": "+"},
            ],
            final_length=len(full_seq),
            validation_passed=True,
            created_at=utcnow_naive(),
        )
        _persist(res_a)

        # 用户 B 的已完成设计：pET28a-OtherUserGene（用户 A 绝不可命中）
        res_b = res_a.model_copy(update={
            "design_id": did_b,
            "user_id": uid_b,
            "plasmid_name": "pET28a-OtherUserGene",
        })
        _persist(res_b)

        # 用户 A 的同名不同序列歧义设计：pET28a-DupGene（不应盲猜）
        dup_1 = res_a.model_copy(update={"design_id": did_dup1, "plasmid_name": "pET28a-DupGene"})
        dup_2 = res_a.model_copy(update={
            "design_id": did_dup2,
            "plasmid_name": "pET28a-DupGene",
            "construct_sequence": "A" * 100 + full_seq[100:],
        })
        _persist(dup_1)
        _persist(dup_2)

        # 场景 A：带信息表但完全不传 .gb 图谱（同时检验本账号补全、跨租户隔离与同名歧义不猜）
        excel = _xlsx_with_scope([
            ("pET28a-AlphaGene", ["Alpha_F"], ""),
            ("pET28a-OtherUserGene", ["Other_F"], ""),
            ("pET28a-DupGene", ["Dup_F"], ""),
        ])
        resp = client.post(
            "/api/sequencing/analyze-batch",
            files=[
                ("files", ("Alpha_F.ab1", ab1_alpha, "application/octet-stream")),
                ("files", ("Other_F.ab1", ab1_alpha, "application/octet-stream")),
                ("files", ("Dup_F.ab1", ab1_alpha, "application/octet-stream")),
                ("excel", excel),
            ],
            data={"min_q": "20", "cds_mode": "true"},
            headers=hdr_a,
        )
        assert resp.status_code == 200, resp.text
        payload = resp.json()
        by_plasmid = {it["plasmid"]: it for it in payload["items"]}

        it_ok = by_plasmid["pET28a-AlphaGene"]
        assert it_ok["status"] == "analyzed"
        assert it_ok["reference_from_design"] is True
        assert it_ok["target_cds"] == "AlphaGene"
        assert it_ok["scope_source"] == "cds_target"
        assert it_ok["verdict_status"] == "pass"

        # 跨用户与同名不同序列均维持 no_reference
        assert by_plasmid["pET28a-OtherUserGene"]["status"] == "no_reference"
        assert by_plasmid["pET28a-DupGene"]["status"] == "no_reference"

        # 整理包 ZIP 中包含自动补全生成的 .gb 图谱
        assert payload.get("report_ready") is True
        r_zip = client.get(f"/api/sequencing/batches/{payload['batch_id']}/report", headers=hdr_a)
        assert r_zip.status_code == 200
        with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
            assert any(n.endswith("pET28a-AlphaGene.gb") for n in zf.namelist())

        # 场景 B：匿名请求同一份数据 → 不得补全用户 A 的设计
        resp_anon = client.post(
            "/api/sequencing/analyze-batch",
            files=[
                ("files", ("Alpha_F.ab1", ab1_alpha, "application/octet-stream")),
                ("excel", excel),
            ],
            data={"min_q": "20", "cds_mode": "true"},
        )
        assert resp_anon.status_code == 200
        anon_map = {it["plasmid"]: it for it in resp_anon.json()["items"]}
        assert anon_map["pET28a-AlphaGene"]["status"] == "no_reference"

        # 场景 C：分块会话 finalize + 无信息表纯 .ab1 文件夹（仅上传 pET28a-AlphaGene_F1.ab1）
        s_create = client.post(
            "/api/sequencing/batch-sessions",
            data={"manifest": json.dumps([{"name": "pET28a-AlphaGene_F1.ab1", "size": len(ab1_alpha)}])},
            headers=hdr_a,
        )
        assert s_create.status_code == 200, s_create.text
        sid = s_create.json()["session_id"]

        s_up = client.post(
            f"/api/sequencing/batch-sessions/{sid}/files",
            files=[("files", ("pET28a-AlphaGene_F1.ab1", ab1_alpha, "application/octet-stream"))],
            data={"chunk_index": "0"},
            headers=hdr_a,
        )
        assert s_up.status_code == 200, s_up.text

        s_fin = client.post(
            f"/api/sequencing/batch-sessions/{sid}/finalize",
            data={"min_q": "20", "cds_mode": "true"},
            headers=hdr_a,
        )
        assert s_fin.status_code == 200, s_fin.text
        fin_data = s_fin.json()
        assert fin_data["cds_mode"] is True
        assert fin_data["unmatched"] == []
        assert len(fin_data["items"]) == 1
        assert fin_data["items"][0]["reference_from_design"] is True
        assert fin_data["items"][0]["target_cds"] == "AlphaGene"
        assert fin_data["items"][0]["verdict_status"] == "pass"
    finally:
        for did in (did_a, did_b, did_dup1, did_dup2):
            designs_db.pop(did, None)
        if uid_a:
            delete_user(db, uid_a)
        if uid_b:
            delete_user(db, uid_b)
        db.close()
