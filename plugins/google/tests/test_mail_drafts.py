"""회신 초안 체류 알림(관제소 이슈 #363) — 순수 계산과 러너 배선 그물. 옛 `tests/test_reminder_triggers.py` 의
`mail_drafts` 몫을 판 G 이사 커밋 3 이 google 플러그인으로 옮겼다(알림 종류 등록 그물은 핵심에 남았다).

아래는 옛 머리말이다 — 사람 기억에 걸린 트리거의 알림화(관제소 이슈 #363) — 순수 계산 그물.

둘 다 **알림만** 한다. 그래서 여기서 지키는 불변식은 두 가지다: ① 부를 것을
빠뜨리지 않는가 ② **안 불러도 될 것을 부르지 않는가**. ②가 이 판의 진짜
위험이다 — 매일 참인 알림은 하루 만에 배지 전체를 버리게 만든다
(`notify.NOTICE_KINDS` 머리말의 2026-09-12 실측). 셋째였던 낡음 초안 SLA 는
#742 에서 낡음 트랙과 함께 걷었다. 둘째(Studio 데모 라이선스)의 그물은 판 D(#998)에서
그 모듈과 함께 `plugins/edgesquare/tests/test_studio_license.py` 로 옮겼다.
"""
import datetime

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import mail_drafts  # noqa: E402

UTC = datetime.timezone.utc
NOW = datetime.datetime(2026, 9, 22, 9, 0, tzinfo=UTC)


def _draft(subject, internal, uid="1"):
    return {"subject": subject, "internal": internal, "uid": uid,
            "frm": "user@example.com", "when": "", "msgid": "",
            "unread": False}


# ── 트리거 1 — 초안 체류 ────────────────────────────────────────────────

def test_same_subject_is_one_entry_timed_by_the_newest_copy():
    """회신 초안은 고쳐 저장할 때마다 벌이 쌓인다(실측 6벌). 제일 오래된 벌로
    재면 방금 손댄 초안이 '엿새 묵었다'로 울린다."""
    rows = [_draft("Re: CORS 문의", "2026-09-16T00:00:00+00:00"),
            _draft("Re: CORS 문의", "2026-09-22T08:00:00+00:00")]
    groups = mail_drafts.group(rows)
    assert len(groups) == 1 and groups[0]["n"] == 2
    assert groups[0]["newest"] == datetime.datetime(2026, 9, 22, 8, tzinfo=UTC)
    assert mail_drafts.pick(groups, NOW) == ([], 0, 0, 0)


def test_report_drafts_are_counted_not_named():
    """주간보고·납품 안내는 **일부러** 임시보관함에 두는 산출물이다(gmail
    CLAUDE.md 의 `--draft` 규약). 이름을 부르면 매일 참인 알림이 된다."""
    rows = [_draft("[업무보고] 홍길동 — 2026-09-14 ~ 2026-09-18",
                   "2026-09-18T00:00:00+00:00"),
            _draft("Re: 취약점 조치 문의", "2026-09-18T00:00:00+00:00")]
    targets, shelf, others, _u = mail_drafts.pick(mail_drafts.group(rows), NOW)
    assert [g["subject"] for g in targets] == ["Re: 취약점 조치 문의"]
    assert (shelf, others) == (0, 1)
    title, body = mail_drafts.digest(targets, shelf, others, NOW)
    assert "취약점" in body and "그 밖에 묵은 초안 1건" in body
    assert "업무보고" not in body


def test_reply_prefix_variants():
    for s in ("Re: a", "RE: a", "re:a", "Re[2]: a", "답장: a"):
        assert mail_drafts.group([_draft(s, "")])[0]["reply"], s
    for s in ("주간 업무 현황", "[인스웨이브] 반입본 전달"):
        assert not mail_drafts.group([_draft(s, "")])[0]["reply"], s


def test_unreadable_timestamp_neither_rings_nor_vanishes():
    """시각을 못 읽은 초안은 '무한히 묵었다'도 '없는 것'도 아니다 — 묶음으로는
    남되 부르지는 않는다. `None` 을 묵음으로 읽으면 파싱이 깨진 날 전부가 운다."""
    groups = mail_drafts.group([_draft("Re: a", "")])
    assert len(groups) == 1 and groups[0]["newest"] is None
    # 넷째 값이 「못 잰 묶음 수」다 — 이것이 없으면 `check` 가 「묵은 것 없음」으로
    # 조용히 통과한다(설치본 gmail.py 로 재현된 fail-open).
    assert mail_drafts.pick(groups, NOW) == ([], 0, 0, 1)


def test_silent_when_nothing_is_stale():
    fresh = [_draft("Re: a", "2026-09-22T08:30:00+00:00")]
    t, sh, o, _u = mail_drafts.pick(mail_drafts.group(fresh), NOW)
    assert mail_drafts.digest(t, sh, o, NOW) == (None, None)


def test_stale_reply_rings_with_age():
    rows = [_draft("Re: 오래된 건", "2026-09-19T09:00:00+00:00")]
    targets, shelf, others, _u = mail_drafts.pick(mail_drafts.group(rows), NOW)
    title, body = mail_drafts.digest(targets, shelf, others, NOW)
    assert "1건" in title and "3일" in body
    assert "발송은 사람이 한다" in body      # 공리 2 경계가 본문에 남는다


# ── 나이 띠 — 재고를 이름으로 부르지 않는다(독립 리뷰 C1) ───────────────

MON = datetime.datetime(2026, 9, 21, 9, 0, tzinfo=UTC)      # 월요일
TUE = datetime.datetime(2026, 9, 22, 9, 0, tzinfo=UTC)      # 화요일


def _shelf_rows():
    """라이브에서 잡힌 모양 — 17~70일 묵은 회신 초안. 첫 판은 이 7건을 평일마다
    이름 불렀고, 그게 배지 전체를 버리게 만드는 상태였다."""
    return [_draft("Re: [델타증권] 배포 건", "2026-07-14T00:00:00+00:00"),
            _draft("RE: [알파은행] 회신 초안 v1200", "2026-08-21T00:00:00+00:00")]


def test_shelf_replies_are_not_named_on_a_weekday():
    t, shelf, others, _u = mail_drafts.pick(mail_drafts.group(_shelf_rows()), TUE)
    assert (len(t), shelf) == (0, 2)
    assert mail_drafts.digest(t, shelf, others, TUE) == (None, None)


def test_shelf_replies_ring_once_a_week_on_monday():
    """나이 띠만 두면 8일째부터 영영 조용해져 진짜로 잊힌 회신이 재고에 섞인다."""
    t, shelf, others, _u = mail_drafts.pick(mail_drafts.group(_shelf_rows()), MON)
    title, body = mail_drafts.digest(t, shelf, others, MON)
    assert title and "재고 2건" in title
    assert "델타증권" not in (body or "")      # 이름은 부르지 않는다


def test_fresh_and_shelf_together_names_only_the_fresh():
    rows = _shelf_rows() + [_draft("Re: 어제 쓴 회신", "2026-09-21T00:00:00+00:00")]
    t, shelf, others, _u = mail_drafts.pick(mail_drafts.group(rows), TUE)
    title, body = mail_drafts.digest(t, shelf, others, TUE)
    assert "1건" in title
    assert "어제 쓴 회신" in body and "델타증권" not in body
    assert "재고 2건" in body


def test_same_subject_from_different_senders_is_not_merged():
    rows = [_draft("Re: 같은 제목", "2026-09-19T00:00:00+00:00"),
            dict(_draft("Re: 같은 제목", "2026-09-19T00:00:00+00:00"),
                 frm="other@example.com")]
    assert len(mail_drafts.group(rows)) == 2


# ── 러너 배선(orchestration) ────────────────────────────────────────────
#
# 순수 계산만 재면 dedup 키·알림 종류·요약 줄·fail-open 갈래가 전부 무방비다 —
# 독립 리뷰가 변이로 확인했다: dedup 을 `""` 로 비우거나 kind 를 `other` 로
# 바꿔도 전건 통과했다.


class _Emit:
    """`notify.emit` 대역. 실제 발송·원장 적재 없이 호출만 기록한다."""

    def __init__(self):
        self.calls = []

    def __call__(self, kind, title, **kw):
        self.calls.append(dict(kind=kind, title=title, **kw))
        return True


def _emit_spy(monkeypatch, module):
    spy = _Emit()
    monkeypatch.setattr(module.notify, "emit", spy)
    return spy


def test_mail_check_emits_with_the_right_kind_and_a_daily_dedup(monkeypatch):
    spy = _emit_spy(monkeypatch, mail_drafts)
    monkeypatch.setattr(mail_drafts, "fetch",
                        lambda limit=None: [_draft("Re: 어제 건",
                                                   "2026-09-21T00:00:00+00:00")])
    ok, line = mail_drafts.check(now=TUE)
    assert ok and "묵은 회신 1건" in line
    assert len(spy.calls) == 1
    call = spy.calls[0]
    assert call["kind"] == "mail_draft"
    assert call["dedup"] == "mail-draft-2026-09-22", (
        "날짜가 dedup 키에 없으면 10분마다 같은 알림이 나간다")


def test_mail_check_is_a_failed_round_when_no_timestamp_could_be_read(monkeypatch):
    """`gmail.py` 의 Internal-Date 줄이 사라진 회차 — 「묵은 것 없음」이 아니다."""
    spy = _emit_spy(monkeypatch, mail_drafts)
    monkeypatch.setattr(mail_drafts, "fetch",
                        lambda limit=None: [_draft("Re: a", ""),
                                            _draft("Re: b", "")])
    ok, line = mail_drafts.check(now=TUE)
    assert ok is False and "못 읽었다" in line
    assert spy.calls == []


def test_mail_check_reports_truncation(monkeypatch):
    _emit_spy(monkeypatch, mail_drafts)
    monkeypatch.setattr(mail_drafts, "LIMIT", 2)
    monkeypatch.setattr(mail_drafts, "fetch",
                        lambda limit=None: [_draft("보고 A", "2026-09-01T00:00:00+00:00"),
                                            _draft("보고 B", "2026-09-01T00:00:00+00:00")])
    ok, line = mail_drafts.check(now=TUE)
    assert ok and "상한(2) 도달" in line, "잘린 것을 아무도 못 보면 상한은 조용히 낡는다"


def test_mail_check_is_silent_but_counts_the_shelf(monkeypatch):
    spy = _emit_spy(monkeypatch, mail_drafts)
    monkeypatch.setattr(mail_drafts, "fetch", lambda limit=None: _shelf_rows())
    ok, line = mail_drafts.check(now=TUE)
    assert ok and spy.calls == []
    assert "재고 2" in line
