import time
from pathlib import Path

from ctxport import distill as D


def _fact(i, year, count=1, cat="identity"):
    ts = time.mktime((year, 6, 1, 0, 0, 0, 0, 0, -1))
    return {"id": f"c{i}", "text": f"fact number {i} from {year}", "category": cat, "first": ts, "last": ts,
            "count": count, "sources": [f"s{i}"], "covers": [f"f{i}"]}


def _canon():
    # few early facts, many recent ones: an importance cut alone would keep only the recent year
    return ([_fact(i, 2023) for i in range(5)] + [_fact(100 + i, 2024) for i in range(5)]
            + [_fact(200 + i, 2026, count=5) for i in range(200)])


def test_every_year_gets_a_share_and_shares_fit_the_budget():
    shares = D.year_shares(D.facts_by_year(_canon()), 1400)
    assert set(shares) == {"2023", "2024", "2026"}
    assert min(shares.values()) >= int(1400 * 0.08) - 1
    assert sum(shares.values()) <= 1400


def test_render_years_keeps_old_years_within_budget():
    text, cov = D.render_years(_canon(), 1400)
    assert len(text) <= 1400
    assert "## 2023" in text and "2023" in text.split("## 2024")[0]
    assert "from 2023" in text and "from 2026" in text
    assert 0 < cov < 1


def test_write_years_uses_the_model_per_year_and_falls_back_when_a_call_fails():
    calls = []

    def chat(system, user):
        calls.append(system)
        if "2024" in system:
            raise RuntimeError("quota")
        return "- written bullet\n"

    text, written = D.write_years(_canon(), 4000, chat)
    assert len(calls) == 3 and written == 2
    assert text.count("written bullet") == 2
    assert "from 2024" in text          # the failed year is rendered without the model, not dropped
    assert len(text) <= 4000


def test_write_years_trims_an_overlong_reply_to_whole_lines():
    text, _ = D.write_years(_canon()[:5], 300, lambda s, u: "- " + "x" * 50 + "\n" + "- " + "y" * 500)
    assert len(text) <= 300 and "y" not in text


def test_codex_gets_a_private_home_with_only_the_login(tmp_path, monkeypatch):
    real = tmp_path / "real"
    real.mkdir()
    (real / "auth.json").write_text("{}")
    (real / "AGENTS.md").write_text("profile of the user")
    monkeypatch.setenv("CODEX_HOME", str(real))
    env = D.agent_env("codex", tmp_path / "t")
    home = Path(env["CODEX_HOME"])
    assert home != real and (home / "auth.json").is_symlink() and not (home / "AGENTS.md").exists()
    assert D.agent_env("claude-code", tmp_path / "t2") is None


def test_write_slots_drops_none_lines_and_fills_a_short_draft():
    calls = []

    def chat(system, user):
        calls.append(system)
        if "extending a profile" in system:
            return "Name: Ray\nLives: now Waterloo (2026-09); before Shanghai\nOther durable facts: fact number 7"
        return "Name: Ray\nAllergies / diet: none\nOwn pets: 无\nLives: now Waterloo (2026-09); before Shanghai"

    text = D.write_slots(_canon(), 1400, chat)
    assert "none" not in text and "无" not in text
    assert "before Shanghai" in text and "fact number 7" in text     # the fill call was used (draft was short)
    assert len(calls) == 2 and len(text) <= 1400


def test_write_profile_slots_when_short_and_fact_list_with_never_line_when_long():
    def chat(system, user):
        if "for every topic" in system.lower():
            return '{"topics": {"name": ["c1"], "own pets": [], "allergies": []}}'
        if "slot" in system.lower():
            return "Name: Ray\nLives: Waterloo"
        return "- a bullet\n"

    short = D.write_profile(_canon(), 1400, chat)
    assert short.startswith("Name: Ray") and "Never mentioned" not in short           # short tier: slot block
    long = D.write_profile(_canon(), 8000, chat)
    assert long.startswith("- [") and len(long) <= 8000                               # long tier: the facts, dated
    assert long.rstrip().endswith("own pets, allergies.")                             # topics citing no fact
    assert "name" not in long.splitlines()[-1].split(":", 1)[1]

    def broken(system, user):
        raise RuntimeError("quota")
    fallback = D.write_profile(_canon(), 1400, broken)
    assert "## 2023" in fallback and "from 2023" in fallback           # deterministic per-year rendering
    assert "Never mentioned" not in D.write_profile(_canon(), 8000, broken)          # no model: list without the line


def test_merge_guard_keeps_a_member_whose_details_the_merge_dropped():
    facts = [{"id": "f1", "text": "The user moved from Amsterdam to Wellington.", "category": "identity",
              "sources": ["s1"], "first": 1, "last": 2, "count": 1},
             {"id": "f2", "text": "The user lives in a new city.", "category": "identity",
              "sources": ["s2"], "first": 1, "last": 1, "count": 1}]

    def chat(system, user):
        return '{"facts": [{"text": "The user lives in a new city.", "covers": ["f1", "f2"]}]}'

    plain = D.merge_facts([dict(f) for f in facts], chat, D.RunLog())
    guarded = D.merge_facts([dict(f) for f in facts], chat, D.RunLog(), guard=True)
    assert not any("Wellington" in c["text"] for c in plain)          # the detail is gone without the guard
    assert any("Wellington" in c["text"] for c in guarded)            # restored as its own canonical fact
    assert {x for c in guarded for x in c["covers"]} == {"f1", "f2"}  # coverage invariant still holds
