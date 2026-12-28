"""元の列を消す設定（drop_src）や、同じ名前で置き換える設定（out = src）で、値の一部だけを取り出したときに、どこにも残らない文字と数値を見つける。

ルールに書いたとおりの動きなので、値は変えないし、エラーにもしない。捨てた件数と例を見せるためのもの。
数えないもの: 名前を書いた単位（strip_units = ["mm"]、pattern の #mm）、to で換算した単位、区切りの記号、
同義語表と sub による書き換え。decimals による丸めは見ていない。"""
from __future__ import annotations

import re

from .core import Config, FieldRule, match_text, select_case
from .units import fold_key, normalize_text

_MARKS = set("%°‰<>≤≥≦≧≒≠$¥€£")       # 文字でも数字でもないが、落とすと意味が変わる記号
_HEAD_NUM = re.compile(r"\s*[-+ー−‐–]?(?:(?:\d{1,3}(?:,\d{3})+(?!\d)|\d+)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_WORD = re.compile(r"\s*([^\s±+\-/()~〜\d.,\[\]]+)")

# 文字と、それが元の値の何文字目から来たか
_Chars = list[tuple[str, frozenset[int]]]


def _informative(text: str) -> set[int]:
    """落とすと情報が減る文字の位置。10x20 の x のような、数字の間の区切りは除く。"""
    keep = {i for i, c in enumerate(text) if c.isalnum() or c in _MARKS}
    return keep - {m.start(1) for m in re.finditer(r"(?<=\d)\s*([xX])\s*(?=\d)", text)}


def _sub(chars: _Chars, pat: re.Pattern, repl: str) -> _Chars:
    text = "".join(c for c, _ in chars)
    out: _Chars = []
    at = 0
    for m in pat.finditer(text):
        out += chars[at:m.start()]
        at = m.end()
        hit, new = chars[m.start():m.end()], m.expand(repl)
        kept: _Chars = []
        k = 0
        for c in new:                         # 置換後が、元の文字を抜いただけのものか
            while k < len(hit) and hit[k][0] != c:
                k += 1
            if k == len(hit):
                break
            kept.append(hit[k])
            k += 1
        if len(kept) == len(new):
            out += kept                       # 抜いた文字は、どこにも引き継がない
        else:
            src = frozenset().union(*(o for _, o in hit))
            out += [(c, src) for c in new]    # 書き換え（ミリ → mm）
    return out + chars[at:]


def _squash(chars: _Chars) -> _Chars:
    """match_text と同じ整形を、位置を保ったまま行う。"""
    res: _Chars = []
    for c, o in chars:
        if c.isspace():
            if res and res[-1][0] == " ":
                continue
            c = " "
        res.append((match_text(c), o))
    return res


def _strip(chars: _Chars) -> _Chars:
    a, b = 0, len(chars)
    while a < b and chars[a][0].isspace():
        a += 1
    while b > a and chars[b - 1][0].isspace():
        b -= 1
    return chars[a:b]


def _used(cfg: Config, fr: FieldRule, text: str) -> set[int]:
    """このルールが使った文字の位置（text の中の）。"""
    named = fr.strip_units - {"*"}
    used: set[int] = set()
    a, b = 0, len(text)
    if fr.extract is not None:
        m = fr.extract.search(text)
        g = fr.group if fr.group is not None else 1
        if not m or not (m.group(g) or "").strip():
            return set()
        a, b = m.span(g)
        if fr.label not in ("", "match") and not fr.label.startswith("preset:"):
            for n in m.re.groupindex:         # pattern に書いた単位（#mm の mm）
                if n.startswith("u_") and m.group(n):
                    used |= set(range(*m.span(n)))
        ugs = [fr.unit_group] if isinstance(fr.unit_group, str) else fr.unit_group or []
        ug = next((x for x in ugs if m.group(x)), None)
        if ug and (fr.to or cfg.units.canon_unit(m.group(ug).strip()) in named):
            used |= set(range(*m.span(ug)))
        if fr.label in ("", "match") and text[a:b].strip()[-1:].isdigit():
            w = _WORD.match(text, b)          # 正規表現に書いた単位（(\d+)mm の mm）
            if w and w.group(1) in fr.extract.pattern and cfg.units.known(cfg.units.canon_unit(w.group(1))):
                used |= set(range(*w.span(1)))
    if fr.number_only and "*" in fr.strip_units:
        h = _HEAD_NUM.match(text, a, b)
        end = h.end() if h else a
        if cfg.units.canon_unit(text[end:b].strip()) in named:
            end = b
        return used | set(range(a, end))
    return used | set(range(a, b))


def _covered(cfg: Config, fr: FieldRule, raw: str, text: str) -> set[int]:
    """元の値（text = 正規化したもの）のうち、このルールの出力に残る文字の位置。"""
    if fr.case_rx:
        k = select_case(fr, raw)
        alt = fr.alts.get(k) if k is not None and k >= 0 else None
        return _covered(cfg, alt, raw, text) if alt is not None else set()
    chars: _Chars = [(c, frozenset((i,))) for i, c in enumerate(text)]
    for pat, repl in fr.sub:
        chars = _sub(chars, pat, repl)
    chars = _strip(chars)
    if fr.synonyms:
        now = "".join(c for c, _ in chars)
        hit = cfg.synonyms[fr.synonyms].get(fold_key(now))
        if hit is not None and hit != now:
            src = frozenset().union(*(o for _, o in chars))
            chars = [(c, src) for c in hit]
    if fr.extract is not None and fr.label not in ("", "match"):
        chars = _squash(chars)
    now = "".join(c for c, _ in chars)
    used, info = _used(cfg, fr, now), _informative(now)
    there = {o for _, os in chars for o in os}
    gone = {o for i in info - used for o in chars[i][1]}
    return there - gone


def discarded(cfg: Config, rules: list[FieldRule], raw: str) -> str:
    """raw から rules（同じ列のルール全部）で取り出したとき、どの出力にも残らない部分。無ければ空文字。"""
    text = normalize_text(raw)
    left = _informative(text)
    for fr in rules:
        if not left:
            return ""
        left -= _covered(cfg, fr, raw, text)
    parts: list[str] = []
    last = None
    for i in sorted(left):
        if last is not None and all(j in left or text[j].isspace() for j in range(last + 1, i)):
            parts[-1] += text[last + 1:i + 1]
        else:
            parts.append(text[i])
        last = i
    return " / ".join(parts)
