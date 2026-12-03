"""
导出格式模块
支持多种格式导出：GenBank、SnapGene .dna、Benchling JSON、FASTA
"""
import json
import zipfile
import io
from datetime import datetime
from typing import Dict, List
from dataclasses import dataclass
import struct
import logging

from core.genbank_format import (
    format_feature_line, format_locus_line, format_qualifier,
    render_origin_block,
)

logger = logging.getLogger(__name__)


@dataclass
class SequenceFeature:
    """序列特征"""
    name: str
    feature_type: str
    start: int
    end: int
    strand: str  # '+' or '-'
    color: str = "#4A90D9"
    description: str = ""


@dataclass
class ExportData:
    """导出数据结构"""
    name: str
    sequence: str
    features: List[SequenceFeature]
    description: str = ""
    is_circular: bool = True
    created_at: datetime = None
    # 10e③：文件级 COMMENT（GenBank）。设计酶的「避开」清单写在这里：
    # 「pd_design_enzymes: avoid=A,B」，Sanger 分析读回作为用户指定
    comment: str = ""
    
    def __post_init__(self):
        if self.created_at is None:
            self.created_at = datetime.now()


class GenBankExporter:
    """GenBank 格式导出器"""
    
    @staticmethod
    def export(data: ExportData) -> str:
        """
        导出为 GenBank 格式
        
        GenBank 格式规范：
        - LOCUS: 序列基本信息
        - FEATURES: 特征注释
        - ORIGIN: 序列数据
        """
        lines = []
        
        # LOCUS 行
        locus_name = data.name[:16].replace(' ', '_').replace('-', '_')
        seq_length = len(data.sequence)
        topology = "circular" if data.is_circular else "linear"

        lines.append(format_locus_line(locus_name, seq_length, topology=topology,
                                       date=data.created_at))
        
        # DEFINITION
        lines.append(f"DEFINITION  {data.description or data.name}")
        
        # ACCESSION
        lines.append(f"ACCESSION   {locus_name}")
        
        # VERSION
        lines.append(f"VERSION     {locus_name}.1")

        # COMMENT（10e③ 设计酶避开清单等）
        if data.comment:
            for i, ln in enumerate(data.comment.splitlines()):
                lines.append(("COMMENT     " if i == 0 else "            ") + ln)
        
        # SOURCE
        lines.append("SOURCE      synthetic DNA construct")
        lines.append("  ORGANISM  synthetic DNA construct")
        lines.append("            other sequences; artificial sequences.")
        
        # FEATURES
        lines.append("FEATURES             Location/Qualifiers")
        lines.append(f"     source          1..{seq_length}")
        lines.append(f'                     /organism="synthetic DNA construct"')
        lines.append('                     /mol_type="other DNA"')
        
        for feature in data.features:
            feature_type = feature.feature_type.upper()
            if feature.strand == '+':
                location = f"{feature.start}..{feature.end}"
            else:
                location = f"complement({feature.start}..{feature.end})"

            lines.append(format_feature_line(feature_type, location))
            lines.append(format_qualifier("label", feature.name))
            if feature.description:
                lines.append(format_qualifier("note", feature.description))
            lines.append(format_qualifier("color", feature.color))

        # ORIGIN
        lines.append("ORIGIN")
        lines.extend(render_origin_block(data.sequence))
        
        lines.append("//")
        
        return '\n'.join(lines)


class SnapGeneExporter:
    """SnapGene .dna 标准 TLV 二进制格式导出器"""

    @staticmethod
    def export(data: ExportData) -> bytes:
        """导出为标准 SnapGene .dna 二进制格式（兼容 Bio.SeqIO 与 snapgene_reader）。"""
        from xml.sax.saxutils import escape, quoteattr

        output = io.BytesIO()
        # Packet 0x09: Cookie (magic "SnapGene", seq_type=1 DNA, exp=6, imp=3)
        cookie_body = struct.pack(">8sHHH", b"SnapGene", 1, 6, 3)
        output.write(b"\x09" + struct.pack(">I", len(cookie_body)) + cookie_body)

        # Packet 0x00: DNA sequence (bit 0 = circular, bit 1 = double-stranded)
        seq_clean = (data.sequence or "").upper().encode("ascii", errors="ignore")
        flags = (0x01 if data.is_circular else 0x00) | 0x02
        output.write(b"\x00" + struct.pack(">I", 1 + len(seq_clean)) + struct.pack(">B", flags) + seq_clean)

        # Packet 0x06: Notes XML (Type, LastModified, Comments)
        dt_str = (data.created_at or datetime.now()).strftime("%Y.%m.%d")
        comments = " ".join(x for x in (data.name, data.description, data.comment) if x).strip()
        notes_xml = (
            "<Notes>"
            "<Type>Synthetic</Type>"
            f"<LastModified>{escape(dt_str)}</LastModified>"
            + (f"<Comments>{escape(comments)}</Comments>" if comments else "")
            + "</Notes>"
        ).encode("utf-8")
        output.write(b"\x06" + struct.pack(">I", len(notes_xml)) + notes_xml)

        # Packet 0x0A: Features XML
        seq_len = max(1, len(seq_clean))
        if data.features:
            feat_nodes: List[str] = []
            for feat in data.features:
                start = max(1, min(int(feat.start or 1), seq_len))
                end = max(1, min(int(feat.end or start), seq_len))
                direction = "2" if feat.strand == "-" else ("1" if feat.strand == "+" else "0")
                ftype = feat.feature_type or "misc_feature"
                fname = feat.name or "feature"
                fcolor = feat.color or "#4A90D9"
                quals = [f"<Q name=\"label\"><V text={quoteattr(fname)}/></Q>"]
                if feat.description:
                    quals.append(f"<Q name=\"note\"><V text={quoteattr(feat.description)}/></Q>")
                feat_nodes.append(
                    f"<Feature name={quoteattr(fname)} directionality={quoteattr(direction)} type={quoteattr(ftype)}>"
                    f"<Segment range=\"{start}-{end}\" color={quoteattr(fcolor)} type=\"standard\"/>"
                    + "".join(quals)
                    + "</Feature>"
                )
            feats_xml = ("<Features>" + "".join(feat_nodes) + "</Features>").encode("utf-8")
            output.write(b"\x0a" + struct.pack(">I", len(feats_xml)) + feats_xml)

        return output.getvalue()


class BenchlingExporter:
    """Benchling JSON 格式导出器"""
    
    @staticmethod
    def export(data: ExportData) -> str:
        """
        导出为 Benchling JSON 格式
        
        Benchling 格式结构：
        - bases: 序列数据
        - annotations: 特征注释
        - metadata: 元数据
        """
        annotations = []
        for i, feature in enumerate(data.features):
            annotations.append({
                "name": feature.name,
                "type": feature.feature_type,
                "start": feature.start - 1,  # Benchling 使用 0-indexed
                "end": feature.end,
                "strand": 1 if feature.strand == '+' else -1,
                "color": feature.color,
                "notes": feature.description
            })
        
        benchling_data = {
            "name": data.name,
            "bases": data.sequence.upper(),
            "annotations": annotations,
            "isCircular": data.is_circular,
            "folderId": None,
            "schemaId": None,
            "customFields": {},
            "namingStrategy": {
                "strategy": "keep_existing_name"
            },
            "primers": [],
            "translations": []
        }
        
        return json.dumps(benchling_data, indent=2)


class FASTAExporter:
    """FASTA 格式导出器"""
    
    @staticmethod
    def export(data: ExportData) -> str:
        """
        导出为 FASTA 格式
        
        格式：>name description
              SEQUENCE
        """
        header = f">{data.name}"
        if data.description:
            header += f" {data.description}"
        
        # 序列每行 60 个字符
        seq = data.sequence.upper()
        seq_lines = [seq[i:i+60] for i in range(0, len(seq), 60)]
        
        return '\n'.join([header] + seq_lines)


class SBOLExporter:
    """SBOL (Synthetic Biology Open Language) 格式导出器"""
    
    @staticmethod
    def export(data: ExportData) -> str:
        """
        导出为 SBOL 格式（简化版）
        
        SBOL 是合成生物学的标准数据交换格式
        """
        sbol = {
            "@context": "https://sbolstandard.org/examples/sbol3",
            "@type": "Component",
            "identity": f"https://example.org/{data.name}",
            "namespace": "https://example.org",
            "type": "DnaRegion",
            "sequences": [{
                "@type": "Sequence",
                "identity": f"https://example.org/{data.name}/sequence",
                "encoding": "http://www.chem.qmul.ac.uk/iupac/",
                "elements": data.sequence.upper()
            }],
            "features": []
        }
        
        for i, feature in enumerate(data.features):
            sbol["features"].append({
                "@type": "SequenceFeature",
                "identity": f"https://example.org/{data.name}/feature/{i}",
                "location": {
                    "@type": "Range",
                    "start": feature.start,
                    "end": feature.end,
                    "orientation": "https://sbolstandard.org/examples/forward" if feature.strand == '+' else "https://sbolstandard.org/examples/reverse"
                }
            })
        
        return json.dumps(sbol, indent=2)


class ExportManager:
    """导出管理器"""
    
    exporters = {
        "genbank": GenBankExporter,
        "snapgene": SnapGeneExporter,
        "benchling": BenchlingExporter,
        "fasta": FASTAExporter,
        "sbol": SBOLExporter
    }
    
    @classmethod
    def export(cls, data: ExportData, format: str) -> tuple[str | bytes, str]:
        """
        导出数据到指定格式
        
        Args:
            data: 导出数据
            format: 格式名称 (genbank, snapgene, benchling, fasta, sbol)
        
        Returns:
            (导出内容, MIME类型)
        """
        format = format.lower()
        
        if format not in cls.exporters:
            raise ValueError(f"不支持的导出格式: {format}")
        
        exporter = cls.exporters[format]
        content = exporter.export(data)
        
        mime_types = {
            "genbank": "text/plain",
            "snapgene": "application/octet-stream",
            "benchling": "application/json",
            "fasta": "text/plain",
            "sbol": "application/json"
        }
        
        return content, mime_types[format]
    
    @classmethod
    def export_all(cls, data: ExportData) -> bytes:
        """
        导出所有格式为 ZIP 文件
        
        Returns:
            ZIP 文件字节
        """
        zip_buffer = io.BytesIO()
        
        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
            # GenBank
            gb_content, _ = cls.export(data, "genbank")
            zf.writestr(f"{data.name}.gb", gb_content)
            
            # FASTA
            fasta_content, _ = cls.export(data, "fasta")
            zf.writestr(f"{data.name}.fasta", fasta_content)
            
            # Benchling JSON
            benchling_content, _ = cls.export(data, "benchling")
            zf.writestr(f"{data.name}_benchling.json", benchling_content)
            
            # SBOL
            sbol_content, _ = cls.export(data, "sbol")
            zf.writestr(f"{data.name}_sbol.json", sbol_content)
            
            # SnapGene
            snapgene_content, _ = cls.export(data, "snapgene")
            zf.writestr(f"{data.name}.dna", snapgene_content)
        
        zip_buffer.seek(0)
        return zip_buffer.getvalue()
    
    @classmethod
    def get_supported_formats(cls) -> List[Dict[str, str]]:
        """获取支持的导出格式列表"""
        return [
            {"id": "genbank", "name": "GenBank", "extension": ".gb", "description": "标准生物序列格式"},
            {"id": "snapgene", "name": "SnapGene", "extension": ".dna", "description": "SnapGene 项目文件"},
            {"id": "benchling", "name": "Benchling", "extension": ".json", "description": "Benchling 导入格式"},
            {"id": "fasta", "name": "FASTA", "extension": ".fasta", "description": "简单序列格式"},
            {"id": "sbol", "name": "SBOL", "extension": ".json", "description": "合成生物学标准格式"}
        ]


# 导出辅助函数
def create_export_data_from_design(design_result: Dict) -> ExportData:
    """从设计结果创建导出数据（优先使用完整构建体序列、特征与真实拓扑）"""
    from core.seq_utils import revcomp

    sequence = (
        design_result.get("construct_sequence")
        or design_result.get("optimized_sequence")
        or ""
    )
    seq_up = sequence.upper()
    seq_rc = revcomp(seq_up) if seq_up else ""
    is_circular = str(design_result.get("topology") or "circular").lower() != "linear"
    features: List[SequenceFeature] = []

    for feat in design_result.get("construct_features") or []:
        features.append(SequenceFeature(
            name=feat.get("name", "feature"),
            feature_type=feat.get("type", "misc_feature"),
            start=int(feat.get("start", 1) or 1),
            end=int(feat.get("end", 1) or 1),
            strand="-" if str(feat.get("strand", "+")) in ("-", "-1") else "+",
            color=feat.get("color", "#4A90D9"),
            description=feat.get("description", "") or "",
        ))

    # 添加引物真实结合位置特征（避免一律叠在 1..len）
    for primer in design_result.get("primers") or []:
        p_full = (primer.get("full_sequence") or primer.get("sequence") or "").upper()
        p_core = (primer.get("sequence") or p_full).upper()
        probe = p_core[-20:] if len(p_core) > 20 else p_core
        p_start, p_end, p_strand = 1, max(1, len(p_core)), "+"
        if probe and seq_up:
            idx = seq_up.find(probe)
            if idx != -1:
                p_start = idx + 1
                p_end = idx + len(probe)
                p_strand = "+"
            elif seq_rc:
                idx_rc = seq_rc.find(probe)
                if idx_rc != -1:
                    p_start = len(seq_up) - idx_rc - len(probe) + 1
                    p_end = len(seq_up) - idx_rc
                    p_strand = "-"
        features.append(SequenceFeature(
            name=primer.get("name", "primer"),
            feature_type="primer_bind",
            start=p_start,
            end=p_end,
            strand=p_strand,
            color="#FF6B6B",
            description=f"Tm: {primer.get('tm', 0):.1f}°C",
        ))

    enz_feats, comment = design_enzyme_annotations(design_result, sequence, is_circular)
    features.extend(enz_feats)
    return ExportData(
        name=design_result.get("plasmid_name") or design_result.get("design_id", "design"),
        sequence=sequence,
        features=features,
        description=f"Designed with Plasmid Designer - {design_result.get('vector_name', '')}",
        is_circular=is_circular,
        comment=comment,
    )


def design_enzyme_annotations(design_result: Dict, sequence: str,
                              circular: bool = True):
    """10e③（用户 2026-11-17 拍板）：构建导出写入设计酶标注，供 Sanger
    分析读回作为「用户指定」的设计酶集合。

    - 克隆酶 / 线性化酶在导出序列上的每个位点写一条 misc_feature：
      /label=酶名，/note="pd_enzyme role=cloning|linearize"；
    - 避开的酶（设计时排除的酶，序列上不应有位点）写文件级 COMMENT
      「pd_design_enzymes: avoid=A,B」。
    返回 (features, comment)。"""
    from core.enzyme_sites import canonical_enzyme_name, find_enzyme_sites
    feats: List[SequenceFeature] = []
    method = str(design_result.get("cloning_method") or "").lower()
    role = "linearize" if "gibson" in method else "cloning"
    names = [canonical_enzyme_name(e) for e in (design_result.get("cloning_enzymes") or []) if e]
    if names and sequence:
        seen = set()
        for site in find_enzyme_sites(sequence, names, circular):
            key = (site["name"], site["position"])
            if key in seen:
                continue
            seen.add(key)
            L = len(site.get("recognition") or "") or 1
            start = int(site["position"])
            feats.append(SequenceFeature(
                name=site["name"], feature_type="misc_feature",
                start=start, end=min(len(sequence), start + L - 1), strand="+",
                color="#B0B0B0", description=f"pd_enzyme role={role}"))
    req = design_result.get("request") or {}
    avoid = [canonical_enzyme_name(e) for e in
             (design_result.get("exclude_enzymes") or req.get("exclude_enzymes") or []) if e]
    comment = f"pd_design_enzymes: avoid={','.join(avoid)}" if avoid else ""
    return feats, comment


def create_export_data_from_vector(vector: Dict) -> ExportData:
    """从载体数据创建导出数据"""
    features = []
    
    for feat in vector.get("features", []):
        features.append(SequenceFeature(
            name=feat.get("name", "feature"),
            feature_type=feat.get("type", "misc_feature"),
            start=feat.get("start", 1),
            end=feat.get("end", 100),
            strand=feat.get("strand", "+"),
            color=feat.get("color", "#4A90D9"),
            description=feat.get("description", "")
        ))
    
    return ExportData(
        name=vector.get("name", "vector"),
        sequence=vector.get("sequence", ""),
        features=features,
        description=vector.get("description", ""),
        is_circular=str(vector.get("topology") or "circular").lower() != "linear"
    )
