"""生成公开自助测评静态站:读题库与本地缓存,产出 site/(首页、题目页、附件 zip、金标文件)。

用法: uv run python build_site.py [--out site]
页面模板固化自 scratchpad/eval-site-design-coeval 设计稿(coeval「浅灰柔光 Bento」体系,
token 逐条内联自 coeval apps/coeval-web/app/globals.css 的 @theme,单一浅色画布)。
字体自托管:fonts/ 下的 Inter 可变字体与 Poppins Light,构建时拷入 site/assets/fonts/。
"""

from __future__ import annotations

import argparse
import html
import json
import shutil
import zipfile
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from string import Template
from urllib.parse import quote

FONTS_DIR = Path(__file__).resolve().parent / "fonts"
TRANSLATIONS_DIR = Path(__file__).resolve().parent / "translations"
MATERIALS_DIR = TRANSLATIONS_DIR / "materials"

SECTOR_ZH = {
    "Finance and Insurance": "金融保险",
    "Government": "政府",
    "Health Care and Social Assistance": "医疗健康",
    "Information": "信息传媒",
    "Manufacturing": "制造",
    "Professional, Scientific, and Technical Services": "专业服务",
    "Real Estate and Rental and Leasing": "房地产",
    "Retail Trade": "零售",
    "Wholesale Trade": "批发",
}

# (分组键, 组标签, 组名):首页按交付格式分组,多格式题归入垫底的「混合」组
FMT_GROUPS = [
    ("xlsx", "XLSX", "表格"),
    ("docx", "DOCX", "文档"),
    ("pptx", "PPTX", "演示"),
    ("pdf", "PDF", "报告"),
    ("mixed", "混合", "多种格式"),
]


@dataclass(frozen=True)
class Entry:
    ordinal: int
    occupation: str
    sector: str
    prompt: str
    rubric_items: tuple[tuple[int, str], ...]  # (score, criterion)
    formats: tuple[str, ...]  # 交付格式扩展名,小写
    ref_names: tuple[str, ...]  # 附件文件名(已扁平化)
    ref_paths: tuple[Path, ...]  # 附件本地缓存路径,与 ref_names 一一对应
    gold_names: tuple[str, ...]  # 专家交付物文件名
    gold_paths: tuple[Path, ...]
    prompt_en: str = ""  # 已翻译时存英文原题;为空表示 prompt 即英文原文


def esc(text: str) -> str:
    return html.escape(str(text), quote=True)


def sector_label(sector: str) -> str:
    return SECTOR_ZH.get(sector, sector)


def flatten_refs(names: tuple[str, ...]) -> tuple[str, ...]:
    flat = tuple(PurePosixPath(n).name for n in names)
    if len(flat) != len(set(flat)):
        raise ValueError("附件扁平化后存在同名文件,请先核对材料")
    return flat


def formats_of(file_names: tuple[str, ...]) -> tuple[str, ...]:
    exts = sorted({PurePosixPath(n).suffix.lstrip(".").lower() for n in file_names})
    return tuple(e for e in exts if e)


def fmt_group_key(entry: Entry) -> str:
    return entry.formats[0] if len(entry.formats) == 1 else "mixed"


def ext_summary(names: tuple[str, ...]) -> str:
    counts = Counter(PurePosixPath(n).suffix.lstrip(".").lower() or "其他" for n in names)
    parts = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return "，".join(f"{n} 个 {ext}" for ext, n in parts)


def load_translation(ordinal: int, rubric_count: int,
                     tr_dir: Path = TRANSLATIONS_DIR) -> dict:
    """读取一题的中文译文并校验;站点面向中文参与者,缺译文即构建失败。"""
    path = tr_dir / f"task-{ordinal:02d}.json"
    if not path.exists():
        raise FileNotFoundError(f"缺少译文 {path}:换题后先补 translations/ 再构建")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("ordinal") != ordinal:
        raise ValueError(f"{path.name} 的 ordinal={data.get('ordinal')} 与题序号 {ordinal} 不符")
    rubric_zh = data.get("rubric_zh") or []
    if len(rubric_zh) != rubric_count:
        raise ValueError(f"{path.name} 译文标准 {len(rubric_zh)} 条,原文 {rubric_count} 条")
    for key in ("occupation_zh", "prompt_zh"):
        if not str(data.get(key, "")).strip():
            raise ValueError(f"{path.name} 缺 {key}")
    return data


def zh_material_path(kind: str, ordinal: int, name: str,
                     materials_dir: Path = MATERIALS_DIR) -> Path:
    """中文版附件/金标的落点;站点只发中文材料,缺翻译即构建失败。"""
    path = materials_dir / f"task-{ordinal:02d}" / kind / name
    if not path.exists():
        raise FileNotFoundError(
            f"缺少中文材料 task-{ordinal:02d}/{kind}/{name}:先补 translations/materials/ 再构建")
    return path


def apply_translation(e: Entry, tr: dict) -> Entry:
    """题面与标准换成中文,权重保持原文,英文原题存入 prompt_en。"""
    rubric = tuple((score, zh) for (score, _), zh
                   in zip(e.rubric_items, tr["rubric_zh"], strict=True))
    return replace(e, occupation=tr["occupation_zh"], prompt=tr["prompt_zh"],
                   prompt_en=e.prompt, rubric_items=rubric)


def rubric_lines(items: tuple[tuple[int, str], ...]) -> list[str]:
    return [f"{i:02d} · weight {score}\n{criterion}" for i, (score, criterion) in
            enumerate(items, start=1)]


# ============================================================
# 模板:coeval「浅灰柔光 Bento」,固化自 scratchpad/eval-site-design-coeval 设计稿。
# token 值与 coeval globals.css @theme 一一对应;coeval 改 token 时按名对照改 BASE_CSS。
# ============================================================

BASE_CSS = """
@font-face{
  font-family:"Inter";
  src:url("assets/fonts/inter-var.woff2") format("woff2");
  font-weight:100 900;font-style:normal;font-display:swap;
}
@font-face{
  font-family:"Poppins";
  src:url("assets/fonts/poppins-300.woff2") format("woff2");
  font-weight:300;font-style:normal;font-display:swap;
}
:root{
  --canvas:#e7e8eb;
  --surface:rgba(255,255,255,0.72);
  --surface-solid:#ffffff;
  --line:rgba(255,255,255,0.6);
  --hairline:rgba(0,0,0,0.06);
  --ink:#111114;
  --ink-soft:#3b3e46;
  --muted:#5d6270;
  --faint:#bfbfbf;
  --brand-50:#e9f8ef;
  --brand-500:#03af54;
  --brand-700:#0a7d4e;
  --r-chip:16px;
  --r-card:28px;
  --r-card-lg:32px;
  --r-pill:1000px;
  --font-sans:"Inter",ui-sans-serif,system-ui,-apple-system,"Segoe UI",
    "PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC",sans-serif;
  --font-num:"Poppins",var(--font-sans);
  --font-mono:ui-monospace,"SF Mono","Cascadia Code","Menlo","Monaco",
    "PingFang SC","Microsoft YaHei",monospace;
}
*{box-sizing:border-box}
[hidden]{display:none !important}
html{-webkit-text-size-adjust:100%;scroll-behavior:smooth}
body{
  margin:0;
  min-height:100svh;
  background:var(--canvas);
  color:var(--ink);
  font-family:var(--font-sans);
  font-size:15px;
  line-height:1.6;
  -webkit-font-smoothing:antialiased;
}
a{color:inherit;text-decoration:none}
h1,h2,h3{font-weight:800;letter-spacing:-0.02em;margin:0}
p,ul,ol{margin:0}
:focus-visible{outline:2px solid var(--brand-500);outline-offset:2px}
.cjk-balance{word-break:keep-all;overflow-wrap:break-word;line-break:strict}
.container{width:100%;max-width:1040px;margin-inline:auto;padding-inline:20px}
@media (min-width:1024px){.container{padding-inline:32px}}
.t-sec{font-size:17px;line-height:1.4}
.t-body{font-size:15px;line-height:1.65;color:var(--ink-soft)}
.t-meta{font-size:13px;line-height:1.5;color:var(--muted)}
.num{font-family:var(--font-num);font-weight:300;font-feature-settings:"tnum" 1}
.mono{font-family:var(--font-mono)}
.btn{
  display:inline-flex;align-items:center;justify-content:center;gap:6px;
  border-radius:var(--r-pill);padding:12px 20px;
  font-family:inherit;font-size:15px;font-weight:600;line-height:1;
  min-height:44px;cursor:pointer;user-select:none;
  transition:background .18s ease,border-color .18s ease,transform .12s ease;
}
.btn:active{transform:scale(.97)}
.btn-dark{background:var(--ink);color:#fff;border:1px solid var(--ink)}
.btn-dark:hover{background:#000}
.topbar{
  position:sticky;top:0;z-index:40;
  background:rgba(255,255,255,.65);
  backdrop-filter:blur(20px);-webkit-backdrop-filter:blur(20px);
  border-bottom:1px solid var(--hairline);
}
.topbar .container{display:flex;align-items:center;justify-content:space-between;gap:16px;height:64px}
.logo{display:flex;align-items:center;gap:10px}
.logo-mark{
  display:flex;align-items:center;justify-content:center;
  width:36px;height:36px;border-radius:12px;background:var(--ink);color:#fff;flex:none;
}
.logo-word{font-size:17px;font-weight:800;letter-spacing:-0.02em;white-space:nowrap}
.navpills{
  display:flex;align-items:center;gap:4px;
  padding:4px;border-radius:var(--r-pill);
  border:1px solid var(--hairline);background:rgba(255,255,255,.55);
}
.navpills a{
  padding:6px 16px;border-radius:var(--r-pill);
  font-size:13px;font-weight:500;color:var(--muted);white-space:nowrap;
  transition:color .18s ease;
}
.navpills a:hover{color:var(--ink)}
.navpills a[aria-current="page"]{background:var(--ink);color:#fff}
.eyebrow{font-size:13px;font-weight:600;letter-spacing:.12em;text-transform:uppercase;color:var(--muted)}
.sitefoot{border-top:1px solid var(--hairline)}
.sitefoot .container{padding-top:24px;padding-bottom:48px}
@media (max-width:600px){
  .navpills a{padding:6px 10px}
}
"""

INDEX_CSS = BASE_CSS + """
.t-hero{font-size:38px;line-height:1.15;letter-spacing:-0.03em}
.card{
  background:var(--surface);
  backdrop-filter:blur(8px);
  -webkit-backdrop-filter:blur(8px);
  border:1px solid var(--line);
  border-radius:var(--r-card);
  box-shadow:none;
}
.card-hover{transition:border-color .18s ease,background .18s ease}
.card-hover:hover{border-color:rgba(255,255,255,.95);background:rgba(255,255,255,.86)}
.btn-onlight{background:#fff;color:var(--ink);border:1px solid #fff}
.btn-onlight:hover{background:#f2f2f4}
.badge{
  display:inline-flex;align-items:center;gap:6px;
  padding:4px 12px;border-radius:var(--r-pill);
  font-size:13px;font-weight:600;
}
.badge-pill{background:var(--surface-solid);color:var(--ink)}
#s-intro{padding:56px 0 0}
.lede{max-width:600px;margin-top:14px}
.howto{
  margin-top:40px;
  background:var(--ink);
  border-radius:var(--r-card-lg);
  padding:40px;
  color:#fff;
}
.howto-eyebrow{
  font-size:13px;font-weight:600;letter-spacing:.12em;
  text-transform:uppercase;color:rgba(255,255,255,.55);
}
.steps{
  list-style:none;padding:0;margin:24px 0 0;
  display:grid;grid-template-columns:repeat(4,1fr);gap:28px;
}
.step-n{display:block;font-size:30px;line-height:1;color:rgba(255,255,255,.45)}
.step-t{font-size:15px;font-weight:800;margin-top:12px;letter-spacing:-0.01em}
.step-d{font-size:13px;line-height:1.6;color:rgba(255,255,255,.7);margin-top:6px}
.howto-foot{margin-top:32px;padding-top:24px;border-top:1px solid rgba(255,255,255,.15)}
#s-tasks{padding:72px 0 0}
.sec-head{margin-bottom:28px}
.sec-head .t-sec{margin-top:6px}
.sec-head .t-meta{margin-top:6px}
#taskGrid{display:flex;flex-direction:column;gap:44px}
.fmt-head{
  display:flex;align-items:center;gap:12px;
  padding-bottom:12px;border-bottom:1px solid var(--hairline);margin-bottom:16px;
}
.fmt-head .badge-pill .mono{font-weight:600;letter-spacing:.04em}
.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}
.task{
  display:flex;flex-direction:column;
  padding:20px;min-height:156px;
}
.task .ord{font-size:22px;line-height:1;color:var(--muted)}
.task .occ{font-size:15px;font-weight:600;line-height:1.45;margin-top:10px;color:var(--ink)}
.task .meta{margin-top:auto;padding-top:14px}
.sitefoot{margin-top:72px}
@media (max-width:900px){
  .steps{grid-template-columns:repeat(2,1fr);gap:24px}
  .cards{grid-template-columns:repeat(2,1fr)}
}
@media (max-width:600px){
  #s-intro{padding-top:36px}
  .t-hero{font-size:28px}
  .howto{padding:24px;border-radius:var(--r-card)}
  .steps{grid-template-columns:1fr;gap:20px}
  .cards{grid-template-columns:1fr}
  .task{min-height:0}
  #s-tasks{padding-top:48px}
}
"""

TASK_CSS = BASE_CSS + """
.t-task{font-size:26px;line-height:1.25;letter-spacing:-0.02em}
.card{
  background:var(--surface);
  backdrop-filter:blur(8px);
  -webkit-backdrop-filter:blur(8px);
  border:1px solid var(--line);
  border-radius:var(--r-card);
  box-shadow:none;
  padding:32px;
}
.inset{background:var(--canvas);border-radius:var(--r-chip)}
.btn-primary{background:rgba(255,255,255,.7);color:var(--ink);border:1px solid rgba(0,0,0,.15)}
.btn-primary:hover{background:#fff}
.btn.is-done{background:var(--brand-700);border-color:var(--brand-700);color:#fff}
.btn-quiet{
  background:transparent;border:1px solid transparent;color:var(--muted);
  font-size:13px;font-weight:500;padding:8px 0;min-height:36px;
}
.btn-quiet:hover{color:var(--ink)}
.pagehead{padding:32px 0 20px}
.crumb{display:inline-block;font-size:13px;color:var(--muted);margin-bottom:14px}
.crumb:hover{color:var(--ink)}
.t-task .ord{color:var(--muted);margin-right:10px}
.head-meta{margin-top:10px}
.stepbar{
  position:sticky;top:64px;z-index:30;
  background:rgba(255,255,255,.72);
  backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);
  border-top:1px solid var(--hairline);
  border-bottom:1px solid var(--hairline);
}
.stepbar ol{list-style:none;display:flex;gap:28px;padding:12px 0;margin:0;overflow-x:auto}
.stepbar li{
  display:flex;align-items:center;gap:8px;white-space:nowrap;
  font-size:13px;color:var(--muted);
}
.stepbar .dot{
  display:inline-flex;align-items:center;justify-content:center;
  width:20px;height:20px;border-radius:50%;flex:none;
  border:1px solid rgba(0,0,0,.15);font-size:13px;line-height:1;color:var(--muted);
}
.stepbar li.done .dot{background:var(--brand-700);border-color:var(--brand-700);color:#fff}
.stepbar li.now{color:var(--ink);font-weight:600}
.stepbar li.now .dot{background:var(--ink);border-color:var(--ink);color:#fff}
.pagenav{
  display:flex;align-items:center;justify-content:space-between;gap:20px;
  border-top:1px solid var(--hairline);padding-top:24px;margin-top:56px;
}
.pagenav .next{font-size:15px;font-weight:600}
.pagenav .next .ord{color:var(--muted);margin:0 4px}
.pagenav .next:hover{color:var(--ink)}
.sitefoot{margin-top:56px}
.screen{padding-top:40px}
.sec-head .t-sec{margin-top:6px}
.sec-note{margin-top:8px;max-width:640px}
.action{margin-top:56px;display:flex;flex-direction:column;align-items:flex-start;gap:20px}
.action-row{display:flex;align-items:center;gap:16px;flex-wrap:wrap}
.filelist{
  list-style:none;margin:0;padding:20px;
  display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px 20px;
  font-family:var(--font-mono);font-size:13px;line-height:1.6;color:var(--ink-soft);
}
.filelist li{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.promptbox{margin-top:20px;overflow:hidden}
.pb-head{
  display:flex;align-items:center;justify-content:space-between;gap:16px;
  padding:14px 20px;border-bottom:1px solid var(--hairline);
}
.pb-wrap{position:relative}
.pb-body{
  margin:0;padding:20px;
  font-family:var(--font-mono);font-size:13px;line-height:1.85;color:var(--ink-soft);
  white-space:pre-wrap;word-break:break-word;
  max-height:300px;overflow:hidden;
}
.pb-wrap.open .pb-body{max-height:none}
.pb-wrap::after{
  content:"";position:absolute;left:0;right:0;bottom:0;height:96px;pointer-events:none;
  background:linear-gradient(to bottom,rgba(231,232,235,0),var(--canvas));
}
.pb-wrap.open::after{display:none}
.pb-more{width:100%;border-top:1px solid var(--hairline);border-radius:0}
.prompt-en{margin-top:12px;overflow:hidden}
.prompt-en summary{cursor:pointer;padding:14px 20px;font-size:13px;color:var(--ink-soft)}
.prompt-en .pb-body{max-height:none;border-top:1px solid var(--hairline)}
.spoiler{
  margin-top:20px;padding:32px;
  border:1px dashed rgba(0,0,0,.16);
  display:flex;flex-direction:column;align-items:flex-start;gap:16px;
}
.review-body{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin-top:20px}
.review-card{padding:24px;display:flex;flex-direction:column;gap:14px}
.review-card h3{font-size:15px}
.filechip{
  font-family:var(--font-mono);font-size:13px;color:var(--ink-soft);
  background:var(--surface-solid);border-radius:var(--r-pill);
  padding:8px 16px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
}
.rubric-sample{
  margin:0;padding:16px;
  background:var(--surface-solid);border-radius:12px;
  font-family:var(--font-mono);font-size:13px;line-height:1.7;color:var(--ink-soft);
  white-space:pre-wrap;
}
.review-card .btn{margin-top:auto;width:100%}
@media (max-width:860px){
  .filelist{grid-template-columns:1fr}
  .review-body{grid-template-columns:1fr}
}
@media (max-width:600px){
  .t-task{font-size:22px}
  .card{padding:22px;border-radius:var(--r-card)}
  .spoiler{padding:22px}
  .action{margin-top:36px}
  .stepbar ol{gap:18px}
  .pagenav{flex-direction:column;align-items:flex-start;gap:12px}
}
"""

# 顶栏:Logo 与导航胶囊照抄 coeval SiteNav;站点挂在同域 /gdpval/ 下,
# 「测评」指向本站首页,其余两项接 coeval 真路径。
TOPBAR_TEMPLATE = Template("""<header class="topbar">
  <div class="container">
    <a class="logo" href="/" aria-label="回到 Eval 首页">
      <span class="logo-mark" aria-hidden="true">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
             stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M12 8V4H8"/><rect width="16" height="12" x="4" y="8" rx="2"/>
          <path d="M2 14h2"/><path d="M20 14h2"/><path d="M15 13v2"/><path d="M9 13v2"/>
        </svg>
      </span>
      <span class="logo-word">Eval</span>
    </a>
    <nav class="navpills" aria-label="主导航">
      <a href="${home_href}" aria-current="page">测评</a>
      <a href="/reports">我的报告</a>
      <a href="/connect">接入 Agent</a>
    </nav>
  </div>
</header>""")

FOOTER_HTML = (
    '<footer class="sitefoot">\n  <div class="container">\n'
    '    <p class="t-meta">题面、参考附件、专家交付物与评分标准均来自 OpenAI 公开的'
    ' GDPval 数据集。本站是 Eval 的公开测评工作台。</p>\n  </div>\n</footer>'
)

CHECK_SVG = (
    '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M20 6 9 17l-5-5"/></svg>'
)

INDEX_TEMPLATE = Template("""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>GDPval 办公实战测评 · Eval</title>
<style>${css}</style>
</head>
<body>

${topbar}

<main>

  <section id="s-intro">
    <div class="container">
      <h1 class="t-hero cjk-balance">GDPval 办公实战测评</h1>
      <p class="t-body lede">${count} 道来自 ${occ_count} 个真实职业的办公任务，出自 OpenAI 公开的 GDPval 题库。题面、评分标准、参考附件与专家金标都已译成中文（文件名与关键标识保留英文原文，便于对照定位），交付的是能直接打开的办公文件：表格、文档、演示。</p>

      <div class="howto">
        <p class="howto-eyebrow">怎么玩</p>
        <ol class="steps">
          <li>
            <span class="step-n num">01</span>
            <h2 class="step-t">挑一道题</h2>
            <p class="step-d">按交付格式分组，点开卡片进题目页。</p>
          </li>
          <li>
            <span class="step-n num">02</span>
            <h2 class="step-t">下载参考附件</h2>
            <p class="step-d">打包 zip，解压到本地一个新建的空目录。</p>
          </li>
          <li>
            <span class="step-n num">03</span>
            <h2 class="step-t">复制题面去跑</h2>
            <p class="step-d">粘进你要测的 AI 办公产品，让它产出文件。</p>
          </li>
          <li>
            <span class="step-n num">04</span>
            <h2 class="step-t">验收结果</h2>
            <p class="step-d">和专家金标人工对比，或让 AI 按标准逐条打分。</p>
          </li>
        </ol>
        <div class="howto-foot">
          <a class="btn btn-onlight" href="#s-tasks">挑一道题 ↓</a>
        </div>
      </div>
    </div>
  </section>

  <section id="s-tasks">
    <div class="container">
      <div class="sec-head">
        <p class="eyebrow">第 1 步</p>
        <h2 class="t-sec">挑一道题</h2>
        <p class="t-meta">${count} 道题按交付格式分组。</p>
      </div>

      <div id="taskGrid">
${groups}
      </div>
    </div>
  </section>

</main>

${footer}

</body>
</html>
""")

TASK_TEMPLATE = Template("""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${ord2} ${occupation} · GDPval 办公实战测评 · Eval</title>
<style>${css}</style>
</head>
<body>

${topbar}

<div class="pagehead">
  <div class="container">
    <a class="crumb" href="index.html">← ${count} 道题</a>
    <h1 class="t-task"><span class="ord num">${ord2}</span>${occupation}</h1>
    <p class="t-meta head-meta">${head_meta}</p>
  </div>
</div>

<nav class="stepbar" id="stepbar" aria-label="流程位置">
  <div class="container">
    <ol>
      <li class="done"><span class="dot" aria-hidden="true">${check_svg}</span>挑一道题</li>
      <li class="now" data-step="s-attach"><span class="dot num">2</span>下载参考附件</li>
      <li data-step="s-prompt"><span class="dot num">3</span>复制题面去跑</li>
      <li data-step="s-review"><span class="dot num">4</span>验收结果</li>
    </ol>
  </div>
</nav>

<main>

  <section class="screen" id="s-attach">
    <div class="container">
      <div class="card">
        <div class="sec-head">
          <p class="eyebrow">第 2 步</p>
          <h2 class="t-sec">参考附件</h2>
          <p class="t-body sec-note">${attach_note}</p>
        </div>
${attach_action}
      </div>
    </div>
  </section>

  <section class="screen" id="s-prompt">
    <div class="container">
      <div class="card">
        <div class="sec-head">
          <p class="eyebrow">第 3 步</p>
          <h2 class="t-sec">题面 prompt</h2>
          <p class="t-body sec-note">${prompt_note}</p>
        </div>

        <div class="promptbox inset" id="promptBox">
          <div class="pb-head">
            <p class="t-meta">${prompt_meta}</p>
            <button class="btn btn-dark" id="copyPrompt" type="button">复制题面</button>
          </div>
          <div class="pb-wrap" id="pbWrap">
<pre class="pb-body" id="pbBody">${prompt_html}</pre>
          </div>
          <button class="btn btn-quiet pb-more" id="pbMore" type="button">展开全文</button>
        </div>
${prompt_en_block}
      </div>
    </div>
  </section>

  <section class="screen" id="s-review">
    <div class="container">
      <div class="card">
        <div class="sec-head">
          <p class="eyebrow">第 4 步</p>
          <h2 class="t-sec">验收结果</h2>
          <p class="t-body sec-note">两种方式任选其一。</p>
        </div>

        <div class="spoiler inset" id="spoiler">
          <p class="t-meta">这一区放着专家交付物和 ${rubric_count} 条评分标准。先看会影响你自己的作答。</p>
          <button class="btn btn-dark" id="revealBtn" type="button">我做完了，展开验收材料</button>
        </div>

        <div class="review-body" id="reviewBody" hidden>
          <div class="review-card inset">
            <h3>人工对比金标</h3>
            <p class="t-meta">下载专家做的那一份，和你的产出并排打开对比。</p>
${gold_chips}
            <a class="btn btn-primary" href="${gold_href}" download>${gold_btn}</a>
          </div>
          <div class="review-card inset">
            <h3>交给 AI 按标准打分</h3>
            <p class="t-meta">把 ${rubric_count} 条标准、你的产出、专家交付物一起发给 AI，让它逐条判定再按权重加总。</p>
            <pre class="rubric-sample">${rubric_sample}</pre>
            <button class="btn btn-primary" id="copyRubric" type="button">复制全部 ${rubric_count} 条标准</button>
          </div>
        </div>
        <pre id="rubricFull" hidden>${rubric_full}</pre>
      </div>
    </div>
  </section>

</main>

<div class="container">
  <nav class="pagenav">
    <a class="crumb" href="index.html">← ${count} 道题</a>
${next_link}
  </nav>
</div>

${footer}

<script>
(function(){
  var ft=document.getElementById('fileToggle'), fl=document.getElementById('fileList');
  if(ft){
    var ftLabel=ft.textContent;
    ft.addEventListener('click',function(){
      var open=fl.hidden;
      fl.hidden=!open;
      ft.setAttribute('aria-expanded',String(open));
      ft.textContent=open?'收起文件名':ftLabel;
    });
  }

  var wrap=document.getElementById('pbWrap'), more=document.getElementById('pbMore');
  more.addEventListener('click',function(){
    var open=wrap.classList.toggle('open');
    more.textContent=open?'收起':'展开全文';
  });

  function copy(btn,text,done){
    var old=btn.textContent;
    navigator.clipboard.writeText(text).then(function(){
      btn.textContent=done;
      btn.classList.add('is-done');
      setTimeout(function(){btn.textContent=old;btn.classList.remove('is-done');},1600);
    });
  }
  document.getElementById('copyPrompt').addEventListener('click',function(){
    copy(this,document.getElementById('pbBody').textContent,'已复制');
  });
  document.getElementById('copyRubric').addEventListener('click',function(){
    copy(this,document.getElementById('rubricFull').textContent,'已复制');
  });

  document.getElementById('revealBtn').addEventListener('click',function(){
    document.getElementById('spoiler').hidden=true;
    document.getElementById('reviewBody').hidden=false;
  });

  var items=[].slice.call(document.querySelectorAll('.stepbar li[data-step]'));
  var secs=items.map(function(li){return document.getElementById(li.dataset.step);});
  function sync(){
    var line=window.scrollY+180, cur=0;
    secs.forEach(function(s,k){ if(s.offsetTop<=line) cur=k; });
    items.forEach(function(li,k){ li.classList.toggle('now',k===cur); });
  }
  window.addEventListener('scroll',sync,{passive:true});
  sync();
})();
</script>

</body>
</html>
""")


def render_index(entries: list[Entry]) -> str:
    grouped: dict[str, list[Entry]] = {}
    for e in entries:
        grouped.setdefault(fmt_group_key(e), []).append(e)
    blocks = []
    for key, tag, name in FMT_GROUPS:
        group = sorted(grouped.get(key, []), key=lambda e: e.ordinal)
        if not group:
            continue
        cards = []
        for e in group:
            meta = (f"{esc(sector_label(e.sector))} · 附件 {len(e.ref_names)}"
                    f" · 标准 {len(e.rubric_items)} 条")
            cards.append(
                f'            <a class="task card card-hover" href="task-{e.ordinal:02d}.html">\n'
                f'              <span class="ord num">{e.ordinal:02d}</span>\n'
                f'              <span class="occ">{esc(e.occupation)}</span>\n'
                f'              <span class="meta t-meta">{meta}</span>\n'
                f"            </a>"
            )
        blocks.append(
            '        <section class="fmt">\n'
            '          <header class="fmt-head">\n'
            f'            <span class="badge badge-pill"><span class="mono">{tag}</span>'
            f" {name}</span>\n"
            f'            <span class="t-meta">{len(group)} 题</span>\n'
            "          </header>\n"
            '          <div class="cards">\n' + "\n".join(cards) + "\n          </div>\n"
            "        </section>"
        )
    return INDEX_TEMPLATE.substitute(
        css=INDEX_CSS,
        topbar=TOPBAR_TEMPLATE.substitute(home_href="#"),
        footer=FOOTER_HTML,
        count=len(entries),
        occ_count=len({e.occupation for e in entries}),
        groups="\n\n".join(blocks),
    )


def render_attach(e: Entry) -> tuple[str, str]:
    """返回(说明文字, 动作区 HTML)。"""
    if not e.ref_names:
        return "本题没有参考附件。新建一个空目录作为工作目录，直接进入下一步。", ""
    note = "解压到本地一个新建的空目录，让你的 AI 产品在这个目录里工作。"
    files = "\n".join(f"            <li>{esc(n)}</li>" for n in e.ref_names)
    action = f"""
        <div class="action">
          <div class="action-row">
            <a class="btn btn-dark" id="dlBtn" href="files/refs-{e.ordinal:02d}.zip" download>打包下载 zip</a>
            <p class="t-meta">共 {len(e.ref_names)} 个文件：{ext_summary(e.ref_names)}</p>
          </div>

          <button class="btn btn-quiet" id="fileToggle" type="button"
                  aria-expanded="false" aria-controls="fileList">查看 {len(e.ref_names)} 个文件名</button>
          <ul class="filelist inset" id="fileList" hidden>
{files}
          </ul>
        </div>"""
    return note, action


def gold_link(e: Entry) -> tuple[str, str]:
    """返回(下载 href, 按钮文字)。多文件走打包 zip,单文件直链。"""
    if len(e.gold_names) == 1:
        return f"files/gold-{e.ordinal:02d}/{quote(e.gold_names[0])}", "下载专家交付物"
    return f"files/gold-{e.ordinal:02d}.zip", "打包下载专家交付物"


PROMPT_EN_TEMPLATE = Template("""        <details class="prompt-en inset">
          <summary>英文原题（${chars} 字符）</summary>
          <pre class="pb-body">${prompt_en_html}</pre>
        </details>""")


def render_task(e: Entry, nxt: Entry | None, count: int = 20) -> str:
    fmt_disp = "/".join(f.upper() for f in e.formats)
    prompt_unit = "字" if e.prompt_en else "字符"
    head_meta = (f"{esc(sector_label(e.sector))} · 交付 {esc(fmt_disp)}"
                 f" · 参考附件 {len(e.ref_names)} 个 · 评分标准 {len(e.rubric_items)} 条"
                 f" · 题面 {len(e.prompt)} {prompt_unit}")
    if e.prompt_en:
        prompt_meta = f"中文题面 · {len(e.prompt)} 字"
        prompt_note = "原样粘进产品的聊天框。"
        prompt_en_block = PROMPT_EN_TEMPLATE.substitute(
            chars=len(e.prompt_en), prompt_en_html=esc(e.prompt_en))
    else:
        prompt_meta = f"英文原题 · {len(e.prompt)} 字符"
        prompt_note = "原样粘进产品的聊天框，不要翻译。"
        prompt_en_block = ""
    attach_note, attach_action = render_attach(e)
    chips = "\n".join(f'            <p class="filechip">{esc(n)}</p>' for n in e.gold_names)
    href, btn = gold_link(e)
    lines = rubric_lines(e.rubric_items)
    if nxt is None:
        next_link = ""
    else:
        next_link = (f'    <a class="next" href="task-{nxt.ordinal:02d}.html">下一题'
                     f'<span class="ord num">{nxt.ordinal:02d}</span>{esc(nxt.occupation)} →</a>')
    return TASK_TEMPLATE.substitute(
        css=TASK_CSS,
        topbar=TOPBAR_TEMPLATE.substitute(home_href="index.html"),
        footer=FOOTER_HTML,
        check_svg=CHECK_SVG,
        count=count,
        ord2=f"{e.ordinal:02d}",
        occupation=esc(e.occupation),
        head_meta=head_meta,
        attach_note=attach_note,
        attach_action=attach_action,
        prompt_meta=prompt_meta,
        prompt_note=prompt_note,
        prompt_html=esc(e.prompt),
        prompt_en_block=prompt_en_block,
        rubric_count=len(e.rubric_items),
        rubric_sample=esc("\n\n".join(lines[:2])),
        rubric_full=esc("\n\n".join(lines)),
        gold_chips=chips,
        gold_href=href,
        gold_btn=btn,
        next_link=next_link,
    )


def build(entries: list[Entry], out: Path) -> None:
    if out.exists():
        shutil.rmtree(out)
    files_dir = out / "files"
    files_dir.mkdir(parents=True)
    if FONTS_DIR.is_dir():
        shutil.copytree(FONTS_DIR, out / "assets" / "fonts")
    (out / "index.html").write_text(render_index(entries), encoding="utf-8")
    ordered = sorted(entries, key=lambda e: e.ordinal)
    for i, e in enumerate(ordered):
        nxt = ordered[i + 1] if i + 1 < len(ordered) else None
        page = render_task(e, nxt, count=len(entries))
        (out / f"task-{e.ordinal:02d}.html").write_text(page, encoding="utf-8")
        if e.ref_names:
            zip_path = files_dir / f"refs-{e.ordinal:02d}.zip"
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for name, path in zip(e.ref_names, e.ref_paths, strict=True):
                    zf.write(path, arcname=name)
        if len(e.gold_paths) == 1:
            gold_dir = files_dir / f"gold-{e.ordinal:02d}"
            gold_dir.mkdir()
            shutil.copy2(e.gold_paths[0], gold_dir / e.gold_names[0])
        elif e.gold_paths:
            zip_path = files_dir / f"gold-{e.ordinal:02d}.zip"
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for name, path in zip(e.gold_names, e.gold_paths, strict=True):
                    zf.write(path, arcname=name)


def load_entries() -> list[Entry]:
    import pyarrow.parquet as pq

    import evaluate
    import grade

    rows = {r["task_id"]: r for r in pq.read_table(grade.PARQUET).to_pylist()}
    entries = []
    for t in grade.load_tasks():
        ref_names = flatten_refs(t.reference_names)
        ref_paths = []
        for name, url in zip(t.reference_names, t.reference_urls, strict=True):
            path = evaluate.DOWNLOADS / grade.fingerprint(url) / PurePosixPath(name).name
            if not path.exists():
                evaluate.download(url, path)
            ref_paths.append(zh_material_path("refs", t.ordinal, PurePosixPath(name).name))
        gold_root = grade.GOLD_DIR / grade.task_signature(t)
        gold_names = flatten_refs(t.gold_names)
        gold_paths = []
        for name, url in zip(t.gold_names, t.gold_urls, strict=True):
            path = gold_root / name
            if not path.exists():
                evaluate.download(url, path)
            gold_paths.append(zh_material_path("gold", t.ordinal, PurePosixPath(name).name))
        e = Entry(
            ordinal=t.ordinal,
            occupation=t.occupation,
            sector=rows[t.task_id]["sector"],
            prompt=t.prompt,
            rubric_items=tuple((i.score, i.criterion) for i in t.rubric),
            formats=formats_of(t.gold_names),
            ref_names=ref_names,
            ref_paths=tuple(ref_paths),
            gold_names=gold_names,
            gold_paths=tuple(gold_paths),
        )
        entries.append(apply_translation(e, load_translation(t.ordinal, len(t.rubric))))
    return entries


def main() -> None:
    parser = argparse.ArgumentParser(description="生成自助测评静态站")
    parser.add_argument("--out", type=Path, default=Path("site"), help="输出目录(默认 site/)")
    args = parser.parse_args()
    entries = load_entries()
    build(entries, args.out)
    total = sum(p.stat().st_size for p in args.out.rglob("*") if p.is_file())
    pages = len(list(args.out.glob("task-*.html"))) + 1
    print(f"已生成 {args.out}/:{pages} 个页面,{len(entries)} 道题,共 {total / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
