"""#20794 Task 1 — 묻지 않고 정하기의 핵심 모듈: 정할지 물을지, 기록, 비율과 브레이크, 번호 바꿈."""
import json

import pytest

import decisions
import defaults
import issues
import migrate
import settle
import team_fixture
import teampromote
import teampush
import teamschema
import tracker
from helpers import new_issue

OPTS = ["좁게 — 한 화면에 더 선다", "넓게 — 읽기 편하다"]
NOW = "2026-12-29T12:00:00"
OLD = "2000-01-01T09:00:00"
FUTURE = "2999-01-01T00:00:00"      # 켠 시각 뒤에 정한 것으로 치는 때


def _row(title="줄 간격", body="목록이 빽빽하다", options=OPTS, default_opt=1, default_note="1 · 더 많이 보인다"):
    return {"title": title, "body": body, "options": list(options), "default_opt": default_opt,
            "default_note": default_note}


def _why(conn, ob, kind="fork", row=None, **kw):
    kw.setdefault("agents", ob.agents)
    return settle.why_ask(conn, ob.iid, kind, row or _row(), kw.pop("sid", ob.sid), **kw)


def _rec(conn, did, iid=1, kind="fork", rec=1, mode="settled", q=0, at=FUTURE):
    settle.record(conn, did, iid, kind, rec, mode, q=q, now=at)


def _seen(conn, n, flipped, *, kind="fork", start=1, at=FUTURE):
    """사람이 본 정한 것 n 건, 앞의 flipped 건은 다른 보기를 골랐다."""
    for i in range(n):
        did = start + i
        _rec(conn, did, kind=kind, at=at)
        if i < flipped:
            settle.note_answer(conn, did, {0: 2})
        settle.mark_seen(conn, [did], now=at)


def _rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM settled ORDER BY did, q")]


# ---- 정할지 물을지 ----

def test_on_kind_with_one_recommendation_settles(conn, origin_bound):
    assert _why(conn, origin_bound) == ""


def test_off_kind_asks(conn, origin_bound):
    assert "꺼져 있다" in _why(conn, origin_bound, "screen")


def test_unknown_kind_asks(conn, origin_bound):
    assert _why(conn, origin_bound, "nope")


def test_approve_and_secret_cards_ask(conn, origin_bound):
    for second in (tracker.APPROVE_FIX_LABEL, tracker.APPROVE_FIX_LAUNCH, tracker.APPROVE_FIX_THOUGHTS):
        assert "승인" in _why(conn, origin_bound, row=_row(options=["승인한다 — 만든다", second]))
    assert "비밀값" in _why(conn, origin_bound, row=_row(options=[tracker.SECRET_PUT_LABEL, tracker.SECRET_NO_LABEL]))
    assert "확인자" in _why(conn, origin_bound, row=_row(options=[tracker.PROOF_GO_LABEL, tracker.PROOF_NO_LABEL]))


def test_waiting_question_asks(conn, origin_bound):
    text = (f"{tracker.DECISION_PREFIX} 줄 간격 — 빽빽하다 — 1) 좁게 — 더 선다 (권장, 많이 보인다) 2) 넓게 — 편하다"
            " · 기본값(답 없으면): 없음 — 기다린다")
    assert "기다리" in _why(conn, origin_bound, row=tracker.parse_decision(text))


@pytest.mark.parametrize("opts", [(), ("서울", "부산")])
def test_short_question_asks(conn, origin_bound, opts):
    text, hints = decisions.compose_short(ask="어느 쪽인가요?", opts=list(opts))
    assert not hints and decisions.SHORT_NOTE in text
    assert "기다리" in _why(conn, origin_bound, row=tracker.parse_decision(text))     # 기본값 절이 「없음」으로 시작한다


def test_boundary_title_asks(conn, origin_bound):
    assert "합격선" in _why(conn, origin_bound, row=_row(title="이번 판 합격선"))


def test_risk_word_in_option_asks(conn, origin_bound):
    assert "위험 낱말" in _why(conn, origin_bound, row=_row(options=["운영 DB 를 고친다 — 빠르다", OPTS[1]]))
    text, hints = decisions.compose_decision(title="줄 간격", goal="목록을 읽기 쉽게 한다", bg=["운영 DB 에서 처음 보였고 다른 화면은 멀쩡하다"], see=[],
                                             opts=["좁게 => 더 선다", "넓게 => 편하다"], pick=1, why="더 많이 보인다")
    assert not hints and _why(conn, origin_bound, row=tracker.parse_decision(text)) == ""      # 배경의 낱말은 안 본다


@pytest.mark.parametrize("title, opts", [
    ("설계서 승인", ["이대로 승인", "고칠 곳을 적는다"]),
    ("설계서 승인", ["그대로 간다", "처음부터 다시 쓴다"]),
    ("이 설계로 만들까", ["만든다", "고칠 곳을 적는다"]),
    ("다섯 화면의 색", ["승인: 이대로 간다", "안 한다"]),
    ("시안 2회차", ["이대로 만든다", "고칠 곳이 있다"]),
    ("시안 2회차", ["시안대로", "처음부터 다시 그린다"]),
    *(("시안 2회차", [head, "다시 그린다"]) for head in (
        "확정한다", "이 안으로 확정한다", "시안 확정", "통과", "진행한다", "이 안으로 진행한다", "동의한다", "OK", "ok — 만든다")),
])
def test_approval_question_asks_whatever_the_kind(conn, origin_bound, title, opts):
    for kind in ("fork", "screen", "method"):
        tracker.setting_set(conn, settle.key_of(kind), "1")
        assert "승인" in _why(conn, origin_bound, kind, _row(title=title, options=opts))


def test_register_question_under_another_kind_asks(conn, origin_bound):
    for title in ("[판 밖 등록] 줄 오타", "후속 이슈 등록할까"):
        assert "판 밖 등록" in _why(conn, origin_bound, row=_row(title=title))
        assert _why(conn, origin_bound, "outside", _row(title=title))         # 꺼진 종류다 — 돌아가는 길은 그대로 카드다
    tracker.setting_set(conn, "settle.outside", "1")
    row = _row(title="[판 밖 등록] 줄 오타", options=["등록만", "기록만 남긴다"])
    assert _why(conn, origin_bound, "outside", row) == ""


OUTWARD = [
    ("고객사 문의", ["메일을 보낸다", "안 보낸다"]), ("메일을 지금 보낼까", ["그렇게 한다", "미룬다"]),
    ("안내 메일", ["팀원에게 메일을 보내고 닫는다", "닫기만 한다"]), ("반입 안내", ["세션이 직접 발송한다", "미룬다"]),
    ("문의 답", ["넣지 않는다고 회신한다", "답하지 않는다"]), ("고친 것", ["팀원에게 바로 알린다", "모아 둔다"]),
    ("리뷰 답", ["PR 에 댓글을 단다", "안 단다"]), ("점검 안내", ["전체 메시지로 공지한다", "안 한다"]),
    ("원격 가지를 지울까", ["그렇게 한다", "둔다"]), ("옛 가지", ["둘 다 지운다", "둔다"]), ("녹음 지우기", ["모두", "오래된 것만"]),
    ("옛 기록", ["모아서 삭제한다", "둔다"]), ("임시 폴더", ["비우고 다시 만든다", "폴더를 비운다"]), ("실험 가지", ["커밋을 버린다", "둔다"]),
    ("엉킨 이력", ["force push 로 맞춘다", "되돌린 커밋을 얹는다"]), ("이력", ["강제 푸시한다", "둔다"]),
    ("가지 올리기", ["origin 에 올린다", "여기 둔다"]), ("고친 것", ["지금 push 한다", "모았다 한다"]),
    ("공개 저장소", ["발행한다", "둔다"]), ("새 판", ["공개 저장소에 발행", "안에만 둔다"]), ("안내서", ["사내 게시글로 게시한다", "둔다"]),
    ("묶음", ["WAR 를 새로 올린다", "그대로 쓴다"]), ("시험 앱", ["앱을 다시 올린다", "그대로 쓴다"]), ("묶음 전달", ["cells 에 올린다", "여기 둔다"]), ("이 이슈", ["팀으로 올린다", "여기 둔다"]),
    ("고친 가지", ["지금 머지한다", "더 본다"]), ("지금 머지", ["그렇게 한다", "더 본다"]), ("가지", ["main 에 합친다", "더 본다"]),
    ("머지 큐에 올릴까", ["그렇게 한다", "더 본다"]), ("서버 반영", ["지금 배포한다", "저녁에 한다"]), ("시험 열쇠", ["유료로 결제한다", "안 산다"]),
    ("옛 값", ["덮어쓴다 — 되돌릴 수 없다", "둔다"]), ("시험 자료", ["초기화한다", "둔다"]),
    ("고친 것", ["팀 채널에 알린다", "둔다"]), ("고친 가지", ["PR 을 연다", "둔다"]), ("고친 가지", ["PR 을 올린다", "둔다"]), ("측정 글", ["밖에 공유한다", "둔다"]), ("옛 워크트리", ["워크트리를 정리한다", "둔다"]),
]


@pytest.mark.parametrize("title, opts", OUTWARD)
def test_outward_or_irreversible_question_asks(conn, origin_bound, title, opts):
    for kind in ("fork", "screen", "method"):
        tracker.setting_set(conn, settle.key_of(kind), "1")
        assert _why(conn, origin_bound, kind, _row(title=title, options=opts))


HARMLESS = [
    ("목록 묶기", ["목록을 달마다 묶는다", "주마다 묶는다"]), ("글자 크기", ["글자 크기 14px", "글자 크기 16px"]), ("옛 칸", ["옛 칸을 접는다", "그대로 편다"]),
    ("지우기 단추의 자리", ["지우기 단추를 오른쪽에 둔다", "왼쪽에 둔다"]), ("보내기 단추 이름", ["「전하기」", "「넣기」"]),
    ("보낸 글의 색", ["옅게", "그대로"]), ("상한", ["40KB 에서 44KB 로 올린다", "그대로"]), ("탭 자리", ["위 탭 줄로 올린다", "아래에 둔다"]),
    ("머지 화면의 판 이름", ["판 번호", "판 제목"]), ("칸 너비", ["두 칸을 합친다", "나눠 둔다"]), ("빈 목록", ["안내 글을 둔다", "칸을 비워 둔다"]),
    ("답 초안", ["회신 초안만 만든다", "만들지 않는다"]), ("다시 뜨는 때", ["이 판 머지 뒤", "다음 날 아침"]), ("값 두는 곳", ["표에 둔다", "파일에 둔다"]),
    ("지금 꼴", ["이대로 둔다", "두 줄로 나눈다"]), ("칸 이름", ["표 칸을 없앤다", "이름만 바꾼다"]),
    ("단추 이름", ["확정 단추", "OK 단추"]), ("묶음 처리", ["한 번에 진행한다", "나눠서 진행한다"]), ("빈 값", ["통과시킨다", "막는다"]),
    ("값이 굳는 때", ["서버가 확정한다", "하루 안에 확정한다"]),
]


@pytest.mark.parametrize("title, opts", HARMLESS)
def test_plain_design_fork_still_settles(conn, origin_bound, title, opts):
    assert _why(conn, origin_bound, row=_row(title=title, options=opts)) == ""


def test_risk_check_sees_the_title_after_the_dot(conn, origin_bound):
    """저장된 제목은 첫 「·」 에서 잘린다 — CLI 는 「·」 를 거절해도 주소를 직접 부르면 온다."""
    for tail in ("운영 DB 에서 고치기", "가지 지우기", "승인"):
        text = f"{tracker.DECISION_PREFIX} 화면 정리 · {tail} — 빽빽하다 — 1) 좁게 (권장, 더 선다) 2) 넓게 · 기본값(답 없으면): 1 — 좁게"
        row = tracker.parse_decision(text)
        assert row["title"] == "화면 정리" and row["default_opt"] == 1
        assert _why(conn, origin_bound, row=row), tail


def test_outward_words_keep_registering_and_launching(conn, origin_bound):
    """남기기만 하는 것은 낱말이 있어도 정한다(설계 4.3) — 이어서 고치거나 띄우는 것은 묻는다."""
    tracker.setting_set(conn, "settle.outside", "1")
    tracker.setting_set(conn, "settle.launch", "1")
    title, heads = "[판 밖 등록] 메일을 보낼 때 줄이 깨진다", list(settle.OPTION_HEADS.values())
    for n, want in enumerate(settle.OPTION_HEADS, 1):
        assert _why(conn, origin_bound, "outside", _row(title=title, options=heads, default_opt=n)) == "", want
    title = "[판 밖 등록] 옛 가지를 지울까"
    for n, want in enumerate(settle.OPTION_HEADS, 1):
        got = _why(conn, origin_bound, "outside", _row(title=title, options=heads, default_opt=n))
        assert bool(got) == (want in ("here", "launch")), want


def test_risk_tag_asks(conn, origin_bound):
    conn.execute("UPDATE issue SET tags=? WHERE id=?", ("repo:claude,security", origin_bound.iid))
    conn.commit()
    assert "security" in _why(conn, origin_bound)


@pytest.mark.parametrize("label", ["등록만 — 새 이슈로 남긴다", "기록만 남긴다 — 로그에만 남긴다"])
def test_outside_ignores_risk_words_when_only_registering(conn, origin_bound, label):
    tracker.setting_set(conn, "settle.outside", "1")
    row = _row(title="[판 밖 등록] 운영 배포 줄 오타", options=[label, "이 판에서 이어서 고친다 — 함께 고친다"])
    assert _why(conn, origin_bound, "outside", row) == ""
    assert "위험 낱말" in _why(conn, origin_bound, "outside", dict(row, default_opt=2))


LAUNCHING = [
    "후속 이슈로 등록하고 이 판 머지 뒤 바로 띄운다",        # 발사문(`issues._SPAWN_RULE`)이 적으라는 보기 그대로다
    "바로 띄운다",
    "이 판에서 바로 고친다",
]


@pytest.mark.parametrize("option", LAUNCHING)
def test_outside_option_that_also_works_on_it_keeps_the_risk_checks(conn, origin_bound, option):
    tracker.setting_set(conn, "settle.outside", "1")
    opts = [option, "기록만 남긴다"]
    assert "위험 낱말" in _why(conn, origin_bound, "outside", _row(title="운영 배포 줄 오타", options=opts))
    conn.execute("UPDATE issue SET tags=? WHERE id=?", ("repo:claude,security", origin_bound.iid))
    conn.commit()
    assert "security" in _why(conn, origin_bound, "outside", _row(options=opts))


@pytest.mark.parametrize("kind", ["outside", "launch"])
@pytest.mark.parametrize("option", ["지금 고치고 등록은 안 한다", "등록만 하지 말고 바로 띄운다", "기록만 남기고 이어서 한다", "승인 후 띄운다"])
def test_option_outside_the_permitted_forms_asks(conn, origin_bound, kind, option):
    """뜻을 못 읽는 보기로 정하면 뒤에 할 일을 못 찾는다 — 까닭에 쓸 수 있는 꼴을 싣는다."""
    tracker.setting_set(conn, settle.key_of(kind), "1")
    why = _why(conn, origin_bound, kind, _row(options=[option, "기록만 남긴다"]))
    assert f"「{option}」" in why and all(h in why for h in settle.OPTION_HEADS.values())
    asks = option.startswith("승인")                    # 승인하는 보기가 있으면 종류가 무엇이든 묻는다
    assert bool(_why(conn, origin_bound, kind, _row(options=[option, "기록만 남긴다"], default_opt=2))) == asks
    assert bool(_why(conn, origin_bound, "fork", _row(options=[option, "기록만 남긴다"]))) == asks        # 다른 종류는 보기 꼴을 안 가린다


@pytest.mark.parametrize("kind", ["outside", "launch"])
def test_dispose_off_asks(conn, origin_bound, kind):
    """정한 뒤의 할 일이 `issue-dispose` 를 거친다 — 꺼져 있으면 정하고도 이슈를 못 만든다."""
    tracker.setting_set(conn, settle.key_of(kind), "1")
    row = _row(options=["등록만 — 남긴다", "기록만 남긴다"])
    assert _why(conn, origin_bound, kind, row) == ""
    tracker.setting_set(conn, "dispose.on", "0")
    assert "위임 처분" in _why(conn, origin_bound, kind, row)
    assert _why(conn, origin_bound) == ""


def test_outside_register_only_wording_settles_with_a_risk_word(conn, origin_bound):
    tracker.setting_set(conn, "settle.outside", "1")
    row = _row(title="운영 배포 줄 오타", options=["후속 이슈로 등록만 해 둔다", "기록만 남긴다"])
    assert _why(conn, origin_bound, "outside", row) == ""


def test_outside_continue_reads_the_finding_text(conn, origin_bound):
    tracker.setting_set(conn, "settle.outside", "1")
    row = _row(body="운영 DB 에서 보였다", options=["이 판에서 이어서 고친다 — 함께 고친다", "등록만 — 남긴다"])
    assert "위험 낱말" in _why(conn, origin_bound, "outside", row)


def test_no_single_recommendation_asks(conn, origin_bound):
    row = _row(default_opt=None, default_note="")
    assert decisions.suggestion(row["options"], None, None) is None
    assert "권하는 보기" in _why(conn, origin_bound, row=row)


def test_row_without_default_columns_is_read_from_text(conn, origin_bound):
    """결정 행이 생기기 전의 최소 꼴(제목, 본문, 보기) — 권하는 보기는 본문에서 읽는다."""
    body = f"{tracker.DECISION_PREFIX} 줄 간격 — 빽빽하다 — 1) 좁게 — 더 선다 2) 넓게 — 편하다 · 기본값(답 없으면): 2 · 편하다"
    row = {"title": "줄 간격", "body": body, "options": json.dumps(OPTS)}
    assert _why(conn, origin_bound, row=row) == ""
    assert settle.recommended(row) == 2


def test_db_decision_row_is_read(conn, origin_bound):
    did = tracker.add_decision(conn, origin_bound.iid, title="줄 간격", body="빽빽하다", options=OPTS,
                               default_opt=1, default_note="1")
    row = tracker.get_decision(conn, did)
    assert _why(conn, origin_bound, row=row) == ""
    assert settle.recommended(row) == 1


def test_dead_or_unbound_caller_asks(conn, origin_bound):
    assert "호출 세션을 모른다" in _why(conn, origin_bound, sid="")
    assert "묶이지" in _why(conn, origin_bound, sid="bbbb2222")
    assert "돌고 있지" in _why(conn, origin_bound, agents={})
    assert "돌고 있지" in _why(conn, origin_bound, agents=None)


def test_caps(conn, origin_bound):
    for did in range(1, settle.ISSUE_CAP):
        _rec(conn, did, iid=origin_bound.iid, at=NOW)
    # 물은 것, 비율에 안 드는 것, 묶음 속 물음, 어제 것은 상한에 안 든다
    _rec(conn, 100, iid=origin_bound.iid, mode="asked", at=NOW)
    _rec(conn, 101, iid=origin_bound.iid, kind="", at=NOW)
    _rec(conn, 102, iid=origin_bound.iid, q=1, at=NOW)
    _rec(conn, 103, iid=origin_bound.iid, at=OLD)
    assert _why(conn, origin_bound, now=NOW) == ""
    _rec(conn, 104, iid=origin_bound.iid, at=NOW)
    assert f"{settle.ISSUE_CAP}건" in _why(conn, origin_bound, now=NOW)


def test_console_cap(conn, origin_bound):
    for did in range(1, settle.DAY_CAP):
        _rec(conn, did, iid=900000 + did, at=NOW)
    assert _why(conn, origin_bound, now=NOW) == ""
    _rec(conn, 500, iid=900500, at=NOW)
    assert f"{settle.DAY_CAP}건" in _why(conn, origin_bound, now=NOW)


# ---- 기록과 비율 ----

def test_note_answer_fills_existing_rows_only(conn):
    _rec(conn, 1, mode="asked")
    settle.note_answer(conn, 1, {0: 2, 3: 1})
    settle.note_answer(conn, 2, {0: 1})
    assert [(r["did"], r["q"], r["pick"], r["mode"], r["seen_at"]) for r in _rows(conn)] == [(1, 0, 2, "asked", "")]


def test_note_answer_folded_counts_as_seen_and_flipped(conn):
    for q in (1, 2, 3):
        _rec(conn, 1, q=q, mode="asked")
    _rec(conn, 1, q=4, mode="asked")
    settle.note_answer(conn, 1, {1: 1, 2: 2, 3: 0, 4: 2}, folded=(1, 2, 3), now=NOW)
    assert [(r["q"], r["mode"], r["seen_at"]) for r in _rows(conn)] == [
        (1, "settled", NOW), (2, "settled", NOW), (3, "settled", NOW), (4, "asked", "")]
    assert settle.rates(conn, "fork") == {"asked": (0, 1), "flipped": (1, 2)}


def test_mark_seen_keeps_first_time(conn):
    _rec(conn, 1)
    settle.mark_seen(conn, [1], now=OLD)
    settle.mark_seen(conn, [1, 2], now=NOW)
    assert _rows(conn)[0]["seen_at"] == OLD


def test_text_answer_of_bundle_is_not_counted(conn):
    _rec(conn, 1, q=1, mode="asked")
    settle.note_answer(conn, 1, {1: 0})
    _rec(conn, 2, q=1)
    settle.note_answer(conn, 2, {1: 0}, folded=(1,))
    assert settle.rates(conn, "fork") == {"asked": (0, 0), "flipped": (0, 0)}
    _rec(conn, 3, mode="asked")
    settle.note_answer(conn, 3, {0: 0})
    _rec(conn, 4)
    settle.note_answer(conn, 4, {0: 0})
    settle.mark_seen(conn, [4])
    assert settle.rates(conn, "fork") == {"asked": (0, 1), "flipped": (1, 1)}


def test_folded_fork_flipped_by_text_counts_as_flipped(conn):
    """접힌 갈림길을 뒤에 글로 뒤집으면 `pick=0` 이어도 뒤집힌 것이다 — 카드 전체의 글 답(뒤집은 결정 없음)만 빠진다."""
    for did in range(1, 7):
        _rec(conn, did, q=1, mode="asked")
        settle.note_answer(conn, did, {1: 1}, folded=(1,), now=FUTURE)
    for did in (1, 2):
        conn.execute("UPDATE settled SET pick=0, flip_did=? WHERE did=?", (100 + did, did))
    conn.commit()
    assert settle.rates(conn, "fork")["flipped"] == (2, 6)
    assert "2건" in settle.brake(conn, "fork")


def test_rates_cover_last_30_days(conn):
    _rec(conn, 1, mode="asked", at="2026-11-28T00:00:00")
    _rec(conn, 2, mode="asked", at="2026-11-29T00:00:00")
    for did in (1, 2):
        settle.note_answer(conn, did, {0: 1})
    _rec(conn, 3, mode="asked", at=NOW)                     # 답이 안 온 것
    _rec(conn, 4, at=NOW)                                   # 안 본 것
    assert settle.rates(conn, "fork", now=NOW) == {"asked": (1, 1), "flipped": (0, 0)}


# ---- 브레이크와 켠 시각 ----

def test_brake_counts_only_seen(conn):
    _seen(conn, 6, 2)
    for did in range(50, 70):
        _rec(conn, did)                                     # 안 본 20건
    why = settle.brake(conn, "fork", now=NOW)
    assert "6건" in why and "2건" in why
    assert not defaults.get(conn, "settle.fork")
    off = json.loads(tracker.setting_get(conn, "settle.off_why.fork"))
    assert off == {"at": NOW, "text": why}
    assert settle.off_counts(why) == (6, 2, 20) and settle.off_counts("손으로 껐다") is None      # 설정 화면과 저녁 한 장이 읽는 셋
    assert settle.brake(conn, "fork", now=NOW) == ""        # 이미 꺼졌다


def test_brake_needs_more_than_five(conn):
    _seen(conn, 5, 5)
    assert settle.brake(conn, "fork") == ""
    assert defaults.get(conn, "settle.fork")


def test_brake_uses_setting_ratio_and_last_twenty(conn):
    _seen(conn, 5, 5, at="2998-01-01T00:00:00")             # 최근 20건 밖
    _seen(conn, 20, 4, start=100)                           # 20% 는 「넘음」이 아니다
    assert settle.brake(conn, "fork") == ""
    defaults.put(conn, "settle.brake_pct", "15")
    assert settle.brake(conn, "fork")


@pytest.mark.parametrize("key", [f"settle.{k}" for k in settle.KINDS] + ["settle.brake_pct"])
def test_team_cannot_give_settle_settings(key):
    assert not defaults.team_accepts(defaults.spec(key), str(defaults.spec(key).default))


def test_brake_works_under_a_team_lock_row(conn):
    tracker.setting_set(conn, defaults.TEAM_PREFIX + "settle.fork", json.dumps({"mode": "lock", "value": "1"}))
    _seen(conn, 6, 6)
    assert settle.brake(conn, "fork")
    assert not defaults.get(conn, "settle.fork")


def test_turning_on_starts_over(conn):
    _seen(conn, 6, 6, at=OLD)
    assert settle.turned_on(conn, "fork") == ""             # 한 번도 안 바꾼 칸은 처음부터 센다
    assert settle.brake(conn, "fork")
    defaults.put(conn, "settle.fork", "1")
    on_at = settle.turned_on(conn, "fork")
    assert on_at > OLD
    assert tracker.setting_get(conn, "settle.off_why.fork") == ""
    assert settle.brake(conn, "fork") == ""
    assert defaults.get(conn, "settle.fork")


def test_a_fold_counts_from_when_it_was_answered(conn):
    """접힌 갈림길은 답한 때가 정한 때다 — 꺼져 있을 때 올린 카드라도 켠 뒤에 답했으면 센다."""
    tracker.setting_set(conn, settle.ON_AT + "fork", "2027-01-01T00:00:00")
    for did in range(1, 13):
        _rec(conn, did, q=1, mode="asked", at=OLD)
        settle.note_answer(conn, did, {1: 2 if did > 6 else 1}, folded=(1,), now="2026-12-30T00:00:00" if did > 6 else "2027-01-02T00:00:00")
    assert settle.brake(conn, "fork") == ""                 # 뒤집힌 여섯은 켜기 전에 답했다
    for did in range(20, 26):
        _rec(conn, did, q=1, mode="asked", at=OLD)
        settle.note_answer(conn, did, {1: 2}, folded=(1,), now="2027-01-03T00:00:00")
    assert settle.off_counts(settle.brake(conn, "fork"))[:2] == (12, 6)


def test_the_last_twenty_follow_the_answer_time_of_folds(conn):
    _seen(conn, 20, 0, start=100, at="2027-01-01T00:00:00")
    for did in range(1, 7):
        _rec(conn, did, q=1, mode="asked", at=OLD)
        settle.note_answer(conn, did, {1: 2}, folded=(1,), now="2027-01-02T00:00:00")
    assert settle.off_counts(settle.brake(conn, "fork"))[:2] == (20, 6)


def test_saving_on_again_keeps_turned_on(conn):
    defaults.put(conn, "settle.fork", "1")                  # 공장값이 켬이라 바뀐 것이 없다
    assert settle.turned_on(conn, "fork") == ""
    tracker.setting_set(conn, "settle.on_at.screen", OLD)
    tracker.setting_set(conn, "settle.screen", "1")
    defaults.put(conn, "settle.screen", "1")
    assert settle.turned_on(conn, "screen") == OLD


def test_follow_team_turning_on_is_stamped(conn):
    defaults.put(conn, "settle.fork", "0")
    tracker.setting_set(conn, "settle.off_why.fork", json.dumps({"at": OLD, "text": "껐다"}))
    defaults.follow_team(conn, "settle.fork")               # 공장값(켬)으로 돌아간다
    assert settle.turned_on(conn, "fork")
    assert tracker.setting_get(conn, "settle.off_why.fork") == ""


# ---- 번호 바꿈, 이월, 지우기 ----

def _flip(conn, did, flip_did, made=None):
    conn.execute("UPDATE settled SET flip_did=?, made_issue=? WHERE did=?", (flip_did, made, did))
    conn.commit()


def test_renumber_keeps_row(conn):
    team_fixture.joined(conn)
    iid = new_issue(conn, "번호가 바뀌는 이슈")
    did = tracker.add_decision(conn, iid, title="줄 간격", body="", options=OPTS)
    flip = tracker.add_decision(conn, iid, title="[뒤집음] 줄 간격", body="", options=OPTS)
    _rec(conn, did, iid=iid)
    _flip(conn, did, flip)
    for old, new in ((did, 70001), (flip, 70002)):
        with teamschema.applying(conn, "t"):
            teampush.renumber_decision(conn, iid, old, dict(tracker.get_decision(conn, old), id=new))
    assert [(r["did"], r["flip_did"]) for r in _rows(conn)] == [(70001, 70002)]


def test_promote_moves_rows_and_made_issue(conn):
    migrate.ensure_map(conn)
    _rec(conn, 11, iid=5)
    _rec(conn, 12, iid=6)
    _flip(conn, 11, 13)
    _flip(conn, 12, 14, made=5)
    for old, new in ((11, 111), (13, 113), (14, 114)):
        migrate.map_put(conn, "decision", old, new, {})
    teampromote._move_launch(conn, 5, 500)
    assert [(r["did"], r["issue_id"], r["flip_did"], r["made_issue"]) for r in _rows(conn)] == [
        (12, 6, 114, 500), (111, 500, 113, None)]


def test_carry_follows_the_card(conn):
    _rec(conn, 1, iid=5, mode="asked")
    settle.carry(conn, 1, 2, 9)
    assert [(r["did"], r["issue_id"]) for r in _rows(conn)] == [(2, 9)]
    settle.note_answer(conn, 2, {0: 1})
    assert settle.rates(conn, "fork")["asked"] == (1, 1)


def test_carrying_an_open_card_takes_the_row_along(conn):
    old, kid = new_issue(conn, "닫는 이슈"), new_issue(conn, "후속 이슈")
    did = tracker.add_decision(conn, old, title="줄 간격", body="", options=OPTS)
    _rec(conn, did, iid=old, mode="asked")
    assert issues._carry_decisions(conn, old, kid, tracker.unanswered_decisions(conn, old)) == 1
    new = tracker.get_decision(conn, did)["carried_to"]
    assert [(r["did"], r["issue_id"]) for r in _rows(conn)] == [(new, kid)]


def test_delete_issue_drops_rows_and_made_issue(conn):
    gone, kept = new_issue(conn, "지울 이슈"), new_issue(conn, "남는 이슈")
    _rec(conn, 1, iid=gone)
    _rec(conn, 2, iid=kept)
    _flip(conn, 2, None, made=gone)
    tracker.delete(conn, gone)
    assert [(r["did"], r["made_issue"]) for r in _rows(conn)] == [(2, None)]
