"""入力CSVの文字コードを決める。

一番避けたいのは、エラーにならずに文字化けしたまま進むこと。そのために
- 置換文字でごまかさない。必ず全体を厳密に読む
- UTF-8 で読めたら UTF-8 にする（cp932 や EUC-JP の日本語は、UTF-8 としてはまず読めない）
- 逆は成り立たない。EUC-JP の短いファイルは cp932 でも読めてしまい、半角カナの並びに化ける。
  cp932 と EUC-JP の両方で読めたら、ルールに書いた列名と見出しが合うほうにし、決まらなければ止まる
- どう読んだかを必ず返す（表示とレポートに出す）
"""
from __future__ import annotations

import codecs
from dataclasses import dataclass, field
from typing import Iterable

from .units import normalize_text

AUTO = "auto"
_BOMS = ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"),
         (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16"))
_LABEL = {"utf-8-sig": "UTF-8（BOM 付き）", "utf-8": "UTF-8", "cp932": "cp932（Shift_JIS）", "euc_jp": "EUC-JP",
          "euc_jis_2004": "EUC-JP", "utf-16": "UTF-16", "utf-32": "UTF-32"}
SHIFT_JIS_NOTE = "shift_jis は cp932（Windows の Shift_JIS）として読みました"


class EncodingUndecided(ValueError):
    """どの文字コードで読むか決められない。message は人が読む説明。"""


@dataclass
class InputEncoding:
    encoding: str = "utf-8"       # 実際に読んだ文字コード（encoding_in にそのまま書ける名前）
    how: str = AUTO               # auto = 自動判定 / bom = 先頭の印 / setting = 設定・画面で指定
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"encoding": self.encoding, "how": self.how, "notes": list(self.notes)}

    def line(self) -> str:
        how = {"auto": "自動判定", "bom": "先頭の印で判定", "setting": "指定どおり"}[self.how]
        return f"文字コード: {_LABEL.get(self.encoding, self.encoding)}（{how}）" + "".join(f"。{n}" for n in self.notes)


def is_shift_jis(name: str) -> bool:
    try:
        return codecs.lookup(name).name == "shift_jis"
    except LookupError:
        return False


def _strict(data: bytes, enc: str) -> str | None:
    try:
        return data.decode(enc)
    except UnicodeDecodeError:
        return None


def _cp932(data: bytes) -> str | None:
    # Python の cp932 は、文字の割り当てが無い 0x80 0xA0 0xFD 0xFE 0xFF も読めたことにする
    text = _strict(data, "cp932")
    return None if text is None or any(ch in text for ch in "\x80\uf8f0\uf8f1\uf8f2\uf8f3") else text


def _euc(data: bytes) -> tuple[str, str] | None:
    # ① や ㎜ の入った EUC-JP は、euc_jp では読めず euc_jis_2004 で読める
    for enc in ("euc_jp", "euc_jis_2004"):
        text = _strict(data, enc)
        if text is not None:
            return enc, text
    return None


def _has_utf8_line(data: bytes) -> bool:
    """日本語が UTF-8 で書かれた行があるか。全体は UTF-8 で読めないのにこれがあれば、文字コードの違う行が混ざっている。
    cp932 や EUC-JP の日本語の行が、UTF-8 の3バイト文字としても読めることはまず無い。"""
    for line in data.splitlines():
        if not line.isascii():
            text = _strict(line, "utf-8")
            if text is not None and any(ch >= "\u0800" for ch in text):
                return True
    return False


def _header(text: str) -> str:
    """見出しの行（chozu の「# 」で始まる注記と空行は飛ばす）。"""
    for line in text.splitlines():
        if line.strip() and not line.startswith("# "):
            return line
    return ""


def _matches(text: str, columns: Iterable[str]) -> int:
    """ルールに書いた列名のうち、見出しにあるものの数。"""
    have = {normalize_text(c.strip().strip('"')) for c in _header(text).split(",")}
    return sum(1 for c in {normalize_text(c) for c in columns} if c in have)


def decode(data: bytes, encoding: str = AUTO, columns: Iterable[str] = ()) -> tuple[str, InputEncoding]:
    """バイト列を文字列にする。encoding が "auto" 以外なら、そのとおりに読む（読めなければ UnicodeDecodeError）。"""
    if encoding.lower() != AUTO:
        if is_shift_jis(encoding):
            return data.decode("cp932"), InputEncoding("cp932", "setting", [SHIFT_JIS_NOTE])
        return data.decode(encoding), InputEncoding(encoding, "setting")
    for bom, enc in _BOMS:
        if data.startswith(bom):
            text = _strict(data, enc)
            if text is None:
                raise EncodingUndecided(f"先頭の印は {_LABEL[enc]} ですが、途中に読めないところがあります。ファイルが壊れているか、"
                                        "別の文字コードの行が混ざっています")
            return text, InputEncoding(enc, "bom")
    if data.startswith(b"PK\x03\x04") or data.startswith(b"\xd0\xcf\x11\xe0"):
        raise EncodingUndecided("CSV ではなく Excel ファイルのようです。Excel で開いて「CSV UTF-8」で保存してください")
    if b"\x00" in data[:4096]:
        raise EncodingUndecided("CSV として読めない文字が入っています。UTF-16 の CSV なら、[settings] encoding_in = \"utf-16-le\" と書いてください")
    columns = list(columns)
    utf8, cp932 = _strict(data, "utf-8"), _cp932(data)
    if utf8 is not None:
        # 半角カナだけのごく短い cp932 は UTF-8 としても読めることがある。列名が cp932 のほうにだけ合うなら cp932
        if cp932 is not None and columns and not data.isascii() and _matches(cp932, columns) > _matches(utf8, columns):
            return cp932, InputEncoding("cp932", AUTO, ["UTF-8 でも読めますが、ルールの列名と合うほうにしました"])
        return utf8, InputEncoding("utf-8", AUTO)
    euc = _euc(data)
    if _has_utf8_line(data):
        raise EncodingUndecided("UTF-8 の行と、UTF-8 では読めない行が混ざっています。別々に保存した CSV をつなげたか、"
                                "ファイルが壊れている可能性があります。1つの文字コードで保存し直してください")
    if cp932 is None and euc is None:
        raise EncodingUndecided("UTF-8・cp932（Shift_JIS）・EUC-JP のどれでも読めないところがあります。ほかの文字コードなら "
                                "[settings] encoding_in に書いてください。ファイルが壊れているか、文字コードの違う行が混ざっているかもしれません")
    if euc is None:
        return cp932, InputEncoding("cp932", AUTO)
    if cp932 is None:
        return euc[1], InputEncoding(euc[0], AUTO)
    a, b = _matches(cp932, columns), _matches(euc[1], columns)
    if a != b:
        note = ["cp932 と EUC-JP のどちらでも読めますが、ルールの列名と合うほうにしました"]
        return (cp932, InputEncoding("cp932", AUTO, note)) if a > b else (euc[1], InputEncoding(euc[0], AUTO, note))
    raise EncodingUndecided(
        "文字コードを決められません。次の2通りに読めます。正しく読めているほうを、ルールの [settings] に書いてください"
        "（画面では「文字コード」で選びます）\n"
        f"    encoding_in = \"cp932\"   → 見出し: {_header(cp932)[:80]}\n"
        f"    encoding_in = \"{euc[0]}\"  → 見出し: {_header(euc[1])[:80]}")
