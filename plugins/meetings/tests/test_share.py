"""회의록 메일 공유 — 수신자 파싱·매핑 학습·발송 실패 경로.

발송(send_mail)은 전부 monkeypatch — 테스트가 진짜 SMTP 를 치면 안 된다.
"""
import json
import os
import re
import subprocess

import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))   # 핵심 — 플러그인→핵심 import 는 허용

import meetings
import share


def _use_tmp(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path))
    monkeypatch.setattr(share, "PEOPLE_PATH", str(tmp_path / "people.json"))


def _pick(name, addr, key=None):
    """참석자 한 명을 고른 폼 칸 — 칸 이름은 사람 이름에서 온다."""
    k = key or share.person_key(name.split("\n")[0])
    return {f"pick:{k}": ["1"], f"name:{k}": [name], f"addr:{k}": [addr]}


def _mk_meeting(notes="## 정리\n- 내용\n"):
    mid = meetings.create_meeting("원문", "주간회의", "paste")
    if notes is not None:
        with open(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"),
                  "w", encoding="utf-8") as f:
            f.write(notes)
    return mid


# ── parse_recipients ──────────────────────────────────────────────────────

def test_parse_recipients_picked_valid_learns_mapping():
    form = _pick("김철수", "kim@example.com")
    to, learned, bad = share.parse_recipients(form)
    assert to == ["kim@example.com"]
    assert learned == {"김철수": "kim@example.com"}
    assert bad == []


def test_parse_recipients_invalid_email_is_bad_not_sent():
    form = _pick("김철수", "kim@잘못")
    to, learned, bad = share.parse_recipients(form)
    assert to == [] and learned == {}
    assert bad and "김철수" in bad[0]


def test_parse_recipients_empty_addr_is_bad():
    form = _pick("김철수", "")
    to, _, bad = share.parse_recipients(form)
    assert to == [] and bad


def test_parse_recipients_newline_injection_first_line_only():
    """개행 뒤 텍스트가 이메일 헤더·매핑으로 새면 안 된다 — 첫 줄만 쓴다."""
    form = _pick("김철수\n악성", "kim@example.com\nevil@example.net")
    to, learned, _ = share.parse_recipients(form)
    assert to == ["kim@example.com"]
    assert learned == {"김철수": "kim@example.com"}


def test_parse_recipients_extra_commas_and_invalid_token():
    form = {"extra": ["a@example.com, c@example.net,, 잘못된값"]}
    to, _, bad = share.parse_recipients(form)
    assert to == ["a@example.com", "c@example.net"]
    assert bad and "잘못된값" in bad[0]


def test_parse_recipients_dedup_case_insensitive():
    form = {**_pick("김", "A@example.com"), "extra": ["a@example.com"]}
    to, _, bad = share.parse_recipients(form)
    assert to == ["A@example.com"] and bad == []


def test_parse_recipients_odd_key_ignored():
    """칸 이름을 폼 밖에서 조작하거나 옛 화면의 차례 번호로 보내면 고른 사람으로 치지 않는다."""
    form = {**_pick("김철수", "kim@example.com", key="../x"), "pick": ["0"], "name0": ["김"], "addr0": ["a@example.com"], "extra": [""]}
    to, learned, bad = share.parse_recipients(form)
    assert (to, learned, bad) == ([], {}, [])


# ── people.json ───────────────────────────────────────────────────────────

def test_people_corrupt_file_returns_empty(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    (tmp_path / "people.json").write_text("{깨진", encoding="utf-8")
    assert share.people_load() == {}


def test_people_update_merges_not_replaces(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    (tmp_path / "people.json").write_text(
        json.dumps({"기존": "old@example.com"}), encoding="utf-8")
    share.people_update({"신규": "new@example.com"})
    d = share.people_load()
    assert d == {"기존": "old@example.com", "신규": "new@example.com"}


# ── handle_share ──────────────────────────────────────────────────────────

def _ok_form():
    return {**_pick("김철수", "kim@example.com"),
            "subject": ["[회의록] 주간회의"], "extra": [""]}


def test_handle_share_unknown_mid_404(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    code, _, loc = share.handle_share("../etc", _ok_form())
    assert code == 404 and loc is None


def test_handle_share_without_notes_refuses(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = _mk_meeting(notes=None)
    called = []
    monkeypatch.setattr(share, "send_mail", lambda *a: called.append(a) or (0, ""))
    code, body, loc = share.handle_share(mid, _ok_form())
    assert code == 200 and loc is None
    assert "정리본" in body and called == []


def test_handle_share_bad_email_sends_nothing(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = _mk_meeting()
    called = []
    monkeypatch.setattr(share, "send_mail", lambda *a: called.append(a) or (0, ""))
    form = _ok_form()
    form.update(_pick("김철수", "엉터리"))
    code, body, loc = share.handle_share(mid, form)
    assert loc is None and called == []
    assert "발송하지 않았다" in body
    assert meetings.load_meta(mid).get("shared") is None


def test_handle_share_nobody_picked_goes_to_me_only(monkeypatch, tmp_path):
    """고른 사람도 추가 수신자도 없으면 본인에게 한 통 가고 기록에 남는다(이슈 #20802)."""
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(share, "CC_SELF", "user@example.com")
    mid = _mk_meeting()
    calls = []
    monkeypatch.setattr(share, "send_mail", lambda to, *a: calls.append(to) or (0, ""))
    k = share.person_key("김철수")            # 체크만 끈 참석자 — 이름과 주소 칸은 그래도 실려 온다
    form = {f"name:{k}": ["김철수"], f"addr:{k}": ["kim@example.com"], "extra": [" , "]}
    assert share.handle_share(mid, form) == (200, "", f"/meetings/{mid}")
    assert calls == [["user@example.com"]]
    assert meetings.load_meta(mid)["shared"][-1]["to"] == ["user@example.com"]


def test_handle_share_bad_pick_never_turns_into_me_only(monkeypatch, tmp_path):
    """고른 사람의 이메일이 비었거나 틀렸으면 나에게만 보내기로 바꾸지 않고 아무에게도 안 보낸다."""
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(share, "CC_SELF", "user@example.com")
    mid = _mk_meeting()
    called = []
    monkeypatch.setattr(share, "send_mail", lambda *a: called.append(a) or (0, ""))
    for form in (_pick("김철수", ""), _pick("김철수", "엉터리"), {"extra": ["엉터리"]}):
        _, body, loc = share.handle_share(mid, form)
        assert loc is None and "발송하지 않았다" in body
    assert called == [] and meetings.load_meta(mid).get("shared") is None


def test_handle_share_nobody_picked_without_me_email_refuses(monkeypatch, tmp_path):
    """`[me] email` 이 빈 관제소는 보낼 곳이 없다 — 종전대로 거절한다."""
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(share, "CC_SELF", "")
    mid = _mk_meeting()
    called = []
    monkeypatch.setattr(share, "send_mail", lambda *a: called.append(a) or (0, ""))
    _, body, loc = share.handle_share(mid, {"extra": [""]})
    assert loc is None and "선택된 수신자가 없다" in body and called == []


def test_handle_share_success_records_and_learns(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = _mk_meeting()
    calls = []
    monkeypatch.setattr(share, "send_mail",
                        lambda to, subj, txt, html: calls.append((to, subj)) or (0, ""))
    code, body, loc = share.handle_share(mid, _ok_form())
    assert (code, body, loc) == (200, "", f"/meetings/{mid}")
    assert calls == [(["kim@example.com"], "[회의록] 주간회의")]
    meta = meetings.load_meta(mid)
    assert meta["shared"][-1]["to"] == ["kim@example.com"]
    assert share.people_load() == {"김철수": "kim@example.com"}
    # 본문 파일이 회의 디렉토리에 남아 발송분 확인이 가능하다
    assert os.path.exists(os.path.join(str(tmp_path), mid, "mail.html"))


def test_handle_share_send_failure_not_recorded(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = _mk_meeting()
    monkeypatch.setattr(share, "send_mail", lambda *a: (1, "SMTP auth error"))
    code, body, loc = share.handle_share(mid, _ok_form())
    assert loc is None
    assert "발송 실패" in body and "SMTP auth error" in body
    assert meetings.load_meta(mid).get("shared") is None
    assert share.people_load() == {}          # 실패에선 매핑도 안 배운다


def test_handle_share_oserror_shows_failure(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = _mk_meeting()

    def boom(*a):
        raise OSError("python3 없음")
    monkeypatch.setattr(share, "send_mail", boom)
    code, body, loc = share.handle_share(mid, _ok_form())
    assert loc is None and "발송 실패" in body
    assert meetings.load_meta(mid).get("shared") is None


def test_handle_share_record_failure_after_send_not_500(monkeypatch, tmp_path):
    """발송 성공 후 기록 실패 — blanket 500 으로 접히면 '실패'로 읽혀 재발송
    (=중복)을 부른다. 발송됐음을 밝히고 재발송 금지를 지시해야 한다(리뷰 I1)."""
    _use_tmp(monkeypatch, tmp_path)
    mid = _mk_meeting()
    monkeypatch.setattr(share, "send_mail", lambda *a: (0, ""))

    def denied(*a):
        raise OSError("디스크 꽉 참")
    monkeypatch.setattr(meetings, "_write_meta", denied)
    code, body, loc = share.handle_share(mid, _ok_form())   # 예외가 안 새야 한다
    assert code == 200 and loc is None
    assert "발송은 됐다" in body and "중복" in body


def test_handle_share_timeout_instructs_verification(monkeypatch, tmp_path):
    """timeout 은 실패 단언 금지 — 이미 나갔을 수 있어 확인을 지시해야 한다."""
    _use_tmp(monkeypatch, tmp_path)
    mid = _mk_meeting()

    def boom(*a):
        raise subprocess.TimeoutExpired(cmd="gmail", timeout=60)
    monkeypatch.setattr(share, "send_mail", boom)
    code, body, loc = share.handle_share(mid, _ok_form())
    assert loc is None
    assert "보낸편지함" in body and "불명" in body
    assert "가지 않았다" not in body            # 결과 단언 문구 금지
    assert meetings.load_meta(mid).get("shared") is None


# ── 화면 ──────────────────────────────────────────────────────────────────

def test_render_card_prefills_mapped_and_unchecked_unmapped(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    (tmp_path / "people.json").write_text(
        json.dumps({"김철수": "kim@example.com"}), encoding="utf-8")
    html = share.render_card("x", {"title": "주간", "created": "2026-08-13"},
                             ["김철수", "박영희"], "tok")
    assert 'value="kim@example.com"' in html
    assert html.count("checked") == 1          # 매핑 없는 박영희는 체크 해제
    assert 'type="text"' in html               # 폰 확대 방지 — type 명시 필수
    assert "박영희" in html


def test_render_card_fields_belong_to_the_person_not_the_row(monkeypatch, tmp_path):
    """칸 이름은 사람을 따른다 — 목록이 밀려도 기기에 남은 고름과 주소가 다른 사람 칸에 서지 않게(이슈 #20683)."""
    _use_tmp(monkeypatch, tmp_path)
    names = lambda who: re.findall(r'name="((?:pick|addr|name)[^"]*)"', share.render_card("x", {"title": "t", "created": "d"}, who, "tok"))  # noqa: E731
    kim = names(["김"])
    assert len(kim) == 3 and names(["이", "김"])[3:] == kim and not set(names(["이"])) & set(kim)
    assert names(["김", "김"]) == kim


def test_render_card_escapes_hostile_name(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    html = share.render_card("x", {"title": "주간", "created": "d"},
                             ['<img src=x onerror=1>'], "tok")
    assert "<img" not in html


def test_detail_page_share_card_only_with_notes(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = _mk_meeting()
    _, html = meetings.render_detail_page(mid, "tok")
    assert f"/meetings/{mid}/share" in html
    mid2 = _mk_meeting(notes=None)
    _, html2 = meetings.render_detail_page(mid2, "tok")
    assert f"/meetings/{mid2}/share" not in html2


def test_detail_refresh_off_when_notes_present(monkeypatch, tmp_path):
    """재정리(처리중)라도 notes 가 있으면 자동 갱신 금지 — 공유·화자 폼 타이핑이
    30초마다 날아간다(리뷰 I2). 초기 처리(notes 없음)만 30초 갱신."""
    _use_tmp(monkeypatch, tmp_path)
    mid = _mk_meeting()                        # status=처리중 + notes 있음
    _, html = meetings.render_detail_page(mid, "tok")
    assert 'http-equiv="refresh"' not in html
    mid2 = _mk_meeting(notes=None)             # 초기 처리중
    _, html2 = meetings.render_detail_page(mid2, "tok")
    assert 'http-equiv="refresh"' in html2


def test_share_time_is_on_the_meeting_and_not_on_the_list_row(monkeypatch, tmp_path):
    """언제 공유했는지는 한 건의 메일 공유 자리가 말한다 — 목록 행은 두 줄이라 싣지 않는다(이슈 #2310)."""
    _use_tmp(monkeypatch, tmp_path)
    mid = _mk_meeting()
    meta = meetings.load_meta(mid)
    meta["shared"] = [{"at": "2026-08-13 12:00", "to": ["a@example.com"]}]
    meetings._write_meta(mid, meta)
    assert "2026-08-13 12:00" in meetings.render_detail_page(mid, "tok")[1]
    assert "2026-08-13 12:00" not in meetings.render_list_page("tok")


# ── 메일 본문 정돈 ────────────────────────────────────────────────────────

_NOTES = ("## 정리\n- 결정 사항\n\n### 새 오인식 후보\n\n| STT 오인식 | 교정 |\n"
          "| a | b |\n\n### 액션 아이템\n- [ ] (김) 후속\n")


def test_strip_internal_sections_removes_until_next_heading():
    out = share.strip_internal_sections(_NOTES)
    assert "오인식" not in out
    assert "결정 사항" in out and "액션 아이템" in out    # 앞뒤 섹션은 보존


def test_strip_internal_sections_old_template_and_tail():
    md = "## 본문\n내용\n### 부기 — STT 오인식 보정 내역\n교정 목록\n끝까지"
    out = share.strip_internal_sections(md)
    assert "교정 목록" not in out and "끝까지" not in out  # 꼬리 섹션은 EOF 까지
    assert "본문" in out


def test_strip_internal_sections_no_marker_unchanged():
    md = "## 정리\n- 그대로\n"
    assert share.strip_internal_sections(md) == md


def test_mail_files_get_stripped_body_console_keeps_original(monkeypatch, tmp_path):
    """메일 파일(txt·html)엔 오인식 섹션이 없어야 하고, notes.md 원본은 그대로."""
    _use_tmp(monkeypatch, tmp_path)
    mid = _mk_meeting(notes=_NOTES)
    monkeypatch.setattr(share, "send_mail", lambda *a: (0, ""))
    code, _, loc = share.handle_share(mid, _ok_form())
    assert loc == f"/meetings/{mid}"
    d = os.path.join(str(tmp_path), mid)
    for name in ("mail.txt", "mail.html"):
        with open(os.path.join(d, name), encoding="utf-8") as f:
            assert "오인식" not in f.read()
    assert "오인식" in meetings.read_text(mid, "notes.md")


def test_mail_html_has_no_console_brand():
    html = share.build_mail_html({"title": "주간", "created": "2026-08-13"}, "## a")
    assert "관제소" not in html and "회의록" in html


# ── send_mail argv ────────────────────────────────────────────────────────

def test_send_mail_argv_has_recipients_cc_and_bodies(monkeypatch):
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"], seen["kw"] = argv, kw

        class P:
            returncode = 0
            stdout = "발송 완료"
            stderr = ""
        return P()
    monkeypatch.setattr(share.subprocess, "run", fake_run)
    # 스위트는 사이트 설정 없이 돈다 — 참조처(`[me] email`)를 예시 주소로 세운다(이슈 #1051).
    monkeypatch.setattr(share, "CC_SELF", "user@example.com")
    rc, tail = share.send_mail(["a@example.com", "c@example.net"], "-제목", "/t.txt", "/t.html")
    assert rc == 0 and tail == "발송 완료"
    argv = seen["argv"]
    # `--opt=값` 한 토큰 — 값이 `-` 로 시작해도 argparse 옵션 오인이 없다
    assert "--to=a@example.com,c@example.net" in argv
    assert f"--cc={share.CC_SELF}" in argv
    assert "--subject=-제목" in argv
    assert "--draft" not in argv               # 버튼이 곧 발송 — 초안 모드 아님
    assert seen["kw"].get("cwd") == share.GMAIL_DIR
    assert seen["kw"].get("timeout") == share.SEND_TIMEOUT
    # 본인이 받는 사람이면 참조에 또 넣지 않는다 — 두 통이 되지 않게(이슈 #20802)
    for to in (["user@example.com"], ["a@example.com", "USER@example.com"]):
        share.send_mail(to, "제목", "/t.txt", "/t.html")
        assert "--to=" + ",".join(to) in seen["argv"]
        assert not any(a.startswith("--cc") for a in seen["argv"])


def test_mail_body_carries_absolute_time_only():
    """메일 본문은 **발송 순간 글자가 동결되는 산출물**이다(독립 리뷰 I-1).

    상대 시간("2시간 전")을 실으면 내일 여는 수신자에게 거짓이 되고, 메일
    클라이언트엔 콘솔 CSS 도 hover 도 없어 title 속성의 절대 시각에 닿을 길이
    없다. 화면(ui.ts)과 발송물(ui.fmt_dt)이 갈리는 유일한 자리라 그물을 둔다."""
    html = share.build_mail_html(
        {"title": "주간", "created": "2026-08-13 14:30"}, "## a")
    assert "08-13 14:30" in html
    assert 'class="ts"' not in html          # 콘솔 CSS 가 없는 곳에 클래스 금지
    for rel in ("전<", "후<", "방금", "오늘", "어제"):
        assert rel not in html               # 상대 시간이 동결되면 안 된다


# ── 참조 메일은 「나」에서(이슈 #1051) ──────────────────────────────────────

def test_share_cc_from_me(tmp_path):
    """`CC_SELF` 는 site.toml `[me] email` 이다 — 자식 프로세스에서 import 때 정해진 값을 잰다."""
    site = tmp_path / "site.toml"
    site.write_text('[me]\nemail = "user@example.com"\n', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
    env.update(HOME=str(tmp_path), WATCHDOG_SITE=str(site))
    code = "import sys; sys.path[:0] = sys.argv[1:3]\nimport share; print(share.CC_SELF)"
    p = subprocess.run([sys.executable, "-c", code, _PLUGIN, os.path.dirname(os.path.dirname(_PLUGIN))],
                       env=env, capture_output=True, text=True, timeout=120, cwd=str(tmp_path))
    assert p.returncode == 0, p.stderr[-3000:]
    assert p.stdout.strip().splitlines()[-1] == "user@example.com"


def test_share_without_me_email_sends_no_cc(monkeypatch, tmp_path):
    """`[me] email` 이 비면 `--cc` 를 안 넣고 화면의 「본인은 항상 참조」 줄도 안 그린다."""
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(share, "CC_SELF", "")
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv

        class P:
            returncode = 0
            stdout = "발송 완료"
            stderr = ""
        return P()
    monkeypatch.setattr(share.subprocess, "run", fake_run)
    share.send_mail(["a@example.com"], "제목", "/t.txt", "/t.html")
    assert not any(a.startswith("--cc") for a in seen["argv"])
    html = share.render_card("x", {"title": "주간", "created": "2026-08-13"}, ["김철수"], "tok")
    assert "항상 참조" not in html and "본인에게만" not in html and "에게만 보낼까요" not in html
    monkeypatch.setattr(share, "CC_SELF", "user@example.com")
    html = share.render_card("x", {"title": "주간", "created": "2026-08-13"}, ["김철수"], "tok")
    assert "본인(user@example.com)은 항상 참조로 들어간다" in html and "본인에게만 간다" in html
