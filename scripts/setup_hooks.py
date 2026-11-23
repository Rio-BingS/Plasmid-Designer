#!/usr/bin/env python3
"""启用本仓库的 git 钩子（真实数据防推送守卫，githooks/pre-push）。

会保存当前 Python 的绝对路径到本克隆的 realdata.python，避免 Windows/
Linux 的 PATH 或虚拟环境差异导致钩子找不到解释器；换机/重建 venv 后重新
运行本脚本即可。

新克隆 / 新机器初始化步骤之一（AGENTS.md「新克隆/换机器初始化」）：

    python scripts/setup_hooks.py

实现：仓库级设置 ``git config core.hooksPath githooks``（只影响本克隆，
不动全局配置）。幂等，重复运行无害。pre-commit 检查 Git 索引快照，
pre-push 检查全部待推送新提交；工具缺失或扫描失败同样拒绝。
政策与白名单见 docs/KNOWN_ISSUES.md 约束第 23 条。

事后兜底（不依赖本机是否启用钩子）：.github/workflows/guard.yml 在
远端对所有分支/tag 推送再跑一遍同一守卫。
"""

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HOOKS = tuple(REPO / "githooks" / name for name in ("pre-commit", "pre-push"))


def main() -> int:
    for hook in HOOKS:
        if not hook.is_file():
            print(f"✗ 未找到 {hook.relative_to(REPO)}——仓库不完整？", file=sys.stderr)
            return 1
    subprocess.run(
        ["git", "config", "core.hooksPath", "githooks"],
        cwd=REPO, check=True)
    subprocess.run(
        ["git", "config", "realdata.python", sys.executable],
        cwd=REPO, check=True)
    # 自检索引而非工作区：与 pre-commit 实际拦截对象一致。
    r = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "check_real_data_absence.py"),
         "--index"], cwd=REPO)
    if r.returncode != 0:
        print("✗ 守卫自检未通过，钩子启用但索引已有违规。", file=sys.stderr)
        return r.returncode
    print("已启用 pre-commit + pre-push（真实数据防入库守卫）。")
    print(f"解释器：{sys.executable}；重建虚拟环境后请重新运行本脚本。")
    print("政策见 docs/KNOWN_ISSUES.md 约束第 23 条。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
