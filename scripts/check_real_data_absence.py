#!/usr/bin/env python3
"""防回潮守卫：真实测序数据及其衍生信息一律不入 git 仓库（阻断）。

2026-11-21 政策（用户定策）：真实测序数据**含脱敏件**同属真实数据，
连同其衍生测试信息（真实样本代号、真实位点/基线）一律不进 git 仓库；
真实数据回归在本机专用目录跑（tests/data/real_ab1/，gitignored，随数据
放测试文件，pytest 自动收集），GitHub CI 不跑真实数据回归。

三种模式：

1. 无参数——扫描当前工作树的 git 跟踪文件（本地自检用）。
2. ``--index``——扫描 Git 索引快照（pre-commit 用；不读工作区，检查对象
   与即将提交的内容一致）。
3. ``--tree COMMIT [COMMIT ...]``——对每棵提交树做完整路径、格式和内容
   检查。中间提交的数据即使后来被删，也仍在 Git 历史中，不能豁免。

发现以下任一情况退出码 1：

1. 格式：扩展名白名单外的任何文件（白名单 = 2026-11-22 全量盘点 23 种，
   见 ALLOWED_EXTENSIONS——真实数据格式开放、黑名单枚举不完，反转为准入）；
   fasta 仅限 tests/fixtures/（tracy 合成 fixture），仓库其它位置的
   fasta 同样拦截。
2. 路径：`tests/data/real_ab1/` 下的任何文件；15 种测序交付格式
   （AB 系原始/导出、Sanger 文本序列、Chromas、Phred、SnapGene、交付
   压缩包、交付清单/报告）在 sanger_bench 之外的任何位置
   （sanger_bench 的 310/3100/3730.ab1 是 Biopython 官方公开测试集，
   Biopython License 允许再分发，允许入库）。
3. 内容：真实样本/参考标识与真实位点标识（词边界匹配——requirements
   哈希串、公共载体 pET-28a 坐标等数字误报由 `\\b` 规避）；任何扩展名
   的文件以 ABIF magic 开头（改名也躲不过）。

白名单：本脚本自身（含 token 字面量）。

用法：
    python scripts/check_real_data_absence.py                  # 工作树模式
    python scripts/check_real_data_absence.py --tree HEAD B C  # 树模式
"""

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

def repository_root() -> Path:
    """以调用方当前 Git 仓库为准，支持 worktree、隔离测试与临时克隆。"""
    out = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        capture_output=True, text=True, check=True)
    return Path(out.stdout.strip()).resolve()


REPO = repository_root()
SELF = "scripts/check_real_data_absence.py"

# 路径规则
BANNED_PATH_PARTS = ("tests/data/real_ab1/", "tests\\data\\real_ab1\\")
# 测序交付场景专属格式（2026-11-22 与 .gitignore 全局忽略清单对齐：
# AB 系原始/导出、Sanger 文本序列、Chromas、Phred、SnapGene、交付
# 压缩包、交付清单/报告文档）。FASTA 等通用序列格式不在列——合成
# fixture（如 tracy allele）与真实序列无法从内容区分，靠 real_ab1
# 目录忽略 + 政策约束（KNOWN_ISSUES 第 23 条）。
BANNED_SUFFIXES = (
    ".ab1", ".abi", ".ab", ".dna", ".scf", ".ced", ".seq", ".chromas",
    ".phd.1", ".zip", ".7z", ".rar", ".xlsx", ".xls", ".pdf",
)
# 二进制/公开基准豁免只认精确路径 + SHA256。替换公开件或往同目录添加
# 文件都不得绕过格式与 ABIF 检查。
PUBLIC_BENCHMARK_SHA256 = {
    "tests/data/sanger_bench/310.ab1":
        "0a395d39520d24a89af4c77dd55fd7fb632e732a6da807ceb6ead0c2465cb887",
    "tests/data/sanger_bench/3100.ab1":
        "78588d824dd967a1e58a9667a8f7ca1687ba38266420bbc5a6562c1893888efd",
    "tests/data/sanger_bench/3730.ab1":
        "e4663e4db40232576ccdda5b878dddb01ef80a3d1b032941ba053146ce53f77b",
}
# ABIF 文件头（ab1/abi 系原始格式 magic）：扩展名改名也躲不过的兜底。
ABIF_MAGIC = b"ABIF"

# 扩展名白名单准入（2026-11-22 反转策略）：真实数据的格式是开放的
# （.bg/.fastq/将来的任何新形态），黑名单永远枚举不全；反过来仓库
# 合法需要的格式是有限的——2026-11-22 全量盘点 23 种。**白名单外的
# 任何格式一律拦截**，确属合法新格式时在此登记并说明理由（这次
# 显式决策就是防回潮闸门）。ab1 仅限 sanger_bench 公开三件（路径
# 规则兜底），fasta 仅限 tests/fixtures/（tracy 合成 fixture）——
# 真实序列数据不能以 fasta 形态进仓库其它位置。
ALLOWED_EXTENSIONS = frozenset((
    "ab1", "backend", "conf", "css", "dockerignore", "example", "fasta",
    "frontend", "gitignore", "html", "in", "ini", "json", "mako", "md",
    "ps1", "py", "service", "sh", "ts", "txt", "vue", "yaml", "yml",
))
# 无扩展名的合法文件（按 basename 放行；隐藏文件也在这里精确登记）。
ALLOWED_BASENAMES = frozenset((
    "license", "makefile", "pre-push", "pre-commit",
    ".gitignore", ".dockerignore", ".gitattributes", ".editorconfig",
))
# fasta（合成序列 fixture 的合法格式，也是真实数据的常见交付形态）
# 只许出现在合成 fixture 目录
FASTA_ALLOWED_DIRS = ("tests/fixtures/", "tests\\fixtures\\")

# 内容规则：真实样本代号 / 真实参考名 / 真实位点标识（词边界）
BANNED_STRINGS = (
    "S99676", "S00001", "S00024", "S00025", "S00067",
    "SZ00002", "SZ15674",
    "MUTPK", "DEMO1", "DEMO6", "DEMO7",
    "ins335", "ins440", "del4081",
)
BANNED_PATTERNS = (
    re.compile(r"\b4081\b"),
    re.compile(r"\b4187\b"),
    # 防止本机绝对路径与试验数据目录引用混入交付物
    re.compile(r"[A-Za-z]:\\(?:Users|Project|Desktop|Documents)\\", re.IGNORECASE),
    re.compile(r"\bTest example\b", re.IGNORECASE),
)
# 内容白名单：公共参考数据（pET-28a 等公共载体的坐标是公开信息）
CONTENT_ALLOWLIST_DIRS = ("src/frontend/tests/fixtures/map/",)


def working_tree_files() -> list[str]:
    return [path for path, _ in tree_entries("--files")]


def tree_entries(treeish: str) -> list[tuple[str, str]]:
    """列出提交/索引树的全部 blob（一次 ls-tree，不读内容）。"""
    args = ["git", "ls-tree", "-r", "-z"]
    if treeish == "--files":
        args = ["git", "ls-files", "-s", "-z"]
    else:
        args.append(treeish)
    out = subprocess.run(args, cwd=REPO, capture_output=True, check=True)
    entries = []
    for entry in out.stdout.decode("utf-8", "replace").split("\0"):
        if not entry:
            continue
        meta, _, path = entry.partition("\t")
        parts = meta.split()
        # ls-files -s: mode sha stage\tpath；ls-tree: mode type sha\tpath
        if treeish == "--files":
            if len(parts) == 3 and parts[2] == "0":
                entries.append((path, parts[1]))
        elif len(parts) >= 3 and parts[1] == "blob":
            entries.append((path, parts[2]))
    return entries


def index_tree() -> str:
    """返回当前索引的树对象；不读取工作区，也不产生提交。"""
    return subprocess.run(
        ["git", "write-tree"], cwd=REPO, capture_output=True, text=True,
        check=True).stdout.strip()


def tree_files(treeish: str) -> list[str]:
    return [path for path, _ in tree_entries(treeish)]


def read_blobs(entries: list[tuple[str, str]]) -> dict[str, bytes]:
    """按 blob SHA 流式读内容；异常必须向调用方传播，由钩子 fail-closed。"""
    blobs: dict[str, bytes] = {}
    if not entries:
        return blobs
    proc = subprocess.Popen(
        ["git", "cat-file", "--batch"], cwd=REPO,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    assert proc.stdin is not None and proc.stdout is not None
    try:
        for path, sha in entries:
            proc.stdin.write(sha.encode() + b"\n")
            proc.stdin.flush()
            header = proc.stdout.readline().decode().split()
            if len(header) != 3 or header[1:] == ["missing"] or not header[2].isdigit():
                raise RuntimeError(f"无法读取 Git 对象：{path} ({sha})")
            size = int(header[2])
            data = proc.stdout.read(size)
            if len(data) != size or proc.stdout.read(1) != b"\n":
                raise RuntimeError(f"Git 对象读取不完整：{path} ({sha})")
            blobs[path] = data
        proc.stdin.close()
        proc.stdin = None
        if proc.wait() != 0:
            raise RuntimeError("git cat-file --batch 执行失败")
    finally:
        if proc.stdin is not None:
            proc.stdin.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    return blobs


def tree_blobs(treeish: str) -> dict[str, bytes]:
    return read_blobs(tree_entries(treeish))


def extension_violations(files: list[str]) -> list[str]:
    """扩展名白名单准入：白名单外格式一律违规（黑名单打地鼠打不完，
    仓库合法需要的格式是有限集合——见 ALLOWED_EXTENSIONS 注释）。"""
    bad = []
    for f in files:
        norm = f.replace("\\", "/")
        base = norm.rsplit("/", 1)[-1].lower()
        # .env 等隐藏配置的点不是扩展名分隔符；精确 basename 才放行。
        if base.startswith(".") and base.count(".") == 1:
            if base not in ALLOWED_BASENAMES:
                bad.append(f"格式（扩展名白名单外）: {f}")
        elif "." in base:
            ext = base.rsplit(".", 1)[-1]
            if ext not in ALLOWED_EXTENSIONS:
                bad.append(f"格式（扩展名白名单外）: {f}")
            elif ext == "fasta" and not any(
                    d in norm for d in FASTA_ALLOWED_DIRS):
                bad.append(f"路径（fasta 只许 tests/fixtures/）: {f}")
        elif base not in ALLOWED_BASENAMES:
            bad.append(f"格式（扩展名白名单外）: {f}")
    return bad


def path_violations(files: list[str]) -> list[str]:
    bad = []
    for f in files:
        norm = f.replace("\\", "/")
        if any(p.replace("\\", "/") in norm for p in BANNED_PATH_PARTS):
            bad.append(f"路径（真实数据目录）: {f}")
            continue
        low = norm.lower()
        if low.endswith(BANNED_SUFFIXES) and norm not in PUBLIC_BENCHMARK_SHA256:
            bad.append(f"路径（真实测序文件格式）: {f}")
    return bad


def content_violations(files, read_blob) -> list[str]:
    """read_blob(path) -> bytes | None：按数据源读文件内容。"""
    bad = []
    for f in sorted(set(files)):
        norm = f.replace("\\", "/")
        if norm == SELF:
            continue
        # 公共载体坐标仅豁免已知数字，不能豁免真实样本代号。
        skip_positions = any(d in norm for d in CONTENT_ALLOWLIST_DIRS)
        data = read_blob(f)
        if data is None:
            raise RuntimeError(f"无法读取跟踪文件：{f}")
        is_public = (norm in PUBLIC_BENCHMARK_SHA256
                     and hashlib.sha256(data).hexdigest()
                     == PUBLIC_BENCHMARK_SHA256[norm])
        if norm in PUBLIC_BENCHMARK_SHA256 and not is_public:
            bad.append(f"内容（公开基准被替换/哈希不符）: {f}")
            continue
        if is_public:
            continue
        # ABIF 文件头嗅探：真实测序原始文件改名（.bin/.dat/无扩展名）
        # 也拦下；公开三件只有精确路径且哈希一致才豁免。
        if data[:4] == ABIF_MAGIC:
            bad.append(f"内容（ABIF 测序文件头）: {f}")
            continue
        text = data.decode("utf-8", "replace")
        for s in BANNED_STRINGS:
            if s in text:
                bad.append(f"内容（真实标识 {s}）: {f}")
        for pat in BANNED_PATTERNS:
            if not skip_positions and pat.search(text):
                bad.append(f"内容（真实位点 {pat.pattern}）: {f}")
    return bad


def _read_working(p: Path):
    return p.read_bytes()


def main() -> int:
    ap = argparse.ArgumentParser(
        description="真实测序数据/衍生信息防回潮守卫（政策见 "
                    "docs/KNOWN_ISSUES.md 防回潮约束第 23 条）")
    ap.add_argument(
        "--tree", nargs="+", metavar="COMMIT",
        help="对每棵提交树做完整路径、格式、内容检查")
    ap.add_argument(
        "--index", action="store_true",
        help="检查 Git 索引快照（pre-commit；不读工作区）")
    args = ap.parse_args()
    if args.index and args.tree:
        ap.error("--index 与 --tree 互斥，请选择一种快照来源")

    trees = args.tree
    scope = "工作树"
    if args.index:
        trees = [index_tree()]
        scope = "Git 索引"
    if trees:
        bad = []
        for t in trees:
            entries = tree_entries(t)
            files = [path for path, _ in entries]
            bad += [f"[{t}] {x}" for x in extension_violations(files)]
            bad += [f"[{t}] {x}" for x in path_violations(files)]
            blobs = read_blobs(entries)
            bad += [f"[{t}] {x}" for x in content_violations(
                list(blobs), blobs.get)]
        if not args.index:
            scope = "提交树 x%d" % len(trees)
    else:
        files = working_tree_files()
        bad = (extension_violations(files) + path_violations(files)
               + content_violations(files, lambda f: _read_working(REPO / f)))

    if bad:
        print("真实测序数据/衍生信息防回潮守卫：发现违规，禁止入库：\n")
        for x in sorted(set(bad)):
            print(f"  - {x}")
        print("\n政策（2026-11-21）：真实测序数据含脱敏件及其衍生测试信息一律"
              "不入库；\n真实数据回归在本机 tests/data/real_ab1/（gitignored）跑。"
              "\n白名单外新格式确属合法时，在 scripts/check_real_data_absence.py"
              "\n的 ALLOWED_EXTENSIONS 登记并说明理由；不要绕过守卫。")
        return 1
    print(f"check_real_data_absence: OK（{scope}，无真实测序数据/衍生信息入库）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
