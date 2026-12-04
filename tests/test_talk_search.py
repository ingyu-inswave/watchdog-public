"""대화 갈래(이슈 #619 단계 6) — `/search` 의 `talk` 탭과 `~` 접두.

두 층을 한 목록으로 합치는 것이 이 갈래다. 여기서 재는 것은 **둘이 서로를
대신하지 못한다**는 것과, 합쳐도 같은 세션이 두 줄이 되지 않는다는 것, 그리고
돋보기가 색인을 갱신하지 않는다는 것이다.

1층은 이슈 #1382 부터 본문 색인의 대화 문서다 — 캐시 파일을 쓴 뒤 색인기의 talk 원천을 한 번 돌린다
(`_talkfile` 이 한다). 돋보기는 캐시를 rg 로 훑지 않는다.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import search
import searchq
import codecache
import config
import talk
import textindex
import tracker
from helpers import fake_sessions, no_sessions, sync_index

SID = "11112222-3333-4444-5555-666677778888"
SUB = "agent-aaaabbbbccccdddd"
PARENT = "99990000-1111-2222-3333-444455556666"


@pytest.fixture(autouse=True)
def _cache(tmp_path, monkeypatch):
    """talk 캐시와 세션 제공자를 **둘 다** 임시로 돌린다. 하나만 갈면 나머지
    층이 이 머신의 실 데이터를 읽어 결과가 기계마다 달라진다.

    2층(세션 검색)은 제공자 대역이다 — 핵심 테스트는 ai_sessions 를 import 하지 않는다.
    대역의 `rows` 가 세션 행(`by_id`), `hits` 가 검색 결과(`search`)다. 제공자의 진짜
    FTS5 질의(bm25 가중치·`sessions` 조인)는 `test_ai_sessions.py` 가 실물 표로 잰다."""
    root = tmp_path / "talk"
    (root / "esq").mkdir(parents=True)
    (root / "esq" / PARENT).mkdir()
    monkeypatch.setattr(talk, "TALK_DIR", str(root))
    return root, fake_sessions(monkeypatch)


def _talkfile(root, rel, lines, sync=True):
    """캐시 파일 하나를 쓰고(talk 타이머의 몫) 색인기의 talk 원천을 돌린다(색인기의 몫)."""
    p = os.path.join(str(root), rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        for at, role, text in lines:
            fh.write(f"{at}\t{role}\t{text}\n")
    if sync:
        res = sync_index(["talk"])
        assert res["sources"]["talk"]["error"] is None, res


def _session(fake, sid, **kw):
    """세션 행 하나 — 제공자가 `by_id` 로 하이드레이션해 줄 행이다."""
    cols = dict(session_id=sid, agent_type="claude-code", project="~/git/EdgeSquare",
                custom_title=None, git_repo="EdgeSquare", git_branch="develop",
                is_subagent=0, last_activity_at="2026-09-16T08:00:00Z",
                updated_at="2026-09-16 08:00:00")
    cols.update(kw)
    fake.rows[sid] = cols
    fake.refs.append(sid)
    fake.seen = max(fake.seen, cols["updated_at"])


def _hits(q, tab="talk"):
    return search.find_all(searchq.parse(q), tab)["talk"]


# ── 접두·탭 배선 ────────────────────────────────────────────────────────

def test_tilde_prefix_selects_only_talk():
    assert searchq.parse("~합격선").kinds == "talk"
    out = search.find_all(searchq.parse("~합격선"), "all")
    assert all(not out[s] for s, _l in search.TABS if s not in ("all", "talk"))


def test_named_kinds_are_not_letter_kinds():
    """`talk` 는 색인 종류 글자가 아니다 — 이름 갈래 표에 새면 `~` 가 타입·심볼
    탭을 켠다(글자 단위 교집합이라 조용히 맞는다)."""
    assert "talk" not in search.NAME_KINDS.values()
    assert "console" not in search.NAME_KINDS.values()


# ── 1층: 발화 캐시 ──────────────────────────────────────────────────────

def test_cache_hit_finds_the_session(_cache):
    root, fake = _cache
    _talkfile(root, f"esq/{SID}.txt",
              [("2026-09-16T08:00:00Z", "user", "이번 판 합격선을 먼저 정하자")])
    _session(fake, SID, custom_title="#619 출처 추적")
    hits = _hits("~합격선")
    assert len(hits) == 1
    assert hits[0]["title"] == "#619 출처 추적"
    assert hits[0]["href"] == f"/ai/s/claude-code/{SID}"
    assert "합격선" in hits[0]["lines"][0][1]


def test_snippet_centers_on_the_match(_cache):
    """발화 한 줄은 통째라 수천 자인 것이 흔하다 — 앞에서 자르면 찾은 낱말이
    화면 밖이다. assistant 글로 잰다 — 1,500자 넘는 user 글은 붙여 넣은 글(주입 표식)이라 기본에서 빠진다."""
    root, fake = _cache
    long = "가" * 2000 + " 대화색인시험어 " + "나" * 2000
    _talkfile(root, f"esq/{SID}.txt", [("2026-09-16T08:00:00Z", "assistant", long)])
    _session(fake, SID)
    line = _hits("~대화색인시험어")[0]["lines"][0][1]
    assert "대화색인시험어" in line
    assert len(line) < 400


def test_no_mangru_row_gives_no_link(_cache):
    """캐시가 색인보다 신선한 정상 상태 — 죽은 링크 대신 링크 없음."""
    root, _fake = _cache
    _talkfile(root, f"esq/{SID}.txt", [("2026-09-16T08:00:00Z", "user", "갓뜬발화")])
    hit = _hits("~갓뜬발화")[0]
    assert hit["href"] == ""
    assert 'class="row"' in search._talk_rows([hit])
    assert "<a " not in search._talk_rows([hit])


def test_subagent_row_names_its_parent(_cache):
    """부모 id 는 전사 **경로**에만 있던 정보다 — 캐시가 담아 둔 덕에 나온다."""
    root, fake = _cache
    _talkfile(root, f"esq/{PARENT}/{SUB}.txt",
              [("2026-09-16T08:00:00Z", "sub-user", "부속발화시험")])
    _session(fake, SUB, is_subagent=1, custom_title=None, project="~/git/EdgeSquare")
    hit = _hits("~부속발화시험")[0]
    assert f"{PARENT[:8]} 세션의 서브에이전트" in hit["detail"]


# ── 2층: mangru FTS 와 병합 ─────────────────────────────────────────────

def test_fts_layer_answers_what_talk_cannot(_cache, monkeypatch):
    """도구 입력(Bash 명령) 안의 단서는 **발화가 아니다** — 1층엔 없다.
    이 판의 발단인 「디버그」 범인을 잡은 단서가 정확히 그 꼴이었다."""
    _root, fake = _cache
    _session(fake, SID, custom_title="범인 세션")
    _fts(fake, SID)
    hits = _hits("~디버그2")
    assert [h["title"] for h in hits] == ["범인 세션"]
    assert hits[0]["lines"] == [], "2층만 걸린 행엔 발화 스니펫이 없다"


def test_two_layers_merge_into_one_row(_cache, monkeypatch):
    """같은 세션이 양쪽에 걸려도 한 행이다."""
    root, fake = _cache
    _talkfile(root, f"esq/{SID}.txt", [("2026-09-16T08:00:00Z", "user", "양층시험어")])
    _session(fake, SID, custom_title="합쳐지는 세션")
    _fts(fake, SID)
    hits = _hits("~양층시험어")
    assert len(hits) == 1
    assert hits[0]["lines"], "합쳐도 발화 스니펫은 남는다"


def test_issue_badge_comes_from_bg_id8(_cache):
    """`issue_session.bg_id` 는 id8 이라 앞 8자로 맞춘다."""
    root, fake = _cache
    _talkfile(root, f"esq/{SID}.txt", [("2026-09-16T08:00:00Z", "user", "배지시험어")])
    _session(fake, SID)
    conn = tracker.connect()
    iid = tracker.create(conn, title="배지 이슈", src=("web", "", ""), size="M")
    tracker.add_session(conn, iid, "t", bg_id=SID[:8])
    conn.close()
    assert f"#{iid}" in _hits("~배지시험어")[0]["detail"]


# ── 불변 ────────────────────────────────────────────────────────────────

def test_search_does_not_refresh_the_cache(_cache, monkeypatch):
    """돋보기가 무거운 일을 트리거하지 않는다 — 기존 불변의 대화판."""
    called = []
    monkeypatch.setattr(talk, "refresh", lambda *a, **k: called.append(1))
    _hits("~아무거나")
    search.render_hits("~아무거나", "talk")
    assert called == []


def test_missing_cache_is_empty_not_an_error(_cache, monkeypatch):
    monkeypatch.setattr(talk, "TALK_DIR", "/nonexistent/talk-cache")
    assert _hits("~없는캐시") == []


def test_note_tells_the_two_clocks_apart(_cache):
    """신선도는 **두 줄**이다 — 합치면 '오늘 세션이 발화로만 잡히는' 정상
    현상이 버그로 보인다."""
    root, fake = _cache
    _talkfile(root, f"esq/{SID}.txt", [("2026-09-16T08:00:00Z", "user", "x")])
    _session(fake, SID)
    note = search._talk_note()
    assert note.count('<p class="meta">') == 2
    assert "대화 색인" in note and "세션 1개" in note and "세션 색인" in note


def test_talk_tab_says_nothing_found(_cache):
    """대화 탭에서 결과 0이면 신선도와 함께 '없다'고 말한다 — 빈 화면은
    '없음' 과 '색인이 아직 안 돎' 을 못 가른다."""
    html = search.render_hits("~없는낱말임", "talk")
    assert "대화 색인" in html


def _fts(fake, sid):
    """2층 한 행 — 제공자 검색이 이 세션을 낸다(행은 `rows` 에서 채운다)."""
    fake.hits.append(sid)


# ── 2층: mangru FTS ─────────────────────────────────────────────────────

def test_fts_only_session_is_found(_cache):
    """이 판의 발단인 단서는 **발화가 아니라 도구 입력** 안에 있었다 — 1층만
    있으면 그 물음엔 영영 답이 안 나온다."""
    root, fake = _cache
    _session(fake, SID, custom_title="디버그 범인")
    _fts(fake, SID)          # 단서는 도구 입력 안에 있다(제공자 쪽 FTS 가 찾는다)
    hits = _hits("~디버그2")
    assert [h["title"] for h in hits] == ["디버그 범인"]
    assert hits[0]["lines"] == []          # 발화는 없다 — 2층만 걸렸다


def test_fts_does_not_crowd_out_the_cache(_cache):
    """**두 층은 상한을 나눠 쓴다.** 예전엔 FTS 에 2배 가중치를 줘 흔한 낱말이면
    50칸을 FTS 가 통째로 먹고 캐시 전용 세션이 0행이었다(독립 리뷰 C1 실측)."""
    root, fake = _cache
    for i in range(40):
        sid = f"aaaa{i:04d}-0000-0000-0000-000000000000"
        _session(fake, sid, custom_title=f"fts {i}")
        _fts(fake, sid)
    for i in range(40):
        sid = f"bbbb{i:04d}-0000-0000-0000-000000000000"
        _talkfile(root, f"esq/{sid}.txt",
                  [("2026-09-16T08:00:00Z", "user", f"흔한낱말 {i} 이라고 말했다")], sync=False)
    sync_index(["talk"])
    hits = _hits("~흔한낱말")
    cache_only = [h for h in hits if h["lines"]]
    assert len(hits) == search.TAB_CAP
    assert len(cache_only) >= search.TAB_CAP // 2, len(cache_only)


def test_unindexed_cache_session_is_not_sorted_last(_cache):
    """mangru 에 아직 없는 세션은 `last_activity_at` 이 빈 문자열이라 동점
    정렬에서 맨 뒤로 갔다 — **가장 새 세션이 오히려 밀리는** 뒤집힘이다.
    캐시 파일 mtime 을 대신 세운다."""
    root, fake = _cache
    old = "cccc0000-0000-0000-0000-000000000000"
    _session(fake, old, custom_title="옛 세션", last_activity_at="2020-01-01T00:00:00Z")
    _talkfile(root, f"esq/{old}.txt",
              [("2020-01-01T00:00:00Z", "user", "같은낱말 하나")])
    new = "dddd0000-0000-0000-0000-000000000000"      # mangru 에 없다
    _talkfile(root, f"esq/{new}.txt",
              [("2026-09-16T08:00:00Z", "user", "같은낱말 둘")])
    hits = _hits("~같은낱말")
    assert [h["title"] for h in hits][0] == new[:8]


def test_truncation_is_told_on_screen(_cache, monkeypatch):
    """상한에 걸려 **다 못 본** 것은 '없음' 이 아니다 — 화면이 그 사실을 말해야 한다. 1층의 잘림은
    본문 색인이 세운다(`cut` — 최근 바뀐 순 상한 `BODY_K` 에 닿음)."""
    root, fake = _cache
    for i in range(6):
        sid = f"eeee{i:04d}-0000-0000-0000-000000000000"
        _talkfile(root, f"esq/{sid}.txt",
                  [("2026-09-16T08:00:00Z", "user", f"잘림낱말 {i}")], sync=False)
    sync_index(["talk"])
    monkeypatch.setattr(textindex, "BODY_K", 2)
    out = search.find_all(searchq.parse("~잘림낱말"), "talk")
    assert out["notice"]["talk"] == search.TALK_CUT_NOTICE
    html = search.render_hits("~잘림낱말", "talk")
    assert search.TALK_CUT_NOTICE in html and '<div class="rows">' in html


# ── 1층 = 본문 색인(이슈 #1382 T5) ─────────────────────────────────────────

def test_talk_tab_reads_the_index_not_rg(_cache, monkeypatch):
    """돋보기는 대화 캐시를 rg 로 훑지 않는다 — 1층은 색인의 대화 문서다(설계 9.1 「매 질의 rg 인 `_talk_cache`」)."""
    root, fake = _cache
    _talkfile(root, f"esq/{SID}.txt", [("2026-09-16T08:00:00Z", "user", "색인층시험어 말")])
    _session(fake, SID, custom_title="색인 세션")
    grepped, asked = [], []
    monkeypatch.setattr(codecache, "grep_dir", lambda root, *a, **kw: grepped.append(root))
    assert not hasattr(codecache, "grep_spots") and not hasattr(codecache, "grep_files")
    real = textindex.search
    monkeypatch.setattr(textindex, "search",
                        lambda q, *, kinds, **kw: asked.append(tuple(kinds)) or real(q, kinds=kinds, **kw))
    hits = _hits("~색인층시험어")
    assert [h["title"] for h in hits] == ["색인 세션"] and "색인층시험어" in hits[0]["lines"][0][1]
    assert grepped == [], grepped
    assert asked == [(textindex.KIND_TALK,)]                  # 대비 — 1층은 색인에서 왔다


def test_shared_paragraph_shows_n_sessions_once(_cache):
    """X2 의 옛 조각 몫 — 같은 글이 여러 세션에 나오면 가장 최근 세션 행에 한 번만 싣고 「같은 글 N개
    세션」 을 단다. 다른 세션 행에는 다시 싣지 않는다(계획 결정 6). 붙여 넣은 같은 문단이 세션마다 한
    줄씩 목록을 덮던 일이 이것으로 끝난다."""
    root, fake = _cache
    old = "aaaa0000-0000-0000-0000-000000000000"
    new = "bbbb0000-0000-0000-0000-000000000000"
    text = "공유문단시험어 가 든 같은 글"
    _talkfile(root, f"esq/{old}.txt", [("2026-09-01T08:00:00Z", "assistant", text)], sync=False)
    _talkfile(root, f"esq/{new}.txt", [("2026-09-16T08:00:00Z", "assistant", text)])
    _session(fake, old, custom_title="옛 세션", last_activity_at="2026-09-01T08:00:00Z")
    _session(fake, new, custom_title="새 세션")
    hits = _hits("~공유문단시험어")
    assert [h["title"] for h in hits] == ["새 세션"]
    assert "같은 글 2개 세션" in hits[0]["detail"]
    assert "같은 글 2개 세션" in search.render_hits("~공유문단시험어", "talk")


def test_talk_tab_says_the_index_is_building(_cache, monkeypatch):
    """색인 파일은 있는데 talk 원천의 첫 동기화가 아직이면 0행과 「짓는 중」 이다(계획 결정 3) — 옛 rg 로
    되돌아가 찾지 않는다. 2층(mangru)은 산다."""
    root, fake = _cache
    _talkfile(root, f"esq/{SID}.txt", [("2026-09-16T08:00:00Z", "user", "짓는중시험어")], sync=False)
    sync_index(["tracker"])                                   # 파일만 서고 talk 원천은 아직이다
    _session(fake, PARENT, custom_title="2층 세션")
    _fts(fake, PARENT)
    out = search.find_all(searchq.parse("~짓는중시험어"), "talk")
    assert [h["title"] for h in out["talk"]] == ["2층 세션"] and out["talk"][0]["lines"] == []
    assert out["notice"]["talk"] == search.INDEX_BUILDING_NOTICE
    assert "대화 색인을 짓는 중" in search._talk_note()


def test_team_console_does_not_search_talk(_cache, monkeypatch):
    """팀 콘솔은 대화를 찾지 않는다(설계 4.7) — 색인에 대화 문서가 있어도, 세션 제공자가 있어도."""
    root, fake = _cache
    _talkfile(root, f"esq/{SID}.txt", [("2026-09-16T08:00:00Z", "user", "팀범위시험어")])
    _session(fake, SID)
    _fts(fake, SID)
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    out = search.find_all(searchq.parse("~팀범위시험어"), "talk")
    assert out["talk"] == [] and out["notice"]["talk"] == search.TEAM_TALK_NOTICE
    assert not any(c[0] == "search" for c in fake.calls), fake.calls
    html = search.render_hits("~팀범위시험어", "talk")
    assert search.TEAM_TALK_NOTICE in html and "대화 색인" not in html


# ── 제공자 없음 ─────────────────────────────────────────────────────────

def test_talk_search_without_provider_uses_cache_layer_only(_cache, monkeypatch):
    """세션 제공자가 없으면(mangru 를 끈 설치) 1층(talk 캐시)만 돈다 — 행은 링크 없이
    id 앞 8자를 제목으로 내고, 신선도 줄은 세션 색인이 없다고 말한다."""
    root, _fake = _cache
    no_sessions(monkeypatch)
    _talkfile(root, f"esq/{SID}.txt",
              [("2026-09-16T08:00:00Z", "user", "제공자없는발화")])
    hits = _hits("~제공자없는발화")
    assert [(h["title"], h["href"]) for h in hits] == [(SID[:8], "")]
    assert "제공자없는발화" in hits[0]["lines"][0][1]
    assert "<a " not in search._talk_rows(hits)
    assert "세션 색인 없음" in search._talk_note()
