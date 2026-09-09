# GDPval 测评静态站迁移

Status: 设计稿已出（本地 `scratchpad/eval-site-design/`，gitignored），待用户确认托管方案与保密立场后实施。

## 目标

把本仓库的测评改造为公开自助测评静态站：用户点开一道题 → 下载参考附件放进本地目录 → 复制 prompt 粘贴到自己的 AI 办公产品（WorkBuddy / 豆包工作 / 千问办公）→ 拿产出与专家金标人工对比，或按 rubric 交给 AI 自评。站点挂在 botlearn.ai/eval/ 下，设计与 botlearn 主站统一。

## 数据来源（全部已在本机可得）

- 题面 prompt、rubric_pretty、职业/行业：`data/gdpval.parquet`（OpenAI 公开 220 题全集）。
- 选题清单与题序：`data/task_ids.txt`。
- 参考附件本地缓存 `data/references/`（8.9M）、专家金标本地缓存 `data/gold/`（27M），合计约 36M，随站自托管（HuggingFace 直链对国内用户不可靠）。

## 实施步骤

1. **生成器** `build_site.py`（本仓库根目录，平铺脚本风格）：读 parquet + task_ids.txt + 本地缓存，产出 `site/`（加入 gitignore）：
   - `index.html`：玩法四步说明 + 20 张任务卡（按交付格式分组）。
   - `task-NN.html` × 20：附件清单与打包 zip、prompt 复制、默认遮挡的验收区（金标下载 + rubric 展示复制）。
   - 每题一个 `refs-NN.zip`、金标原文件、静态资源。
   - HTML/CSS 模板以 `scratchpad/eval-site-design/` 设计稿为准，固化为生成器内嵌模板（模板随代码入库，设计稿本身不入库）。
2. **测试**：生成器含条件分支（分组、多文件、零附件题、遮挡区），test-first ≤ 8 例，合成数据不依赖真实 parquet。
3. **托管**：`site/` 产物整体拷入 botlearn 仓库 `public/eval/`，Vercel 直接静态服务，得到 `botlearn.ai/eval/` 入口，零反代配置（botlearn `public/` 现有 163M，+36M 成比例）。备选：本仓库 gh-pages 托管 + botlearn `next.config.mjs` rewrites 反代。
4. **入口**：botlearn 站内导航或相关页面加一个指向 `/eval/` 的链接（botlearn 侧一行改动）。
5. **文档**：实施完成后更新本仓库 PROJECT.md（新增站点生成职责）、DEVFLOW.md（构建与同步命令）、AGENTS.md 铁律 2（保密立场变更后改写为当前事实）。

## 待用户确认

- 保密立场：公开站按定义公开「选了哪 20 题」，与 AGENTS.md 铁律 2 冲突；确认解除或换一批题。
- 托管方案 A（botlearn public/eval/ 直出，推荐）vs B（gh-pages + rewrite 反代）。
- 设计稿待裁决取舍（见 `scratchpad/eval-site-design/design-notes.md`）：红按钮对比度、分组维度、附件折叠、行业标签语言、hero 字体、验收区按钮语义。
