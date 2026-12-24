"""渡すときに余分なものが入らないこと: レポートの場所・convert --mask・渡す用のレポート。"""
import json

import pytest

from tenugui import cli
from tenugui.report import file_name, without_folders

RULES = ('schema_version = 1\n[synonyms.z]\n"鉄" = []\n[codes]\nCU101 = { meaning = "極秘の手順" }\n'
         '[[field]]\nsrc = "外径"\nto = "mm"\n[[field]]\nsrc = "材質"\nsynonyms = "z"\n'
         '[[field]]\nsrc = "電圧"\nto = "V"\ndefault_unit = "V"\n')
CSV = "型式,外径,材質,電圧,得意先\nHX-1,約40mm,鉄,100V,見本電機\nHX-2,4cm,ニッケル鋼,5,見本電機\nHX-3,秘密,鉄,100V,無事商事\n"
SECRETS = ("HX", "外径", "材質", "電圧", "型式", "得意先", "見本", "ニッケル", "秘密", "極秘", "無事", "山田", "案件")


@pytest.fixture
def work(tmp_path):
    d = tmp_path / "山田太郎" / "案件X"
    d.mkdir(parents=True)
    (d / "秘密.csv").write_text(CSV, encoding="utf-8")
    (d / "r.toml").write_text(RULES, encoding="utf-8")
    return d


def run(capsys, *a):
    code = cli.main([str(x) for x in a])
    o = capsys.readouterr()
    return code, o.out, o.err


def test_reports_do_not_contain_folders(work, capsys, monkeypatch):
    args = ["convert", work / "秘密.csv", "-c", work / "r.toml", "--detail-files", "--plain-html", f"--out-dir={work / 'o'}"]
    (work / "r.corrections.toml").write_text(
        'schema_version = 1\n[[hold]]\ncolumn = "外径"\nvalue = "秘密"\nreason = "確認中"\n', encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["tenugui", *map(str, args)])
    code, out, _ = run(capsys, *args)
    files = [p for p in (work / "o").iterdir() if p.is_file()]
    assert code == 0 and len(files) >= 6
    for p in files:
        text = p.read_text(encoding="utf-8-sig")
        assert "山田太郎" not in text and "案件X" not in text, p.name
    rep = json.loads((work / "o" / "秘密_tenugui.json").read_text(encoding="utf-8"))
    assert rep["input"] == "秘密.csv" and rep["config"] == "r.toml" and rep["files"]["output"] == "秘密_tenugui.csv"
    assert rep["command"].startswith("tenugui convert 秘密.csv -c r.toml") and rep["command"].endswith("--out-dir=o")
    assert str(work) in out                                      # 手元の画面には、今までどおり場所を出す


@pytest.mark.parametrize("args, want", [
    ([r"C:\Users\山田\a b.csv", "-c", "../x/r.toml"], "a b.csv -c r.toml"), ([r"--out-dir=D:\案件\o"], "--out-dir=o"),
    (["a.csv", "--fail-on", "error"], "a.csv --fail-on error"), (["/x/y/"], "y"), (["/"], "…")])
def test_without_folders(args, want):
    assert without_folders(args) == want
    assert file_name(r"C:\a\b.csv") == "b.csv" and file_name("") == ""


@pytest.mark.parametrize("fmt", ["text", "json"])
def test_convert_mask_prints_no_value(work, capsys, fmt):
    code, out, err = run(capsys, "convert", work / "秘密.csv", "-c", work / "r.toml", "--mask", "--format", fmt)
    assert code == 0 and "C101" in out and "約#mm" in out and "C121" in out
    for s in SECRETS:
        assert s not in out + err, s
    assert "見本電機" in (work / "tenugui_out" / "秘密_tenugui.csv").read_text(encoding="utf-8-sig")    # 結果はふだんどおり
    assert (work / "tenugui_out" / "秘密_columns.csv").exists()


def test_convert_mask_counts_match(work, capsys):
    _, plain, _ = run(capsys, "convert", work / "秘密.csv", "-c", work / "r.toml", "--format", "json")
    _, masked, _ = run(capsys, "convert", work / "秘密.csv", "-c", work / "r.toml", "--format", "json", "--mask")
    p, m = json.loads(plain), json.loads(masked)["results"][0]
    assert m["counts"] == p["counts"] and m["rows"] == 3
    assert sum(g["count"] for g in m["issue_groups"]) == sum(p["counts"].values())
    assert run(capsys, "convert", work / "秘密.csv", "-c", work / "r.toml", "--mask", "--fail-on", "error")[0] == 1


@pytest.mark.parametrize("rules", ['schema_version = 1\n[[field]]\nsrc = "得意"\nto = "mm"\n', "壊れた 極秘", None])
def test_convert_mask_errors_do_not_leak(work, capsys, rules):
    p = work / "bad.toml"
    if rules:
        p.write_text(rules, encoding="utf-8")
    for fmt in ("text", "json"):
        code, out, err = run(capsys, "convert", work / "秘密.csv", "-c", p, "--mask", "--format", fmt)
        assert code == 2 and "--mask を付けずに" in out + err
        for s in SECRETS:
            assert s not in out + err, s


def test_convert_mask_folder(work, capsys):
    (work / "b.csv").write_text("関係ない\n1\n", encoding="utf-8")
    code, out, err = run(capsys, "convert", work, "-c", work / "r.toml", "--mask")
    assert code == 2 and "入力1" in out and "入力2" in out and not any(s in out + err for s in SECRETS)


def test_share_files(work, capsys):
    a, b = work / "問題.html", work / "伏せ.html"
    run(capsys, "convert", work / "秘密.csv", "-c", work / "r.toml", "--share-issues", a, "--share-masked", b)
    issues, masked = a.read_text(encoding="utf-8"), b.read_text(encoding="utf-8")
    assert "約40mm" in issues and "ニッケル鋼" in issues
    assert not any(s in issues for s in ("見本電機", "無事商事", "4cm", "100V", "山田", "秘密.csv"))        # 問題の無い値と場所は入れない
    assert "約#mm" in masked and not any(s in masked for s in SECRETS)
    assert "<!--" not in issues + masked and "<script" not in issues + masked


def test_share_does_not_overwrite(work, capsys):
    c = ["convert", work / "秘密.csv", "-c", work / "r.toml"]
    for bad in (work / "秘密.csv", work / "r.toml", work / "tenugui_out" / "秘密_tenugui.html"):
        assert run(capsys, *c, "--share-issues", bad)[0] == 2
    assert (work / "r.toml").read_text(encoding="utf-8") == RULES
    assert run(capsys, *c, "--share-issues", work / "x.html", "--share-masked", work / "x.html")[0] == 2


def test_html_is_escaped(work, capsys):
    (work / "e.csv").write_text("型式,外径,材質,電圧\n<b>k,<script>x</script>,鉄,1V\n", encoding="utf-8")
    run(capsys, "convert", work / "e.csv", "-c", work / "r.toml", "--share-issues", work / "s.html")
    assert "<script" not in (work / "s.html").read_text(encoding="utf-8")
