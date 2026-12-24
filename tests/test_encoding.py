"""入力の文字コードの自動判定。黙って文字化けしたまま進まないこと。"""
from __future__ import annotations

import json
import random

import pytest

from tenugui.cli import main
from tenugui.encoding import EncodingUndecided, decode

TEXT = "品番,材質,外径,備考\nA-001,ステンレス,４０ｍｍ,標準～特殊\nA-002,ｽﾃﾝﾚｽ,4cm,検査±済\n"
RULES = 'schema_version = 1\n[[field]]\nsrc = "外径"\nto = "mm"\n'


def convert(tmp_path, data: bytes, capsys, rules=RULES, name="in.csv", *extra):
    (tmp_path / name).write_bytes(data)
    (tmp_path / "r.toml").write_text(rules, encoding="utf-8")
    code = main(["convert", str(tmp_path / name), "-c", str(tmp_path / "r.toml"), "--format", "json", *extra])
    return code, json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("enc, used, how", [
    ("utf-8", "utf-8", "auto"), ("utf-8-sig", "utf-8-sig", "bom"), ("cp932", "cp932", "auto"),
    ("euc_jp", "euc_jp", "auto"), ("utf-16", "utf-16", "bom")])
def test_same_content_gives_the_same_output(tmp_path, capsys, enc, used, how):
    text = TEXT.replace("～", "〜") if enc == "euc_jp" else TEXT              # EUC-JP の ～ は、読むと 〜 になる
    code, j = convert(tmp_path, text.encode(enc), capsys)
    assert code == 0 and j["input_encoding"] == {"encoding": used, "how": how, "notes": []}
    out = (tmp_path / "tenugui_out" / "in_tenugui.csv").read_bytes()
    assert out.replace(b"\r\n", b"\n") == ("\ufeff" + text.replace("４０ｍｍ", "40").replace("4cm", "40")).encode("utf-8")       # 出力はいつも UTF-8（BOM 付き）
    rep = json.loads((tmp_path / "tenugui_out" / "in_tenugui.json").read_text(encoding="utf-8"))
    assert rep["input_encoding"]["encoding"] == used
    assert f"文字コード: {used}" in (tmp_path / "tenugui_out" / "in_tenugui.html").read_text(encoding="utf-8")


def test_ascii_and_newlines(tmp_path):
    for nl in ("\n", "\r\n", "\r"):
        text, info = decode(f"k,a{nl}r1,7mm{nl}".encode())
        assert text == f"k,a{nl}r1,7mm{nl}" and info.encoding == "utf-8"


@pytest.mark.parametrize("ch", ["①", "㎜", "№", "～", "髙", "ｱ"])
def test_windows_characters(ch):
    assert decode(f"品番,外径\n{ch},1\n".encode("cp932"))[0] == f"品番,外径\n{ch},1\n"
    s = f"品番,外径\n{ch},1\n".encode("shift_jis", "ignore")
    assert decode(s, "shift_jis")[1].encoding == "cp932"


def test_shift_jis_is_read_as_cp932_and_says_so(tmp_path, capsys):
    rules = RULES.replace("[[field]]", '[settings]\nencoding_in = "Shift_JIS"\n[[field]]')
    code, j = convert(tmp_path, "品番,外径\n①～,7mm\n".encode("cp932"), capsys, rules)
    assert code == 0 and j["input_encoding"]["encoding"] == "cp932"
    assert "cp932（Windows の Shift_JIS）として読みました" in j["input_encoding"]["notes"][0]
    assert "①～,7" in (tmp_path / "tenugui_out" / "in_tenugui.csv").read_text(encoding="utf-8-sig")


AMBIGUOUS = "品番,外径,材質\n1,7mm,2\n".encode("euc_jp")                    # cp932 でも読めて、ﾉﾊﾈﾖ,ｳｰｷﾂ,ｺ狆ﾁ になる


def test_euc_that_also_reads_as_cp932_is_settled_by_the_rules(tmp_path, capsys):
    assert AMBIGUOUS.decode("cp932").startswith("ﾉﾊﾈﾖ,ｳｰｷﾂ")
    code, j = convert(tmp_path, AMBIGUOUS, capsys)
    assert code == 0 and j["input_encoding"]["encoding"] == "euc_jp" and "列名" in j["input_encoding"]["notes"][0]


def test_undecided_stops_and_shows_both_readings(tmp_path, capsys):
    (tmp_path / "in.csv").write_bytes(AMBIGUOUS)
    for cmd in (["survey", str(tmp_path / "in.csv")], ["draft", str(tmp_path / "in.csv")]):       # ルールがまだ無い
        assert main(cmd) == 2
        err = capsys.readouterr().err
        assert "品番,外径,材質" in err and "ﾉﾊﾈﾖ,ｳｰｷﾂ" in err and 'encoding_in = "euc_jp"' in err
    assert not (tmp_path / "tenugui_out").exists()
    rules = RULES.replace("外径", "別の列")                                  # 列名でも決まらない
    code, j = convert(tmp_path, AMBIGUOUS, capsys, rules)
    assert code == 2 and "決められません" in j["config_errors"][0]["message"]
    fixed = RULES.replace("[[field]]", '[settings]\nencoding_in = "euc_jp"\n[[field]]')
    code, j = convert(tmp_path, AMBIGUOUS, capsys, fixed)
    assert code == 0 and j["input_encoding"]["how"] == "setting"


def test_short_half_width_kana():
    """半角カナだけの短い cp932。UTF-8 でも読めてしまうものは、ルールの列名で見分ける。"""
    for word in ("ｽﾃﾝﾚｽ", "ﾅｯﾄ", "ｱﾙﾐ", "ﾊﾞﾈ"):
        assert decode(f"{word},A\n1,2\n".encode("cp932"))[0].startswith(word)
    data = "ﾂｱ,A\n1,2\n".encode("cp932")                                     # UTF-8 では ± と読める
    assert data.decode("utf-8").startswith("±")
    text, info = decode(data, columns=["ﾂｱ"])
    assert text.startswith("ﾂｱ") and info.encoding == "cp932" and info.notes
    assert decode("±,A\n1,2\n".encode(), columns=["±"])[1].encoding == "utf-8"
    with pytest.raises(EncodingUndecided):
        decode("ﾎﾞﾙﾄ,A\n1,2\n".encode("cp932"))                              # EUC-JP では「涙拂」
    assert decode("ﾎﾞﾙﾄ,A\n1,2\n".encode("cp932"), columns=["ﾎﾞﾙﾄ"])[0].startswith("ﾎﾞﾙﾄ")


def test_never_garbles_silently():
    """どの文字コードでも、正しく読むか止まるかのどちらか。間違って読んだら落ちる。"""
    words = ("外径 内径 長さ 材質 品番 定格電圧 備考 標準型 特殊 公差 ステンレス 検査日 重量 図番 幅 色 赤 済 有 無 良 不可 "
             "± φ ｽﾃﾝﾚｽ ﾎﾞﾙﾄ ﾅｯﾄ 40mm A-001 100V OK").split()
    rng = random.Random(7)
    stopped = {}
    for enc in ("utf-8", "cp932", "euc_jp"):
        for n in (1, 2, 5, 40):
            for _ in range(300):
                text = "\n".join(",".join(rng.choices(words, k=4)) for _ in range(n))
                try:
                    got, _info = decode(text.encode(enc))
                except EncodingUndecided:
                    stopped[(enc, n)] = stopped.get((enc, n), 0) + 1
                else:
                    assert got == text, (enc, got)
    assert not [k for k in stopped if k[0] == "utf-8" or k[1] == 40]         # UTF-8 と、普通の長さのファイルでは止まらない


@pytest.mark.parametrize("data, needle", [
    (b"PK\x03\x04\x14\x00", "Excel ファイル"), (b"\xd0\xcf\x11\xe0\xa1\xb1", "Excel ファイル"),
    ("k,a\n".encode("utf-16-le"), "utf-16-le"), ("品番\n".encode() + "外径\n".encode("cp932"), "混ざっています"),
    (("品番,備考\n" * 50).encode()[:-4] + b"\x00"[:0] + b"\xe5\n", "混ざっています"), (b"a,\xff\xfe\n", "どれでも読めない"),
    (b"\xef\xbb\xbf" + "外径\n".encode("cp932"), "先頭の印は UTF-8")])
def test_unreadable_files_say_why(data, needle):
    with pytest.raises(EncodingUndecided, match=needle):
        decode(data)


def test_wrong_setting_says_how_to_fix(tmp_path, capsys):
    rules = RULES.replace("[[field]]", '[settings]\nencoding_in = "utf-8"\n[[field]]')
    code, j = convert(tmp_path, TEXT.encode("cp932"), capsys, rules)
    assert code == 2 and "encoding_in を消すと" in j["config_errors"][0]["message"]


def test_folder_with_mixed_encodings(tmp_path, capsys):
    d = tmp_path / "in"
    d.mkdir()
    for enc in ("utf-8", "cp932", "euc_jp", "utf-8-sig"):
        (d / f"{enc}.csv").write_bytes(TEXT.replace("～", "").encode(enc))
    (d / "zz.csv").write_bytes("何,か\n1,2\n".encode("euc_jp"))                # 決められないファイルだけ飛ばして、残りは続ける
    (tmp_path / "r.toml").write_text(RULES, encoding="utf-8")
    assert main(["convert", str(d), "-c", str(tmp_path / "r.toml"), "--format", "json"]) == 2
    res = {r["input"].replace("\\", "/").rsplit("/", 1)[-1]: r for r in json.loads(capsys.readouterr().out)["results"]}
    assert {k: r["input_encoding"]["encoding"] for k, r in res.items() if "input_encoding" in r} == {
        "utf-8.csv": "utf-8", "cp932.csv": "cp932", "euc_jp.csv": "euc_jp", "utf-8-sig.csv": "utf-8-sig"}
    assert "決められません" in res["zz.csv"]["input_problems"][0]
    assert len({(d / "tenugui_out" / f"{e}_tenugui.csv").read_bytes() for e in ("utf-8", "cp932", "euc_jp", "utf-8-sig")}) == 1


def test_every_command_reads_the_same_way(tmp_path, capsys):
    p, r = tmp_path / "in.csv", tmp_path / "r.toml"
    p.write_bytes(TEXT.encode("cp932"))
    r.write_text(RULES, encoding="utf-8")
    assert main(["convert", str(p), "-c", str(r)]) == 0
    assert capsys.readouterr().out.startswith("文字コード: cp932（Shift_JIS）（自動判定）\n")
    out = str(tmp_path / "tenugui_out" / "in_tenugui.csv")
    for cmd in (["check", "-c", str(r), str(p)], ["survey", str(p)], ["survey", str(p), "-k", "材質"], ["suggest", str(p), "-c", str(r)],
                ["verify", str(p), out, "-c", str(r)]):
        assert main([*cmd, "--format", "json"]) == 0, cmd
        assert json.loads(capsys.readouterr().out)["input_encoding"]["encoding"] == "cp932", cmd
    for cmd in (["draft", str(p), "--stdout"], ["impact", str(p), "-c", str(r), "--base", str(r)],
                ["glossary", "-c", str(r), str(p), "--format", "csv"], ["lock", str(p), "-c", str(r)]):
        assert main(cmd) == 0
        got = capsys.readouterr()
        assert "cp932" in got.err and "文字コード" not in got.out                # 標準出力は結果だけ
