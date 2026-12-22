"""이슈 상세에서 결정을 바로 답한다(이슈 #1326) — 파서 방어·현 상태 유지 번호·결정 모델·일괄 끝점·렌더.

정본은 `specs/2026-10-27-decide-inline-mockups/decisions.md`(결정 번호는 그 표의 번호)다."""
import pytest

import tracker


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


# 실결정 1326.2 원문 — 첫 선택지 글에 「기본값」 낱말이 들어 있다(「발사문 결정마다 기본값 의무」).
REAL_1326_2 = (
    "[결정 필요] 이번 판 합격선 — 1) 이슈 본문대로: 선택지 카드·모두 제안대로·발사문 결정마다 기본값 의무"
    " + #1218·#1220 마킹 닫기, /decisions 화면 재편과 #1318 치수 교정은 밖 (권장) 2) 경계를 바꾼다(직접 답에 적기)"
    " · 기본값(답 없으면): 1")


# --- T1 파서 방어 좁히기 ----------------------------------------------------------

def test_word_default_inside_option_keeps_structure():
    """1326.2 — 선택지 글 속 「기본값」 낱말 때문에 구조를 통째로 버리면 선택지가 「현 상태 유지」 하나만
    남아, 사람이 누른 1 이 「아무것도 안 함」으로 기록됐다."""
    d = tracker.parse_decision(REAL_1326_2)
    assert d["title"] == "이번 판 합격선"
    assert len(d["options"]) == 2
    assert d["options"][0].startswith("이슈 본문대로: 선택지 카드")
    assert d["options"][1] == "경계를 바꾼다(직접 답에 적기)"
    assert d["default_opt"] == 1


@pytest.mark.parametrize("raw", [
    # 기본값 절이 선택지로 샌 실데이터 꼴(라이브 말뭉치 2026-10-27) — 여전히 구조를 버린다.
    "[결정 필요] 등록 — 1) 등록 · 기본값: 1 2) 안 한다",
    "[결정 필요] 방향 — 1) A 대기열 2) B 시기보드 / 조합, 기본값 A+C 조합",
    "[결정 필요] 자리 — 1) 새 서브탭 2) /issues 확장, 기본값 새 서브탭",
    "[결정 필요] 정리 — 1) F1 등록 2) F3 은 spec 기록 종결(기본값)",
])
def test_leaked_default_clause_still_drops_structure(raw):
    d = tracker.parse_decision(raw)
    assert d["options"] == []
    assert d["default_opt"] is None


@pytest.mark.parametrize("word", ["코드 기본값이 있어 무영향", "Tomcat 기본값 그대로", "페이지 기본값대로 승인"])
def test_default_word_in_prose_is_not_a_clause(word):
    d = tracker.parse_decision(f"[결정 필요] 고칠까 — 1) 고친다 2) {word} · 기본값: 2")
    assert d["options"] == ["고친다", word]
    assert d["default_opt"] == 2


def test_leak_predicate_matches_clause_only():
    leaked = tracker.default_clause_leaked
    assert leaked("발송 안 함 · 기본값: 1")
    assert leaked("C) 직접 전달. 기본값=C")
    assert leaked("F3 은 기록 종결(기본값)")
    assert leaked("이관 후, 기본값 이관 전")
    assert not leaked("발사문 결정마다 기본값 의무 + 마킹 닫기")
    assert not leaked("코드 기본값이 있어 부팅 무영향")


# --- T2 「현 상태 유지」에 번호로 답이 새지 않게(결정 12 개정) -------------------------

def _free_form_decision(conn):
    """파서가 선택지를 못 만든 결정 — 저장 선택지는 자동으로 붙은 「현 상태 유지」 하나다."""
    iid = tracker.create(conn, "번호 답 시험", size="S")
    did = tracker.add_decision(conn, iid, title="자유 답", body="[결정 필요] 자유 답 — 글로 적어라")
    assert tracker.decision_options(tracker.get_decision(conn, did)) == [tracker.STATUS_QUO_LABEL]
    return iid, did


def test_number_answer_to_lone_status_quo_is_refused(conn):
    import decisions as dmod
    _iid, did = _free_form_decision(conn)
    code, body, _loc = dmod.handle_answer(did, {"opt": ["1"]})
    assert code == 400
    assert "현 상태 유지" in body
    assert tracker.get_decision(conn, did)["state"] == "open"


def test_status_quo_button_still_answers(conn):
    """화면의 「현 상태 유지」 단추는 `sq=1` 을 실어 그대로 답한다 — 고른 것이 분명하다."""
    import decisions as dmod
    _iid, did = _free_form_decision(conn)
    code, _b, _loc = dmod.handle_answer(did, {"opt": ["1"], "sq": ["1"]})
    assert code == 200
    assert tracker.get_decision(conn, did)["answer_opt"] == 1


def test_number_keys_skip_status_quo_button():
    import pathlib
    js = (pathlib.Path(tracker.__file__).parent / "web" / "keys.js").read_text(encoding="utf-8")
    assert """answerRow('button[name=opt][value="'+c+'"]:not(.sq)')""" in js


# --- T3 결정 모델 — 쪼개기 규칙 Python 정본(결정 32) ----------------------------------
#
# 픽스처: 시안 시드 5건(`specs/…/src/dec-lines.txt` + seed.py 의 한 건짜리)과 실결정 여덟 건
# (`fixtures/decide-inline-real.json` — 라이브 tracker 를 읽기 전용으로 뜬 행 그대로, 2026-10-27).
# 기대값은 시안의 JS 참고 구현(`src/mock.js`)과 대조했다 — 다른 곳은 배경(앞머리)을 `—` 없는 본문에서도
# 첫 선택지 표지 앞까지로 넓힌 것과, 옛 행(1108)의 묶음 기본값을 본문 절에서 읽는 것 둘이다.

import json
import os

# 시드는 `specs/…/src/dec-lines.txt` 의 사본이다 — `specs/` 는 발행 트리에서 빠져 발행 pytest 가 못 읽는다(#1344).
_FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
_SEED_LINES = os.path.join(_FIX, "decide-inline-seed-lines.txt")
_REAL = os.path.join(_FIX, "decide-inline-real.json")


class _Row(dict):
    """sqlite3.Row 처럼 `row["options"]` 가 JSON 글인 행."""
    def __getitem__(self, k):
        v = dict.__getitem__(self, k)
        return json.dumps(v, ensure_ascii=False) if k == "options" else v


def _seed_rows():
    lines = [ln for ln in open(_SEED_LINES, encoding="utf-8").read().splitlines() if ln.strip()]
    lines.append(f"{tracker.DECISION_PREFIX} 리포트 파일 위치 — 1) evidence/ 아래 2) docs/ 아래 · 기본값(답 없으면): 1")
    out = []
    for t in lines:
        p = tracker.parse_decision(t)
        out.append(_Row(title=p["title"], body=p["body"], options=p["options"] + [tracker.STATUS_QUO_LABEL],
                        default_opt=p["default_opt"], default_note=p["default_note"]))
    return out


def _real(did):
    for r in json.load(open(_REAL, encoding="utf-8")):
        if r["id"] == did:
            return _Row(r)
    raise KeyError(did)


def _model(row):
    import decisions as dmod
    return dmod.decision_model(row)


def test_model_bundle_seed_proposal():
    """시드 1(= 실결정 1108 꼴) — 물음 셋의 제안 조합과 글 답(결정 3·17)."""
    m = _model(_seed_rows()[0])
    p = m["proposal"]
    assert p["kind"] == "bundle" and p["picks"] == [0, 0, 0]
    assert p["text"] == ("1) 접근: A 에이전트+프로필 · 2) 자리: 개인 ~/.claude/agents"
                         " · 3) 관제소에서 띄우는 태그: ux 만")
    assert p["short"] == "A 에이전트+프로필 · 개인 ~/.claude/agents · ux 만"
    assert m["memo"] == "설계 8절"
    b = m["bundle"]
    assert [s["label"] for s in b["subs"]] == ["접근", "자리", "관제소에서 띄우는 태그"]
    assert b["subs"][1]["opts"][0]["note"] == "팀 공개는 시범 뒤"


def test_model_old_bundle_reads_default_from_body():
    """실결정 1108 — 옛 파서가 기본값 메모를 버린 행도 본문 절에서 같은 제안을 읽는다."""
    m = _model(_real(1108))
    assert m["proposal"]["kind"] == "bundle"
    assert m["proposal"]["short"] == "A 에이전트+프로필 · 개인 ~/.claude/agents · ux 만"
    assert m["memo"] == "설계 8절"


def test_model_no_default_is_direct_answer():
    """시드 2(실결정 H4) — 기본값 없음 + 글 권장 1번 = 직접 답할 결정(결정 4·7). 배경은 자르지 않는다."""
    m = _model(_seed_rows()[1])
    assert m["proposal"] is None
    assert m["rec"] == 1
    assert m["pre"].startswith("실측(10-23): dnf install python3.11") and m["pre"].endswith("닿음)")
    assert m["sq"] == 4


def test_model_numeric_default_and_memo():
    rows = _seed_rows()
    m3, m4, m5 = _model(rows[2]), _model(rows[3]), _model(rows[4])
    assert m3["proposal"]["short"] == "1) 머리에 「영상 판독 재현본 — 원본 리포트가 아니다」 띠를 단다"
    assert m3["memo"] == ""
    assert m4["proposal"]["opt"] == 3 and m4["proposal"]["text"] == "3) 등록하지 않고 표에만 남긴다"
    assert m4["memo"] == "M 아홉은 어느 쪽이든 따로 판"
    assert m5["proposal"]["short"] == "1) evidence/ 아래"


def test_model_1326_2_has_proposal_one():
    p = tracker.parse_decision(REAL_1326_2)
    m = _model(_Row(title=p["title"], body=p["body"], options=p["options"] + [tracker.STATUS_QUO_LABEL],
                    default_opt=p["default_opt"], default_note=p["default_note"]))
    assert m["proposal"]["opt"] == 1 and m["rec"] == 1
    assert m["proposal"]["short"] == "1) 이슈 본문대로"


@pytest.mark.parametrize("did,head,detail,rec,note", [
    (1232, "머리에 「영상 판독 재현본 — 원본 리포트가 아니다」 띠를 단다", "인쇄에도 나옴", False, ""),  # 낫표 안 「—」
    (703, "한 자리를 고치고 시험 한 벌을 더한 뒤 그 변경만 짧게 한 번 더 리뷰한다", "", True,
     "리뷰 상한을 넘는 수리라 승인이 필요"),                                                       # (권장, 이유)
    (887, "뗀다", "", True, "다시 발화할 이벤트가 없다"),                                             # (권고, 이유)
    (744, "제안대로", None, False, ""),                                                          # 400자 꼴
    (622, "안8 을 조각으로 추가하고 단말 조각 #866 은 안8 머지를 기다린다, ②③ 은 #862 밖 별도 이슈로 등록",
     "", False, ""),                                                                           # 구분자 없는 긴 글
])
def test_split_label_real(did, head, detail, rec, note):
    import decisions as dmod
    s = dmod.split_label(tracker.decision_options(_real(did))[0])
    assert s["head"] == head
    if detail is not None:
        assert s["detail"] == detail
    else:
        assert s["detail"].startswith("keys.mjs [23]")
    assert s["rec"] is rec and s["rec_note"] == note


# #1498 §5.1 — `(` 는 짝 `)` 가 글 끝일 때만 구분자다. 글 중간에서 닫히는 괄호는 통째로 건너뛴다.
_REAL_1491_2 = ("세션이 bin/console post 로 사람 완료 길(state·set·update)을 불러 닫기 게이트를 건너뛸 수 없다"
                "(그물 테스트 포함) — 사람 화면의 리포트 없는 완료와 개인 모드에서 공유 토큰을 손으로 실은 curl 은 밖 (권장)")


def test_split_label_mid_paren_is_not_separator():
    """#1491.2 — 위치 30 의 `(` 는 49 에서 닫히고, 다음 후보 `(그물`·` — ` 는 60 밖이라 통째로 머리다."""
    import decisions as dmod
    s = dmod.split_label(_REAL_1491_2)
    assert s["head"] == _REAL_1491_2[:-len(" (권장)")]
    assert s["detail"] == "" and s["rec"] is True and s["rec_note"] == ""


def test_split_label_skips_mid_paren_then_finds_next_separator():
    """중간 괄호를 건너뛴 뒤 4~60 안의 다음 구분자에서 나눈다 — 괄호 안의 ` · ` 도 구분자가 아니다."""
    import decisions as dmod
    t = "세 번째 화면(목록 · 상세 · 편집)을 손본다 — 머리 줄의 넘침을 고치고 폰 시트를 다시 그린다"
    s = dmod.split_label(t)
    assert s["head"] == "세 번째 화면(목록 · 상세 · 편집)을 손본다"
    assert s["detail"] == "머리 줄의 넘침을 고치고 폰 시트를 다시 그린다"


@pytest.mark.parametrize("raw,head,detail", [
    # #1389 갈림길 1(로그 17529) — 끝 괄호 꼴은 지금처럼 나눈다
    ("넣고 경고(메뉴·번역 병합이 실린다, Studio 가 다시 구운 제품 _wpack_ 이나 실수 수정도 종료 0 으로 운영에 간다)",
     "넣고 경고", "메뉴·번역 병합이 실린다, Studio 가 다시 구운 제품 _wpack_ 이나 실수 수정도 종료 0 으로 운영에 간다"),
    ("menu-catalog.json·lang/*.js 만 넣고 다른 것이 있으면 멈춤(사이트 WAR 에 더 가깝다, 제품 파일을 고친 개발자는 막히고"
     " 목록 유지가 필요하다)",
     "menu-catalog.json·lang/*.js 만 넣고 다른 것이 있으면 멈춤",
     "사이트 WAR 에 더 가깝다, 제품 파일을 고친 개발자는 막히고 목록 유지가 필요하다"),
    # 끝 괄호 안에 괄호가 또 있어도 바깥 짝만 뗀다
    ("설정 파일을 하나로 합치고 경고를 띄운다(옛 이름(site.toml)은 한 판 동안 읽는다)",
     "설정 파일을 하나로 합치고 경고를 띄운다", "옛 이름(site.toml)은 한 판 동안 읽는다"),
])
def test_split_label_end_paren_still_splits(raw, head, detail):
    import decisions as dmod
    s = dmod.split_label(raw)
    assert (s["head"], s["detail"]) == (head, detail)


def test_split_label_never_truncates():
    import decisions as dmod
    for did in (657, 744, 506, 622):
        for o in tracker.decision_options(_real(did)):
            s = dmod.split_label(o)
            assert "…" not in s["head"]
            assert len(s["head"]) + len(s["detail"]) >= len(o) - 30   # 권장 표시·구분자만 빠진다


def test_bundle_selection_from_form():
    import decisions as dmod
    b = _model(_seed_rows()[0])["bundle"]
    assert dmod.bundle_selection(b, {"b0": ["0"], "b1": ["1"], "b2": ["0"]}) == [0, 1, 0]
    assert dmod.bundle_selection(b, {"b0": ["0"], "b1": ["9"], "b2": ["0"]}) is None
    assert dmod.bundle_selection(b, {"b0": ["0"], "b2": ["0"]}) is None
    assert dmod.bundle_text(b, [0, 1, 0]).startswith("1) 접근: A 에이전트+프로필 · 2) 자리: 관제소 플러그인")


# --- T4 일괄 끝점 `POST /issues/<id>/decisions/accept-proposals`(구현 계약) ------------

def _seeded_issue(conn):
    """시안 시드 이슈 — 결정 넷(묶음 1 · 글 권장만 있는 결정 1 · 숫자 기본값 2)."""
    import issues
    iid = tracker.create(conn, "결정 화면 시험 — 묶음 결정 넷", size="S")
    for t in open(_SEED_LINES, encoding="utf-8").read().splitlines():
        if t.strip():
            issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, t), t)
    return iid, [r["id"] for r in tracker.decisions(conn, iid)]


def _bulk_fields(conn, ids):
    import decisions as dmod
    out = []
    for did in ids:
        p = dmod.decision_model(tracker.get_decision(conn, did))["suggest"]
        out.append(f"{did}:{'b' if p['kind'] == 'bundle' else p['opt']}")
    return out


def test_grace_constant_is_ten_seconds():
    import decisions as dmod
    assert dmod.BULK_GRACE_SECONDS == 10


def test_accept_proposals_answers_each_and_logs_one_line(conn, monkeypatch):
    import batch
    import decisions as dmod
    resumed = []
    monkeypatch.setattr(batch, "resume_on_decision",
                        lambda c, iid, **kw: resumed.append((iid, kw)) or ("", ""))
    iid, ids = _seeded_issue(conn)
    d1, d2, d3, d4 = ids
    code, obj, loc = dmod.handle_accept_proposals(iid, {"d": _bulk_fields(conn, [d1, d3, d4])})
    assert code == 200
    assert obj["ok"] == [d1, d3, d4] and obj["fail"] == []
    assert obj["open_left"] == 1
    assert loc == f"/issues/{iid}"
    r1, r3, r4 = (tracker.get_decision(conn, d) for d in (d1, d3, d4))
    assert r1["answer"] == ("1) 접근: A 에이전트+프로필 · 2) 자리: 개인 ~/.claude/agents"
                            " · 3) 관제소에서 띄우는 태그: ux 만") and r1["answer_opt"] is None
    assert (r3["answer"], r3["answer_opt"]) == ("1) 머리에 「영상 판독 재현본 — 원본 리포트가 아니다」 띠를 단다(인쇄에도 나옴)", 1)
    assert (r4["answer_opt"], r4["answered_by"]) == (3, "user")
    assert tracker.get_decision(conn, d2)["state"] == "open"
    logs = [e["text"] for e in tracker.logs(conn, iid) if e["text"].startswith("[모두 제안대로]")]
    assert logs == [f"[모두 제안대로] 3건 — {iid}.1 · {iid}.3 · {iid}.4"]
    assert resumed == [(iid, {"by": "user", "source": "answer", "dids": [d1, d3, d4]})]     # 재개는 끝에 한 번


def test_accept_proposals_skips_answered_changed_and_foreign(conn, monkeypatch):
    import batch
    import decisions as dmod
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    iid, ids = _seeded_issue(conn)
    d1, d2, d3, d4 = ids
    other = tracker.create(conn, "남의 이슈", size="S")
    fd = tracker.add_decision(conn, other, title="남", body="b", options=["가", "나"], default_opt=1)
    none = tracker.add_decision(conn, iid, title="제안 없음", body="", options=["가", "나"])
    tracker.answer_decision(conn, d3, answer="2) 표지 없이", answer_opt=2, by="user")
    code, obj, _loc = dmod.handle_accept_proposals(iid, {"d": [
        f"{d3}:1",          # 이미 답했다 — 덮지 않는다
        f"{d4}:1",          # 화면이 본 제안(1)과 서버의 제안(3)이 다르다
        f"{d2}:2",          # 글 권장(1)과 다른 번호
        f"{none}:1",        # 제안이 없는 결정(직접 답할 결정)
        f"{fd}:1",          # 남의 이슈 결정
        "x:1",              # 형식 밖
    ]})
    assert code == 200 and obj["ok"] == []
    assert [f["id"] for f in obj["fail"]] == [d3, d4, d2, none, fd]
    assert tracker.get_decision(conn, d3)["answer_opt"] == 2
    assert tracker.get_decision(conn, d4)["state"] == "open"
    assert tracker.get_decision(conn, fd)["state"] == "open"
    assert not [e for e in tracker.logs(conn, iid) if e["text"].startswith("[모두 제안대로]")]


def test_accept_proposals_empty_is_400(conn):
    import decisions as dmod
    iid, _ids = _seeded_issue(conn)
    code, obj, _loc = dmod.handle_accept_proposals(iid, {})
    assert code == 400 and obj["error"]


def test_accept_proposals_back_to_flow(conn, monkeypatch):
    import batch
    import decisions as dmod
    import flow
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    iid, ids = _seeded_issue(conn)
    _c, _o, loc = dmod.handle_accept_proposals(iid, {"d": _bulk_fields(conn, ids[2:3]), "back": [flow.BACK]})
    assert loc == flow.back_loc({"back": [flow.BACK]})


def test_accept_proposals_back_now_marks_refusal(conn, monkeypatch):
    """리뷰 I2(b) — 옛 지금 화면(`back=now`)에서 보낸 「제안대로」가 하나라도 받아지지 않으면 `/issues?nx=refused` 로
    돌아온다(표식으로 거절을 가른다). 모두 받아지면 그대로 `/issues` — 「지금」을 이슈로 합쳤다(#20145 판 2)."""
    import batch
    import decisions as dmod
    import flow
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    iid, ids = _seeded_issue(conn)
    d1, _d2, d3, d4 = ids
    good = _bulk_fields(conn, [d1])
    _c, obj, loc = dmod.handle_accept_proposals(iid, {"d": good, "back": [flow.NOW_BACK]})
    assert obj["fail"] == [] and loc == "/issues"
    _c, obj, loc = dmod.handle_accept_proposals(iid, {"d": [f"{d4}:1"] + _bulk_fields(conn, [d3]),
                                                      "back": [flow.NOW_BACK]})
    assert [f["id"] for f in obj["fail"]] == [d4] and obj["ok"] == [d3]
    assert loc == "/issues?nx=refused" == flow.NOW_REFUSED_LOC == flow.FLOW_REFUSED_LOC
    # 이슈 화면 패널의 결정 판(`back=flow`, 이슈 #2344 판 4)도 같은 표식 — 경로는 `/issues` 그대로(다 받은 경우는 아래 시험)
    _c, _o, loc = dmod.handle_accept_proposals(iid, {"d": [f"{d4}:1"], "back": [flow.BACK]})
    assert loc == "/issues?nx=refused" == flow.FLOW_REFUSED_LOC
    # 기본은 이슈 상세 그대로
    _c, _o, loc = dmod.handle_accept_proposals(iid, {"d": [f"{d4}:1"]})
    assert loc == f"/issues/{iid}"


def test_single_bundle_answer_from_radios(conn, monkeypatch):
    """「이 조합으로 답」(결정 3·17) — 라디오 `b0`… 를 같은 모델로 글 답으로 엮는다(JS 없이 돈다)."""
    import batch
    import decisions as dmod
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    iid, ids = _seeded_issue(conn)
    code, _b, _loc = dmod.handle_answer(ids[0], {"b0": ["0"], "b1": ["1"], "b2": ["0"]})
    assert code == 200
    row = tracker.get_decision(conn, ids[0])
    assert row["answer"] == ("1) 접근: A 에이전트+프로필 · 2) 자리: 관제소 플러그인 claude-plugin/agents"
                             " · 3) 관제소에서 띄우는 태그: ux 만")
    assert row["answer_opt"] is None


def test_accept_proposals_route_303_json_and_token(monkeypatch):
    import batch
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    conn = tracker.connect()
    iid, ids = _seeded_issue(conn)
    fields = _bulk_fields(conn, [ids[2]])
    jfields = _bulk_fields(conn, [ids[3]])
    conn.close()
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    path = f"/issues/{iid}/decisions/accept-proposals"
    import urllib.parse
    with LiveConsole() as c:
        code, _loc, _ = c.post(path, {"d": fields})
        assert code == 403
        code, loc, _ = c.post(path, {"d": fields}, token="tok")
        assert (code, loc) == (303, f"/issues/{iid}")
        body = urllib.parse.urlencode({"token": "tok", "d": jfields[0]}).encode()
        code, hdrs, text = c.request("POST", path, {
            "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}, body)
        assert code == 200 and "application/json" in hdrs["content-type"]
        assert json.loads(text)["ok"] == [ids[3]]
        # sendBeacon 은 FormData(multipart)로 보낸다 — 토큰은 본문 필드다(구현 계약)
        conn = tracker.connect()
        tracker.reopen_decision(conn, ids[2])
        conn.close()
        bnd = "XbeaconX"
        mp = (f'--{bnd}\r\nContent-Disposition: form-data; name="token"\r\n\r\ntok\r\n'
              f'--{bnd}\r\nContent-Disposition: form-data; name="d"\r\n\r\n{fields[0]}\r\n--{bnd}--\r\n').encode()
        code, _h, _t = c.request("POST", path, {"Content-Type": f"multipart/form-data; boundary={bnd}"}, mp)
        assert code == 303
    conn = tracker.connect()
    assert tracker.get_decision(conn, ids[2])["state"] == "answered"
    conn.close()


# --- T5 결정 행·카드 렌더 -------------------------------------------------------------

def _row_html(html, did):
    """카드 html 에서 결정 한 건(`id="d<id>"`)의 줄만 — 다음 결정 줄 앞까지."""
    part = html.split(f'id="d{did}"', 1)[1]
    return part.split('<div class="row drow"', 1)[0]


def _card(conn, iid):
    import issues
    return issues.decision_card("tok", iid, "/issues")


def test_card_orders_proposals_bulk_then_direct(conn):
    """결정 21 — 「제안이 있는 결정 N」 → 일괄 줄 → 「직접 답할 결정 N」. 일괄 단추는 이슈에 하나(결정 6)."""
    iid, ids = _seeded_issue(conn)
    none = tracker.add_decision(conn, iid, title="제안 없음", body="", options=["가", "나"])
    h = _card(conn, iid)
    btn = "제안대로 4건 보내기</button>"
    a, bulk, b = h.index("제안이 있는 결정 4"), h.index(btn), h.index("직접 답할 결정 1</h3>")
    assert a < h.index(f'id="d{ids[0]}"') < h.index(f'id="d{ids[3]}"') < bulk < b < h.index(f'id="d{none}"')
    assert h.count(btn) == 1 and h.count('class="btn primary') == 1
    assert 'class="card dz"' in h and 'id="idec"' in h and 'data-grace="10"' in h
    # 일괄 폼은 화면이 「든다」고 보인 결정만 싣는다(결정 7) — 글 권장만 있는 2번도 들고(#20056 판단 1) 제안 없는
    # 결정은 없다
    form = h[h.index('class="bulkf"'):h.index(btn)]
    assert f'action="/issues/{iid}/decisions/accept-proposals"' in h
    assert f'value="{ids[0]}:b"' in form and f'value="{ids[2]}:1"' in form and f'value="{ids[3]}:3"' in form
    assert f'value="{ids[1]}:1"' in form and f'value="{none}:' not in form
    assert "은 제안이 없어 빠진다" in h and "다 답해도 세션은 띄우지 않는다(이어 발사 꺼짐)" in h


def test_proposal_row_collapses_to_one_line(conn):
    """결정 22 — 「[제안] 요약」 + 「제안대로 답」(form.def, 단건 POST) + 메모 + 「다르게 고르기 · 근거 보기」 접이."""
    iid, ids = _seeded_issue(conn)
    r4 = _row_html(_card(conn, iid), ids[3])
    assert '<span class="dtag prop">제안</span> <span class="qs">3) 등록하지 않고 표에만 남긴다</span>' in r4
    assert f'<form class="def" action="/decisions/{ids[3]}/answer"' in r4
    assert '<input type="hidden" name="opt" value="3">' in r4 and "제안대로 답</button>" in r4
    assert "제안 메모: M 아홉은 어느 쪽이든 따로 판" in r4
    assert '<details class="more"><summary>다르게 고르기 · 근거 보기</summary>' in r4
    # 선택지 카드 — 번호 원 + 머리 + 근거 접이 + 「이걸로 답」(결정 1·11)
    assert '<span class="num">1</span>' in r4 and "P1 다섯만 S 판 하나로 등록" in r4
    assert "<summary>근거 보기</summary>" in r4 and "이걸로 답</button>" in r4
    assert 'name="opt" value="3"' in r4
    # 기본값 단추·「기본값 메모 —」 줄은 없어졌다(결정 5)
    assert ">기본값</button>" not in r4 and "기본값 메모 —" not in r4


def test_status_quo_has_no_number(conn):
    """결정 12 — 꼬리 줄 「현 상태 유지」는 번호 원 없이 `opt=N`·`sq=1` 그대로, 숫자 키에서 빠진다(.sq)."""
    iid, ids = _seeded_issue(conn)
    r4 = _row_html(_card(conn, iid), ids[3])
    assert '<span class="num">4</span>' not in r4
    assert ('<input type="hidden" name="sq" value="1"><button type="submit" class="btn ghost sq" name="opt" value="4"'
            in r4)
    assert ">현 상태 유지</button>" in r4
    assert "이 글로 답</button>" in r4 and "<summary>세션이 남긴 원문</summary>" in r4


def test_direct_answer_row_is_expanded_with_reason(conn):
    """결정 4·7·16 — 제안 없는 결정은 「직접 답할 결정」 알약 + 이유 한 줄 + 배경 전문 + 선택지 펼침."""
    import issues
    iid = tracker.create(conn, "제안 없음", size="S")
    t = (f"{tracker.DECISION_PREFIX} 벽지 무늬 — 창이 북쪽이다 — 1) 줄무늬 (권장) 2) 민무늬 (권장) 3) 꽃무늬"
         " · 기본값(답 없으면): 없음 — 기다린다")
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, t), t)
    r = _row_html(_card(conn, iid), tracker.decisions(conn, iid)[0]["id"])
    assert "직접 답할 결정</span>" in r and "priority_high" in r
    assert "세션이 제안을 남기지 않았다" in r and "하나를 골라 답한다" in r
    assert '<span class="lbl2">배경</span> 창이 북쪽이다' in r
    assert "details class=\"more\"" not in r                        # 접지 않는다
    assert r.count('<span class="dtag rec">세션 권장</span>') == 2     # 권장이 둘이면 제안이 아니다(#20056 판단 2)
    assert "제안대로 답</button>" not in r


def test_bundle_row_radios_and_combination_answer(conn):
    """결정 3 — 물음마다 라디오, 제안을 미리 골라 두고, 「이 조합으로 답」은 단건 POST(b0…)."""
    iid, ids = _seeded_issue(conn)
    r1 = _row_html(_card(conn, iid), ids[0])
    assert 'data-picks="0,0,0"' in r1
    assert r1.count('type="radio" name="b0"') == 3 and r1.count('type="radio" name="b2"') == 2
    assert '<input type="radio" name="b1" value="0" checked required' in r1
    assert "이 조합으로 답</button>" in r1
    # 제안대로 답(form.def)은 묶음 제안을 숨은 b0… 로 싣는다 — 서버가 같은 모델로 글 답을 엮는다
    defform = r1[r1.index('<form class="def"'):]
    defform = defform[:defform.index("</form>")]
    assert all(f'<input type="hidden" name="b{i}" value="0">' in defform for i in range(3))
    assert '<span class="dtag prop">제안</span> <span class="qs">A 에이전트+프로필 · 개인 ~/.claude/agents · ux 만</span>' in r1
    assert "제안 메모: 설계 8절" in r1


def test_wait_switch_states(conn):
    """결정 23 — 스위치(role=switch, aria-checked) + 상태 글 꺼짐/켜짐, 같은 POST."""
    iid, _ids = _seeded_issue(conn)
    h = _card(conn, iid)
    assert 'role="switch" aria-checked="false"' in h and '다 답하면 이어 발사<span class="swst">꺼짐</span>' in h
    # 맨 `sw` 는 검색 창 뿌리 `.sw`(세로 flex·테두리)와 겹쳐 아이콘·글·상태가 세로로 쌓였다(#1712)
    assert 'class="btn ghost wait-sw" role="switch"' in h
    tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    h = _card(conn, iid)
    assert 'role="switch" aria-checked="true"' in h and '<span class="swst on">켜짐</span>' in h
    assert "마지막 답이 나가면 세션을 이어 띄운다" in h


def test_single_proposal_button_name(conn):
    """한 건이어도 단추는 몇 건이 나가는지 말한다(#20056 판단 14)."""
    iid = tracker.create(conn, "한 건", size="S")
    import issues
    t = f"{tracker.DECISION_PREFIX} 리포트 파일 위치 — 1) evidence/ 아래 2) docs/ 아래 · 기본값(답 없으면): 1"
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, t), t)
    h = _card(conn, iid)
    assert ">제안대로 1건 보내기</button>" in h and "모두 제안대로" not in h


def test_parked_decision_stays_out_of_bulk(conn):
    """#20056 판단 21·30 — 밀어 둔 결정은 제안이 있어도 일괄에 안 든다. 따로 묶여 하나씩은 답할 수 있고, 일괄 줄이 그대로 둔다고
    말한다. 되올리면 다시 든다. 밀어 둔 것뿐이면 일괄 단추가 없다."""
    iid, ids = _seeded_issue(conn)
    assert tracker.defer_decision(conn, ids[0], True)
    h = _card(conn, iid)
    form = h[h.index('class="bulkf"'):h.index("제안대로 3건 보내기</button>")]
    assert f'data-did="{ids[0]}"' not in form and all(f'data-did="{i}"' in form for i in ids[1:])
    assert "제안이 있는 결정 3</h3>" in h and "은 그대로 둔다" in h[h.index("bulkm"):]
    assert h.index("밀어 둔 결정 1</h3>") < h.index(f'id="d{ids[0]}"') and "제안대로 답" in h[h.index("밀어 둔 결정 1</h3>"):]
    assert tracker.defer_decision(conn, ids[0], False)
    assert "제안대로 4건 보내기</button>" in _card(conn, iid) and "밀어 둔 결정" not in _card(conn, iid)
    for i in ids:
        tracker.defer_decision(conn, i, True)
    assert "bulkf" not in _card(conn, iid) and "밀어 둔 결정 4</h3>" in _card(conn, iid)


def test_no_bulk_when_no_proposal(conn):
    """결정 7 — 제안이 0건이면 일괄 단추가 없다."""
    iid = tracker.create(conn, "제안 없음", size="S")
    import issues
    t = f"{tracker.DECISION_PREFIX} 고를 것 — 1) 가 2) 나 · 기본값: 없음 — 기다린다"
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, t), t)
    h = _card(conn, iid)
    assert "bulkf" not in h and "직접 답할 결정 1" in h


def test_decisions_page_open_view_is_a_list_without_forms(conn):
    """이슈 #2403 판단 1·39 — /decisions 열림 보기는 목록만이다(결정 14·#2389 의 같은 결정 행·일괄 줄은 걷었다). 답 폼·일괄
    줄·채운 단추가 없고, 이슈 줄은 대화 화면 결정 카드로 간다. 답 단추·「제안대로 n건 보내기」는 이슈 상세 결정 카드에 그대로다."""
    import decisions as dmod
    iid, ids = _seeded_issue(conn)
    h = dmod.render_page("tok", {})
    assert "<form" not in h.split('<div class="chips" data-dl-tools data-viewbar data-app-name-room>', 1)[1] and "bulkf" not in h and "btn primary" not in h
    assert f'href="/issues/{iid}/talk#dec"' in h and 'class="row dl-row"' in h
    card = _card(conn, iid)
    assert "제안대로 답</button>" in card and 'class="bulkf"' in card


def test_decision_area_vars_are_scoped():
    """결정 20·계약 — 영역 변수(--fs-*, --ctl)는 `.dz` 안에만, :root 에 안 더한다."""
    import ui
    css = ui.CSS
    root = css[css.index(":root{"):css.index("}", css.index(":root{"))]
    assert "--fs-1" not in root and "--ctl" not in root
    assert ".dz{--ctl:" in css and "--fs-1:calc(15px * var(--uz, 1))" in css


# --- 리뷰 지적 1: 「현 상태 유지」 단추는 모든 화면에서 통과, 맨 번호 답은 400(양 상태 매트릭스) ----------

import re as _re


def _sq_form_fields(html, did):
    """html 에서 결정 `did` 의 「현 상태 유지」 단추 폼 → handle_answer 에 넣을 필드. 화면이 실제로 싣는 값 그대로다."""
    for m in _re.finditer(r'<form[^>]*action="/decisions/(\d+)/answer"[^>]*>(.*?)</form>', html, _re.S):
        if int(m.group(1)) != did or "현 상태 유지" not in m.group(2):
            continue
        body = m.group(2)
        fields = {n: [v] for n, v in _re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)">', body)}
        b = _re.search(r'<button type="submit" class="([^"]*)" name="opt" value="(\d+)"', body)
        assert b and "sq" in b.group(1).split(), f"「현 상태 유지」 단추에 .sq 가 없다: {body[:200]}"
        fields["opt"] = [b.group(2)]
        return fields
    raise AssertionError(f"결정 {did} 의 「현 상태 유지」 단추 폼이 없다")


def _lone_sq(conn):
    """선택지 없이 만든 결정 — 저장 선택지는 「현 상태 유지」 하나. /sessions 단계 패널에도 서도록 세션을 붙인다."""
    import datetime as _dt
    iid = tracker.create(conn, "현 상태 유지 매트릭스", size="S")
    now = _dt.datetime.now().replace(microsecond=0)
    conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin)"
                 " VALUES (?,?,?,?,?,'launch')", (iid, f"i{iid}", "", (now - _dt.timedelta(hours=1)).isoformat(), "abcdef12"))
    conn.commit()
    did = tracker.add_decision(conn, iid, title="자유 답", body="", at=now.isoformat())
    return iid, did


def _surfaces(iid):
    import decisions as dmod
    import flow
    import issues
    import sessionlist as sl
    return {
        "issue-detail": issues.decision_card("tok", iid, "/issues"),
        # 결정 화면 열림 보기는 목록만이라(이슈 #2403 판단 1) 답 폼이 서는 「전체」 보기에서 잰다
        "decisions": dmod.render_page("tok", {"f": ["all"]}),
        "flow-panel": issues.decision_card("tok", iid, "/issues", keep=(("back", flow.BACK),), anchor=False),
        "sessions": sl.render_steps_fragment({"s": ["abcdef12"]}, token="tok"),
    }


@pytest.mark.parametrize("surface", ["issue-detail", "decisions", "flow-panel", "sessions"])
def test_status_quo_button_passes_on_every_surface(conn, monkeypatch, surface):
    import batch
    import decisions as dmod
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    iid, did = _lone_sq(conn)
    fields = _sq_form_fields(_surfaces(iid)[surface], did)
    assert fields.get("sq") == ["1"]
    code, err, _loc = dmod.handle_answer(did, fields)
    assert code == 200, err
    assert tracker.get_decision(conn, did)["answer_opt"] == 1


def test_plain_number_still_refused_and_default_number_passes(conn, monkeypatch):
    """맨 번호(`issue-answer X.N 1`)는 400 그대로. 기본값이 「현 상태 유지」로 박힌 결정(#659 이관)은 그 번호가 곧
    명시된 기본값이라 `--all-default`·「제안대로 답」이 통과해야 한다."""
    import batch
    import decisions as dmod
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    _iid, did = _lone_sq(conn)
    assert dmod.handle_answer(did, {"opt": ["1"]})[0] == 400
    iid2 = tracker.create(conn, "기본값이 현 상태 유지", size="S")
    did2 = tracker.add_decision(conn, iid2, title="q", body="", default_opt=1)
    assert dmod.handle_answer(did2, {"opt": ["1"]})[0] == 200
