"""元の列を消し、値の一部だけを取り出すルールで、捨てた部分を黙っていないこと。"""
from __future__ import annotations

import json

import pytest

from tenugui.analysis import verdict, verify_before_after
from tenugui.backup import keep_previous
from tenugui.cli import main
from tenugui.core import config_from_dict, convert_rows
from tenugui.discard import discarded
from tenugui.mask import write_names


def cfg(*fields, **top):
    return config_from_dict({"schema_version": 1, "field": [{"src": "v", "drop_src": True, **f} for f in fields], **top})


def left(raw, *fields, **top):
    c = cfg(*fields, **top)
    out, rows, issues = convert_rows(c, ["k", "v"], [["1", raw]])
    assert not [i for i in issues if i.severity == "E"], issues
    return discarded(c, c.fields, raw)


STAR = {"out": "a", "number_only": True, "strip_units": ["*"]}
TOL = {"preset": "tolerance"}


@pytest.mark.parametrize("raw, field, want", [
    # 数えない: 名前を書いた単位、換算した単位
    ("10mm", {"out": "a", "number_only": True, "strip_units": ["mm"]}, ""),
    ("1,200 ｍｍ", {"out": "a", "number_only": True, "strip_units": ["mm"]}, ""),
    ("1.2cm", {"out": "a", "to": "mm"}, ""),
    ("10mm", {"pattern": "#mm", "parts": {"n1": {"out": "a"}}}, ""),
    ("10mm", {"match": r"(?P<a>\d+)mm", "parts": {"a": {"out": "a"}}}, ""),
    ("10mm", {"out": "a", "extract": r"(\d+)\s*mm"}, ""),
    ("10mm", {"out": "a", "number_only": True, "strip_units": ["*", "mm"]}, ""),
    ("100±5V", {**TOL, "parts": {"nom": {"out": "a", "to": "V"}, "tol": {"out": "b", "to": "V"}}}, ""),
    ("100V±5V", {**TOL, "parts": {"nom": {"out": "a", "to": "V"}, "tol": {"out": "b", "to": "V"}}}, ""),
    ("10x20", {"pattern": "#x#", "parts": {"n1": {"out": "a"}, "n2": {"out": "b"}}}, ""),
    ("SUS304", {"out": "a"}, ""),
    # 数える: "*" で捨てたもの、取り出さなかった文字と数値
    ("20kg", STAR, "kg"),
    ("20%", STAR, "%"),
    ("10mm(要注意)", STAR, "mm / 要注意"),
    ("10mm(要注意)", {"out": "a", "number_only": True, "strip_units": ["*", "mm"]}, "mm / 要注意"),
    ("10mm 要注意", {"match": r"(?P<a>\d+mm) (?P<memo>.+)", "parts": {"a": {"out": "a", "to": "mm"}}}, "要注意"),
    ("A10-2", {"pattern": "A{a}-#", "parts": {"a": {"out": "a"}}}, "A / 2"),
    ("100±5V", {**TOL, "parts": {"nom": {"out": "a", "to": "V"}}}, "5"),
    ("100±5V", {**TOL, "parts": {"nom": {"out": "a"}, "tol": {"out": "b"}}}, "V"),
    ("約10mm", {"out": "a", "to": "mm", "sub": [["約", ""]]}, "約"),
    ("10mm特注", {"out": "a", "to": "mm", "sub": [[r"(\d+mm).*", r"\1"]]}, "特注"),
    # 書き換えは、捨てたことにしない。書き換えたあとで捨てたら数える
    ("10ミリ", {"out": "a", "to": "mm", "sub": [["ミリ", "mm"]]}, ""),
    ("10特注", {"out": "a", "extract": r"(\d+)", "sub": [["特注", "SP"]]}, "特注"),
])
def test_what_counts(raw, field, want):
    assert left(raw, field) == want


def test_synonyms_are_not_discards():
    assert left("ステン", {"out": "a", "synonyms": "m"}, synonyms={"m": {"ステンレス": ["ステン"]}}) == ""


def test_another_rule_may_keep_the_rest():
    a = {"pattern": "#-#", "parts": {"n1": {"out": "a"}}}
    b = {"pattern": "#-#", "parts": {"n2": {"out": "b"}}}
    assert (left("10-10", a), left("10-10", b), left("10-10", a, b)) == ("10", "10", "")
    assert left("10mm 要注意", {"out": "raw"}, {"out": "a", "extract": r"(\d+)"}) == ""


def test_case_uses_the_matching_form():
    f = {"case": [{"pattern": "#mm", "parts": {"n1": {"out": "a"}}}, {"pattern": "#-#", "parts": {"n1": {"out": "a"}}}]}
    assert (left("10mm", f), left("10-2", f)) == ("", "2")


def check(c, rows):
    out, orows, issues = convert_rows(c, ["k", "v"], rows)
    return verify_before_after(c, ["k", "v"], rows, out, orows, issues)


def test_counts_and_examples():
    v = check(cfg(STAR), [["1", "10kg"], ["2", "10kg"], ["3", "5V"], ["4", ""], ["5", "7"], ["6", "NG1"], ["7", "不明"]])
    assert v["ok"] and verdict(v) == "要確認"
    assert v["summary"]["discarded_cells"] == 3 and v["summary"]["lost_cells"] == 1      # 全部失った値は、欠落だけに数える
    assert v["discarded"] == [{"column": "v", "replaced": False, "count": 3, "distinct": 2, "examples": [
        {"row": 1, "value": "10kg", "discarded": "kg", "count": 2}, {"row": 3, "value": "5V", "discarded": "V", "count": 1}]}]


def test_nothing_is_said_while_the_source_column_stays():
    c = config_from_dict({"schema_version": 1, "field": [{"src": "v", **STAR}]})
    v = check(c, [["1", "10kg"]])
    assert v["discarded"] == [] and verdict(v) == "OK"


def test_replaced_column_counts_too():
    c = config_from_dict({"schema_version": 1, "field": [{"src": "v", "number_only": True, "strip_units": ["*"]}]})
    # 不明 と 10/20 は変換に失敗して元の値のまま残る。7 は何も捨てない
    v = check(c, [["1", "10mm(要注意)"], ["2", "不明"], ["3", "10/20"], ["4", "7"], ["5", "NG1"], ["6", ""]])
    assert v["ok"] and verdict(v) == "要確認" and v["summary"]["lost_cells"] == 0
    assert v["discarded"] == [{"column": "v", "replaced": True, "count": 1, "distinct": 1, "examples": [
        {"row": 1, "value": "10mm(要注意)", "discarded": "mm / 要注意", "count": 1}]}]


def test_replaced_column_with_named_unit_or_a_copy_is_ok():
    named = {"src": "v", "number_only": True, "strip_units": ["mm"]}
    star = {**named, "strip_units": ["*"]}
    assert verdict(check(config_from_dict({"schema_version": 1, "field": [named]}), [["1", "10mm"]])) == "OK"
    assert verdict(check(config_from_dict({"schema_version": 1, "field": [{"src": "v", "to": "mm"}]}), [["1", "1cm"]])) == "OK"
    copy = config_from_dict({"schema_version": 1, "field": [star, {"src": "v", "out": "元の値"}]})
    assert verdict(check(copy, [["1", "10kg"]])) == "OK"            # 別の列に元の値が残っている


def test_unmatched_form_keeps_the_raw_value():
    c = config_from_dict({"schema_version": 1, "field": [{"src": "v", "case": [
        {"pattern": "A{a}-#", "parts": {"a": {"out": "v"}}}, {"pattern": "#mm", "parts": {"n1": {"out": "v"}}}]}]})
    v = check(c, [["1", "A10-2"], ["2", "5mm"], ["3", "不明"]])
    assert [(d["count"], d["examples"][0]["discarded"]) for d in v["discarded"]] == [(1, "A / 2")]


def test_check_and_convert_say_replaced(tmp_path, capsys):
    i, r = tmp_path / "in.csv", tmp_path / "r.toml"
    i.write_text("k,v\n1,20kg\n", encoding="utf-8")
    r.write_text('schema_version = 1\n[[field]]\nsrc = "v"\nnumber_only = true\nstrip_units = ["*"]\n', encoding="utf-8")
    say = "列「v」は、値の一部を捨てて元の列を置き換えています: 1 件（例: '20kg' の 'kg'）"
    for cmd in ("check", "convert"):
        assert main([cmd, str(i), "-c", str(r), "--fail-on", "warn"]) == 0 and say in capsys.readouterr().out


def test_held_and_corrected_values(tmp_path, capsys):
    rep = run(tmp_path, capsys, ["約5kg", "8kgg", "9"], corrections="""schema_version = 1
[[hold]]
column = "v"
value = "約5kg"
reason = "確認中"
[[correct]]
column = "v"
value = "8kgg"
to = "8kg"
reason = "誤記"
""")[2]
    assert rep["verification"]["discarded"][0]["examples"] == [{"row": 2, "value": "8kg", "discarded": "kg", "count": 1}]


def run(tmp_path, capsys, values, args=(), corrections=""):
    (tmp_path / "in.csv").write_text("k,v\n" + "".join(f"{i},{v}\n" for i, v in enumerate(values)), encoding="utf-8")
    (tmp_path / "r.toml").write_text('schema_version = 1\n[[field]]\nsrc = "v"\nout = "a"\ndrop_src = true\n'
                                     'number_only = true\nstrip_units = ["*"]\n', encoding="utf-8")
    if corrections:
        (tmp_path / "r.corrections.toml").write_text(corrections, encoding="utf-8")
    code = main(["convert", str(tmp_path / "in.csv"), "-c", str(tmp_path / "r.toml"), *args])
    return code, capsys.readouterr().out, json.loads((tmp_path / "tenugui_out" / "in_tenugui.json").read_text(encoding="utf-8"))


def test_every_display_says_it_and_exit_codes_stay(tmp_path, capsys):
    say = "列「v」は、値の一部を捨てて元の列も消しています: 1 件（例: '20kg' の 'kg'）"
    for level in ("none", "error", "warn"):
        code, text, rep = run(tmp_path, capsys, ["20kg", "7"], ["--fail-on", level])
        assert code == 0 and say in text and "変換前後チェック: 要確認（違反 0 / 欠落 0 / 一部を捨てた 1）" in text
    assert rep["verification"]["ok"] and rep["verification"]["summary"]["discarded_cells"] == 1
    page = (tmp_path / "tenugui_out" / "in_tenugui.html").read_text(encoding="utf-8")
    assert "<b>要確認</b>" in page and "一部を捨てた値" in page
    assert (tmp_path / "tenugui_out" / "in_tenugui.csv").read_text(encoding="utf-8-sig").split() == ["k,a", "0,20", "1,7"]
    r, i, o = (str(tmp_path / x) for x in ("r.toml", "in.csv", "tenugui_out/in_tenugui.csv"))
    assert main(["check", i, "-c", r, "--fail-on", "warn"]) == 0 and say in capsys.readouterr().out
    assert main(["verify", i, o, "-c", r]) == 0 and say in capsys.readouterr().out


def test_ui_says_it_too(tmp_path, capsys):
    pytest.importorskip("tkinter")
    from tenugui.ui import Model
    run(tmp_path, capsys, ["20kg"])
    m, i, r = Model(), str(tmp_path / "in.csv"), str(tmp_path / "r.toml")
    assert any("20kg" in x and "捨てて" in x for x in m.check(i, r))
    lines = "\n".join(m.convert(i, r, ""))
    assert "変換前後チェック: 要確認（違反 0 / 欠落 0 / 一部を捨てた 1）" in lines and "'20kg' の 'kg'" in lines


def test_mask_shows_only_the_count(tmp_path, capsys):
    run(tmp_path, capsys, ["20kg"])
    main(["convert", str(tmp_path / "in.csv"), "-c", str(tmp_path / "r.toml"), "--mask"])
    text = capsys.readouterr().out
    assert "要確認（一部を捨てた値 1 件）" in text and "kg" not in text


# ---- draft の控え
def test_draft_keeps_the_hand_edited_file(tmp_path, capsys):
    (tmp_path / "in.csv").write_text("k,v\n1,10mm\n2,20mm\n", encoding="utf-8")
    d = tmp_path / "tenugui_out"
    draft = ["draft", str(tmp_path / "in.csv")]
    main(draft)
    main(draft)
    assert "控え" not in capsys.readouterr().out and not list(d.glob("*.bak*"))        # 中身が同じなら増やさない
    for n in (1, 2):
        with open(d / "draft.toml", "a", encoding="utf-8") as f:
            f.write(f"# 手直し{n}\n")
        assert main(draft) == 0
        assert f"前のファイルは控えに残しました → {d.resolve() / f'draft.bak{n}.toml'}" in capsys.readouterr().out
    assert [("手直し1" in (d / f"draft.bak{n}.toml").read_text(encoding="utf-8")) for n in (1, 2)] == [True, False]
    assert "手直し" not in (d / "draft.toml").read_text(encoding="utf-8")


def test_backup_never_overwrites(tmp_path):
    p, taken = tmp_path / "r.toml", tmp_path / "r.bak1.toml"
    p.write_text("a", encoding="utf-8")
    taken.write_text("人のファイル", encoding="utf-8")
    assert keep_previous(p, "b") == tmp_path / "r.bak2.toml"
    assert taken.read_text(encoding="utf-8") == "人のファイル"


def test_unmask_keeps_the_hand_edited_file(tmp_path, capsys):
    rules, out = tmp_path / "ai.toml", tmp_path / "ai_named.toml"
    write_names(tmp_path / "in.csv", {"列1": "外径"})
    names = tmp_path / "tenugui_out" / "in_columns.csv"
    rules.write_bytes('schema_version = 1\r\n[[field]]\r\nsrc = "列1"\r\n'.encode())
    cmd = ["unmask", str(rules), "--names", str(names), "-o", str(out)]
    assert main(cmd) == 0 and main(cmd) == 0
    assert "控え" not in capsys.readouterr().out
    out.write_text("# 手直し\n", encoding="utf-8")
    assert main(cmd) == 0
    bak = tmp_path / "ai_named.bak1.toml"
    assert f"前のファイルは控えに残しました → {bak}" in capsys.readouterr().out
    assert bak.read_text(encoding="utf-8") == "# 手直し\n" and "外径" in out.read_text(encoding="utf-8")


def test_ui_unmask_keeps_it_too(tmp_path):
    pytest.importorskip("tkinter")
    from tenugui.ui import Model
    write_names(tmp_path / "in.csv", {"列1": "外径"})
    rules, out = tmp_path / "ai.toml", tmp_path / "o.toml"
    rules.write_text('schema_version = 1\n[[field]]\nsrc = "列1"\n', encoding="utf-8")
    m, names = Model(), str(tmp_path / "tenugui_out" / "in_columns.csv")
    m.unmask(str(rules), names, str(out))
    assert m.kept is None
    out.write_text("# 手直し\n", encoding="utf-8")
    m.unmask(str(rules), names, str(out))
    assert m.kept == tmp_path / "o.bak1.toml" and m.kept.read_text(encoding="utf-8") == "# 手直し\n"
