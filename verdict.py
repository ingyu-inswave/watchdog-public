"""회차 카드 — 이슈 상세가 "이 회차가 무엇을 했나"를 그리는 곳.

**판정 화면 `/verdict` 는 접혔다**(이슈 #354 로 세웠다가 되접음). 세워 두고
잰 결과가 회차 204건에 판정 클릭 **1건**이었고, `verdict` 값을 읽는 소비처가
이 파일 자신뿐이라 **안 눌러도 막히는 것이 없었다** — 아무것도 게이트하지
않는 버튼은 습관이 안 붙는다. relay 절(`/relay` 흡수)도 트랙이 멎어 늘 빈
문자열이었다. `/work` 를 접을 때와 같은 처분이다: 라우트만 끊고 파일은 남긴다.

**남은 것이 이 파일의 본체다** — 회차마다 〔범위 diff · 나란히 놓기 · 증적 · 판정〕을
고르는 부품(`round_parts`, `session_bits`)이다. 이슈 상세는 #1081 부터 이 부품을 시간순
타임라인(`timeline.py`)의 회차 시작 상자에 담는다. 회차를 카드로 묶던 `render_session_cards`
는 **호출부가 없다** — 회차 번호·버킷·접기 규칙을 재는 그물이 그 함수를 직접 부르고, 부품을
타임라인과 같이 쓰므로 남겼다.

범위 diff 는 새 렌더가 아니라 `/git/<repo>/<a>^..<b>` 링크다 — `gitlog.REV_RE`
가 `^`·`~`·`..` 를 이미 받는다(실증 2026-09-05).

**기계 판정은 하지 않는다**(spec §4.2 — v1 YAGNI): 리포트가 말한 파일과 회차가
실제로 만진 파일을 나란히 세울 뿐, 어느 쪽이 맞았는지는 사람이 가른다.

`render_page`·`handle_verdict`·`render_relay_fragment` 는 **호출부가 없다**
(`work.py` 의 선례로 남겼다 — 그 파일은 판 D 가 지웠다). 다만 **`work.py` 와 달리
라우트만 다시 이어서는 안 돌아온다** — 되살리는 비용을 정직하게 적어 둔다(리뷰 I2):

1. `_verdict_form` 이 `_verdict_mark` 로 교체됐다 — 되이으면 **버튼 없는**
   대기함이 뜬다. 폼 마크업은 이 커밋의 diff 에서 꺼내 와야 한다.
2. relay 조각의 **재료가 사라졌다** — `console.relay_wait_rows` ·
   `RELAY_WAIT_FRAG` · `RELAY_WAIT_TTL` 과 `/fragment/verdict-relay` 라우트가
   함께 삭제됐다. `render_page` 는 여전히 `ui.frag(RELAY_FRAG)` 자리표시를
   그리므로 재배선 없이 되살리면 그 카드가 404 조각을 물고 "불러오는 중…"
   에서 멈춘다.
3. **이 파일은 죽은 코드에서도 접힌 경로를 겨누지 않는다** — 일곱 자리를
   `/issues` 로 돌렸고(`active=` **다섯** · 조각의 `ui.collected` 링크 ·
   `handle_verdict` 의 귀환 302) 여덟째인 `_cut_notice` 의 「더 보기」
   링크(`/verdict?n=`)는 갈 곳이 없어 **걷었다**. 되살릴 때는 그 일곱을 도로
   `/verdict` 로 되돌리고 「더 보기」를 다시 붙이고 `ui.GROUP`·SUBNAV
   등재부터 해야 한다 — 등재 없이 `active` 만 되돌리면 `ai_sessions.py`
   머리말이 길게 적어 둔 "아무 탭도 안 켜지는 화면" 사고를 그대로 재현한다.
   그물은 `test_no_render_points_at_a_folded_path` 다. 이 목록이 두 번 늘었다
   — 첫 판은 조각의 링크를 그물이 잡았고, 재리뷰는 「더 보기」를 잡았다
   (**그물이 그 가지를 도는 입력을 안 받고 있었다** — 규칙이 아니라 픽스처가
   구멍이었다).

되살릴 생각이 없어지면 이 셋 대신 `render_page`·`render_relay_fragment`·
`RELAY_FRAG`·`parse_n`·`_cut_notice` 를 지우고 `handle_verdict` +
`_already_judged`(재판정 거절 로직이 실제 자산이다)만 남겨라.
"""
import collections
import html
import re
import threading
import urllib.parse

import commits
import gitlog
import issue_file_view
import issue_report
import issue_report_view
import tracker
import ui

# 리포트 본문에서 파일처럼 생긴 문자열을 뽑는 정규식(Step 6). 점 연속 확장자
# 하나(1~6자)까지만 받는다 — 정확할 필요가 없다(claimed_paths 참고).
_PATH_RE = re.compile(r"[A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,6}")
# 리포트의 **글자**만 훑는다(#760 G2-5) — 원문 HTML 을 통째로 훑으면 `<style>`
# 의 CSS 값·선택자(`14px/1.5`·`td.num`·`code.cmd`)가 40개 중 30개를 채웠다.
_BLOCK_RE = re.compile(r"<(style|script)\b[^>]*>.*?</\1\s*>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]*>")
# 슬래시 없는 이름은 이 확장자일 때만 파일로 친다 — `f.sum`·`1.45`·IP 같은
# 점 박힌 낱말을 거르는 체다. 슬래시가 있으면 경로로 보되, 확장자가 숫자뿐
# (`14px/1.5`)이면 값이지 파일이 아니다.
_SRC_EXTS = frozenset((
    "py", "js", "mjs", "cjs", "ts", "tsx", "jsx", "java", "kt", "gradle",
    "xml", "html", "htm", "jsp", "md", "json", "yml", "yaml", "toml", "ini",
    "cfg", "conf", "properties", "sql", "sh", "txt", "csv", "service",
    "timer", "cs"))
# 「리포트가 말한 파일」을 펴 두는 수 — 나머지는 「N개 더」 접이(#760 G2-5).
CLAIMED_SHOW = 6


def _repo_key(rows):
    """행들이 **한** 저장소이고 그 슬러그를 알면 저장소 키, 아니면 ''.

    - 저장소가 섞였으면 '' — 한 범위로 묶으면 링크가 엉뚱한 저장소를 가리킨다
    - 모르는 슬러그면 '' — `GH_TO_KEY` 의 관례 그대로
    """
    slugs = {r.get("gh_repo") or "" for r in rows}
    if len(slugs) != 1:
        return ""
    return gitlog.GH_TO_KEY.get(slugs.pop()) or ""


def _verified_base(key, rows):
    """`rows` 를 **한 범위 diff 로 묶어도 될 때만** 그 기준(base) — 아니면 None.

    **`first^..last` 는 회차 커밋이 git 이력에서 연속이라고 전제한다**
    (코드리뷰 라운드 2, Critical-4). 그 뜻은 "last 에서 닿는 것 빼기 first^
    에서 닿는 것" 이라, 사이에 머지가 하나라도 있으면 그 머지가 끌어온
    가지가 통째로 딸려 들어온다 — 그리고 **main 선병합은 이 저장소의 관례**
    다. 라이브 사본 실측: 2건 이상인 회차 37개 중 **33개가 어긋났고**, 최악은
    카드가 2건이라 말하는 회차의 링크가 **1143커밋·1657파일** 이었다. 배포
    시 `/verdict` 첫 화면의 범위 링크 25개 중 23개가 카드와 불일치한다.

    이건 화면의 목적을 뒤집는다 — spec §4.2 의 나란히 놓기는 리포트 신뢰가
    고르지 않아서 세운 자리인데, 한쪽에 1657파일이 서면 사람은 리포트가
    축소보고했다고 읽는다. 아무것도 안 보여 주는 것보다 나쁘다.

    그래서 **링크를 내기 전에 실제 범위를 세어 본다**: `git rev-list` 가 낸
    sha 집합이 기록된 sha 집합과 **정확히 같을 때만** 기준을 돌려준다.
    아니면 None → 호출부가 링크를 지우고, 회차 카드는 종전 경로(커밋 한
    건씩 그리기)로 떨어진다 — 그 개별 링크들은 각자 옳다.

    **fail-closed 다** — git 을 못 물었으면(GitError) 짐작하지 않는다.
    옛 `_range_base` 는 "틀려도 렌더러가 404 를 내니 짐작이 낫다"고 했지만,
    지금 막는 건 404 가 아니라 **200 으로 열리는 거짓말**이다.

    한 건짜리 회차는 재지 않는다 — `first^..first` 는 그 커밋 자신의 diff 라
    연속성 전제가 애초에 없다(git 호출 한 번을 아낀다).

    **줄인 sha 는 그대로 안 맞는다**(집합 비교라 접두는 다른 글자다). 라이브
    실측에서 40자 아닌 sha 를 가진 회차는 **0개**라 지금 잃는 링크가 없고,
    설령 생기더라도 그 방향이 안전하다 — 못 미더운 범위는 안 보여 준다.
    """
    try:
        spec = gitlog.repo_spec(key)
    except gitlog.NotFound:
        return None
    return _once(("base", spec["path"], *((r.get("sha") or "").lower() for r in rows)), lambda: _range_base(spec, rows)) or None


_GIT_MEMO = collections.OrderedDict()       # 커밋 번호로만 정해지는 git 답(이슈 #20853) — 한 회차를 그릴 때 링크와 파일 목록이 같은 것을 물었다
_GIT_MEMO_MAX = 2048
_GIT_LOCK = threading.Lock()
_FULL_SHA = re.compile(r"[0-9a-f]{40}")


def _once(key, ask):
    """`ask()` 의 답을 기억한다. 열쇠의 커밋 번호가 모두 전체 sha 이고 답을 얻었을 때만이다 — 줄인 번호는 뜻이 바뀔 수 있고, 못 얻은 답과
    「부모가 없다」(빈 트리)는 커밋을 받아 오면 달라진다."""
    if not all(_FULL_SHA.fullmatch(x) for x in key[2:]):
        return ask()
    with _GIT_LOCK:
        if key in _GIT_MEMO:
            _GIT_MEMO.move_to_end(key)
            return _GIT_MEMO[key]
    got = ask()
    if got is not None and got != gitlog.EMPTY_TREE:
        with _GIT_LOCK:
            _GIT_MEMO[key] = got
            while len(_GIT_MEMO) > _GIT_MEMO_MAX:
                _GIT_MEMO.popitem(last=False)
    return got


def _range_base(spec, rows):
    """`_verified_base` 의 git 물음 — 기준, 연속이 아니면 빈 글, 못 물었으면 None."""
    first, last = rows[0]["sha"], rows[-1]["sha"]
    # 저장소 뿌리(부모 없음)면 `first^` 가 해석 안 된다 — git 의 빈 트리를
    # 기준으로 쓴다(`committed_paths` 가 먼저 겪은 문제, 코드리뷰 Important-1).
    try:
        gitlog.resolve(spec["path"], f"{first}^")
        base = f"{first}^"
    except gitlog.NotFound:
        base = gitlog.EMPTY_TREE
    except gitlog.GitError:
        return None
    if len(rows) == 1:
        return base
    try:
        # 빈 트리는 커밋이 아니라 `A..B` 표기에 못 쓴다 — 뿌리부터면 last 에서
        # 닿는 전부가 곧 그 범위다.
        got = set(gitlog.rev_list(
            spec["path"], last if base == gitlog.EMPTY_TREE else f"{base}..{last}"))
    except (gitlog.NotFound, gitlog.GitError):
        return None
    want = {(r.get("sha") or "").lower() for r in rows}
    return base if got == want else ""


def range_url(rows):
    """회차 커밋들을 한 범위 diff 주소로. 못 만들면 '' (fail-closed).

    - 저장소가 섞였거나 모르는 슬러그면 '' (`_repo_key`)
    - 한 건이면 범위가 아니라 그 커밋 뷰
    - **회차 커밋이 git 이력에서 연속이 아니면 ''** — 사유는 `_verified_base`
    """
    rows = [r for r in rows if r.get("sha")]
    if not rows:
        return ""
    key = _repo_key(rows)
    if not key:
        return ""
    if len(rows) == 1:
        return f"/git/{key}/{rows[0]['sha']}"
    base = _verified_base(key, rows)
    if base is None:
        return ""
    return f"/git/{key}/{base}..{rows[-1]['sha']}"


def claimed_paths(report_html, limit=40):
    """리포트 본문에서 파일처럼 생긴 문자열을 뽑는다.

    정확할 필요가 없다 — 옆에 세울 커밋 파일 목록이 정본이고, 이건 "리포트가
    무엇을 말했나"의 근사다. 놓치면 사람이 리포트를 읽으면 되고, 더 뽑으면
    커밋 쪽에 없는 것으로 드러난다. 어느 쪽도 거짓 판정을 만들지 않는다.

    다만 **잡음은 비교를 죽인다**(#760 G2-5) — `<style>`·`<script>` 블록과
    태그(속성 안의 data: URI·링크 주소 포함)를 걷은 글자에서만 뽑고, 경로이거나
    소스 확장자인 것만 남긴다(`_SRC_EXTS`)."""
    text = _TAG_RE.sub(" ", _BLOCK_RE.sub(" ", report_html or ""))
    seen, out = set(), []
    # 글자 참조는 줄마다 푼다(이슈 #20853) — 리포트는 diff 를 통째로 실어 참조가 수만 개인데 앞의 몇 줄에서 `limit` 이 찬다. 경로도 참조도 줄을 안 넘는다
    for m in (m for line in text.split("\n") for m in _PATH_RE.finditer(html.unescape(line))):
        v = m.group(0).strip("./")
        if v.lower().endswith((".png", ".jpg", ".gif", ".svg", ".css")):
            continue                      # 리포트 자신의 자원
        ext = v.rsplit(".", 1)[-1].lower()
        if ext not in _SRC_EXTS and not ("/" in v and re.search("[a-z]", ext)):
            continue                      # CSS 값·선택자·숫자·IP
        if v not in seen:
            seen.add(v)
            out.append(v)
        if len(out) >= limit:
            break
    return out


def committed_paths(rows):
    """회차 커밋들이 실제로 만진 파일 — `claimed_paths` 옆에 세울 정본.

    `range_url` 과 **정확히 같은 관문**을 지난다(`_verified_base`) — 저장소가
    하나로 묶이고, 슬러그를 알고, 회차 커밋이 git 이력에서 연속일 때만.
    관문을 공유하는 게 계약이다: 링크만 막고 여기를 열어 두면 나란히 놓기가
    계속 거짓말한다(카드는 2건인데 "이 회차가 만진 파일" 이 1657개).
    새로 git 을 부르되 이미 있는 `gitlog.name_status` 를 그대로 쓴다(중복
    파서 없음). 못 구하면 빈 목록(fail-closed, v1 YAGNI) — 목록이 비어도
    판정을 대신 내리지 않는다, 사람이 커밋 카드를 읽으면 된다.

    두 인자 range(`git diff A B`)는 `A..B` 와 같다 — 한 건이면 그 커밋
    자신과 부모의 비교가 된다(`_render_commit` 과 같은 관용구)."""
    rows = [r for r in rows if r.get("sha")]
    if not rows:
        return []
    key = _repo_key(rows)
    if not key:
        return []
    base = _verified_base(key, rows)
    if base is None:
        return []
    try:
        path, last = gitlog.repo_spec(key)["path"], rows[-1]["sha"]
        # 기준이 첫 커밋의 부모면 두 번호로 정해진다. 빈 트리면 기억하지 않는다
        ask = lambda: tuple(sorted(gitlog.name_status(path, [base, last])))      # noqa: E731
        return list(ask() if base == gitlog.EMPTY_TREE else
                    _once(("files", path, rows[0]["sha"].lower(), last.lower()), ask))
    except (gitlog.NotFound, gitlog.GitError):
        return []


def _report_texts(conn, iid, rows):
    """리포트 메타 행들의 본문 텍스트를 이어 붙인다 — 읽기 실패는 건너뛴다
    (리포트 한 건이 지워졌거나 깨졌다고 나머지 비교가 죽으면 안 된다)."""
    out = []
    for r in rows:
        try:
            data = issue_report.read(conn, iid, r["id"])
        except OSError:
            data = None
        if data:
            out.append(data.decode("utf-8", "replace"))
    return "\n".join(out)


def _compare_html(claimed, committed):
    """나란히 놓기(spec §4.2) — 리포트가 말한 파일 ↔ 회차가 실제로 만진
    파일. 기계 판정 없음: 두 줄만 세우고 사람이 1초에 가른다. 어느 쪽도
    강조하지 않는다 — 강조하는 순간 그게 이미 기계 판정이다."""
    if not claimed and not committed:
        return ""
    c1 = (", ".join(claimed[:CLAIMED_SHOW]) if claimed
          else "(리포트에서 파일명을 못 찾았다)")
    # 만진 파일도 같은 수만 펴고 나머지를 접는다(이슈 #802) — 경로 문단이 폰에서
    # 화면 반을 먹었다.
    c2 = (", ".join(committed[:CLAIMED_SHOW]) if committed
          else "(만진 파일을 확인 못 했다)")

    def _fold(more):
        return (f'<details class="fold-inline"><summary>{len(more)}개 더</summary>'
                f'<p class="meta">{ui.esc(", ".join(more))}</p></details>'
                if more else "")
    return (f'<p class="meta">{ui.icon("description")} 리포트가 말한 파일: '
            f'{ui.esc(c1)}</p>' + _fold(claimed[CLAIMED_SHOW:])
            + f'<p class="meta">{ui.icon("difference")} 이 회차가 만진 파일: '
            f'{ui.esc(c2)}</p>' + _fold(committed[CLAIMED_SHOW:]))


def _evidence_html(iid, rows):
    """회차 증적 목록(#760 G2-6) — **행이 있을 때만**, 올리기 폼 없이.

    예전엔 `issue_file_view.render_card` 를 그대로 불러, 증적이 없는 회차마다 빈
    「첨부 파일 · 파일 올리기」 접이가 섰다(#717 은 회차 9개 전부, 폰 약
    800px). 그 폼이 올리는 곳은 **이슈**라 이슈 첨부 카드와 같은 입구다 —
    올리기·지우기는 그 카드 한 곳에 두고 여기는 목록만 낸다. 행 모양은
    `issue_file_view.row_main` 한 벌이고 지우기 폼·설명 고치기만 없다(이슈 #1288)."""
    if not rows:
        return ""
    items = "".join(
        '<div class="row">'
        + issue_file_view.row_main(r, f'/issues/{int(iid)}/file/{r["id"]}',
                              evidence=True)
        + '</div>' for r in rows)
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("attach_file")} 증적</span>'
            f'{ui.pill("idle", str(len(rows)))}</div>'
            f'<div class="rows">{items}</div></div>')


def _bucket(sess, rows):
    """`rows`(created 컬럼 보유)를 회차 창에 나눈다 — `tracker.commits_in_session`
    과 같은 경계 규칙(이 회차 created ~ 다음 회차 created, 최신 회차는
    무한대). 회차보다 먼저 생긴 행은 어느 회차에도 안 든다 — 같은 근거:
    손대지 않은 남의 기록을 세션 성과로 보이면 판정이 거짓이 된다.

    `sess` 는 `tracker.sessions_for` 순서(새것부터) — 여기서 오래된 순으로
    다시 정렬해 쓴다. 반환: {session_id: [rows...]}."""
    asc = sorted(sess, key=lambda s: s["created"])
    out = {s["id"]: [] for s in asc}
    for r in rows:
        created = r.get("created") or ""
        target = None
        for s in asc:
            if created >= s["created"]:
                target = s["id"]
            else:
                break
        if target is not None:
            out[target].append(r)
    return out


_VERDICT_LABEL = {"ok": "됐다", "again": "다시"}


def _verdict_mark(s):
    """이미 남은 판정 기록 한 줄 — 없으면 빈 문자열.

    **버튼은 더 이상 그리지 않는다.** 판정 화면(`/verdict`)과 그 POST 라우트
    (`/verdict/<sid>`)를 접으면서(console.ABSORBED) 버튼만 남기면 누르는 즉시
    302 로 이슈 목록에 떨어진다 — 눌리는데 아무 일도 안 일어나는 버튼이
    화면에서 가장 나쁜 종류다.

    **이미 찍힌 판정은 지우지 않는다** — 그때 사람이 그렇게 판단했다는 기록
    이지 지금 상태가 아니다(게이트 로그의 `gate_verdict` 가 수리 뒤에도 빨간
    그대로인 것과 같은 계약). 되살릴 때 `token` 을 다시 받아 폼으로 돌리면
    된다 — 그래서 이 함수만 갈아 끼우고 `handle_verdict` 는 남겨 뒀다."""
    if not s.get("verdict"):
        return ""
    label = _VERDICT_LABEL.get(s["verdict"], s["verdict"])
    note = f' — {ui.esc(s["verdict_note"])}' if s.get("verdict_note") else ""
    return (f'<p class="meta">{ui.icon("check_circle")} 판정: '
            f'{ui.esc(label)}{note} ({ui.ts(s["verdict_at"])})</p>')


def _orphan_html(token, iid, orphan_reports, orphan_commits, *, lock=None):
    """회차보다 먼저 기록된 리포트·커밋 — 어느 회차의 성과도 아니라 회차
    카드 안에는 못 넣지만, 그렇다고 화면에서 지우면 안 된다(사람이 손으로
    처리한 흔적이 통째로 사라진다)."""
    if not orphan_reports and not orphan_commits:
        return ""
    return ('<div class="card"><h3>회차 이전 기록</h3>'
            '<p class="meta">이 이슈에 세션이 뜨기 전에 남은 기록이다 — '
            '어느 회차의 성과도 아니다.</p>'
            + issue_report_view.render_card(token, iid, orphan_reports, lock=lock)
            + commits.render_card(orphan_commits) + '</div>')


# 회차 머리의 출처 표기 — 발사분은 빈 문자열이다(기본값에 배지를 달면 그 배지가
# 신호가 아니라 배경이 된다, 작업 목록의 done 세션과 같은 판단).
# **`tracker.ORIGINS` 와 짝이다**: 거기 값이 늘었는데 여기가 안 늘면 새 출처가
# `.get(origin, "")` 에 걸려 발사분과 똑같이 그려진다 — 예외도 로그도 안 난다.
# 그 조용한 어긋남은 `test_every_origin_has_a_round_card_label` 이 막는다.
_ORIGIN_LABEL = {"launch": "", "attach": "붙임", "commit": "커밋",
                 "inherit": "승계", "repair": "수리", "promote": "올림"}


def _session_line(s):
    """회차 머리의 세션 줄 — 대화 링크 · 출처 · bg id(이슈 #378).

    대화 링크가 여기 있어야 하는 이유: 사람이 결과 리포트를 보다가 "그 세션에서
    무슨 대화를 했지" 를 묻는 자리가 이 카드다. 종전엔 링크가 페이지 맨 아래
    세션 카드(`issues._session_row`)에만 있어 여기서는 갈 곳이 없었다.

    링크는 그 이슈 대화 면의 그 회차 자리다(이슈 #2245) — bg 도 sid 도 없으면 갈 자리가 없어 내지 않는다.
    `issues._session_row` 가 같은 판단을 한다."""
    bits = session_bits(s)
    return f'<p class="meta">{" · ".join(bits)}</p>' if bits else ""


def session_bits(s):
    """`_session_line` 의 조각들(html 목록) — 이슈 상세 타임라인(`timeline.py`, 이슈 #1081)이 회차 시작
    상자 머리에 한 줄로 잇는다. 고르는 규칙은 한 벌이다(두 화면의 대화 링크가 갈리지 않게)."""
    bits = []
    # 대화는 그 이슈 대화 면의 그 회차 자리(`/issues/<issue_id>/talk#s-<sid8>`, 이슈 #2245) — sid8 은 대화 면 실의 열쇠와
    # 같다(bg, 없으면 sid 앞 8자). 이슈 번호나 sid8 이 없으면 링크를 내지 않는다. sid 는 엔진 출력에서 온 값이라 uuid 라고
    # 믿을 수 없다 — quote 가 공백·`#` 를 접는다(날것이면 링크가 조용히 다른 곳을 가리킨다).
    sid8 = str(s.get("bg_id") or "") or str(s.get("claude_sid") or "")[:8]
    if sid8 and s.get("issue_id"):
        # 대화는 chat — description 은 결과 리포트 뜻이다(아이콘 하나에 뜻 하나, 이슈 #1116 spec 1113 §4.5 규칙 4)
        bits.append(f'<a href="{ui.base()}/issues/{int(s["issue_id"])}/talk#s-{ui.esc(urllib.parse.quote(sid8, safe=""))}">'
                    f'{ui.icon("chat")} 대화</a>')
    label = _ORIGIN_LABEL.get(s.get("origin") or "launch", "")
    if label:
        bits.append(ui.pill("idle", label))
    bg = s.get("bg_id") or ""
    if bg:
        bits.append(ui.esc(bg))
    return bits


NO_COMMITS = '<p class="meta">이 회차에 기록된 커밋이 없다.</p>'


def round_parts(conn, iid, s, commit_rows, rep_rows, evid_rows):
    """회차 한 판의 곁가지 부품 — 회차 카드(`render_session_cards`)와 이슈 상세 타임라인의 회차 시작
    상자(`timeline.py`, 이슈 #1081)가 한 벌을 쓴다. 리포트·커밋 행은 담지 않는다(타임라인은 그 둘을 제
    시각의 사건으로 따로 세운다). 범위 diff 가 못 서면 `diff` 는 빈 문자열이다 — 그때 회차 카드는 커밋을
    한 건씩 그리고, 타임라인은 커밋 사건이 이미 한 건씩이다.

    키: diff(범위 diff 링크 문단), compare(나란히 놓기), evidence(증적 목록), verdict(남은 판정 한 줄)."""
    url = range_url(commit_rows)
    diff = (f'<p><a href="{ui.addr(url)}">{ui.icon("difference")} 이 회차가 '
            f'만진 코드 보기 ({len(commit_rows)}건)</a></p>' if url else "")
    return {"diff": diff,
            "compare": _compare_html(claimed_paths(_report_texts(conn, iid, rep_rows)),
                                     committed_paths(commit_rows)),
            "evidence": _evidence_html(iid, evid_rows),
            "verdict": _verdict_mark(s)}


def render_session_cards(token, iid):
    """회차 카드 묶음(spec §4.4) — 회차마다 〔리포트 · 범위 diff ·
    나란히 놓기 · 증적〕을 한 카드에 묶는다. **이슈 상세는 #1081 부터 이 함수를 안 부른다**
    (시간순 타임라인 `timeline.py` 가 같은 부품 `round_parts` 를 쓴다 — 머리말 참고). **판정 버튼은 없다**(화면째
    접힘) — 이미 찍힌 판정만 `_verdict_mark` 가 한 줄로 남긴다.

    **회차가 하나도 없으면 빈 문자열이다** — 호출부가 종전 카드(리포트·
    커밋)를 그대로 그린다. 회차가 없다고(사람이 손으로 처리한 이슈) 리포트·
    커밋이 안 보이면 안 된다."""
    conn = tracker.connect()
    try:
        sess = tracker.sessions_for(conn, iid)          # 새것부터
        if not sess:
            return ""
        all_commits = tracker.commits_for(conn, iid)
        reports = tracker.reports_for(conn, iid)
        files = tracker.files_for(conn, iid)
        lock = tracker.team_lock_check(conn, iid)   # 팀 이슈의 서버에 간 리포트는 지우기 단추가 없다(이슈 #2294 판 C 3.3)
        earliest = min(s["created"] for s in sess)
        orphan_commits = [c for c in all_commits if (c.get("at") or "") < earliest]
        orphan_reports = [r for r in reports if (r.get("created") or "") < earliest]
        rep_buckets = _bucket(sess, reports)
        file_buckets = _bucket(sess, files)
        out = ""
        older = []      # 접을 옛 회차의 (요약 줄, 몸통) — 이슈 #802
        # 펴 둘 회차: 최근 회차와, 그 회차에 리포트가 없으면 리포트가 있는 가장 최근
        # 회차(리뷰 Minor) — 후속 세션이 막 떠 리포트 없는 회차가 맨 위에 서면, 방금
        # 읽어야 할 결과가 「이전 회차」 안으로 숨어 두 번 눌러야 보였다.
        keep = {sess[0]["id"]}
        if not rep_buckets.get(sess[0]["id"]):
            keep |= {next((s["id"] for s in sess if rep_buckets.get(s["id"])),
                          sess[0]["id"])}
        for n, s in enumerate(sess, 1):
            commit_rows = tracker.commits_in_session(conn, iid, s["id"])
            rep_rows = rep_buckets.get(s["id"], [])
            evid_rows = [r for r in file_buckets.get(s["id"], []) if r.get("evidence")]
            parts = round_parts(conn, iid, s, commit_rows, rep_rows, evid_rows)
            title = f'{len(sess) - n + 1}회차 {ui.ts(s["created"])}'
            report_html = issue_report_view.render_card(token, iid, rep_rows, lock=lock)
            if parts["diff"]:
                diff = parts["diff"]
            elif commit_rows:
                # 새것부터 넘긴다(리뷰 Minor) — commits_in_session 은 오래된 순이라
                # 그대로 주면 render_card 가 펴 두는 5행이 가장 오래된 커밋이 된다.
                # 뒤집지 않고 시각으로 안정 정렬한다: 같은 초 동률은 id 오름차순을
                # 지켜야 tracker.commits_for 와 같은 순서다(그 docstring 의 경고).
                diff = commits.render_card(sorted(
                    commit_rows, key=lambda r: r.get("at") or "", reverse=True))
            else:
                diff = NO_COMMITS
            inner = (_session_line(s) + report_html + diff + parts["compare"]
                     + parts["evidence"] + parts["verdict"])
            if s["id"] in keep:
                out += f'<div class="card"><h3>{title}</h3>{inner}</div>'
            else:
                # 요약 줄은 html 이다 — 시각(ui.ts)이 제 태그를 가진다.
                bits = [title]
                if rep_rows:
                    bits.append(f"리포트 {len(rep_rows)}")
                if commit_rows:
                    bits.append(f"커밋 {len(commit_rows)}")
                if s.get("verdict"):
                    bits.append(ui.esc(_VERDICT_LABEL.get(s["verdict"], s["verdict"])))
                older.append((f'round{s["id"]}', " · ".join(bits), inner))
        orphan = _orphan_html(token, iid, orphan_reports, orphan_commits, lock=lock)
        if orphan:
            older.append(("round-orphan", "회차 이전 기록", orphan))
        return out + _older_rounds_card(older, len(sess) - len(keep))
    finally:
        conn.close()


def _older_rounds_card(older, n_rounds):
    """최근 회차 밖의 회차를 한 카드에 한 줄씩 접는다(이슈 #802). `older` 는
    (편 상태 열쇠, 요약 html, 몸통 html) — 요약은 호출자가 이스케이프를 끝낸 html
    이다. 열쇠는 세션 id 로 짓는다: 자리 번호면 회차가 하나 늘 때 scroll_keep 이
    엉뚱한 회차를 편다(재리뷰 Minor). 회차 카드가
    개수만큼 쌓여 #717 은 폰 9화면, #780 은 6화면을 먹었다. 펼치면 종전 회차
    카드와 같은 내용이다. 회차보다 먼저 남은 기록(`_orphan_html`)도 여기 맨
    끝에 한 줄로 선다 — 종전엔 회차 카드들 **위**에 따로 섰다."""
    if not older:
        return ""
    items = "".join(
        f'<details class="fold-inline" data-keep="{key}"><summary>{label}</summary>'
        f'{body}</details>' for key, label, body in older)
    return ('<div class="card oldrounds"><div class="card-head">'
            '<span class="card-title">이전 회차</span>'
            + (ui.pill("idle", str(n_rounds)) if n_rounds else "")
            + f'</div>{items}</div>')


# relay 절은 **비동기 조각**이다(코드리뷰 라운드 2, Important-4).
RELAY_FRAG = "/fragment/verdict-relay"


def _relay_wait_cards(token, rows):
    """판이 질문을 남기고 멈춘 relay 트랙 — 이슈 회차와 나란히 대기함에
    낸다(spec §4.2 둘째 종류, 이슈 #354로 /relay 에서 흡수). 폼의 행선지·
    필드(`/pending`, track·answer)는 옛 /relay 카드 그대로다 — 화면만
    옮겼다."""
    out = ""
    for r in rows:
        label = "묵은 답 만료" if r.get("expired") else "답변 대기"
        old = r.get("old_answer") or ""
        out += (
            '<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.esc(r.get("name", ""))}</span>'
            + ui.pill("warn", label) + '</div>'
            f'<div class="q">{ui.esc(r.get("question") or "(질문 본문 없음)")}</div>'
            f'<form action="{ui.base()}/pending" method="post">'
            f'{ui.hidden("token", token)}{ui.hidden("track", r.get("name", ""))}'
            f'<textarea name="answer" rows="5" '
            f'placeholder="판단을 입력하면 세션이 이어서 돕니다">'
            f'{ui.esc(old)}</textarea>'
            f'<div class="btns"><button type="submit" class="btn wide">'
            f'답하고 재개</button></div></form></div>')
    return out


# 한 화면에 그리는 회차 수 · `?n=` 으로 50씩 늘린다(오프셋이 아니라 **상한**
# 이다 — 새 회차가 끼어도 "다음 50" 이 같은 줄을 두 번 보이거나 건너뛰지
# 않는다). `notifications.PAGE` 와 같은 관용구지만 값을 공유하지 않는다 —
# 두 화면의 한 줄 높이가 달라(대기함 줄은 판정 폼을 품는다) 같이 움직일
# 이유가 없다.
PAGE = 50
MAX_N = 1000


def parse_n(raw):
    """`?n=` → 행 상한. 비정수·0 이하는 기본 PAGE, 위는 MAX_N 에서 자른다."""
    try:
        n = int(raw or "")
    except ValueError:
        return PAGE
    return PAGE if n <= 0 else min(n, MAX_N)


def _cut_notice(fetched, total, hidden_live, n):
    """잘림·감춤을 화면이 **말한다**(코드리뷰 라운드 2, Important-1).

    `undated_open_issues` 의 "잘린 건수는 호출부가 말한다(조용한 절단 금지)"
    를 그대로 따른다 — 안 말하면 `created DESC` 라 오래된 회차가 영영 안
    보인다(라이브 실측 147건 중 50건만·안내 0). 라이브 필터가 감춘 수도 함께
    센다: 그것도 화면에서 사라지는 줄이고, 사유가 다를 뿐이다.

    **할 말이 있으면 무조건 낸다**(재리뷰 Important). 첫 판은 끝에
    `if shown or more else ""` 를 달아, 라이브 필터가 **받아 온 줄을 전부**
    가린 경우(`shown=0` 이고 잘림은 없음)에 이미 만든 문구를 도로 버렸다 —
    그리고 `render_page` 는 그 길로 "판정을 기다리는 회차가 없다"를 찍었다.
    회차가 실제로 기다리는데. 그건 I1 이 없애려던 조용한 절단이 I1 의 수리
    안에서 되살아난 것이라, 그 꼬리 조건을 통째로 걷었다(`bits` 가 비지
    않았다는 사실 자체가 이미 "낼 말이 있다"는 뜻이다). 이슈 하나에 도는
    세션 하나는 1인 운영의 **평범한 모양**이지 희귀 경로가 아니다."""
    bits = []
    if total > fetched:
        bits.append(f"새것부터 {fetched}건만 그렸다 — 판정 대기 전체 {total}건")
    if hidden_live:
        # "그중" 은 앞 문장이 있을 때만 가리킬 것이 있다.
        head = "그중 " if bits else ""
        bits.append(f"{head}{hidden_live}건은 아직 도는 세션이라 감췄다")
    if not bits:
        return ""
    # 「더 보기」 링크(`/verdict?n=`)는 화면이 접히며 **갈 곳을 잃어 걷었다**
    # (재리뷰 R1). 조용한 절단 금지는 *건수를 말하는 것*이 본체라 그 문장은
    # 남는다 — 링크만 죽은 화면을 가리키고 있었다. `?` 가 붙어 `"/verdict"`
    # 리터럴 검색에 안 걸린 탓에 일괄 치환에서 혼자 빠져 있었다.
    # 되살릴 때 이 링크를 도로 붙여라(머리말 3항의 목록 중 하나).
    _ = n
    return (f'<p class="meta">{ui.icon("more_horiz")} '
            f'{ui.esc(" · ".join(bits))}</p>')


def render_relay_fragment(token, rows=(), age=None, err=None,
                          refreshing=False):
    """`/fragment/verdict-relay` — 물어보고 멈춘 트랙 절(코드리뷰 라운드 2,
    Important-4).

    **왜 조각인가.** 이 절의 재료는 `RELAY_SSH`(ConnectTimeout=5) 를
    `subprocess.run(timeout=15)` 로 감싼 SSH 왕복이고, 대기 트랙마다 한 번
    더 간다. 수리 라운드 1 이 `dispatch.agents()` 만 캐시로 돌려 이 왕복은
    그대로 남았다 — 옛 `/relay` 는 서브탭 여덟째였지만 `/verdict` 는
    `SUBNAV["/issues"]` 다섯째에 단축키까지 달린 주 화면이라, 타워가 죽으면
    **판정 화면만 5~15초 멈춘다**(다른 화면은 수십 ms).

    조각으로 옮기면 회차는 즉시 뜨고 SSH 는 별도 요청으로 간다 — 이 저장소가
    gcal·gmail 6.8~10.3초에 쓴 그 관용구 그대로다. 캐시 TTL 만 얹는 길도
    있었지만 그건 **첫 방문을 못 고친다**(캐시가 없으면 `cache.cached` 가
    동기 수집이다) — 리뷰가 말한 증상이 정확히 그 첫 방문이다. 조각 안에서는
    캐시도 함께 쓴다(재방문이 왕복 없이 즉시 찬다).

    **응답은 루트 원소 하나여야 한다** — `ui.FRAG_JS` 가
    `t.content.firstElementChild` 만 집어 간다. 그래서 카드 여러 장을 감싸는
    `<div>` 하나로 낸다. 대기도 오류도 없으면 **빈 문자열**이다: 그러면
    로더가 자리 표시 카드를 지워(`el.remove()`) 화면에 빈 상자가 안 남는다."""
    body = ""
    if err:
        body += ui.alert(
            "relay 트랙 상태를 못 물어봤다", err,
            "물어보려고 멈춘 트랙이 있을 수 있다 — 이슈 쪽 회차는 "
            "아래에 그대로 보인다.")
    body += _relay_wait_cards(token, rows)
    if not body:
        return ""
    attr = f' data-refetch="{ui.addr(ui.esc(RELAY_FRAG))}"' if refreshing else ""
    return (f'<div class="relaywait"{attr}>{body}'
            + ui.collected(age, "/issues", refreshing=refreshing) + '</div>')


def render_page(token, live_bg_ids=None, n=PAGE):
    """판정 대기함 `/verdict`(spec §4.2 "여러 건을 한눈에") — 사람이 손대야
    다음이 있는 회차를 전부 한 화면에. **한 줄에서 판정이 끝나야 한다** —
    상세로 들어가야만 판정할 수 있으면 이 화면이 존재할 이유가 없다.

    이슈 #354 — 대기함이 받는 둘째 종류(판이 질문을 남기고 멈춘 relay
    트랙)는 **비동기 조각**으로 뺐다(코드리뷰 라운드 2, Important-4 —
    `render_relay_fragment` 참고). 그 재료가 캐시 없는 SSH 왕복이라
    여기서 동기로 물으면 타워가 죽었을 때 판정 화면만 5~15초 멈춘다.

    **`live_bg_ids` 는 의존성 주입이다**(수리 라운드 1) — 이 모듈이 직접
    `dispatch.agents()` 를 부르던 첫 판은 판정 화면마다 캐시 없는 SSH
    왕복(~0.5초, 실패 시 최대 15초)을 냈다. `console.live_agents()` 가
    이미 같은 조회를 8초 TTL 캐시로 갖고 있어(다른 화면들도 그걸 쓴다) —
    이 모듈이 `console` 을 부르면 순환(`console` 이 `verdict` 를 최상단에서
    import)이라, 대신 **호출자가 캐시를 태워 결과를 인자로 넘긴다**. 값은
    "지금 살아 있는 세션의 bg_id 집합"이거나, 그 조회 자체가 실패했을 때는
    **`None`**(예외를 여기로 들고 오지 않는다 — 호출자가 이미 잡아 `None`
    으로 옮긴다). `None` 이면 거르지 않는다 — 모르면서 숨기면 사람이 봐야
    할 회차가 조용히 사라진다(과다 노출이 과소 노출보다 안전하다는 판단은
    그대로 유지, 신호를 구하는 경로만 바뀌었다)."""
    conn = tracker.connect()
    try:
        fetched = tracker.pending_verdicts(conn, limit=n)
        total = tracker.pending_verdicts_count(conn)
        rows = fetched
        if live_bg_ids is not None:
            rows = [r for r in rows
                    if not (r.get("bg_id") and r["bg_id"] in live_bg_ids)]
        hidden_live = len(fetched) - len(rows)
        # 자리 표시 카드 — 로더가 조각 응답으로 바꿔 끼고, 대기도 오류도
        # 없으면 이 자리를 지운다(빈 상자가 안 남는다).
        body = ui.frag(RELAY_FRAG, "물어보고 멈춘 판", "hourglass_top")
        notice = _cut_notice(len(fetched), total, hidden_live, n)
        if not rows:
            # 여기 오는 길은 둘이고 **말이 달라야 한다**(재리뷰 Important):
            # ① 정말 대기가 0 ② 대기는 있는데 받아 온 줄이 전부 가려졌다
            # (라이브 필터). ②에서 "없다"고 말하면 위 `notice` 가 바로 옆에서
            # "N건은 감췄다"고 말하는데 그 아래 줄이 "없다"고 우기는 꼴이고,
            # 그건 I1 이 없애려던 거짓말 그 자체다.
            body += notice + ui.empty(
                "판정을 기다리는 회차가 없다." if not total else
                "판정 대기는 있지만 지금 세울 회차가 없다 — 위 사유를 보라.")
        elif rows:
            body += '<div class="card">'
            for r in rows:
                cs = tracker.commits_in_session(conn, r["issue_id"], r["id"])
                url = range_url(cs)
                # 제목·메타를 `.row-main` 한 덩이로 묶고 폼을 형제로 세운다
                # (이슈 #395 I2) — 셋을 나란히 두면 제목이 폭을 다 먹어 메타와
                # 폼이 글자 하나 폭으로 눌렸다. `.rowform` 이 둘의 최소 폭과
                # 줄바꿈을 맡는다(ui.py). 메타 안에 링크가 있어 제목 링크로
                # 통째로 감쌀 수는 없다(중첩 <a> 금지).
                body += (
                    '<div class="row rowform"><div class="row-main">'
                    f'<a href="{ui.base()}/issues/{r["issue_id"]}">'
                    f'{ui.esc(r["title"])}</a>'
                    f'<div class="row-detail">{ui.ts(r["created"])}'
                    + (f' · <a href="{ui.addr(url)}">코드 {len(cs)}건</a>' if url
                       else f' · 커밋 {len(cs)}건')
                    + '</div></div>'
                    + _verdict_mark(r)             # 판정 기록만(버튼은 접힘)
                    + '</div>')
            body += '</div>' + notice
    finally:
        conn.close()
    return ui.page("판정", body, active="/issues")


VERDICTS = ("ok", "again")          # 허용 목록 — 밖은 400


def _already_judged(verdict_value, verdict_at):
    """재판정 거절(코드리뷰 Critical, #354) — 조용한 no-op 대신 어느
    판정이 먼저 반영됐는지 알려준다. 두 번 클릭한 사람은 자신의 두 클릭
    중 어느 쪽이 먹혔는지 알아야 한다."""
    label = _VERDICT_LABEL.get(verdict_value, verdict_value or "?")
    when = f" ({ui.ts(verdict_at)})" if verdict_at else ""
    return 409, ui.page("판정", ui.alert(
        "이미 판정됐다", f"{label}{when} — 이번 제출은 반영되지 않았다.",
        "같은 회차를 두 번 제출했다(중복 클릭·재시도·다른 탭) — "
        "먼저 반영된 판정이 유효하다."),
        active="/issues"), ""


def _known_issue_ids(ids):
    """후보 번호 중 **실존하는 것만**(이슈 #715 최종 리뷰).

    `console._known_issue_ids`·`briefing._known_issue_ids` 와 같은 계약이다 —
    못 물어봤으면 빈 집합(fail-closed). 확인용 연결을 따로 여는 이유는 아래
    호출부가 이미 제 연결을 닫은 뒤이기 때문이다(후속 생성은 연결을 쥐고
    부르지 않는다)."""
    ids = {int(i) for i in ids}
    if not ids:
        return set()
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001 — 확인 하나로 판정 경로를 죽이지 않는다
        return set()
    try:
        return set(tracker.issue_meta_map(conn, ids))
    except Exception:  # noqa: BLE001
        return set()
    finally:
        conn.close()


def handle_verdict(sid, form):
    """POST /verdict/<sid> — 회차를 끊는다.

    **사람은 이 경로를 못 탄다**(이슈 #494 B5, 2026-09-10 라이브 실측). 판정
    화면과 이 POST 라우트가 #354 로 함께 접혔고(`console.ABSORBED`), 호출부는
    0 이다 — 아래 문단들이 그리는 "누르면 다음 지시가 된다" 는 되살렸을 때의
    계약이지 지금 도는 흐름이 아니다. 그래서 아래 재판정 가드와 이어붙이기
    분기의 회귀 관문은 **함수 직접 호출 테스트로만** 지켜진다(`test_verdict.py`
    ·`test_issue487.py`). 문서·프롬프트에 "관제소에서 판정을 눌러라" 를 적지
    마라 — 누를 자리가 없다. 되살리는 비용은 이 파일 머리말 3항 참조.

    'again' 은 후속 이슈를 계보로 달고 그 이슈로 보낸다 — 판정이 곧 다음
    지시가 되는 것이 조종석의 닫힌 고리다. 이슈에 합격선 구획이 있으면 새
    번호 대신 같은 이슈에 회차가 이어붙고(이슈 #487), 그때는 보내는 곳이
    이 이슈 자신이다 — 어느 쪽이든 "판정 → 다음 지시" 고리는 같다. **후속은
    `issues.handle_handoff_api` 를 그대로 태운다**(`bin/issue-followup` 이
    쓰는 바로 그 함수) — 여기서 `tracker.create` 를 직접 불러 계보만 이으면
    태그·프로젝트 승계가 빠져 후속이 원 이슈의 프로젝트 밖으로 떨어진다.

    `issues` 를 함수 지역에서 import 하는 이유는 순환이다 — `issues.py` 가
    이 모듈을 최상단에서 import 한다(회차 카드를 그리려고).

    **재판정 가드**(코드리뷰 Critical, #354) — 두 번째 제출(중복 클릭·
    재시도·다른 탭)은 거절한다. 판정 관문은 `UPDATE ... WHERE id=? AND
    verdict=''` 그 자체다: 위에서 미리 `verdict` 를 읽어 걸러도 그 사이
    틈에 다른 요청이 먼저 통과할 수 있어(스레드 두 개가 거의 동시에
    들어오는 레이스), 조건을 SELECT 가 아니라 UPDATE 문 안에 두는 것만이
    진짜 관문이 된다(issues.py 의 `prev_state != "done"` 가드와 같은
    논거 — 조건은 쓰기 문 안에 있어야 한다). 이 가드가 없으면 `again` 이
    `issues.handle_handoff_api` 를 두 번 태워 후속 이슈가 중복되고,
    후속마다 자동 발사돼 같은 작업에 세션이 두 개 뜬다."""
    v = (form.get("verdict") or [""])[0]
    note = ((form.get("note") or [""])[0] or "").strip()
    if v not in VERDICTS:
        return 400, ui.page("판정", ui.empty("모르는 판정이다."),
                            active="/issues"), ""
    conn = tracker.connect()
    try:
        row = conn.execute(
            "SELECT issue_id, verdict, verdict_at FROM issue_session"
            " WHERE id=?", (int(sid),)).fetchone()
        if row is None:
            return 400, ui.page("판정", ui.empty("없는 회차다."),
                                active="/issues"), ""
        if row["verdict"]:
            return _already_judged(row["verdict"], row["verdict_at"])
        iid = row["issue_id"]
        cur = conn.execute(
            "UPDATE issue_session SET verdict=?, verdict_at=?, verdict_note=?"
            " WHERE id=? AND verdict=''", (v, tracker._now(), note, int(sid)))
        conn.commit()
        if cur.rowcount == 0:
            # 레이스 — 위 SELECT 이후 다른 요청이 먼저 판정을 박았다.
            # again 이었다면 여기서 멈추는 것이 핵심이다: 아직
            # issues.handle_handoff_api 를 부르기 전이라 후속 중복 생성
            # (+자동 발사 세션 중복)이 원천적으로 안 일어난다.
            fresh = conn.execute(
                "SELECT verdict, verdict_at FROM issue_session WHERE id=?",
                (int(sid),)).fetchone()
            return _already_judged(fresh["verdict"] if fresh else v,
                                   fresh["verdict_at"] if fresh else "")
        parent_title = ""
        if v == "again":
            parent = tracker.get(conn, iid)
            parent_title = (parent or {}).get("title", "")
    finally:
        conn.close()
    if v == "again":
        import issues  # 순환 회피 — issues.py 가 이 모듈을 최상단에서 import 한다
        title = f"[다시] {parent_title}" if parent_title else "[다시]"
        # 메모는 그대로 넘긴다 — 빈 값도 그대로다(재리뷰 NEW-3). 여기서
        # `note or "판정: 다시"` 로 채우면 이어붙이기 갈래가 내용 없는
        # `[잔여 본문] 판정: 다시` 행을 회차마다 쌓아 `_logs_block` 10행 창을
        # 상투구로 채운다(메모 없는 다시 3회 = 창의 절반). 새 번호를 딸 때만
        # 필요한 대체값이라 그 자리(body_default)로 넘긴다.
        code_h, text = issues.handle_handoff_api(iid, title, note,
                                                 body_default="판정: 다시")
        # 응답 첫 줄은 두 꼴이다 — 새 번호를 딴 `followup #<새 id>` 와 합격선
        # 안 잔여를 같은 이슈에 이어붙인 `continue #<이 이슈 id>`(이슈 #487).
        # `followup` 만 읽으면 이어붙이기가 **성공했는데도** 아래 500("수동으로
        # 후속을 만들어라")이 뜨고, 그 말을 따른 사람이 같은 작업에 두 번째
        # 세션을 띄운다 — 이 핸들러가 막으려던 바로 그 중복이다.
        m = re.match(r"(?:followup|continue) #(\d+)", text or "")
        if code_h == 200 and m:
            # **긁은 번호도 실존을 확인하고 보낸다**(최종 리뷰 Important).
            # 방금 만든 번호라 실존이 전제처럼 보이지만, 그 전제를 기계가 가릴
            # 방법이 없다 — 출처로 면제를 파는 순간 같은 무늬의 다른 자리(파일
            # 에서 읽은 산문)가 그 면제를 타고 돌아온다. 확인이 안 되면 목록으로
            # 보낸다: 후속 등록은 이미 사실이므로 아래 500("못 만들었다")은
            # 거짓말이고, 죽은 상세보다 목록이 낫다.
            known = _known_issue_ids({int(m.group(1))})
            return 302, "", (f"/issues/{m.group(1)}" if known else "/issues")
        # 판정 자체는 이미 커밋됐다(위 UPDATE) — 후속 생성 실패로 재시도를
        # 유도하면 판정을 또 저장하려다 중복 후속을 만든다. 대기함으로
        # 돌아가 사람이 상세에서 수동으로 후속을 잇게 한다.
        return 500, ui.page("판정", ui.alert(
            "후속을 못 만들었다", text or "알 수 없는 오류",
            "판정은 저장됐다 — 이슈 상세에서 수동으로 후속을 만들어라."),
            active="/issues"), ""
    return 302, "", "/issues"
