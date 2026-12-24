"""社内の言葉がコミットに混ざるのを止める見張り。標準ライブラリだけで動く。

言葉の一覧は、このパソコンのホームフォルダの .word_guard.txt に、1行に1つ書く（# で始まる行は飛ばす）。
一覧そのものが社内の言葉なので、リポジトリには入れない。

    python tools/word_guard.py install <リポジトリ> ...   コミットのたびに調べるようにする
    python tools/word_guard.py scan <リポジトリ> ...      過去のコミットを全部調べる

大文字と小文字、全角と半角は区別しない。Excel・画像・PDF の中身は調べられないので、足したときに名前を知らせる。
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

HOOKS = ("pre-commit", "commit-msg")
MARK = "# word_guard"
OPAQUE = (".xlsx", ".xlsm", ".xls", ".ods", ".docx", ".pptx", ".pdf", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".webp")


def words_file() -> Path:
    return Path(os.environ.get("WORD_GUARD_FILE") or Path.home() / ".word_guard.txt")


def fold(s: str) -> str:
    return unicodedata.normalize("NFKC", s).casefold()


def load_words() -> list[str]:
    p = words_file()
    try:
        text = p.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise SystemExit(f"見張る言葉の一覧がありません: {p}\n1行に1つ、社内の言葉（会社名・型式の頭文字・名前など）を書いて、UTF-8 で保存してください")
    except UnicodeDecodeError:
        raise SystemExit(f"UTF-8 で保存し直してください: {p}")
    words = [w.strip() for w in text.splitlines() if w.strip() and not w.lstrip().startswith("#")]
    short = [w for w in words if len(fold(w)) < 2]
    if short:
        raise SystemExit(f"1文字の言葉は、ほとんどの行に当たるので使えません: {', '.join(short)}（{p}）")
    if not words:
        raise SystemExit(f"見張る言葉が1つも書かれていません: {p}")
    return words


def git(repo: str | Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), "-c", "core.quotepath=off", *args], capture_output=True)
    if r.returncode:
        raise SystemExit(f"git {args[0]} に失敗しました: {r.stderr.decode('utf-8', 'replace').strip()}")
    return r.stdout.decode("utf-8", "replace")


def find(lines, words: list[str]) -> list[str]:
    """lines = (場所, 文字列) の並び。当たったところの説明を返す。"""
    folded = [(w, fold(w)) for w in words]
    hits = []
    for where, text in lines:
        t = fold(text)
        hits += [f"{where}: 「{w}」  {text.strip()[:100]}" for w, f in folded if f in t]
    return hits


def patch_lines(patch: str):
    """差分から、足した行・ファイル名・コミットの説明を取り出す。"""
    name, where, in_hunk = "", "", False
    for ln in patch.splitlines():
        if ln.startswith("@@commit "):
            where, in_hunk, name = ln[9:19] + " ", False, "説明"
        elif ln.startswith("diff --git "):
            in_hunk = False
            name = ln.rsplit(" b/", 1)[-1]
            yield where + "ファイル名", name
        elif ln.startswith("@@ "):
            in_hunk = True
        elif in_hunk:
            if ln.startswith("+"):
                yield where + name, ln[1:]
        elif name == "説明":
            yield where + name, ln


def stop(hits: list[str]) -> int:
    for h in hits[:30]:
        print("  " + h, file=sys.stderr)
    if len(hits) > 30:
        print(f"  ほか {len(hits) - 30} 件", file=sys.stderr)
    return 1


def pre_commit() -> int:
    words = load_words()
    hits = find(patch_lines(git(".", "diff", "--cached", "--no-color", "--no-ext-diff", "--text", "--no-textconv", "-U0")), words)
    hits += find([("作者", git(".", "var", "GIT_AUTHOR_IDENT").rsplit(">", 1)[0] + ">")], words)
    added = [f for f in git(".", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split("\0")
             if f.lower().endswith(OPAQUE)]
    if added:
        print("word_guard: 中身を調べられないファイルです。自分で確かめてください: " + ", ".join(added), file=sys.stderr)
    if hits:
        print("word_guard: 社内の言葉が入っているので、コミットを止めました", file=sys.stderr)
        return stop(hits)
    return 0


def commit_msg(path: str) -> int:
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    hits = find([("説明", ln) for ln in text.splitlines() if not ln.startswith("#")], load_words())
    if hits:
        print("word_guard: コミットの説明に社内の言葉が入っているので、止めました", file=sys.stderr)
        return stop(hits)
    return 0


def install(repo: str) -> int:
    d = Path(git(repo, "rev-parse", "--git-path", "hooks").strip())
    d = d if d.is_absolute() else Path(repo) / d
    for h in HOOKS:
        p = d / h
        if p.exists() and MARK not in p.read_text(encoding="utf-8", errors="replace"):
            print(f"別の {h} がもうあるので、入れませんでした: {p}", file=sys.stderr)
            return 1
    d.mkdir(parents=True, exist_ok=True)
    me = d / "word_guard.py"          # ブランチを替えても動くように、写しを置く
    if me.resolve() != Path(__file__).resolve():
        shutil.copyfile(__file__, me)
    for h in HOOKS:
        p = d / h
        cmd = " ".join(shlex.quote(Path(x).resolve().as_posix()) for x in (sys.executable, me))
        p.write_bytes(f'#!/bin/sh\n{MARK}\nexec {cmd} {h} "$@"\n'.encode("utf-8"))
        p.chmod(0o755)
    print(f"入れました: {repo}（コミットのたびに調べます）")
    if not words_file().exists():
        print(f"見張る言葉を {words_file()} に書いてください。書くまで、コミットは止まります")
    return 0


def scan(repo: str) -> int:
    words = load_words()
    if git(repo, "rev-parse", "--is-shallow-repository").strip() == "true":
        raise SystemExit("履歴の一部しかありません。先に git fetch --unshallow を実行してください")
    log = git(repo, "log", "--all", "-m", "-p", "--no-color", "--no-ext-diff", "--text", "--no-textconv", "-U0",
              "--format=@@commit %h%n%an <%ae>%n%cn <%ce>%n%B")
    hits = list(dict.fromkeys(find(patch_lines(log), words)))
    n = len(git(repo, "rev-list", "--all").split())
    print(f"{repo}: {n} コミットを調べました。" + (f"{len(hits)} 件見つかりました" if hits else "見つかりませんでした"))
    return stop(hits) if hits else 0


def main(argv: list[str]) -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    if argv[:1] == ["pre-commit"]:
        return pre_commit()
    if argv[:1] == ["commit-msg"] and len(argv) == 2:
        return commit_msg(argv[1])
    if len(argv) >= 2 and argv[0] in ("install", "scan"):
        return max([(install if argv[0] == "install" else scan)(r) for r in argv[1:]])
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
