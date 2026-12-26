"""同義語表を人が作る画面の中身。"""
import random
import tomllib

import pytest

from tenugui.core import ConfigError, config_from_dict, convert_rows
from tenugui.synonym_board import CANDIDATE, DONE, OPEN, Board

HEAD = ["key", "材質"]


def rows(*vals):
    return [[f"P{n}", v] for n, v in enumerate(vals, 1)]


DATA = rows("SUS304", "SUS304", "sus-304", "ＳＵＳ３０４", "ステンレス", "ステンレス鋼", "SUS304L", "鉄", "", "NG1")


def board(toml="schema_version = 1\n", data=DATA):
    return Board(config_from_dict(tomllib.loads(toml)), HEAD, data, "材質")


def state(b):
    return {r["values"][0]: (r["state"], r["canonical"], r["count"]) for r in b.rows()}


def test_rows_group_spellings_and_offer_candidates():
    s = state(board())
    assert s["SUS304"] == (OPEN, "", 4)                        # 大小・全半角・ハイフンの違いは1行
    assert s["ステンレス"][0] == s["ステンレス鋼"][0] == CANDIDATE
    assert s["SUS304L"][0] == OPEN                             # 英数字だけ違うものは候補にしない
    assert len(s) == 5 and board().rows()[0]["where"] == ["P1", "P2", "P3"]


def test_assign_save_and_convert(tmp_path):
    b = board()
    b.assign(["ステンレス", "ステンレス鋼", "sus304"], "SUS304")
    b.assign(["鉄"])
    p = tmp_path / "r.toml"
    b.save(p)
    raw = tomllib.loads(p.read_text(encoding="utf-8"))
    assert raw["synonyms"]["材質"] == {"SUS304": ["ステンレス", "ステンレス鋼"], "鉄": []} and not b.dirty
    _, out, issues = convert_rows(config_from_dict(raw), HEAD, DATA)
    assert [r[1] for r in out[:6]] == ["SUS304"] * 6
    assert [i.code for i in issues] == ["C121"] and issues[0].raw == "SUS304L"      # 決めなかった値は警告で知らせる


def test_accept_release_and_doubtful():
    b = board()
    assert b.accept(["ステンレス", "ステンレス鋼", "鉄"]) == 2
    assert state(b)["ステンレス鋼"][0] == DONE
    canon = state(b)["ステンレス"][1]
    b.release([next(r["id"] for r in b.rows() if canon in r["values"])])            # 正式名を戻すと、まとめた値も戻る
    assert b.canon == {}
    assert b.doubtful(["sus304l", "鉄"], "SUS304") == ["SUS304L"]
    with pytest.raises(ConfigError):
        b.assign(["鉄"], "--")


def test_existing_rule_file_is_kept_byte_for_byte_elsewhere(tmp_path):
    text = ('# 上のコメント\r\nschema_version = 1\r\n\r\n[synonyms."材質"]\r\n"SUS304" = ["サス"]  # 消える\r\n"銅" = []\r\n\r\n'
            '# 次の節のコメント\r\n[[field]]\r\nsrc = "材質"\r\nsynonyms = "材質"\r\non_unknown = "keep"\r\n')
    p = tmp_path / "r.toml"
    p.write_bytes(("\ufeff" + text).encode("utf-8"))
    b = board(text)
    assert b.lost_comments(text) == 1 and state(b)["SUS304"][0] == DONE
    b.assign(["鉄"])
    b.save(p)
    new = p.read_bytes().decode("utf-8")
    assert new.startswith("\ufeff# 上のコメント\r\n") and new.endswith(text[text.index("# 次の節"):]) and "\n\n" not in new
    assert tomllib.loads(new[1:])["synonyms"]["材質"] == {"SUS304": ["サス"], "銅": [], "鉄": []}   # 今のデータに無い語も残す


def test_refuses_when_it_cannot_write_safely(tmp_path):
    other = 'schema_version = 1\n[[field]]\nsrc = "材質"\nsub = [["a", "b"]]\n'
    b = board(other)
    b.assign(["鉄"])
    with pytest.raises(ConfigError, match="synonyms ="):
        b.new_text(other)
    b = board()
    b.assign(["鉄"])
    with pytest.raises(ConfigError, match="書き換えられて"):
        b.new_text('schema_version = 1\n[synonyms."材質"]\n"金" = []\n')
    inline = 'schema_version = 1\nsynonyms = { "材質" = { "鉄" = [] } }\n[[field]]\nsrc = "材質"\nsynonyms = "材質"\n'
    b = board(inline)
    b.assign(["sus304"])
    p = tmp_path / "r.toml"
    p.write_text(inline, encoding="utf-8")
    with pytest.raises(ConfigError):
        b.save(p)
    assert p.read_text(encoding="utf-8") == inline and len(list(tmp_path.iterdir())) == 1


def test_random_operations_always_give_a_valid_table():
    vals = ["SUS304", "sus 304", "SUS316", "ステンレス", "ステン", "鉄", "Fe", 'a"b', "c\\d", "#x", "[y]", "銅", "銅板"]
    for seed in range(400):
        rnd = random.Random(seed)
        b = board(data=rows(*(rnd.choice(vals) for _ in range(30))))
        for _ in range(rnd.randint(1, 12)):
            ids = rnd.sample(list(b.count), rnd.randint(1, min(4, len(b.count))))
            op = rnd.randrange(4)
            if op == 0:
                b.assign(ids, rnd.choice(vals + ["新しい名前", "sus-304"]))
                assert len({b.canon[k] for k in ids}) == 1
            elif op == 1:
                b.assign(ids)
            elif op == 2:
                b.accept(ids)
            else:
                b.release(ids)
                assert not any(k in b.canon for k in ids)
        if not b.canon:
            continue
        raw = tomllib.loads(b.new_text("schema_version = 1\n"))
        cfg = config_from_dict(raw)                        # 同じ値が2つの正式名に入っていれば、ここで落ちる
        assert cfg.synonyms["材質"].items() >= b.canon.items()


def test_different_lists_are_not_candidates_and_pending_shows_what_changes():
    b = board(data=rows("ケース/端子", "ケース/端子", "ケース/端子/ゴム脚", "ケース", "上ケース", "ヒーター", "ヒーター", "ヒータ"))
    s = state(b)
    assert s["ケース/端子/ゴム脚"][0] == s["ケース/端子"][0] == OPEN
    assert s["上ケース"][:2] == (CANDIDATE, "ケース") and s["ヒータ"][:2] == (CANDIDATE, "ヒーター")
    ids = [r["id"] for r in b.rows()]
    assert sorted(b.pending(ids)) == [("ヒータ", "ヒーター"), ("上ケース", "ケース")]
