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


def tab(root, name):
    nb = next(find(root, "TNotebook"))
    t = next(t for t in nb.tabs() if nb.tab(t, "text") == name)
    nb.select(t)
    root.update()
    return root.nametowidget(t)


def test_synonym_tab_makes_a_rule_file(screen, work, monkeypatch):
    from tkinter import filedialog
    (work / "in.csv").write_text("品番,材質\n1,SUS304\n2,sus-304\n3,ステンレス\n4,SUS304L\n5,鉄\n", encoding="utf-8")
    made = work / "made.toml"
    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **k: str(made))

    def script(root, asked):
        press(root, "<Control-o>")
        t = tab(root, "同義語")
        tree, col = next(find(t, "Treeview")), next(find(t, "TCombobox"))
        push = lambda name: next(find(t, "TButton", name)).invoke()
        push("値を並べる")
        assert col.cget("values") == ("品番", "材質")
        col.set("材質")
        col.event_generate("<<ComboboxSelected>>")
        root.update()
        val = lambda i: tree.item(i, "values")
        pick = lambda *names: (tree.selection_set([i for i in tree.get_children() if val(i)[2].split(" / ")[0] in names]), root.update())
        assert len(tree.get_children()) == 4                              # SUS304 と sus-304 は1行
        entry = next(find(t, "TEntry"))
        pick("ステンレス", "SUS304")
        entry.delete(0, "end")
        entry.insert(0, "SUS304")
        push("まとめる")
        assert asked["yesno"] == []
        asked["answer"] = False
        pick("SUS304L")
        entry.delete(0, "end")
        entry.insert(0, "SUS304")
        push("まとめる")                                                   # 英数字だけ違う値は、まとめる前に聞く
        assert "SUS304L" in asked["yesno"][-1]
        pick("SUS304L")
        assert val(tree.selection()[0])[0] == "未登録"
        push("それぞれ別の正式名にする")
        n = len(asked["yesno"])
        col.set("品番")
        col.event_generate("<<ComboboxSelected>>")                        # 保存前に列を変えようとしたら聞く
        root.update()
        assert len(asked["yesno"]) == n + 1 and col.get() == "材質"
        push("ルールTOMLに保存")
        press(root, "<F5>")
    screen(script)
    assert '"SUS304" = ["ステンレス"]' in made.read_text(encoding="utf-8")
    out = (work / "tenugui_out" / "in_tenugui.csv").read_text(encoding="utf-8-sig")
    assert out == "品番,材質\n1,SUS304\n2,SUS304\n3,SUS304\n4,SUS304L\n5,鉄\n"


def test_masked_shapes_in_screen(screen, work, monkeypatch):
    from tkinter import filedialog
    (work / "in.csv").write_text("型式,得意先\nHX-20A,極秘工業\nhx-20a,極秘(株)\n", encoding="utf-8")
    (work / "ai.toml").write_text('schema_version = 1\n[[field]]\nsrc = "列1"\nsub = [["a", "b"]]\n', encoding="utf-8")
    answers = iter([str(work / "in.csv"), str(work / "ai.toml"), str(work / "tenugui_out" / "in_columns.csv")])
    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **k: str(work / "named.toml"))

    def script(root, asked):
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **k: next(answers))
        press(root, "<Control-o>")
        t = tab(root, "形")
        tree = next(find(t, "Treeview"))
        text = lambda: str([tree.item(i, "values") for i in tree.get_children()])
        next(find(t, "TCheckbutton", "全ての列")).invoke()
        next(find(t, "TButton", "集計する")).invoke()
        assert "極秘" in text()
        next(find(t, "TCheckbutton", "値と列名を伏せる")).invoke()
        assert tree.get_children() == ()                                  # 切り替えたら、前の表は残さない
        next(find(t, "TButton", "集計する")).invoke()
        assert "列1" in text() and "〈漢4〉" in text() and "極秘" not in text() and "型式" not in text() and "HX" not in text()
        next(find(t, "TButton", "伏せた列名を戻す")).invoke()
    screen(script)
    assert 'src = "型式"' in (work / "named.toml").read_text(encoding="utf-8")


def test_new_tabs_fit_in_the_window(screen):
    def script(root, asked):
        for name in ("形", "同義語", "内訳と修正案"):
            for w in [*find(tab(root, name), "TButton"), *find(tab(root, name), "TCheckbutton")]:
                assert w.winfo_ismapped() and w.winfo_width() >= w.winfo_reqwidth(), w.cget("text")
                assert w.winfo_rootx() + w.winfo_width() <= root.winfo_rootx() + root.winfo_width(), w.cget("text")
    screen(script)


def test_share_buttons(screen, work, monkeypatch):
    from tkinter import filedialog
    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **k: str(work / k["initialfile"]))

    def script(root, asked):
        press(root, "<Control-o>")
        next(find(root, "TCombobox")).set(str(work / "r.toml"))
        t = tab(root, "内訳と修正案")
        next(find(t, "TButton", "渡す用: 伏せて")).invoke()
        assert asked["warn"] and not (work / "伏せたレポート.html").exists()          # 変換の前は作らない
        press(root, "<F5>")
        next(find(t, "TButton", "渡す用: 伏せて")).invoke()
        next(find(t, "TButton", "渡す用: 問題だけ")).invoke()
    screen(script)
    assert "abc" in (work / "問題のあるところ.html").read_text(encoding="utf-8")
    masked = (work / "伏せたレポート.html").read_text(encoding="utf-8")
    assert "〈英小3〉" in masked and "len" not in masked.split("</style>")[1]


def test_accepting_candidates_shows_what_changes(screen, work):
    (work / "in.csv").write_text("品番,部品\n1,ケース\n2,ケース\n3,上ケース\n", encoding="utf-8")

    def script(root, asked):
        press(root, "<Control-o>")
        t = tab(root, "同義語")
        tree, col = next(find(t, "Treeview")), next(find(t, "TCombobox"))
        next(find(t, "TButton", "値を並べる")).invoke()
        col.set("部品")
        col.event_generate("<<ComboboxSelected>>")
        root.update()
        asked["answer"] = False
        tree.selection_set(tree.get_children())
        root.update()
        next(find(t, "TButton", "候補のとおりに")).invoke()
        assert "上ケース → ケース" in asked["yesno"][-1]
        assert {tree.item(i, "values")[0] for i in tree.get_children()} == {"候補"}      # 断ったら、何も決まらない
        asked["answer"] = True
    screen(script)
