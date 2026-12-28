"""ざっくりUI（tkinter・標準ライブラリのみ）。処理は core/analysis を呼ぶだけの薄い層。

起動: tenugui ui   または   python -m tenugui.ui
"""
from __future__ import annotations

import os
import traceback
from pathlib import Path

from . import __version__, settings
from .analysis import (SHAPE_HEADER, convert_to_files, discard_count, discard_line, discards_of, draft_toml,
                       header_drift, lint, run_tests, shape_table, suggest, try_row, verdict, verify_files)
from .backup import keep_previous
from .cli import resolve_output
from .export import export_tables
from .mask import column_label, masked_survey, masked_table, read_names, unmask_toml, write_names
from .outdir import default_out_dir, make_out_dir
from .share import issues_html, masked_html, masked_result, write_page
from .synonym_board import DONE, Board
from .core import ConfigError, check_header, config_from_dict, is_ignored_column, load_config, read_input, uniquify

PREVIEW_ROWS = 200
# 「文字コード」の選択肢 -> read_input に渡す値。自動 = ルールの設定どおり（書いていなければ自動判定）
ENCODINGS = {"自動": None, "UTF-8": "utf-8-sig", "Shift_JIS（cp932）": "cp932", "EUC-JP": "euc_jp", "UTF-16": "utf-16"}
# キー操作。chozu の画面と同じキーは同じ意味にする（F5 = 主な作業、Ctrl+O = ファイルを選ぶ、Ctrl+C = 表をコピー、F1 = 一覧）
KEY_HELP = ["F5  …  変換", "Ctrl+O  …  入力CSVを選ぶ",
            "Ctrl+C  …  表示中のタブの表をコピー（Excel に貼れます。入力欄や、文字を選んでいるときは、その文字のコピー）",
            "Tab  …  次の欄・ボタンへ", "F1  …  この一覧"]


def to_tsv(tables: list) -> str:
    """表を、Excel にそのまま貼れるタブ区切りにする。セルの中のタブや改行は空白にする（列や行がずれるため）。"""
    def cell(v) -> str:
        return " ".join(str(v).splitlines()).replace("\t", " ")
    return "\n\n".join("\n".join("\t".join(map(cell, r)) for r in (cols, *rows)) for _, cols, rows in tables if rows)


class Model:
    """UIから独立した状態と処理。ウィンドウ無しでテストできる。"""

    def __init__(self) -> None:
        self.cfg = None
        self.encoding: str | None = None    # 画面で選んだ文字コード。None = ルールの設定どおり
        self.input_encoding = None          # 実際にどう読んだか
        self.header: list[str] = []
        self.rows: list[list[str]] = []
        self.out_header: list[str] = []
        self.out_rows: list[list[str]] = []
        self.issues: list[dict] = []
        self.changes: list[dict] = []
        self.verification: dict = {}
        self.kept: Path | None = None
        self.out_path = self.out_dir = self.html_path = ""
        self.groups: list[dict] = []        # 問題の内訳 + 修正案
        self.coverage: list[dict] = []      # 書式の内訳（case 形式の列）
        self.last_csv = ""
        self.last: tuple | None = None      # 直前の変換（渡す用のレポートを作るため）
        self.written: dict[str, tuple[str, int]] = {}   # この画面で書いたファイル -> (入力CSV, 更新時刻)

    def load(self, csv_path: str, toml_path: str) -> None:
        self.cfg = load_config(toml_path) if toml_path else config_from_dict({"schema_version": 1})
        self.header, self.rows, self.input_encoding = read_input(csv_path, self.cfg, encoding=self.encoding)

    def check(self, csv_path: str, toml_path: str) -> list[str]:
        self.load(csv_path, toml_path)
        uh, dups = uniquify(self.header)
        lines = [f"設定OK: field {len(self.cfg.fields)} 件 / derive {len(self.cfg.derives)} 件", self.input_encoding.line()]
        probs = check_header(self.cfg, uh)
        lines += [f"NG {p}" for p in probs]
        t = run_tests(self.cfg)
        if t["total"]:
            lines.append(f"テスト: {t['total'] - t['failed']}/{t['total']} 件 合格")
        for f in t["failures"]:
            lines.append(f"NG テスト {f['name']}: 入力 {f['in']}")
            lines += [f"     {d['column']}: 期待 {d['expected']!r} / 実際 {d['actual']!r}" for d in f["diffs"]]
        lines += [f"注意 {w['code']} {w['where']}: {w['message']}" for w in lint(self.cfg, uh)]
        lines += [f"注意: 列名 {d!r} が重複（#2.. を付けて区別）" for d in dups]
        lines += ["注意 " + discard_line(d) for d in (discards_of(self.cfg, self.header, self.rows) if not probs else [])]
        dr = header_drift(toml_path, self.header) if toml_path else None
        if dr and dr["changed"]:
            lines.append(f"注意 C003 前回(lock)から列が変わっています 増:{dr['added']} 減:{dr['removed']}")
        return lines

    def default_output(self, csv_path: str) -> str:
        return str(default_out_dir(csv_path) / f"{Path(csv_path).stem}_tenugui.csv")

    def overwrites(self, csv_path: str, out_path: str) -> list[str]:
        """変換すると上書きされる、この画面で書いたのではないファイルの名前。

        同じ入力から書き出して、その後だれも触っていないものは入れない。ルールを直しては変換し直すたびに
        確認すると、読まずに「はい」を押すようになるため。"""
        out = Path(out_path)
        found = []
        for p in (out, out.with_suffix(".html"), out.with_suffix(".json"), out.with_name(out.stem + "_fix.csv")):
            try:
                now = p.stat().st_mtime_ns
            except OSError:
                continue
            if self.written.get(os.path.abspath(p)) != (os.path.abspath(csv_path), now):
                found.append(p.name)
        return found

    def _note_written(self, csv_path: str, files: dict) -> None:
        for p in files.values():
            try:
                self.written[os.path.abspath(p)] = (os.path.abspath(csv_path), os.stat(p).st_mtime_ns)
            except (OSError, TypeError):
                pass

    def convert(self, csv_path: str, toml_path: str, out_path: str, verify: bool = False,
                plain_html: bool = False) -> list[str]:
        self.load(csv_path, toml_path)
        uh, _ = uniquify(self.header)
        probs = check_header(self.cfg, uh)
        if probs:
            raise ConfigError(probs)
        out = resolve_output(csv_path, out_path or None, None, False,   # tenugui_out/ が無ければ作る
                             [("設定ファイル", toml_path)] if toml_path else None)
        r = convert_to_files(self.cfg, toml_path, csv_path, self.header, self.rows, out, verify=verify,
                             command="tenugui ui", plain_html=plain_html,
                             input_encoding=self.input_encoding.as_dict())
        self._note_written(csv_path, r["files"])
        self.last, self.last_csv = (self.cfg, self.header, r), csv_path
        self.out_header, self.out_rows = r["out_header"], r["out_rows"]
        self.issues, self.changes, self.verification = r["idicts"], r["changes"], r["verification"]
        self.out_path, self.out_dir, self.html_path = str(out), str(out.parent), r["files"]["html"]
        self.coverage = r["coverage"]
        self.groups = suggest(self.cfg, self.header, self.rows) if r["issues"] else []
        other = [g for g in r["groups"] if not any(
            (g["column"], g["out"], g["code"], g["shape"]) == (x["column"], x["out"], x["code"], x["shape"])
            for x in self.groups)]
        self.groups += [{**g, "suggestion": {"kind": "none", "toml": "", "confidence": "none",
                                             "note": g["hint"] or "自動の案はありません"}} for g in other]
        self.groups.sort(key=lambda g: -g["count"])
        s = self.verification["summary"]
        lines = [f"{len(self.out_rows)} 行を変換 → {out}",
                 f"エラー {r['errors']} 件 / 警告 {r['warnings']} 件"
                 + (f"（{len(self.groups)} 種類 →「内訳と修正案」タブ）" if self.groups else ""),
                 *([f"訂正 {r['provenance']['counts']['correct']} セル / 保留 {r['provenance']['counts']['hold']} セル"
                    f"（修正依頼リスト: {Path(r['files']['fix']).name}。内容は HTML レポートにも出ます）"]
                   + [f"注意 {u['code']} {u['where']}: {u['message']}" for u in r["provenance"]["unused"]]
                   if r["provenance"]["corrections_file"] else []),
                 f"値が変わったセル {len(self.changes)} 件（「変更」タブ）",
                 f"変換前後チェック: {verdict(self.verification)}"
                 f"（違反 {s['violations']} / 欠落 {s['lost_cells']}{discard_count(s)}）→「前後チェック」タブ",
                 f"出力フォルダ: {self.out_dir}（変換結果CSV・HTMLレポート・JSONレポート）",
                 "入力の" + self.input_encoding.line()]
        lines += ["注意 " + discard_line(d) for d in self.verification["discarded"]]
        lines += [f"書式の内訳 {c['column']}: " + " / ".join(f"{x['label']} {x['count']}件" for x in c["cases"])
                  + f" / 不一致 {c['unmatched']}件" for c in self.coverage]
        for b in r["not_idempotent"]:
            lines.append(f"注意 L102 再実行で値が変わる列 {b['column']}: {b['first']!r} → {b['second']!r}")
        return lines

    def share(self, path: str, masked: bool) -> None:
        """直前の変換から、渡す用のレポートを書く。"""
        if self.last is None:
            raise ConfigError(["先に「変換」してください"])
        cfg, header, r = self.last
        if masked:
            write_names(self.last_csv, {column_label(n): c for n, c in enumerate(uniquify(header)[0])})
        write_page(path, masked_html(masked_result(cfg, header, r)) if masked else issues_html(r))

    def verify_disk(self, csv_path: str, toml_path: str, out_path: str) -> dict:
        """ディスク上の出力CSVを読み直し、入力と設定から作り直した結果と突き合わせる。"""
        self.load(csv_path, toml_path)
        self.verification = verify_files(self.cfg, self.header, self.rows, out_path)
        return self.verification

    def row_view(self, n: int) -> list[str]:
        """n行目（1始まり）の前後を列ごとに並べる。変わった列と新しい列だけ。"""
        uh, _ = uniquify(self.header)
        if not (1 <= n <= len(self.rows)) or n > len(self.out_rows):
            return [f"行番号は 1〜{len(self.rows)} で指定してください"]
        before = dict(zip(uh, self.rows[n - 1] + [""] * len(uh)))
        after = dict(zip(self.out_header, self.out_rows[n - 1]))
        lines = [f"{n}行目  {self.rows[n - 1][0] if self.rows[n - 1] else ''}"]
        for c, v in after.items():
            if c not in before:
                lines.append(f"  ＋ {c}: {v!r}")
            elif before[c] != v:
                lines.append(f"  ～ {c}: {before[c]!r} → {v!r}")
        return lines if len(lines) > 1 else lines + ["  （この行で変わった値はありません）"]

    def shapes(self, csv_path: str, toml_path: str, all_columns: bool = False) -> list[tuple]:
        """形の集計（数値を # にしたもの）。行 = (列, 形の種類数, 件数, 形, 例)。"""
        try:
            self.load(csv_path, toml_path)
        except ConfigError:
            self.load(csv_path, "")           # 設定が未完成でも、形の集計は見られるようにする
        return shape_table(self.cfg, self.header, self.rows, all_columns)

    def shapes_masked(self, csv_path: str, toml_path: str, all_columns: bool = False) -> tuple[list[tuple], str]:
        """伏せた形の集計（人や AI に渡すため）と、列名の対応表の場所。"""
        try:
            self.load(csv_path, toml_path)
        except ConfigError:
            self.load(csv_path, "")
        cols, names = masked_survey(self.cfg, self.header, self.rows, all_columns=all_columns, top=50)
        return masked_table(cols), str(write_names(csv_path, names))

    def unmask(self, rules: str, names: str, out: str) -> int:
        """列N で書かれたルールTOMLを、本当の列名に戻して out に書く。戻した名前の数を返す。"""
        try:
            text = Path(rules).read_bytes().decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ConfigError([f"設定ファイルを UTF-8 として読めません: {rules}"]) from None
        new, used = unmask_toml(text, read_names(names))
        self.kept = keep_previous(out, new)      # 上書きする前の控え（無ければ None）
        Path(out).write_bytes(new.encode("utf-8"))
        return len(used)

    def board(self, csv_path: str, toml_path: str, column: str) -> Board:
        self.load(csv_path, toml_path)
        return Board(self.cfg, self.header, self.rows, column)

    def columns(self) -> list[str]:
        """同義語表を作れる列（補助列を除く）。"""
        if self.cfg is None:
            return []
        return [c for c in uniquify(self.header)[0] if not is_ignored_column(self.cfg, c)]

    def group_detail(self, n: int) -> list[str]:
        """問題の内訳 n 番目（0始まり）の説明と修正案。"""
        if not (0 <= n < len(self.groups)):
            return []
        g = self.groups[n]
        sg = g["suggestion"]
        lines = [f"{g['count']} 件  {g['code']}  列 {g['column']}" + (f" → {g['out']}" if g["out"] else "")
                 + (f"  形 {g['shape']}" if g["shape"] else ""),
                 f"例: {' / '.join(g['examples'])}    行: {', '.join(map(str, g['rows']))}",
                 f"内容: {g['message']}", "",
                 f"直し方（確度 {sg['confidence']}）: {sg['note']}"]
        if sg["toml"]:
            lines += ["", "---- 設定に入れる案（確認してから使う） ----", sg["toml"].rstrip()]
        return lines

    def draft(self, csv_path: str, toml_path: str) -> str:
        self.load(csv_path, toml_path)
        return draft_toml(self.cfg, self.header, self.rows)

    def example_value(self, column: str) -> str:
        uh, _ = uniquify(self.header)
        if column not in uh:
            return ""
        i = uh.index(column)
        for r in self.rows:
            if i < len(r) and r[i].strip():
                return r[i]
        return ""

    def try_value(self, toml_path: str, column: str, value: str) -> dict:
        cfg = self.cfg or load_config(toml_path)
        return try_row(cfg, {column: value})

    def source_columns(self) -> list[str]:
        return sorted({f.src for f in self.cfg.fields}) if self.cfg else []


def main() -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk

    m = Model()
    root = tk.Tk()
    root.title(f"Tenugui {__version__} — chozu出力の変換")
    root.geometry("1100x720")

    v_in, v_toml, v_out = tk.StringVar(), tk.StringVar(), tk.StringVar()
    opts = settings.load()["options"]
    v_verify = tk.BooleanVar(value=opts.get("verify", True))
    v_plain = tk.BooleanVar(value=opts.get("plain_html", False))
    v_filter = tk.StringVar(value="すべて")
    v_allcols = tk.BooleanVar(value=opts.get("all_columns", False))

    top = ttk.Frame(root, padding=6)
    top.pack(fill="x")

    def row(r: int, label: str, var: tk.StringVar, browse):
        ttk.Label(top, text=label, width=10).grid(row=r, column=0, sticky="w")
        if var is v_toml:                 # 最近使ったルールTOMLを選べる
            w = ttk.Combobox(top, textvariable=var)
            w.configure(postcommand=lambda: w.configure(values=settings.recent_existing()))
        else:
            w = ttk.Entry(top, textvariable=var)
        w.grid(row=r, column=1, sticky="ew", padx=4, pady=1)
        ttk.Button(top, text="参照", command=browse).grid(row=r, column=2)

    top.columnconfigure(1, weight=1)

    def pick_in():
        p = filedialog.askopenfilename(filetypes=[("CSV", "*.csv"), ("すべて", "*.*")])
        if p:
            v_in.set(p)
            v_out.set(m.default_output(p))   # 入力CSVのあるフォルダの tenugui_out/

    def pick_toml():
        p = filedialog.askopenfilename(filetypes=[("TOML", "*.toml"), ("すべて", "*.*")])
        if p:
            v_toml.set(p)

    def pick_out():
        p = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if p:
            v_out.set(p)

    row(0, "入力CSV", v_in, pick_in)
    row(1, "ルールTOML", v_toml, pick_toml)
    row(2, "出力CSV", v_out, pick_out)
    ttk.Label(top, text="（変換結果CSV・HTMLレポート・JSONレポートを tenugui_out フォルダに出力。無ければ作成）",
              foreground="gray").grid(row=3, column=1, sticky="w")

    bar = ttk.Frame(root, padding=(6, 0))
    bar.pack(fill="x")
    obar = ttk.Frame(root, padding=(6, 2))          # チェックボックスは2段目（1段だと、狭い画面で右のボタンが切れる）
    obar.pack(fill="x")

    nb = ttk.Notebook(root)
    nb.pack(fill="both", expand=True, padx=6, pady=6)

    def make_tree(parent, cols, widths):
        f = ttk.Frame(parent)
        t = ttk.Treeview(f, columns=cols, show="headings")
        for c, w in zip(cols, widths):
            t.heading(c, text=c)
            t.column(c, width=w, anchor="w")
        ys = ttk.Scrollbar(f, orient="vertical", command=t.yview)
        xs = ttk.Scrollbar(f, orient="horizontal", command=t.xview)
        t.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        t.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        f.rowconfigure(0, weight=1)
        f.columnconfigure(0, weight=1)
        return f, t

    # 概要
    tab_log = ttk.Frame(nb)
    log = scrolledtext.ScrolledText(tab_log, wrap="word", state="disabled")
    log.pack(fill="both", expand=True)
    nb.add(tab_log, text="概要")

    def say(lines, clear=True):
        log.configure(state="normal")
        if clear:
            log.delete("1.0", "end")
        log.insert("end", "\n".join(lines) + "\n")
        log.configure(state="disabled")

    # 形（ばらつきの把握）
    tab_shape = ttk.Frame(nb)
    sbar = ttk.Frame(tab_shape, padding=4)
    sbar.pack(fill="x")
    SHAPE_NOTE = "数値を # に置き換えた「形」ごとの件数。形はそのまま pattern に書けます"
    v_shape, v_mask = tk.StringVar(value=SHAPE_NOTE), tk.BooleanVar(value=False)
    f_shape, t_shape = make_tree(tab_shape, ("列", "形の種類", "件数", "形", "例"), (240, 70, 60, 260, 420))
    f_shape.pack(fill="both", expand=True)
    nb.add(tab_shape, text="形")

    # 同義語（人が意味を決めて、同義語表を作る）
    tab_syn = ttk.Frame(nb)
    ybar = ttk.Frame(tab_syn, padding=4)
    ybar.pack(fill="x")
    v_syncol, v_canon = tk.StringVar(), tk.StringVar()
    ttk.Label(ybar, text="列").pack(side="left")
    cb_syn = ttk.Combobox(ybar, textvariable=v_syncol, width=28, state="readonly")
    cb_syn.pack(side="left", padx=4)
    f_syn, t_syn = make_tree(tab_syn, ("状態", "正式名", "値（書き方）", "件数", "出てくる行の例"), (70, 220, 380, 60, 280))
    t_syn.configure(selectmode="extended")
    t_syn.tag_configure("候補", background="#fff4ce")
    t_syn.tag_configure("決定", background="#e3f3e3")
    ebar = ttk.Frame(tab_syn, padding=4)
    ebar.pack(side="bottom", fill="x")
    v_synmsg = tk.StringVar(value="入力CSVを選んで「値を並べる」を押し、列を選んでください")
    ttk.Label(tab_syn, textvariable=v_synmsg).pack(side="bottom", anchor="w", padx=6)
    f_syn.pack(fill="both", expand=True)
    nb.add(tab_syn, text="同義語")
    syn: dict = {"board": None, "column": ""}

    def fill_syn(keep=()):
        b = syn["board"]
        t_syn.delete(*t_syn.get_children())
        rows = b.rows() if b else []
        for n, r in enumerate(rows):
            t_syn.insert("", "end", iid=str(n), tags=(r["state"],), values=(
                r["state"], r["canonical"], " / ".join(r["values"]), r["count"], " / ".join(r["where"])))
        syn["ids"] = [r["id"] for r in rows]
        t_syn.selection_set([str(n) for n, r in enumerate(rows) if r["id"] in keep])
        if b:
            done = sum(r["state"] == DONE for r in rows)
            v_synmsg.set(f"{len(rows)} 種類のうち {done} 種類が決定" + ("（未保存）" if b.dirty else "")
                         + "。同じ意味の行を選んで（Ctrl で複数）、正式名を入れて「まとめる」")

    def syn_selected() -> list[str]:
        return [syn["ids"][int(i)] for i in t_syn.selection()]

    def syn_can_leave() -> bool:
        b = syn["board"]
        return not (b and b.dirty) or messagebox.askyesno(
            "Tenugui", f"列「{b.column}」の同義語表は、まだ保存していません。捨ててよろしいですか？", icon="warning", default="no")

    def syn_load():
        """入力CSVを読み、選んだ列の値を並べる。"""
        if not syn_can_leave():
            return
        syn["board"] = None
        fill_syn()
        m.load(v_in.get(), v_toml.get())
        cols = m.columns()
        cb_syn.configure(values=cols)
        if v_syncol.get() not in cols:
            v_syncol.set("")
            fill_syn()
            v_synmsg.set("列を選んでください")
        else:
            syn["board"] = m.board(v_in.get(), v_toml.get(), v_syncol.get())
            v_canon.set("")
            fill_syn()
        syn["column"] = v_syncol.get()
        nb.select(tab_syn)

    def syn_pick(*_):
        b = syn["board"]
        if b and b.dirty:
            if v_syncol.get() == syn["column"]:
                return
            if not syn_can_leave():
                v_syncol.set(syn["column"])
                return
            b.dirty = False
        guarded(syn_load)()

    def syn_show(*_):
        """選んだ行から、正式名の案を入れる（決まっている名前 → 候補 → いちばん多い書き方）。"""
        sel = syn_selected()
        if syn["board"] and sel:
            rows = [r for r in syn["board"].rows() if r["id"] in sel]
            named = [r["canonical"] for r in rows if r["canonical"]]
            v_canon.set(named[0] if named else max(rows, key=lambda r: r["count"])["values"][0])

    def syn_do(fn):
        def run():
            sel = syn_selected()
            if not syn["board"] or not sel:
                v_synmsg.set("先に、表の行を選んでください")
                return
            try:
                if fn(syn["board"], sel) is not False:
                    fill_syn(sel)
            except ConfigError as e:
                messagebox.showwarning("Tenugui", "\n".join(e.problems))
        return run

    def syn_merge(b, sel):
        name = v_canon.get().strip()
        if not name:
            v_synmsg.set("正式名を入れてください")
            return False
        odd = b.doubtful(sel, name)
        if odd and not messagebox.askyesno(
                "Tenugui", f"「{name}」と、数字や英字だけが違う値があります。別の品番・規格かもしれません。\n\n"
                + "\n".join(f"  {v}" for v in odd[:10]) + (f"\n  ほか {len(odd) - 10} 種類" if len(odd) > 10 else "")
                + "\n\n同じものとしてまとめますか？", icon="warning", default="no"):
            return False
        b.assign(sel, name)

    def syn_accept(b, sel):
        pairs = b.pending(sel)
        if pairs and not messagebox.askyesno(
                "Tenugui", "次の値を、右の正式名に変えます。似ているだけで別のものが混ざっていないか、確かめてください。\n\n"
                + "\n".join(f"  {a} → {c}" for a, c in pairs[:15])
                + (f"\n  ほか {len(pairs) - 15} 種類" if len(pairs) > 15 else "") + "\n\nよろしいですか？", default="no"):
            return False
        if not b.accept(sel):
            v_synmsg.set("選んだ行に「候補」がありません")
            return False

    def syn_save():
        b = syn["board"]
        if not b or not b.canon:
            messagebox.showwarning("Tenugui", "まだ何も決まっていません")
            return
        path = v_toml.get()
        if path:
            text = Path(path).read_bytes().decode("utf-8-sig") if Path(path).is_file() else ""
            b.new_text(text or "schema_version = 1\n")            # 書けないときは、聞く前に知らせる
            lost = b.lost_comments(text)
            if not messagebox.askyesno(
                    "Tenugui", f"ルールTOML に、列「{b.column}」の同義語表を書き込みます。\n\n  {path}\n\n"
                    f"正式名 {len(b.as_table())} 個。ほかの部分は変えません。"
                    + (f"\nこの表の中のコメント {lost} 個は消えます。" if lost else "")):
                return
        else:
            dd = make_out_dir(default_out_dir(v_in.get()))
            path = filedialog.asksaveasfilename(defaultextension=".toml", filetypes=[("TOML", "*.toml")],
                                                initialdir=str(dd), initialfile="rules.toml")
            if not path:
                return
            if Path(path).exists() and not Path(path).read_bytes().strip():
                Path(path).write_text("schema_version = 1\n", encoding="utf-8")
        b.save(path)
        v_toml.set(path)
        remember()
        fill_syn()
        v_synmsg.set(f"保存しました → {path}（「変換」で確かめられます）")

    ttk.Button(ybar, text="値を並べる", command=lambda: guarded(syn_load)()).pack(side="left", padx=4)
    ttk.Label(ybar, text="黄 = 似ている書き方の候補 / 緑 = 決定。大小・全半角・空白・ハイフンの違いは自動で同じ扱い",
              foreground="gray").pack(side="left", padx=6)
    ttk.Label(ebar, text="正式名").pack(side="left")
    e_canon = ttk.Entry(ebar, textvariable=v_canon, width=30)
    e_canon.pack(side="left", padx=4)
    ttk.Button(ebar, text="まとめる", command=syn_do(syn_merge)).pack(side="left", padx=2)
    ttk.Button(ebar, text="候補のとおりに決定", command=syn_do(syn_accept)).pack(side="left", padx=2)
    ttk.Button(ebar, text="それぞれ別の正式名にする", command=syn_do(lambda b, sel: b.assign(sel))).pack(side="left", padx=2)
    ttk.Button(ebar, text="未登録に戻す", command=syn_do(lambda b, sel: b.release(sel))).pack(side="left", padx=2)
    ttk.Button(ebar, text="ルールTOMLに保存", command=lambda: guarded(syn_save)()).pack(side="right", padx=2)
    cb_syn.bind("<<ComboboxSelected>>", syn_pick)
    t_syn.bind("<<TreeviewSelect>>", syn_show)

    # 問題
    tab_iss = ttk.Frame(nb)
    fbar = ttk.Frame(tab_iss)
    fbar.pack(fill="x")
    ttk.Label(fbar, text="表示:").pack(side="left")
    cb = ttk.Combobox(fbar, textvariable=v_filter, values=["すべて", "エラーのみ", "警告のみ"],
                      state="readonly", width=12)
    cb.pack(side="left", padx=4)
    f_iss, t_iss = make_tree(tab_iss, ("sev", "code", "row", "key", "column", "message", "raw"),
                             (40, 55, 50, 110, 170, 380, 220))
    f_iss.pack(fill="both", expand=True)
    nb.add(tab_iss, text="問題")

    def fill_issues(*_):
        t_iss.delete(*t_iss.get_children())
        for i in m.issues:
            if v_filter.get() == "エラーのみ" and i["severity"] != "E":
                continue
            if v_filter.get() == "警告のみ" and i["severity"] != "W":
                continue
            t_iss.insert("", "end", values=(i["severity"], i["code"], i["row"], i["key"],
                                            i["out"] or i["column"], i["message"], i["raw"]))

    cb.bind("<<ComboboxSelected>>", fill_issues)

    # 内訳と修正案
    tab_grp = ttk.Frame(nb)
    f_grp, t_grp = make_tree(tab_grp, ("件数", "コード", "列", "形", "例", "案", "確度"),
                             (50, 55, 220, 200, 260, 110, 60))
    f_grp.pack(fill="both", expand=True)
    gbar = ttk.Frame(tab_grp)
    gbar.pack(fill="x", padx=4)

    def do_share(masked: bool):
        if m.last is None:
            messagebox.showwarning("Tenugui", "先に「変換」してください")
            return
        p = filedialog.asksaveasfilename(
            title="保存先", defaultextension=".html", filetypes=[("HTML", "*.html")],
            initialdir=str(make_out_dir(default_out_dir(v_in.get()))),
            initialfile="伏せたレポート.html" if masked else "問題のあるところ.html")
        if not p:
            return
        if any(os.path.abspath(p) == os.path.abspath(f) for f in m.last[2]["files"].values()):
            messagebox.showwarning("Tenugui", "変換の出力と同じ名前です。別の名前にしてください")
            return
        m.share(p, masked)
        messagebox.showinfo("Tenugui", f"書き出しました:\n{p}\n\n" + (
            "値・列名・行の名前は伏せてあります。渡す前に、一度開いて確かめてください。" if masked else
            "問題のあるところだけです。載っている値と行の名前は本物なので、渡す相手に気をつけてください。"))

    ttk.Button(gbar, text="渡す用: 伏せて書き出す", command=lambda: do_share(True)).pack(side="right", padx=2)
    ttk.Button(gbar, text="渡す用: 問題だけ書き出す", command=lambda: do_share(False)).pack(side="right", padx=2)
    ttk.Label(gbar, text="行を選ぶと、内容と設定の修正案が下に出ます（案は推測です。入れたら「検証」してください）").pack(side="left")
    grp_txt = scrolledtext.ScrolledText(tab_grp, height=11)
    grp_txt.pack(fill="x", padx=4, pady=2)
    nb.add(tab_grp, text="内訳と修正案")
    KIND = {"add_case": "case を足す", "to_case": "case 形式に直す", "to_pattern": "pattern で分ける",
            "use_to": "to で換算", "add_strip_unit": "単位を足す", "add_default_unit": "default_unit",
            "add_synonym": "同義語を足す", "none": "—"}

    def fill_groups():
        t_grp.delete(*t_grp.get_children())
        for n, g in enumerate(m.groups):
            t_grp.insert("", "end", iid=str(n), values=(
                g["count"], g["code"], g["column"] + (f" → {g['out']}" if g["out"] else ""), g["shape"],
                " / ".join(g["examples"]), KIND.get(g["suggestion"]["kind"], g["suggestion"]["kind"]),
                g["suggestion"]["confidence"]))
        grp_txt.delete("1.0", "end")

    def show_group(*_):
        sel = t_grp.selection()
        if sel:
            grp_txt.delete("1.0", "end")
            grp_txt.insert("end", "\n".join(m.group_detail(int(sel[0]))) + "\n")

    t_grp.bind("<<TreeviewSelect>>", show_group)

    # 変更
    f_chg, t_chg = make_tree(nb, ("row", "key", "column", "before", "after"), (50, 120, 200, 260, 260))
    nb.add(f_chg, text="変更")
    # プレビュー
    f_prev = ttk.Frame(nb)
    nb.add(f_prev, text="出力プレビュー")
    prev_holder = {"tree": None}

    def fill_preview():
        for w in f_prev.winfo_children():
            w.destroy()
        f, t = make_tree(f_prev, m.out_header or ("-",), [110] * max(1, len(m.out_header)))
        f.pack(fill="both", expand=True)
        for r in m.out_rows[:PREVIEW_ROWS]:
            t.insert("", "end", values=r)
        prev_holder["tree"] = t

    # 試し打ち
    tab_try = ttk.Frame(nb, padding=6)
    nb.add(tab_try, text="試し打ち")
    v_col, v_val = tk.StringVar(), tk.StringVar()
    ttk.Label(tab_try, text="列").grid(row=0, column=0, sticky="w")
    cb_col = ttk.Combobox(tab_try, textvariable=v_col, width=36)
    cb_col.grid(row=0, column=1, sticky="w", padx=4)
    ttk.Label(tab_try, text="値").grid(row=1, column=0, sticky="w")
    ttk.Entry(tab_try, textvariable=v_val, width=60).grid(row=1, column=1, sticky="w", padx=4, pady=2)
    out_try = scrolledtext.ScrolledText(tab_try, height=22, state="disabled")
    out_try.grid(row=3, column=0, columnspan=3, sticky="nsew", pady=6)
    tab_try.rowconfigure(3, weight=1)
    tab_try.columnconfigure(2, weight=1)

    def try_say(lines):
        out_try.configure(state="normal")
        out_try.delete("1.0", "end")
        out_try.insert("end", "\n".join(lines) + "\n")
        out_try.configure(state="disabled")

    def example():
        if v_col.get():
            v_val.set(m.example_value(v_col.get()))

    def run_try():
        try:
            if not v_toml.get():
                raise ConfigError(["ルールTOMLを指定してください"])
            m.cfg = load_config(v_toml.get())     # 編集直後でも最新のルールで試す
            res = m.try_value(v_toml.get(), v_col.get(), v_val.get())
        except ConfigError as e:
            try_say(["設定エラー:"] + [f"  - {p}" for p in e.problems])
            return
        lines = []
        for col, tr in res["trace"].items():
            lines.append(f"[{col}]")
            lines += [f"   {t['stage']:10s} {t['value']}" for t in tr]
        lines.append("出力: " + str(res["outputs"]))
        lines += [f"  {i['severity']} {i['code']}: {i['message']}  → {i['hint']}" for i in res["issues"]]
        try_say(lines)

    ttk.Button(tab_try, text="入力CSVから例を入れる", command=example).grid(row=0, column=2, sticky="w")
    ttk.Button(tab_try, text="試す", command=run_try).grid(row=2, column=1, sticky="w", padx=4)

    # --- ボタン
    def guarded(fn):
        def inner():
            try:
                if not v_in.get():
                    messagebox.showwarning("Tenugui", "入力CSVを指定してください")
                    return
                m.input_encoding = None
                fn()
                show_encoding()
            except ConfigError as e:
                say(["エラー:"] + [f"  - {p}" for p in e.problems])
                nb.select(tab_log)
            except Exception:
                say(["予期しないエラー:", traceback.format_exc()])
                nb.select(tab_log)
        return inner

    # 前後チェック
    tab_ver = ttk.Frame(nb)
    nb.add(tab_ver, text="前後チェック")
    vbar = ttk.Frame(tab_ver, padding=4)
    vbar.pack(fill="x")
    v_sum = tk.StringVar(value="変換すると、ここに前後の突き合わせ結果が出ます")
    lbl_sum = ttk.Label(vbar, textvariable=v_sum, font=("", 11, "bold"))
    lbl_sum.pack(side="left")
    f_cols, t_cols = make_tree(tab_ver, ("列", "ルール対象", "変更", "欠落", "エラー", "例（前 → 後）"),
                               (220, 80, 60, 60, 60, 520))
    f_cols.pack(fill="both", expand=True)
    ttk.Label(tab_ver, text="違反（あってはならない変化）").pack(anchor="w", padx=4)
    f_vio, t_vio = make_tree(tab_ver, ("種類", "列", "行", "前", "後"), (140, 200, 50, 300, 300))
    f_vio.pack(fill="both", expand=True)
    rbar = ttk.Frame(tab_ver, padding=4)
    rbar.pack(fill="x")
    v_rowno = tk.StringVar(value="1")
    ttk.Label(rbar, text="行を指定して前後を見る:").pack(side="left")
    ttk.Entry(rbar, textvariable=v_rowno, width=6).pack(side="left", padx=4)
    row_txt = scrolledtext.ScrolledText(tab_ver, height=7, state="disabled")

    def show_row():
        try:
            lines = m.row_view(int(v_rowno.get()))
        except ValueError:
            lines = ["行番号は整数で入力してください"]
        row_txt.configure(state="normal")
        row_txt.delete("1.0", "end")
        row_txt.insert("end", "\n".join(lines) + "\n")
        row_txt.configure(state="disabled")

    ttk.Button(rbar, text="見る", command=show_row).pack(side="left")
    row_txt.pack(fill="x", padx=4, pady=2)

    VIO = {"row_count": "行数が変わった", "untouched_changed": "対象外の列が変わった",
           "ng_altered": "抽出NG印が変わった", "column_missing": "列が消えた",
           "output_differs": "出力が設定と食い違う（古い/手編集）"}

    def fill_verify():
        v = m.verification
        if not v:
            return
        s = v["summary"]
        v_sum.set(f"{verdict(v)}  行 {s['rows_in']}→{s['rows_out']} / 変更 {s['changed_cells']} / "
                  f"欠落 {s['lost_cells']}{discard_count(s)} / エラー {s['error_cells']} / 違反 {s['violations']}")
        t_cols.delete(*t_cols.get_children())
        for c in v["columns"]:
            ex = "  /  ".join(f"{a!r} → {b!r}" for a, b in c["sample"])
            t_cols.insert("", "end", values=(c["column"], "○" if c["ruled"] else "", c["changed"],
                                             c["lost"], c["errors"], ex))
        for d in v.get("discarded", []):
            t_cols.insert("", "end", values=(d["column"] + "（一部を捨てた）", "", "", d["count"], "", discard_line(d)))
        for d in v.get("dropped_columns", []):
            t_cols.insert("", "end", values=(d["column"] + "（削除）", "", "", "", d["failed_rows"] or "",
                                             "元の列を削除" + (f"（変換失敗 {d['failed_rows']} 行の元の値は HTML / JSON レポートに記録）"
                                                              if d["failed_rows"] else "")))
        for n in v["new_columns"]:
            t_cols.insert("", "end", values=(n["column"] + "（新規）", "", "", "", "",
                                             f"{n['filled']}/{n['rows']} 行に値"))
        t_vio.delete(*t_vio.get_children())
        for x in v["violations"]:
            t_vio.insert("", "end", values=(VIO.get(x["kind"], x["kind"]), x["column"], x["row"],
                                            x["before"], x["after"]))

    def do_verify_disk():
        if not v_out.get():
            messagebox.showwarning("Tenugui", "出力CSVを指定してください")
            return
        if not Path(v_out.get()).exists():
            messagebox.showwarning("Tenugui", "出力CSVがまだありません。先に「変換」してください")
            return
        m.verify_disk(v_in.get(), v_toml.get(), v_out.get())
        fill_verify()

    ttk.Button(vbar, text="出力CSVを読み直して検証", command=guarded(do_verify_disk)).pack(side="right")

    def refresh_cols():
        cb_col.configure(values=m.source_columns())

    def remember():
        """今のチェックボックスと、読めたルールTOMLを覚える。"""
        settings.update(options={"verify": bool(v_verify.get()), "plain_html": bool(v_plain.get()),
                                 "all_columns": bool(v_allcols.get())})
        if v_toml.get() and Path(v_toml.get()).is_file():
            settings.add_recent(v_toml.get())

    def do_check():
        say(m.check(v_in.get(), v_toml.get()))
        refresh_cols()
        nb.select(tab_log)

    def do_convert():
        if not v_out.get():
            messagebox.showwarning("Tenugui", "出力CSVを指定してください")
            return
        found = m.overwrites(v_in.get(), v_out.get())
        if found and not messagebox.askyesno(
                "Tenugui", "前の結果を上書きします。よろしいですか？\n\n" + "\n".join(f"  {n}" for n in found)
                + f"\n\nフォルダ: {Path(v_out.get()).parent}", icon="warning", default="no"):
            return
        remember()
        lines = m.convert(v_in.get(), v_toml.get(), v_out.get(), v_verify.get(), v_plain.get())
        say(lines)
        fill_issues()
        fill_groups()
        t_chg.delete(*t_chg.get_children())
        for c in m.changes:
            t_chg.insert("", "end", values=(c["row"], c["key"], c["column"], c["before"], c["after"]))
        fill_preview()
        fill_verify()
        refresh_cols()
        nb.select(tab_ver if not m.verification["ok"] else (tab_grp if m.groups else tab_log))

    def do_shapes():
        if v_mask.get():
            rows, names = m.shapes_masked(v_in.get(), v_toml.get(), v_allcols.get())
            v_shape.set(f"伏せた集計。例は架空の値です。列名の対応表（渡さない）: {Path(names).name}")
        else:
            rows = m.shapes(v_in.get(), v_toml.get(), v_allcols.get())
            v_shape.set(SHAPE_NOTE)
        t_shape.delete(*t_shape.get_children())
        for r in rows:
            t_shape.insert("", "end", values=r)
        refresh_cols()
        nb.select(tab_shape)

    ttk.Checkbutton(sbar, text="全ての列", variable=v_allcols).pack(side="right")
    ttk.Button(sbar, text="集計する", command=guarded(do_shapes)).pack(side="right", padx=4)
    ttk.Button(sbar, text="伏せた列名を戻す", command=lambda: guarded(do_unmask)()).pack(side="right", padx=4)
    # 伏せるかどうかは覚えない。「伏せたつもり」を防ぐため、切り替えたら前の表を消す
    ttk.Checkbutton(sbar, text="値と列名を伏せる", variable=v_mask, command=lambda: (
        t_shape.delete(*t_shape.get_children()), v_shape.set("「集計する」を押してください"))).pack(side="right")
    ttk.Label(sbar, textvariable=v_shape).pack(side="left")

    def do_unmask():
        dd = make_out_dir(default_out_dir(v_in.get()))
        rules = filedialog.askopenfilename(title="列1、列2 … で書かれたルールTOML", filetypes=[("TOML", "*.toml"), ("すべて", "*.*")])
        names = rules and filedialog.askopenfilename(title="列名の対応表（_columns.csv）", initialdir=str(dd),
                                                     filetypes=[("対応表", "*_columns*.csv"), ("すべて", "*.*")])
        out = names and filedialog.asksaveasfilename(title="戻したルールTOML の保存先", defaultextension=".toml",
                                                     initialdir=str(dd), initialfile=f"{Path(rules).stem}_named.toml",
                                                     filetypes=[("TOML", "*.toml")])
        if out:
            n = m.unmask(rules, names, out)
            v_toml.set(out)
            say([f"列名を {n} 個戻しました → {out}", *([f"前のファイルは控えに残しました → {m.kept}"] if m.kept else []),
                 "ルールTOML に指定しました。「検証」で確かめてください。"])
            nb.select(tab_log)

    def do_draft():
        text = m.draft(v_in.get(), v_toml.get())
        dd = default_out_dir(v_in.get())
        make_out_dir(dd)
        p = filedialog.asksaveasfilename(defaultextension=".toml", filetypes=[("TOML", "*.toml")],
                                         initialdir=str(dd), initialfile="draft.toml")
        if p:
            old = keep_previous(p, text)
            Path(p).write_text(text, encoding="utf-8")
            summary = [ln.lstrip("# ") for ln in text.splitlines() if ln.startswith("# 列ごとの結果")]      # 列ごとの結果の件数
            say([f"下書きを書きました → {p}", *([f"前のファイルは控えに残しました → {old}"] if old else []), *summary,
                 "「要確認」の列を見直してから、ルールTOMLに指定して「検証」してください。"])
            v_toml.set(p)

    ttk.Button(bar, text="形を集計", command=guarded(do_shapes)).pack(side="left", padx=2)
    ttk.Button(bar, text="検証", command=guarded(do_check)).pack(side="left", padx=2)
    ttk.Button(bar, text="変換 (F5)", command=guarded(do_convert)).pack(side="left", padx=2)
    ttk.Button(bar, text="下書きを作る", command=guarded(do_draft)).pack(side="left", padx=2)
    ttk.Checkbutton(obar, text="再実行の安定性も確認", variable=v_verify).pack(side="left", padx=(2, 10))
    ttk.Checkbutton(obar, text="HTMLを圧縮しない", variable=v_plain).pack(side="left")
    v_enc, v_enc_result = tk.StringVar(value="自動"), tk.StringVar(value="")
    ttk.Label(obar, text="入力の文字コード:").pack(side="left", padx=(16, 4))
    cb_enc = ttk.Combobox(obar, textvariable=v_enc, values=list(ENCODINGS), state="readonly", width=18)
    cb_enc.pack(side="left")
    ttk.Label(obar, textvariable=v_enc_result, foreground="gray").pack(side="left", padx=6)

    def pick_encoding(*_):
        m.encoding = ENCODINGS[v_enc.get()]
        v_enc_result.set("")

    def show_encoding():
        """どう読んだかを、選ぶ欄の横に出す。"""
        v_enc_result.set("→ " + m.input_encoding.line().removeprefix("文字コード: ").split("。")[0] if m.input_encoding else "")

    cb_enc.bind("<<ComboboxSelected>>", pick_encoding)
    # 別の CSV を選んだら自動に戻す（前のファイルのために選んだ文字コードで、次のファイルを読まない）
    v_in.trace_add("write", lambda *_: (v_enc.set("自動"), pick_encoding()))

    def open_out_dir():
        d = m.out_dir or (str(default_out_dir(v_in.get())) if v_in.get() else "")
        if not d or not Path(d).exists():
            messagebox.showinfo("Tenugui", "出力フォルダはまだありません（変換すると作られます）")
            return
        import os
        import subprocess
        import sys
        if hasattr(os, "startfile"):
            os.startfile(d)                                   # Windows
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", d])

    def open_report():
        if not m.html_path or not Path(m.html_path).exists():
            messagebox.showinfo("Tenugui", "レポートはまだありません（変換すると作られます）")
            return
        import webbrowser
        webbrowser.open(Path(m.html_path).resolve().as_uri())

    # 表示中のタブの表を書き出す（画面に出ている内容そのまま。「問題」は絞り込み後、「出力プレビュー」は先頭 PREVIEW_ROWS 行）
    def tab_tables() -> tuple[str, list]:
        cur = nb.nametowidget(nb.select())
        name = nb.tab(cur, "text")
        trees = {tab_shape: [("形", t_shape)], tab_syn: [("同義語", t_syn)], tab_iss: [("問題", t_iss)], tab_grp: [("内訳と修正案", t_grp)],
                 f_chg: [("変更", t_chg)], f_prev: [("出力プレビュー", prev_holder["tree"])],
                 tab_ver: [("前後チェック_列", t_cols), ("前後チェック_違反", t_vio)]}.get(cur, [])
        return name, [(n, list(t.cget("columns")), [list(t.item(i, "values")) for i in t.get_children()])
                      for n, t in trees if t is not None]

    def do_export():
        name, tables = tab_tables()
        if not tables:
            messagebox.showinfo("Tenugui", f"「{name}」タブは表ではないので書き出せません（表のあるタブを開いてください）")
            return
        if not any(rows for _, _, rows in tables):
            messagebox.showinfo("Tenugui", f"「{name}」タブにまだ何も表示されていません")
            return
        dd = default_out_dir(v_in.get()) if v_in.get() else Path.cwd()
        make_out_dir(dd)
        stem = Path(v_in.get()).stem + "_" if v_in.get() else ""
        if name == "形" and v_mask.get():         # 渡すためのファイルなので、入力のファイル名も入れない
            stem, name = "", "伏せた集計"
        p = filedialog.asksaveasfilename(defaultextension=".xlsx", initialdir=str(dd),
                                         initialfile=f"{stem}{name}.xlsx",
                                         filetypes=[("Excel", "*.xlsx"), ("CSV", "*.csv")])
        if not p:
            return
        try:
            files = export_tables(p, tables)
        except PermissionError:
            messagebox.showerror("Tenugui", f"書き込めません（Excel で開いたままになっていませんか）: {p}")
            return
        messagebox.showinfo("Tenugui", "書き出しました:\n" + "\n".join(map(str, files)))

    def do_copy():
        """表示中のタブの表をクリップボードへ。Excel に貼れるタブ区切り。"""
        name, tables = tab_tables()
        text = to_tsv(tables)
        if text:
            root.clipboard_clear()
            root.clipboard_append(text)
        btn_copy.configure(text="コピーしました" if text else "表がありません")
        root.after(1500, lambda: btn_copy.configure(text="コピー (Ctrl+C)"))

    def on_copy(event):
        """入力欄や、文字を選んである欄では、ふつうの Ctrl+C に任せる。"""
        try:
            cls = event.widget.winfo_class()
            if cls in ("Entry", "TEntry", "TCombobox") or (cls == "Text" and event.widget.tag_ranges("sel")):
                return None
        except (AttributeError, tk.TclError):
            return None
        do_copy()
        return "break"

    def key(fn):
        def run(_event=None):
            fn()
            return "break"
        return run

    root.protocol("WM_DELETE_WINDOW", lambda: syn_can_leave() and root.destroy())
    root.bind("<F5>", key(guarded(do_convert)))
    root.bind("<F1>", key(lambda: messagebox.showinfo("キーの一覧", "\n".join(KEY_HELP))))
    for seq in ("<Control-o>", "<Control-O>"):           # Caps Lock が入っていると大文字で届く
        root.bind(seq, key(pick_in))
    for seq in ("<Control-c>", "<Control-C>"):
        root.bind(seq, on_copy)

    btn_copy = ttk.Button(bar, text="コピー (Ctrl+C)", width=16, command=do_copy)
    btn_copy.pack(side="right", padx=2)
    ttk.Button(bar, text="出力フォルダを開く", command=open_out_dir).pack(side="right", padx=2)
    ttk.Button(bar, text="表示中のタブを書き出す", command=do_export).pack(side="right", padx=2)
    ttk.Button(bar, text="レポートを開く", command=open_report).pack(side="right", padx=2)

    say(["1. 入力CSV（chozuの出力）を選ぶ",
         "2. 「形を集計」で、ばらつきのある列と値の形を見る（ルールTOMLが無くても使えます）",
         "3. ルールTOMLを選ぶ。まだ無ければ「下書きを作る」でCSVの実態から作れます",
         "   値の言い換え（ステンレス = SUS304 など）は「同義語」タブで、選んで正式名を付けるだけで表になります",
         "4. 「検証」→「変換」。問題は「内訳と修正案」タブに種類ごとにまとまり、行を選ぶと直し方の案が出ます",
         "5. 「レポートを開く」で、色付きのHTMLレポートをブラウザで見られます",
         "6. 値の調整は「試し打ち」タブで1つずつ",
         "", "キーの一覧: F1", "設定の書き方: コマンドで tenugui schema"])
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
