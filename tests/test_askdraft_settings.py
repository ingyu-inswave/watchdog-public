"""답 초안 세션 설정 넷(이슈 #20494 판 3 · effort 는 #20644) — 사람 설정 네 칸과 「팀원 요청」 카드."""
import defaults
import people
import settings_page

KEYS = ("ask.draft_mode", "ask.draft_from", "ask.draft_model", "ask.draft_effort")


def test_person_specs_with_factory_values():
    assert defaults.spec("ask.draft_mode").default == "manual"
    assert defaults.spec("ask.draft_from").default == ""
    assert defaults.spec("ask.draft_model").default == "sonnet"
    assert defaults.spec("ask.draft_effort").default == "-"
    for k in KEYS:
        s = defaults.spec(k)
        assert s.scope == "person" and s.group == "ask"
        assert k in people.PERSON_KEYS


def test_choices():
    assert [v for v, _ in defaults.spec("ask.draft_mode").options] == ["manual", "picked", "auto"]
    assert [v for v, _ in defaults.spec("ask.draft_model").options] == ["haiku", "sonnet", "opus", "fable"]
    assert defaults.accepts("ask.draft_mode", "auto")
    assert not defaults.accepts("ask.draft_mode", "always")
    assert not defaults.accepts("ask.draft_model", "gpt")


def test_draft_from_accepts_comma_logins_and_rejects_shell_text():
    for ok in ("", "a", "a,b.c", "x-y_z,Q9"):
        assert defaults.accepts("ask.draft_from", ok), ok
    for bad in ("a; rm", "a,,b", ",a", "a,", "a b", "a\nb"):
        assert not defaults.accepts("ask.draft_from", bad), bad


def test_group_card_after_mark_and_page_shows_the_fields():
    ids = [g for g, _ in defaults.GROUPS]
    assert ids.index("ask") == ids.index("mark") + 1
    assert dict(defaults.GROUPS)["ask"] == "팀원 요청"
    html = settings_page.render_page("T")
    assert "팀원 요청" in html
    for k in KEYS:
        assert f'name="{defaults.form_name(k)}"' in html


def test_card_says_join_line_only_when_not_joined(monkeypatch):
    import teamrange
    monkeypatch.setattr(teamrange, "joined", lambda conn: False)
    assert "팀 서버에 합류하면 쓴다" in settings_page.render_page("T")
    monkeypatch.setattr(teamrange, "joined", lambda conn: True)
    monkeypatch.setattr("screensend.keeper", lambda conn: "", raising=False)
    monkeypatch.setattr("teammarks._is_keeper", lambda conn: False, raising=False)
    monkeypatch.setattr("teammarks.auto_state", lambda conn: {"why": ""}, raising=False)
    html = settings_page.render_page("T")
    assert "팀 서버에 합류하면 쓴다" not in html and "답 초안을 쓰는 때" in html
