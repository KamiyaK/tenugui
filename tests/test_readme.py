"""README と USER_GUIDE の例が、書いてあるとおりに動くこと。"""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

import tenugui
from tenugui import schema
from tenugui.cli import main
from tenugui.core import config_from_dict, load_config, read_csv
from tenugui.corrections import parse_corrections

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
GUIDE = (ROOT / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")
EX = ROOT / "examples"


def table(n: int) -> list[list[str]]:
    """README の n 番目の表(先頭2つが、変換の前と後)。"""
    found = re.findall(r"(?:^\|.*\n)+", README, re.M)[n]
    rows = [[c.strip() for c in line.strip("|").split("|")] for line in found.strip().splitlines()]
    return [rows[0], *rows[2:]]


def test_before_and_after_tables_are_real(tmp_path):
    drop = lambda rows: [r[:-1] for r in rows]                       # 備考の列は README では省いてある
    header, rows = read_csv(EX / "quickstart_input.csv", "utf-8-sig")
    assert table(0) == drop([header, *rows])
    assert main(["convert", str(EX / "quickstart_input.csv"), "-c", str(EX / "quickstart.toml"),
                 "--out-dir", str(tmp_path)]) == 0
    header, rows = read_csv(tmp_path / "quickstart_input_tenugui.csv", "utf-8-sig")
    after = table(1)
    assert [[c.removeprefix("⚠ ") for c in r] for r in after] == drop([header, *rows])
    marked = [c for r in after for c in r if c.startswith("⚠")]
    assert marked == ["⚠ ステンレス", "⚠ 約1200mm"]


def test_shown_console_output_is_real(tmp_path, capsys):
    main(["convert", str(EX / "quickstart_input.csv"), "-c", str(EX / "quickstart.toml"), "--out-dir", str(tmp_path)])
    out = capsys.readouterr().out.replace(str(tmp_path) + "\\", "examples/tenugui_out/")      # Windows の区切り
    assert "```\n" + out.replace(str(tmp_path), "examples/tenugui_out") + "```" in README     # 1行も省かない


def test_rules_in_readme_are_the_example_file():
    shown = tomllib.loads(re.search(r"```toml\n(.*?)```", README, re.S).group(1))
    assert shown == tomllib.loads((EX / "quickstart.toml").read_text(encoding="utf-8"))
    load_config(EX / "quickstart.toml")


BLOCKS = re.findall(r"```toml\n(.*?)```", GUIDE, re.S)


@pytest.mark.parametrize("n", range(len(BLOCKS)))
def test_guide_examples_are_valid(n):
    raw = tomllib.loads(BLOCKS[n])
    if "correct" in raw or "hold" in raw:
        assert parse_corrections(raw)[1] == []
        return
    cfg = config_from_dict(raw)
    from tenugui.analysis import run_tests
    assert run_tests(cfg)["failed"] == 0


def test_codes_and_settings_in_guide_exist():
    assert set(re.findall(r"`([CL]\d{3})`", GUIDE)) <= set(schema.CODES)
    sec = GUIDE.split("### 全体の設定", 1)[1].split("\n### ", 1)[0]
    keys = {k for row in re.findall(r"^\| (`.*?) \|", sec, re.M) for k in re.findall(r"`(\w+)`", row)}
    assert keys == set(schema.SETTINGS) - {"keep"}                   # keep は passthrough の行で説明している


@pytest.mark.parametrize("doc", [README, GUIDE])
def test_links_inside_the_page(doc):
    """目次などのページ内リンク。GitHub は見出しの記号を消し、空白を - にする。"""
    slug = lambda h: re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-")
    heads = {slug(h) for h in re.findall(r"^#{1,4} (.*)$", re.sub(r"```.*?```", "", doc, flags=re.S), re.M)}
    links = set(re.findall(r"\]\(#([^)]+)\)", doc))
    assert links and links <= heads, links - heads


def test_readme_links_work_on_pypi_and_version_is_current():
    """PyPI のページでは相対リンクが切れる。固定の例の版も、今の版に合わせる。"""
    assert re.findall(r"\]\((?!https?://|#)[^)]*\)", README) == []
    for path in re.findall(r"KamiyaK/tenugui/(?:blob/)?main/([\w./-]+)", README + GUIDE):
        assert (ROOT / path).exists(), path
    assert f"tenugui=={tenugui.__version__}" in README
