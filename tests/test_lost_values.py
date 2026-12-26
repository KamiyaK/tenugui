"""元の列を消す設定で変換に失敗した値を、「欠落なし・OK」と言わないこと。"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tenugui.analysis import verdict
from tenugui.cli import main

ROOT = Path(__file__).resolve().parent.parent
RULE = '''schema_version = 1
[settings]
null_values = ["-"]
[[field]]
src = "v"
out = "mm"
drop_src = DROP
number_only = true
strip_units = ["mm"]
'''


def convert(tmp_path, capsys, rows, drop=True, args=(), corrections=""):
    (tmp_path / "in.csv").write_text("k,v\n" + "".join(f"{i},{v}\n" for i, v in enumerate(rows)), encoding="utf-8")
    (tmp_path / "r.toml").write_text(RULE.replace("DROP", "true" if drop else "false"), encoding="utf-8")
    if corrections:
        (tmp_path / "r.corrections.toml").write_text(corrections, encoding="utf-8")
    code = main(["convert", str(tmp_path / "in.csv"), "-c", str(tmp_path / "r.toml"), *args])
    text = capsys.readouterr().out
    rep = json.loads((tmp_path / "tenugui_out" / "in_tenugui.json").read_text(encoding="utf-8"))
    return code, text, rep


def test_failed_values_in_a_dropped_column_are_lost(tmp_path, capsys):
    code, text, rep = convert(tmp_path, capsys, ["10mm", "約5mm", "不明", "", "-"])
    s = rep["verification"]["summary"]
    assert s["lost_cells"] == 2 == rep["counts"]["error"]          # 空欄と null_values は欠落ではない
    assert "変換前後チェック: 要確認（違反 0 / 欠落 2）" in text and "チェック: OK" not in text
    assert code == 0 and rep["verification"]["ok"]                 # 既定の終了コードと ok の意味は変えない
    assert "<b>要確認</b>" in (tmp_path / "tenugui_out" / "in_tenugui.html").read_text(encoding="utf-8")
    out = (tmp_path / "tenugui_out" / "in_tenugui.csv").read_text(encoding="utf-8-sig")
    assert out.split() == ["k,mm", "0,10", "1,", "2,", "3,", "4,"]


def test_nothing_is_lost_when_the_source_column_stays(tmp_path, capsys):
    _, text, rep = convert(tmp_path, capsys, ["10mm", "約5mm"], drop=False)
    assert rep["counts"]["error"] == 1 and rep["verification"]["summary"]["lost_cells"] == 0
    assert "変換前後チェック: OK" in text


def test_all_converted_is_ok(tmp_path, capsys):
    _, text, rep = convert(tmp_path, capsys, ["10mm", "5mm"])
    assert rep["verification"]["summary"]["lost_cells"] == 0 and "変換前後チェック: OK" in text


def test_held_values_are_counted_as_held_not_lost(tmp_path, capsys):
    _, _, rep = convert(tmp_path, capsys, ["10mm", "約5mm"],
                        corrections='schema_version = 1\n[[hold]]\ncolumn = "v"\nvalue = "約5mm"\nreason = "確認中"\n')
    assert rep["provenance"]["counts"]["hold"] == 1 and rep["verification"]["summary"]["lost_cells"] == 0


@pytest.mark.parametrize("fail_on, code", [("none", 0), ("error", 1), ("warn", 1)])
def test_exit_code_follows_fail_on(tmp_path, capsys, fail_on, code):
    assert convert(tmp_path, capsys, ["約5mm"], args=["--fail-on", fail_on])[0] == code


def test_verify_and_mask_do_not_say_ok(tmp_path, capsys):
    convert(tmp_path, capsys, ["約5mm"])
    r, i, o = (str(tmp_path / x) for x in ("r.toml", "in.csv", "tenugui_out/in_tenugui.csv"))
    main(["verify", i, o, "-c", r])
    assert "変換前後チェック: 要確認" in capsys.readouterr().out
    main(["convert", i, "-c", r, "--mask"])
    assert "変換前後チェック 要確認" in capsys.readouterr().out


def test_verdict():
    assert [verdict({"ok": ok, "lost_cells": n}) for ok, n in ((True, 0), (True, 1), (False, 0), (False, 1))] \
        == ["OK", "要確認", "NG", "NG"]


def test_gitignore_keeps_samples_and_blocks_other_tables():
    """サンプルは1つずつ例外にする。例外に書き忘れたサンプルや、外れない表のファイルに気づくため。"""
    def git(*a):
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    assert git("ls-files", "-ci", "--exclude-standard").stdout == ""
    for p in ("real.csv", "examples/real.csv", "tests/chozu_pipeline/real.xlsx", "a/b.xlsm"):
        assert git("check-ignore", p).returncode == 0, p
