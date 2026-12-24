"""UI が覚えておく設定（tkinter に依存しない）。自分のPCのユーザーフォルダに、小さな JSON を1つ置くだけ。

覚えるもの: チェックボックス、最近使ったルールTOMLの場所（5件まで）。
覚えないもの: 入力CSV・出力CSV。前のデータの続きで処理してしまう事故を防ぐため。

読めない・壊れている・書けないときは、黙って初期値で動く（覚える機能の都合で本来の仕事を止めない）。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

RECENT_MAX = 5
ENV_PATH = "TENUGUI_UI_SETTINGS"       # 保存先のファイルを変える環境変数（テストや、共用PCで分けたいとき）


def settings_path() -> Path:
    override = os.environ.get(ENV_PATH)
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "tenugui" / "ui.json"


def load() -> dict:
    """{"options": {名前: bool}, "recent": [場所, ...]}。形の合わない項目は捨てる（別の版のものでも動く）。"""
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError, RuntimeError, RecursionError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    opts, recent = data.get("options"), data.get("recent")
    return {"options": {k: v for k, v in opts.items() if isinstance(v, bool)} if isinstance(opts, dict) else {},
            "recent": [p for p in recent if isinstance(p, str) and p][:RECENT_MAX] if isinstance(recent, list) else []}


def update(**changes) -> bool:
    """渡した項目だけを書き換える。書けたら True。別名で書いてから置き換えるので、途中で落ちても壊れない。"""
    tmp = None
    try:
        path = settings_path()
        data = {**load(), **changes}
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".ui-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except (OSError, ValueError, RuntimeError):
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        return False


def add_recent(path: str | Path) -> bool:
    """最近使ったルールTOMLの先頭に入れる（同じものは1件にまとめる）。"""
    new = os.path.abspath(path)
    rest = [p for p in load()["recent"] if os.path.normcase(p) != os.path.normcase(new)]
    return update(recent=[new, *rest][:RECENT_MAX])


def recent_existing() -> list[str]:
    """最近使ったルールTOMLのうち、今もあるもの。"""
    return [p for p in load()["recent"] if os.path.isfile(p)]
