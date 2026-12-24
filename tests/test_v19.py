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
