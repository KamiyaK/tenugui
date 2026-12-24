import os
import time
from pathlib import Path

import pytest

# CI で 1 にする。前提がそろっているはずの場所で、飛ばされたテストを「通った」ことにしないため
STRICT = os.environ.get("TENUGUI_STRICT_TESTS") == "1"
# OS の違いで動かせないもの（Windows には SIGALRM が無い）だけは、飛ばしてよい
SKIP_OK = ("時間制限に SIGALRM を使う",)


def pytest_configure(config):
    if STRICT:
        import tenugui
        if Path(tenugui.__file__).is_relative_to(Path(__file__).parents[1] / "src"):
            pytest.exit("入れたパッケージではなく src/ の tenugui を読んでいます（-o pythonpath= を付ける）", returncode=3)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    report = (yield).get_result()
    if STRICT and report.skipped and not hasattr(report, "wasxfail"):
        reason = report.longrepr[2] if isinstance(report.longrepr, tuple) else str(report.longrepr)
        if not any(ok in reason for ok in SKIP_OK):
            report.outcome = "failed"
            report.longrepr = f"CI では飛ばさない: {reason}"

# Tcl・Tk の起動用ファイル(init.tcl など)が一時的に読めなかったときのメッセージ
_TCL_STARTUP_ERRORS = (
    "Can't find a usable",
    'invalid command name "tcl_findLibrary"',   # init.tcl が読めず、そこで定義される手続きが無い
    "couldn't read file",       # auto.tcl などが直接読めなかった
)


def _is_tcl_startup_error(e: Exception) -> bool:
    return any(s in str(e) for s in _TCL_STARTUP_ERRORS)


def _retrying_tk() -> None:
    """GitHub Actions の Windows（Python 3.13）で、Tk の窓を作るときにまれに
    「Can't find a usable init.tcl ... couldn't read file ...: No error」や、3.11 では
    「Can't find a usable tk.tcl ... ttk/winTheme.tcl: no such file」で失敗する（ファイルはある。
    init.tcl が読めなかった場合は、そこで定義される tcl_findLibrary が無いとして
    「invalid command name "tcl_findLibrary"」の形でも出る。
    同じテストが別の実行では通る）。テストのときだけ、この失敗に限って作り直す。tenugui 本体は変えない（chozu のテストと同じ対処）。"""
    try:
        import tkinter
    except ImportError:
        return
    base = tkinter.Tk

    class Tk(base):
        def __init__(self, *args, **kwargs):
            for attempt in range(4):
                try:
                    super().__init__(*args, **kwargs)
                    return
                except tkinter.TclError as e:
                    # init.tcl / tk.tcl / ttk のテーマ等、Tcl・Tk の起動用ファイルが一時的に読めない失敗だけ
                    if not _is_tcl_startup_error(e) or attempt == 3:
                        raise
                    time.sleep(0.5 * (attempt + 1))

    tkinter.Tk = Tk


_retrying_tk()


@pytest.fixture(autouse=True)
def _ui_settings_in_tmp(tmp_path_factory, monkeypatch):
    """テストが、使っている人の UI の設定を読んだり書き換えたりしないようにする。"""
    monkeypatch.setenv("TENUGUI_UI_SETTINGS", str(tmp_path_factory.mktemp("ui") / "ui.json"))
