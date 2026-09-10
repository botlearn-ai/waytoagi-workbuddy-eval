# AGENTS.md

GDPval 办公产品测评：独立题包、人工记录、两种判分口径与排行榜，外加面向公众的自助测评静态站。Python 脚本平铺在仓库根目录。

## 文档地图

| 文档 | 内容 |
|---|---|
| [PROJECT.md](PROJECT.md) | 目的、两种判分口径、功能状态、数据模型、模块 |
| [PATTERNS.md](PATTERNS.md) | 设计约定 |
| [TECHSTACK.md](TECHSTACK.md) | 依赖、目录、环境变量 |
| [DEVFLOW.md](DEVFLOW.md) | 备题、会话隔离、人工记录、判分报告、静态站构建与开发命令 |

当前待办在 [BACKLOG.md](BACKLOG.md)。

## 本 repo 铁律

1. **规模纪律**:沿用平铺脚本，备题与汇总使用 evaluate.py，判分复用 grade.py，静态站生成用 build_site.py。两种判分口径为专家交付物两两对比与 rubric 逐条加权。新增机制先核对用户授权范围。
2. **全部公开**:题面、素材、专家交付物、rubric 与选中的 20 题都是公开信息——题库由 OpenAI 开源，自助测评站（eval.botlearn.com.cn/gdpval/，挂在 coeval 平台下）全文呈现选中题目的题面、附件、金标与评分标准。报告与文档可直接引用题序号与 criterion 原文。选题清单 `data/task_ids.txt` 与下载缓存留在 gitignored 的 `data/`，只因体积与本地性，不涉保密。
3. **判分改动必测**:`grade.py` 与 `evaluate.py` 的判分逻辑改动先写测试。测试用合成数据,不依赖真实 parquet。
4. Python 环境用 uv(见 DEVFLOW.md)。
