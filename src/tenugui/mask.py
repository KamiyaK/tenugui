"""伏せた集計: 実際の値と列名を出さずに、値の形と件数だけを出す（survey --mask）。

「形」（数値を # にしたもの）は文字をそのまま残すので、型番や会社名が見えてしまう。ここでは、単位・記号・
ごく一般的な語だけを残し、ほかの文字は 種類と文字数（〈英大2〉〈漢4〉）にする。例は実際の値ではなく、形から作る。
"""
from __future__ import annotations

import csv
import json
import re
import tomllib
import unicodedata
from collections import Counter
from pathlib import Path

from .analysis import synonym_candidates
from .core import Config, ConfigError, _is_reserved, is_ignored_column, shape_of, uniquify
from .outdir import default_out_dir, make_out_dir
from .units import UnitTable, normalize_text

# そのまま見せる語。どの会社のデータにも出てくる、意味の判断に要る語だけ。語の全体が一致したときだけ残す
COMMON_WORDS = frozenset("約 以上 以下 未満 超 最大 最小 上限 下限 平均 各 計 合計 なし 無し 無 あり 有り 有 未定 不明 "
                         "同上 円 個 本 枚 回 台 式 組 件 名 年 月 日 max min typ approx φ Φ ø".split())
_LETTERS = {"英大": "ABCDEFGHIJ", "英小": "abcdefghij", "英": "AbCdEfGhIj", "漢": "甲乙丙丁戊己庚辛壬癸",
            "ひら": "あいうえおかきくけこ", "カナ": "アイウエオカキクケコ", "他": "□□□□□□□□□□"}
_CAP = 10           # これより長い文字の並びは、長さも出さない（〈漢10+〉）
MASKED_HEADER = ["列", "形の種類", "件数", "形（伏せ字）", "架空の例"]


def _kind(ch: str) -> str:
    """文字の種類。空文字 = 記号や空白（そのまま見せる）。"""
    if ch.isascii():
        return "英" if ch.isalpha() else ("" if ch.isprintable() else "他")
    if unicodedata.category(ch)[0] in "PSZ":
        return ""
    name = unicodedata.name(ch, "")
    if name.startswith(("CJK ", "IDEOGRAPHIC ")):
        return "漢"
    if name.startswith("HIRAGANA"):
        return "ひら"
    if name.startswith("KATAKANA"):
        return "カナ"
    return "英" if name.startswith(("LATIN", "GREEK", "MICRO")) else "他"


def _runs(shape: str) -> list[tuple[str, str]]:
    """(種類, 文字の並び) に分ける。# と記号は種類が空。"""
    out: list[tuple[str, str]] = []
    for ch in shape:
        k = _kind(ch)
        if out and k and out[-1][0] == k:
            out[-1] = (k, out[-1][1] + ch)
        else:
            out.append((k, ch))
    return out


def _token(kind: str, text: str) -> str:
    if kind == "英":
        kind = "英大" if text.isupper() else "英小" if text.islower() else "英"
    return f"〈{kind}{len(text) if len(text) <= _CAP else f'{_CAP}+'}〉"


def mask_shape(shape: str, units: UnitTable) -> str:
    """shape_of の形から、単位・記号・一般的な語のほかの文字を伏せる。"""
    if shape in COMMON_WORDS:
        return shape
    runs = _runs(shape)
    out: list[str] = []
    single: list[tuple[int, str]] = []       # 1文字の単位（A, V, m …）。型番の枝番かもしれないので、後で決める
    hidden = False
    after = ""                               # 直前の記号の並び。"#" で終われば数値の直後
    unit_before = False
    for n, (k, t) in enumerate(runs):
        if not k:
            out.append(t)
            after = after + t
            continue
        follows_number = after.rstrip().endswith("#") or (unit_before and after in ("/", "*", "·", "・"))
        next_is_number = n + 1 < len(runs) and runs[n + 1][1] == "#"
        body, tail = (t[:-1], t[-1]) if next_is_number and len(t) > 1 and t[-1] in "xX" else (t, "")
        is_unit = follows_number and units.known(body)
        if after.endswith("#°") and t in ("C", "F"):
            out.append(t)
            unit_before = True
        elif is_unit and len(body) == 1:
            single.append((len(out), _token(k, t)))
            out.append(t)
            unit_before = True
        elif is_unit or t in COMMON_WORDS or (t in "xX" and follows_number and next_is_number):
            out.append(t)
            unit_before = is_unit
        else:
            out.append(_token(k, t))
            hidden, unit_before = True, False
        after = ""
    if hidden:                               # ほかに伏せた文字がある値では、1文字の単位も伏せる（HX-2040A の A）
        for i, tok in single:
            out[i] = tok
    return "".join(out)


_TOKEN_RE = re.compile(r"〈(英大|英小|英|漢|ひら|カナ|他)(\d+)\+?〉")


def example_of(masked: str, decimal: bool) -> str:
    """伏せた形から作る架空の値。実際の値は使わない。"""
    s = _TOKEN_RE.sub(lambda m: _LETTERS[m[1]][:int(m[2])], masked)
    nums = iter(range(1, 10 ** 6))

    def number(m: re.Match) -> str:
        if m.start() and s[m.start() - 1] == ",":
            return "345"
        if m.start() and s[m.start() - 1] == "±":
            return "0.5" if decimal else "1"
        n = next(nums)
        return f"{n * 12}.5" if decimal else str(n * 12)
    return re.sub("#", number, s)


def column_label(i: int) -> str:
    return f"列{i + 1}"


def masked_survey(cfg: Config, header: list[str], rows: list[list[str]], *, only: list[str] | None = None,
                  show: list[str] | None = None, show_names: bool = False, all_columns: bool = False,
                  top: int = 30) -> tuple[list[dict], dict[str, str]]:
    """伏せた集計と、伏せた列名の対応 {列N: 本当の列名}。

    show = 値も見せてよいと人が決めた列。only = 調べる列（列N でも本当の名前でもよい）。"""
    uh, _ = uniquify(header)
    labels = {column_label(i): c for i, c in enumerate(uh)}

    def resolve(names: list[str] | None, opt: str) -> set[str]:
        got = set()
        for n in names or []:
            if n not in uh and n not in labels:         # 似た名前を挙げると列名が漏れるので、挙げない
                raise ConfigError([f"{opt} {n!r} に当たる列がありません（伏せているので、近い列名は出しません）"])
            got.add(n if n in uh else labels[n])
        return got

    shown, wanted = resolve(show, "--show"), resolve(only, "-k")
    names: dict[str, str] = {}
    res = []
    for i, col in enumerate(uh):
        open_name = (show_names or col in shown) and not re.fullmatch(r"列\d+", col)
        name = col if open_name else column_label(i)
        if not open_name:
            names[name] = col
        if is_ignored_column(cfg, col) or (wanted and col not in wanted):
            continue
        vals = Counter(normalize_text(r[i]) for r in rows if i < len(r))
        ng = sum(n for v, n in vals.items() if v and _is_reserved(cfg, v))
        vals = Counter({v: n for v, n in vals.items() if v and not _is_reserved(cfg, v)})
        by: dict[str, dict] = {}
        for v, n in vals.most_common():
            sh = shape_of(v)
            key = sh if col in shown else mask_shape(sh, cfg.units)
            g = by.setdefault(key, {"shape": key, "count": 0, "distinct": 0, "decimal": False, "examples": []})
            g["count"] += n
            g["distinct"] += 1
            g["decimal"] |= bool(re.search(r"\d\.\d", v))
            if col in shown and len(g["examples"]) < 3:
                g["examples"].append(v)
        shapes = sorted(by.values(), key=lambda g: (-g["count"], g["shape"]))
        if col not in shown:
            for g in shapes:
                g["examples"] = [example_of(g["shape"], g["decimal"])]
        if not (all_columns or wanted or col in shown) and not (
                len(shapes) > 1 and any("#" in g["shape"] for g in shapes)):
            continue
        cand = Counter(c["kind"] for c in synonym_candidates(Counter(dict(vals.most_common()))))
        res.append({"column": name, "masked": col not in shown, "filled": sum(vals.values()), "ng": ng,
                    "distinct": len(vals), "shape_count": len(shapes), "shapes": shapes[:top],
                    "variant_groups": {"exact": cand["exact"], "similar": cand["similar"]}})
    return res, names


def masked_table(cols: list[dict]) -> list[tuple]:
    """画面・書き出し用の表。列名と種類数は各列の先頭行だけ。"""
    return [(c["column"] if k == 0 else "", c["shape_count"] if k == 0 else "", s["count"], s["shape"],
             " / ".join(s["examples"])) for c in cols for k, s in enumerate(c["shapes"])]


# ---------------------------------------------------------------- 列名の対応表と、列名を戻す
def write_names(input_path: str | Path, names: dict[str, str]) -> Path:
    """対応表を tenugui_out/<入力名>_columns.csv に書く。中身の違う前の対応表は残し、番号を付けて別に書く。"""
    d = make_out_dir(default_out_dir(input_path))
    stem, n = f"{Path(input_path).stem}_columns", 1
    while True:
        p = d / (f"{stem}.csv" if n == 1 else f"{stem}_{n}.csv")
        if not p.exists():
            with open(p, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["伏せた名前", "列名"])
                w.writerows(names.items())
            return p
        try:
            if read_names(p) == names:
                return p
        except ConfigError:
            pass
        n += 1


def read_names(path: str | Path) -> dict[str, str]:
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
    except UnicodeDecodeError:
        raise ConfigError([f"対応表を UTF-8 として読めません: {path}"]) from None
    if not rows or rows[0] != ["伏せた名前", "列名"] or any(len(r) != 2 for r in rows[1:]):
        raise ConfigError([f"列名の対応表ではありません: {path}（survey --mask が tenugui_out に書く <入力名>_columns.csv を渡します）"])
    return dict(rows[1:])


_MASKED_NAME = re.compile(r"(?<![^\W_])列(\d+)")


def unmask_toml(text: str, names: dict[str, str]) -> tuple[str, list[str]]:
    """ルールTOML の 列N を本当の列名に戻す。戻り値 (新しい本文, 戻した名前)。

    文字の置き換えで書き戻し、TOML として読んだ結果が「中身の 列N だけを戻したもの」と同じことを確かめる。"""
    try:
        before = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError([f"TOMLの構文エラー: {e}"]) from None
    used: list[str] = []
    missing: list[str] = []

    def swap(s: str, quote: bool) -> str:
        def one(m: re.Match) -> str:
            if m[0] not in names:
                missing.append(m[0])
                return m[0]
            used.append(m[0])
            return json.dumps(names[m[0]], ensure_ascii=False)[1:-1] if quote else names[m[0]]
        return _MASKED_NAME.sub(one, s)

    def walk(v):
        if isinstance(v, str):
            return swap(v, False)
        if isinstance(v, dict):
            return {swap(k, False): walk(x) for k, x in v.items()}
        return [walk(x) for x in v] if isinstance(v, list) else v

    want = walk(before)
    if missing:
        raise ConfigError([f"対応表に無い名前があります: {', '.join(dict.fromkeys(missing))}（別の CSV の対応表かもしれません）"])
    # コメントに改行などが入ると TOML が壊れるので、本文は引用符の中と同じ書き方で置き換える
    new = swap(text, True)
    try:
        ok = tomllib.loads(new) == want
    except tomllib.TOMLDecodeError:
        ok = False
    if not ok:
        raise ConfigError(["列名を自動で戻せませんでした。列名に \" や \\ があり、'...' の中で使われているようです。手で直してください"])
    return new, sorted(set(used), key=lambda s: int(s[1:]))
