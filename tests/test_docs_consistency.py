"""説明書（AGENT_REFERENCE.md）と実装の突き合わせ。agent はこれを読んで設定を書くので、ずれると無い書き方をする。

実装側（argparse、設定の検証に使うキーの表、報告コードの表）を正とし、両方向に比べる。
説明書の形が変わって探せなくなったときは、黙って通さず落ちるようにする。"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import pytest

from tenugui import cli, guide, schema
from tenugui.analysis import HINTS

ROOT = Path(__file__).resolve().parent.parent
DOC = (ROOT / "AGENT_REFERENCE.md").read_text(encoding="utf-8")
OPT = re.compile(r"(?<![\w`-])(--?[a-zA-Z][\w-]*)")


def parsers(monkeypatch=None) -> dict[str, argparse.ArgumentParser]:
    """main() が作る parser をそのまま取り出す。"""
    got: dict = {}
    orig = argparse.ArgumentParser.parse_args

    def grab(self, *a, **k):
        got["ap"] = self
        raise SystemExit(0)
    argparse.ArgumentParser.parse_args = grab
    try:
        with pytest.raises(SystemExit):
            cli.main([])
    finally:
        argparse.ArgumentParser.parse_args = orig
    sub = next(a for a in got["ap"]._actions if isinstance(a, argparse._SubParsersAction))
    return dict(sub.choices)


PARSERS = parsers()


def documented(cmd: str) -> set[str]:
    """5章の、そのコマンドで始まる行の書式部分（→ より前）に出るオプション。"""
    heads = [line.split("→")[0] for line in guide.section("5", DOC).splitlines() if line.startswith(f"- `tenugui {cmd}")
             and re.match(rf"- `tenugui {re.escape(cmd)}(?![\w-])", line)]
    assert heads, f"AGENT_REFERENCE 5章に tenugui {cmd} の行がありません"
    return {o for h in heads for code in re.findall(r"`([^`]*)`", h) for o in OPT.findall(code)}


@pytest.mark.parametrize("cmd", sorted(PARSERS))
def test_cli_options_match(cmd):
    if cmd == "ui":
        assert "tenugui ui" in DOC
        return
    impl, short, hidden = set(), {}, {"-h", "--corrections", "--strict"}   # --corrections は章の頭で一括、--strict は互換用
    for a in PARSERS[cmd]._actions:
        if not a.option_strings:
            continue
        name = min(a.option_strings, key=len)
        short.update({o: name for o in a.option_strings})
        if a.help != argparse.SUPPRESS:
            impl.add(name)
    doc = {short.get(o, o) for o in documented(cmd)}
    assert doc - impl - hidden == set(), "説明書にあるが実装に無い"
    assert impl - doc - hidden == set(), "実装にあるが説明書の5章に無い"


def test_report_codes_match():
    table = guide.section("4", DOC)
    doc = set(re.findall(r"\b([CL]\d{3})\b", table))
    assert set(schema.CODES) - doc == set(), "実装にあるが4章に無い"
    assert doc - set(schema.CODES) == set(), "4章にあるが実装に無い"
    assert set(HINTS) <= set(schema.CODES)


def test_setting_keys_are_documented():
    keys = {k for name in ("SETTINGS", "CORRECT", "HOLD", "TEST", "DERIVE") for k in getattr(schema, name)}
    missing = {k for k in keys if not re.search(rf"(?<![\w-]){re.escape(k)}(?![\w-])", DOC)}
    assert missing == set()


def test_bundled_copy_is_the_same():
    assert guide.text() == DOC, "AGENT_REFERENCE.md を直したら src/tenugui/ の写しも同じにする（cp AGENT_REFERENCE.md src/tenugui/）"


def test_agent_guide_command(capsys):
    def run(*a):
        code = cli.main(["agent-guide", *a])
        return code, capsys.readouterr().out
    assert run() == (0, DOC.rstrip("\n") + "\n")
    code, out = run("--toc")
    assert code == 0 and len(out.splitlines()) == len(re.findall(r"^## ", DOC, re.M))     # 章を1つも落とさない
    code, out = run("--section", "2d")
    assert out.startswith("## 2d. ") and out.count("\n## ") == 0
    assert run("--section", "2")[1].startswith("## 2. キー表")
    assert Path(run("--path")[1].strip()).read_text(encoding="utf-8") == DOC
    assert cli.main(["agent-guide", "--section", "99"]) == 2
    assert "あるのは: 0, 0a, 1, 2" in capsys.readouterr().err


def test_trace_stages_are_documented():
    """try の trace に出る stage。実装のソースに書かれた名前と、5章の一覧が同じこと。"""
    src = "".join((ROOT / "src" / "tenugui" / f).read_text(encoding="utf-8") for f in ("core.py", "analysis.py"))
    impl = set(re.findall(r'\btr\("(\w+)"', src)) | set(re.findall(r'"stage": "(\w+)"', src)) | {"correct", "hold"}
    line = re.search(r"stage: ([\w /]+)", guide.section("5", DOC)).group(1)
    assert {x.strip() for x in line.split("/")} == impl


def test_sections_are_in_order():
    nums = [n for n, _ in guide.toc(DOC)]
    assert nums == sorted(nums, key=lambda n: (int(re.match(r"\d+", n).group()), n))


def test_reading_order_points_to_real_sections():
    table = DOC.split("| 作業 | 読む章", 1)[1].split("\n\n", 1)[0]
    refs = {n for cell in re.findall(r"^\|[^|]*\|(.*)\|$", table, re.M) for n in re.findall(r"(?<![\w`])(\d[a-z]?\d?)(?!\w)", cell)}
    assert refs and refs <= {n for n, _ in guide.toc(DOC)}
