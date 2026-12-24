"""tenugui agent-guide — agent 向けの仕様書（AGENT_REFERENCE.md）を表示する。

入っている版と同じ説明書を、その場で取り出せるようにする。リポジトリの main を読むと、
まだ入っていない機能を前提に動いてしまう。使い方は chozu agent-guide とそろえてある。

原本はリポジトリ直下の AGENT_REFERENCE.md。同梱する写しと同じ内容であることはテストで確かめる。
"""
from __future__ import annotations

import re
from importlib import resources
from pathlib import Path

from .core import ConfigError

FILENAME = "AGENT_REFERENCE.md"
_H2 = re.compile(r"^## (?P<title>(?P<num>\d+[a-z]?\d*)\. .*)$", re.M)     # 「2.」のほか「2b.」「3b2.」もある


def path() -> Path:
    return Path(str(resources.files("tenugui").joinpath(FILENAME)))


def text() -> str:
    return path().read_text(encoding="utf-8")


def toc(doc: str | None = None) -> list[tuple[str, str]]:
    """章の一覧 [(番号, 見出し), ...]。"""
    return [(m.group("num"), m.group("title")) for m in _H2.finditer(text() if doc is None else doc)]


def section(number: str, doc: str | None = None) -> str:
    """指定した章だけを返す。"2" は 2 章だけで、2a や 2b は含まない。"""
    doc = text() if doc is None else doc
    marks = list(_H2.finditer(doc))
    for i, m in enumerate(marks):
        if m.group("num") == number:
            end = marks[i + 1].start() if i + 1 < len(marks) else len(doc)
            return doc[m.start():end].rstrip() + "\n"
    raise ConfigError([f"{number} 章はありません（あるのは: {', '.join(n for n, _ in toc(doc))}）"])
