"""実データを外に出さないための機能: 伏せた集計・列名を戻す・出力フォルダの .gitignore・下書きの冒頭。"""
import csv
import json
import random
import shutil
import subprocess
import tomllib

import pytest

from tenugui import cli
from tenugui.core import ConfigError, shape_of
from tenugui.mask import example_of, mask_shape, read_names, unmask_toml, write_names
from tenugui.units import UnitTable

SECRETS = ["HX", "hx", "ZQ特", "極秘", "見本", "株式会社", "秘密", "得意先", "型式", "鈴木", "ステンレス", "2040", "12500", "9,800"]
CSV = ("型式,得意先,担当,単価,外径\nHX-2040A,極秘工業株式会社,鈴木,12500円,40mm\nHX-2041B,極秘工業㈱,鈴木,\"9,800円\",4cm\n"
       "hx-2040a,見本電機,,¥12500,40\nZQ特-7,見本電機,秘密,ステンレス,約40mm\n")


@pytest.fixture
def work(tmp_path):
    (tmp_path / "秘密の案件.csv").write_text(CSV, encoding="utf-8")
    return tmp_path


def run(capsys, *a):
    code = cli.main([str(x) for x in a])
    o = capsys.readouterr()
    return code, o.out, o.err


@pytest.mark.parametrize("opts", [[], ["--all"], ["--all", "--format", "json"], ["-k", "列1", "-k", "列2"], ["-k", "列3", "--format", "json"]])
def test_masked_survey_shows_no_real_value_or_name(work, capsys, opts):
    code, out, err = run(capsys, "survey", work / "秘密の案件.csv", "--mask", *opts)
    assert code == 0 and "列" in out
    for s in SECRETS:
        assert s not in out + err, s


def test_masked_export_and_names_file(work, capsys):
    code, _, _ = run(capsys, "survey", work / "秘密の案件.csv", "--mask", "--all", "-o", work / "masked.csv")
    text = (work / "masked.csv").read_text(encoding="utf-8-sig")
    assert code == 0 and "〈英大2〉-#〈英大1〉" in text and not any(s in text for s in SECRETS)
    names = read_names(work / "tenugui_out" / "秘密の案件_columns.csv")
    assert names == {"列1": "型式", "列2": "得意先", "列3": "担当", "列4": "単価", "列5": "外径"}


def test_masked_errors_do_not_leak(work, capsys):
    p = work / "秘密の案件.csv"
    code, out, err = run(capsys, "survey", p, "--mask", "-k", "型")
    assert code == 2 and "型式" not in out + err
    (work / "e.csv").write_bytes("品番,len\n1,40mm\n".encode("euc_jp"))           # 文字コードが決まらず、普段は見出しを出して止まる
    code, out, err = run(capsys, "survey", work / "e.csv", "--mask")
    assert code == 2 and "品番" not in out + err and "len" not in out + err


def test_show_reveals_only_the_chosen_column(work, capsys):
    _, out, _ = run(capsys, "survey", work / "秘密の案件.csv", "--mask", "--show", "外径", "--format", "json")
    d = json.loads(out)
    c = next(c for c in d["columns"] if c["column"] == "外径")
    assert c["masked"] is False and "40mm" in str(c["shapes"])
    assert not any(s in out for s in SECRETS)
    code, _, err = run(capsys, "survey", work / "秘密の案件.csv", "--show", "外径")
    assert code == 2 and "--mask" in err


@pytest.mark.parametrize("value, masked", [
    ("40mm", "#mm"), ("4 cm", "# cm"), ("約40mm", "約#mm"), ("25℃", "#°C"), ("3kA/m", "#kA/m"), ("2.5A", "#A"),
    ("10±0.5V", "#±#V"), ("40x30mm", "#x#mm"), ("40mmx30mm", "#mmx#mm"), ("φ10", "φ#"), ("なし", "なし"), ("-", "-"),
    ("HX-2040A", "〈英大2〉-#〈英大1〉"), ("ABV", "〈英大3〉"), ("外径40mm", "〈漢2〉#mm"), ("有限会社なし", "〈漢4〉なし"),
    ("SUS304", "〈英大3〉#"), ("sus304", "〈英小3〉#"), ("あ" * 30, "〈ひら10+〉"), ("ＨＸ１", "〈英大2〉#")])
def test_mask_shape(value, masked):
    assert mask_shape(shape_of(value), UnitTable()) == masked


def test_no_letter_survives_unless_it_is_a_unit_or_common_word():
    rnd, u = random.Random(1), UnitTable()
    chars = "QJZ架空秘密ひみつカナ데이터éß-_/ 12.()"          # 単位にも一般的な語にもならない文字
    for _ in range(20000):
        v = "".join(rnd.choice(chars) for _ in range(rnd.randint(1, 12)))
        m = mask_shape(shape_of(v), u)
        rest = "".join(p.split("〉")[-1] for p in m.split("〈"))
        assert not any(ch.isalnum() for ch in rest), (v, m)
        assert "#" not in example_of(m, False)


def test_names_file_is_not_overwritten_by_a_different_one(tmp_path):
    a = write_names(tmp_path / "x.csv", {"列1": "甲"})
    assert write_names(tmp_path / "x.csv", {"列1": "甲"}) == a
    b = write_names(tmp_path / "x.csv", {"列1": "乙"})
    assert b != a and read_names(a) == {"列1": "甲"} and read_names(b) == {"列1": "乙"}


def test_unmask_round_trip(work, capsys):
    run(capsys, "survey", work / "秘密の案件.csv", "--mask")
    (work / "ai.toml").write_text(
        'schema_version = 1\n# 列5 は長さ\n[synonyms."列2"]\n"A" = []\n[[field]]\nsrc = "列5"\npattern = "約#mm"\n'
        'parts = { n1 = { out = "列5_値" } }\n', encoding="utf-8")
    code, out, err = run(capsys, "unmask", work / "ai.toml", "--names", work / "tenugui_out" / "秘密の案件_columns.csv")
    text = (work / "tenugui_out" / "ai_named.toml").read_text(encoding="utf-8")
    d = tomllib.loads(text)
    assert code == 0 and "列5" not in text and "# 外径 は長さ" in text
    assert d["field"][0]["src"] == "外径" and "得意先" in d["synonyms"] and "外径_値" in text


def test_unmask_special_names_and_mistakes():
    names = {"列1": 'a"b\\c', "列10": "改\n行", "列2": "列1"}
    new, used = unmask_toml('x = ["列1", "列10", "列2_min", "系列1"]\n', names)
    assert tomllib.loads(new)["x"] == ['a"b\\c', "改\n行", "列1_min", "系列1"] and used == ["列1", "列2", "列10"]
    with pytest.raises(ConfigError, match="手で直して"):
        unmask_toml("x = '列1'\n", names)
    with pytest.raises(ConfigError, match="列3"):
        unmask_toml('x = "列3"\n', names)


def test_out_dir_gets_gitignore_only_when_it_is_ours(work, capsys):
    (work / "r.toml").write_text('schema_version = 1\n[[field]]\nsrc = "外径"\nto = "mm"\ndefault_unit = "mm"\n', encoding="utf-8")
    run(capsys, "convert", work / "秘密の案件.csv", "-c", work / "r.toml")
    ig = work / "tenugui_out" / ".gitignore"
    assert "\n*\n" in ig.read_text(encoding="utf-8")
    ig.write_text("mine\n", encoding="utf-8")
    run(capsys, "convert", work / "秘密の案件.csv", "-c", work / "r.toml", "--out-dir", work / "other")
    run(capsys, "convert", work / "秘密の案件.csv", "-c", work / "r.toml")
    assert ig.read_text(encoding="utf-8") == "mine\n" and not (work / "other" / ".gitignore").exists()


@pytest.mark.parametrize("cmd", [["draft"], ["survey", "--mask"]])
def test_git_add_does_not_pick_up_out_dir(work, capsys, cmd):
    assert shutil.which("git")
    run(capsys, cmd[0], work / "秘密の案件.csv", *cmd[1:])
    subprocess.run(["git", "init", "-q"], cwd=work, check=True)
    subprocess.run(["git", "add", "-A"], cwd=work, check=True)
    got = subprocess.run(["git", "ls-files"], cwd=work, capture_output=True, encoding="utf-8", check=True).stdout
    assert "tenugui_out" not in got and got.strip()


def test_draft_index_has_no_real_values(work, capsys):
    _, out, _ = run(capsys, "draft", work / "秘密の案件.csv", "--stdout")
    head = out.split("schema_version")[0]
    assert "得意先: ルールなし" in head and "実際のデータの値" in head
    for v in ("極秘工業", "見本電機", "鈴木", "HX-", "12500", "ZQ"):
        assert v not in head, v
