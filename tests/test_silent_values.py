"""間違った数値を黙って出さないこと: % の許容差・単位の混在・下書き。"""
import random
import tomllib
from decimal import Decimal

import pytest

from tenugui.analysis import draft_toml, lint
from tenugui.core import config_from_dict, convert_rows


def conv(toml, values):
    cfg = config_from_dict({"schema_version": 1, **tomllib.loads(toml)})
    cols, out, iss = convert_rows(cfg, ["k", "x"], [[str(n), v] for n, v in enumerate(values, 1)])
    codes = {}
    for i in iss:
        codes.setdefault(i.row, set()).add(i.code)
    return [dict(zip(cols, r)) for r in out], codes, cfg


def draft(values):
    text = draft_toml(config_from_dict({"schema_version": 1}), ["k", "x"], [[str(n), v] for n, v in enumerate(values, 1)])
    return (*conv(text.replace("schema_version = 1", ""), values)[:2], text)


def units_of(text):
    """出力列 -> 数値の単位（to）。"""
    cfg = config_from_dict(tomllib.loads(text))
    return {f.out: {p.to for p in (f.alts.values() if f.case_rx else [f])} for f in cfg.fields}


BARE = '[[field]]\nsrc = "x"\npreset = "tolerance"\nparts = { nom = "n", tol = "t", hi = "h", lo = "l" }'


@pytest.mark.parametrize("value", ["200±10%V", "200V±10%", "1,000±10%V", "200 V ± 10 %", "200V+10/-5%"])
def test_percent_tolerance_stops(value):
    rows, codes, _ = conv(BARE, [value])
    assert codes == {1: {"C103"}} and rows[0]["t"] == rows[0]["h"] == rows[0]["l"] == ""


def test_percent_without_a_base_unit_is_a_warning_and_to_silences_it():
    rows, codes, _ = conv(BARE, ["200±10%"])
    assert (rows[0]["n"], rows[0]["t"]) == ("200", "10") and codes == {1: {"C132"}}
    rows, codes, _ = conv('[[field]]\nsrc = "x"\npreset = "tolerance"\neach = { to = "%" }\nparts = { nom = "n", tol = "t" }', ["50±5%"])
    assert (rows[0]["n"], rows[0]["t"], codes) == ("50", "5", {})
    assert conv(BARE, ["50%±5%"])[1] == {} and conv(BARE, ["100±5V"])[1] == {}


def test_discarding_any_unit_does_not_hide_percent():
    t = '[[field]]\nsrc = "x"\npreset = "tolerance"\neach = { number_only = true, strip_units = [%s] }\nparts = { nom = "n", tol = "t" }'
    assert conv(t % '"*"', ["200±10%V"])[1] == {1: {"C103"}}
    assert conv(t % '"V", "%"', ["200V±10%"])[1] == {}              # % を捨ててよいと書いてある


CASES = ('[[field]]\nsrc = "x"\n[[field.case]]\npattern = "#±#V"\nparts = { n1 = "n", n2 = "t" }\n'
         '[[field.case]]\npattern = "#V±#%"\nparts = { n1 = "n", n2 = "t" }\n[[field.case]]\npattern = "#kV"\nparts = { n1 = "n" }')


def test_mixed_units_in_one_output_column_are_reported():
    rows, codes, cfg = conv(CASES, ["100±5V", "100±5V", "200V±10%", "1kV"])
    assert codes == {3: {"C132"}, 4: {"C132"}} and rows[3]["n"] == "1"
    assert [w["code"] for w in lint(cfg)] == ["L602"]
    assert conv(BARE, ["100±5V", "110±5V", "1kV", "100"])[1] == {3: {"C132"}}
    assert conv('[[field]]\nsrc = "x"\npreset = "range"\nparts = { lo = "a", hi = "b" }', ["1~2V", "3~4V", "1~2kV"])[1] == {3: {"C132"}}
    assert conv(CASES.replace('n1 = "n"', 'n1 = { out = "n", to = "V" }'), ["100±5V", "100±5V", "1kV"])[1] == {}


def test_recipe_for_percent_tolerance():
    rows, codes, cfg = conv(
        '[[field]]\nsrc = "x"\n[[field.case]]\npattern = "#±#%V"\nparts = { n1 = { out = "n", number_only = true, strip_units = ["%V"] }, '
        'n2 = { out = "p", number_only = true, strip_units = ["%V"] } }\n'
        '[[derive]]\nout = "t"\nexpr = "v * p / 100"\nvars = { v = "n", p = "p" }\nunit = "V"', ["200±10%V"])
    assert rows[0]["p"] == "10" and lint(cfg) == [] and codes == {} and (rows[0]["n"], rows[0]["t"]) == ("200", "20")


def test_minus_is_not_a_hyphen_in_synonyms():
    rows, codes, _ = conv('[synonyms.s]\n"5" = []\n"SUS304" = []\n[[field]]\nsrc = "x"\nsynonyms = "s"', ["5", "-5", "SUS-304", "- 5"])
    assert [r["x"] for r in rows] == ["5", "-5", "SUS304", "- 5"] and set(codes) == {2, 4}


# ---- 下書き
@pytest.mark.parametrize("values, row, allowed", [
    (["100±5V", "200±10V", "1OO±5V"], 2, {"5"}),
    (["100±5V", "200±10V", "200±10%V"], 2, {"200"}),
    (["40mm±1mm", "50mm±2mm", "1.5e2mm"], 2, {"150"}),
    (["1±0.1", "1,000,000", "2±0.1"], 1, {"1000000"}),
    (["10mm", "4cm", "10mm±1mm", "0.04m"], 1, {"40"}),
    (["10mm", "4cm", "10mm±1mm", "0.04m"], 3, {"40"})])
def test_draft_reads_it_right_or_reports_it(values, row, allowed):
    rows, codes, _ = draft(values)
    got = {v for c, v in rows[row].items() if c not in ("k", "x") and v}
    assert got <= allowed and (got or codes.get(row + 1)), (got, codes)


def test_draft_does_not_merge_numbers_as_spellings():
    vals = ["1,000,000", "1,200", "20", "1,000", "-5", "5", "500"]
    rows, codes, text = draft(vals)
    assert [r["x"] for r in rows] == vals and "synonyms" not in text
    rows, _, _ = draft([*vals, "ステンレス", "ステンレス鋼"])
    assert [r["x"] for r in rows][:7] == vals


def test_draft_shows_examples_instead_of_no_problem():
    _, _, text = draft(["100±5V", "200±10V", "0.1kV"])
    assert "問題なし" not in text and "# 変換例: 100±5V → " in text and "=100, " in text


UNITS = {"mm": 1, "cm": 10, "m": 1000}


def test_draft_never_gives_a_wrong_number_silently():
    """正解の分かっている値をいろいろな書き方で作り、下書きのまま変換する。報告の無い行の数値は、すべて正解のどれかであること。"""
    wrong = []
    for seed in range(500):
        rnd = random.Random(seed)
        vals, truth = [], []
        base = "mm" if rnd.random() < 0.6 else rnd.choice(list(UNITS))
        for _ in range(rnd.randint(4, 14)):
            n, t = rnd.choice([10, 25, 40, 120, 1200, 1500000]), rnd.choice([1, 2, 5])
            u = base if rnd.random() < 0.7 else rnd.choice(list(UNITS))
            f = UNITS[u]
            style = rnd.choice(["n", "n", "tol", "tol", "tol2", "comma", "exp", "pct", "pctu", "ocr", "range", "pm"])
            text, ok = {
                "n": (f"{n}{u}", {n * f}), "tol": (f"{n}±{t}{u}", {n * f, t * f}), "tol2": (f"{n}{u}±{t}{u}", {n * f, t * f}),
                "comma": (f"{n:,}{u}", {n * f}), "exp": (f"{t}e2{u}", {t * 100 * f}), "pct": (f"{n}{u}±{t}%", {n * f}),
                "pctu": (f"{n}±{t}%{u}", {n * f}), "ocr": (f"{str(n).replace('0', 'O', 1)}±{t}{u}", {t * f}),
                "range": (f"{n}~{n + 5}{u}", {n * f, (n + 5) * f}), "pm": (f"±{t}{u}", {t * f}),
            }[style]
            if style == "ocr" and "0" not in str(n):
                ok = {n * f, t * f}
            vals.append(text)
            truth.append(ok)
        rows, codes, text = draft(vals)
        to = units_of(text)
        for k, r in enumerate(rows):
            if codes.get(k + 1):
                continue
            for c, v in r.items():
                if c == "k" or not v or v == vals[k]:
                    continue
                (u,) = to[c]                                  # 1つの列の中で単位がそろっている
                if u == "%":
                    ok = f"±{v}%" in vals[k]                  # 割合の列なら、書いてある割合そのもの
                else:
                    ok = u is not None and Decimal(v) * UNITS[u] in truth[k]
                if not ok:
                    wrong.append((seed, vals[k], c, v, u))
    assert wrong == []


# ---- 別のものをまとめない
def test_draft_keeps_different_things_apart():
    vals = ["ケース/端子", "ケース/端子/ゴム脚", "ケース/端子(大)/ゴム脚/配線", "端子/ケース", "上ケース", "ケース", "A材", "A材+B材",
            "右カバー組立", "左カバー組立", "サイドパネル", "ガイドパネル", "ステンレス", "ステンレス鋼"]
    rows, codes, text = draft(vals)
    assert [r["x"] for r in rows] == vals and codes == {}
    assert "'ステンレス鋼' と 'ステンレス'" in text                      # 決めるのは人。候補としては見せる
    assert not any("ゴム脚" in ln for ln in text.splitlines() if "同じものか確認（" in ln)


def test_draft_still_merges_spelling_differences():
    vals = ["ヒーター", "ヒーター", "ヒータ", "ケース/端子", "ケース/端子", "ケース、端子", "ｹｰｽ / 端子", "SUS304", "sus-304"]
    rows, codes, text = draft(vals)
    assert [r["x"] for r in rows] == ["ヒーター"] * 3 + ["ケース/端子"] * 4 + ["SUS304"] * 2 and codes == {}
    assert "要確認・長音や区切りの違い" in text


def test_separator_between_digits_is_kept():
    vals = ["A1-2"] * 5 + ["A12"] * 5 + ["B7"] * 10
    rows, _, _ = draft(vals)
    assert [r["x"] for r in rows] == vals
    rows, codes, _ = conv('[synonyms.s]\n"A12" = []\n"SUS304" = []\n"P-1-2" = []\n[[field]]\nsrc = "x"\nsynonyms = "s"',
                          ["A1-2", "a 12", "SUS 304", "p1 2"])
    assert [r["x"] for r in rows] == ["A1-2", "A12", "SUS304", "P-1-2"] and codes == {1: {"C121"}}


def test_draft_only_rewrites_spelling():
    """語をいろいろ組み合わせた一覧を下書きのまま変換しても、項目の数と中身は変わらない。"""
    words = ["ケース", "端子", "ゴム脚", "上ケース", "端子(大)", "ヒーター", "配線", "A1-2", "A12", "SUS304", "SUS304L"]
    norm = lambda v: [w.strip().upper().replace("ヒータ", "ヒーター").replace("ヒーターー", "ヒーター")
                      for w in v.replace("、", "/").split("/")]
    for seed in range(300):
        rnd = random.Random(seed)
        vals = [rnd.choice(["/", " / ", "、"]).join(rnd.sample(words, rnd.randint(1, 3))) for _ in range(rnd.randint(3, 25))]
        vals = [v.replace("ヒーター", "ヒータ") if rnd.random() < 0.3 else v.lower() if rnd.random() < 0.2 else v for v in vals]
        rows, _, text = draft(vals)
        if "synonyms" in text:
            assert [norm(r["x"]) for r in rows] == [norm(v) for v in vals], (seed, vals)
