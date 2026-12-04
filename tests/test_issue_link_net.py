"""죽은 링크 그물(이슈 #715 작업 11) — 화면이 내는 `/issues/<n>` 은 전부 실존이다.

없는 곳으로 보내는 링크는 없느니만 못하다. 화면마다 「실존 확인을 거쳤나」를
따로 재면 확인 경로가 하나 늘 때마다 그물이 한 칸씩 뒤처지므로, 여기서는
**렌더된 글**만 본다 — 화면을 그려 `href` 를 전부 긁고, 이슈로 가는 것이
fixture 가 만든 번호 안에 드는지 센다.

**면제 행을 두지 않는다.** 어떤 화면도 "이 화면만은 확인 안 해도 된다" 로
빠지지 않는다 — 면제를 파는 순간 그물이 조건부가 되고, 다음 사람은 자기
화면을 그 줄에 적어 넣는다. **fixture 로 파는 면제도 면제다**: 화면은 그리되
그 화면의 한 갈래가 안 그려지게 재료를 비워 두면 덮는 척만 하는 것이라,
브리핑의 메모리 색인처럼 따로 재료가 필요한 갈래는 여기서 직접 심는다
(리뷰 1차에 그 갈래가 비어 있던 것이 실제 결함을 가렸다).

세 층이다.
① 정적 층 — 생산 경로의 `ui.link_refs` 호출이 확인 결과를 같이 넘기는지
   AST 로 센다(`known_ids=None` 도 안 넘긴 것으로 친다). gitlog 쪽 같은 층의
   그물은 `tests/test_link_refs.py` 에 있다 — 두 벌로 두지 않는다.
② 정적 층 ② — `link_refs` 를 **아예 안 지나가는** 갈래, 곧 밖에서 온 글에서
   `#N` 을 긁어 제 손으로 `/issues/` URL 을 만드는 자리를 센다. ① 만으로는
   안 보이던 사각이고, 실측으로 브리핑이 거기 걸렸다.
③ 렌더 층 — 화면 12개를 실제로 그려 링크를 센다. fixture 에는 실존 이슈와
   **만든 적 없는 번호**(`+9999`)를 함께 심어, 확인을 건너뛴 화면이 그 번호를
   링크하면 곧바로 빨개진다.

`?back=`·절대 URL(`{OPS_SVC_BASE}/issues/…`)도 같은 링크로 센다 — 눌러서 죽는
것은 모양과 무관하다.
"""
import ast
import collections
import glob
import html as html_mod
import importlib.util
import os
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# 콘솔을 먼저 싣는다 — 그 `load_all` 이 google 플러그인 디렉터리를 sys.path 에 얹어야 달력 두 화면
# (`calendar_page`, 판 G 가 플러그인으로 옮겼다)을 평면 이름으로 부른다. 그물은 면제 행을 두지 않는다.
import console  # noqa: E402
import batch  # noqa: E402
import briefing  # noqa: E402
import calendar_page  # noqa: E402
import calsync  # noqa: E402
import config  # noqa: E402
import gitlog  # noqa: E402
import issues  # noqa: E402
import merge_queue  # noqa: E402
import notifications  # noqa: E402
import notify  # noqa: E402
import plan  # noqa: E402
import projects  # noqa: E402
import roadmap  # noqa: E402
import tracker  # noqa: E402
from helpers import (calls_in, is_none_literal,  # noqa: E402
                     module_sources)

_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# `<style>`·`<script>` 는 먼저 걷는다 — 리포트 CSS 의 `#666` 같은 색값과
# 달력 JS 의 `'/issues/'+id` 조립이 링크로 잡히면 그물이 거짓말을 시작한다.
_CODE_BLOCK_RE = re.compile(r"<style\b.*?</style>|<script\b.*?</script>",
                            re.S | re.I)
_HREF_RE = re.compile(r"""\bhref\s*=\s*("([^"]*)"|'([^']*)')""", re.S)
# 상대 `/issues/12`·`?back=` 이 붙은 것·절대 `http://호스트/issues/12` 셋 다.
_ISSUE_HREF_RE = re.compile(r"^(?:https?://[^/]+)?/issues/(\d+)(?:[/?#]|$)")

# 생산 경로의 `ui.link_refs` 호출 수(실측). 가드를 실측값에 붙여 둬야
# 파일 하나가 목록에서 조용히 빠지는 날 이 줄이 먼저 걸린다.
_LINK_REFS_CALLS = 14

# 긁는 자리 수(실측 — `briefing._memory_pending_entry` · `verdict.handle_verdict`).
# `assert sites` 만으로는 목록이 둘에서 하나로 줄어도 초록이라, 실측값에 붙인다.
_SCRAPE_SITES = 2

SID = "abcd1234-0000-4000-8000-00000000ffff"
THU = "2026-08-20T08:31:00"          # 목요일 08:31 — 배치 화면의 기준 시각
_GIT_ENV = {**os.environ,
            "GIT_AUTHOR_NAME": "tester", "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "tester", "GIT_COMMITTER_EMAIL": "t@example.com",
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def _hrefs(body):
    """그 글의 href 값 전부 — 엔티티는 되돌린다. 스타일·스크립트를 걷는 것은
    `_render` 몫이다(글자 단언과 같은 글을 봐야 한다)."""
    return [html_mod.unescape(m.group(2) if m.group(2) is not None
                              else m.group(3))
            for m in _HREF_RE.finditer(body)]


def _linked_issue_ids(page):
    """그 화면이 이슈로 보내는 번호 전부(중복 제거)."""
    out = set()
    for href in _hrefs(page):
        m = _ISSUE_HREF_RE.match(href.strip())
        if m:
            out.add(int(m.group(1)))
    return out


def _absorbed(page):
    """접힌 화면(`console.ABSORBED`)으로 가는 링크 — 정확 일치로만 센다.
    `/ai/s/<sid>` 는 살아 있는 경로라 접두로 재면 거짓 빨강이 난다."""
    return [h for h in _hrefs(page)
            if h.partition("?")[0].partition("#")[0] in console.ABSORBED]


# ── fixture 한 벌 ─────────────────────────────────────────────────────


class Seed:
    """화면이 링크할 재료를 전부 심은 한 벌.

    `live`·`mate` 는 실존, `gone` 은 **만든 적 없는 번호**다. 참조가 실리는
    자리(이슈 본문·알림·브리프·마일스톤·머지 요청·배치 상세·일정)마다 둘을
    나란히 넣는다 — 하나만 넣으면 확인을 건너뛴 화면도 초록이다."""

    def __init__(self, conn):
        self.live = tracker.create(conn, "기준 이슈", size="M")
        self.mate = tracker.create(conn, f"후속 #{self.live} 검토", size="M",
                                   due=tracker.today_str(),
                                   promised=tracker.today_str())
        self.gone = max(self.live, self.mate) + 9999
        self.refs = f"#{self.live} 와 #{self.gone}"
        tracker.update(conn, self.live, body=f"본문 {self.refs}")
        notify.emit("decision", f"결정 필요: #{self.live}",
                    body=f"본문 {self.refs}", issue_id=self.live,
                    now="2026-08-21T12:00:00", conn=conn)
        self.pkey = "proj-a"
        pid = tracker.project_create(conn, self.pkey, "프로젝트 가")
        tracker.set_issue_projects(conn, self.mate, [pid])
        tracker.brief_set(conn, pid, f"- {self.refs} 는 닫았다\n",
                          note=f"{self.refs} 반영", author="t")
        tracker.milestone_add(conn, pid, f"1차 {self.refs} 포함",
                              tracker.today_str())
        rid = tracker.merge_req_create(conn, self.live, "i1-x",
                                       f"초록 · {self.refs} 확인")
        tracker.merge_req_mark(conn, rid, "merged",
                               f"cafef00dcafe — {self.refs}")
        jid = tracker.batch_job_create(conn, "j", "cut-gate-effect", "잡")
        sid = tracker.batch_sched_add(conn, jid, "3", "08:30")
        tracker.batch_mark_run(conn, jid, sid, "08:30", True,
                               f"세션 abcd1234 발사 · {self.refs}")
        self.kid = tracker.create(conn, f"후속 {self.refs}", size="M",
                                  parent_id=self.live)
        tracker.attach_session(conn, self.live, SID[:8], {})
        tracker.setting_set(conn, "cal.work_id", "cal-1")
        self.eid = "ev1"
        calsync.upsert(conn, {
            "id": self.eid, "cal_id": "cal-1", "title": f"#{self.live} 회의",
            "start_at": "2026-08-24T09:00:00+09:00",
            "end_at": "2026-08-24T10:00:00+09:00", "allday": 0,
            "location": "", "body": f"안건 {self.refs}", "category": "",
            "issue_id": None, "owned": 1, "etag": ""})
        conn.commit()

    @property
    def known(self):
        return {self.live, self.mate, self.kid}


@pytest.fixture
def seed():
    conn = tracker.connect()
    try:
        yield Seed(conn)
    finally:
        conn.close()


def _git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True,
                          capture_output=True, text=True,
                          env=_GIT_ENV).stdout.strip()


def _git_commit(path, subject):
    (path / "a.txt").write_text(subject + "\n")
    _git(path, "add", "-A")
    _git(path, "commit", "-q", "-m", subject)
    return _git(path, "rev-parse", "HEAD")


# ── 화면 12개 ─────────────────────────────────────────────────────────
#
# 표 하나가 화면마다 셋을 함께 갖는다 — 그리는 법 · 링크로 **떠야 하는** 번호
# · 없는 번호를 글자로 남기나. 목록을 셋으로 나누면 새 화면이 한 목록에만
# 오르고 나머지 그물엔 조용히 빠진다.
#
# `must_link` 가 없으면 그물이 fail-open 이다: 화면이 오류 카드로 떨어지면
# 링크가 0개라 "전부 실존" 은 저절로 참이 된다.
# `keeps_dead_text=False` 는 **면제가 아니다** — 그 화면은 자유 문장의 `#N`
# 을 링크하는 자리가 아니라서(이슈 상세·세션 상세·달력 격자는 DB 행의 번호만
# 건다) 남길 글자가 없다는 사실이다. 실존 확인 단언은 셋 다 그대로 받는다.

Screen = collections.namedtuple("Screen", "render must_link keeps_dead_text")


def _screen_git(seed, tmp_path, monkeypatch):
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    sha = _git_commit(path, f"[#{seed.live},#{seed.gone}] 커밋 제목")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(path))
    return gitlog.render_page("edge", sha,
                              known_of=console._known_issue_ids)[1]


def _screen_briefing(seed, tmp_path, monkeypatch):
    """구운 리포트 — 링크는 굽는 시점에 걸린다(`briefing._link_issue_refs`)."""
    day = briefing.today()
    sep = briefing._SEP
    subject = f"[#{seed.live}] 고침 — 후속 #{seed.gone}"

    def fake_git(repo, *args, **kw):
        if args and args[0] == "rev-parse":
            return 0, ""
        if args and args[0] == "log":
            return 0, f"aaa1{sep}{subject}{sep}{day}T09:00:00\n"
        return 1, ""
    monkeypatch.setattr(briefing, "_git", fake_git)
    monkeypatch.setattr(briefing, "REPOS", (("R", str(tmp_path), "main"),))
    # 휴일 가드와 워크트리 보관함은 **라이브 자원**이다(공용 conftest 가 안
    # 뗀다 — `tests/test_briefing.py` 가 제 몸에서 뗀다). 안 떼면 이 그물이
    # 진짜 subprocess 를 띄우고, 오늘이 공휴일인 날엔 `collect` 가 통째로
    # 접혀 링크가 0개가 된다 — 달력이 그물을 빨갛게 만드는 꼴이다.
    monkeypatch.setattr(briefing, "_run_holiday_guard", lambda: (0, ""))
    monkeypatch.setattr(briefing, "WORKTREE_ARCHIVE_DIR",
                        str(tmp_path / "no-such-worktree-archive"))
    # 메모리 색인 줄도 심는다 — 이 갈래는 `link_refs` 를 안 지나간다(자기
    # 정규식으로 `#N` 을 긁어 제 URL 을 만든다). 공용 conftest 는 색인을 없는
    # 파일로 돌려 두므로, 안 심으면 화면은 그려지되 **그 경로가 안 그려져**
    # 그물이 덮는 척만 한다. 면제를 코드에 안 적고 fixture 로 파는 꼴이다.
    index = tmp_path / "MEMORY.md"
    index.write_text(
        f"- **[⏸ 판 #{seed.live}](project_x.md)** — 잔여 있음\n"
        f"- **[⏸ 없는 판 #{seed.gone}](project_y.md)** — 잔여 있음\n",
        encoding="utf-8")
    monkeypatch.setattr(briefing, "MEMORY_INDEXES", (str(index),))
    facts, _skipped = briefing.collect("close", day)
    note, reason = briefing.load_note(day, "close")
    return briefing.render_report(facts, note, reason).decode("utf-8")


def _screen_session(seed, tmp_path, monkeypatch):
    """세션 상세는 세션 제공자(mangru 플러그인)의 화면이다 — 핵심 테스트는 그 모듈을 머리에서
    import 하지 않는다(플러그인을 끈 실행에서 수집 오류가 난다). 켜져 있으면(테스트 기본 —
    루트 conftest 가 개인 플러그인 경로를 켜고 `_plugin_isolation` 이 그 디렉터리를 sys.path 에
    올린다) 그리고, 모듈 자체가 없을 때만 이 한 칸을 건너뛴다(면제가 아니라 화면이 없는 설치다).

    `importorskip` 을 쓰지 않는다 — 그것은 **어떤** ImportError 에도 건너뛰어, 플러그인 안의
    깨진 import 가 이 칸을 조용히 빼는 면제 행이 된다. 찾을 수 있는데 못 실으면 빨강이어야 한다."""
    if importlib.util.find_spec("ai_sessions") is None:
        pytest.skip("mangru 플러그인이 꺼진 실행 — 세션 상세 화면이 없다")
    import ai_sessions
    monkeypatch.setattr(
        ai_sessions, "fetch_session",
        lambda a, s: {"session": {"last_activity_at": "2000-01-01T00:00:00Z"},
                      "log": {"turns": []}})
    return ai_sessions.render_detail_page("claude-code", SID)[1]


SCREENS = {
    "/notifications": Screen(
        lambda s, t, m: notifications.render_page("tok"), "live", True),
    "/batch": Screen(
        lambda s, t, m: batch.render_page("tok", now=THU), "live", True),
    "/merge": Screen(
        lambda s, t, m: merge_queue.render_page("tok", show_all=True),
        "live", True),
    "/projects/<key>": Screen(
        lambda s, t, m: projects.render_project_detail("tok", s.pkey),
        "live", True),
    "/plan": Screen(lambda s, t, m: plan.render_page("tok"), "live", True),
    "/roadmap": Screen(
        lambda s, t, m: roadmap.render_page(token="tok"), "live", True),
    # 격자는 마감 이슈를 레인으로 건다 — 일정 제목의 `#N` 은 상세에서 링크된다.
    "/calendar": Screen(
        lambda s, t, m: calendar_page.render_page("tok"), "mate", True),
    "/calendar/event": Screen(
        lambda s, t, m: calendar_page.render_event_page(s.eid, "tok"),
        "live", True),
    # 상세가 거는 것은 제 번호가 아니라 계보(후속 이슈)다. 본문의 `#N` 은
    # 편집 textarea 가 글자 그대로 찍는다(`issues.py` 의 「본문(markdown)」칸).
    "/issues/<n>": Screen(
        lambda s, t, m: issues.render_issue_detail(
            "tok", s.live, agents={}, ttyd_base="")[1], "kid", True),
    # 세션 상세는 붙은 이슈의 번호만 건다 — 자유 문장을 실어 나르는 칸이
    # 없어 없는 번호가 글자로 남을 자리도 없다.
    "/ai/s/<sid>": Screen(_screen_session, "live", False),
    "/git/<repo>/<rev>": Screen(_screen_git, "live", True),
    "브리핑 리포트": Screen(_screen_briefing, "live", True),
}


def _render(name, seed, tmp_path, monkeypatch):
    """그 화면의 **본문** — `<style>`·`<script>` 는 걷는다.

    링크를 셀 때와 같은 글을 본다: 안 걷으면 리포트 CSS 의 `#666` 이 「없는
    번호가 글자로 남았다」의 증거로 읽혀 그물이 거짓 초록을 낸다."""
    page = SCREENS[name].render(seed, tmp_path, monkeypatch)
    text = page if isinstance(page, str) else page.decode("utf-8")
    return _CODE_BLOCK_RE.sub("", text)


@pytest.mark.parametrize("name", list(SCREENS))
def test_screen_links_only_existing_issues(name, seed, tmp_path, monkeypatch):
    page = _render(name, seed, tmp_path, monkeypatch)
    ids = _linked_issue_ids(page)
    assert getattr(seed, SCREENS[name].must_link) in ids, (
        f"{name} 이 실존 이슈를 하나도 안 걸었다 — 그물이 빈 화면을 세고 있다")
    assert ids <= seed.known, (
        f"{name} 이 없는 이슈로 보낸다: {sorted(ids - seed.known)}")


@pytest.mark.parametrize("name", list(SCREENS))
def test_screen_has_no_link_into_a_folded_path(name, seed, tmp_path,
                                               monkeypatch):
    """접힌 화면(`console.ABSORBED`)으로 가는 링크는 302 로 증발한다."""
    assert not _absorbed(_render(name, seed, tmp_path, monkeypatch))


@pytest.mark.parametrize("name", [n for n, s in SCREENS.items()
                                  if s.keeps_dead_text])
def test_dead_ref_stays_as_text(name, seed, tmp_path, monkeypatch):
    """없는 번호는 **글자로 남는다** — 통째로 지우면 사람이 근거를 잃는다.

    `_render` 가 이미 스타일·스크립트를 걷었다 — 리포트 CSS 의 `#666` 류가
    증거로 읽히면 이 단언이 거짓 초록이 된다."""
    assert f"#{seed.gone}" in _render(name, seed, tmp_path, monkeypatch)


# ── 정적 층 ───────────────────────────────────────────────────────────


def test_every_link_refs_call_passes_the_check():
    """`ui.link_refs(글)` 한 인자 호출은 **확인 없이 전부 링크**한다 — 생산
    경로엔 안 남긴다. 확인 결과는 둘째 인자나 `known_ids=` 로 온다.

    `link_refs(글, None)`·`known_ids=None` 도 같은 뜻이라 함께 막는다 — 자리만
    채우고 값이 None 이면 확인을 안 한 것이다."""
    bad, calls = [], []
    for path in module_sources():
        calls += calls_in(path, {"link_refs"})
    for f, _n, ln, args, kw in calls:
        got = args[1] if len(args) >= 2 else kw.get("known_ids")
        if got is None or is_none_literal(got):
            bad.append((f, ln))
    assert len(calls) >= _LINK_REFS_CALLS, (
        f"호출이 {len(calls)}개로 줄었다 — 파일이 빠졌는지 봐라")
    assert not bad, f"확인을 안 넘기는 link_refs 호출: {bad}"


# ── 정적 층 ② 본문에서 긁은 번호로 바로 링크하는 꼴 ──────────────────
#
# `link_refs` 를 **아예 안 지나가는** 갈래가 이 그물의 사각이었다. 브리핑이
# 메모리 색인 줄에서 `#(\d+)` 를 긁어 `_issue_url` 로 절대 URL 앵커를 만들고
# 있었고(실측: 없는 번호가 그대로 앵커로 섰다), `link_refs` 호출을 세는 그물은
# 그것을 못 봤다. 그래서 **긁는 자리** 를 직접 센다.
#
# **출처로 가르지 않는다**(최종 리뷰 Important). 한때 "방금 부른 호출의 답에서
# 긁은 번호는 실존이 전제다" 로 한 갈래를 빼 뒀는데, 그 판정이 「대입의 우변이
# Call 이면 갓 만든 값」이라 너무 넓었다 — `text = open(p).read()` 뒤에
# `_RE.findall(text)` 하는 꼴, 곧 **이 그물을 만들게 한 브리핑 자신의 무늬**가
# 그 면제로 되돌아왔다. 출처를 기계가 못 가르면 가르지 않는 것이 맞다:
# `ui.py` 밖에서 `#N` 을 긁어 `/issues/` URL 을 만드는 함수는 **전부** 같은
# 자리에서 실존 확인을 쥔다. 이름 목록도, 출처 분기도 없다.

_SCRAPE_RE = re.compile(r"#\\?\??\(?\\d")
_GUARD_NAMES = {"known", "known_ids", "known_of", "known_refs",
                "issue_meta_map", "link_refs"}


def _names_in(fn):
    return ({n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
            | {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute)}
            | {a.arg for a in fn.args.args})


def _scraper_regex_names(tree):
    r"""모듈 수준에서 `#(\d+)` 꼴을 컴파일해 둔 이름들."""
    out = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Assign)
                and isinstance(node.value, ast.Call)):
            continue
        f = node.value.func
        name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
        if name != "compile":
            continue
        for a in node.value.args:
            if (isinstance(a, ast.Constant) and isinstance(a.value, str)
                    and _SCRAPE_RE.search(a.value)):
                out |= {t.id for t in node.targets if isinstance(t, ast.Name)}
    return out


def _scrape_targets(fn, regex_names):
    r"""그 함수가 `#N` 을 긁는 자리의 **입력 변수 이름**들.

    `_RE.findall(line)` 이면 `line`, `re.match(r"…#(\d+)", text)` 면 `text`."""
    out = set()
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        inline = any(isinstance(a, ast.Constant) and isinstance(a.value, str)
                     and _SCRAPE_RE.search(a.value) for a in node.args)
        by_name = (isinstance(f, ast.Attribute)
                   and getattr(f.value, "id", "") in regex_names)
        if not (inline or by_name):
            continue
        for a in node.args:
            for sub in ast.walk(a):
                if isinstance(sub, ast.Name):
                    out.add(sub.id)
    return out


def _builds_issue_url(fn):
    """그 함수가 `/issues/<n>` URL 을 만드는 자리 [(꼴, 줄)]."""
    hits = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            f = node.func
            name = (f.attr if isinstance(f, ast.Attribute)
                    else getattr(f, "id", ""))
            if name.endswith("issue_url"):
                hits.append(("call", node.lineno))
        texts = []
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            texts.append(node.value)
        elif isinstance(node, ast.JoinedStr):
            texts += [v.value for v in node.values
                      if isinstance(v, ast.Constant)
                      and isinstance(v.value, str)]
        if any("/issues/" in t for t in texts):
            hits.append(("str", node.lineno))
    return hits


def _external_scrape_sites():
    """`#N` 을 긁어 `/issues/` URL 을 만드는 함수 전부(`ui.py` 는 계약상 제외)."""
    out = []
    for path in module_sources():
        base = os.path.basename(path)
        if base == "ui.py":     # 치환기 본체 — 확인은 호출부 몫이다(계약)
            continue
        tree = ast.parse(open(path, encoding="utf-8").read())
        regex_names = _scraper_regex_names(tree)
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            targets = _scrape_targets(fn, regex_names)
            if not targets:
                continue
            urls = _builds_issue_url(fn)
            if not urls:
                continue
            out.append((base, fn.name, fn.lineno,
                        bool(_names_in(fn) & _GUARD_NAMES), urls))
    return out


def test_scraped_numbers_reach_no_unchecked_issue_url():
    """밖에서 온 글에서 긁은 번호로 `/issues/` URL 을 만드는 함수는 같은 자리에서
    실존 확인을 쥐고 있어야 한다.

    `link_refs` 를 지나가지 않는 갈래라 위 그물이 못 보던 사각이다 — 실측으로
    `briefing._memory_pending_entry` 가 여기 걸렸다."""
    sites = _external_scrape_sites()
    assert sites, "긁는 자리를 하나도 못 찾았다 — 그물이 fail-open 이다"
    assert len(sites) >= _SCRAPE_SITES, (
        f"긁는 자리가 {len(sites)}개로 줄었다 — 파일이 목록에서 빠졌는지 봐라")
    bad = [(f, n, ln, urls) for f, n, ln, guarded, urls in sites
           if not guarded]
    assert not bad, f"확인 없이 이슈 URL 을 만드는 자리: {bad}"
