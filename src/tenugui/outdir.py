"""出力フォルダ。中身は実データなので、git にうっかり入らないようにして作る。"""
from __future__ import annotations

from pathlib import Path

OUT_DIR_NAME = "tenugui_out"
_IGNORE = "# tenugui が作成。このフォルダの中身は実データです（git に入れないための設定）\n*\n"


def default_out_dir(input_path: str | Path) -> Path:
    return Path(input_path).resolve().parent / OUT_DIR_NAME


def make_out_dir(d: str | Path) -> Path:
    """フォルダを作る。名前が tenugui_out なら、中身をすべて除外する .gitignore も置く（あれば触らない）。

    人が選んだ別の名前のフォルダには置かない（ほかのファイルまで git から外れてしまうため）。"""
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    if d.name == OUT_DIR_NAME:
        try:
            with open(d / ".gitignore", "x", encoding="utf-8", newline="\n") as f:
                f.write(_IGNORE)
        except OSError:             # もうある・書けない。変換は止めない
            pass
    return d
