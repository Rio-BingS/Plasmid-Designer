"""真实数据守卫黑盒回归：快照语义、全提交扫描、白名单与 fail-closed。

敏感样例仅在 tmp_path 隔离仓库生成，不进本仓库；不依赖任何本机数据。
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
GUARD = REPO / "scripts" / "check_real_data_absence.py"
PRE_COMMIT = REPO / "githooks" / "pre-commit"
PRE_PUSH = REPO / "githooks" / "pre-push"


def _resolve_sh() -> tuple[str, str]:
    sh = shutil.which("sh")
    if sh:
        return sh, ""
    git_exe = shutil.which("git")
    if git_exe:
        git_root = Path(git_exe).resolve().parents[1]
        for sub in ("usr/bin/sh.exe", "bin/sh.exe"):
            cand = git_root / sub
            if cand.exists():
                return str(cand), str(cand.parent)
    return "sh", ""


def run(cwd: Path, *args: str, env=None, stdin=None) -> subprocess.CompletedProcess:
    # Windows 的 text=True 会先把 \n 转为 \r\n，破坏 pre-push 的 SHA 字段；
    # 显式以 bytes 喂 Git 的 stdin 协议，跨平台保持真实行为。
    actual_args = list(args)
    actual_env = env
    if actual_args and actual_args[0] == "sh":
        sh_bin, sh_dir = _resolve_sh()
        actual_args[0] = sh_bin
        if sh_dir:
            actual_env = dict(os.environ if env is None else env)
            actual_env["PATH"] = sh_dir + os.pathsep + actual_env.get("PATH", "")
    data = stdin.encode("ascii") if stdin is not None else None
    r = subprocess.run(
        actual_args, cwd=cwd, input=data, capture_output=True, env=actual_env,
    )
    return subprocess.CompletedProcess(
        r.args, r.returncode, r.stdout.decode("utf-8", "replace"),
        r.stderr.decode("utf-8", "replace"))


def git(repo: Path, *args: str) -> str:
    r = run(repo, "git", *args)
    assert r.returncode == 0, (args, r.stdout, r.stderr)
    return r.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    p = tmp_path / "repo"
    p.mkdir()
    git(p, "init", "-q")
    git(p, "config", "user.name", "Test")
    git(p, "config", "user.email", "test@example.invalid")
    (p / "scripts").mkdir()
    shutil.copy(GUARD, p / "scripts" / GUARD.name)
    (p / "public.txt").write_text("public\n", encoding="utf-8")
    git(p, "add", "public.txt")
    git(p, "commit", "-qm", "base")
    return p


def commit_file(repo: Path, name: str, data) -> str:
    p = repo / name
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        p.write_bytes(data)
    else:
        p.write_text(data, encoding="utf-8")
    git(repo, "add", "--", name)
    git(repo, "commit", "-qm", f"add {name}")
    return git(repo, "rev-parse", "HEAD")


def guard(repo: Path, *args: str, env=None) -> subprocess.CompletedProcess:
    return run(repo, sys.executable, str(GUARD), *args, env=env)


def sensitive_sample() -> str:
    # 样例不出现在本测试源码中，避免触发自己的静态词表。
    return "S" + "00001"


def sensitive_position() -> int:
    return 4000 + 81


def test_index_scan_not_worktree(repo: Path):
    # 索引保留真实标识、工作区同名文件被删：commit 实际会纳入泄漏。
    (repo / "leak.txt").write_text("" + sensitive_sample() + "\n", encoding="utf-8")
    git(repo, "add", "leak.txt")
    (repo / "leak.txt").unlink()
    r = guard(repo, "--index")
    assert r.returncode == 1
    assert "leak.txt" in r.stdout


def test_index_ignores_unstaged_sensitive_worktree(repo: Path):
    # 工作区私有信息与本次公开提交无关；按索引检查不能误拦。
    (repo / "public.txt").write_text("public\n", encoding="utf-8")
    git(repo, "add", "public.txt")
    (repo / "public.txt").write_text("" + sensitive_sample() + "\n", encoding="utf-8")
    assert guard(repo, "--index").returncode == 0


def test_every_commit_content_is_scanned(repo: Path):
    base = git(repo, "rev-parse", "HEAD")
    leak = commit_file(repo, "private.txt", "" + sensitive_sample() + "\n")
    tip = commit_file(repo, "private.txt", "redacted\n")
    assert guard(repo, "--tree", leak).returncode == 1
    # tip 变干净不代表中间提交可放行。
    assert guard(repo, "--tree", tip, base, leak).returncode == 1


def test_abif_magic_and_public_allowlist(repo: Path):
    public = (REPO / "tests/data/sanger_bench/310.ab1").read_bytes()
    assert public.startswith(b"ABIF")
    for path in ("disguised.bin", "tests/data/sanger_bench/replacement.bin",
                 "tests/data/sanger_bench/310.ab1"):
        commit_file(repo, path, public)
        r = guard(repo, "--tree", "HEAD")
        assert r.returncode == 1, (path, r.stdout)


def test_public_map_allowlist_does_not_exempt_identifiers(repo: Path):
    commit_file(
        repo, "src/frontend/tests/fixtures/map/data.json",
        '{"position": %d, "public": true}\n' % sensitive_position(),
    )
    assert guard(repo, "--tree", "HEAD").returncode == 0
    commit_file(
        repo, "src/frontend/tests/fixtures/map/data.json",
        '{"sample": "%s"}\n' % sensitive_sample(),
    )
    assert guard(repo, "--tree", "HEAD").returncode == 1


def test_dotfiles_and_fasta_location(repo: Path):
    assert guard(repo, "--index").returncode == 0
    (repo / ".env").write_text("SECRET=x\n", encoding="utf-8")
    git(repo, "add", ".env")
    assert guard(repo, "--index").returncode == 1
    git(repo, "reset", "-q", "--", ".env")
    (repo / ".env").unlink()
    commit_file(repo, ".env.example", "PUBLIC_KEY=change-me\n")
    assert guard(repo, "--tree", "HEAD").returncode == 0
    commit_file(repo, "tests/fixtures/synthetic.fasta", ">synthetic\nACGT\n")
    assert guard(repo, "--tree", "HEAD").returncode == 0
    commit_file(repo, "docs/private.fasta", ">private\nACGT\n")
    assert guard(repo, "--tree", "HEAD").returncode == 1


def test_commit_hook_blocks_index_leak(repo: Path):
    (repo / "leak.txt").write_text("" + sensitive_sample() + "\n", encoding="utf-8")
    git(repo, "add", "leak.txt")
    (repo / "leak.txt").unlink()
    r = run(repo, "sh", str(PRE_COMMIT))
    assert r.returncode != 0, (r.stdout, r.stderr)
    # 并直接提交验证：该快照不会进入历史。
    git(repo, "config", "core.hooksPath", str(REPO / "githooks"))
    git(repo, "config", "realdata.python", sys.executable)
    r = run(repo, "git", "commit", "-m", "must not pass")
    assert r.returncode != 0, (r.stdout, r.stderr)


def test_pre_push_blocks_intermediate_content(repo: Path):
    # 只验 pre-push：pre-commit 会拒绝泄漏中间提交，使无法构造待测历史。
    git(repo, "config", "core.hooksPath", str(REPO / "githooks"))
    git(repo, "config", "realdata.python", sys.executable)
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "config", "core.hooksPath", "")
    commit_file(repo, "private.txt", "" + sensitive_sample() + "\n")
    commit_file(repo, "private.txt", "redacted\n")
    r = run(
        repo, "sh", str(PRE_PUSH),
        stdin=f"refs/heads/topic HEAD refs/heads/topic {base}\n",
    )
    assert r.returncode != 0, (r.stdout, r.stderr)


def test_pre_push_allows_clean_commits(repo: Path):
    git(repo, "config", "core.hooksPath", str(REPO / "githooks"))
    git(repo, "config", "realdata.python", sys.executable)
    base = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "notes.md", "public\n")
    r = run(
        repo, "sh", str(PRE_PUSH),
        stdin=f"refs/heads/topic HEAD refs/heads/topic {base}\n",
    )
    assert r.returncode == 0, (r.stdout, r.stderr)


def test_pre_push_scans_more_than_one_hundred_commits(repo: Path):
    # 用快速提交构造 102 个新提交，第一棵含泄漏；不得因截断而放行。
    base = git(repo, "rev-parse", "HEAD")
    for i in range(101):
        (repo / "public.txt").write_text(f"public {i}\n", encoding="utf-8")
        git(repo, "add", "public.txt")
        git(repo, "commit", "-qm", f"public {i}")
    (repo / "private.txt").write_text(sensitive_sample() + "\n", encoding="utf-8")
    git(repo, "add", "private.txt")
    git(repo, "commit", "-qm", "old leak")
    (repo / "private.txt").write_text("redacted\n", encoding="utf-8")
    git(repo, "add", "private.txt")
    git(repo, "commit", "-qm", "final redacted")
    r = run(
        repo, "sh", str(PRE_PUSH),
        stdin=f"refs/heads/topic HEAD refs/heads/topic {base}\n",
    )
    assert r.returncode != 0, (r.stdout, r.stderr)
    assert "old leak" not in r.stdout  # 检查 SHA 树，不依赖提交消息


def test_github_new_branch_range_includes_intermediate_commit(repo: Path):
    # 与 guard.yml 相同的新分支提交集合计算，避免只检查 tip。
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/remotes/origin/main", base)
    git(repo, "config", "core.hooksPath", "")
    leak = commit_file(repo, "private.txt", sensitive_sample() + "\n")
    tip = commit_file(repo, "private.txt", "redacted\n")
    r = run(repo, "git", "rev-list", tip, "--not", "--remotes")
    commits = r.stdout.splitlines()
    assert base not in commits and leak in commits and tip in commits
    assert guard(repo, "--tree", *commits).returncode == 1


def test_setup_hooks_configures_interpreter_and_index(repo: Path):
    (repo / "scripts" / "setup_hooks.py").write_bytes(
        (REPO / "scripts/setup_hooks.py").read_bytes())
    (repo / "githooks").mkdir()
    for name in ("pre-commit", "pre-push"):
        (repo / "githooks" / name).write_bytes((REPO / "githooks" / name).read_bytes())
    r = run(repo, sys.executable, "scripts/setup_hooks.py")
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert git(repo, "config", "--get", "core.hooksPath") == "githooks"
    assert git(repo, "config", "--get", "realdata.python") == sys.executable


def test_pre_push_fails_closed_without_python(repo: Path):
    # 与 setup_hooks.py 一致，将真实解释器固定到本仓库配置；坏路径必须拒绝。
    git(repo, "config", "realdata.python", str(repo / "missing-python"))
    base = git(repo, "rev-parse", "HEAD")
    commit_file(repo, "notes.md", "public\n")
    r = run(
        repo, "sh", str(PRE_PUSH),
        stdin=f"refs/heads/topic HEAD refs/heads/topic {base}\n",
    )
    assert r.returncode != 0, (r.stdout, r.stderr)
