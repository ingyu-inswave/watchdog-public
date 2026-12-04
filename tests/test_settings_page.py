"""설정 화면(/settings, 이슈 #189 3항) — 표시·저장·주인 판정과의 정합."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import defaults  # noqa: E402
import settings_page  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402


def _f(**kw):
    return {k: [v] for k, v in kw.items()}


def test_렌더_저장값_반영_및_알림_링크():
    conn = tracker.connect()
    tracker.setting_set(conn, "launch.model", "sonnet")
    conn.close()
    html = settings_page.render_page("T")
    assert '<option value="sonnet" selected>' in html
    assert 'href="/notifications"' in html
    # 알림 게이트 폼을 복제하지 않는다 — 정본은 /notifications
    assert 'name="quiet_from"' not in html


def test_서브탭과_라우트가_배선돼_있다():
    assert ("/settings", "설정") in [(p, l) for p, l, _ic
                                      in ui.SUBNAV["/infra"]]
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "console.py"), encoding="utf-8").read()
    assert 'u.path == "/settings"' in src
    assert 'u.path == "/settings/save"' in src
    assert "settings_page.handle_save(form)" in src


# ---- 이슈 #240 C3 — 레지스트리 순회 폼 ---------------------------------------

def test_모든_키에_입력이_있고_폼은_하나다():
    import defaults
    html = settings_page.render_page("T")
    # 개인 모드에 화면이 없는 칸(`team_only` — 알림 받는 사람·내 웹훅)은 빼고 센다(팀 모드는 test_settings_scope)
    for k in (s.key for s in defaults.SPECS if not s.team_only):
        assert f'name="{defaults.form_name(k)}"' in html, k
    for k in (s.key for s in defaults.SPECS if s.team_only):
        assert f'name="{defaults.form_name(k)}"' not in html, k
    # 폼이 하나 — 카드별로 쪼개면 bool "항상 쓴다" 규칙이 다른 카드를 "0" 으로 덮는다
    assert html.count('action="/settings/save"') == 1


def test_잘못된_text_는_버리고_옛_값을_유지한다():
    conn = tracker.connect()
    tracker.setting_set(conn, "issue.tags", "a, b")
    conn.close()
    settings_page.handle_save(_f(token="T", issue_tags="x\ny"))
    conn = tracker.connect()
    assert tracker.setting_get(conn, "issue.tags", "") == "a, b"
    conn.close()


def test_작업_디렉토리_칸은_없다():
    """발사 자리는 등록 저장소다(이슈 #1155) — `launch.cwd` 칸은 화면에서 걷었고, DB 에 남은 옛 값은 읽지 않는다."""
    html = settings_page.render_page("T")
    assert 'name="launch_cwd"' not in html and "작업 디렉토리" not in html
    settings_page.handle_save(_f(token="T", launch_cwd="~/git/other"))
    conn = tracker.connect()
    assert tracker.setting_get(conn, "launch.cwd", "") == ""
    conn.close()


def test_launch_issue_라운드트립():
    import defaults
    code, _b, loc = settings_page.handle_save(_f(
        token="T", _form="settings", launch_model="sonnet", launch_ctx_max="50",
        launch_effort="high", launch_skip_perms="1",
        issue_prio="high", issue_size="M", issue_channel="메일",
        issue_tags="a, b"))
    assert (code, loc) == (200, "/settings")
    conn = tracker.connect()
    d = defaults.load(conn)
    conn.close()
    assert (d["launch.model"], d["launch.ctx_max"], d["launch.effort"],
            d["launch.skip_perms"]) == ("sonnet", 50, "high", True)
    assert (d["issue.prio"], d["issue.size"], d["issue.channel"],
            d["issue.tags"]) == ("high", "M", "메일", "a, b")
    # 안 보낸 bool 은 "0" — 라운드트립 후 렌더에 그대로 선다(달력 칸은 test_cal_settings)
    assert d["launch.notify"] is False
    html = settings_page.render_page("T")
    assert '<option value="sonnet" selected>' in html
    assert 'name="launch_skip_perms" value="1" checked>' in html
    assert 'name="issue_tags" value="a, b"' in html


# ---- 리뷰 반영 — 부분 POST 는 보낸 키만 바꾼다 --------------------------------

def _seed(**kv):
    conn = tracker.connect()
    for k, v in kv.items():
        tracker.setting_set(conn, k, v)
    conn.close()


def _vals(*keys):
    conn = tracker.connect()
    out = tuple(tracker.setting_get(conn, k, "") for k in keys)
    conn.close()
    return out


def test_부분_POST_는_보낸_키만_바꾸고_나머지는_그대로다():
    """`bin/console post /settings/save launch_model=sonnet` 가 전체 폼으로
    읽히면 안 실린 bool 이 전부 "0", text 가 "" 로 덮인다(독립 리뷰
    Important 2 — merge.auto·cal.overlay_personal·cal.work_id 가 조용히
    지워졌다). 표식(`_form=settings`)이 없으면 보낸 키만 쓴다. 달력 칸(google
    플러그인 설정)의 같은 계약은 test_cal_settings 가 잰다(판 G)."""
    _seed(**{"merge.auto": "1", "launch.skip_perms": "1",
             "issue.tags": "a, b",
             "launch.model": "opus", "launch.notify": "1"})
    code, _b, loc = settings_page.handle_save(_f(token="T", launch_model="sonnet"))
    assert (code, loc) == (200, "/settings")
    assert _vals("launch.model", "merge.auto", "launch.skip_perms",
                 "issue.tags", "launch.notify") == (
        "sonnet", "1", "1", "a, b", "1")


def test_부분_POST_의_bool_은_명시값으로만_바뀐다():
    _seed(**{"merge.auto": "1", "launch.skip_perms": "1"})
    settings_page.handle_save(_f(token="T", merge_auto="0"))
    assert _vals("merge.auto", "launch.skip_perms") == ("0", "1")
    settings_page.handle_save(_f(token="T", merge_auto="1"))
    assert _vals("merge.auto") == ("1",)
    # "1"/"0" 밖의 값은 버리고 옛 값 유지(select 밖과 같은 계약)
    settings_page.handle_save(_f(token="T", merge_auto="yes"))
    assert _vals("merge.auto") == ("1",)


def test_전체_폼은_표식이_있어야_하고_안_실린_bool_을_0_으로_쓴다():
    _seed(**{"merge.auto": "1", "launch.skip_perms": "1"})
    settings_page.handle_save(_f(token="T", _form="settings", merge_auto="1"))
    assert _vals("merge.auto", "launch.skip_perms") == ("1", "0")


def test_부분_POST_도_잘못된_값은_버리고_옛_값을_유지한다():
    _seed(**{"launch.model": "sonnet", "issue.tags": "a, b"})
    settings_page.handle_save(_f(token="T", launch_model="gpt-9",
                                 issue_tags="x\ny"))
    assert _vals("launch.model", "issue.tags") == ("sonnet", "a, b")


def test_렌더된_폼에_표식이_실린다():
    html = settings_page.render_page("T")
    assert '<input type="hidden" name="_form" value="settings">' in html
    # 폼 안에 있어야 한다(폼 밖이면 제출에 안 실린다)
    i = html.index('action="/settings/save"')
    j = html.index("</form>", i)
    assert 'name="_form" value="settings"' in html[i:j]


def test_field_labels_are_wired_to_their_controls():
    """라벨·설명이 컨트롤에 **실제로 이어져 있다**(이슈 #395 I1, 독립 리뷰 I4).

    `_field` 가 `<label>` 로 컨트롤을 감싸던 구조를 버리고 `for`/`id` 배선으로
    갈았는데, 그 배선을 깨도 우는 것이 아무것도 없었다 — `for="{fid}-oops"` 로
    어긋내도 pytest 13건과 라이브 그물 10건이 전부 초록이었다(리뷰 실측).
    렌더 그물(`tests/live/layout.mjs` [7])은 *글줄의 y 띠*만 재므로 라벨 연결에
    눈이 없다. 여긴 문자열로 충분한 자리다 — id 는 렌더 결과가 아니다.

    칸 수도 함께 센다. 구조가 인라인으로 되돌아가면 `label[for=]` 가 0개가
    되는데, 0개짜리 배선은 **전부 옳다**고 통과한다(같은 실패 모양을
    layout.mjs [7]·[8]이 이미 겪었다)."""
    html = settings_page.render_page("T")
    i = html.index('action="/settings/save"')
    form = html[i:html.index("</form>", i)]

    fors = re.findall(r'<label class="flabel" for="([^"]+)"', form)
    ids = re.findall(r'\sid="([^"]+)"', form)
    shown = [s for s in defaults.SPECS if not s.team_only]       # 개인 모드에 칸이 있는 것
    n_spec = len(shown)
    n_bool = sum(1 for s in shown if s.kind == "bool")

    # 스펙 하나가 칸 하나 — bool 은 label 이 상자를 감싸므로 for/id 가 없다
    assert len(fors) == n_spec - n_bool > 0, f"라벨 배선 {len(fors)}칸"
    assert len(ids) == len(set(ids)), "중복 id"
    for f in fors:
        assert f'id="{f}"' in form, f"끊긴 for: {f}"

    # 설명은 aria-describedby 로 따로 잇는다(이름은 라벨 몫)
    for d in re.findall(r'aria-describedby="([^"]+)"', form):
        assert f'id="{d}"' in form, f"끊긴 describedby: {d}"
    n_help = sum(1 for s in shown if s.help)
    assert form.count("aria-describedby=") == n_help > 0
