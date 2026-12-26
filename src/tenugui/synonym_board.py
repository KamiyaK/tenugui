"""同義語表を人が作るための状態と処理（画面「同義語」タブの中身）。ウィンドウ無しで動く。

大小・全半角・空白・ハイフンだけが違う書き方は、変換でも同じものとして扱われるので、最初から1行にまとめる。
"""
from __future__ import annotations

import os
import re
import tomllib
from collections import Counter
from pathlib import Path

from .analysis import _alnum_only_diff, _c, _q, synonym_groups
from .core import Config, ConfigError, _is_reserved, config_from_dict, is_null, uniquify
from .units import fold_key, normalize_text

DONE, CANDIDATE, OPEN = "決定", "候補", "未登録"


class Board:
    def __init__(self, cfg: Config, header: list[str], rows: list[list[str]], column: str) -> None:
        uh, _ = uniquify(header)
        if column not in uh:
            raise ConfigError([f"入力に列 {column!r} がありません"])
        self.column = column
        fields = [f for f in cfg.fields if f.src == column]
        self.table = next((f.synonyms for f in fields if f.synonyms), None)
        self.has_other_rule = bool(fields) and self.table is None
        self.has_rule = self.table is not None
        if self.table is None:
            self.table = column
        self.original = {c: list(v) for c, v in cfg.synonym_tables.get(self.table, {}).items()}
        i = uh.index(column)
        self.count: Counter = Counter()             # fold -> 件数
        self.spell: dict[str, Counter] = {}         # fold -> 書き方ごとの件数
        self.where: dict[str, list[str]] = {}       # fold -> 代表の行（先頭の列の値）
        for r in rows:
            v = normalize_text(r[i]) if i < len(r) else ""
            if not v or _is_reserved(cfg, v) or is_null(cfg, v) or not fold_key(v):
                continue
            k = fold_key(v)
            self.count[k] += 1
            self.spell.setdefault(k, Counter())[v] += 1
            w = self.where.setdefault(k, [])
            if len(w) < 3 and r[0] not in w:
                w.append(r[0])
        self.canon: dict[str, str] = {}             # fold -> 正式名（決まったもの）
        self.written: dict[str, list[str]] = {}     # fold -> 表に書いてあった書き方
        for c, vs in self.original.items():
            for v in (c, *vs):
                self.canon[fold_key(v)] = c
                self.written.setdefault(fold_key(v), []).append(v)
        self.suggest: dict[str, str] = {}           # fold -> 候補の正式名
        vals = Counter({self.name(k): n for k, n in self.count.most_common()})
        groups, _, maybe = synonym_groups(vals)
        near: dict[str, list[str]] = {c: list(vs) for c, vs, kind in groups if kind == "similar"}
        for v, c in maybe:                          # 中身の違う一覧や、英数字だけ違う値は入らない
            near.setdefault(c, []).extend([v, *near.pop(v, [])])
        for c, vs in near.items():
            folds = [fold_key(v) for v in (c, *vs)]
            c = next((self.canon[k] for k in folds if k in self.canon), c)
            for k in folds:
                if k not in self.canon:
                    self.suggest[k] = c
        self.dirty = False

    def name(self, k: str) -> str:
        """その行を代表する書き方（いちばん多いもの）。"""
        return self.spell[k].most_common(1)[0][0]

    def rows(self) -> list[dict]:
        """画面の行。まとまりごとに並べ、件数の多いまとまりを先にする。"""
        group = {k: self.canon.get(k) or self.suggest.get(k) or self.name(k) for k in self.count}
        total: Counter = Counter()
        for k, g in group.items():
            total[g] += self.count[k]
        ks = sorted(self.count, key=lambda k: (-total[group[k]], group[k], -self.count[k], k))
        return [{"id": k, "state": DONE if k in self.canon else CANDIDATE if k in self.suggest else OPEN,
                 "canonical": self.canon.get(k) or self.suggest.get(k, ""), "count": self.count[k],
                 "values": [v for v, _ in self.spell[k].most_common()], "where": self.where[k]} for k in ks]

    def doubtful(self, ids: list[str], canonical: str) -> list[str]:
        """正式名と英数字だけが違う値（SUS304 と SUS304L など）。別物のことが多いので、まとめる前に聞く。"""
        c = fold_key(canonical)
        return [self.name(k) for k in ids if k != c and _alnum_only_diff(c, k)]

    def assign(self, ids: list[str], canonical: str = "") -> None:
        """ids を canonical にまとめる。空なら、それぞれを自分の書き方のまま正式名にする。"""
        canonical = normalize_text(canonical)
        if canonical and not fold_key(canonical):
            raise ConfigError([f"正式名 {canonical!r} は、記号だけなので使えません"])
        for k in ids:
            target = canonical or (self.canon[k] if fold_key(self.canon.get(k, "")) == k else self.name(k))
            self._move(k, target)
        if canonical:
            self._move(fold_key(canonical), canonical)
        self.dirty = True

    def _move(self, k: str, target: str) -> None:
        # k を正式名にしていた値も、いっしょに移す（片方だけ移すと、同じ値が2つの正式名に入ってしまう）
        for other, c in list(self.canon.items()):
            if fold_key(c) == k and other != k and fold_key(target) != k:
                self.canon[other] = target
            elif fold_key(c) == fold_key(target):
                self.canon[other] = target           # 正式名の書き方だけを変えた
        self.canon[k] = target
        self.suggest.pop(k, None)

    def accept(self, ids: list[str]) -> int:
        """候補を、出ている正式名で確定する。"""
        hit = [k for k in ids if k in self.suggest]
        for c, ks in _by(hit, self.suggest).items():
            self.assign(ks, c)
        return len(hit)

    def pending(self, ids: list[str]) -> list[tuple[str, str]]:
        """accept で値が変わるもの [(今の書き方, 正式名)]。確かめてもらうために見せる。"""
        return [(self.name(k), self.suggest[k]) for k in ids if k in self.suggest and fold_key(self.suggest[k]) != k]

    def release(self, ids: list[str]) -> None:
        """未登録に戻す。正式名そのものを戻すと、そこにまとめた値も戻る。"""
        for k in ids:
            if k in self.canon:
                own = fold_key(self.canon[k]) == k
                for other in [o for o, c in self.canon.items() if o == k or (own and fold_key(c) == k)]:
                    del self.canon[other]
            self.suggest.pop(k, None)
        self.dirty = True

    def as_table(self) -> dict[str, list[str]]:
        table: dict[str, list[str]] = {c: [] for c in self.original if c in self.canon.values()}
        for k in sorted(self.canon, key=lambda k: -self.count[k]):
            table.setdefault(self.canon[k], [])
        for k, c in self.canon.items():
            if fold_key(c) == k:
                vs = [v for v in self.written.get(k, []) if v != c]
            else:
                vs = self.written.get(k) or [self.name(k)]
            table[c] += [v for v in vs if v not in table[c]]
        return table

    def block(self) -> str:
        return f"[synonyms.{_q(self.table)}]\n" + "".join(
            f"{_q(c)} = [{', '.join(map(_q, vs))}]\n" for c, vs in self.as_table().items())

    def new_text(self, text: str) -> str:
        """ルールTOML の本文に、この表を入れたもの。ほかの部分は1文字も変えない。"""
        if self.has_other_rule:
            raise ConfigError([f"列 {self.column!r} には、同義語表を使わないルールがもうあります。そのルールに "
                               f"synonyms = {_q(self.table)} を足してから、もう一度開いてください"])
        nl = "\r\n" if "\r\n" in text else "\n"
        text = text.replace("\r\n", "\n")
        old = _loads(text)
        if (old.get("synonyms") or {}).get(self.table, {}) != self.original:
            raise ConfigError(["開いた後に、ルールTOML の同義語表が書き換えられています。もう一度「値を並べる」からやり直してください"])
        lines = text.split("\n")
        start = next((n for n, ln in enumerate(lines) if _is_header(ln, self.table)), None)
        if start is None:
            new = (text.rstrip("\n") + "\n\n" if text.strip() else "") + self.block()
        else:
            end = next((n for n in range(start + 1, len(lines)) if lines[n].lstrip().startswith("[")), len(lines))
            while end > start + 1 and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
                end -= 1                              # 次の節の前に書いてあるコメントは残す
            new = "\n".join(lines[:start] + self.block().rstrip("\n").split("\n") + lines[end:])
        if not self.has_rule:
            new = new.rstrip("\n") + (f"\n\n[[field]]\nsrc = {_q(self.column)}\nsynonyms = {_q(self.table)}\n"
                                      'on_unknown = "warn"   # 表に無い値が出たら警告\n')
        got = _loads(new)
        want = {**old, "synonyms": {**old.get("synonyms", {}), self.table: self.as_table()}}
        if not self.has_rule:
            want["field"] = [*old.get("field", []),
                             {"src": self.column, "synonyms": self.table, "on_unknown": "warn"}]
        if got != want:
            raise ConfigError([f"[synonyms.{self.table}] の書き方が特殊なため、自動で書き込めません。次の内容を手で入れてください:\n" + self.block()])
        config_from_dict(got)
        return new.replace("\n", nl)

    def lost_comments(self, text: str) -> int:
        """書き込むと消える、表の中のコメントの数。"""
        lines = text.replace("\r\n", "\n").split("\n")
        start = next((n for n, ln in enumerate(lines) if _is_header(ln, self.table)), None)
        if start is None:
            return 0
        n = 0
        body = []
        for ln in lines[start + 1:]:
            if ln.lstrip().startswith("["):
                break
            body.append(ln)
        while body and (not body[-1].strip() or body[-1].lstrip().startswith("#")):
            body.pop()
        for ln in body:
            n += "#" in re.sub(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'', "", ln)
        return n

    def save(self, path: str | Path) -> None:
        p = Path(path)
        raw = p.read_bytes().decode("utf-8") if p.exists() else "schema_version = 1\n"
        bom = "\ufeff" if raw.startswith("\ufeff") else ""
        new = self.new_text(raw[len(bom):])
        tmp = p.with_name(p.name + ".writing")
        try:
            tmp.write_bytes((bom + new).encode("utf-8"))
            os.replace(tmp, p)
        finally:
            tmp.unlink(missing_ok=True)
        self.original, self.has_rule, self.dirty = self.as_table(), True, False


def _by(ids: list[str], names: dict[str, str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for k in ids:
        out.setdefault(names[k], []).append(k)
    return out


def _loads(text: str) -> dict:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError([f"TOMLの構文エラー: {_c(e)}"]) from None


def _is_header(line: str, table: str) -> bool:
    if not re.match(r"\s*\[\s*[\"']?synonyms", line):
        return False
    try:
        return tomllib.loads(line) == {"synonyms": {table: {}}}
    except tomllib.TOMLDecodeError:
        return False
