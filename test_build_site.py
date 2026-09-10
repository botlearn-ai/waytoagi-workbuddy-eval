"""build_site 的合成数据测试:分组、零附件、转义、附件打包、金标链接、中文译文。"""

import json
import zipfile

import pytest

import build_site as bs


def entry(**kw):
    base = dict(
        ordinal=1,
        occupation="Accountants and Auditors",
        sector="Professional, Scientific, and Technical Services",
        prompt="Prepare the April month-end financial package.",
        rubric_items=((3, "Totals are correct."), (-2, "File name deviates from the prompt.")),
        formats=("xlsx",),
        ref_names=(),
        ref_paths=(),
        gold_names=("Answer.xlsx",),
        gold_paths=(),
    )
    base.update(kw)
    return bs.Entry(**base)


def test_首页按格式分组_混合垫底():
    entries = [
        entry(ordinal=1, formats=("xlsx",)),
        entry(ordinal=2, formats=("docx",), gold_names=("A.docx",)),
        entry(ordinal=3, formats=("pptx",), gold_names=("A.pptx",)),
        entry(ordinal=4, formats=("pdf",), gold_names=("A.pdf",)),
        entry(ordinal=5, formats=("docx", "xlsx"), gold_names=("A.docx", "B.xlsx")),
    ]
    html = bs.render_index(entries)
    positions = [html.index(f">{tag}<") for tag in ("XLSX", "DOCX", "PPTX", "PDF", "混合")]
    assert positions == sorted(positions)
    mixed_at = html.index(">混合<")
    assert html.index("task-05.html") > mixed_at


def test_首页卡片内容与链接():
    e = entry(ordinal=7, ref_names=("a.xlsx", "b.txt"), ref_paths=(None, None))
    html = bs.render_index([e])
    assert 'href="task-07.html"' in html
    assert ">07<" in html
    assert "Accountants and Auditors" in html
    assert "专业服务 · 附件 2 · 标准 2 条" in html


def test_行业标签中文与回退():
    assert bs.sector_label("Finance and Insurance") == "金融保险"
    assert bs.sector_label("Utilities") == "Utilities"


def test_零附件题页无下载入口():
    html = bs.render_task(entry(ordinal=4, ref_names=(), ref_paths=()), nxt=None)
    assert "没有参考附件" in html
    assert "refs-04.zip" not in html


def test_题面与评分标准转义():
    e = entry(
        prompt='<script>alert("x")</script> & more',
        rubric_items=((1, 'Use <b> tags & "quotes".'),),
    )
    html = bs.render_task(e, nxt=None)
    assert "<script>alert" not in html
    assert "&lt;script&gt;alert" in html
    assert "&amp; more" in html
    assert "Use &lt;b&gt; tags" in html


def test_build_附件打包(tmp_path):
    ref_dir = tmp_path / "cache"
    ref_dir.mkdir()
    (ref_dir / "a.xlsx").write_bytes(b"AAA")
    (ref_dir / "b.txt").write_bytes(b"BBB")
    gold = tmp_path / "Answer.xlsx"
    gold.write_bytes(b"GOLD")
    e = entry(
        ref_names=("a.xlsx", "b.txt"),
        ref_paths=(ref_dir / "a.xlsx", ref_dir / "b.txt"),
        gold_paths=(gold,),
    )
    out = tmp_path / "site"
    bs.build([e], out)
    with zipfile.ZipFile(out / "files" / "refs-01.zip") as zf:
        assert sorted(zf.namelist()) == ["a.xlsx", "b.txt"]
        assert zf.read("a.xlsx") == b"AAA"
    assert 'href="files/refs-01.zip"' in (out / "task-01.html").read_text(encoding="utf-8")


def test_build_金标单文件直链_多文件打包(tmp_path):
    g1 = tmp_path / "Final Report.xlsx"
    g1.write_bytes(b"G1")
    g2a = tmp_path / "Part A.docx"
    g2a.write_bytes(b"G2A")
    g2b = tmp_path / "Part B.docx"
    g2b.write_bytes(b"G2B")
    e1 = entry(ordinal=1, gold_names=("Final Report.xlsx",), gold_paths=(g1,))
    e2 = entry(
        ordinal=2,
        formats=("docx",),
        gold_names=("Part A.docx", "Part B.docx"),
        gold_paths=(g2a, g2b),
    )
    out = tmp_path / "site"
    bs.build([e1, e2], out)
    assert (out / "files" / "gold-01" / "Final Report.xlsx").read_bytes() == b"G1"
    assert not (out / "files" / "gold-01.zip").exists()
    assert "files/gold-01/Final%20Report.xlsx" in (out / "task-01.html").read_text(encoding="utf-8")
    with zipfile.ZipFile(out / "files" / "gold-02.zip") as zf:
        assert sorted(zf.namelist()) == ["Part A.docx", "Part B.docx"]
    assert "files/gold-02.zip" in (out / "task-02.html").read_text(encoding="utf-8")


def test_附件同名冲突报错():
    with pytest.raises(ValueError):
        bs.flatten_refs(("reference_files/h1/a.xlsx", "reference_files/h2/a.xlsx"))


def translation(**kw):
    base = {
        "ordinal": 1,
        "occupation_zh": "会计与审计师",
        "prompt_zh": "编制 April 的月末财务包。",
        "rubric_zh": ["合计数正确。", "文件名偏离题面要求。"],
    }
    base.update(kw)
    return base


def write_translation(tr_dir, data):
    path = tr_dir / f"task-{data['ordinal']:02d}.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_译文加载与校验(tmp_path):
    write_translation(tmp_path, translation())
    assert bs.load_translation(1, 2, tmp_path)["occupation_zh"] == "会计与审计师"
    with pytest.raises(FileNotFoundError):
        bs.load_translation(3, 5, tmp_path)
    write_translation(tmp_path, translation(ordinal=2, rubric_zh=["只有一条"]))
    with pytest.raises(ValueError):
        bs.load_translation(2, 2, tmp_path)


def test_应用译文保留权重并存英文原题():
    e = bs.apply_translation(entry(), translation())
    assert e.occupation == "会计与审计师"
    assert e.prompt == "编制 April 的月末财务包。"
    assert e.prompt_en == "Prepare the April month-end financial package."
    assert e.rubric_items == ((3, "合计数正确。"), (-2, "文件名偏离题面要求。"))


def test_题页中文题面并折叠英文原题():
    e = bs.apply_translation(entry(), translation())
    html = bs.render_task(e, nxt=None)
    assert "编制 April 的月末财务包。" in html
    assert f"中文题面 · {len(e.prompt)} 字" in html
    assert "<details" in html
    assert "Prepare the April month-end financial package." in html
    assert "不要翻译" not in html


def test_题页未翻译按英文原题渲染():
    html = bs.render_task(entry(), nxt=None)
    assert "英文原题 · 46 字符" in html
    assert "<details" not in html
    assert "不要翻译" in html


def test_中文材料路径解析与缺失报错(tmp_path):
    target = tmp_path / "task-07" / "refs" / "a.xlsx"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"ZH")
    assert bs.zh_material_path("refs", 7, "a.xlsx", tmp_path) == target
    with pytest.raises(FileNotFoundError, match="task-07/gold/b.docx"):
        bs.zh_material_path("gold", 7, "b.docx", tmp_path)
