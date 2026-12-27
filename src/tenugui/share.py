"""渡すためのまとめ: 問題のあるセルだけのレポートと、値も列名も伏せた問題の一覧。"""
from __future__ import annotations

import re
from pathlib import Path

from .analysis import HINTS
from .core import Config, shape_of, uniquify
from .corrections import KIND_LABEL
from .mask import column_label, example_of, mask_shape
from .outdir import make_out_dir
from .report import _CSS, _e
from .schema import CODES
from .units import normalize_text

MAX_SHARE_ROWS = 5000


def masked_issues(cfg: Config, header: list[str], issues: list[dict]) -> list[dict]:
    """問題を「伏せた列名 × コード × 伏せた形」でまとめる。行・キー・報告文は、実際の値を含むので入れない。"""
    uh, _ = uniquify(header)
    label = {c: column_label(i) for i, c in enumerate(uh)}
    for n, d in enumerate(cfg.derives, 1):
        label.setdefault(d.out, f"計算した列{n}")
    by: dict[tuple, dict] = {}
    seen: dict[tuple, set] = {}
    for i in issues:
        raw = normalize_text(i["raw"] or "")
        k = (label.get(i["column"], "ほかの列"), i["code"], mask_shape(shape_of(raw), cfg.units) if raw else "")
        g = by.setdefault(k, {"column": k[0], "code": k[1], "severity": i["severity"], "shape": k[2], "count": 0,
                              "distinct": 0, "decimal": False, "example": "",
                              # 利用者が決めたコード（CU###）の説明は、社内の言葉かもしれないので出さない
                              "meaning": CODES.get(k[1], ("", ""))[1], "hint": HINTS.get(k[1], "")})
        g["count"] += 1
        g["decimal"] |= bool(re.search(r"\d\.\d", raw))
        seen.setdefault(k, set()).add(raw)
    for k, g in by.items():
        g["distinct"] = len(seen[k])
        g["example"] = example_of(g["shape"], g["decimal"])
    return sorted(by.values(), key=lambda g: (-g["count"], g["column"], g["code"], g["shape"]))


def masked_result(cfg: Config, header: list[str], r: dict) -> dict:
    """convert の結果のうち、値と名前を含まないもの。r は convert_to_files の戻り値。"""
    s, pv = r["verification"]["summary"], r["provenance"]
    return {"rows": len(r["out_rows"]), "counts": {"error": r["errors"], "warning": r["warnings"]},
            "corrected": pv["counts"]["correct"], "held": pv["counts"]["hold"], "changed_cells": len(r["changes"]),
            "verification": {"ok": r["verification"]["ok"], "violations": s["violations"], "lost_cells": s["lost_cells"],
                             "discarded_cells": s["discarded_cells"]},
            "not_idempotent": len(r["not_idempotent"]), "issue_groups": masked_issues(cfg, header, r["idicts"])}


def _page(title: str, note: str, body: list[str]) -> str:
    return ("<!doctype html><html lang='ja'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{_e(title)}</title><style>{_CSS}</style></head><body><h1>{_e(title)}</h1>"
            f"<div class='meta'>{_e(note)}</div>" + "".join(body) + "</body></html>")


def _table(head: list[str], rows: list[list]) -> str:
    return ("<div class='wrap'><table><thead><tr>" + "".join(f"<th>{_e(h)}</th>" for h in head) + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(f"<td class='wrapc'>{_e(c)}</td>" for c in r) + "</tr>" for r in rows)
            + "</tbody></table></div>")


def _count_line(rows: int, e: int, w: int) -> str:
    return f"<p>{rows} 行 / エラー {e} 件 / 警告 {w} 件</p>"


def issues_html(r: dict) -> str:
    """問題のあるセルと、訂正・保留だけ。問題の無い値は入れない（値と行の名前は本物）。"""
    iss, pv = r["idicts"], r["provenance"]
    body = [_count_line(len(r["out_rows"]), r["errors"], r["warnings"]), "<h2>問題のあるところ</h2>"]
    if iss:
        body.append(_table(["行", "行の名前", "列", "コード", "元の値", "内容"],
                           [[i["row"], i["key"], i["column"], i["code"], i["raw"], i["message"]]
                            for i in iss[:MAX_SHARE_ROWS]]))
        if len(iss) > MAX_SHARE_ROWS:
            body.append(f"<p>ほか {len(iss) - MAX_SHARE_ROWS} 件は省略しました</p>")
    else:
        body.append("<p class='ok'>問題はありません</p>")
    if pv["fix_requests"]:
        body += ["<h2>元データの修正依頼（訂正・保留）</h2>",
                 _table(["種類", "件数", "列", "元の値", "訂正後", "理由", "該当（行の名前）"],
                        [[KIND_LABEL[g["kind"]], g["count"], g["column"], g["value"], g["to"] or "", g["reason"],
                          ", ".join(g["keys"]) + (" …" if g["keys_truncated"] else "")] for g in pv["fix_requests"]])]
    return _page("Tenugui 問題のあるところだけのレポート", "問題の無い値は入っていません。載っている値と行の名前は本物です", body)


def masked_html(m: dict) -> str:
    body = [_count_line(m["rows"], m["counts"]["error"], m["counts"]["warning"])]
    if m["issue_groups"]:
        body.append(_table(["件数", "列", "コード", "形（伏せ字）", "架空の例", "意味", "直し方"],
                           [[g["count"], g["column"], g["code"], g["shape"], g["example"], g["meaning"], g["hint"]]
                            for g in m["issue_groups"]]))
    else:
        body.append("<p class='ok'>問題はありません</p>")
    return _page("Tenugui 伏せたレポート", "値・列名・行の名前は伏せてあります。例は形から作った架空の値です。"
                 "件数や珍しい形から推測できることはあります", body)


def write_page(path: str | Path, page: str) -> Path:
    p = Path(path)
    make_out_dir(p.parent)
    p.write_text(page, encoding="utf-8")
    return p
