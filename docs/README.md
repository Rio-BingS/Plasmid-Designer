# 文档索引

项目总览、快速开始、API 一览与环境变量见根目录 [README.md](../README.md)；
面向 AI 助手 / 维护者的项目上下文与工作规范见 [AGENTS.md](../AGENTS.md)。

## 本目录

| 文档 | 内容 | 何时阅读 |
|------|------|----------|
| [HANDOVER.md](HANDOVER.md) | 交接文档：现状事实清单、版本主线、入口地图、已修问题留档（根因 + 验证）、部署缺口与下一步优先级 | **刚接手时第一份**；每次交接/换会话前更新 |
| [KNOWN_ISSUES.md](KNOWN_ISSUES.md) | 未解决挂账、部署备忘、防回潮约束、历次审计修复索引 | 改动安全/限流/存储/测序相关代码前；代码注释出现「KNOWN_ISSUES x.y」「终审 X-NN」时 |
| [CACHE.md](CACHE.md) | 缓存后端（Redis / 内存自动降级）、已接入缓存的业务、TTL 与管理端点 | 调整缓存或排查「结果没更新」时 |
| [MAP.md](MAP.md) | 质粒图谱契约 plasmid-map/1、`/api/map` 端点、自动注释元件库、限制与缓存 | 改动 `core/plasmid_map/`、图谱端点或元件库前 |
| [ALGORITHM_ROADMAP.md](ALGORITHM_ROADMAP.md) | 密码子优化与合成 oligo 算法：已实现清单 + 暂缓项（短期不做） | 改动 `core/codon_optimizer.py` / `core/primer_designer.py` 前 |
| [SANGER_ALGORITHM_REPORT.md](SANGER_ALGORITHM_REPORT.md) | Sanger 测序分析：分阶段流水线架构（S0–S7）、能力与不足、二期口径变化、环境变量开关表 | 改动 `core/sanger/` 前；想知道「哪个阶段管什么、某个开关做什么」时 |
| [SANGER_CALIBRATION.md](SANGER_CALIBRATION.md) | Sanger 判读校准：基准集指标、p_real ROC 形态、T11/T15 拟合结论与复验方式 | 调整 Sanger 评分/双峰参数或复核判定阈值前 |
| [UI_IMPROVEMENT_PLAN.md](UI_IMPROVEMENT_PLAN.md) | 前端 UI 改善计划：现有缺陷、视觉系统、响应式、交互层级、可访问性、科研可视化与验收标准 | 规划或实施前端视觉与交互改善前 |
| [NON_UI_BACKLOG.md](NON_UI_BACKLOG.md) | 非 UI 工程 Backlog：功能正确性、状态恢复、接口契约、安全、性能、前端架构与测试基础设施 | 处理 UI 审计中剥离出的功能与工程问题时 |

## 其他位置的文档

| 文档 | 内容 |
|------|------|
| [deploy/docker/README.md](../deploy/docker/README.md) | Docker Compose 部署、排障、域名 / HTTPS |
| [deploy/bare/README.md](../deploy/bare/README.md) | Ubuntu systemd 裸机部署 |
| [src/backend/app/README.md](../src/backend/app/README.md) | 后端应用层目录说明与启动方式 |
