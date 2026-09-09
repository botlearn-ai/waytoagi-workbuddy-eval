"""生成公开自助测评静态站:读题库与本地缓存,产出 site/(首页、题目页、附件 zip、金标文件)。

用法: uv run python build_site.py [--out site]
页面模板固化自 scratchpad 设计稿(botlearn 设计 token,明暗双主题,纯 HTML/CSS/JS)。
"""

from __future__ import annotations

import argparse
import html
import shutil
import zipfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from string import Template
from urllib.parse import quote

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


def rubric_lines(items: tuple[tuple[int, str], ...]) -> list[str]:
    return [f"{i:02d} · weight {score}\n{criterion}" for i, (score, criterion) in
            enumerate(items, start=1)]


# ============================================================
# 模板:设计 token 与页面骨架,固化自 scratchpad/eval-site-design 设计稿
# ============================================================

TOKENS_CSS = """
:root{
  --background:#ffffff;
  --foreground:oklch(0.145 0 0);
  --card:#ffffff;
  --surface-1:oklch(0.98 0 0);
  --surface-2:oklch(0.96 0 0);
  --muted-foreground:#717182;
  --border:rgba(0,0,0,0.1);
  --shell:oklch(0.15 0 0);
  --shell-foreground:oklch(0.985 0 0);
  --shell-muted:oklch(0.72 0 0);
  --shell-border:rgba(255,255,255,0.14);
  --accent:#ff4f40;
  --accent-hover:#ff7b63;
  --accent-foreground:#ffffff;
  --code-bg:oklch(0.97 0 0);
  --code-border:oklch(0.90 0 0);
  --code-text:oklch(0.30 0 0);
  --radius:0.625rem;
  --sp-1:4px; --sp-2:8px; --sp-3:16px; --sp-4:24px; --sp-5:32px;
  --sp-6:48px; --sp-7:64px;
  --font-sans:var(--font-open-sans,"Open Sans"),-apple-system,BlinkMacSystemFont,"Segoe UI","Helvetica Neue",Arial,"PingFang SC","Microsoft YaHei",sans-serif;
  --font-mono:ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,"Liberation Mono","Courier New",monospace;
}
@media (prefers-color-scheme:dark){
  :root:not([data-theme="light"]){
    --background:rgb(0 0 0);
    --foreground:oklch(0.985 0 0);
    --card:rgb(0 0 0);
    --surface-1:oklch(0.20 0 0);
    --surface-2:oklch(0.25 0 0);
    --muted-foreground:oklch(0.708 0 0);
    --border:oklch(0.269 0 0);
    --shell:oklch(0.20 0 0);
    --shell-foreground:oklch(0.985 0 0);
    --shell-muted:oklch(0.70 0 0);
    --shell-border:oklch(0.32 0 0);
    --accent:#ff6357;
    --accent-hover:#ff8a7e;
    --code-bg:oklch(0.20 0 0);
    --code-border:oklch(0.30 0 0);
    --code-text:oklch(0.90 0 0);
  }
}
[data-theme="dark"]{
  --background:rgb(0 0 0);
  --foreground:oklch(0.985 0 0);
  --card:rgb(0 0 0);
  --surface-1:oklch(0.20 0 0);
  --surface-2:oklch(0.25 0 0);
  --muted-foreground:oklch(0.708 0 0);
  --border:oklch(0.269 0 0);
  --shell:oklch(0.20 0 0);
  --shell-foreground:oklch(0.985 0 0);
  --shell-muted:oklch(0.70 0 0);
  --shell-border:oklch(0.32 0 0);
  --accent:#ff6357;
  --accent-hover:#ff8a7e;
  --code-bg:oklch(0.20 0 0);
  --code-border:oklch(0.30 0 0);
  --code-text:oklch(0.90 0 0);
}
*{box-sizing:border-box}
[hidden]{display:none !important}
html{-webkit-text-size-adjust:100%}
body{
  margin:0;
  background:var(--background);
  color:var(--foreground);
  font-family:var(--font-sans);
  font-size:16px;
  line-height:1.55;
  letter-spacing:-0.01em;
  -webkit-font-smoothing:antialiased;
}
a{color:inherit;text-decoration:none}
.wrap{max-width:1120px;margin:0 auto;padding:0 var(--sp-4)}
.t-sec{font-size:16px;font-weight:600;line-height:1.4;margin:0}
.t-meta{font-size:13px;line-height:1.5;color:var(--muted-foreground);margin:0}
.topbar{
  display:flex;align-items:center;justify-content:space-between;
  max-width:1120px;margin:0 auto;padding:var(--sp-3) var(--sp-4);
}
.brand{font-size:13px;letter-spacing:0.01em}
.brand b{font-weight:600}
.brand span{color:var(--muted-foreground)}
.theme-toggle{
  font-family:inherit;font-size:13px;color:var(--muted-foreground);
  background:transparent;border:1px solid var(--border);
  border-radius:var(--radius);padding:4px 10px;cursor:pointer;
}
.theme-toggle:hover{border-color:var(--accent)}
.sitefoot{border-top:1px solid var(--border)}
.sitefoot .wrap{padding-top:var(--sp-4);padding-bottom:var(--sp-6)}
.btn-primary{
  display:inline-flex;align-items:center;gap:var(--sp-2);
  background:var(--accent);color:var(--accent-foreground);
  border:none;border-radius:var(--radius);
  font-family:inherit;font-size:16px;font-weight:600;
  padding:12px 22px;cursor:pointer;
}
.btn-primary:hover{background:var(--accent-hover)}
"""

INDEX_CSS = TOKENS_CSS + """
.t-site{font-size:32px;font-weight:500;line-height:1.25;letter-spacing:-0.02em;margin:0}
.sitefoot{margin-top:var(--sp-7)}
#s-intro{padding:var(--sp-6) 0 var(--sp-7)}
.lede{max-width:620px;margin:var(--sp-3) 0 0;line-height:1.75}
.howto{
  margin-top:var(--sp-6);
  background:var(--shell);
  color:var(--shell-foreground);
  border:1px solid var(--shell-border);
  border-radius:var(--radius);
  padding:var(--sp-5);
}
.howto .t-sec{color:var(--shell-foreground)}
.steps{
  list-style:none;margin:var(--sp-4) 0 0;padding:0;
  display:grid;grid-template-columns:repeat(4,1fr);gap:var(--sp-4);
}
.steps li{display:flex;flex-direction:column;gap:var(--sp-2)}
.step-n{
  display:inline-flex;align-items:center;justify-content:center;
  width:24px;height:24px;border-radius:50%;
  border:1px solid var(--shell-border);
  font-family:var(--font-mono);font-size:13px;
  color:var(--shell-foreground);
}
.step-t{font-size:16px;font-weight:600;margin:0}
.step-d{margin:0;font-size:16px;line-height:1.6;color:var(--shell-muted)}
.howto-foot{margin-top:var(--sp-5);padding-top:var(--sp-4);border-top:1px solid var(--shell-border)}
#s-tasks{padding-bottom:var(--sp-5)}
.sec-head{display:flex;align-items:baseline;gap:var(--sp-3);margin-bottom:var(--sp-5)}
#taskGrid{display:flex;flex-direction:column;gap:var(--sp-6)}
.fmt-head{
  display:flex;align-items:baseline;gap:var(--sp-3);
  padding-bottom:var(--sp-2);border-bottom:1px solid var(--border);
  margin-bottom:var(--sp-3);
}
.fmt-tag{font-family:var(--font-mono);font-size:13px;font-weight:600;letter-spacing:0.04em}
.fmt-name{font-size:16px;font-weight:600}
.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:var(--sp-3)}
.card{
  display:flex;flex-direction:column;gap:var(--sp-2);
  border:1px solid var(--border);border-radius:var(--radius);
  background:var(--card);padding:var(--sp-3);min-height:132px;
}
.card:hover{border-color:var(--accent)}
.card .ord{font-family:var(--font-mono);font-size:13px;color:var(--muted-foreground)}
.card .occ{font-size:16px;line-height:1.4}
.card .meta{font-size:13px;color:var(--muted-foreground);margin-top:auto}
@media (max-width:1000px){
  .steps{grid-template-columns:repeat(2,1fr)}
  .cards{grid-template-columns:repeat(2,1fr)}
}
@media (max-width:620px){
  .t-site{font-size:26px}
  .steps{grid-template-columns:1fr;gap:var(--sp-3)}
  .cards{grid-template-columns:1fr}
  .howto{padding:var(--sp-4)}
  .card{min-height:0}
}
"""

TASK_CSS = TOKENS_CSS + """
.t-task{font-size:24px;font-weight:500;line-height:1.3;letter-spacing:-0.02em;margin:0}
.sitefoot{margin-top:var(--sp-6)}
.pagehead{padding:var(--sp-4) 0 var(--sp-4)}
.crumb{display:inline-block;font-size:13px;color:var(--muted-foreground);margin-bottom:var(--sp-3)}
.crumb:hover{color:var(--accent)}
.ord-mark{font-family:var(--font-mono);color:var(--muted-foreground)}
.head-meta{margin-top:var(--sp-2)}
.stepbar{
  position:sticky;top:0;z-index:5;
  background:var(--background);
  border-top:1px solid var(--border);
  border-bottom:1px solid var(--border);
}
.stepbar ol{
  list-style:none;display:flex;gap:var(--sp-5);
  max-width:1120px;margin:0 auto;padding:var(--sp-3) var(--sp-4);
  overflow-x:auto;
}
.stepbar li{display:flex;align-items:center;gap:var(--sp-2);white-space:nowrap;font-size:13px;color:var(--muted-foreground)}
.stepbar .dot{
  display:inline-flex;align-items:center;justify-content:center;
  width:20px;height:20px;border-radius:50%;
  border:1px solid var(--border);
  font-family:var(--font-mono);font-size:13px;line-height:1;
}
.stepbar li.done{color:var(--muted-foreground)}
.stepbar li.done .dot{border-color:var(--muted-foreground)}
.stepbar li.now{color:var(--foreground);font-weight:600}
.stepbar li.now .dot{background:var(--foreground);color:var(--background);border-color:var(--foreground)}
.pagenav{
  display:flex;align-items:center;justify-content:space-between;gap:var(--sp-4);
  border-top:1px solid var(--border);padding-top:var(--sp-4);margin-top:var(--sp-6);
}
.pagenav .next{font-size:16px}
.pagenav .next:hover{color:var(--accent)}
.screen{padding:var(--sp-6) 0}
.sec-head{margin-bottom:var(--sp-3)}
.sec-note{margin:var(--sp-2) 0 0;max-width:640px}
.btn-outline{
  display:inline-flex;align-items:center;gap:var(--sp-2);
  background:transparent;color:var(--foreground);
  border:1px solid var(--border);border-radius:var(--radius);
  font-family:inherit;font-size:16px;font-weight:500;
  padding:10px 18px;cursor:pointer;
}
.btn-outline:hover{border-color:var(--accent)}
.action{display:flex;flex-direction:column;align-items:flex-start;gap:var(--sp-4);margin-top:80px}
.action-row{display:flex;align-items:center;gap:var(--sp-3);flex-wrap:wrap}
.filenames summary{
  font-size:13px;color:var(--muted-foreground);cursor:pointer;width:max-content;
}
.filenames summary:hover{color:var(--accent)}
.filelist{
  list-style:none;margin:var(--sp-3) 0 0;padding:var(--sp-3);
  background:var(--code-bg);border:1px solid var(--code-border);border-radius:var(--radius);
  font-family:var(--font-mono);font-size:13px;color:var(--code-text);
  display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:var(--sp-2) var(--sp-4);
  max-width:900px;
}
.filelist li{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.promptbox{
  margin-top:var(--sp-3);
  border:1px solid var(--code-border);border-radius:var(--radius);
  background:var(--code-bg);overflow:hidden;max-width:900px;
}
.pb-head{
  display:flex;align-items:center;justify-content:space-between;gap:var(--sp-3);
  padding:var(--sp-3);border-bottom:1px solid var(--code-border);
}
.pb-wrap{position:relative}
.pb-body{
  margin:0;padding:var(--sp-4);
  font-family:var(--font-mono);font-size:16px;line-height:1.75;color:var(--code-text);
  white-space:pre-wrap;word-break:break-word;
  max-height:300px;overflow:hidden;
}
.pb-wrap.open .pb-body{max-height:none}
.pb-wrap::after{
  content:"";position:absolute;left:0;right:0;bottom:0;height:96px;pointer-events:none;
  background:linear-gradient(to bottom,transparent,var(--code-bg));
}
.pb-wrap.open::after{display:none}
.pb-more{
  width:100%;background:transparent;border:none;border-top:1px solid var(--code-border);
  font-family:inherit;font-size:13px;color:var(--muted-foreground);
  padding:10px;cursor:pointer;
}
.pb-more:hover{color:var(--accent)}
.spoiler{
  margin-top:var(--sp-3);
  border:1px dashed var(--border);border-radius:var(--radius);
  background:var(--surface-1);
  padding:var(--sp-5);
  display:flex;flex-direction:column;align-items:flex-start;gap:var(--sp-3);
  max-width:900px;
}
.review-body{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:var(--sp-4);margin-top:var(--sp-3);max-width:900px}
.review-card{
  border:1px solid var(--border);border-radius:var(--radius);
  padding:var(--sp-4);display:flex;flex-direction:column;gap:var(--sp-3);
}
.review-card p{margin:0}
.filechip{
  font-family:var(--font-mono);font-size:13px;color:var(--code-text);
  background:var(--code-bg);border:1px solid var(--code-border);border-radius:var(--radius);
  padding:var(--sp-2) var(--sp-3);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
}
.rubric-sample{
  margin:0;padding:var(--sp-3);
  background:var(--code-bg);border:1px solid var(--code-border);border-radius:var(--radius);
  font-family:var(--font-mono);font-size:13px;line-height:1.7;color:var(--code-text);
  white-space:pre-wrap;
}
.review-card .btn-outline,.review-card a.btn-outline{margin-top:auto;align-self:flex-start}
@media (max-width:820px){
  .filelist{grid-template-columns:1fr}
  .review-body{grid-template-columns:1fr}
}
@media (max-width:620px){
  .t-task{font-size:20px}
  .action{margin-top:var(--sp-5)}
  .stepbar ol{gap:var(--sp-4)}
  .pagenav{flex-direction:column;align-items:flex-start;gap:var(--sp-2)}
}
"""

THEME_JS = """
  var order=['auto','light','dark'];
  var label={auto:'主题 · 跟随系统',light:'主题 · 亮',dark:'主题 · 暗'};
  var i=0, btn=document.getElementById('themeBtn');
  btn.addEventListener('click',function(){
    i=(i+1)%order.length;
    var m=order[i];
    if(m==='auto'){document.documentElement.removeAttribute('data-theme');}
    else{document.documentElement.setAttribute('data-theme',m);}
    btn.textContent=label[m];
  });
"""

TASK_JS = THEME_JS + """
  var wrap=document.getElementById('pbWrap'), more=document.getElementById('pbMore');
  more.addEventListener('click',function(){
    var open=wrap.classList.toggle('open');
    more.textContent=open?'收起':'展开全文';
  });
  function copy(btn,text,done){
    var old=btn.textContent;
    navigator.clipboard.writeText(text).then(function(){
      btn.textContent=done;
      setTimeout(function(){btn.textContent=old;},1600);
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
    var line=window.scrollY+140, cur=0;
    secs.forEach(function(s,k){ if(s.offsetTop<=line) cur=k; });
    items.forEach(function(li,k){ li.classList.toggle('now',k===cur); });
  }
  window.addEventListener('scroll',sync,{passive:true});
  sync();
"""

FOOTER_HTML = (
    '<footer class="sitefoot">\n  <div class="wrap">\n'
    '    <p class="t-meta">题面、参考附件、专家交付物与评分标准均来自 OpenAI 公开的'
    ' GDPval 数据集。本站由 botlearn 制作。</p>\n  </div>\n</footer>'
)

TOPBAR_HTML = (
    '<header class="topbar">\n'
    '  <div class="brand"><b>botlearn</b> <span>/ eval</span></div>\n'
    '  <button class="theme-toggle" id="themeBtn" type="button">主题 · 跟随系统</button>\n'
    '</header>'
)

INDEX_TEMPLATE = Template("""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>GDPval 办公实战测评 · botlearn</title>
<style>${css}</style>
</head>
<body>

${topbar}

<main>

  <section id="s-intro">
    <div class="wrap">
      <h1 class="t-site">GDPval 办公实战测评</h1>
      <p class="lede">${count} 道来自 ${occ_count} 个真实职业的办公任务，出自 OpenAI 公开的 GDPval 题库。题面是英文原题，交付的是能直接打开的办公文件：表格、文档、演示、报告。</p>

      <div class="howto">
        <h2 class="t-sec">怎么玩</h2>
        <ol class="steps">
          <li>
            <span class="step-n">1</span>
            <h3 class="step-t">挑一道题</h3>
            <p class="step-d">${count} 道题按交付格式分组，点开卡片进题目页。</p>
          </li>
          <li>
            <span class="step-n">2</span>
            <h3 class="step-t">下载参考附件</h3>
            <p class="step-d">一键打包 zip，解压到本地一个新建的空目录。</p>
          </li>
          <li>
            <span class="step-n">3</span>
            <h3 class="step-t">复制题面去跑</h3>
            <p class="step-d">粘进 WorkBuddy、豆包工作或千问办公，让它产出办公文件。</p>
          </li>
          <li>
            <span class="step-n">4</span>
            <h3 class="step-t">验收结果</h3>
            <p class="step-d">和专家金标人工对比，或把评分标准交给 AI 逐条打分。</p>
          </li>
        </ol>
        <div class="howto-foot">
          <a class="btn-primary" href="#s-tasks">挑一道题 ↓</a>
        </div>
      </div>
    </div>
  </section>

  <section id="s-tasks">
    <div class="wrap">
      <div class="sec-head">
        <h2 class="t-sec">${count} 道题</h2>
        <p class="t-meta">按交付格式分组</p>
      </div>

      <div id="taskGrid">
${groups}
      </div>
    </div>
  </section>

</main>

${footer}

<script>
(function(){${js}})();
</script>

</body>
</html>
""")

TASK_TEMPLATE = Template("""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${ord2} ${occupation} · GDPval 办公实战测评</title>
<style>${css}</style>
</head>
<body>

${topbar}

<div class="pagehead">
  <div class="wrap">
    <a class="crumb" href="index.html">← ${count} 道题</a>
    <h1 class="t-task"><span class="ord-mark">${ord2}</span> ${occupation}</h1>
    <p class="t-meta head-meta">${head_meta}</p>
  </div>
</div>

<nav class="stepbar" id="stepbar">
  <ol>
    <li class="done"><span class="dot">✓</span>挑一道题</li>
    <li class="now" data-step="s-attach"><span class="dot">2</span>下载参考附件</li>
    <li data-step="s-prompt"><span class="dot">3</span>复制题面去跑</li>
    <li data-step="s-review"><span class="dot">4</span>验收结果</li>
  </ol>
</nav>

<main>

  <section class="screen" id="s-attach">
    <div class="wrap">
      <div class="sec-head">
        <h2 class="t-sec">2 · 参考附件</h2>
        <p class="sec-note">${attach_note}</p>
      </div>
${attach_action}
    </div>
  </section>

  <section class="screen" id="s-prompt">
    <div class="wrap">
      <div class="sec-head">
        <h2 class="t-sec">3 · 题面 prompt</h2>
        <p class="sec-note">原样粘进产品的聊天框，不要翻译。</p>
      </div>

      <div class="promptbox" id="promptBox">
        <div class="pb-head">
          <p class="t-meta">英文原题 · ${prompt_chars} 字符</p>
          <button class="btn-primary" id="copyPrompt" type="button">复制题面</button>
        </div>
        <div class="pb-wrap" id="pbWrap">
<pre class="pb-body" id="pbBody">${prompt_html}</pre>
        </div>
        <button class="pb-more" id="pbMore" type="button">展开全文</button>
      </div>
    </div>
  </section>

  <section class="screen" id="s-review">
    <div class="wrap">
      <div class="sec-head">
        <h2 class="t-sec">4 · 验收结果</h2>
        <p class="sec-note">两种方式任选其一。</p>
      </div>

      <div class="spoiler" id="spoiler">
        <p class="t-meta">这一区放着专家交付物和 ${rubric_count} 条评分标准。先看会影响你自己的作答。</p>
        <button class="btn-primary" id="revealBtn" type="button">我做完了，展开验收材料</button>
      </div>

      <div class="review-body" id="reviewBody" hidden>
        <div class="review-card">
          <h3 class="t-sec">人工对比金标</h3>
          <p class="t-meta">下载专家做的那一份，和你的产出并排打开对比。</p>
${gold_chips}
          <a class="btn-outline" href="${gold_href}" download>${gold_btn}</a>
        </div>
        <div class="review-card">
          <h3 class="t-sec">交给 AI 按标准打分</h3>
          <p class="t-meta">把 ${rubric_count} 条标准、你的产出、专家交付物一起发给 AI，让它逐条判定再按权重加总。</p>
          <pre class="rubric-sample">${rubric_sample}</pre>
          <button class="btn-outline" id="copyRubric" type="button">复制全部 ${rubric_count} 条标准</button>
        </div>
      </div>
      <pre id="rubricFull" hidden>${rubric_full}</pre>
    </div>
  </section>

</main>

<div class="wrap">
  <nav class="pagenav">
    <a class="crumb" href="index.html">← ${count} 道题</a>
${next_link}
  </nav>
</div>

${footer}

<script>
(function(){${js}})();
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
                f'            <a class="card" href="task-{e.ordinal:02d}.html">\n'
                f'              <span class="ord">{e.ordinal:02d}</span>\n'
                f'              <span class="occ">{esc(e.occupation)}</span>\n'
                f'              <span class="meta">{meta}</span>\n'
                f"            </a>"
            )
        blocks.append(
            '        <section class="fmt-group">\n'
            '          <header class="fmt-head">\n'
            f'            <span class="fmt-tag">{tag}</span>\n'
            f'            <span class="fmt-name">{name}</span>\n'
            f'            <span class="t-meta">{len(group)} 题</span>\n'
            "          </header>\n"
            '          <div class="cards">\n' + "\n".join(cards) + "\n          </div>\n"
            "        </section>"
        )
    return INDEX_TEMPLATE.substitute(
        css=INDEX_CSS,
        topbar=TOPBAR_HTML,
        footer=FOOTER_HTML,
        js=THEME_JS,
        count=len(entries),
        occ_count=len({e.occupation for e in entries}),
        groups="\n\n".join(blocks),
    )


def render_attach(e: Entry) -> tuple[str, str]:
    """返回(说明文字, 动作区 HTML)。"""
    if not e.ref_names:
        return "本题没有参考附件。新建一个空目录作为工作目录，直接进入下一步。", ""
    note = "解压到本地一个新建的空目录，让你的 AI 产品在这个目录里工作。"
    files = "\n".join(f"          <li>{esc(n)}</li>" for n in e.ref_names)
    action = f"""
      <div class="action">
        <div class="action-row">
          <a class="btn-primary" href="files/refs-{e.ordinal:02d}.zip" download>打包下载 zip</a>
          <p class="t-meta">共 {len(e.ref_names)} 个文件：{ext_summary(e.ref_names)}</p>
        </div>

        <details class="filenames">
        <summary>查看 {len(e.ref_names)} 个文件名</summary>
        <ul class="filelist">
{files}
        </ul>
        </details>
      </div>"""
    return note, action


def gold_link(e: Entry) -> tuple[str, str]:
    """返回(下载 href, 按钮文字)。多文件走打包 zip,单文件直链。"""
    if len(e.gold_names) == 1:
        return f"files/gold-{e.ordinal:02d}/{quote(e.gold_names[0])}", "下载专家交付物"
    return f"files/gold-{e.ordinal:02d}.zip", "打包下载专家交付物"


def render_task(e: Entry, nxt: Entry | None, count: int = 20) -> str:
    fmt_disp = "/".join(f.upper() for f in e.formats)
    head_meta = (f"{esc(sector_label(e.sector))} · 交付 {esc(fmt_disp)}"
                 f" · 参考附件 {len(e.ref_names)} 个 · 评分标准 {len(e.rubric_items)} 条"
                 f" · 题面 {len(e.prompt)} 字符")
    attach_note, attach_action = render_attach(e)
    chips = "\n".join(f'          <p class="filechip">{esc(n)}</p>' for n in e.gold_names)
    href, btn = gold_link(e)
    lines = rubric_lines(e.rubric_items)
    if nxt is None:
        next_link = ""
    else:
        next_link = (f'    <a class="next" href="task-{nxt.ordinal:02d}.html">下一题 '
                     f'<span class="ord-mark">{nxt.ordinal:02d}</span> {esc(nxt.occupation)} →</a>')
    return TASK_TEMPLATE.substitute(
        css=TASK_CSS,
        topbar=TOPBAR_HTML,
        footer=FOOTER_HTML,
        js=TASK_JS,
        count=count,
        ord2=f"{e.ordinal:02d}",
        occupation=esc(e.occupation),
        head_meta=head_meta,
        attach_note=attach_note,
        attach_action=attach_action,
        prompt_chars=len(e.prompt),
        prompt_html=esc(e.prompt),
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
            ref_paths.append(path)
        gold_root = grade.GOLD_DIR / grade.task_signature(t)
        gold_names = flatten_refs(t.gold_names)
        gold_paths = []
        for name, url in zip(t.gold_names, t.gold_urls, strict=True):
            path = gold_root / name
            if not path.exists():
                evaluate.download(url, path)
            gold_paths.append(path)
        entries.append(Entry(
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
        ))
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
