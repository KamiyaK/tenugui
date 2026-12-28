<div align="center">

# tenugui

**表記ゆれと単位がばらばらなCSVを、そのまま集計や検査に使えるCSVに。**

*Rule-based normalization of spellings and units in CSV, for data extracted from Excel forms.*

[![PyPI](https://img.shields.io/pypi/v/tenugui)](https://pypi.org/project/tenugui/)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green)](https://github.com/KamiyaK/tenugui/blob/main/LICENSE)
[![test](https://github.com/KamiyaK/tenugui/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/KamiyaK/tenugui/actions/workflows/test.yml)
[![Status](https://img.shields.io/badge/status-alpha-orange)](https://github.com/KamiyaK/tenugui/blob/main/CHANGELOG.md)

[まず触ってみる](#まず触ってみる5分) ·
[コマンドで使う](#コマンドで使う) ·
[できること](#できること) ·
[ユーザーガイド](https://github.com/KamiyaK/tenugui/blob/main/docs/USER_GUIDE.md) ·
[FAQ](#faq)

</div>

---

こういう表が、

| 品番 | 材質 | 外径 | 長さ | 定格電圧 |
|---|---|---|---|---|
| A-001 | SUS304 | 40mm | 1.2m | 100±5V |
| A-002 | sus304 | ４０ｍｍ | 1200 | 100V±5V |
| A-003 | SUS-304 | 4cm | 1200mm | 200V |
| A-004 | ステンレス | 40 | 約1200mm | 100±5V |
| A-005 | SUS316 | NG1 | 900mm | 0.1kV |

こうなります。

| 品番 | 材質 | 外径 | 長さ | 電圧 | 電圧_許容差 |
|---|---|---|---|---|---|
| A-001 | SUS304 | 40 | 1200 | 100 | 5 |
| A-002 | SUS304 | 40 | 1200 | 100 | 5 |
| A-003 | SUS304 | 40 | 1200 | 200 | |
| A-004 | ⚠ ステンレス | 40 | ⚠ 約1200mm | 100 | 5 |
| A-005 | SUS316 | NG1 | 900 | 100 | |

(入力にある「備考」の列は、変わらないので表では省いています。)

⚠ は、推測で直さずに元の値を残し、理由をつけて報告した値です。CSV に ⚠ は入りません。
`NG1` は、[chozu](https://github.com/KamiyaK/chozu) が「読み取れなかった」と付けた印なので、そのまま通します。

## どこから始める?

| やりたいこと | 入口 | 行き先 |
|---|---|---|
| まず触って、何ができるか知りたい | 画面(UI) | [まず触ってみる](#まず触ってみる5分) |
| 自分のデータ用のルールを作りたい | 下書き機能 / AI | [ルールを作る](#ルールを作る) |
| 結果が合っているか確かめたい | HTML レポート | [黙って通さない仕組み](#黙って通さない仕組み) |
| 毎月・大量に回したい | コマンド(CLI) | [コマンドで使う](#コマンドで使う) |

<sub>AI や自作の道具から動かすときは、機械向けの説明書を `tenugui agent-guide` で出せます
([AGENT_REFERENCE.md](https://github.com/KamiyaK/tenugui/blob/main/AGENT_REFERENCE.md))。</sub>

## まず触ってみる(5分)

上の表と同じ架空の部品表を、画面で変換してみます。

慣れた人なら5分ほどです。Python を入れるところから始める場合は、もう少しかかります。

**0. Python を入れる**(入っている人は飛ばす)

Windows では、[python.org のダウンロードページ](https://www.python.org/downloads/)か Microsoft Store から
**Python install manager** を入れます。次に、スタートメニューで「ターミナル」(または PowerShell)を開き、
`py --version` と打って Enter を押します。`Python 3.11` 以上の番号が出れば準備完了です。
以下のコマンドも、この画面に1行ずつ打ちます。

**1. インストールとサンプルの取得**(Python 3.11 以上)

```bash
pip install tenugui
git clone https://github.com/KamiyaK/tenugui.git    # サンプルを使うため
```

Git が無い場合は、GitHub の「Code → Download ZIP」で取得して展開しても構いません。

**2. 画面を起動**

```bash
tenugui ui
```

> `pip` や `tenugui` が「見つからない」「認識されません」と言われたら、前に `py -m` を付けます
> (`py -m pip install tenugui`、`py -m tenugui ui`)。ほかのコマンドも同じです。Mac や Linux では `python3 -m` です。

**3. 画面で操作**

| | 操作 | 選ぶもの |
|---|---|---|
| ① | 「入力CSV」の **参照** | `tenugui/examples/quickstart_input.csv` |
| ② | 「ルールTOML」の **参照** | `tenugui/examples/quickstart.toml` |
| ③ | **変換** | ― |
| ④ | **レポートを開く** | ― |

入力CSV のあるフォルダに `tenugui_out` ができて、次のファイルが入ります。

- `quickstart_input_tenugui.csv` ― 変換した結果
- `quickstart_input_tenugui.html` ― 元の値と変換後を並べて色分けしたレポート(ブラウザで開く)
- `quickstart_input_tenugui.json` ― 同じ内容を、機械が読む形にしたもの

<table>
  <tr>
    <td><img src="https://raw.githubusercontent.com/KamiyaK/tenugui/main/docs/images/ui-main.png" alt="UI: 問題の内訳と修正案"></td>
    <td><img src="https://raw.githubusercontent.com/KamiyaK/tenugui/main/docs/images/report.png" alt="HTML レポート: 元の値と変換後を並べた表"></td>
  </tr>
  <tr>
    <td align="center"><sub>画面 ― 問題を種類ごとにまとめ、直し方の案を出す</sub></td>
    <td align="center"><sub>HTML レポート ― 赤と黄が、確認の要る値</sub></td>
  </tr>
</table>

<sub>写真は Linux で撮ったものです。Windows では、ボタンなどの見た目が少し違います。</sub>

> `No module named 'tkinter'` と出るときは、Python に tkinter が入っていません。
> Windows は python.org のインストーラー(「tcl/tk and IDLE」にチェック)、
> Ubuntu などは `sudo apt install python3-tk` で入ります。

**次は:** 自分のデータで使うなら → [ルールを作る](#ルールを作る)

## tenugui とは

`tenugui`(手拭い/てぬぐい)は、CSV の中の**書き方のばらつきをそろえる**ツールです。
Excel 帳票からデータを取り出す [chozu](https://github.com/KamiyaK/chozu)(手水)の後ろにつなぐために作りましたが、
1行目が見出しの CSV なら、ほかのデータにも使えます。

どの列をどうそろえるかは、TOML ファイルに書きます。上の例のルールは、これで全部です。

```toml
schema_version = 1

[synonyms."材質"]            # 大小・全角半角・空白・ハイフンの違いは、書かなくても同じとみなす(数字の間は区別)
"SUS304" = []
"SUS316" = []

[[field]]
src = "材質"
synonyms = "材質"
on_unknown = "warn"          # 表に無い書き方は、そのまま残して警告する

[[field]]
src = ["外径", "長さ"]
to = "mm"                    # mm に換算して、数値だけにする
default_unit = "mm"          # 単位が無い値は mm とみなす

[[field]]
src = "定格電圧"             # 100±5V を 100 と 5 に分ける
preset = "tolerance"
drop_src = true              # 元の列は消す
each = { to = "V" }
parts = { nom = "電圧", tol = "電圧_許容差" }
```

ルールを書いていない列は、1文字も変えずにそのまま通します。

## なぜ tenugui なのか

|                                  | tenugui | Power Query | Excel の置換 | pandas など |
| -------------------------------- | :-----: | :---------: | :----------: | :---------: |
| 同じ手順を何度でもやり直せる     | ✅ | ✅ | △ 毎回手作業 | ✅ |
| 単位の換算(`4cm` → `40`)       | ✅ ルールに書く | △ 式を書く | ― | △ 自作 |
| 直せなかった値の一覧             | ✅ 標準 | △ エラー行を抜き出せる | ― | △ 自作 |
| どの値を何に変えたかの一覧       | ✅ 標準 | △ 残るのは手順 | ― | △ 自作 |
| 手順をテキストで版管理           | ✅ | △ 式を取り出せば | ― | ✅ コード |
| Excel ファイルを直接読める       | ― CSV にしてから | ✅ | ✅ | ✅ 追加の道具で |
| 使い始めるまでの手軽さ           | △ Python とルールが要る | ✅ Excel だけ | ✅ Excel だけ | △ Python とコードが要る |

<sub>✅ そのままできる ／ △ 手間や工夫が要る ／ ― その仕組みは無い</sub>

表記ゆれが少なく、Excel の中で完結するなら、Power Query で十分なことも多いです。
tenugui が向くのは、書き方がばらばらで、直した値を後から確かめたいときです。
**読めない値を黙って通さず、変えた値をすべて記録する**仕組みを、最初から持っています。

LLM(生成AI)は、比べる相手ではなく組み合わせる相手です。変換そのものを任せると毎回同じ結果になる保証が
無いので、AI にはルール作りを手伝ってもらい、変換は tenugui がルールどおりに行います。

## コマンドで使う

画面と同じことはコマンドでもできます(大量処理や定期実行向け)。
**最初に覚えるのは、次の3つだけです。** ほかのコマンドは、困ったときに見れば足ります。

| コマンド | すること |
|---|---|
| `tenugui draft in.csv` | 今のデータから、ルールの下書きを作る |
| `tenugui check -c rules.toml in.csv` | ルールが入力と合っているか確かめる |
| `tenugui convert in.csv -c rules.toml` | 変換して、結果とレポートを出す |

次の例は、用意したルールを使うので、`check` から始めます。
取得したリポジトリの一番上で実行します。

```bash
# 1. ルールと入力が合っているか確かめる
tenugui check -c examples/quickstart.toml examples/quickstart_input.csv

# 2. 変換する — examples/tenugui_out/ に CSV・HTML・JSON ができる
tenugui convert examples/quickstart_input.csv -c examples/quickstart.toml
```

```
文字コード: UTF-8（BOM 付き）（先頭の印で判定）
5 行を変換 → examples/tenugui_out/quickstart_input_tenugui.csv
エラー 1 件 / 警告 1 件
      1 件  C121 材質  形 ステンレス  例 ['ステンレス']
      1 件  C101 長さ  形 約#mm  例 ['約1200mm']
値が変わったセル 8 件
変換前後チェック: OK（違反 0 / 欠落 0）
レポート → examples/tenugui_out/quickstart_input_tenugui.html（機械用: quickstart_input_tenugui.json）
```

フォルダを渡すと、中の CSV をまとめて変換します(`tenugui convert フォルダ -c rules.toml`)。
自動処理に組み込むときは `--fail-on error` を付けると、読めない値が残ったときに終了コード 1 で止まります。

chozu とつなぐ場合:

```bash
chozu extract "./in/*.xlsx" SPEC --toml 設定.toml --merge
tenugui convert out/output_SPEC_merged.csv -c rules.toml
```

## できること

- **表記ゆれの統一** — 同義語表で正式名にそろえます。大小・全角半角・空白・ハイフンの違いは、書かなくても吸収します(`A1-2` と `A12` のような、数字の間の区切りは区別します)
- **単位の換算** — 長さ・電圧・電流・抵抗・電力・質量・時間・圧力・周波数・温度。`mm^2` や `m/s` のような複合単位も扱え、
  表に無い単位は追加できます
- **1つの値の分解** — `100±5V` → `100` と `5`、`11.5～13.5A` → 下限と上限。
  `pattern = "#±#mm"` のように、見たままの形で書けます。1つの列に書き方が混ざっていても構いません
- **計算した列** — 単位をそろえてから計算します(外径から断面積を出す、など)
- **ルールの下書き** — 今のデータを調べて、ルールの下書きを作ります
  `tenugui draft in.csv`
- **値を伏せた集計** — 実際の値と列名を出さずに、書き方の種類と件数だけをまとめます
  `tenugui survey in.csv --mask`
- **人に渡す用のレポート** — 問題のあるところだけ、または値も列名も伏せたものを作れます
  `tenugui convert in.csv -c rules.toml --share-masked 伏せ.html`
- **修正案** — 読めなかった値を種類ごとにまとめ、ルールの直し方の案を出します
  `tenugui suggest in.csv -c rules.toml`
- **変更の影響の確認** — ルールを直す前と後で、どの値が変わるかを比べます
  `tenugui impact in.csv -c 新.toml --base 旧.toml`
- **画面** — 変換・レポート・同義語表づくり・修正案・値の試し打ちが、ブラウザや外部ソフトなしで使えます(`F1` でキーの一覧)
  `tenugui ui`

すべてのコマンドとルールの書き方は
**[ユーザーガイド](https://github.com/KamiyaK/tenugui/blob/main/docs/USER_GUIDE.md)** を参照してください。
書けるキーの一覧は `tenugui schema` でも出せます。

### ルールを作る

1. **下書きを作る** — 画面の **下書きを作る** か `tenugui draft in.csv`。先頭に、全部の列について
   「ルール / 要確認 / ルールなし」と理由が書かれます
2. **「要確認」を見直す** — 似ているだけの表記は、まとめずに「同じものか確認」と書いてあります。仮に付けた列名は推測です。
   各ルールの下の「変換例」(`4cm → 外径=40` など)を元の値と見比べて、桁と単位が合っているか確かめます
3. **検証して、変換する** — `tenugui check` → `tenugui convert`。残った問題は `tenugui suggest` で直し方の案を見ます

**意味の判断は、画面の「同義語」タブでできます。** 値が多い順に並ぶので、同じ意味のものを選んで正式名を付けると、
同義語表になります。ここまで、AI は要りません。

AI に頼む場合は、**実データを見せてよいか、先に会社の決まりを確かめてください。** 値を見せられないときは
`tenugui survey in.csv --mask` で、値と列名を伏せた集計を作れます
([機密の守り方](https://github.com/KamiyaK/tenugui/blob/main/docs/USER_GUIDE.md#12-機密の守り方))。
サンプルか集計と一緒に「先に `tenugui agent-guide` を読んで、`check` と `convert` で
確かめてからルールを出して」と伝えてください。データだけでは決められないこと(「ステンレス」は SUS304 と同じか、など)は、
選択肢つきの質問にして返すよう、その説明書に書いてあります。変換そのものは決定的なままで、AI が手伝うのはルール作りだけです。

## 黙って通さない仕組み

- **報告** — 読めない値・換算できない単位・同義語表に無い値を、理由と直し方のヒントつきで全件出します。
  元の値はそのまま残ります(空にする設定もできます)
- **少数派の警告** — 変換できても、`7mm` が並ぶ列の `7` のように、その列で珍しい書き方なら知らせます
- **単位の混在の警告** — 数値だけを取り出すルールで、`1kV` の 1 と `100V` の 100 のように違う単位が混ざったら知らせます。
  `200±10%V` のような割合の許容差は、±10V と取り違えないように、エラーで止めます
- **変換前後チェック** — 変換のたびに、行が減っていないか、ルールの無い列が変わっていないかを確かめます。値が出力から欠けたとき、値の一部を捨てて元の列を消したり置き換えたりしたときは「OK」ではなく「要確認」と出ます
- **訂正と保留** — 元データの誤記は、ルールと別のファイルに**理由つきで**書きます。判断できない値は「保留」にして、
  変換せずに残します。どちらも、元データを直す人に渡せる修正依頼リストになります

  | 値の状態 | 書く場所 | 変換 |
  |---|---|---|
  | 意味が同じ言い換え・単位や書式の違い | ルールの TOML | する |
  | 誤記で、正しい値が言い切れる | 訂正 `[[correct]]` | 直してからする |
  | 2通りに読める・聞かないと決まらない | 保留 `[[hold]]` | しない |

- **テスト** — ルールの中に「入力 → 期待する値」を書いておくと、直したときに壊れていないか確かめられます

値が規格や設計として正しいかどうかは、tenugui では判定しません。

## 動作環境

- Python 3.11 以上。ほかに必要なものはありません(標準ライブラリだけで動きます)
- Windows と Linux で自動テストをしています
- 入力は CSV。文字コードは自動で見分けます(UTF-8・Shift_JIS・EUC-JP など)。出力は UTF-8 で、Excel でそのまま開けます。
  Excel ファイルは直接読めません
- 表示は日本語だけです
- HTML レポートの表を見るには、新しい Edge / Chrome / Firefox / Safari が必要です

## FAQ

**Q. chozu が無くても使える?**
使えます。1行目が見出しの CSV なら、どこで作ったものでも構いません。1列目は、報告で「どの行か」を示す名前として使います
(chozu の `--merge` で複数のブックをまとめた CSV では、`仕様書.xlsx / P002` のように「ファイル / シート」になります)。

**Q. AIは使っていないの?**
tenugui の動作には使っていません。変換は完全にルールベースです。下書きや修正案は、文字列の形や似ている度合いからの
推定(AIではない)で、人が確かめてからルールに入れる前提です。なお、tenugui の開発にはAIを使っています。

**Q. データはどこかに送信される?**
いいえ。すべて手元のPCで処理し、外部への送信はありません。ただし、出力フォルダ(`tenugui_out`)の中身やルールの同義語表には、
実際の値が入っています。渡す前に[機密の守り方](https://github.com/KamiyaK/tenugui/blob/main/docs/USER_GUIDE.md#12-機密の守り方)を見てください。

**Q. 元の CSV は書き換わる?**
書き換わりません。結果は別のファイルに出します。入力やルールと同じ名前に出そうとしたときは、書かずに止まります。

**Q. 「tenugui」の意味は?**
手水(chozu)で手を洗ったあとに拭く、手拭いです。取り出したデータの水気を拭き取って、使える形に整えます。

## 変更履歴

現在はアルファ版(0.x)です。変更点は [CHANGELOG.md](https://github.com/KamiyaK/tenugui/blob/main/CHANGELOG.md) にまとめています。
0.x のあいだは、出力が変わることがあります(ルールの既存の書き方の意味は変えない方針です)。
業務で使うときは、バージョンを固定してインストールしてください(例: `pip install "tenugui==0.21.0"`)。

## 不具合の報告・要望

[GitHub の Issue](https://github.com/KamiyaK/tenugui/issues) にお願いします。`tenugui --version` の結果と、
問題の出る値とルールを**架空のものに置き換えて**書いてもらえると助かります。公開の場所なので、
社内のデータやファイルは貼らないでください。返事や修正の時期は約束できません。

## ライセンス

MIT License. 詳細は [LICENSE](https://github.com/KamiyaK/tenugui/blob/main/LICENSE) を参照。
