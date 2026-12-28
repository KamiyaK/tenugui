"""人が手直ししたかもしれないファイルを上書きする前に、控えを残す。"""
from __future__ import annotations

from pathlib import Path


def keep_previous(path: str | Path, new: str) -> Path | None:
    """path に new を書く前に呼ぶ。中身が違うファイルがもうあれば、別の名前で控えを残してその場所を返す。

    控えは draft.bak1.toml、draft.bak2.toml … と番号を増やし、前の控えを上書きしない。"""
    p = Path(path)
    if not p.is_file():
        return None
    old = p.read_bytes()
    if old.replace(b"\r\n", b"\n") == new.replace("\r\n", "\n").encode("utf-8") or not old.strip():
        return None
    n = 1
    while True:
        b = p.with_name(f"{p.stem}.bak{n}{p.suffix}")
        try:
            with open(b, "xb") as f:
                f.write(old)
            return b
        except FileExistsError:
            n += 1
