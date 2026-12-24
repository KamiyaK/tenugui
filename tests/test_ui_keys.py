"""UI: キー操作・コピー・上書きの確認・設定を覚える。本物の tkinter で画面を作って動かす
（画面の無い環境では、画面を使うテストだけ飛ばす。Windows の CI では動く）。"""
from __future__ import annotations

import json
import os
import time

import pytest

from tenugui import settings
from tenugui.ui import Model, to_tsv


@pytest.fixture
def work(tmp_path):
    (tmp_path / "in.csv").write_text("key,len\nA,40mm\nB,abc\n001,4cm\n", encoding="utf-8-sig")
    (tmp_path / "r.toml").write_text('schema_version = 1\n[[field]]\nsrc = "len"\nto = "mm"\n', encoding="utf-8")
    return tmp_path


# ---------------------------------------------------------------- 画面なし
def test_settings_survive_broken_files():
    p = settings.settings_path()
    assert settings.load() == {"options": {}, "recent": []}
    for bad in ("{", "[]", '{"options": 3, "recent": {"a": 1}}', '{"options": {"x": "y"}, "recent": [1, ""]}', "\x00"):
        p.write_text(bad, encoding="utf-8")
        assert settings.load() == {"options": {}, "recent": []}
    assert settings.update(options={"verify": False}) and settings.load()["options"] == {"verify": False}
    assert [x.name for x in p.parent.iterdir()] == [p.name]           # 途中のファイルを残さない


def test_settings_that_cannot_be_written_do_not_raise(tmp_path, monkeypatch):
    (tmp_path / "file").write_text("x")
    monkeypatch.setenv(settings.ENV_PATH, str(tmp_path / "file" / "ui.json"))
    assert settings.update(options={}) is False and settings.add_recent("a.toml") is False


def test_recent_keeps_five_newest_and_hides_missing(tmp_path):
    files = [tmp_path / f"{n}.toml" for n in range(7)]
    for f in files:
        f.write_text("")
        settings.add_recent(f)
    settings.add_recent(files[4])
    assert [os.path.basename(p) for p in settings.load()["recent"]] == ["4.toml", "6.toml", "5.toml", "3.toml", "2.toml"]
    files[6].unlink()
    assert [os.path.basename(p) for p in settings.recent_existing()] == ["4.toml", "5.toml", "3.toml", "2.toml"]


def test_overwrite_is_asked_only_for_files_not_written_here(work):
    csv, toml, out = str(work / "in.csv"), str(work / "r.toml"), str(work / "tenugui_out" / "in_tenugui.csv")
    m = Model()
    assert m.overwrites(csv, out) == []
    m.convert(csv, toml, out)
    assert m.overwrites(csv, out) == []                                # 直して変換し直すたびには聞かない
    assert len(m.overwrites(str(work / "other.csv"), out)) == 3        # 別の入力の結果で消すとき
    assert len(Model().overwrites(csv, out)) == 3                      # 前に開いた画面の結果
    t = time.time() + 5
    os.utime(out, (t, t))                                              # 手で直した
    assert m.overwrites(csv, out) == ["in_tenugui.csv"]


def test_to_tsv_keeps_rows_and_columns():
    assert to_tsv([("a", ["x", "y"], [["1\t2", "a\nb"], ["", "001"]]), ("b", ["z"], [])]) == "x\ty\n1 2\ta b\n\t001"
    assert to_tsv([]) == ""


# ---------------------------------------------------------------- 本物の画面
@pytest.fixture
def screen(work, monkeypatch):
    tk = pytest.importorskip("tkinter")
    from tkinter import filedialog, messagebox
    try:
        tk.Tk().destroy()
    except tk.TclError as e:
        if "display" not in str(e):            # 画面が無いとき以外は、飛ばさずに落とす
            raise
        pytest.skip(f"画面が無い: {e}")
    asked = {"yesno": [], "info": [], "warn": [], "answer": True}
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: asked["yesno"].append(a[1]) or asked["answer"])
    monkeypatch.setattr(messagebox, "showinfo", lambda *a, **k: asked["info"].append(a[1]))
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **k: asked["warn"].append(a[1]))
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **k: str(work / "in.csv"))

    def run(script):
        """画面を作り、mainloop の代わりに script(root, asked) を動かす。"""
        import tenugui.ui as ui

        def loop(root, n=0):
            root.update()
            try:
                script(root, asked)
            finally:
                root.destroy()
        monkeypatch.setattr(tk.Tk, "mainloop", loop)
        ui.main()
        return asked
    return run


def find(w, cls, text=None):
    for c in w.winfo_children():
        if c.winfo_class() == cls and (text is None or str(c.cget("text")).startswith(text)):
            yield c
        yield from find(c, cls, text)


def press(root, seq, widget=None):
    w = widget or root
    w.focus_force()
    root.update()
    w.event_generate(seq)
    root.update()


def test_keys_convert_copy_and_remember(screen, work):
    out = work / "tenugui_out" / "in_tenugui.csv"

    def script(root, asked):
        press(root, "<Control-o>")
        assert root.globalgetvar(str(next(find(root, "TEntry")).cget("textvariable"))) == str(work / "in.csv")
        combo = next(find(root, "TCombobox"))
        combo.set(str(work / "r.toml"))
        next(find(root, "TCheckbutton", "HTMLを圧縮しない")).invoke()
        press(root, "<F5>")
        assert out.exists() and asked["yesno"] == [] and asked["warn"] == []
        nb = next(find(root, "TNotebook"))
        nb.select(next(t for t in nb.tabs() if nb.tab(t, "text") == "出力プレビュー"))
        press(root, "<Control-c>")
        assert root.clipboard_get() == "key\tlen\nA\t40\nB\tabc\n001\t40"
        entry = next(find(root, "TEntry"))
        entry.selection_range(0, 3)
        press(root, "<Control-c>", entry)                       # 入力欄では、選んだ文字のコピー
        assert root.clipboard_get() == str(work / "in.csv")[:3]
        press(root, "<F1>")
        assert "F5" in asked["info"][-1]
    screen(script)
    saved = json.loads(settings.settings_path().read_text(encoding="utf-8"))
    assert saved["options"]["plain_html"] is True and saved["recent"] == [str(work / "r.toml")]

    before = out.read_bytes(), out.stat().st_mtime_ns

    def again(root, asked):
        assert next(find(root, "TCheckbutton", "HTMLを圧縮しない")).instate(["selected"])       # 覚えている
        assert next(find(root, "TEntry")).get() == ""                                          # 入力CSVは覚えない
        combo = next(find(root, "TCombobox"))
        combo.tk.call(str(combo.cget("postcommand")))
        assert combo.cget("values") == (str(work / "r.toml"),)
        combo.set(str(work / "r.toml"))
        press(root, "<Control-o>")
        asked["answer"] = False
        press(root, "<F5>")
        assert len(asked["yesno"]) == 1 and "in_tenugui.csv" in asked["yesno"][0]
        assert (out.read_bytes(), out.stat().st_mtime_ns) == before                            # 「いいえ」なら触らない
        asked["answer"] = True
        press(root, "<F5>")
        press(root, "<F5>")                                                                    # 2回目からは聞かない
        assert len(asked["yesno"]) == 2 and out.stat().st_mtime_ns != before[1]
    screen(again)


def test_every_button_fits_in_the_window(screen):
    """ボタンを足したときに、端のボタンが画面の外へ押し出されないように。"""
    def script(root, asked):
        for w in [*find(root, "TButton"), *find(root, "TCheckbutton")]:
            if w.winfo_ismapped():
                assert w.winfo_width() >= w.winfo_reqwidth(), w.cget("text")
                assert w.winfo_rootx() + w.winfo_width() <= root.winfo_rootx() + root.winfo_width(), w.cget("text")
        shown = {str(w.cget("text")) for w in find(root, "TButton") if w.winfo_ismapped()}
        assert {"変換 (F5)", "レポートを開く", "出力フォルダを開く", "コピー (Ctrl+C)"} <= shown
    screen(script)


def test_encoding_is_shown_and_can_be_chosen(screen, work):
    (work / "in.csv").write_bytes("品番,len\n1,40mm\n".encode("euc_jp"))           # cp932 でも読める短いファイル
    (work / "other.csv").write_text("k,len\nA,4cm\n", encoding="utf-8")

    def script(root, asked):
        log = next(w for w in find(root, "Text"))
        enc = next(w for w in find(root, "TCombobox") if "EUC-JP" in w.cget("values"))
        labels = lambda: [str(w.cget("text")) for w in find(root, "TLabel")]
        press(root, "<Control-o>")
        next(find(root, "TButton", "形を集計")).invoke()
        assert "決められません" in log.get("1.0", "end") and "品番" in log.get("1.0", "end")
        enc.set("EUC-JP")
        enc.event_generate("<<ComboboxSelected>>")
        next(find(root, "TButton", "形を集計")).invoke()
        assert "→ EUC-JP（指定どおり）" in labels()
        next(find(root, "TEntry")).delete(0, "end")
        next(find(root, "TEntry")).insert(0, str(work / "other.csv"))
        assert enc.get() == "自動"                                                 # 次のファイルまで持ち越さない
        next(find(root, "TButton", "形を集計")).invoke()
        assert "→ UTF-8（自動判定）" in labels()
    screen(script)
