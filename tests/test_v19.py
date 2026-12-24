"""0.19.0: 後ろに別の数字が続く値を黙って落とさない / 結合出力の行の名前は「ファイル / シート」/ 印の読みやすさ。"""
from __future__ import annotations

import pytest

from tenugui.core import config_from_dict, convert_rows

ANY = {"src": "v", "number_only": True, "strip_units": ["*"]}


def run(field, value, **top):
    c = config_from_dict({"schema_version": 1, "field": [field], **top})
    cols, out, issues = convert_rows(c, ["k", "v"], [["K1", value]])
    return dict(zip(cols, out[0])), issues


# ================================================================ 1. 後ろに続く数字
@pytest.mark.parametrize("value", [
    "10、10、5", "10/20", "10±0.2", "10x20", "10;20", "10・20", "10 mm 20", "10-20", "10~20", "12:30", "1/2",
    "10mm2 5", "10V5", "10V20A", "10m20", "10A3", "１０、２０", "5①", "4(2重)", "1,200、1,300"])
def test_another_number_after_the_first_is_an_error(value):
    r, issues = run(ANY, value)
    assert r["v"] == value and [i.code for i in issues] == ["C101"]
    assert "pattern" in issues[0].message


@pytest.mark.parametrize("value, expect", [
    ("20%", "20"), ("4(二重)", "4"), ("5mm 注", "5"), ("1.25mm2", "1.25"), ("1.25mm²", "1.25"), ("3 mm^2", "3"),
    ("2.7g/cm3", "2.7"), ("9.8m/s2", "9.8"), ("300min-1", "300"), ("300min⁻¹", "300"), ("5mm2(参考)", "5"),
    ("1,200V", "1200"), ("1,000,000", "1000000"), ("1e3", "1000"), ("-3.5mm", "-3.5")])
def test_units_and_notes_are_still_stripped(value, expect):
    r, issues = run(ANY, value)
    assert (r["v"], issues) == (expect, [])


def test_choosing_some_of_the_numbers_is_written_in_the_rules():
    f = {"src": "v", "pattern": "#、#、#", "parts": {"n1": "a", "n3": "c"}}
    r, issues = run(f, "10、10、5")
    assert (r["a"], r["c"], issues) == ("10", "5", [])
    assert [i.code for i in run(f, "10、20")[1]] == ["C111"]


# ================================================================ 2. 結合出力の行の名前と key
JA, EN = ["元ファイル", "シート名", "c"], ["Source file", "Sheet", "c"]
ROWS = [["仕様書.xlsx", "P001", "x"], ["仕様書.xlsx", "P002", "x"], ["別.xlsx", "P002", "x"]]
FOLDERS = [["10月/仕様書.xlsx", "P001", "x"], ["10月/仕様書.xlsx", "P002", "x"], ["11月/仕様書.xlsx", "P002", "x"]]


def cor(*keys, **extra):
    """key ごとに、値 x を 1, 2, 3… に訂正する設定。None は key なし。"""
    es = [{"column": "c", "value": "x", "to": str(n), "reason": "r", **({} if k is None else {"key": k})}
          for n, k in enumerate(keys, start=1)]
    return config_from_dict({"schema_version": 1, **extra}, {"schema_version": 1, "correct": es})


def fixed(cfg, header, rows):
    return [r[-1] for r in convert_rows(cfg, header, rows)[1]]


@pytest.mark.parametrize("header", [JA, EN])
@pytest.mark.parametrize("key, rows, expect", [
    ("仕様書.xlsx / P002", ROWS, "x1x"),
    ("仕様書.xlsx/ P002", ROWS, "x1x"),
    ("仕様書.xlsx / *", ROWS, "11x"),
    ("仕様書.xlsx", ROWS, "11x"),                       # 今までの書き方の意味は変えない
    ("P002", ROWS, "xxx"),                              # シート名だけでは、どのファイルか決まらない
    ("仕様書.xlsx / P002", FOLDERS, "x11"),             # フォルダなしの key はファイル名で当たる
    ("仕様書.xlsx", FOLDERS, "111"),
    ("10月/仕様書.xlsx / P002", FOLDERS, "x1x"),
    ("10月/仕様書.xlsx / *", FOLDERS, "11x"),
    ("10月/仕様書.xlsx", FOLDERS, "11x"),
    ("10月/仕様書.xlsx / P002", ROWS, "xxx"),           # フォルダ付きは、フォルダまで一致したときだけ
])
def test_key_scopes_in_merged_output(header, key, rows, expect):
    assert "".join(fixed(cor(key), header, rows)) == expect


def test_more_specific_key_wins():
    c = cor(None, "仕様書.xlsx / *", "仕様書.xlsx / P002", "10月/仕様書.xlsx / P002")
    assert fixed(c, JA, ROWS) == ["2", "3", "1"]
    assert fixed(c, JA, FOLDERS) == ["2", "4", "3"]


def test_full_width_slash_and_asterisk_are_sheet_names():
    """全角の ／ と ＊ は Excel のシート名に使える。区切りや「全シート」と取り違えない。"""
    rows = [["a.xlsx", "＊", "x"], ["a.xlsx", "A／B", "x"], ["a.xlsx", "P1", "x"]]
    assert fixed(cor("a.xlsx / ＊"), JA, rows) == ["1", "x", "x"]
    assert fixed(cor("a.xlsx / A／B"), JA, rows) == ["x", "1", "x"]


def test_plain_output_still_uses_the_first_column():
    rows = [["P001", "x"], ["A / B", "x"], ["仕様書.xlsx", "x"]]
    assert fixed(cor("P001"), ["シート名", "c"], rows) == ["1", "x", "x"]
    assert fixed(cor("A / B"), ["シート名", "c"], rows) == ["x", "1", "x"]
    assert fixed(cor("仕様書.xlsx / P001"), ["シート名", "c"], rows) == ["x", "x", "x"]


@pytest.mark.parametrize("keys", [("a.xlsx", "a.xlsx / *"), ("a.xlsx / P1", "a.xlsx/ P1")])
def test_two_spellings_of_the_same_scope_are_an_error(keys):
    from tenugui.core import ConfigError
    with pytest.raises(ConfigError, match="同じ範囲"):
        cor(*keys)


def test_file_only_key_is_noted_with_how_to_fix():
    from tenugui.analysis import lint
    notes = [x for x in lint(cor("仕様書.xlsx", "10月/別.xlsx", "a.xlsx / *", "a.xlsx / P1", "P001"))]
    assert [(x["code"], x["where"]) for x in notes] == [("L304", "[[correct]]#1"), ("L304", "[[correct]]#2")]
    assert "'仕様書.xlsx / P002'" in notes[0]["message"] and "'仕様書.xlsx / *'" in notes[0]["message"]
    assert lint(cor("仕様書.xlsx"), JA) and lint(cor("仕様書.xlsx"), ["シート名", "c"]) == []


@pytest.mark.parametrize("header", [JA, EN])
def test_every_report_names_the_row_the_same_way(header, tmp_path, capsys):
    import csv
    import json

    from tenugui.cli import main
    from tenugui.report import embedded_table
    with open(tmp_path / "m.csv", "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([header, ["仕様書.xlsx", "P001", "5 mm"], ["仕様書.xlsx", "P002", "保留"],
                                 ["仕様書.xlsx", "P003", "abc"], ["仕様書.xlsx", "P004", "誤"]])
    (tmp_path / "r.toml").write_text('schema_version = 1\n[[field]]\nsrc = "c"\nto = "mm"\n', encoding="utf-8")
    (tmp_path / "r.corrections.toml").write_text(
        'schema_version = 1\n[[hold]]\ncolumn = "c"\nvalue = "保留"\nreason = "r"\nkey = "仕様書.xlsx / P002"\n'
        '[[correct]]\ncolumn = "c"\nvalue = "誤"\nto = "7mm"\nreason = "r"\nkey = "仕様書.xlsx"\n', encoding="utf-8")
    assert main(["convert", str(tmp_path / "m.csv"), "-c", str(tmp_path / "r.toml"), "--detail-files"]) == 0
    assert "L304" in capsys.readouterr().out
    out = tmp_path / "tenugui_out"
    rep = json.loads((out / "m_tenugui.json").read_text(encoding="utf-8"))
    name = lambda n: f"仕様書.xlsx / P00{n}"
    assert [(i["key"], i["code"]) for i in rep["issues"]] == [(name(2), "C141"), (name(3), "C101")]
    assert {c["key"] for c in rep["changes"]} == {name(1), name(4)}
    assert [c["key"] for c in rep["provenance"]["cells"]] == [name(2), name(4)]
    assert [g["keys"] for g in rep["provenance"]["fix_requests"]] == [[name(2)], [name(4)]]
    with open(out / "m_tenugui_fix.csv", encoding="utf-8-sig", newline="") as f:
        assert [r[2] for r in csv.reader(f)][1:] == [name(2), name(4)]
    t = embedded_table((out / "m_tenugui.html").read_text(encoding="utf-8"))
    assert [r[2] for r in t["rows"]] == [name(n) for n in (1, 2, 3, 4)]
    assert t["h1"][1][0] == " / ".join(header[:2])


# ================================================================ 3. 色の付いたセルの文字が読めるか
def _luminance(color):
    v = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    v = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in v]
    return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]


def _contrast(a, b):
    lo, hi = sorted((_luminance(a), _luminance(b)))
    return (hi + .05) / (lo + .05)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_colored_text_is_readable(theme):
    """印（C101・保留 など）と本文の文字は、背景とのコントラスト比 4.5 以上（chozu のテストと同じ基準）。"""
    import re

    from tenugui import report
    light, dark = (dict(re.findall(r"--(\w+):(#[0-9a-f]+)", b)) for b in re.findall(r":root\{(.*?)\}", report._CSS, re.S))
    v = {k: "#" + "".join(ch * 2 for ch in c[1:]) if len(c) == 4 else c
         for k, c in ({**light, **dark} if theme == "dark" else light).items()}
    marks = ("err", "warn", "cor", "hold", "fmt")
    pairs = [(m + "b", m) for m in marks] + [(m + "b", "bg") for m in marks] + [("ok", "bg")]
    pairs += [("mut", b) for b in ("bg", "src", "head")] + [("fg", b) for b in (*marks, "chg", "ng", "bg", "head")]
    low = {p: round(_contrast(v[p[0]], v[p[1]]), 2) for p in pairs if _contrast(v[p[0]], v[p[1]]) < 4.5}
    assert low == {}
