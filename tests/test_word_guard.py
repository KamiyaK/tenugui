"""社内の言葉がコミットに混ざるのを止める tools/word_guard.py。"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1] / "tools" / "word_guard.py"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for k in [k for k in os.environ if k.startswith("GIT_")]:
        monkeypatch.delenv(k)
    monkeypatch.setenv("WORD_GUARD_FILE", str(tmp_path / "words.txt"))
    (tmp_path / "words.txt").write_text("# 見本\n極秘工業\nZQX-\n", encoding="utf-8")
    r = tmp_path / "作業 用"
    r.mkdir()
    git(r, "init", "-q")
    git(r, "config", "user.name", "tester")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "commit.gpgsign", "false")
    return r


def git(r, *a):
    p = subprocess.run(["git", "-C", str(r), *a], capture_output=True)
    return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")


def tool(*a):
    p = subprocess.run([sys.executable, str(TOOL), *map(str, a)], capture_output=True)
    return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")


def commit(r, name, text, msg="x"):
    (r / name).write_text(text, encoding="utf-8")
    git(r, "add", "-A")
    return git(r, "commit", "-m", msg)


def test_hook_stops_words_in_text_name_and_message(repo):
    assert tool("install", repo)[0] == 0
    assert commit(repo, "a.txt", "ふつうの文\n")[0] == 0
    code, out = commit(repo, "a.txt", "ふつうの文\n型式 ｚｑｘ-10\n")              # 全角・小文字でも見つける
    assert code != 0 and "ZQX-" in out and "a.txt" in out
    assert commit(repo, "a.txt", "ふつうの文\n")[0] != 0                             # 変更なし
    code, out = commit(repo, "極秘工業.txt", "x\n")
    assert code != 0 and "ファイル名" in out
    git(repo, "rm", "-q", "--cached", "極秘工業.txt")
    (repo / "極秘工業.txt").unlink()
    code, out = commit(repo, "b.txt", "x\n", "極秘工業の件")
    assert code != 0 and "説明" in out
    git(repo, "config", "user.name", "極秘工業")
    assert commit(repo, "b.txt", "x\n")[0] != 0


def test_removing_a_word_is_allowed_and_scan_finds_history(repo):
    assert commit(repo, "a.txt", "極秘工業\n")[0] == 0                                # 見張りを入れる前
    tool("install", repo)
    assert commit(repo, "a.txt", "消した\n")[0] == 0
    code, out = tool("scan", repo)
    assert code == 1 and "a.txt" in out and "2 コミット" in out


def test_scan_clean_and_opaque_files(repo):
    tool("install", repo)
    code, out = commit(repo, "x.xlsx", "中身\n")
    assert code == 0 and "x.xlsx" in out
    code, out = tool("scan", repo)
    assert code == 0 and "見つかりませんでした" in out


def test_missing_list_stops_and_other_hooks_are_kept(repo, tmp_path):
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 0\n")
    code, out = tool("install", repo)
    assert code == 1 and hook.read_text() == "#!/bin/sh\nexit 0\n"
    hook.unlink()
    assert tool("install", repo)[0] == 0 and tool("install", repo)[0] == 0           # 入れ直しはできる
    (tmp_path / "words.txt").unlink()
    code, out = commit(repo, "a.txt", "x\n")
    assert code != 0 and "一覧がありません" in out
    (tmp_path / "words.txt").write_text("あ\n", encoding="utf-8")
    assert "1文字" in commit(repo, "a.txt", "x\n")[1]
