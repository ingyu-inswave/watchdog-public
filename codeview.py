"""코드 탐색 `/code`(이슈 #341) — 임의 ref 즉시 검색·유형별 뷰어·파일 기준 git.

code-server 가 못 주는 둘을 준다: **체크아웃 안 된 브랜치**(스냅샷은 오브젝트
DB 에서 푼다)와 **폰 폭**(입력 하나·결과 하나). 엔진은 `codecache`(스냅샷+rg),
여기는 라우트 파싱·fail-closed 검증·렌더.

**입력은 전부 닫혀 있다** — repo 는 레지스트리 키, ref 는 `gitlog.REV_RE`
단일형 + rev-parse, path 는 스냅샷 `.files` 안의 항목(작업 트리 모드의 신규
파일은 예외 — 그 브랜치 변경 집합 안일 때만, 이슈 #746), 검색어는 rg 에
`-e … --` 로만. 규칙 밖이면 git 도 rg 도 안 부른다.
"""
import csv
import dataclasses
import datetime
import functools
import hashlib
import html
import io
import json
import os
import posixpath
import re
import subprocess
import sys
import threading
import time
import urllib.parse

import mdrender
import codecache
import codeinbox
import codeopen
import codetrace
import config
import docsections
import pathrule
import fetchstate
import gitlog
import remotebranch
import symbols
import textlinks
import pcmark
import ui
import wtread

# 리포트 렌더 함수는 관제소 트리 안 `diff-report/` 에서 싣는다(이슈 #1052) — 배포 사본도 그 자리를 함께 옮긴다.
DIFF_REPORT_DIR = os.path.join(config.WD_DIR, "diff-report")
if DIFF_REPORT_DIR not in sys.path:
    sys.path.append(DIFF_REPORT_DIR)
try:
    import diff_report as dr  # noqa: E402
except ImportError:
    dr = None

ACTIONS = ("hits", "tree", "blob", "raw", "preview", "log", "blame", "pick", "diff", "wtdiff",
           "peek", "changes", "annot", "trace")
REFS_MAX = 8
REPOS_MAX = 4                    # 한 질의가 훑는 저장소 수 상한(횡단 `repos=`)
NotFound = gitlog.NotFound

# ── 뷰어 예산·유형(이슈 #341 Task 4) ─────────────────────────────────────
CODE_HL_MAX_LINES = 8000        # 이 줄수 넘으면 하이라이트 없이 평문 전체
# 2000 이었다(#717 눈 게이트 5 — ConfigKey.java 2,074줄이 평문으로 떨어졌다). 실측:
# pygments 2.18 이 3,601줄 Java 를 0.13초에 낸다 — 8,000줄이면 0.3초 안팎이라 상한을
# 올렸다. 저장소의 2,000줄 초과 Java 는 2,255개 중 2개뿐이다.
CODE_VIEW_MAX_BYTES = 2 * 1024 * 1024   # 이 바이트 넘으면 앞부분만 + 잘림 표시
CSV_MAX_ROWS = 200
LOG_MAX = 200
PICK_MAX = 100
# blame 은 줄 수 상한 없이 이 줄 수 구간(`git blame -L`)으로 나눠 낸다(#954) — 줄 blame(annot)은
# 보이는 줄의 구간만 받고, blame 페이지는 구간마다 한 쪽이다. 자르는 까닭은 git 시간이 아니라
# 실어 보내는 양이다(실측: 8,429줄 전체 blame 0.48초·400줄 구간 0.30초 — blame 은 구간이어도
# 이력을 훑는다 — 인데 띠 JSON 은 원본의 2.4배인 1.2MB). 구간 결과는 전체 blame 과 줄마다 같다.
BLAME_CHUNK_LINES = 1000
BLOB_SNIFF_BYTES = 8192         # 유형 판정(NUL)에 읽는 머리 — 크기는 os.stat 이 안다(위생 3)
FIND_MAX_LINES = 500            # `?f=` 로 거른 줄의 표시 상한
OUTLINE_MAX = 300               # 아웃라인 항목 상한 — 그 위는 찾기로
SYMBOL_KIND = {"T": "타입", "M": "메서드", "F": "함수", "D": "정의",
               "S": "화면 id", "X": "화면 파일"}   # `symbols._LANES` + 화면 갈래가 내는 종류 전부
DEFS_MAX = 5                    # 정의 카드가 싣는 줄 수 상한
PEEK_CONTEXT = 5                # 히트 펼치기 기본 맥락(위아래 줄 수)
DIFF_CONTEXT = 3                # diff 기본 맥락 줄 수(git 기본과 같다)
DIFF_CONTEXT_MAX = 50           # `u=` 로 늘릴 수 있는 상한 — 넘으면 조인다(400 아님)
DIFF_CONTEXT_FULL = 100000      # `u=full` — 파일 전문. 예산(MAX_FILE_LINES)이 뒤에서 자른다
DIFF_AT_WIN = 12                # 줄 blame 이 연 diff 조각(`at=`): 누른 줄 위·아래로 처음 보이는 행 수
DIFF_AT_STEP = 30               # 그 조각의 「더」 한 번에 늘리는 행 수
DIFF_AT_MAX = 20000             # `up=`·`dn=` 상한 — 주소를 손으로 고쳐도 조일 뿐 404 가 아니다
PEEK_MAX_CONTEXT = 40           # 그 상한 — 조각 하나가 파일 전체가 되면 안 된다
HITS_OPEN_FILES = 5             # 히트 파일 접이 — 앞 몇 파일을 펼친 채 보내나
HITS_PAGE = codecache.HITS_MAX_LINES    # 한 장에 담는 히트 줄 수(=300)
OFF_MAX = 3000                  # 10페이지. 무한 페이징은 화면이 감당 못 한다.
CHANGED_MAX_FILES = 400         # 변경분 스코프의 파일 수 상한. argv 는 2MB 까지
CHANGES_MAX = 300               # `/changes` 화면의 행 상한(livediff.LIST_MAX 와 같다) — 넘으면 잘랐다고 말한다
LANDING_OPEN_ROWS = remotebranch.OPEN_ROWS   # 랜딩에서 워크트리 밖 브랜치를 펼쳐 두는 수 — 나머지는 접이
                                # 받지만(실측 ARG_MAX 2,097,152) 화면이 감당할
                                # 범위가 먼저 끝난다.
TABS_MAX = 8                    # 동시에 열어 두는 파일 수 상한(spec §4.4)
TABS_URL_BUDGET = 1800          # `t=` 들이 차지할 수 있는 인코딩 길이. 넘으면 앞에서부터 떨군다.
# 경로 규칙(`norm_path`·`NotFound`·`_ext`)과 타입 표(`IMAGE_TYPES`·`PREVIEW_TYPES`)는 화면이 없는 `pathrule` 에
# 있다(이슈 #2294 판 B 3.1 — 리포트 묶음과 팀 서버가 `ui` 없이 같은 규칙을 쓴다). 여기서는 다시 내보낸다.
IMAGE_TYPES = pathrule.IMAGE_TYPES
# 스냅샷에서 이미 뺀 확장자(config.CODE_SNAPSHOT_EXCLUDE) 중 이미지가 아닌 것 —
# 이 확장자는 뷰어가 내용을 열지 않고 곧장 raw 링크를 낸다.
def _binary_ext(patterns):
    """`*.<ext>` 꼴만 확장자로 삼는다 — `lstrip("*.")` 은 글자집합 strip 이라
    `**/*.bin` 을 `/*.bin` 으로 만드는 등 `*.` 로 시작하지 않는 패턴에서 오도한다
    (위생 10). 그 밖의 꼴은 `_ext()` 가 어차피 못 맞추니 뺀다."""
    return {p[2:].lower() for p in patterns if p.startswith("*.") and len(p) > 2} - set(IMAGE_TYPES)


BINARY_EXT = _binary_ext(config.CODE_SNAPSHOT_EXCLUDE)

PREVIEW_TYPES = pathrule.PREVIEW_TYPES

# **미리보기는 언제나 sandbox 다.** `/docs`(console.DOCS_CSP)는 sandbox 를 빼고
# same-origin 으로 나가는데, 그 결정이 선 근거는 「거기 실리는 HTML 이 `docs-build`
# 산출뿐이고 남의 입력이 아니다」 하나였다. 여기는 정확히 그 반대다 — 저장소 안
# 임의 HTML(vendor 데모·고객사 번들·에이전트 산출물)이라 그 근거가 성립하지 않고,
# 그 주석이 적어 둔 사슬이 그대로 열린다: `window.open('/notifications')` → CSP 가
# 없는 콘솔 페이지 DOM → 토큰 hidden → 상태 변경 POST. `sandbox allow-scripts` 는
# 문서를 **opaque origin** 으로 떨어뜨려 부모 DOM·쿠키·same-origin fetch 를 전부
# 끊고, `allow-popups` 가 없어 `window.open` 이 null 을 낸다(사슬의 첫 걸음이 죽는다).
# `allow-same-origin` 을 되살리지 마라 — 그 한 낱말이 위 사슬을 통째로 되연다.
#
# **외부 리소스는 막지 않는다.** opaque origin 에서 `'self'` 는 아무것도 매칭하지
# 않으므로 `default-src 'self'` 를 걸면 같은 저장소의 상대경로 css/js 까지 함께
# 죽는다 — 그런데 미리보기의 값이 바로 거기 있다(EdgeSquare 추적 html 346개 중
# 262개가 로컬 리소스를 참조하고, 외부 절대 URL 참조는 24개뿐이다).
#
# **그래서 막은 것과 안 막은 것을 정확히 적는다**(리뷰 I3 — 앞서 여기 "반출될 수
# 있는 것은 그 문서 자신의 내용뿐" 이라고 적었는데 그 문장은 *읽기* 에만 참이다).
# 읽기는 끊겼다: opaque origin 이고, 사내 응답에는 CORS 헤더가 없어 same-origin fetch
# 를 해도 응답을 못 읽는다. CORS 는 **표로 온 사외 응답에만** 붙는다(이슈 #20059 —
# `isolate.cors_headers`, `console.Handler._send_bytes`; 표는 사외 길 `RelayAddr` 요청
# 에서만 읽으므로 사내에서 머리를 꾸며 실어도 안 붙는다). 그 응답은 표를 아는 쪽이면
# 어느 페이지든 읽지만, 표는 그 앞부분 아래만 연다(설계서 4.1 「남는 틈」). `connect-src
# 'none'` 은 그 위에 **나가는 쪽**을 닫는다 — fetch·XHR·WebSocket·sendBeacon 이
# 죽고, 이 미리보기가 새로 여는 표면(저장소 안 임의 JS 가 사용자 브라우저에서
# 처음 실행되는 자리)에서 내부망(dev 슬롯·code-server·wg0 피어)을 두드리는 채널이
# 사라진다. **지금 도는 것은 하나도 안 깬다** — 상대경로 css·js·폰트·이미지는
# `connect-src` 관할이 아니다(CodeMirror 데모 재실측으로 확인).
#
# **남는 잔여는 GET 기반 반출이다.** `img-src`·`script-src` 는 열어 두므로
# `<img src="https://밖/?x=…">` 한 줄이면 그 문서 자신의 내용과 "이 파일을 열었다"
# 는 사실은 나갈 수 있다. 그걸 닫으려면 상대 리소스도 같이 닫아야 하고
# (opaque origin 에서 `'self'` 는 아무것도 매칭하지 않는다) 그러면 미리보기가
# 소스 뷰어로 되돌아간다 — **값을 위해 감수한 잔여**다. 관제소 오리진이 제3자
# referrer 로 새는 것만 `Referrer-Policy: no-referrer` 로 막는다.
#
# 헤더로 싣는 이유는 **새 탭으로 직접 열어도 같아야** 하기 때문이다(iframe 속성만
# 걸면 그 링크가 sandbox 밖으로 나간다). `nosniff` 는 console 의 raw 갈래가 이미 붙인다.
PREVIEW_CSP = ("sandbox allow-scripts; connect-src 'none'; "
               "form-action 'none'; base-uri 'none'")
PREVIEW_HEADERS = (("Content-Security-Policy", PREVIEW_CSP),
                   ("Referrer-Policy", "no-referrer"))

# 미리보기 한 응답의 상한. `raw` 에는 없는 제한을 여기 두는 이유는 크기가 아니라
# **발화 주체**다 — raw 는 사람이 눌러야 한 번 흐르지만 미리보기는 문서가 스스로
# 부른다(`<img src="…/preview/model.onnx">` 여섯 개면 브라우저 동시 연결 상한까지
# 스레드마다 그만큼을 쥔다. 실측: `…/preview/…/model.onnx` 가 90,395,120 B 를
# 통째로 냈다). 이 머신엔 OOM 이력이 있다.
PREVIEW_MAX_BYTES = 16 * 1024 * 1024


@dataclasses.dataclass
class Resp:
    code: int
    body: object                 # str(HTML) 또는 bytes(raw)
    ctype: object = None         # None → text/html 페이지·조각
    headers: tuple = ()


# ── 경로 ────────────────────────────────────────────────────────────────

def parse(raw_path):
    """`/code[/<repo>/<ref>[/<action>[/<subpath>]]]` → 4-튜플. 세그먼트별로
    unquote 한다 — ref 안의 `/` 는 `%2F` 로 오고(`url()` 이 그렇게 만든다),
    subpath 의 `/` 는 구분자다."""
    segs = raw_path.split("/")           # ["", "code", repo, ref, action, ...]
    if len(segs) < 3 or segs[1] != "code":
        return "", "", "", ""
    repo = urllib.parse.unquote(segs[2]) if len(segs) > 2 else ""
    ref = urllib.parse.unquote(segs[3]) if len(segs) > 3 else ""
    action = segs[4] if len(segs) > 4 else ""
    sub = urllib.parse.unquote("/".join(segs[5:])) if len(segs) > 5 else ""
    return repo, ref, action, sub


def url(repo_key, ref, action="", subpath="", **params):
    """`/code` 안의 주소 한 개. **열어 둔 탭(`t=`)을 자동으로 되싣는다** — 같은
    저장소·같은 ref 일 때만이고, 호출자가 `t` 를 명시하면 그쪽이 이긴다.

    링크 만드는 자리가 100곳 넘어(머리 동작 줄·크럼·칩·트리·목록 행) 하나씩
    실어 나르게 하면 한 곳만 빠져도 거기서 탭이 통째로 사라진다. 자동으로
    하되 **범위를 세 겹으로 좁힌다**: 다른 ref·다른 저장소로 가는 링크는 다른
    창이라 안 싣고(그 자리에서 탭을 새로 연다), 탭이 하나뿐이면 아예 안 싣는다
    (아래 주석 — 기존 주소를 글자 하나까지 보존한다)."""
    parts = ["/code", urllib.parse.quote(repo_key, safe=""), urllib.parse.quote(ref, safe="")]
    if action:
        parts.append(action)
        if subpath:
            parts.append(urllib.parse.quote(subpath))
    u = "/".join(parts)
    explicit_tabs = "t" in params
    params = {k: v for k, v in params.items() if v not in (None, "", False)}
    if not explicit_tabs:
        ck, cref, tabs = _tabctx()
        # **탭이 하나뿐이면 싣지 않는다.** 보고 있는 파일 하나는 탭 세션이 아니라
        # 그냥 열린 파일이고, 여기서 실으면 `/code` 의 **모든** 주소가 바뀌어
        # 링크 100여 곳의 기존 계약이 통째로 깨진다(테스트가 그 계약이다).
        # 예외는 **다른 파일로 가는 링크** — 거기서 실어야 그 파일이 둘째 탭으로
        # 서고 "이전 파일은 탭에 남는다"(합격선)가 성립한다.
        if tabs and repo_key == ck and ref == cref and (
                len(tabs) > 1 or (action == "blob" and subpath and subpath not in tabs)):
            params["t"] = list(tabs)
    if params:
        u += "?" + urllib.parse.urlencode(params, doseq=True)
    return u


def _page(msg, title="코드"):
    body = f'<div class="card">{ui.esc(msg)}</div>'
    return ui.page(title, body, active="/code")


class _NotYet(NotFound):
    """다른 PC 에 있는데 아직 못 받은 브랜치."""


def _not_found(e):
    body = ui.alert("아직 못 받았다" if isinstance(e, _NotYet) else "찾지 못했다", str(e),
                    "그 PC 가 다시 닿으면 저절로 받는다." if isinstance(e, _NotYet) else "저장소 키·ref·경로를 확인하라.")
    return Resp(404, ui.page("코드", body, active="/code"))


def _single_ref(ref):
    ref = (ref or "").strip()
    if not gitlog.REV_RE.match(ref) or gitlog.split_range(ref):
        raise NotFound("허용되지 않는 ref: " + ref[:60])
    return ref


def _open_ref(spec, ref):
    """화면의 ref 이름이 오는 자리의 관문(이슈 #1374 결정 38) — `_single_ref` 를 지나면 그 값, 아니면
    그 저장소 ref 목록에 정확히 있는 이름(괄호 든 원격 `origin/for-kabangcard(SpringBoot3)` 같은)일 때만
    그 값이다. `_single_ref` 자체는 넓히지 않는다 — base·diff `a`·`b` 자리는 그것을 그대로 쓴다
    (`_changed_scope` 머리말의 `--output=<경로>` 사고 자리)."""
    ref = (ref or "").strip()
    try:
        return _single_ref(ref)
    except NotFound:
        if remotebranch.listed(spec, ref):
            return ref
        raise


def resolve_ref(repo_key, ref):
    """(spec, sha). 형식 검사(괄호 든 이름이면 목록 소속 대조 — `for-each-ref` 30초 메모) → rev-parse 1회."""
    spec = gitlog.repo_spec(repo_key)
    spec = dict(spec, key=repo_key)
    ref = _open_ref(spec, ref)
    return spec, gitlog.resolve(spec["path"], ref)


# 지워진 가지로 가는 파일 링크(이슈 #1324) — 이슈 로그·리포트가 워크트리 가지의 파일을 가리키는데,
# 머지 뒤 가지를 지우면 그 링크가 죽는다. 파일 화면만 base 가지의 같은 경로로 보낸다.
# 조각·지문 요청은 받는 쪽이 스크립트라 옮겨 주지 않는다(404 그대로 — wt.js 가 그 404 로 멈춘다).
GONE_REF_ACTIONS = ("blob", "raw", "preview", "log", "blame", "pick", "diff")
_GONE_DROP = ("gone", "wtfp", "wtre", "wtgone")


def _gone_ref(repo_key, ref, action, sub, q):
    """ref 가 형식은 맞는데 저장소에 없을 때 — base 가지에 같은 경로가 있으면 302(`gone=<옛 ref>`
    를 실어 `blob_head` 가 띠를 올린다), 없으면 404 와 base 변경 목록 링크. 옮길 자리가 아니면
    None 이고, 호출부가 원래 NotFound 를 다시 던진다."""
    if action not in GONE_REF_ACTIONS or _first(q, "wtfp") or _frag_kind(action, q):
        return None
    spec = config.merge_repo(repo_key)
    base = (spec or {}).get("base") or ""
    try:
        _single_ref(ref)
        p = norm_path(sub)
    except NotFound:
        return None
    if not base or base == ref or not p:
        return None
    rc, _out, _err = gitlog._run(spec["path"], "cat-file", "-e", f"{base}:{p}")
    if rc != 0:
        body = ui.alert("찾지 못했다", f"{ref} 는 지워졌고 {base} 에도 {p} 가 없다.",
                        "옮겨졌거나 지워진 파일이다.")
        changes = url(repo_key, base, "changes")
        body += (f'<div class="card"><a href="{ui.addr(ui.esc(changes))}">'
                 f'{ui.icon("difference")} {ui.esc(base)} 변경 목록</a></div>')
        return Resp(404, ui.page("코드", body, active="/code"))
    keep = {k: v for k, v in q.items() if k not in _GONE_DROP}
    return Resp(302, "", headers=(("Location", url(repo_key, base, action, p, gone=ref, **keep)),))


def get_snap(repo_key, sha):
    return codecache.snapshot(repo_key, sha)


def _first(q, key, default=""):
    return (q.get(key) or [default])[0]


# ── 탭(이슈 #717) ───────────────────────────────────────────────────────
#
# 열어 둔 파일 목록은 **주소에 산다**. 관제소의 기존 규율("URL 이 배치의 전부")과
# 같고, 링크 하나로 "이 파일 여덟 개를 열어 둔 상태"를 그대로 건넬 수 있다.
# 저장할 상태가 없으니 뒤로가기도 공짜다.
#
# 담는 그릇은 **반복 파라미터** `t=a&t=b` 다. 구분자 한 글자(`,`·`|`)를 쓰면 그
# 글자가 든 파일 이름에서 조용히 갈라진다 — 저장소에 실제로 있다.
_TABCTX = threading.local()


def _set_tabctx(repo_key="", ref="", tabs=()):
    """이 요청이 들고 있는 탭. `url()` 이 이 값을 보고 링크에 되싣는다.
    **요청 끝에 반드시 비운다** — ThreadingHTTPServer 는 스레드를 재사용해서,
    안 비우면 앞 요청의 탭이 다음 사람의 링크로 샌다(`ui.set_chrome` 과 같은 사정)."""
    _TABCTX.v = (repo_key, ref, tuple(tabs))


def _tabctx():
    return getattr(_TABCTX, "v", ("", "", ()))


_TOKEN = threading.local()


def _set_token(token=""):
    """바구니 자리(`_rail`)가 실을 토큰 — 요청 스레드 한정(스레드 재사용 때 안 샌다)."""
    _TOKEN.v = token or ""


def _token():
    return getattr(_TOKEN, "v", "")


def _tabs_param(q):
    """`t=` → 경로 목록(오래된 것부터). 정규화·중복 제거·상한을 여기 한 곳에서 친다.
    `norm_path` 를 거치므로 `..` 류는 여기서 죽는다 — 탭은 링크를 만들 뿐이지만
    **주소에 실려 남에게 건네지는** 값이라 입구에서 좁힌다."""
    out = []
    for p in (q.get("t") or []):
        try:
            p = norm_path(p)
        except NotFound:
            continue
        if p and p not in out:
            out.append(p)
    return out[-TABS_MAX:]


def _tabs_for(q, path):
    """현재 보고 있는 파일을 **맨 뒤로** 옮겨 붙인 탭 목록. 순서가 곧 LRU 라
    상한을 넘으면 앞(=가장 오래 안 본 것)이 떨어진다.

    상한이 둘인 이유: 개수(`TABS_MAX`)로는 긴 경로 여덟 개가 주소를 터뜨릴 수 있다.
    EdgeSquare 추적 파일 17,659개의 경로가 평균 84자·최장 224자다(spec §4.4)."""
    tabs = [p for p in _tabs_param(q) if p != path]
    if path:
        tabs.append(path)
    tabs = tabs[-TABS_MAX:]
    while len(tabs) > 1 and len(urllib.parse.urlencode([("t", p) for p in tabs])) > TABS_URL_BUDGET:
        tabs.pop(0)
    return tabs


# 조각 라우트의 뿌리 이름. **실패 응답도 이 모양이라야 한다** — 조각을 받는 쪽은
# `template.innerHTML` 에 넣고 `firstElementChild` 를 집으므로, 전체 문서를 내면
# 그걸 통째로 삼키고 `<meta>` 같은 걸 집어 조용히 빈 스왑이 된다. 목록이 한 곳에
# 있어야 조각이 늘 때 예외 갈래가 같이 안 늘어난다(리뷰 I-4: `hits` 만 특례였고
# `peek`·`diff?frag=1` 둘이 그 밖에 있었다).
FRAG_ROOT = {"peek": "peek", "diff": "diff-frag", "tree": "tree-frag", "trace": "trace", "band": "fileband", "late": "late-frag"}


def _frag_kind(action, q):
    """이 요청이 조각이면 그 갈래 이름, 페이지면 None. `diff`·`tree` 가 질의로 갈린다. 파일·diff 위 띠
    (`frag=band`, 이슈 #1374 결정 85)는 그 둘 어느 쪽이든 `band` 다."""
    if action in ("blob", "diff") and _first(q, "frag") == "band":
        return "band"
    if action == "blob" and _first(q, "frag") == "late":
        return "late"
    if action in ("hits", "peek", "trace"):
        return action
    if action in ("diff", "tree") and _first(q, "frag") == "1":
        return action
    if action == "wtdiff" and _first(q, "frag") == "1":
        return "diff"            # 같은 뿌리(`diff-frag`) — BLAME_JS 가 받는 모양이다
    return None


def _frag(kind, inner):
    return _hits_root(inner) if kind == "hits" else f'<div class="{FRAG_ROOT[kind]}">{inner}</div>'


def handle(raw_path, q, token=""):
    """console 진입점. **어떤 예외도 이 함수 밖으로 안 나간다**(핸들러 스레드를
    죽이지 않는다) — `NotFound` 만 404, 그 밖의 전부(`GitError`·`ValueError`·그
    무엇이든)는 200 으로 접는다. 조각 요청(`_frag_kind`)이면 **몸통이 조각**이다
    (AJAX 계약 — 위 `FRAG_ROOT` 주석이 이유의 SOT), 그 밖엔 전체 페이지로.

    **코드는 뜻대로 남긴다**: 못 찾은 것은 404, 그 밖의 결함은 200. 조각이라고
    404 를 200 으로 눕히지 않는다 — 눕히면 없는 경로와 깨진 조회가 한 값이 되고,
    받는 쪽 스크립트가 둘을 못 가른다. 대신 몸통을 조각 모양으로 내주므로 받는
    쪽은 그것을 그대로 끼워 **실패를 눈에 보이게** 할 수 있다.

    token: 바구니(이슈 #746) 이 콘솔 세션의 토큰 — `_rail` 이 보내기 폼에 심는다."""
    repo_key, ref, action, sub = parse(raw_path)
    _set_tabctx(repo_key, ref, _tabs_param(q))
    _set_token(token)
    wtread.page_waits(_carried(repo_key, ref))
    try:
        if not repo_key:
            return render_landing(q)
        if action and action not in ACTIONS:
            raise NotFound("없는 동작: " + action[:40])     # rev-parse 보다 먼저 — git 0회
        try:
            spec, sha = resolve_ref(repo_key, ref)
        except NotFound as e:
            moved = _brought(repo_key, ref, action, sub, q) or _gone_ref(repo_key, ref, action, sub, q)
            if moved is None:
                if whys := [*wtread.far_trees().lost.values()]:
                    raise NotFound(f"{e} — 다른 PC 에 있는지는 모른다: {' · '.join(whys)}") from None
                raise
            return moved
        if not action:
            return render_search(spec, ref, sha, q)
        if action == "hits":
            return render_hits(spec, ref, sha, q)
        if action == "changes":
            # git 만 쓴다 — `_dispatch_file` 앞이라야 처음 여는 브랜치가 「스냅샷
            # 준비 중」 없이 바로 변경 목록으로 선다(IDE 형 진입점, 이슈 #695 M).
            return render_changes(spec, ref, _meet(spec, ref, sha, q, card=True), q)
        if action in ("blob", "diff") and _first(q, "frag") == "band":
            # 큰 범위의 앞·다음 띠(이슈 #1374 결정 85) — git 만 쓴다, 스냅샷을 안 기다린다.
            return _band_frag(spec, ref, action, sub, q)
        if action == "blob" and _first(q, "wtfp"):
            # 자동 갱신 지문(이슈 #746 Task 7) — `_dispatch_file` 앞이라야 스냅샷
            # 「준비 중」을 안 기다린다(`_wt_fp` 머리말). git 만 쓴다.
            return _wt_fp(spec, ref, sub, q)
        if action in _WORK_ACTIONS:
            sha = _meet(spec, ref, sha, q)
        return _dispatch_file(spec, ref, sha, action, sub, q)   # Task 4·5 가 채운다
    except NotFound as e:
        kind = _frag_kind(action, q)
        if kind:
            return Resp(404, _frag(kind, ui.alert("찾지 못했다", str(e))))
        return _not_found(e)
    except Exception as e:  # noqa: BLE001 — GitError 도 그 밖의 결함도 페이지로
        kind = _frag_kind(action, q)
        if kind == "late":                   # 단추를 풀지 않게 까닭을 단다(`web/codelate.js`)
            return Resp(200, _late_failed(str(e) or e.__class__.__name__))
        if kind:
            return Resp(200, _frag(kind, ui.alert("검색 실패", str(e) or e.__class__.__name__)))
        return Resp(200, _page(f"조회 실패: {e}"))
    finally:
        _set_tabctx()                        # 스레드 재사용 — 다음 요청으로 안 샌다
        _set_token()
        wtread.page_waits(None)
        _FAR.v = None


def _pending_body(spec, ref, action, sub, q, snap):
    """추적 조각의 「스냅샷 준비 중」 안내 — 푼 판의 색인이 있어야 답하는 자리는 추적 하나다(그 밖은 `codecache.glance`).

    잠금 나이가 시한(`CODE_PENDING_DEADLINE_SEC`)을 넘으면 멈춘 생성이나 죽은 콘솔이 남긴 잠금일 수 있다(이슈 #1329) —
    이유 한 줄과 사람이 고르는 길 둘(다시 시도 · 변경 목록)을 낸다."""
    age = max(0, int(time.time() - snap.since))
    if age <= config.CODE_PENDING_DEADLINE_SEC:
        return ui.alert("스냅샷 준비 중", f"{ref} 를 처음 여는 중이다(1~3초).", "잠시 뒤 다시 눌러라.")
    left = max(0, config.CODE_LOCK_STALE_SEC - age)
    retry = url(spec["key"], ref, action, sub, **{k: v for k, v in q.items() if k != "frag"})
    body = ui.alert(
        "스냅샷 준비가 오래 걸린다",
        f"다른 요청이 {age}초째 {ref} 스냅샷을 만들고 있다 — git archive 가 멈췄거나 콘솔이 "
        f"만들다 죽어 잠금이 남았을 수 있다. " + (f"남은 잠금은 {left // 60}분 {left % 60}초 뒤 풀린다."
                                               if left else "남은 잠금은 다음 열기 때 풀린다."),
        "")
    body += (f'<p class="pagenav"><a class="btn sm" href="{ui.addr(ui.esc(retry))}">다시 시도</a>'
             f'<a class="btn sm" href="{ui.addr(ui.esc(url(spec["key"], ref, "changes")))}">변경 목록으로</a></p>')
    return body


def _open_snap(repo_key, sha):
    """파일 화면이 읽는 판 — 푼 판이 없으면 얇은 판으로 바로 그리고 푸는 일은 뒤에 맡긴다(이슈 #20668)."""
    snap = codecache.glance(repo_key, sha)
    if snap.light:
        codecache.build_soon(repo_key, sha)
    return snap


def _dispatch_file(spec, ref, sha, action, sub, q):
    if action == "trace":
        # 추적만 심볼 색인과 푼 파일을 훑는다 — 없으면 이 요청이 풀고, 다른 쪽이 푸는 중이면 그렇다고 말한다.
        snap = get_snap(spec["key"], sha)
        if isinstance(snap, codecache.Pending):
            return Resp(200, _frag("trace", _pending_body(spec, ref, action, sub, q, snap)))
    elif _frag_kind(action, q) == "late" and codecache.build_error(spec["key"], sha):
        snap = codecache.glance(spec["key"], sha)       # 진 까닭을 읽으러 왔다 — 다시 풀면 까닭이 지워진다
    else:
        snap = _open_snap(spec["key"], sha)
    if action == "tree":
        try:
            d = check_dir(snap, sub)
            wtv = None
        except NotFound:
            # 새 파일만 든 새 폴더(#746 Task 6) — 레일이 펼치려 조각을 부른다.
            # 작업 트리 모드에서만. 형식 검사가 먼저다(M7 재리뷰와 같은 이유) —
            # `norm_path` 는 git 0회, `_wt_pair` 는 브랜치맵·`livediff.changes`
            # 등 git 여러 번이라 순서가 바뀌면 400 감인 경로도 그 비용을 다 치른다.
            d = norm_path(sub)
            if not d:
                raise
            _wt, wtv, wt_err = _wt_pair(spec, ref, snap, q)
            # 새 폴더 판정은 `wtv.new_files`(변경 집합) 안의 경로만 본다 — gitignore
            # 된 폴더·파일은 `livediff.changes`(→ `git status`) 가 애초에 안 내
            # `new_files` 에 없으므로 여기서도 404 다(보안 — 관문을 새로 뚫지 않는다).
            if wtv is None or not any(f.startswith(d + "/") for f in wtv.new_files):
                if wt_err:
                    raise NotFound(f"{d[:60]} — 작업 트리 조회 실패라 새 폴더인지 "
                                   f"못 가렸다: {wt_err}")
                raise
        return render_tree(spec, ref, sha, snap, d, q, wtv=wtv)
    if action == "diff":
        # diff 는 a/b 두 임의 sha 를 비교한다 — 그 경로가 *현재* ref(sha) 의
        # 스냅샷에 있어야 할 이유가 없다(리네임·삭제 이후 ref 에서도 옛 경로를
        # 비교할 수 있어야 한다). 형식 검증(norm_path)만 거친다 — 실존 여부는
        # git diff 자체가 판정한다(없으면 그냥 빈 diff). 단 **빈 경로는 막는다**
        # — 비우면 pathspec `':(literal)'` 이 빈 문자열이 되어 git diff 가
        # 저장소 전체로 퍼진다(독립 리뷰 실측: 200 + 파일 귀속 없는 전체 hunk).
        p = norm_path(sub)
        if not p:
            raise NotFound("경로가 없다")
        _set_tabctx(spec["key"], ref, _tabs_for(q, p))
        return render_diff(spec, ref, sha, snap, p, q)
    if action == "wtdiff":
        # 작업 트리 diff(이슈 #746 판 2) — 이 판 전체(갈림점 대비) 변경 집합
        # (`wtv.all.by_path`) 안의 경로만 연다. `_wt_pair` 가 재료와 실패 사유를
        # 한 곳에서 낸다(P17a) — 신규 파일 갈래(위)와 같은 패턴.
        p = norm_path(sub)
        _wt, wtv, wt_err = _wt_pair(spec, ref, snap, q)
        if not p or wtv is None or p not in wtv.all.by_path:
            if wt_err:
                raise NotFound(f"{p[:60]} — 작업 트리 조회 실패라 변경인지 못 가렸다: {wt_err}")
            raise NotFound("작업 트리 변경이 아니다")
        _set_tabctx(spec["key"], ref, _tabs_for(q, p))
        return render_wtdiff(spec, ref, sha, snap, p, q, wtv)
    wtv, wt_err = None, ""
    try:
        path = check_file(snap, sub)
    except NotFound:
        # 작업 트리에만 있는 새 파일(#746) — blob·raw 만, 그 브랜치 변경 집합 안의 것만 연다.
        # 기록·blame·문자열 기록은 커밋 기준이라 새 파일엔 없다(404 가 맞다).
        # 추적(이슈 #749)도 연다 — 그 경로의 파일을 읽지 않고(색인·스냅샷 검색만) 「보고
        # 있는 파일 먼저」의 기준으로만 쓴다. 커밋 전 새 파일에서 d 가 404 로 서지 않게.
        if action not in ("blob", "raw", "trace"):
            raise
        # 형식 검사가 먼저다(M7 재리뷰) — `norm_path` 는 git 0회. `_wt_pair` 는
        # 브랜치맵·`livediff.changes` 등 git 여러 번이라, 순서가 바뀌면 애초에
        # 400 감인 경로(`../x` 류)도 그 비용을 다 치른 뒤에야 걸러진다(모듈
        # 머리말 "규칙 밖이면 git 도 rg 도 안 부른다" 위반).
        path = norm_path(sub)
        _wt, wtv, wt_err = _wt_pair(spec, ref, snap, q)
        if wtv is None or path not in wtv.new_files:
            if wt_err:
                # I3 잔여(재리뷰) — `wt_err` 가 있으면(`_wt_view` 실패) 신규 파일인지
                # 조차 못 가린 것이다 — 맨 "그 ref 에 없는 경로"(원래 `check_file`
                # 의 NotFound)로 그냥 다시 던지면 이유가 사라진다.
                raise NotFound(f"{path[:60]} — 작업 트리 조회 실패라 신규 파일인지 "
                               f"못 가렸다: {wt_err}")
            raise
    # ↑ 이 줄 **뒤**여야 한다 — peek 도 blob 과 같은 경로 관문(스냅샷 `.files` 안
    # 이거나, 작업 트리 모드의 그 브랜치 변경 집합 안)을 물려받는다. 앞으로
    # 옮기면 조각 라우트만 doc root 밖으로 열린다.
    _set_tabctx(spec["key"], ref, _tabs_for(q, path))
    if action == "peek":
        return render_peek(spec, ref, sha, snap, path, q)
    if action == "trace":
        return render_trace(spec, ref, sha, snap, path, q)
    if action == "blob" and _first(q, "frag") == "late":
        return render_late(spec, ref, sha, snap, path)
    if action == "blob":
        return render_blob(spec, ref, sha, snap, path, q, wtv=wtv)
    if action == "raw":
        return render_raw(spec, ref, sha, snap, path, q=q, wtv=wtv)
    if action == "preview":
        return render_preview(spec, ref, sha, snap, path)
    return _dispatch_git(spec, ref, sha, snap, action, path, q)     # Task 5


def _dispatch_git(spec, ref, sha, snap, action, path, q):
    # "diff" 는 없다 — _dispatch_file 이 그 앞에서 가로채(빈 경로 거부 +
    # norm_path 완화가 필요해서다) 여기엔 절대 안 닿는다. 시그니처는 유지한다.
    if action == "log":
        return render_log(spec, ref, sha, snap, path, q)
    if action == "blame":
        return render_blame(spec, ref, sha, snap, path, q)
    if action == "annot":
        return render_annot(spec, ref, sha, snap, path, q)
    if action == "pick":
        return render_pick(spec, ref, sha, snap, path, q)
    raise NotFound("없는 동작: " + action)


def _commit_rows(spec, ref, path, raw):
    """기록·문자열 기록이 함께 쓰는 행 생성기.

    **첫 diff 링크는 blame 띠와 같은 뜻이다**(`a=<sha>^`, `b=<sha>` — 그 커밋이
    이 파일에 한 변경). 종전엔 `a=<sha>` 뿐이라 `render_diff` 가 `b` 를 현재 ref
    HEAD 로 채워 **누적분**이 나갔고, 목록을 읽어 내려가는 사람이 "이 커밋이 뭘
    바꿨나"에 한 번에 닿을 수 없었다(spec §1.3 — 전 기간 이력 훑기 3건이 3건 모두
    되짚기). `data-diff` 는 같은 목적지의 조각판이고 `ui.BLAME_JS` 가 그 자리에
    펼친다 — `href` 는 진짜 링크로 남겨 스크립트가 죽어도 이동으로 산다.

    **「현재와 diff」를 없애지 않는다**: "이 시점 이후로 뭐가 달라졌나"는 실제로
    있는 질문이라 둘째 링크로 남긴다(spec §4.5).
    """
    key = spec["key"]
    rows = []
    for line in raw.splitlines():
        parts = line.split("\x1f")
        if len(parts) < 5:
            continue
        full, short, author, when, subject = parts[:5]
        own = url(key, ref, "diff", path, a=f"{full}^", b=full)
        own_frag = url(key, ref, "diff", path, a=f"{full}^", b=full, frag="1")
        rows.append(
            f'<div class="row"><div class="row-main"><div class="row-name">'
            f'<a href="{ui.addr(ui.esc(url(key, full, "blob", path)))}">{ui.esc(subject)}</a></div>'
            f'<div class="row-detail"><a href="{ui.base()}/git/{ui.esc(key)}/{ui.esc(full)}"><code>{ui.esc(short)}</code></a>'
            f' · {ui.esc(author)} · {ui.ts(when)} · '
            f'<a class="cdiff" href="{ui.addr(ui.esc(own))}" data-diff="{ui.addr(ui.esc(own_frag))}">이 커밋 diff</a>'
            f' · <a href="{ui.addr(ui.esc(url(key, ref, "diff", path, a=full)))}">현재와 diff</a>'
            f'</div></div></div>')
    return rows


def _file_page(spec, ref, sha, snap, path, q, title, inner, data=None, action="blob", keep=None, wtv=None,
               current=None):
    # diff 는 a/b 임의 sha 를 비교하므로 path 가 *현재* ref(sha) 에 없을 수
    # 있다(리네임·삭제 이후) — 그 경우 머리글은 "0 B"(빈 파일과 구분 안 됨)
    # 대신 size=None 을 넘겨 blob_head 가 "이 시점엔 없음" 을 보이게 한다
    # (page 자체를 404 로 죽이지 않는다 — 실제 비교는 render_diff 가 이미 끝냈다).
    # `data`: 호출자가 이미 읽은 블롭 — blame 이 줄 수 판정에 읽은 바이트를 넘겨
    # 같은 파일을 두 번 읽지 않는다(위생 7).
    # `action`·`keep`: 이 화면 자신이 어디인지(`log`·`blame`·`pick`·`diff`) 와
    # 그 상태(`follow=`·`s=`·`a=`/`b=`) — 다른 탭을 닫는 링크가 이 화면에
    # 그대로 남게 `_tabstrip` 에 그대로 넘긴다(최종 리뷰 I-3).
    # `current`(#747) — 파일 머리의 어느 손잡이를 켤지. 기본은 `action` 이고 diff 만 따로
    # 넘긴다(`_diff_title`): 「직전 diff」는 기본값 화면일 때만 켜진다 — 행의 「이 커밋 diff」·
    # 「현재와 diff」·손 입력으로 연 비교까지 켜면 머리가 거짓말을 한다.
    # `wtv`(이슈 #746 판 2, P27) — `render_wtdiff` 만 넘긴다. 그 화면은 지금
    # 디스크(작업 트리) 대비 diff 라 레일·머리도 작업 트리 모드로 서야 한다.
    # 미커밋 파일(`path in wtv.unc`)은 크기·줄수도 디스크에서 잰다(`_load_work`)
    # — 안 그러면 스냅샷 크기를 "지금" 인 척 보인다. `chip=False`(자동 갱신
    # 광고)는 이 화면에 wt.js 가 안 붙어서다(diff 페이지엔 갱신할 코드 카드가
    # 없다) — `wtv=None` 인 나머지 호출(log·blame·pick·diff)엔 영향이 없다
    # (그 갈래는 `wtv is not None` 검사를 아예 안 타므로 무관하다).
    # `is_new`(재리뷰 Important 2) — `wtv` 가 있을 때만 스냅샷 소속을 잰다. 무조건
    # 재면 `diff` 화면(리네임·삭제 이후 옛 경로 비교 — `wtv` 없이도 스냅샷 밖일 수
    # 있다)의 기존 동작(기록·blame·문자열 기록·diff 링크가 서던 것)이 조용히 바뀐다 —
    # 그 넷은 원래 `is_new` 개념이 없던 화면이다. `wtv` 가 있는 호출(`render_wtdiff`
    # 뿐이다)만 새로 계산해, 스냅샷에 없는(신규·미추적) 경로에서 404 로 이어지는
    # 다섯 링크(기록·blame·문자열 기록·직전 diff·「커밋본 보기」)를 blob_head 가 뺀다
    # (P19·I4 — Task 4 가 이미 닫은 결함 부류가 이 새 화면에서 되살아났었다).
    # `kind`(#760 G4-13) — 이미지·이진이면 하위 화면(기록·직전 diff) 머리도 블롭 머리처럼
    # 글자 파일 전용 손잡이를 뺀다. 이미 읽은 머리 바이트로 가른다(추가 읽기 없음).
    size, nlines, kind = None, 0, None
    is_new = wtv is not None and path not in snap.fileset
    try:
        if wtv is not None and path in wtv.unc:
            _kind, wsize, wdata, why, _cut = _load_work(wtv, path)
            if not why:
                size, nlines, kind = wsize, wdata.decode("utf-8", "replace").count("\n"), _kind
        else:
            if data is None:
                data = read_blob(spec, snap, sha, path)
            text = data.decode("utf-8", "replace")
            size, nlines = len(data), text.count("\n")
            kind = viewer_kind(path, data[:BLOB_SNIFF_BYTES])
    except NotFound:
        pass
    # 원격 브랜치 비교 범위(이슈 #1374 결정 36·85) — diff 화면은 위 띠(앞·다음은 diff 끼리), 넷 모두 레일 표식.
    rng = _range_of(spec, ref, q) if wtv is None else None
    band = _band_card(spec, ref, sha, rng, path, "diff") if rng and action == "diff" else ""
    head = blob_head(spec, ref, sha, path, size, nlines, q, current=action if current is None else current,
                     wtv=wtv, chip=False, is_new=is_new, kind=kind, rng=rng)
    return Resp(200, ui.page(title, _rail(spec, ref, sha, snap, path, q, wtv=wtv, rng=rng)
                             + _tabstrip(spec, ref, path, action=action, subpath=path, **(keep or {}))
                             + band + head + inner,
                             active="/code", subtitle=f'{spec["label"]} · {ref} · {path.rsplit("/", 1)[-1]}',
                             acts=file_acts(head)))


# 파일 git 네 화면(기록·blame·문자열 기록·diff)의 본문 꼴(#747 — #717 판 3). 큰 제목과 카드 제목은
# 파일 머리 손잡이(`blob_head`)와 **같은 이름**이고, 조작은 네 화면 모두 같은 자리·같은 순서다:
# [입력 줄(문자열 기록·diff 만) — 카드 위] → [카드 머리 = 화면 이름 + 개수 알약(목록 화면만)] →
# [안내 줄 = 옵션 칩 · 안내 문장] → 본문. 종전엔 화면마다 달랐다(영어 제목 history · 폼 아래 카드
# 밖 안내 · 체크박스 줄이 곧 머리 · 제목 없는 diff 카드).
ROW_GUIDE = "「이 커밋 diff」를 누르면 그 자리에서 펼친다 · 행을 누르면 그 시점 파일, sha 는 커밋"


def _screen_card(title, body, guide="", count="", opt="", cls=""):
    """네 화면 공용 카드. `guide` 는 HTML 이다(링크·`<b>` 를 싣는다 — 값은 호출자가 이스케이프한다).
    `opt` 는 안내 줄 맨 앞의 옵션 칩, `count` 는 목록 화면(기록·문자열 기록)의 개수 알약."""
    pill = ui.pill("idle", count) if count else ""
    line = f'<p class="meta cguide">{opt}<span>{guide}</span></p>' if guide or opt else ""
    return (f'<div class="card{" " + cls if cls else ""}"><div class="card-head">'
            f'<span class="card-title">{ui.esc(title)}</span>{pill}</div>{line}{body}</div>')


def _follow_chip(href, on):
    """「옛 이름까지」(`git log --follow`) 켬/끔 — 기록·문자열 기록이 **같은 자리**(안내 줄 맨 앞)에
    같은 칩으로 쓴다. 켜짐은 글자가 아니라 칩 색(`.chip.on` — `_nav_chips` 와 같은 부품)과
    `aria-label`(켜짐·꺼짐)로 말한다 — 이동 링크라 `role="button"`·`aria-pressed` 는 안 쓴다(Space 로
    안 눌리는 「단추」가 된다, 머지 전 리뷰). 종전 「리네임 추적」/「리네임 추적 끄기」는 누를 때마다 이름이 바뀌어
    지금 켜졌는지를 글자로 역산해야 했다. 「추적」은 코드 추적(#749)에 비워 둔 말이다(747.2)."""
    tip = ("켜짐 — 리네임 전 옛 경로의 커밋까지 본다(git log --follow). 누르면 끈다" if on
           else "리네임 전 옛 경로의 커밋까지 본다(git log --follow)")
    return (f'<a class="chip{" on" if on else ""}" href="{ui.addr(ui.esc(href))}" '
            f'aria-label="옛 이름까지 ({"켜짐" if on else "꺼짐"})" title="{tip}">옛 이름까지</a>')


def render_log(spec, ref, sha, snap, path, q):
    follow = _first(q, "follow") == "1"
    args = ["log", "-n", str(LOG_MAX + 1), f"--format={gitlog._LIST_FMT}"]
    if follow:
        args.append("--follow")
    raw = gitlog._git(spec["path"], *args, sha, "--", f":(literal){path}")
    rows = _commit_rows(spec, ref, path, raw)
    more = len(rows) > LOG_MAX
    rows = rows[:LOG_MAX]
    chip = _follow_chip(url(spec["key"], ref, "log", path, follow="" if follow else "1"), follow)
    inner = (_screen_card("기록", f'<div class="rows">{"".join(rows)}</div>'
                          + (f'<p class="meta">상한 {LOG_MAX}까지 표시.</p>' if more else ""),
                          guide=ROW_GUIDE, count=f"{len(rows)}+" if more else str(len(rows)), opt=chip)
             + f'<script>{ui.BLAME_JS}</script>')
    return _file_page(spec, ref, sha, snap, path, q, "기록", inner,
                      action="log", keep={"follow": "1"} if follow else {})


def parse_blame(porcelain):
    """`--line-porcelain` → [(sha, author, YYYY-MM-DD, line, 원본 줄 번호, 커밋 제목)]. 줄마다 헤더가
    반복된다. 원본 줄 번호는 헤더 둘째 칸 — **그 커밋 판에서 이 줄의 자리**(= 그 커밋 diff 의 b 쪽
    줄)라, 줄 blame 이 누른 줄 둘레만 diff 를 잘라 보일 때 쓴다(#717 16회차). 앞 네 칸 자리는 그대로다."""
    rows, cur = [], {}
    for line in porcelain.split("\n"):
        if line.startswith("\t"):
            t = cur.get("author-time", "")
            date = (datetime.datetime.fromtimestamp(int(t)).strftime("%Y-%m-%d")
                    if t.isdecimal() else "")
            rows.append((cur.get("sha", ""), cur.get("author", ""), date, line[1:].rstrip("\r"),
                         cur.get("orig", ""), cur.get("summary", "")))
            cur = {}
            continue
        head, _sep, val = line.partition(" ")
        if len(head) == 40 and all(c in "0123456789abcdef" for c in head):
            cur = {"sha": head, "orig": val.split(" ", 1)[0]}
        elif head:
            cur[head] = val
    return rows


def _blame_bands(key, ref, path, rows):
    """blame 행 → [(띠 HTML, 줄 글자)]. 커밋이 바뀌는 첫 줄만 글자가 있는 띠, 이어지는 줄은
    빈 띠(자리를 지킨다). blame 페이지와 블롭의 줄 blame(`annot`)이 **같은 띠**를 쓴다.

    띠 글자는 날짜·작성자뿐이다(#717 16회차 — sha 까지 실으면 좁은 띠에서 날짜가 잘렸다). sha 와
    커밋 제목은 `title`(마우스를 올리면 뜬다), 본문까지는 띠를 눌러 여는 diff 머리에 있다.
    **띠마다 `data-o`**(그 커밋 판에서 이 줄의 자리) — 이어지는 줄의 빈 띠를 눌러도 ui.BLAME_JS 가
    앞 줄의 첫 띠에서 목적지를 빌리고 `at=` 로 이 줄 둘레만 연다."""
    out, prev = [], None
    for csha, author, date, text, orig, summary in rows:
        o = orig if orig.isdecimal() else ""
        if csha != prev:
            # 그 커밋의 **이 파일** diff 로(spec D8 E). `<sha>^` 가 루트 커밋의 부모면
            # render_diff 의 _resolve_a 가 빈 트리 대비로 받는다. 커밋 전체는 diff 머리의 링크.
            # `href` 는 **진짜 링크로 남긴다** — `data-diff`(같은 목적지의 조각판)를
            # ui.BLAME_JS 가 그 자리에 펼치지만, 스크립트가 죽으면 이 주소로 이동한다.
            tip = f"{csha[:7]} · {author} · {date}" + (f"\n{summary}" if summary else "")
            band = (f'<a class="bl" href="{ui.addr(ui.esc(url(key, ref, "diff", path, a=f"{csha}^", b=csha)))}" '
                    f'data-diff="{ui.addr(ui.esc(url(key, ref, "diff", path, a=f"{csha}^", b=csha, frag="1")))}" '
                    f'data-o="{o}" title="{ui.esc(tip)}">{date[2:]} {ui.esc(author)}</a>')
            prev = csha
        else:
            band = f'<span class="bl" data-o="{o}"></span>'
        out.append((band, text))
    return out


def _line_count(data):
    """`git blame` 이 세는 줄 수 — 끝 줄에 개행이 없어도 한 줄이다(`-L` 이 끝을 넘으면 git 이 실패한다)."""
    return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)


def _blame_span(q, total):
    """`from`·`to`(1부터, 양끝 포함) → 실제로 낼 구간. 비었거나 숫자가 아니면 첫 구간이고,
    한 번에 `BLAME_CHUNK_LINES` 줄을 넘기지 않는다(전체를 한 번에 달라는 요청도 첫 구간만 받는다)."""
    def num(key, default):
        try:
            return int(_first(q, key) or default)
        except ValueError:
            return default
    frm = max(1, min(num("from", 1), max(total, 1)))
    to = min(num("to", frm + BLAME_CHUNK_LINES - 1), frm + BLAME_CHUNK_LINES - 1, total)
    return frm, max(to, frm - 1)


def _blame_range(spec, ref, sha, path, frm, to, seam=True):
    """[frm, to] 줄의 (띠 HTML, 줄 글자) 목록과 **앞 줄의 머리 띠**(`lead`, 첫 구간이면 빈 문자열).

    한 줄 앞(`frm-1`)부터 받는다 — 띠는 커밋이 바뀌는 줄에만 글자를 다는데(`_blame_bands`), 구간
    첫 줄이 앞 구간과 같은 커밋이면 빈 띠여야 전체 blame 과 같은 모양이 된다. 그 앞 줄의 띠는 늘
    글자 띠라(목록 첫 행) `lead` 로 함께 낸다 — 앞 구간을 아직 안 받은 화면이 구간 첫 줄에 커밋을
    달 때 쓴다(ANNOT_JS 의 이음새). `seam=False` 면 앞 줄 없이 받아 첫 줄이 늘 글자 띠다 — 쪽마다
    따로 보는 blame 페이지가 그렇다."""
    if to < frm:
        return [], ""
    lo = max(1, frm - 1) if seam else frm
    raw = gitlog._git(spec["path"], "blame", "--line-porcelain", "-L", f"{lo},{to}", sha, "--", path)
    pairs = _blame_bands(spec["key"], ref, path, parse_blame(raw))
    return pairs[frm - lo:], (pairs[0][0] if lo < frm and pairs else "")


def render_annot(spec, ref, sha, snap, path, q):
    """블롭 화면의 **줄 blame**(#717 눈 게이트 11차 — IntelliJ Annotate). 구간(`from`·`to`)의 띠
    HTML 을 JSON 으로 낸다 — `{"from", "to", "total", "bands", "lead"}`(`bands[i]` = `from+i` 번째
    줄). `ui.ANNOT_JS` 가 보이는 줄의 구간만 받아 줄 번호 앞에 끼운다(#954 — 종전엔 파일 전체를 한
    번에 받아 5,000줄 상한을 두었다). 페이지에 미리 실으면 안 켜는 사람도 blame 을 치른다."""
    total = _line_count(read_blob(spec, snap, sha, path))
    frm, to = _blame_span(q, total)
    pairs, lead = _blame_range(spec, ref, sha, path, frm, to)
    body = {"from": frm, "to": to, "total": total, "bands": [band for band, _text in pairs], "lead": lead}
    return Resp(200, json.dumps(body, ensure_ascii=False), "application/json; charset=utf-8")


# blame 스위치의 글자 전환(#760 G5-6) — 꺼져 있으면 「커밋 띠 보기」, 켜면 「커밋 띠 끄기」.
# JS 없이 체크박스 상태만 본다. blame 화면에만 싣는다(이 이름을 쓰는 자리가 여기뿐이다).
_BLAME_TGL_CSS = (".blame>.fh .fh-on{display:none}"
                  ".blame>.tgl:checked+.fh .fh-on{display:inline}"
                  ".blame>.tgl:checked+.fh .fh-off{display:none}")


def _blame_nav(spec, ref, path, frm, to, total, keep):
    """blame 페이지의 구간 이동 줄 — 앞·뒤 구간 링크와 지금 자리. 구간이 하나뿐이면 빈 문자열.
    `keep` 은 쪽을 넘어도 이어 갈 질의(미커밋 파일의 커밋본 보기 `wt=0`)."""
    if total <= BLAME_CHUNK_LINES:
        return ""
    key, n = spec["key"], BLAME_CHUNK_LINES
    prev = (f'<a href="{ui.addr(ui.esc(url(key, ref, "blame", path, **keep, **{"from": str(max(1, frm - n))})))}">'
            f'← 앞 {n:,}줄</a>' if frm > 1 else "")
    nxt = (f'<a href="{ui.addr(ui.esc(url(key, ref, "blame", path, **keep, **{"from": str(to + 1)})))}">다음 {n:,}줄 →</a>'
           if to < total else "")
    here = f"<span>{frm:,}–{to:,} / {total:,}줄</span>"
    return f'<p class="meta bnav">{" · ".join(x for x in (prev, here, nxt) if x)}</p>'


def render_blame(spec, ref, sha, snap, path, q):
    """blame 페이지 — 한 쪽에 한 구간(`from`, `BLAME_CHUNK_LINES` 줄)만 싣고 앞·뒤 구간 링크를 단다
    (#954 — 종전 5,000줄 상한 대신). 줄 id 는 파일 줄 번호 그대로(`L<n>`)라 `#L<n>` 이 그 쪽에서 먹는다."""
    data = read_blob(spec, snap, sha, path)
    total = _line_count(data)
    frm, to = _blame_span(q, total)
    out = []
    for i, (band, text) in enumerate(_blame_range(spec, ref, sha, path, frm, to, seam=False)[0], frm):
        out.append(f'<div class="l" id="L{i}">{band}<span class="ln">{i}</span>{html.escape(text)}</div>')
    nav = _blame_nav(spec, ref, path, frm, to, total, {"wt": "0"} if _first(q, "wt") == "0" else {})
    # 띠는 701px 이상에선 늘 보이고(#747 — 종전엔 체크박스를 눌러야 떠서 blame 화면이 파일
    # 보기와 같은 빈 코드로 떴다) 폰에서만 체크박스가 켠다(`ui.CSS` 의 `.blame` 절). 체크박스는
    # `.code` 의 앞 형제여야 `:checked ~ .code` 가 먹는다 — 안내 줄 안으로 옮기지 마라.
    # 스위치는 칩이다(#760 G5-6) — 평문 글줄은 터치에서 누를 수 있는지도, 켜졌는지도 안 보였다.
    # 켜짐 색은 `ui.CSS` 의 `.blame>.tgl:checked+.fh`, 글자 전환(보기↔끄기)은 아래 `_BLAME_TGL_CSS`.
    # 라벨은 체크박스 **바로 뒤**여야 `+` 가 먹는다 — 사이에 무엇도 끼우지 마라.
    inner = (_screen_card("blame", '<input type="checkbox" class="tgl" id="blametog">'
                                   '<label class="fh chip" for="blametog"><span class="fh-off">커밋 띠 보기</span>'
                                   '<span class="fh-on">커밋 띠 끄기</span></label>'
                                   f'{nav}<div class="code">{ui.as_written("".join(out))}</div>{nav}',
                          # 마우스 마디는 터치에서 숨긴다(`.fine-only`, #760 G5-15) — 폰엔 hover 가 없다.
                          guide="띠를 누르면 그 커밋의 이 파일 diff 를 그 자리에서 펼친다"
                                '<span class="fine-only"> · 띠에 마우스를 올리면 sha·커밋 제목</span>',
                          cls="blame")
             + f'<style>{_BLAME_TGL_CSS}</style><script>{ui.BLAME_JS}</script>')
    return _file_page(spec, ref, sha, snap, path, q, "blame", inner, data=data, action="blame")


def render_pick(spec, ref, sha, snap, path, q):
    s = _first(q, "s")
    key = spec["key"]
    follow = _first(q, "follow") == "1"
    # 「옛 이름까지」 칩 — 기록(`render_log`)과 같은 칩·같은 자리. `-S` 는 리네임을 못
    # 건너 옛 이름 시절의 도입 커밋을 놓치므로 이 옵션의 화면 입구가 있어야
    # 한다(위생 4 — 계약은 docs/console-screens.md·#341 spec 라우트 표).
    chip = _follow_chip(url(key, ref, "pick", path, s=s, follow="" if follow else "1"), follow)
    form = (f'<form class="codebar pickbar" method="get" action="{ui.addr(ui.esc(url(key, ref, "pick", path)))}">'
            f'<input type="search" name="s" value="{ui.esc(s)}" maxlength="{codecache.Q_MAX}" '
            f'placeholder="이 문자열이 언제 들어오고 나갔나" autocomplete="off">'
            + ('<input type="hidden" name="follow" value="1">' if follow else "")
            + _tab_hidden()
            + f'<button type="submit" class="btn" aria-label="찾기">{ui.icon("search")}</button></form>')
    what = "git log -S — 이 문자열의 <b>개수가 바뀐</b> 커밋만(도입·삭제), 파일 안 이동은 안 잡힌다"
    if not s.strip() or len(s) > codecache.Q_MAX:
        why = (f"검색어가 너무 길다({len(s):,}자 > {codecache.Q_MAX}자)" if len(s) > codecache.Q_MAX
               else "찾을 문자열을 넣으면 그 문자열을 넣거나 뺀 커밋이 뜬다")
        inner = form + _screen_card("문자열 기록", ui.empty(why), guide=what, opt=chip)
        return _file_page(spec, ref, sha, snap, path, q, "문자열 기록", inner, action="pick", keep={"s": s})
    args = ["log", "-n", str(PICK_MAX + 1), f"--format={gitlog._LIST_FMT}", f"-S{s}"]
    if follow:
        args.append("--follow")
    raw = gitlog._git(spec["path"], *args, sha, "--", f":(literal){path}")
    rows = _commit_rows(spec, ref, path, raw)
    more = len(rows) > PICK_MAX
    rows = rows[:PICK_MAX]
    # 카드 제목은 화면 이름이다(#747) — 찾은 문자열은 위 입력 줄(붙박이)에 그대로 있다.
    inner = (form + _screen_card("문자열 기록",
                                 f'<div class="rows">{"".join(rows)}</div>' if rows
                                 else ui.empty("이 문자열을 넣거나 뺀 커밋이 없다"),
                                 guide=what + (f" · {ROW_GUIDE}" if rows else ""),
                                 count=f"{len(rows)}+" if more else str(len(rows)), opt=chip)
             + (f'<script>{ui.BLAME_JS}</script>' if rows else ""))
    return _file_page(spec, ref, sha, snap, path, q, "문자열 기록", inner, action="pick", keep={"s": s})


def _touching_commits(spec, sha, path):
    """`sha` 에서 닿는, 이 경로를 건드린 커밋 두 개(최신 순, 전체 sha). 리네임은
    안 따른다 — 기록의 기본값(「옛 이름까지」 끔)과 같다. 0·1·2 개."""
    raw = gitlog._git(spec["path"], "log", "-n", "2", "--format=%H", sha, "--", f":(literal){path}")
    return raw.split()


DIFF_CONTEXT_CHOICES = ((str(DIFF_CONTEXT), "맥락 3줄"), ("10", "맥락 10줄"),
                        (str(DIFF_CONTEXT_MAX), f"맥락 {DIFF_CONTEXT_MAX}줄"), ("full", "전문"))


def _context_param(q):
    """`u=` → `git diff -U<n>` 의 n. 규칙 밖이면 **조이거나 기본값**이지 404 가 아니다 —
    셀렉터를 손대다 화면이 죽으면 되돌릴 길이 없다. `full` 만 낱말로 받는다."""
    v = _first(q, "u")
    if v == "full":
        return DIFF_CONTEXT_FULL
    try:
        return max(0, min(DIFF_CONTEXT_MAX, int(v)))
    except ValueError:
        return DIFF_CONTEXT


def _int_param(q, key, default, hi):
    """`0..hi` 로 조인 정수 질의값 — 규칙 밖이면 기본값(`_context_param` 과 같은 태도). 자릿수를
    먼저 본다: 수천 자리 숫자는 int() 가 ValueError 로 죽는다(파이썬 자릿수 상한)."""
    v = _first(q, key)
    return min(hi, int(v)) if v.isdecimal() and len(v) <= 9 else default


_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def _diff_window(text, at, up, dn):
    """unified diff 한 벌에서 **b 쪽 `at` 줄 둘레만** 남긴다(#717 16회차 — 줄 blame 이 연 diff 가 큰
    커밋이면 600줄을 통째로 펼치고, 누른 줄이 600줄 밖이면 아예 못 닿던 것을 고친다).

    → (머리 줄들, 잘라낸 본문 줄들, 표적 행 자리(본문 안, 0부터 · 없으면 -1), 위에 남은 행 수,
    아래에 남은 행 수, 전체 행 수). 파일 머리(첫 `@@` 앞)는 그대로 두고, 잘라낸 첫 행이 덩어리
    머리가 아니면 그 자리의 줄 번호로 머리 한 줄을 지어 붙인다 — 한복판을 잘라도 어디인지 안
    잃게. 표적은 b 쪽 번호가 `at` 인 행, 없으면 그 뒤 첫 행, 그것도 없으면 b 쪽 번호가 있는 마지막
    행(지운 줄·`\\ No newline` 으로 끝나는 diff 에서 거기 붙지 않게 — 20회차 /code-review low),
    b 쪽 행이 아예 없으면 마지막 행. 덩어리가 없으면(바이너리·차이 없음) 손대지 않는다."""
    head, rows = [], []                 # rows: (줄, 그 행 앞의 a 번호, b 번호, 이 행의 b 번호|None)
    old = new = 0
    for ln in text.splitlines():
        m = _HUNK_RE.match(ln)
        if m:
            old, new = int(m.group(1)), int(m.group(2))
            rows.append((ln, old, new, None))
        elif not rows:
            head.append(ln)             # `--- a/…`·`+++ b/…` 도 여기 — 첫 덩어리 앞이라 행이 아니다
        elif ln.startswith("+"):
            rows.append((ln, old, new, new))
            new += 1
        elif ln.startswith("-"):
            rows.append((ln, old, new, None))
            old += 1
        elif ln.startswith("\\"):       # `\ No newline at end of file`
            rows.append((ln, old, new, None))
        else:
            rows.append((ln, old, new, new))
            old += 1
            new += 1
    if not rows:
        return head, [], -1, 0, 0, 0
    t = next((i for i, r in enumerate(rows) if r[3] == at), None)
    if t is None:
        t = next((i for i, r in enumerate(rows) if r[3] is not None and r[3] > at),
                 max((i for i, r in enumerate(rows) if r[3] is not None), default=len(rows) - 1))
    lo, hi = max(0, t - up), min(len(rows) - 1, t + dn)
    body = [r[0] for r in rows[lo:hi + 1]]
    tgt = t - lo
    if not body[0].startswith("@@"):
        body.insert(0, f"@@ -{rows[lo][1]} +{rows[lo][2]} @@")
        tgt += 1
    return head, body, tgt, lo, len(rows) - 1 - hi, len(rows)


def _mark_target(body_html, shown, nbody, tgt):
    """렌더된 diff 의 표적 행에 `tgt` 를 단다. dr 는 좌우 보기가 아니면 행마다 `<div class="l …">`
    한 줄을 개행으로 잇고, 머리 줄 몇 개는 안 그린다 — 그래서 **끝에서** 맞춘다(본문 행 수 nbody).
    개수가 안 맞으면(형식이 바뀌면) 손대지 않는다 — 표시만 잃고 diff 는 산다."""
    rows = body_html.split("\n")
    k = shown - nbody + tgt
    if tgt < 0 or len(rows) != shown or not 0 <= k < shown or not rows[k].startswith('<div class="l '):
        return body_html
    rows[k] = '<div class="l tgt ' + rows[k][len('<div class="l '):]
    return "\n".join(rows)


def _commit_msg(spec, sha):
    """diff 머리에 올릴 커밋 메시지(제목 굵게 + 본문) — 줄 blame 에서 연 조각만 싣는다(16회차:
    "blame 인데 커밋 메시지가 안 보인다"). 못 읽으면 빈 문자열(diff 는 그대로 선다)."""
    try:
        raw = gitlog._git(spec["path"], "log", "-1", "--format=%s%x00%b", sha)
    except (gitlog.GitError, NotFound):
        return ""
    subj, _sep, body = raw.partition("\0")
    subj, body = subj.strip(), body.strip()
    if not subj:
        return ""
    return (f'<div class="cmsg"><b>{ui.esc(subj)}</b>'
            + (f'<pre class="cmsg-b">{ui.esc(body)}</pre>' if body else "") + '</div>')


def _diff_form(key, ref, path, a_ref, b_ref, q=None):
    """a·b 두 칸에 좌우 토글과 맥락 셀렉터를 더한다. 두 손잡이는 GET 파라미터라
    제출하면 그대로 URL 에 남는다 — 화면 상태가 주소만의 함수다.

    한 줄이다(#747): a → b · 좌우 · 맥락 · 비교(`.diffbar` — 종전엔 칸마다 한 줄을 차지해
    폼만 240px 로 세로로 쌓였다). 단추는 글자 「비교」 — 돋보기면 문자열 기록의 찾기와 같은
    모양이라 무엇을 하는지 모른다."""
    q = q or {}
    u = _first(q, "u")
    opts = "".join(f'<option value="{ui.esc(v)}"'
                   f'{" selected" if u == v or (not u and v == str(DIFF_CONTEXT)) else ""}>'
                   f'{ui.esc(label)}</option>' for v, label in DIFF_CONTEXT_CHOICES)
    return (f'<form class="codebar diffbar" method="get" action="{ui.addr(ui.esc(url(key, ref, "diff", path)))}">'
            f'<input type="text" name="a" value="{ui.esc(a_ref)}" placeholder="a (sha·ref)" autocomplete="off">'
            '<span class="arrow" aria-hidden="true">→</span>'
            f'<input type="text" name="b" value="{ui.esc(b_ref)}" placeholder="b (비우면 {ui.esc(ref)})" autocomplete="off">'
            f'<label class="opt"><input type="checkbox" name="side" value="1"'
            f'{" checked" if _first(q, "side") == "1" else ""}> 좌우</label>'
            f'<select name="u" class="opt">{opts}</select>'
            + _tab_hidden()
            + '<button type="submit" class="btn">비교</button></form>')


def _resolve_a(spec, a_ref):
    """(a_sha, 머리에 붙일 주석). blame 띠가 주는 `<sha>^` 는 그 커밋이 루트면 해석이
    안 된다 — `X^` 는 안 되는데 `X` 는 되면 X 가 루트라는 뜻이므로 /git 의
    `_render_commit`(gitlog.py:304) 과 같이 빈 트리(EMPTY_TREE) 대비로 본다.
    `X` 도 안 되면 NotFound 를 그대로 올린다(404). rev-parse 는 최대 2회."""
    try:
        return gitlog.resolve(spec["path"], _single_ref(a_ref)), ""
    except NotFound:
        if not a_ref.endswith("^"):
            raise
        gitlog.resolve(spec["path"], _single_ref(a_ref[:-1]))
        return gitlog.EMPTY_TREE, " · 첫 커밋 — 빈 트리 대비"


def _diff_out(spec, ref, sha, snap, path, q, form, card, keep=None, page=None, default=False):
    """다 센 diff 한 벌을 페이지로 낼지 조각으로 낼지 **여기 한 곳에서** 가른다.

    `render_diff` 의 출구는 둘이다(직전 커밋이 없는 갈래 + 본 갈래) — 한쪽만
    감싸면 그 갈래가 문서를 통째로 내고, 받는 쪽은 그것을 `<div>` 안에 끼운다
    (`template.innerHTML` 이 문서를 삼키고 `firstElementChild` 가 엉뚱한 것을
    집는 자리 — `/hits` 조각이 이미 겪었다). 조각엔 폼도 파일 머리도 안 싣는다:
    부르는 화면에 이미 있고, 골격이 두 번 들어가면 안 된다. 계산은 하나뿐이고
    포장만 다르다. `keep`: 다른 탭을 닫는 링크가 이 diff 화면(`a=`/`b=`)에
    그대로 남도록 `_file_page` 에 그대로 넘긴다(최종 리뷰 I-3).

    `page`(#747) — 페이지로 낼 때의 카드(네 화면 공용 꼴 — 제목 줄이 붙는다). 조각은 제목 없는
    `card` 그대로다: 행·띠 아래 펼친 자리에 「diff」 제목이 끼면 군말이다. `default` — 이 비교가
    기본값(이 파일의 직전 커밋 대비)인가. 제목과 머리 켜짐을 가른다(`_diff_title`)."""
    if _first(q, "frag") == "1":
        return Resp(200, f'<div class="diff-frag">{card}</div>')
    title, current = _diff_title(default)
    return _file_page(spec, ref, sha, snap, path, q, title, form + (page or card), action="diff", keep=keep,
                      current=current)


def _diff_title(default):
    """diff 화면의 (제목, 파일 머리에서 켤 손잡이). 기본값 비교(이 파일의 직전 커밋 → 지금 — 머리의
    「직전 diff」가 여는 비교)면 「직전 diff」 — 머리 손잡이와 같은 이름이고 그 손잡이를 켠다. 그 밖
    (행의 「이 커밋 diff」·blame 띠·다른 커밋과의 비교)은 「diff」이고 머리의 「직전 diff」를 켜지
    않는다(#747 — 종전엔 어느 비교든 켜져 거짓말을 했다). **기본값은 주소가 아니라 비교로 가른다**
    (`render_diff`): 기본 화면의 폼은 a 칸을 직전 커밋 sha 로 채워 두므로(spec D8 E) 좌우·맥락만
    바꿔 다시 내도 `a=` 가 실린다 — 주소로 가르면 같은 비교가 「diff」로 바뀌고 켜짐이 꺼졌다(머지 전
    리뷰 Important 1)."""
    return ("직전 diff", "diff") if default else ("diff", "")


def render_diff(spec, ref, sha, snap, path, q):
    key = spec["key"]
    a_ref, b_ref = _first(q, "a"), _first(q, "b")
    # 탭 닫기가 이 화면에 남을 때 실을 값 — `a_ref` 는 아래에서 기본값(직전 커밋)으로
    # 덮어쓰일 수 있으니 **원래 질의값**을 여기서 떠 둔다(url() 이 빈 문자열은 알아서
    # 거르므로 없던 값은 그대로 빠진다).
    diff_keep = {"a": a_ref, "b": b_ref}
    default = not a_ref and not b_ref     # 기본값 비교인가(`_diff_title`) — a 가 있어도 아래에서 다시 본다
    note = ""
    b_sha = gitlog.resolve(spec["path"], _single_ref(b_ref)) if b_ref else sha
    commit_of = b_sha                     # "커밋 전체" 링크의 목적지
    if not a_ref:
        # 기본값: 이 파일의 직전 커밋 대비(spec D8 E). blob 머리의 diff 링크는 a 없이
        # 오므로 빈 폼 두 칸이 아니라 내용이 바로 떠야 한다. 파라미터 부재와 빈 제출을
        # 가르지 않는다 — 결과는 URL 만의 함수다.
        touched = _touching_commits(spec, sha, path)
        if len(touched) < 2:
            detail = (f"{touched[0][:10]} 이 이 경로의 첫 커밋이다." if touched
                      else f"{ref} 에서 이 경로를 건드린 커밋이 없다.")
            card = ui.alert("직전 커밋이 없다", detail,
                            "리네임 전을 보려면 기록의 「옛 이름까지」로 옛 경로를 찾아 a 에 직접 넣으라.")
            return _diff_out(spec, ref, sha, snap, path, q,
                             _diff_form(key, ref, path, "", b_ref, q), card, keep=diff_keep,
                             page=_screen_card(_diff_title(default)[0], card), default=default)
        a_ref = a_sha = touched[1]        # git 이 준 전체 sha — rev-parse 를 다시 하지 않는다
        commit_of = touched[0]            # 이 변경을 만든 커밋(sha 와 그 사이엔 이 경로 변경이 없다)
        note = " · 기본값: 직전 커밋 대비"
    else:
        a_sha, note = _resolve_a(spec, a_ref)
        if not b_ref and _first(q, "frag") != "1":
            # 기본 화면의 폼을 좌우·맥락만 바꿔 다시 내면 a 칸(직전 커밋 sha)이 실려 온다 — 같은 비교면
            # 기본값으로 친다(제목·머리 켜짐·「커밋 전체」·기본값 표기). 조각은 종전 그대로 둔다.
            touched = _touching_commits(spec, sha, path)
            if len(touched) >= 2 and a_sha == touched[1]:
                default, commit_of, note = True, touched[0], " · 기본값: 직전 커밋 대비"
    form = _diff_form(key, ref, path, a_ref, b_ref, q)
    if dr is None:
        raise gitlog.GitError(f"diff-report 모듈을 못 찾았다: {DIFF_REPORT_DIR}")
    side = _first(q, "side") == "1"
    text = gitlog._git(spec["path"], "diff", f"-U{_context_param(q)}",
                       a_sha, b_sha, "--", f":(literal){path}")
    # 줄 blame 이 연 조각(`frag=1` + `at=`)은 **누른 줄 둘레만** 싣고 「더」로 위·아래를 넓힌다
    # (#717 16회차). diff 화면 자체(frag 없음)와 목록의 「이 커밋 diff」 조각(at 없음)은 종전 그대로.
    at = _int_param(q, "at", 0, 10 ** 9)
    focus = _first(q, "frag") == "1" and at > 0 and not side
    more_up = more_dn = msg = ""
    if focus:
        up, dn = _int_param(q, "up", DIFF_AT_WIN, DIFF_AT_MAX), _int_param(q, "dn", DIFF_AT_WIN, DIFF_AT_MAX)
        fhead, fbody, tgt, above, below, total = _diff_window(text, at, up, dn)
        text = "\n".join(fhead + fbody) + "\n"
        body, trunc, shown = dr.render_diff(text, len(fhead) + len(fbody) + 1, side=False, words=True)
        body = _mark_target(body, shown, len(fbody), tgt)

        def more(u2, d2, way, label):
            # href 는 diff 화면(스크립트가 죽거나 가운데 클릭이면 거기로), data-more 는 넓힌 조각,
            # data-dir 은 키보드 `[`·`]`(ui.ANNOT_JS → BLAME_JS `_blmore`)가 고를 방향(17회차)
            page = url(key, ref, "diff", path, a=a_ref, b=b_ref)
            frag = url(key, ref, "diff", path, a=a_ref, b=b_ref, frag="1", at=str(at), up=str(u2), dn=str(d2))
            return (f'<a class="dmore" data-dir="{way}" href="{ui.addr(ui.esc(page))}" '
                    f'data-more="{ui.addr(ui.esc(frag))}">{label}</a>')
        if above:
            more_up = more(up + DIFF_AT_STEP, dn, "up", f"▲ 위로 {min(DIFF_AT_STEP, above)}줄 더 · 남은 {above}줄")
        if below:
            more_dn = more(up, dn + DIFF_AT_STEP, "dn", f"▼ 아래로 {min(DIFF_AT_STEP, below)}줄 더 · 남은 {below}줄")
        msg = _commit_msg(spec, commit_of)
        note += f" · 전체 {total}줄 중 누른 줄 둘레" if total else ""
    else:
        body, trunc, shown = dr.render_diff(text, dr.MAX_FILE_LINES, side=side, words=True)
    # 줄 수는 `@@` 덩어리 머리 행을 뺀 수(#760 G5-17, `render_wtdiff` 와 같은 셈) — 새 파일이면
    # 파일 머리의 줄 수와 한 줄씩 어긋났다. 좌우 보기도 머리 행은 같은 `.l.h` 한 줄이다.
    lines = shown - body.count('<div class="l h">')
    a_code = f'<code>{ui.esc(a_sha[:10])}</code>'
    a_link = (a_code if a_sha == gitlog.EMPTY_TREE          # 빈 트리엔 blob 이 없다
              else f'<a href="{ui.addr(ui.esc(url(key, a_sha, "blob", path)))}">{a_code}</a>')
    span = (f'{a_link}'
            f' → <a href="{ui.addr(ui.esc(url(key, b_sha, "blob", path)))}"><code>{ui.esc(b_sha[:10])}</code></a>'
            f' · <a href="{ui.base()}/git/{ui.esc(key)}/{ui.esc(commit_of)}">커밋 전체</a>'
            f' · {lines}줄{" · 잘림" if trunc else ""}{ui.esc(note)}')
    diff = f'<div class="diff{" side" if side else ""}">{ui.as_written(body) if body else ui.empty("차이 없음")}</div>'
    card = f'<div class="card">{msg}<p class="meta">{span}</p>{more_up}{diff}{more_dn}</div>'
    # 페이지 판(#747)은 네 화면 공용 꼴 — 조각 전용인 커밋 메시지·「더」는 페이지에선 늘 비었다(focus 는
    # frag=1 에서만 선다).
    page = _screen_card(_diff_title(default)[0], diff, guide=span)
    return _diff_out(spec, ref, sha, snap, path, q, form, card, keep=diff_keep, page=page, default=default)


# ── 경로 검증 ────────────────────────────────────────────────────────────

norm_path = pathrule.norm_path


def check_file(snap, sub):
    p = norm_path(sub)
    if not p or p not in snap.fileset:
        raise NotFound("그 ref 에 없는 경로: " + (p or sub)[:60])
    return p


def check_dir(snap, sub):
    p = norm_path(sub)
    if p and not any(f.startswith(p + "/") for f in snap.files):
        raise NotFound("그 ref 에 없는 디렉터리: " + p[:60])
    return p


def _snap_file(snap, path):
    """스냅샷 안 실체 파일 경로 — realpath 가 루트 아래일 때만(심링크 방어).
    없으면(제외 확장자) None."""
    full = os.path.join(snap.root, path)
    root = os.path.realpath(snap.root)
    if os.path.isfile(full) and os.path.realpath(full).startswith(root + os.sep):
        return full
    return None


def read_blob(spec, snap, sha, path, limit=None, hop=0):
    """스냅샷 파일이 있으면 그것, 없으면(제외 확장자) `git show <sha>:<path>` 바이트.
    `limit` 은 스냅샷 파일에서 그만큼만 읽는다(위생 3). git show 갈래는 파이프라
    전부 받는다 — 그 갈래는 제외 확장자(이미지·jar 등)뿐이고 raw 는 어차피
    전체가 필요하다. 안 푼 판(`snap.light`)은 모든 파일이 이 갈래이고 심링크를 따라간다(`_link_target`)."""
    full = _snap_file(snap, path)
    if full:
        with open(full, "rb") as f:
            return f.read() if limit is None else f.read(limit)
    try:
        # 얇은 판은 푼 판(`git archive`)처럼 `.gitattributes` 의 줄끝 바꾸기를 거친 글을 낸다.
        how = ("cat-file", "--filters") if snap.light else ("show",)
        p = subprocess.run(["git", "-C", spec["path"], *how, f"{sha}:{path}"],
                           capture_output=True, timeout=gitlog.GIT_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        raise gitlog.GitError(f"git show 가 {gitlog.GIT_TIMEOUT_SEC}초 안에 안 끝났다")
    if p.returncode != 0:
        raise NotFound("그 ref 에 없는 경로: " + path[:60])
    to = _link_target(spec, snap, sha, path, p.stdout) if snap.light and hop < 8 else None
    return read_blob(spec, snap, sha, to, limit, hop=hop + 1) if to else p.stdout


def _link_target(spec, snap, sha, path, data):
    """`path` 가 저장소 안 다른 파일을 가리키는 심링크면 그 경로, 아니면 None. 푼 판은 링크를 따라간 글을 내는데 `git show` 는 링크
    글자를 낸다 — 얇은 판도 같은 글을 내게 맞춘다. 글이 저장소의 파일 경로로 읽힐 때만 git 에 갈래를 묻는다."""
    if len(data) > 4096 or b"\0" in data or b"\n" in data:
        return None
    to = posixpath.normpath(posixpath.join(posixpath.dirname(path), os.fsdecode(data)))
    if to not in snap.fileset or not gitlog._git(spec["path"], "ls-tree", sha, "--", path).startswith("120000 "):
        return None
    return to


# ── 뷰어 ────────────────────────────────────────────────────────────────

_ext = pathrule._ext


def viewer_kind(path, head):
    ext = _ext(path)
    if ext in IMAGE_TYPES:
        return "image"
    if ext in BINARY_EXT:
        return "binary"
    if b"\0" in head[:8192]:
        return "binary"
    return {"md": "md", "json": "json", "csv": "csv",
            "html": "html", "htm": "html"}.get(ext, "code")


# ── 화면 미리보기 단추(이슈 #380 Task 16) ─────────────────────────────────
# 미리보기 서버(:8100)가 여는 것은 doc root 아래 하나뿐이다 — 그 밖을 가리키는
# 주소는 `preview._resolve` 가 **표현조차 못 한다**. 그래서 단추도 그 아래에만 낸다.
PREVIEW_DOC_PREFIX = config.PREVIEW_DOC_ROOT + "/"
# 엔진 호스트 문서(doc root 기준). **저장소에 있는 파일이 아니다** — 미리보기
# 서버가 이 주소에 문서를 지어 낸다(`preview.HOST_PAGE`. `codeview` 는 `preview`
# 를 import 못 한다 — 순환이라, 두 상수의 일치는 `tests/test_preview.py` 가 잰다).
#
# 저장소의 `websquare/websquare.html` 을 쓸 수 없는 이유(실측 2026-09-07): 그건
# 화면 호스트가 아니라 **앱 셸**이다 — `<body>` 가 비어 있고
# `../../api/site/brand/bootstrap.js` 라는 백엔드 API 를 동기로 부른 뒤
# `global.js` 를 싣는다. 미리보기 서버엔 그 API 가 없고, 있어도 CSP 의
# `connect-src 'none'` 이 XHR 을 닫는다. 게다가 그 파일은 `w2xPath` 를 읽지도
# 않는다 — 읽는 것은 `websquare/devicePreview.html` 이고, 그마저 결국 같은 셸로
# iframe 을 다시 건다. 두 오리진 실측에서 화면이 그려진 구성은 하네스가 스스로
# 지어 낸 문서 하나뿐이었다(`evidence/2026-09-07-code-preview-origin`).
PREVIEW_HOST_PAGE = "websquare/__preview_host__.html"
PREVIEW_SCREEN_PARAM = "w2xPath"


def screen_preview(spec, sha, path, text, *, is_new=False, unc=False):
    """WebSquare 화면 xml 이면 미리보기 단추 카드, 아니면 빈 문자열.

    **iframe 을 여기서 안 붙인다.** 한 번 여는 데 16.4MB / 112요청이 나간다(spec B2
    실측) — 내는 것은 단추와 주소뿐이고, iframe 은 `ui.SCREENPREV_JS` 가 누른 뒤에
    만든다. html 미리보기(#368)가 기본 렌더인 것과 반대인데 근거는 크기다.

    화면 판정은 `symbols._SCREEN_FILE` 한 벌을 그대로 쓴다 — 색인이 화면이라 부르는
    것과 뷰어가 화면이라 부르는 것이 갈리면 안 된다.

    **주소엔 호스트가 없다**(`:8100/p/…` 로 시작한다). 이 함수는 요청 헤더를 못 본다
    (`handle` 이 안 받는다) — 이름은 브라우저가 채우고 우리는 포트만 가른다. 자세한
    근거는 `ui.SCREENPREV_JS` 머리 주석.
    사외 길(중계) 요청은 `/` 로 시작하는 관제소 `/screen/…` 주소다(이슈 #20013 · #20059).

    **작업 트리 보기 확장(이슈 #746 P26)**: 이 단추의 주소는 **스냅샷 `sha` 로
    고정**된다(미리보기 서버가 그 시점 파일을 연다 — 작업 트리를 모른다, html
    미리보기와 같은 사정). `is_new`(어느 커밋에도 없는 경로)면 그 주소가 애초에
    없어(서버가 404) 단추 자체를 안 낸다. `unc`(미커밋 수정)면 단추는 그대로 두되
    "커밋본 기준" 이름표를 단다 — 코드 카드는 지금 디스크인데 미리보기가 옛
    커밋본이면 둘이 달라 보인다."""
    if _ext(path) != "xml" or not path.startswith(PREVIEW_DOC_PREFIX):
        return ""
    if symbols._SCREEN_FILE not in text:
        return ""
    if is_new:
        return ""
    sub = path[len(PREVIEW_DOC_PREFIX):]
    # 접두만 갈린다 — 사내는 `:8100/p/`(호스트는 브라우저가 채운다), 사외 길 요청은 같은 관제소의
    # `<접두>/screen/`(포트 8100 은 사외에서 안 닿는다. 표는 팀 서버가 iframe 이동을 302 로 붙인다).
    prefix = (f"{config.base_path()}/screen/" if config.request_is_relay()
              else f":{config.PREVIEW_PORT}/p/")
    src = (f"{prefix}{spec['key']}/{sha}/{PREVIEW_HOST_PAGE}"
           f"?{PREVIEW_SCREEN_PARAM}={urllib.parse.quote('/' + sub, safe='')}")
    stale = ('<p class="meta">미리보기는 커밋본 기준 — 미커밋 수정은 안 보인다.</p>'
             if unc else "")
    return (f'<div class="card wsqprev">'
            f'<button class="btn sm" type="button" id="wsqprevbtn" '
            f'data-src="{ui.esc(src)}" data-name="{ui.esc(sub)}">화면 미리보기</button>'
            f'{stale}'
            f'<p class="meta">한 번 여는 데 16.4MB · 112요청이다 — 누를 때만 붙는다.</p>'
            # 이 줄을 지우지 마라(이슈 #390 보정 3) — 틀 안에서 앱이 제 빨간 토스트
            # (`The request failed with a server error. (-)`)를 띄우는데, 그게 미리보기가
            # 고장 났다는 뜻으로 읽혔다(라이브 실측). 앱의 데이터 조회는 미리보기
            # 서버로 가고 그쪽은 저장소 파일만 낸다 — 설계대로다. 카드가 지금까지
            # 말한 것은 전송량뿐이라, 화면에서 실제로 보이는 결과를 아무 데서도
            # 예고하지 않았다.
            f'<p class="meta">틀만 그린다 — 데이터는 안 온다. 앱의 조회는 미리보기 '
            f'서버로 가는데 그쪽은 저장소 파일만 내주기 때문이다(백엔드가 아니다). '
            f'틀 안에 뜨는 빨간 토스트(<code>The request failed with a server error.</code>)는 '
            f'고장이 아니라 그 결과다.</p>'
            f'</div><script>{ui.SCREENPREV_JS}</script>')


# 어두움 갈래 고르개(이슈 #20317 판단 21) — 뿌리 `data-scheme` 이 어둡고 터미널 테마가 아닐 때만 native 를 건다. 터미널 테마는
# `talkview._theme_hl_css` 가 제 스타일로 칠하므로 이 갈래가 먹으면 안 된다. `:where` 로 감싸 특이도를 `.hl .x`(0,2,0) 그대로 둔다 —
# 대화 면·코드 화면 CSS 의 덮개(특이도 1 이상)가 종전처럼 이긴다. 스크립트가 못 돈 창(뿌리 `data-scheme` 없음)은 OS 어두움 질의 안의
# 폴백 고르개(`_HL_DARK_FB`)가 같은 규칙을 건다 — 셸 토큰 폴백(`web/shell.css`)과 같은 꼴, 두 갈래는 접두만 다르다(`tests/test_view_css.py`)
_HL_DARK = ":where(:root[data-scheme=dark]:not([data-theme^=term])) "
_HL_DARK_FB = ":where(:root:not([data-scheme])) "


@functools.lru_cache(maxsize=1)
def hl_css():
    """pygments 토큰 CSS — 라이트 default·다크 native(뿌리 `data-scheme`), `.hl .` 규칙만(전역 `pre {}`
    등은 버린다). 코드 뷰어 본문에만 싣는다(모든 화면에 6KB 를 얹지 않는다)."""
    try:
        from pygments.formatters import HtmlFormatter
    except ImportError:
        return ""
    def rules(style, pre=""):
        css = HtmlFormatter(style=style).get_style_defs(".hl")
        return "\n".join(pre + l for l in css.splitlines() if l.startswith(".hl ."))
    # native 의 두 버릇을 덮는다(#760 G4-11) — `.cp`(Comment.Preproc = XML CDATA)가 굵은
    # #ff3a3a 라 WebSquare 화면 xml 의 스크립트 수백 줄이 통째로 오류 빨강이 됐고, `.nc`·`.nn`·
    # `.gu`(클래스·모듈 이름·md 소제목)의 밑줄은 링크로 읽혔다. 라이트(default)엔 둘 다 없다.
    # `.cp` 색은 native 의 보통 이름 글자색(#d0d0d0) — 중립이라 수백 줄이 칠해져도 눈이 안 지친다.
    # **native 규칙 뒤에 둔다** — 특이도가 같아(0,2,0) 문서 순서가 이긴다.
    def dark(pre):
        return (rules("native", pre) + f"\n{pre}.hl .cp{{color:#d0d0d0;font-weight:normal}}\n"
                f"{pre}.hl .nc,{pre}.hl .nn,{pre}.hl .gu{{text-decoration:none}}")
    return ("<style>" + rules("default") + "\n" + dark(_HL_DARK)
            + "\n@media (prefers-color-scheme:dark){\n" + dark(_HL_DARK_FB) + "}</style>")


def _theme_hl():
    """터미널 테마 칠하기(`talkview._theme_hl_css`, 이슈 #20317 판단 21) — 코드 뷰어도 고른 테마 색으로 칠한다. talkview 가 이
    모듈을 싣으므로 부를 때 싣는다."""
    import talkview
    return talkview._theme_hl_css()


def _src_lines(text):
    """`text` 의 줄 목록 — 마지막 개행은 줄을 만들지 않는다. `code_lines` 와
    `_find_lines` 가 같은 셈을 써야 필터 인덱스와 `#L` 앵커가 1:1 이다."""
    lines = text.split("\n")
    if text.endswith("\n"):
        lines = lines[:-1]
    return lines


# pygments 가 확장자로 못 고르는 파일의 폴백 — 저장소 실측 상위(`.csproj`·`.sln`·
# `.resx`·`.config`·`.vcxproj`·`.filters`·`.user`·`.settings`)는 거의 XML 이다.
# 이름이 아니라 **본문 머리**로 가른다: `<?xml` 이나 `<` 로 시작하면 XML, 아니면 없음.
# 머리 BOM(U+FEFF)은 `\s` 가 아니다 — `.csproj`·`.resx` 상당수가 BOM 으로 시작해
# 종전 패턴에서 빠졌다(#1666 실측: 저장소 `.csproj` 153건이 평문).
_XML_HEAD = re.compile(r"^﻿?\s*(<\?xml|<[A-Za-z!])")
# 확장자 없는 스크립트는 첫 줄 shebang 으로 고른다(#1666 — `bin/*` 101건이 평문이었다).
# `#!/usr/bin/env -S node --flag` 처럼 env 뒤 옵션은 건너뛰고 인터프리터 이름만 본다.
_SHEBANG = re.compile(r"^﻿?#!\s*(\S+)(.*)")
_SHEBANG_LEXER = {"sh": "bash", "bash": "bash", "zsh": "bash", "dash": "bash", "ksh": "bash",
                  "node": "javascript", "nodejs": "javascript", "deno": "typescript",
                  "python": "python", "python3": "python", "perl": "perl", "ruby": "ruby",
                  "php": "php", "lua": "lua", "awk": "awk", "gawk": "awk"}
# pygments 가 모르는 이 저장소들의 확장자 중 문법이 정해진 것(#1666 저장소 실측 상위):
# `.edql` 은 ES 질의 JSON 템플릿(`${…}` 자리표시)이고 `.ddl` 은 SQL 이다.
_EXT_LEXER = {".edql": "json", ".ddl": "sql", ".map": "json", ".code-workspace": "json",
              ".factories": "properties", ".prefs": "properties"}
# `x.json.example` 처럼 꼬리표만 붙은 사본은 꼬리표를 떼고 원래 확장자로 고른다.
_COPY_SUFFIX = (".example", ".sample", ".template", ".tmpl", ".dist", ".orig", ".bak")


def _shebang_lexer_name(text):
    m = _SHEBANG.match(text[:256])
    if not m:
        return None
    prog = m.group(1).rsplit("/", 1)[-1]
    if prog == "env":
        prog = next((t for t in m.group(2).split() if not t.startswith("-")), "")
    return _SHEBANG_LEXER.get(re.sub(r"[\d.]+$", "", prog) or prog) or _SHEBANG_LEXER.get(prog)


def _fallback_lexer(path, text):
    try:
        from pygments.lexers import get_lexer_by_name, get_lexer_for_filename
        from pygments.util import ClassNotFound
    except ImportError:
        return None
    opts = {"stripnl": False, "ensurenl": True}
    low = path.lower()
    for suf in _COPY_SUFFIX:
        if low.endswith(suf) and len(path) > len(suf):
            try:
                return get_lexer_for_filename(path[:-len(suf)], **opts)
            except ClassNotFound:
                path, low = path[:-len(suf)], low[:-len(suf)]
            break
    name = _shebang_lexer_name(text)
    if name is None:
        ext = low[low.rfind("."):] if "." in low.rsplit("/", 1)[-1] else ""
        name = _EXT_LEXER.get(ext)
    if name is None and _XML_HEAD.match(text[:512]):
        name = "xml"
    return get_lexer_by_name(name, **opts) if name else None


def code_lines(path, text):
    """(줄 HTML 목록, 모드). 하이라이트는 nowrap 토큰만 받고 줄 태그는 여기서 —
    `linenos="table"` 은 4,264줄에 1.2MB 를 만든다(실측). **`stripnl=False`**:
    기본값(`True`)이면 lexer 가 앞뒤 빈 줄을 먹어 줄 수가 안 맞는다. 그 어긋남은
    `#L` 앵커를 직접 깨지는 않는다 — 아래 길이 가드(`len(rendered) != len(src_lines)`)가
    즉시 평문(`html.escape`) 폴백으로 떨어져 줄 수·앵커는 늘 `src_lines` 와
    1:1 로 지켜진다. **잃는 건 하이라이트뿐**이다(실측: `mutations.md` ④)."""
    src_lines = _src_lines(text)
    mode = "plain"
    rendered = None
    if len(src_lines) <= CODE_HL_MAX_LINES:
        try:
            from pygments import highlight
            from pygments.formatters import HtmlFormatter
            from pygments.lexers import get_lexer_for_filename
            from pygments.util import ClassNotFound
            try:
                lexer = get_lexer_for_filename(path, stripnl=False, ensurenl=True)
            except ClassNotFound:
                lexer = _fallback_lexer(path, text)
                if lexer is None:
                    # 종전엔 여기서 `plain` 으로 떨어져 「2000줄 초과」라고 **거짓말**했다
                    # (#717 눈 게이트 5 실측 — `.edql`·`.gitignore` 가 그 문구를 달았다).
                    mode = "nohl-unknown"
            if lexer is not None:
                out = highlight(text if text.endswith("\n") or not text else text + "\n",
                                lexer, HtmlFormatter(nowrap=True))
                rendered = out.split("\n")
                if out.endswith("\n"):
                    rendered = rendered[:-1]
                if len(rendered) == len(src_lines):
                    mode = "hl"
                else:
                    rendered = None
        except ImportError:
            mode = "nohl-missing"
        except Exception:  # noqa: BLE001 — lexer·formatter 런타임 결함은 평문 폴백(위생 11)
            # `ClassNotFound` 만 잡던 자리다. pygments 의 다른 예외가 여기서 새면
            # `handle()` 의 포괄 except 가 페이지 전체를 "조회 실패" 로 접는다.
            rendered, mode = None, "nohl-error"
    if rendered is None:
        rendered = [html.escape(l) for l in src_lines]
    return ([f'<div class="l" id="L{i}"><span class="ln">{i}</span>{h or ""}</div>'
             for i, h in enumerate(rendered, 1)], mode)


_LN_RE = re.compile(r'^<div class="l" id="L\d+"><span class="ln">\d+</span>')


_LN_ID_RE = re.compile(r'^<div class="l" id="L(\d+)">')


def _renumber(lines, start):
    """`code_lines` 가 1부터 매긴 줄 번호를 `start` 부터로 다시 매긴다.

    펼치기 조각은 파일 한복판을 낸다 — 번호가 1부터면 그 줄이 원본 어디인지
    잃는다. 머리 모양은 `code_lines` 가 만든 고정형이라 안 맞으면(형식이 바뀌면)
    그 줄은 손대지 않고 그대로 둔다(번호만 잃고 조각은 산다)."""
    return [_LN_RE.sub(f'<div class="l" id="L{i}"><span class="ln">{i}</span>', ln, count=1)
            for i, ln in enumerate(lines, start)]


def _code_block(lines, mode, start=1):
    if start != 1:
        lines = _renumber(lines, start)
    note = ""
    if mode == "nohl-missing":
        note = '<p class="meta">문법 강조 없음: pygments 미설치</p>'
    elif mode == "nohl-error":
        note = '<p class="meta">문법 강조 없음: pygments 오류 — 평문으로 전체</p>'
    elif mode == "plain":
        note = f'<p class="meta">문법 강조 없음: {CODE_HL_MAX_LINES}줄 초과 — 평문으로 전체</p>'
    elif mode == "nohl-unknown":
        note = '<p class="meta">문법 강조 없음: 이 확장자의 강조 문법이 없다 — 평문으로 전체</p>'
    return note + (hl_css() + _theme_hl() if mode == "hl" else "") + f'<div class="code hl">{ui.as_written("".join(lines))}</div>'


# ── 하위 이동 칩 · 변경 파일(이슈 #695 M — IDE 형 진입점) ─────────────────

def _nav_chips(spec, ref, active, rng=None):
    """「변경 · 트리 · 검색」 — 한 ref 안의 세 화면을 잇는다(`livediff._view_chips`
    와 같은 꼴). **머리 카드 안에만 둔다**: `ui.CSS` 의 `body > .top + .chips` 는
    본문 첫 요소로 선 칩 띠를 서브탭으로 보고 폰에서 걷는다.

    `rng`(이슈 #1374 결정 36, `_RangeCtx`) — 원격 브랜치의 비교 범위. 「변경」은 그 범위(`from`·`to`·`mode`)로,
    「트리」는 범위와 들어온 목록(`grp`·`lq`)까지 싣는다. 「검색」은 범위를 읽지 않는 화면이라 싣지 않는다."""
    key = spec["key"]
    out = []
    ch_keep = {k: rng.keep()[k] for k in ("from", "to", "mode")} if rng else {}
    for name, label, href in (("changes", "변경", url(key, ref, "changes", **ch_keep)),
                              ("tree", "트리", url(key, ref, "tree", **(rng.keep() if rng else {}))),
                              ("search", "검색", url(key, ref))):
        cls = "chip on" if name == active else "chip"
        out.append(f'<a class="{cls}" href="{ui.addr(ui.esc(href))}">{label}</a>')
    return f'<div class="chips">{"".join(out)}</div>'


def _tabstrip(spec, ref, cur="", action="tree", subpath="", **keep):
    """열어 둔 파일 띠. 목록은 `_tabctx()` 가 갖고 있다(Task 2) — 여기서 다시
    세지 않는다. `cur` 는 지금 보고 있는 파일이고, 파일이 아닌 화면(트리·변경·
    검색)에서는 빈 문자열이라 켜진 탭이 없다 — 그 화면은 대신 `action`·`subpath`·
    `keep`(그 화면이 자기 상태로 치는 질의값)으로 **지금 자신이 어디인지**를
    일러 준다.

    **닫기는 링크다**(JS 없음): 그 경로만 뺀 `t=` 로 같은 자리를 다시 연다.
    파일 화면(`cur` 있음)에서 지금 보고 있는 탭을 닫으면 남은 것 중 **가장
    최근**(목록 끝)으로 가고, 남은 게 없으면 트리로 간다. **다른 탭을 닫으면
    지금 보던 파일(`cur`) 그대로 남는데, 그 화면이 `log`·`blame`·`pick`·`diff`
    중 하나였으면 그 화면과 상태(`follow=1`·`s=`·`a=`/`b=`)도 함께 남는다**
    — `action`·`subpath`·`keep` 이 그 값을 나른다(호출자는 `_file_page` 가
    받는 동명의 키워드로 넘긴다). 예전엔 무조건 `blob` 로 떨어져 기록 목록·
    문자열 기록의 검색어·비교 대상을 잃었다(최종 리뷰 I-3).

    **파일이 아닌 화면에서는 닫아도 화면을 안 떠난다**(spec §4.4 — 주소가 탭
    배치의 전부라는 규율은 닫기에도 적용된다): 트리에서 닫으면 보던 경로
    (`subpath`)에, 변경에서 닫으면 그 `base`에, 검색에서 닫으면 그 질의에
    그대로 남는다. 예전엔 셋 다 트리로 보내 `base=`·`q=` 를 잃었다(리뷰 Important).

    `chrome=0`(iframe 패널)에서는 그리지 않는다 — 그 자리는 이미 남의 칸이다."""
    if not ui.chrome_on():
        return ""
    key = spec["key"]
    _ck, _cref, tabs = _tabctx()
    if not tabs:
        return ""
    out = []
    for p in tabs:
        rest = [x for x in tabs if x != p]
        # 남은 게 없으면 `t=""`(명시적 off) — `t=[]` 는 `url()` 에 `?` 만 남긴다
        # (Task 2 Step 4 의 `explicit_tabs` 계약: `t` 가 인자에 있으면 자동
        # 재부착을 끄지만, 빈 문자열은 값 필터에서 떨어져 아예 안 실린다).
        t_val = rest if rest else ""
        if p == cur:
            close = (url(key, ref, "blob", rest[-1], t=rest) if rest
                     else url(key, ref, "tree", t=""))
        elif cur:
            close = url(key, ref, action, subpath or cur, t=t_val, **keep)
        else:
            close = url(key, ref, action, subpath, t=t_val, **keep)
        name = p.rsplit("/", 1)[-1]
        cls = "codetab on" if p == cur else "codetab"
        out.append(
            f'<span class="{cls}">'
            f'<a class="codetab-n" href="{ui.addr(ui.esc(url(key, ref, "blob", p)))}" '
            f'title="{ui.esc(p)}">{ui.esc(name)}</a>'
            f'<a class="codetab-x" href="{ui.addr(ui.esc(close))}" '
            f'title="{ui.esc(name)} 닫기" aria-label="{ui.esc(name)} 닫기">×</a></span>')
    return f'<div class="codetabs">{"".join(out)}</div>'


def _tab_hidden():
    """GET 폼이 제출되면 action 의 질의가 폼 필드로 통째로 바뀐다 — `url()` 이 붙인 `t=` 도
    같이 사라진다. 열어 둔 탭을 히든 필드로 다시 실어 폼 제출이 탭을 떨구지 않게 한다
    (spec §4.4 — 주소가 탭 배치의 전부라는 규율은 폼에도 적용된다, 최종 리뷰 I-2)."""
    _ck, _cref, tabs = _tabctx()
    return "".join(ui.hidden("t", p) for p in tabs) if len(tabs) > 1 else ""


def _status_pill(code):
    """변경 상태 알약 — 색·말은 `livediff.CODE_LABEL` 하나가 정본이다(복사하지 않는다)."""
    import livediff                 # 순환 회피 — livediff 가 이 모듈을 최상단에서 import 한다
    tone, label = livediff.CODE_LABEL.get(code, ("idle", code))
    return ui.pill(tone, label)


def _merge_base(spec, base, sha):
    """`git merge-base <base> <sha>` — 두 인자는 호출부가 `_single_ref` 를 통과시킨
    값이어야 한다(REV_RE 가 선두 `-` 를 막아 옵션 자리가 안 된다). 실패는 GitError."""
    return gitlog._git(spec["path"], "merge-base", base, sha).strip()


_CHANGED_SET_TTL_SEC = 30
_CHANGED_SET_CACHE = {}         # (repo_key, sha, mb) → (만료 monotonic, {경로: 상태문자})


def _changed_set(spec, sha, base_name):
    """(갈림점 sha, {경로: 상태문자}) — 트리 표식용. 갈림점은 **매번** 잰다(git 1회,
    싼 호출) — base 브랜치가 앞으로 가면 mb 가 바뀌어 캐시 키가 갈리므로 낡은
    표식이 30초를 못 산다. merge-base 가 안 되면(base 부재·갈래 무관) 빈 집합 —
    트리는 표식 없이 그대로 선다. 테스트는 `_CHANGED_SET_CACHE.clear()` 로 비운다."""
    try:
        mb = _merge_base(spec, _single_ref(base_name), sha)
    except (gitlog.GitError, NotFound):
        return "", {}
    if mb == sha:
        return mb, {}
    try:
        return mb, _name_status_cached(spec, mb, sha)
    except gitlog.GitError:
        return mb, {}


def _name_status_cached(spec, frm, to):
    """{경로: 상태문자} — `frm`→`to` 의 이름 상태를 30초 캐시로(`_changed_set` 과 이슈 #1374 비교 범위가 함께 쓴다 —
    키가 (저장소, 끝, 시작) 쌍이라 갈림점 대비 표식과 범위 표식이 같은 칸을 쓴다). 실패는 GitError 그대로."""
    if frm == to:
        return {}
    key = (spec["key"], to, frm)
    now = time.monotonic()
    hit = _CHANGED_SET_CACHE.get(key)
    if hit and hit[0] > now:
        return hit[1]
    st = {p: s for p, (s, _old) in gitlog.name_status(spec["path"], [frm, to]).items()}
    for k in [k for k, (exp, _v) in _CHANGED_SET_CACHE.items() if exp <= now]:
        _CHANGED_SET_CACHE.pop(k, None)                 # 만료분 제거 — 장기 구동에서 sha 쌍마다 남지 않게
    _CHANGED_SET_CACHE[key] = (now + _CHANGED_SET_TTL_SEC, st)
    return st


# 결정 75·C38 — numstat 이 「-」인 줄의 두 말. `.gitattributes` 가 diff 를 끈 파일(`git check-attr diff` 가 unset)은
# 「줄 수 안 셈」과 이 툴팁, 그 밖은 「바이너리」다(결정 39 낱말).
NODIFF_TIP = (".gitattributes 가 이 파일의 diff 를 껐다(예: _wpack_ 빌드 산출물 — 소스는 같은 이름의 XML). "
              "파일 화면에서 본문은 열린다")


def _numstat_txt(n, nodiff=False):
    """증감 수 글(HTML) — `+3 −1`, 「-」면 결정 75 의 두 말 가운데 하나."""
    if not n:
        return ""
    add, dele = n
    if not (add.isdigit() and dele.isdigit()):
        if nodiff:
            return f'<span class="nd" title="{ui.esc(NODIFF_TIP)}">줄 수 안 셈</span>'
        return "바이너리"
    return f"+{add} −{dele}"


def _nodiff(repo_path, paths):
    """`paths` 가운데 `diff` 속성이 unset(`-diff`)인 것 — `git check-attr -z` 한 번. **`repo_path` 작업 트리의
    `.gitattributes` 로 잰다** — `git diff --numstat <a> <b>` 가 「-」를 내는 판정도 커밋 안이 아니라 그 작업 트리의 속성을
    읽기 때문이다(실측: 브랜치 커밋에만 든 `*.dat -diff` 는 numstat 을 「-」로 만들지 않는다). 같은 자리를 읽어야 「줄 수
    안 셈」이 numstat 의 「-」와 맞는다. 실패·빈 입력은 빈 집합이다(그러면 모두 「바이너리」 — 말 하나가 틀릴 뿐 화면은
    선다)."""
    paths = [p for p in paths if p]
    if not paths:
        return set()
    args = ["check-attr", "-z", "diff", "--"] + paths
    try:
        out = gitlog._git(repo_path, *args)
    except gitlog.GitError:
        return set()
    f = out.split("\0")
    return {f[i] for i in range(0, len(f) - 2, 3) if f[i + 2] == "unset"}


def _dash_paths(num, paths):
    """numstat 이 「-」인 경로만 — `_nodiff` 에 넘길 것."""
    out = []
    for p in paths:
        n = num.get(p)
        if n and not (n[0].isdigit() and n[1].isdigit()):
            out.append(p)
    return out


def _dir_head(d, attrs=""):
    """변경 목록의 폴더 소제목(결정 37) — 「/」 뒤 `<wbr>` 로 끝까지 줄을 바꿔 보인다. 이 화면 전용 `.chsect` 다
    (`.rows .sect` 공통 규칙은 그대로 — spec 7절 끝). 말줄임 없음."""
    shown = "/" if d == "/" else "/<wbr>".join(ui.esc(x) for x in d.rstrip("/").split("/")) + "/"
    return f'<div class="sect chsect"{attrs}><span class="p">{shown}</span></div>'


def _folder_groups(paths):
    """[(폴더, [경로…])] — 변경 목록의 화면 순서(폴더 이름 순·그 안 경로 순). 파일·diff 위 띠(결정 85)의 「K번째」가
    같은 순서로 센다."""
    groups = {}
    for p in paths:
        groups.setdefault(posixpath.dirname(p) or "/", []).append(p)
    return [(d, sorted(groups[d])) for d in sorted(groups)]


def _folder_rows(key, ref, paths, st, num, nodiff, mb, sha, *, keep=None, filt=False):
    """폴더 소제목 + 변경 줄들. 폴더 이름 순·그 안 경로 순이다. `filt` 면 「이 목록 거르기」(`codefind.js`
    `lists`)가 읽는 표식(`data-lsect`·`data-lf`)을 단다."""
    rows = []
    for d, group in _folder_groups(paths):
        rows.append(_dir_head(d if d == "/" else d + "/", " data-lsect" if filt else ""))
        for p in group:
            code, old = st.get(p, ("M", None))
            rows.append(_change_row(key, ref, p, code, old, num.get(p), mb, sha, nodiff=p in nodiff,
                                    keep=keep, attrs=f' data-lf="{ui.esc(p)}"' if filt else ""))
    return rows


# 변경 화면 두 갈래(지금 화면·원격 브랜치 화면)가 함께 싣는 꼴 — 폴더 소제목 줄바꿈(결정 37)과 증감 수·파일 이름이
# 잘리지 않게.
_CHANGES_STYLE = ('<style>'
                  '.rows .sect.chsect{flex-wrap:wrap;padding-top:8px}'
                  '.chsect>.p{min-width:0;white-space:normal;overflow-wrap:anywhere;word-break:normal;line-height:calc(18px * var(--uz, 1))}'
                  '.chlist .row-name{overflow-wrap:anywhere}'
                  '.chlist .stat{white-space:nowrap;min-width:max-content}'
                  '.nd{color:var(--muted);text-decoration:underline dotted;text-underline-offset:2px}'
                  '</style>')


def _change_row(key, ref, path, code, old, n, mb, sha, *, nodiff=False, keep=None, attrs=""):
    """변경 파일 행. **행 본체가 링크다**(`a.row-main`, meetings 목록과 같은 관용구)
    — 폰에서 「파일·diff·이력」 인라인 링크만 두면 44px 타깃이 하나도 없다(8199
    after 스윕 실측: 폰 small 291건, 전부 이 행의 14px 링크). 감사 I 의
    `.row:has(>a.row-main){min-height:44px}` 가 이 모양을 잰다. 곁 링크는 인라인
    그대로다(1회차 E3-24 — 인라인 링크는 44 로 안 키운다).

    **삭제(D)는 diff 가 본체다** — 그 경로는 이 ref 의 스냅샷에 없어 blob·log 가
    404 다. diff 는 `norm_path` 만 거치므로 옛 경로도 연다."""
    keep = keep or {}
    bits = []
    if old:
        bits.append(f'← <code>{ui.esc(old)}</code>')
    ns = _numstat_txt(n, nodiff)
    if ns:
        bits.append(f'<span class="stat">{ns}</span>')
    diff = url(key, ref, "diff", path, a=mb, b=sha, **keep)
    if code == "D":
        main_href, side = diff, ""
    else:
        main_href = url(key, ref, "blob", path, **keep)
        side = (f'<div class="meta"><a href="{ui.addr(ui.esc(diff))}">diff</a> · '
                f'<a href="{ui.addr(ui.esc(url(key, ref, "log", path)))}">이력</a></div>')
    detail = f'<div class="row-detail">{" · ".join(bits)}</div>' if bits else ""
    return (f'<div class="row"{attrs}><a class="row-main" href="{ui.addr(ui.esc(main_href))}">'
            f'<div class="row-name">{_status_pill(code)} {ui.esc(posixpath.basename(path))}</div>'
            f'{detail}</a>{side}</div>')


def _committed_card(spec, ref, sha, base, mb):
    """갈림점 대비 커밋된 변경. `gitlog.name_status` 지 `changed_files` 가 아니다 —
    후자는 `--diff-filter=d` 로 삭제를 떨구는데(rg 인자용), 지운 파일을 숨기는
    변경 목록은 거짓말이다. 상한을 넘으면 잘랐다고 말한다(livediff 와 같은 계약)."""
    import livediff                 # 순환 회피
    key = spec["key"]
    st = gitlog.name_status(spec["path"], [mb, sha])
    num = livediff.parse_numstat_z(
        gitlog._git(spec["path"], "diff", "--numstat", "-z", mb, sha, "--"))
    paths = sorted(st)
    total = len(paths)
    paths = paths[:CHANGES_MAX]
    adds = dels = 0
    for p in paths:
        n = num.get(p)
        if n and n[0].isdigit() and n[1].isdigit():
            adds += int(n[0])
            dels += int(n[1])
    note = ""
    if total > CHANGES_MAX:
        note = ui.alert("목록을 잘랐다", f"변경 파일 {total:,}개 중 앞 {CHANGES_MAX}개만 보인다.",
                        "트리·검색(변경분만 칸)으로 나머지에 닿아라.")
    if not paths:
        return (f'<div class="card"><p class="meta">기준 <code>{ui.esc(base)}</code> 갈림점 '
                f'<code>{ui.esc(mb[:10])}</code></p>{ui.empty("갈림점 이후 바뀐 파일이 없다")}</div>')
    rows = _folder_rows(key, ref, paths, st, num, _nodiff(spec["path"], _dash_paths(num, paths)),
                        mb, sha)
    # `<p class="meta">` 가 `.rows` 앞에 선다 — 감사 K 의 `.card>.rows:first-child`
    # 규칙(머리 없는 목록 카드)은 이 카드에 안 걸린다(요약 줄이 머리다).
    summary = (f'<p class="meta">기준 <code>{ui.esc(base)}</code> 갈림점 '
               f'<code title="{ui.esc(mb)}">{ui.esc(mb[:10])}</code> · 변경 {total:,}개 · '
               f'+{adds:,} −{dels:,}{f" (앞 {CHANGES_MAX}개 합)" if total > CHANGES_MAX else ""}</p>')
    return f'<div class="card">{note}{summary}<div class="rows chlist">{"".join(rows)}</div></div>'


def _uncommitted_card(spec, ref):
    """브랜치를 **정확히 하나의 워크트리**가 잡고 있을 때만 그 워크트리의 미커밋
    변경(`livediff.changes(…, VIEW_WT)`). 행은 `/code` 작업 트리 파일 화면으로
    간다(#746) — 단 이 ref 가 작업 트리 모드(본 체크아웃이 아닌 워크트리 하나)일
    때만이다(P2). 본 체크아웃(main·develop)의 미커밋은 여전히 `/live` 로 간다 —
    그 ref 의 blob 은 `_wt_of` 가 본 체크아웃을 작업 트리 모드에서 빼(skip_main)
    늘 커밋본만 열므로, 미커밋 행을 `/code` 로 보내면 커밋 스냅샷을 미커밋인
    척 보여주는 거짓 화면이 된다. 지운 파일(`D`)도 같은 `/code` 주소로 보낸다 —
    그 경로는 스냅샷(HEAD)에 있어 관문을 지나고, 파일 화면의 `_wt_gone` 이
    "작업 트리에서 지웠다"를 말하고 그 변경으로 이어 준다(`wtdiff` 로 곧장
    보내면 안 된다 — 브랜치에서 이미 커밋으로 더하고 미커밋으로 지운 파일은
    갈림점 diff 에 없어 404 다, 2026-09-23 대조). sha 로 연 뷰·워크트리 없는
    브랜치엔 카드도 안내도 없다.

    판정은 `_solo_wt` 다(P17c) — `_wt_of`(이슈 #746 작업 트리 보기)와 같은 판정
    한 벌을 쓴다. **본 체크아웃 제외는 카드 자체엔 안 얹는다** — 이 카드는
    종전부터 본 체크아웃(develop·main)에도 서고(`/live` 관전 링크), 그 동작은
    이 리팩토링으로 바뀌면 안 된다 — 갈리는 건 행의 목적지뿐이다. 목적지 판정은
    `wt.path` 가 본 체크아웃인지 realpath 로 직접 비교한다 — `_solo_wt(...,
    skip_main=True)` 를 다시 부르면 같은 값이 나오지만 캐시 없는 `livediff.
    worktrees()` 서브프로세스가 한 번 더 뜬다(위 `wt` 가 이미 그 결과를 쥐고
    있다, `_solo_wt`·`_wt_of` M6 주석과 같은 이유)."""
    import livediff                 # 순환 회피
    wt = _solo_wt(spec, ref)
    if wt is None:
        return _spread_card(spec, ref)
    wt_mode = not wt.main if wt.pc else os.path.realpath(wt.path) != os.path.realpath(spec["path"])
    head = (f'<div class="card"><div class="card-head"><span class="card-title">'
            f'미커밋 — 워크트리 {ui.esc(wt.slug)}</span>'
            f'<a href="{ui.addr(ui.esc(livediff.url(wt.slug)))}">{ui.icon("visibility")} 관전 화면</a></div>')
    try:
        ch = _far_pair(wt)[1] if wt.pc else livediff.changes(wt, livediff.VIEW_WT)
    except _Committed as e:
        return head + ui.alert("같은 이름의 다른 브랜치다", str(e)) + "</div>"
    except livediff.Unknown as e:
        return head + ui.alert("미커밋 — 모름", str(e)) + "</div>"
    except Exception as e:  # noqa: BLE001 — 카드 하나가 커밋 카드까지 「조회 실패」 로 끌지 않게
        return head + ui.alert("미커밋 조회 실패", str(e) or e.__class__.__name__) + "</div>"
    head += livediff._away_note(wt, ch)
    if not ch.rows:
        return head + ui.empty("미커밋 변경 없음") + "</div>"
    rows = []
    nodiff = _nodiff(spec["path"] if wt.pc else wt.path, [c.path for c in ch.rows if c.add and not (str(c.add).isdigit()
                                                                       and str(c.dele).isdigit())])
    for c in ch.rows:
        href = (url(spec["key"], ref, "blob", c.path) if wt_mode
                else livediff.url(wt.slug, "f", c.path, view=livediff.VIEW_WT))
        detail = " · ".join(b for b in (f'← <code>{ui.esc(c.orig)}</code>' if c.orig else "",
                                        _numstat_txt((c.add, c.dele), c.path in nodiff) if c.add else "") if b)
        rows.append(f'<div class="row"><a class="row-main" href="{ui.addr(ui.esc(href))}">'
                    f'<div class="row-name">{_status_pill(c.code)} '
                    f'{ui.esc(c.path)}</div>'
                    + (f'<div class="row-detail">{detail}</div>' if detail else "")
                    + '</a></div>')
    note = ""
    if ch.truncated:
        note = ui.alert("목록을 잘랐다", f"미커밋 {ch.total:,}개 중 앞 {livediff.LIST_MAX}개만 보인다.",
                        "나머지는 관전 화면에서.")
    return (head + note + f'<p class="meta">HEAD 대비 미커밋 {ch.total:,}개</p>'
            f'<div class="rows">{"".join(rows)}</div></div>')


def render_changes(spec, ref, sha, q):
    """`/code/<repo>/<ref>/changes[?base=]` — IDE 의 「변경된 파일」 창(이슈 #695 M).
    **git 만 쓴다**(스냅샷 없음). `base` 는 화면에서 그대로 오는 값이고 git argv 한
    칸이 된다 — `_changed_scope` 가 적어 둔 `--output=<경로>` 사고와 같은 자리라
    git 앞에 `_single_ref` 가 선다. 규칙 밖이면 git 0회로 경고만(200).

    ref 가 base 자신이거나 그 뒤에 있으면(mb == sha) 「바뀐 파일 없음」이 아니라
    「갈라진 커밋이 없다」 다 — 앞 말은 "다 머지됐다" 로 읽히는 거짓이다.

    같은 이름 로컬이 없는 원격 브랜치(기준 자신 빼고)는 원격 브랜치 변경 화면(`_remote_changes`)이다
    (이슈 #1374 결정 73)."""
    if ref != f'origin/{spec["base"]}' and remotebranch.is_remote_only(spec, ref):
        return _remote_changes(spec, ref, sha, q)
    key = spec["key"]
    base_raw = _first(q, "base").strip() or spec["base"]
    # 폼은 **한 줄 소형**이다(`.basebar`) — 검색창 모양(`.searchbar`)으로 두면 머리
    # 카드에서 가장 큰 요소가 되어 "여기에 검색어를 치는 화면" 으로 읽힌다(8199 눈
    # 확인 실측). base 는 어쩌다 한 번 바꾸는 값이라 라벨 「기준」 + 짧은 칸이면 된다.
    form = (f'<form class="basebar" method="get" action="{ui.addr(ui.esc(url(key, ref, "changes")))}">'
            f'<label for="codebase">기준</label>'
            f'<input type="text" id="codebase" name="base" value="{ui.esc(base_raw)}" '
            f'placeholder="브랜치·태그·sha" aria-label="견줄 base" autocomplete="off">'
            f'{_tab_hidden()}'
            # 단추는 글자 「적용」 — 돋보기는 같은 화면군의 진짜 코드 검색과 헷갈렸다(#760 G4-19).
            f'<button type="submit" class="btn" title="이 기준으로 다시 본다">적용</button></form>')
    head = (f'<div class="card"><p class="meta">{ui.esc(spec["label"])} · <code>{ui.esc(ref)}</code> '
            f'<span title="{ui.esc(sha)}">{ui.esc(sha[:10])}</span> · '
            f'<a href="{ui.base()}/code">다른 ref</a></p>'
            f'{_nav_chips(spec, ref, "changes")}{form}</div>')

    def page(*cards):
        # `base` 는 **질의에 실제로 있었을 때만** 되싣는다 — `_first` 가 비었으면
        # `url()` 의 값 필터가 걸러 이전과 같은 「base 없음」 주소로 남는다
        # (기본값 `spec["base"]` 를 여기서 주입하면 안 쓴 것도 쓴 것처럼 실린다).
        # 레일은 스냅샷을 스스로 안 잡는다 — `get_snap` 이 아니라 `codecache.load`
        # (완성된 것만, 없으면 None). `snapshot()` 을 부르면 이 화면을 열 때마다
        # `git archive` 가 뜬다(#695 M 을 되돌린다).
        rail = _rail(spec, ref, sha, codecache.load(spec["key"], sha), "", q)
        strip = _tabstrip(spec, ref, action="changes", base=_first(q, "base").strip())
        # 부제에 「· 변경」 을 또 달지 않는다 — 큰 제목이 이미 「변경」 이고, 폰에선 그 반복이
        # 부제를 세 줄로 불리며 「변⏎경」 으로 갈랐다(#760 G4-16).
        return Resp(200, ui.page("변경", rail + strip + head + "".join(cards) + _CHANGES_STYLE, active="/code",
                                 subtitle=f'{spec["label"]} · {ref}'))
    try:
        base = _single_ref(base_raw)
    except NotFound as e:
        return page(ui.alert("견줄 base 를 받지 않았다", str(e),
                             "base 는 단일 ref(브랜치·태그·sha)여야 한다 — git 을 부르지 않았다."))
    try:
        mb = _merge_base(spec, base, sha)
    except gitlog.GitError as e:
        return page(ui.alert("갈림점을 못 잡았다", f"merge-base {base} {ref}: {e}",
                             "base 를 이 저장소에 있는 ref 로 바꿔라."))
    if mb == sha and ref == base:
        # 랜딩 첫 행(본 체크아웃의 trunk)·ref 폼 기본값이 여기로 온다 — base 자신에게
        # "base 를 바꿔라" 는 경고는 틀린 조언이다(리뷰 Important 2). 중립 문구로.
        none = ui.empty(f"{ref} 은 base 자신이라 갈라진 커밋이 없다 — 트리·검색 칩, 또는 아래 미커밋 카드로")
        main = f'<div class="card">{none}</div>'
    elif mb == sha:
        main = ui.alert("갈라진 커밋이 없다",
                        f"기준 {base} 와 갈라진 커밋이 없다 — 이 ref 가 base 뒤에 있다.",
                        "견줄 base 를 바꿔라.")
    else:
        main = _committed_card(spec, ref, sha, base, mb)
    return page(main, _uncommitted_card(spec, ref) + _unknown_card(spec, ref))


# ── 원격 브랜치 변경 화면(이슈 #1374 Task 8 — spec 5.3·5.4, 결정 3·30~32·35·37·48~55·73·75·81·83·88~90·95) ──────
#
# 같은 이름 로컬이 없는 `origin/*`(기준 자신 빼고)의 변경 화면이다(결정 73). 비교 칸 셋(본 뒤 올라온 것 또는 지난번 본
# 것 · 마지막 커밋 · 기준에서 갈라진 뒤)과 그 범위의 커밋·파일, 그리고 본 기록(`codeseen`) 적기·되돌리기를 그린다.
# 범위는 주소 `from`·`to`·`mode` 에 박히고(첫 GET 은 `replaceState` 로 넣는다 — 결정 51), GET 이 범위를 정한 뒤 같은
# 요청 안에서 그린 끝 `to` 를 적는다(결정 50). 트리·파일·diff 는 적지 않는다(결정 48 — 이 함수만 `record` 를 부른다).

_RC_STYLE = ('<style>'
             '.seg{display:inline-flex;flex-wrap:wrap;max-width:100%;margin:2px 0 10px;border:1px solid var(--border);'
             'border-radius:6px;overflow:hidden}'
             '.seg>a{padding:6px 10px;text-decoration:none;color:inherit;border-right:1px solid var(--border);'
             'font-size:calc(13px * var(--uz, 1));min-height:32px;box-sizing:border-box;display:inline-flex;align-items:center;gap:4px}'
             '.seg>a:last-child{border-right:0}'
             '.seg>a[aria-current=true]{background:var(--accent);color:var(--accent-ink);font-weight:600}'
             '.seg .n{font-variant-numeric:tabular-nums;white-space:nowrap}'
             '.chnote{margin:4px 0 8px}.chnote b{color:var(--text)}'
             '.chwarn{margin:4px 0;color:var(--text)}'
             '.seenline{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:6px 0 8px}'
             '.seenline>p{margin:0;flex:1 1 260px;min-width:0;font-size:calc(13px * var(--uz, 1))}'
             '.seenform{display:inline}'
             '.chacts{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}'
             '.chacts form{display:inline}'
             '.chblk{margin-top:14px}'
             '.rows .sect.chh{flex-wrap:wrap;color:var(--text);font-size:calc(13px * var(--uz, 1))}'
             '.chh .grow{flex:1}.chh .right{font-weight:400;color:var(--muted);white-space:normal}'
             '.lfbar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:6px 12px}'
             '.lfbar>label{font-size:calc(12px * var(--uz, 1));color:var(--muted);white-space:nowrap}'
             '.lfbar>input{flex:0 1 240px;min-width:0}'
             '[data-lfilt] [hidden]{display:none!important}'
             '@media (prefers-reduced-motion:reduce){.msr.spin{animation:none}}'
             '</style>')
_RC_LOG_FMT = "%H%x1f%an%x1f%cI%x1f%P%x1f%s"
_SHA40_RE = re.compile(r"^[0-9a-f]{40}$")


def _rc_code(sha):
    return f'<code title="{ui.esc(sha)}">{ui.esc(sha[:10])}</code>'


def _rc_count(path, *args):
    return int((gitlog._git(path, "rev-list", "--count", *args) or "0").strip() or 0)


def _rc_parent1(path, sha):
    """첫 부모 sha — 뿌리 커밋이면 자기 자신(빈 범위)."""
    rc, out, _err = gitlog._run(path, "rev-parse", "--verify", "--quiet", f"{sha}^1")
    return out.strip() if rc == 0 and out.strip() else sha


def _rc_names(path, frm, to):
    if frm == to:
        return []
    return [x for x in gitlog._git(path, "diff", "--name-only", "-z", frm, to, "--").split("\0") if x]


def _rc_head_state(spec, ref, to, frm="", mode=""):
    """결정 88 의 한 줄 — (`origin/<브랜치>` 가 `to` 보다 앞선 커밋 수, 그 줄 HTML). 앞서지 않았거나 판정할 수 없으면
    (0, "")(목록에 없는 이름·지워진 원격·못 찾는 sha). 화면을 저절로 다시 그리지 않는다 — 「다시 그리기」 링크만
    단다(같은 `from`·`mode` 에서 `to` 를 뺀다)."""
    if not (ref.startswith("origin/") and _SHA40_RE.match(to or "") and remotebranch.listed(spec, ref)):
        return 0, ""
    try:
        tip = gitlog.resolve(spec["path"], ref)
        n = 0 if tip == to else _rc_count(spec["path"], f"{to}..{tip}")
    except (gitlog.NotFound, gitlog.GitError):
        return 0, ""
    if n < 1:
        return 0, ""
    redraw = url(spec["key"], ref, "changes", **{"from": frm, "mode": mode})
    return n, (f'<div class="alert" role="status"><b>{ui.icon("warning")} 받는 동안 이 브랜치에 커밋 {n:,}개가 더 왔다</b>'
               f'이 화면은 열 때의 끝 커밋 {_rc_code(to)} 까지 그렸고(주소의 to=), 본 것도 거기까지만 적었다 — '
               f'「다시 그리기」는 같은 시작에서 새 끝 커밋까지 그리고 그 끝까지 적는다.'
               f'<div class="why"><a class="btn sm" href="{ui.addr(ui.esc(redraw))}">{ui.icon("refresh")} '
               f'다시 그리기</a></div></div>')


def changes_fragment(key, q):
    """받기 조각(`fetchstate.SCREENS["changes"]`, spec 5.3) — `b`·`to`(+`from`·`mode`)로 `ahead` 와 `head_state_html`."""
    first = lambda k: (q.get(k) or [""])[0]  # noqa: E731
    spec = config.merge_repo(key)
    if spec is None:
        return {"ahead": 0, "head_state_html": ""}
    n, html_ = _rc_head_state(dict(spec, key=key), first("b"), first("to"), first("from"), first("mode"))
    return {"ahead": n, "head_state_html": html_}


fetchstate.SCREENS["changes"] = changes_fragment


def _rc_seen_label(base, files, own):
    """결정 31 — 칸 수는 두 목록의 합, 이 브랜치 몫이 다르면 괄호, 0 이면 「<기준> 것만 N파일」."""
    if files and not own:
        return f"{base} 것만 {files:,}파일"
    return f"{files:,}파일" + ("" if own == files else f"(이 브랜치 {own:,})")


def _rc_form(action, fields, label, tip):
    hidden = "".join(ui.hidden(k, v) for k, v in fields.items())
    return (f'<form method="post" action="{ui.url(action)}" class="seenform">{ui.hidden("token", _token())}{hidden}'
            f'<button class="btn sm ghost" type="submit" title="{ui.esc(tip)}">{ui.esc(label)}</button></form>')


def _rc_commits(spec, frm, to, *, forced=False):
    """결정 54 — 첫 부모 줄 `COMMIT_ROWS` 줄, 소제목 「커밋 N개」(범위 전부), 머지 줄의 「들여온 커밋 M개」(그 범위 안
    `<시작>..<머지>` − `<시작>..<머지>^1` − 1 — 보이는 줄만 센다). 넘치면 `/git/<키>/<시작>..<끝>` 범위 화면 줄(C35 —
    이력 화면에는 첫 부모만 보이는 매개변수가 없다)."""
    path, key, cap = spec["path"], spec["key"], remotebranch.COMMIT_ROWS
    if frm == to:
        return '<div class="chblk"><div class="rows">' + ui.empty("이 범위에 커밋이 없다") + '</div></div>'
    total = _rc_count(path, f"{frm}..{to}")
    fp_total = _rc_count(path, "--first-parent", f"{frm}..{to}")
    raw = gitlog._git(path, "log", "--first-parent", f"--max-count={cap}", f"--format={_RC_LOG_FMT}", f"{frm}..{to}",
                      "--")
    rows = []
    for line in raw.splitlines():
        f = line.split("\x1f")
        if len(f) < 5:
            continue
        c, author, at, parents, subject = f[0], f[1], f[2], f[3].split(), f[4]
        merge = ""
        if len(parents) > 1:
            brings = _rc_count(path, f"{frm}..{c}") - _rc_count(path, f"{frm}..{c}^1") - 1
            merge = f" · 머지 커밋 · 들여온 커밋 {max(brings, 0):,}개"
        rows.append(f'<a class="row" href="{ui.base()}/git/{ui.esc(key)}/{ui.esc(c)}" '
                    f'title="그 커밋 화면 — 그 커밋 하나가 바꾼 파일만"><div class="row-main">'
                    f'<div class="row-name">{ui.esc(subject)}</div><div class="row-detail">{_rc_code(c)} · '
                    f'{ui.esc(author)} · 커밋 {ui.esc(remotebranch.when(at))}{merge}</div></div></a>')
    if fp_total > cap:
        label = "바로 쌓인 커밋" if fp_total < total else "커밋"
        rows.append(f'<a class="row" href="{ui.base()}/git/{ui.esc(key)}/{ui.esc(frm)}..{ui.esc(to)}" '
                    f'title="같은 범위의 커밋 목록 화면"><div class="row-main"><div class="row-name">'
                    f'{label} {fp_total - cap:,}줄 더 — 커밋 목록 화면에서</div></div></a>')
    right = []
    if fp_total < total:
        right.append(f"이 브랜치에 바로 쌓인 {fp_total:,}줄 — 머지 커밋 줄에 들여온 커밋 수")
    if forced:
        right.append("본 커밋에서 갈라져 나온 뒤")
    head = (f'<div class="sect chh"><span class="t">커밋 {total:,}개</span><span class="grow"></span>'
            f'<span class="right">{ui.esc(" · ".join(right))}</span></div>')
    return f'<div class="chblk"><div class="rows">{head}{"".join(rows)}</div></div>'


def _rc_block(spec, ref, ctx, paths, total, *, title="", right="", grp="", fold="", fid="lf"):
    """파일 목록 한 덩이 — 소제목, 300 상한 경고, `LIST_FILTER_MIN` 이상이면 「이 목록 거르기」(결정 55), 폴더 소제목 +
    변경 줄. `fold` 가 있으면 줄을 접이 안에 둔다 — 소제목(`title`)이 있으면 소제목·거르기 칸은 접이 밖(친 동안 접이를
    펼친다), 없으면 접이 이름이 `fold` 이고 칸도 접이 안이다. 줄 주소에 `from`·`to`·`mode`·`grp` 를 잇는다(Task 9)."""
    st, num, nodiff, frm, to, mode = ctx
    filt = total >= remotebranch.LIST_FILTER_MIN
    rows = "".join(_folder_rows(spec["key"], ref, paths, st, num, nodiff, frm, to,
                                keep={"from": frm, "to": to, "mode": mode, "grp": grp}, filt=filt))
    cap = (ui.alert("목록을 잘랐다", f"바뀐 파일 {total:,}개 중 앞 {remotebranch.FILES_MAX}개만 보인다.",
                    "나머지는 트리·검색(변경분만 칸)으로 닿아라.") if total > remotebranch.FILES_MAX else "")
    bar = (f'<div class="lfbar"><label for="{fid}">이 목록 필터</label><input type="search" id="{fid}" data-lfin '
           f'autocomplete="off" spellcheck="false" placeholder="파일·폴더 이름 일부" aria-describedby="{fid}-n">'
           f'<span class="meta" id="{fid}-n" data-lfcnt role="status">{len(paths):,}개</span></div>') if filt else ""
    attr = " data-lfilt" if filt else ""
    head = (f'<div class="sect chh"><span class="t">{ui.esc(title)}</span><span class="grow"></span>'
            f'<span class="right">{ui.esc(right)}</span></div>') if title else ""
    summ = f'<summary>{ui.esc(fold)}</summary>'   # 꺾쇠는 셸 접이 표식 하나(#1970) — 앞에 또 그리면 둘이 된다
    if fold and title:
        return (f'<div class="chblk"{attr}><div class="rows chlist">{head}{bar}</div>{cap}'
                f'<details class="fold-inline" data-lfold>{summ}<div class="rows chlist">{rows}</div></details></div>')
    if fold:
        return (f'<div class="chblk"{attr}><details class="fold-inline">{summ}{cap}'
                f'<div class="rows chlist">{bar}{rows}</div></details></div>')
    return f'<div class="chblk"{attr}>{cap}<div class="rows chlist">{head}{bar}{rows}</div></div>'


def _rc_older(spec, ref, rng, hist, cur_commits, cur_files):
    """결정 90 — 지금 범위의 시작보다 앞선 본 기록. 하나면 링크 한 줄과 「얼마나 넓은지」, 여럿이면 접이. 셈은 셈 캐시
    (결정 81)를 먼저 쓰고 없는 것은 `COUNTS_BUDGET_SEC` 안에서만 센다 — 넘으면 그 줄은 셈 없이 링크만 선다."""
    import codeseen
    idx = next((i for i in range(len(hist) - 1, -1, -1) if hist[i].sha == rng.frm), None)
    if idx is None:
        return ""
    older, seen = [], {rng.frm, rng.to}
    for h in reversed(hist[:idx]):
        if h.sha not in seen:
            seen.add(h.sha)
            older.append(h)
    t0 = time.monotonic()
    rows, oldest = [], ""
    for h in older:
        try:
            full = gitlog.resolve(spec["path"], h.sha)
        except (gitlog.NotFound, gitlog.GitError):
            continue
        c = codeseen.cached_counts(spec, full, rng.to)
        if c is None and time.monotonic() - t0 < codeseen.COUNTS_BUDGET_SEC:
            try:
                c = codeseen.compute_counts(spec, full, rng.to)
            except gitlog.GitError:
                c = None
        detail = (f'<div class="row-detail">커밋 {c.commits:,}개 · 파일 {c.files:,}개 — 지금 범위보다 커밋 '
                  f'{c.commits - cur_commits:,}개 · 파일 {c.files - cur_files:,}개 더 넓다</div>') if c else ""
        href = url(spec["key"], ref, "changes", **{"from": full, "mode": "since", "to": rng.to})
        rows.append(f'<a class="row" href="{ui.addr(ui.esc(href))}"><div class="row-main"><div class="row-name">'
                    f'더 앞에 본 때부터 보기 — {ui.esc(remotebranch.when(h.at))} 에 본 커밋 {_rc_code(full)} 부터'
                    f'</div>{detail}</div></a>')
        oldest = h.at
    if not rows:
        return ""
    if len(rows) == 1:
        return f'<div class="rows">{rows[0]}</div>'
    return (f'<details class="fold-inline"><summary>더 앞에 본 기록 {len(rows)}개 — 가장 앞은 '
            f'{ui.esc(remotebranch.when(oldest))}</summary><div class="rows">{"".join(rows)}</div></details>')


def _rc_forced(spec, sp):
    """결정 52 — 강제로 바뀜 주의 줄과 빠진 커밋(10개까지 제목과 함께)."""
    shown = sp.missing[:10]
    subj = {}
    if shown:
        try:
            raw = gitlog._git(spec["path"], "log", "--no-walk=unsorted", "--format=%H%x1f%s", *shown, "--")
            subj = dict(line.split("\x1f", 1) for line in raw.splitlines() if "\x1f" in line)
        except gitlog.GitError:
            subj = {}
    items = ", ".join(f'{_rc_code(c)} {ui.esc(subj.get(c, ""))}' for c in shown)
    more = f" 외 {sp.missing_total - len(shown):,}개" if sp.missing_total > len(shown) else ""
    return (f'<div class="alert" role="status"><b>{ui.icon("warning")} 강제로 바뀜</b> — 본 커밋이 지금 끝 커밋의 조상이 '
            f'아니다. 누가 브랜치를 덮어썼다. 본 커밋에만 있던 커밋 {sp.missing_total:,}개가 빠졌다: {items}{more}</div>')


def _remote_changes(spec, ref, sha, q):
    """원격 브랜치 변경 화면(이슈 #1374 Task 8). `sha` 는 지금 `origin/<브랜치>` 끝이다. 열 때 받기를 띄우고
    (기다리지 않는다 — 결정 16), 범위를 정해 그린 뒤 같은 요청에서 그린 끝을 적는다(결정 50)."""
    import codeseen
    import livediff                 # 순환 회피
    import remoteview
    import tracker                  # codeview 는 tracker 를 머리에서 싣지 않는다
    key, path, base = spec["key"], spec["path"], spec["base"]
    fetchstate.kick(key)
    conn = tracker.connect()
    try:
        hist = codeseen.history(conn, key, ref)
    finally:
        conn.close()
    rng = codeseen.resolve_range(spec, ref, sha, q, hist)
    notes = [n for n in rng.note.split("\n") if n]
    # 기준 칸(대응표 28) — 갈라진 뒤 칸 안의 「기준」 + 「적용」. 기본은 원격 기준 `origin/<base>` 이고, 다른 값은
    # `_single_ref` 를 지난 것만 갈라진 뒤 칸의 시작을 바꾼다(`resolve_range` 는 `base=` 를 읽지 않는다).
    dflt = f"origin/{base}"
    base_raw = _first(q, "base").strip()[:200]
    base_ref, base_name = dflt, base
    if base_raw and base_raw != dflt:
        try:
            base_ref = base_name = _single_ref(base_raw)
        except NotFound:
            notes.append(f"견줄 기준을 받지 않았다 — 「{base_raw[:60]}」 은 단일 ref(브랜치·태그·sha)가 아니라 "
                         f"{dflt} 와 견준다.")
            base_raw = ""
    else:
        base_raw = ""
    mb_b = None
    try:
        mb_b = _merge_base(spec, base_ref, rng.to)
    except gitlog.GitError as e:
        if base_ref != dflt:
            notes.append(f"갈라진 곳을 못 잡았다 — merge-base {base_ref}: {e}. {dflt} 와 견준다.")
            base_ref, base_name, base_raw = dflt, base, ""
            try:
                mb_b = _merge_base(spec, base_ref, rng.to)
            except gitlog.GitError:
                mb_b = None
    if rng.mode == "base" and mb_b and mb_b != rng.frm:
        rng = dataclasses.replace(rng, frm=mb_b)
    frm, to, mode = rng.frm, rng.to, rng.mode
    seen_to = next((h for h in reversed(hist) if h.sha == to), None)
    seen_frm = next((h for h in reversed(hist) if h.sha == frm), None)

    # 비교 칸 셋(결정 30) — 앞 칸은 지금 범위가 본 뒤/지난번이면 그것, 아니면 기본 규칙이 그 칸을 세울 때만.
    sp = None
    if mode in ("since", "again"):
        first_rng = rng
        sp = codeseen.split(spec, frm, to, base)
        first_lab = _rc_seen_label(base, sp.only_total + sp.dev_total, sp.only_total)
    else:
        d = codeseen.resolve_range(spec, ref, sha, {"to": [to]}, hist)
        first_rng, first_lab = None, ""
        if d.mode in ("since", "again"):
            try:
                c = codeseen.compute_counts(spec, d.frm, to)
                first_rng, first_lab = d, _rc_seen_label(base, c.files, c.own_files)
            except gitlog.GitError:
                first_rng = None
    frm_last = _rc_parent1(path, to)
    n_last = len(_rc_names(path, frm_last, to))
    n_base = len(_rc_names(path, mb_b, to)) if mb_b else 0
    tabs = []
    if first_rng is not None:
        tabs.append((first_rng.mode, "본 뒤 올라온 것" if first_rng.mode == "since" else "지난번 본 것", first_lab,
                     url(key, ref, "changes", **{"from": first_rng.frm, "to": to, "mode": first_rng.mode})))
    tabs.append(("last", "마지막 커밋", f"{n_last:,}파일",
                 url(key, ref, "changes", **{"from": frm_last, "to": to, "mode": "last"})))
    tabs.append(("base", f"{base_name} 에서 갈라진 뒤", f"{n_base:,}파일",
                 url(key, ref, "changes", **{"from": mb_b or "", "to": to, "mode": "base", "base": base_raw})))
    on = ' aria-current="true"'
    seg = ('<div class="seg" role="group" aria-label="무엇과 비교하나">'
           + "".join(f'<a href="{ui.addr(ui.esc(h))}"{on if m == mode else ""}>'
                     f'{ui.esc(name)} <span class="n">· {ui.esc(n)}</span></a>' for m, name, n, h in tabs)
           + '</div>')

    here = {"from": frm, "to": to, "mode": mode, "base": base_raw}
    back = url(key, ref, "changes", **here)

    # 본 기록 적기(결정 48·50) — 범위를 정한 뒤 같은 요청 안에서. 보류된 끝이면 `record` 가 None.
    rid, rec_err, before = None, "", (hist[-1] if hist else None)
    hist2 = hist
    conn = tracker.connect()
    try:
        rid = codeseen.record(conn, key, ref, to, path=path)
        hist2 = codeseen.history(conn, key, ref)
    except Exception as e:  # noqa: BLE001 — 본 기록을 못 적어도 화면은 선다(그 사실을 줄로 말한다)
        rec_err = f"{e.__class__.__name__}: {e}"
    finally:
        conn.close()
    fields = {"repo": key, "branch": ref, "to": to, "back": back}
    if rec_err:
        seenline = f'<p class="meta chwarn">{ui.icon("warning")} 본 기록을 적지 못했다 — {ui.esc(rec_err[:160])}</p>'
    elif hist2 and hist2[-1].id == rid and hist2[-1].sha != to:
        # 그린 끝이 맨 끝 본 기록의 조상(옛 탭·옛 `to`) — `record` 가 본 기록을 뒤로 돌리지 않았다(머지 전 리뷰).
        prior = hist2[-1]
        seenline = (f'<div class="seenline" role="status"><p>끝 커밋 {_rc_code(to)} 은 본 기록 맨 끝 '
                    f'{_rc_code(prior.sha)}({ui.esc(remotebranch.when(prior.at))}) 보다 앞이라 본 기록을 뒤로 돌리지 '
                    f'않았다 — 본 기록은 그대로다.</p></div>')
    elif rid is None:
        prior = hist2[-1] if hist2 else None
        tail = (f"본 기록은 그대로 {_rc_code(prior.sha)}({ui.esc(remotebranch.when(prior.at))})이다." if prior
                else "본 기록은 그대로 없다(처음 보는 브랜치).")
        seenline = (f'<div class="seenline" role="status"><p><b>되돌려 뒀다 — 끝 커밋 {_rc_code(to)} 은 다시 열어도 본 '
                    f'것으로 적지 않는다.</b> 어느 탭·기기에서 열어도 같다. {tail} 새 커밋이 올라오면 그다음 열 때 그 '
                    f'끝까지 적는다.</p>'
                    + _rc_form("/code/seen/mark", fields, "지금 본 것으로 적기",
                               f"보류를 풀고 끝 커밋 {to[:10]} 까지 본 것으로 적는다") + '</div>')
    else:
        undo = _rc_form("/code/seen/undo", dict(fields, row=str(rid)), "되돌리기",
                        "이 기록을 지우고 앞 기록으로 돌린다 — 이 끝 커밋은 다시 열어도 적지 않는다")
        if before is not None and before.sha == to:
            msg = (f"끝 커밋 {_rc_code(to)} 까지는 {ui.esc(remotebranch.when(before.at))} 에 본 것으로 적혀 있다 — "
                   f"새 커밋이 없어 이번에는 더 적지 않았다.")
        else:
            at = hist2[-1].at if hist2 else ""
            msg = (f"이 화면을 열어 지금 끝 커밋 {_rc_code(to)} 까지 본 것으로 적었다({ui.esc(remotebranch.when(at))}). "
                   f"다음에는 그 뒤로 올라온 것을 센다.")
        seenline = f'<div class="seenline" role="status"><p>{msg}</p>{undo}</div>'

    # 파일 목록의 재료 — 이 범위 하나에서 이름 상태·증감 수·`-diff` 판정.
    st = gitlog.name_status(path, [frm, to]) if frm != to else {}
    num = livediff.parse_numstat_z(gitlog._git(path, "diff", "--numstat", "-z", frm, to, "--")) if frm != to else {}
    lists_paths = (sp.only + sp.dev) if sp else sorted(st)[:remotebranch.FILES_MAX]
    nodiff = _nodiff(path, _dash_paths(num, lists_paths))
    ctx = (st, num, nodiff, frm, to, mode)

    # 설명 줄(결정 31·32·35)
    first_visit = not hist and mode in ("last", "base") and not _first(q, "mode")
    lead = ('<b>이 화면에서 처음 보는 브랜치다</b> — 본 기록이 없어 「본 뒤 올라온 것」 칸이 서지 않는다. '
            if first_visit else "")
    if mode == "since":
        fs = remotebranch.fetches_since(spec, ref, seen_frm.at) if seen_frm else []
        desc = (f'<b>{ui.esc(remotebranch.when(seen_frm.at))}</b> 에 이 화면에서 본 커밋 {_rc_code(frm)} 뒤로 올라온 것이다'
                if seen_frm else f'본 커밋 {_rc_code(frm)} 뒤로 올라온 것이다')
        if fs:
            desc += (f" — 그 뒤 이 콘솔이 {len(fs):,}번 받았고("
                     f"{ui.esc(', '.join(remotebranch.when(x) for x in fs[-5:]))}{' …' if len(fs) > 5 else ''}) "
                     f"모두 합쳐 보인다")
        desc += "."
    elif mode == "again":
        when_to = remotebranch.when(seen_to.at) if seen_to else "지난번"
        desc = (f"<b>본 뒤 새로 올라온 커밋이 없다.</b> 지난번({ui.esc(when_to)})에 본 범위 {_rc_code(frm)} 에서 "
                f"{_rc_code(to)} 를 다시 보인다.")
    elif mode == "last":
        desc = f"끝 커밋 {_rc_code(to)} 를 첫 부모 {_rc_code(frm)} 와 비교한다."
        if len(gitlog._git(path, "rev-list", "--parents", "-n", "1", to, "--").split()) > 2:
            desc += " 이 커밋은 <b>머지 커밋</b>이라 들어온 쪽 전체가 한 번에 보인다."
        if first_visit:
            desc = (f"{ui.esc(base_name)} 에서 갈라진 뒤 바뀐 파일이 {n_base:,}개라 마지막 커밋을 먼저 보인다. " + desc)
    else:
        dels = sum(1 for c, _o in st.values() if c == "D")
        desc = (f"<b>더하거나 고친 파일 {len(st) - dels:,}개 · 지운 파일 {dels:,}개.</b> {ui.esc(base_name)} 과 갈라진 곳 "
                f"{_rc_code(frm)} 뒤 이 브랜치 커밋 {_rc_count(path, f'{frm}..{to}') if frm != to else 0:,}개가 바꾼 "
                f"것이다. 지운 파일까지 센다.")
        if first_visit:
            desc = (f"갈라진 뒤 바뀐 파일이 {len(st):,}개({remotebranch.FILES_MAX}개 이하)라 그것을 먼저 보인다. "
                    + desc)
    parts = [seg, "".join(f'<p class="meta chwarn">{ui.icon("warning")} {ui.esc(n)}</p>' for n in notes),
             f'<p class="meta chnote">{lead}{desc}</p>', seenline]
    if mode == "base":
        parts.append(f'<form class="basebar" method="get" action="{ui.addr(ui.esc(url(key, ref, "changes")))}">'
                     f'<label for="codebase">기준</label>'
                     f'<input type="text" id="codebase" name="base" value="{ui.esc(base_raw or dflt)}" '
                     f'placeholder="브랜치·태그·sha" aria-label="견줄 기준" autocomplete="off">'
                     f'{ui.hidden("mode", "base")}{ui.hidden("to", to)}{_tab_hidden()}'
                     f'<button type="submit" class="btn sm" title="이 기준에서 갈라진 뒤를 다시 본다">적용</button></form>')
    if sp is not None:
        cur_files = sp.only_total + sp.dev_total
        parts.append(_rc_older(spec, ref, rng, hist, sp.total, cur_files))
        if sp.forced:
            parts.append(_rc_forced(spec, sp))
        if not sp.only_total and sp.total:
            what = "본 뒤 올라온" if mode == "since" else "이 범위의"
            reason = f"{ui.esc(sp.reason)}. " if sp.reason else ""
            parts.append(f'<p class="meta chnote"><b>{what} 커밋 {sp.total:,}개는 모두 {ui.esc(base)} 에도 있다.</b> '
                         f'{reason}이 브랜치에만 있는 커밋은 0개다.</p>')
    parts.append(_rc_commits(spec, frm, to, forced=bool(sp and sp.forced)))
    if sp is not None:
        if sp.only_total:
            right = (f"그중 이 브랜치에만 있는 커밋이 바꾼 {sp.only_total:,}개를 펼쳤다" if sp.dev_total
                     else "모두 이 브랜치에만 있는 커밋이 바꿨다")
            parts.append(_rc_block(spec, ref, ctx, sp.only, sp.only_total, title=f"본 뒤 바뀐 파일 {cur_files:,}개",
                                   right=right, grp="only", fid="lf-own"))
            if sp.dev_total:
                parts.append(_rc_block(spec, ref, ctx, sp.dev, sp.dev_total, grp="dev", fid="lf-dev",
                                       fold=f"{base} 에도 있는 커밋이 바꾼 파일 {sp.dev_total:,}개"))
        elif sp.dev_total:
            big = sp.dev_total > remotebranch.FILES_MAX
            right = f"모두 {base} 에도 있는 커밋이 바꿨다" + (f" — 앞 {remotebranch.FILES_MAX}개만 선다" if big else "")
            parts.append(_rc_block(spec, ref, ctx, sp.dev, sp.dev_total, title=f"본 뒤 바뀐 파일 {sp.dev_total:,}개",
                                   right=right, grp="dev", fid="lf-dev",
                                   fold="펼치기 — 위 칸에 이름을 치면 펼쳐서 필터를 건다" if big else ""))
        else:
            parts.append(f'<div class="chblk">{ui.empty("이 범위에 바뀐 파일이 없다")}</div>')
    elif st:
        title = ("마지막 커밋이 바꾼 파일" if mode == "last" else f"{base_name} 에서 갈라진 뒤 바뀐 파일") + f" {len(st):,}개"
        parts.append(_rc_block(spec, ref, ctx, sorted(st)[:remotebranch.FILES_MAX], len(st), title=title,
                               fid="lf-all"))
    else:
        parts.append(f'<div class="chblk">{ui.empty("이 범위에 바뀐 파일이 없다")}</div>')
    main = f'<div class="card chcard">{"".join(parts)}</div>'

    # 머리(대응표 26·27, 결정 14·15·88)
    rr = None
    try:
        rr = next((r for r in remotebranch.all_refs(spec) if r.name == ref), None)
    except gitlog.GitError:
        rr = None
    got = remotebranch.fetched_at(spec, ref)
    rtxt = {"since": (f"범위: {remotebranch.when(seen_frm.at)} 에 본 커밋부터" if seen_frm else "범위: 본 커밋부터"),
            "again": "범위: 지난번 본 것"}.get(mode, "" if hist else "처음 봄")
    try:
        view = remoteview.view_state(key)
    except Exception:  # noqa: BLE001 — 원격 보기 상태를 못 읽어도 바꾸기 단추는 선다
        view = {"head_known": False, "cur": None}
    cur = view.get("cur") or {}
    if view.get("head_known") and cur.get("branch") == ref and cur.get("sha") == sha:
        sw = remoteview.open_link(key, "btn sm", ui.icon("open_in_new") + " ")
    else:
        sw = remoteview.switch_form(key, ref, to, back, label="원격 보기 바꿔 열기", new_tab=True, primary=True,
                                    ic="open_in_new")
    _n, head_state = _rc_head_state(spec, ref, to, frm, mode)
    poll = "/code/fetch-state?" + urllib.parse.urlencode(
        {"repo": key, "screen": "changes", "b": ref, "to": to, "from": frm, "mode": mode})
    meta = (f'<b>{ui.esc(ref[len("origin/"):])}</b> {ui.pill("idle", "원격")}'
            + (f' · {ui.esc(rr.author)}' if rr else "")
            + f' · {_rc_code(sha)}'
            + (f' · 받음 {ui.esc(remotebranch.when(got))}' if got else "")
            + (f' · <span title="이 화면이 보이는 범위의 시작 — 주소의 from= 이 정한다">{ui.esc(rtxt)}</span>'
               if rtxt else "")
            + f' · {fetchstate.status_html(key, notes=False)} · <a href="{ui.base()}/code">다른 브랜치</a>')
    head = (f'<div class="card" data-fetchpoll="{ui.esc(poll)}" '
            f'data-since="{int(fetchstate.state(key)["fetch_no"])}" data-poll-ms="{remotebranch.POLL_MS}" '
            f'data-err-max="{remotebranch.POLL_ERR_MAX}">'
            f'<p class="meta">{meta}</p>{_nav_chips(spec, ref, "changes", _RangeCtx(frm, to, mode))}'
            f'<div class="chacts">{sw}</div>'
            f'<div data-fs-slot="head_state_html">{head_state}</div></div>')

    # 첫 GET(또는 주소가 범위와 다른 GET)은 주소에 범위를 넣는다(결정 51) — 새로고침·뒤로 가기가 같은 범위를 보인다.
    fix = ""
    if any(_first(q, k) != v for k, v in (("from", frm), ("to", to), ("mode", mode))):
        fix = (f'<div hidden data-rangeurl="{ui.addr(ui.esc(url(key, ref, "changes", **here)))}"></div>'
               '<script>(function(){var e=document.querySelector("[data-rangeurl]");'
               'if(e&&window.history&&history.replaceState)'
               'history.replaceState(history.state,"",e.getAttribute("data-rangeurl")+location.hash);})();</script>')
    rail = _rail(spec, ref, sha, codecache.load(key, sha), "", q, _changed=(frm, {p: c for p, (c, _o) in st.items()}),
                 rng=_RangeCtx(frm, to, mode))
    strip = _tabstrip(spec, ref, action="changes", **here)
    body = (rail + strip + head + main + fix + _CHANGES_STYLE + _RC_STYLE
            + f'<script>{ui.FETCHPOLL_JS}</script><script>{ui.CODEFIND_JS}</script>')
    return Resp(200, ui.page("변경", body, active="/code", subtitle=f'{spec["label"]} · {ref}'))


# ── 비교 범위 잇기(이슈 #1374 Task 9 — 결정 15·36·85, C31·C33·C35) ────────────────
#
# 원격 브랜치 변경 화면이 정한 범위(`from`·`to`·`mode`)와 들어온 목록(`grp`·`lq`)을 트리·파일·diff 가 주소로 받아
# 칩·트리 줄·레일·앞·다음 링크로 잇는다. 목록은 캐시하지 않고 주소의 두 sha 로 git 에서 다시 세운다 — 두 sha 가 고정이라
# 다시 세도 같은 목록이다(결정 85). 원격 브랜치(`_is_remote_screen`)만 이 칸을 읽는다.

# 파일·diff 위 띠를 본문과 함께 그리는 범위의 커밋 수 상한 — 넘으면 띠만 조각(`frag=band`)으로 늦게 채운다(결정 85 의
# 「큰 범위」). 시작값이다(spec 9 (바)).
BAND_INLINE_COMMITS = 200
_RANGE_MODES = ("since", "again", "last", "base")
_RANGE_GRPS = ("only", "dev")
LQ_MAX = 200


@dataclasses.dataclass(frozen=True)
class _RangeCtx:
    frm: str
    to: str
    mode: str
    grp: str = ""
    lq: str = ""
    commits: int = 0

    def keep(self):
        """주소에 잇는 칸 — `url()` 이 빈 값을 거른다."""
        return {"from": self.frm, "to": self.to, "mode": self.mode, "grp": self.grp, "lq": self.lq}


def _is_remote_screen(spec, ref):
    """원격 브랜치 변경 화면(`_remote_changes`)이 받는 ref 인가 — 기준 자신 밖 · 같은 이름 로컬 없음(결정 73)."""
    return ref != f'origin/{spec["base"]}' and remotebranch.is_remote_only(spec, ref)


def _range_of(spec, ref, q):
    """주소의 비교 범위 → `_RangeCtx` 또는 None. 칸이 없으면 git 0회, sha 모양이 아니거나 저장소에 없으면 None(범위 없이
    선다). 범위의 커밋 수(`rev-list --count`)를 같은 호출로 재 두 sha 가 있는지도 가린다."""
    frm, to, mode = _first(q, "from"), _first(q, "to"), _first(q, "mode")
    if not (frm or to):
        return None
    if not (_SHA40_RE.match(frm) and _SHA40_RE.match(to) and mode in _RANGE_MODES):
        return None
    if not _is_remote_screen(spec, ref):
        return None
    grp = _first(q, "grp")
    lq = " ".join(_first(q, "lq").split())[:LQ_MAX]
    rc, out, _err = gitlog._run(spec["path"], "rev-list", "--count", f"{frm}..{to}", "--")
    if rc != 0 or not out.strip().isdigit():
        return None
    return _RangeCtx(frm, to, mode, grp if grp in _RANGE_GRPS else "", lq, int(out.strip()))


def _range_changed(spec, rng):
    """트리 표식 재료 — 범위의 {경로: 상태문자}. 못 세면 빈 집합(트리는 표식 없이 선다 — `_changed_set` 과 같다)."""
    try:
        return _name_status_cached(spec, rng.frm, rng.to)
    except gitlog.GitError:
        return {}


def _range_label(spec, rng):
    return {"since": "본 뒤 올라온 것", "again": "지난번 본 것",
            "last": "마지막 커밋"}.get(rng.mode, f'{spec["base"]} 에서 갈라진 뒤')


def _range_list_label(spec, rng):
    if rng.mode in ("since", "again"):
        return {"only": "이 브랜치에만 있는 커밋이 바꾼 파일",
                "dev": f'{spec["base"]} 에도 있는 커밋이 바꾼 파일'}.get(rng.grp, "바뀐 파일")
    return "바뀐 파일"


def _range_list(spec, rng):
    """(들어온 목록, {경로: 상태문자}) — 변경 화면이 그 칸에 그린 목록 하나를 같은 순서로 다시 세운다. 본 뒤·지난번은
    결정 53 의 나누기(`grp` 가 고른 쪽, 없으면 두 쪽을 차례로), 마지막 커밋·갈라진 뒤는 이름 상태 전부(앞 300). `lq`
    는 「이 목록 거르기」와 같은 규칙(띄어 쓴 말 모두, 대소문자 무시)으로 거른다."""
    st = _name_status_cached(spec, rng.frm, rng.to)
    if rng.mode in ("since", "again"):
        import codeseen
        sp = codeseen.split(spec, rng.frm, rng.to, spec["base"])
        groups = {"only": [sp.only], "dev": [sp.dev]}.get(rng.grp, [sp.only, sp.dev])
    else:
        groups = [sorted(st)[:remotebranch.FILES_MAX]]
    terms = rng.lq.lower().split()
    out = []
    for g in groups:
        for _d, paths in _folder_groups(g):
            out += [p for p in paths if all(t in p.lower() for t in terms)]
    return out, st


def _range_target(spec, ref, rng, path, action, st):
    """앞·다음이 가는 주소 — diff 화면끼리, 파일 화면끼리. 지운 파일(D)은 파일 화면이 없어 diff 다(변경 줄과 같다)."""
    if action == "diff" or st.get(path) == "D":
        return url(spec["key"], ref, "diff", path, a=rng.frm, b=rng.to, **rng.keep())
    return url(spec["key"], ref, "blob", path, **rng.keep())


def _band_inner(spec, ref, rng, path, action):
    """띠 안 — 「… N개 중 K번째」와 「앞 파일」·「다음 파일」(글자 단추 링크, 끝에서는 꺼짐·툴팁이 이웃 경로), 파일 화면은
    「<범위>에서 바뀜 +a −d」와 「바뀐 줄 보기」, diff 화면은 두 끝 커밋. `<div>` 를 두지 않는다(조각이 띠 하나다)."""
    try:
        items, st = _range_list(spec, rng)
    except (gitlog.GitError, ValueError) as e:
        return f'<span class="meta">앞·다음 파일 목록을 못 세웠다 — {ui.esc(str(e)[:160])}</span>'
    n = len(items)
    k = items.index(path) + 1 if path in items else 0
    lab = f"{_range_label(spec, rng)} · {_range_list_label(spec, rng)}"
    if rng.lq:
        lab += f" · 필터 「{rng.lq}」"
    if k:
        where = f"{lab} {n:,}개 중 {k:,}번째" + (" — 바뀐 줄" if action == "diff" else "")
    else:
        where = f"{lab} {n:,}개 — 이 파일은 그 목록에 없다"
    prev = items[k - 2] if k > 1 else None
    nxt = items[k] if k and k < n else (items[0] if not k and n else None)

    def link(p, label, off):
        if p is None:
            return f'<span class="btn sm ghost" aria-disabled="true" title="{ui.esc(off)}">{label}</span>'
        href = _range_target(spec, ref, rng, p, action, st)
        return f'<a class="btn sm ghost" href="{ui.addr(ui.esc(href))}" title="{ui.esc(p)}">{label}</a>'
    nav = (link(prev, "앞 파일", "첫 파일이다" if k == 1 else "목록 밖 파일이다")
           + link(nxt, "다음 파일", "마지막 파일이다" if n else "목록이 비었다"))
    out = f'<span class="where">{ui.esc(where)}</span><span class="nav">{nav}</span>'
    if action == "diff":
        out += (f'<span class="chg meta">{ui.esc(_range_label(spec, rng))} — 시작 커밋 {_rc_code(rng.frm)} 과 끝 커밋 '
                f'{_rc_code(rng.to)} 사이에 이 파일에서 바뀐 줄이다.</span>')
    elif path in st:
        import livediff                 # 순환 회피
        try:
            num = livediff.parse_numstat_z(gitlog._git(spec["path"], "diff", "--numstat", "-z", rng.frm, rng.to,
                                                       "--", f":(literal){path}"))
        except gitlog.GitError:
            num = {}
        ns = _numstat_txt(num.get(path), path in _nodiff(spec["path"], _dash_paths(num, [path])))
        diff_u = url(spec["key"], ref, "diff", path, a=rng.frm, b=rng.to, **rng.keep())
        out += (f'<span class="chg"><span class="rbchg">{ui.esc(_range_label(spec, rng))}에서 바뀜</span>'
                + (f' <span class="stat">{ns}</span>' if ns else "")
                + f' <a href="{ui.addr(ui.esc(diff_u))}">{ui.icon("difference")} 바뀐 줄 보기</a></span>')
    else:
        out += f'<span class="chg meta">{ui.esc(_range_label(spec, rng))} 범위에서는 안 바뀐 파일이다.</span>'
    return out


_RANGE_STYLE = ('<style>'
                '.rband .fileband{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;margin-top:8px}'
                '.rband .fileband .where{flex:1 1 240px;min-width:0;overflow-wrap:anywhere}'
                '.rband .fileband .nav{display:flex;gap:8px;flex-wrap:wrap}'
                '.rband .fileband .chg{flex-basis:100%;overflow-wrap:anywhere}'
                '.rband .fileband .btn[aria-disabled]{opacity:.45;pointer-events:none}'
                '.rband .rbchg{font-weight:600}'
                '.rband .stat{white-space:nowrap}'
                '</style>')

# 큰 범위의 띠 — 본문을 먼저 그리고 띠만 조각으로 채운다(`frag=band`). 실패하면 자리 글만 바꾼다.
_BAND_JS = ('(function(){var e=document.querySelector("[data-band]");if(!e||!window.fetch)return;'
            'fetch(e.getAttribute("data-band")).then(function(r){if(!r.ok)throw new Error(r.status);return r.text();})'
            '.then(function(h){var t=document.createElement("template");t.innerHTML=h;var n=t.content.firstElementChild;'
            'if(n)e.replaceWith(n);}).catch(function(){var m=e.querySelector(".meta");'
            'if(m)m.textContent="앞·다음 파일 목록을 못 세웠다 — 새로고침하면 다시 센다";});})();')


def _band_card(spec, ref, sha, rng, path, action):
    """파일·diff 화면 위 띠(결정 85) — 「변경」 칩이 켜진 칩 줄과 띠. 범위가 크면(`BAND_INLINE_COMMITS`) 띠 자리만 두고
    `frag=band` 조각으로 채운다. 파일 화면에서 브랜치 끝이 그린 끝(`to`) 뒤로 움직였으면 본문을 범위로 칠하지 않은
    까닭을 한 줄 말한다(본문은 지금 끝이다)."""
    if rng.commits > BAND_INLINE_COMMITS:
        frag = url(spec["key"], ref, action, path, frag="band", **rng.keep())
        band = (f'<div class="fileband" data-band="{ui.addr(ui.esc(frag))}" role="status">'
                f'<span class="meta">앞·다음 파일 목록을 세는 중 — 범위의 커밋 {rng.commits:,}개</span></div>'
                f'<script>{_BAND_JS}</script>')
    else:
        band = f'<div class="fileband">{_band_inner(spec, ref, rng, path, action)}</div>'
    moved = ""
    if action == "blob" and sha != rng.to:
        moved = (f'<p class="meta">이 브랜치 끝이 그린 끝 {_rc_code(rng.to)} 뒤로 움직였다 — 본문은 지금 끝 '
                 f'{_rc_code(sha)} 이라 범위로 칠하지 않았다.</p>')
    return (f'<div class="card rband">{_nav_chips(spec, ref, "changes", rng)}{band}{moved}</div>' + _RANGE_STYLE)


def _band_frag(spec, ref, action, sub, q):
    """`frag=band` — 띠 하나. 범위가 없거나 틀리면 빈 띠(본문은 이미 섰다)."""
    path = norm_path(sub)
    if not path:
        raise NotFound("경로가 없다")
    rng = _range_of(spec, ref, q)
    inner = _band_inner(spec, ref, rng, path, action) if rng else ""
    return Resp(200, f'<div class="fileband">{inner}</div>')


def _range_lines(spec, ref, rng, path, lines, nlines, truncated):
    """범위(`from`→`to`)의 이 파일 변경을 줄 HTML 에 입힌다(결정 36·85 — 더한 줄·고친 줄·지운 자리). 표식 꼴과 펼치기
    손잡이는 작업 트리 모드(`_wt_lines`)와 같고, 손잡이는 같은 범위의 diff 조각(`at=`)을 연다."""
    try:
        text = gitlog._git(spec["path"], "diff", rng.frm, rng.to, "--", f":(literal){path}")
    except gitlog.GitError as e:
        return lines, f'<p class="meta">바뀐 줄 표식 조회 실패: {ui.esc(str(e) or e.__class__.__name__)}</p>'
    kinds, dels, heads = _diff_marks(text)
    cls = dict(kinds)
    for n in dels:
        cls[n] = (cls.get(n, "") + " wdel").strip()
    key = spec["key"]
    page = url(key, ref, "diff", path, a=rng.frm, b=rng.to, **rng.keep())
    return _paint_lines(lines, cls, heads, nlines, truncated, page,
                        lambda n: url(key, ref, "diff", path, a=rng.frm, b=rng.to, frag="1", at=str(n))), ""


_RV_TOOL_STYLE = '<style>.acts .rvform{display:inline;margin:0}</style>'


def _rv_file_tool(spec, ref, sha, path, back):
    """파일 머리의 원격 보기 자리(결정 15, 대응표 32) — 원격 브랜치 파일이면 「편집↗」 자리에 「원격 보기 바꿔 이 파일
    열기」. 지금 원격 보기가 이 브랜치 이 끝이고 HEAD 도 그 끝이면(결정 14·97) 바꾸지 않고 그 폴더의 이 파일을 여는
    code-server 주소(C31 — `diff_report.code_url(<원격 보기 경로>, path)`). 로컬 브랜치는 빈 값(「편집↗」 그대로)."""
    if not _is_remote_screen(spec, ref):
        return ""
    import remoteview
    key = spec["key"]
    try:
        cur = remoteview.load(key).get("cur") or {}
        here = cur.get("branch") == ref and cur.get("sha") == sha and remoteview.head(key) == sha
    except Exception:  # noqa: BLE001 — 원격 보기 상태를 못 읽어도 바꾸기 단추는 선다
        here = False
    if here and remoteview.far(key):
        return remoteview.open_link(key, "")
    base = codeopen.local_base()
    if here and base and dr is not None:
        u = dr.code_url(base, remoteview.path_for(key), path, None)
        return (f'<a href="{ui.addr(ui.esc(u))}" target="_blank" rel="noopener" '
                f'title="지금 원격 보기 그대로 이 파일을 연다(바꾸지 않는다)">{ui.icon("open_in_new")} code-server 에서 열기</a>')
    return remoteview.switch_form(key, ref, sha, back, label="원격 보기 바꿔 이 파일 열기", path=path, new_tab=True,
                                  ic="open_in_new")


def _crumbs(spec, ref, path, leaf=False):
    # 뿌리 조각은 저장소 이름이다(#760 G4-4) — 종전 글자 「/」 하나는 폭 4px 라 사실상 못
    # 눌렀는데, 파일 화면에서 상위로 가는 길은 이 조각뿐이다. 「/」 뒤 `<wbr>`(G4-15)는 폰에서
    # 파일 이름 글자 중간이 아니라 경로 마디에서 먼저 줄을 바꾸게 한다.
    parts = path.split("/")
    out = [f'<a href="{ui.addr(ui.esc(url(spec["key"], ref, "tree")))}">{ui.esc(spec["label"])}</a>/<wbr>']
    for i, seg in enumerate(parts[:-1]):
        out.append(f'<a href="{ui.addr(ui.esc(url(spec["key"], ref, "tree", "/".join(parts[:i + 1]))))}">{ui.esc(seg)}</a>/<wbr>')
    if leaf:
        out.append(f'<a href="{ui.addr(ui.esc(url(spec["key"], ref, "tree", path)))}">{ui.esc(parts[-1])}</a>')
    else:
        out.append(f"<b>{ui.esc(parts[-1])}</b>")
    return "".join(out)


# 파일 화면(파일·하위 화면·지운 파일)의 동작 — 폰 떠 있는 메뉴의 「이 화면」 칸(`ui.page(acts=…)`, 이슈 #20111 판 3)이다. 칸은
# 파일 머리의 링크·단추(`data-pact="<열쇠>"`)를 대신 누른다. 차례가 곧 자주 쓰는 차례이고, 아이콘 열은 `icon_scan` 이 이 표를
# 읽는다(튜플 칸의 문자열은 정규식이 못 본다). 이름은 칸에 두 줄까지 서는 짧은 이름이다.
FILE_ACTS = (("ask", "여기서 묻기", "dictionary"), ("log", "기록", "history"), ("pick", "문자열 기록", "manage_search"), ("diff", "직전 diff", "difference"),
             ("raw", "원문", "description"), ("dir", "이 폴더 검색", "folder_open"), ("edit", "편집", "edit"),
             ("rv", "원격 보기", "open_in_new"))
_PACT_RE = re.compile(r'\sdata-pact="([a-z]+)"')


def file_acts(html):
    """파일 머리가 실제로 그린 동작(`data-pact`)만 `FILE_ACTS` 차례로 — 파일마다 다르다(바이너리는 「문자열 기록」이 없고,
    code-server 링크·원격 보기 폼은 있을 때만). 칸은 본문에 그 단추가 서 있을 때만 선다."""
    got = set(_PACT_RE.findall(html))
    return tuple((k, name, ic, k) for k, name, ic in FILE_ACTS if k in got)


# 폰은 파일 동작을 본문에서 감추고 떠 있는 메뉴의 칸이 대신 누른다 — 스크립트가 없으면 칸이 못 누르므로 본문에 되살리고
# 「이 화면」 절을 걷는다.
_FILEHEAD_NOSCRIPT = ('<noscript><style>@media (max-width:1179px) and (pointer:coarse){'
                      'body:not(.nochrome,.slot) .filehead .agrp{display:inline-flex}.fabhere{display:none}}</style></noscript>')


def _size_text(size, nlines):
    """「26,328 B · 334줄」 — 줄 수가 없는 파일(이미지·이진)은 크기만, 크기를 모르면 빈 글."""
    return "" if size is None else f"{size:,} B" + (f" · {nlines:,}줄" if nlines else "")


def _ask_face(card):
    """「여기서 묻기」(이슈 #20628)가 서는 읽는 칸 — 카드에 `data-ask="file"` 을 단다. 고른 글이 이 안이면 묻기 단추가 뜬다.
    작업 트리 카드는 `wt.js` 가 통째로 갈아 끼우므로 바깥에 싸지 않고 카드 자신에 단다."""
    return card.replace('<div ', '<div data-ask="file" ', 1)


def blob_head(spec, ref, sha, path, size, nlines, q, current="code", wtv=None, chip=True,
              is_new=False, wt_err="", kind=None, rng=None, ask=False):
    """파일 머리 — 경로 · 크기 한 줄과 링크 줄.

    링크 줄은 세 무리다(#717 눈 게이트 15차 답 — GitHub 파일 머리 꼴). 왼쪽은 보기
    토글 `[코드 | blame]` — md 는 `[렌더 | 코드 | blame]`(원문 모드 `v=src` 가 「코드」다,
    GitHub 의 Preview/Code/Blame). 가운데는 이 파일의 다른 화면(기록 · 문자열 기록 · 직전
    diff — 네 화면의 큰 제목·카드 제목이 이 이름과 같다, #747), 오른쪽은 파일 도구(원문 · 이 폴더 검색 · 편집 — 편집은 링크가 있는 ref 만).
    무리 안에 `·` 는 없다 — 무리 사이 틈이 가른다.
    폰은 경로와 보기 토글이 한 줄이고, 두 무리는 감춘 채 떠 있는 메뉴의 「이 화면」 칸이 된다(이슈 #2310 판단 3·12 → #20111 판 3) —
    그래서 무리의 자식은 링크나 폼 하나씩이고 저마다 `data-pact` 를 단다(`FILE_ACTS`, `file_acts`). 쪽 제목이 파일 이름인 화면(파일 보기)은 카드에 `titled` 가 붙어 폰에서 경로 끝
    마디를 감춘다.

    `current` 는 지금 보는 칸이다. 파일 보기는 `code`(md 렌더는 `render`), 하위 화면은
    제 동작 이름(`log`·`blame`·`pick`·`diff`). 그 칸에 `aria-current` 를 단다(보기
    토글은 `true`, 다른 화면은 `page`). blame 칸은 `data-annot`(줄 blame JSON)을 함께
    문다 — ANNOT_JS 가 클릭·b 키를 가로채 이 화면 안에 띠를 켜고 두 칸의 눌림을 맞춘다.
    스크립트가 죽으면 종전대로 blame 페이지로 간다.

    작업 트리 보기(이슈 #746 판 2) 넷:
    `wtv` 는 이 요청이 작업 트리 모드일 때 그 재료(`_load_work` 가 쓰는 것과 같은 값) —
    미커밋 여부(`wt_unc`) 판정에 쓰고, 화면 종류와 무관하게 늘 참값을 받는다(P1b — blame
    캐럿 힌트 억제는 화면 종류가 아니라 **그 파일의** 미커밋 여부로 갈린다).
    `chip` 은 「방금 갱신」 자동 갱신 **광고 한 조각만** 켠다/끈다 — WT_JS 가 실제로
    붙는 화면(code·json·md·html)만 참으로 부른다(P14, 재리뷰로 명확화: 거짓이 되는
    것은 "방금 갱신" 자동 갱신 주장뿐이다 — 「작업 트리[·미커밋]」 모드 표시와 「커밋본
    보기」 링크는 화면 종류와 무관하게 그대로 선다, csv·이미지·이진·지운 화면도).
    `is_new` 는 이 경로가 **어느 커밋에도 없다**(스냅샷 밖 — 신규·미추적)는 뜻이다 —
    참이면 기록·blame·문자열 기록·diff **와 「커밋본 보기」**(스냅샷에 없으니 그 링크도 404
    다, I4 재리뷰)를 다 뺀다(P19 — 커밋 기준이라 404 만 낸다, spec §5.3).
    `wt_err` 는 **작업 트리 조회 자체**(`_wt_view`)가 실패한 사유(문자열, 비었으면
    실패 없음) — 있으면 모드 표시·chip 대신 **눈에 보이는** 한 줄로 사실을 말한다
    (P19 개정 — 조용한 폴백 금지: 스냅샷을 보여 주면서 아무 말이 없으면 사람이 그걸
    "지금 디스크" 로 믿는다). `_wt_file_fp` 자체가 실패하는 건 **다른 경우**다(M11
    재재리뷰로 판정 정정) — `_wt_view` 는 이미 성공해 디스크 내용을 들고 있으므로
    "커밋본으로 물러났다" 는 거짓이다. 모드 표시는 그대로 두고 `.wtstate`(자동 갱신
    chip)만 빼며, "작업 트리 지문 조회 실패 — 자동 갱신 안 됨: <사유>" 를 덧붙인다.
    어느 쪽도 「조회 실패」 전체 페이지로 안 끈다(I3 재리뷰).

    `kind`(`viewer_kind` 값, #760 G4-13) — `image`·`binary` 면 글자 파일 전용 손잡이(보기
    토글 [코드 | blame]·문자열 기록·편집)를 뺀다. blame·`git log -S` 는 이진에서 깨진 글자
    줄이나 막다른 길이고, 그림을 「코드」 라 부르지도 않는다. 기록·직전 diff·원문·이 폴더
    검색은 산다. 모르면(None) 종전 그대로다.

    `rng`(이슈 #1374, `_RangeCtx`) — 원격 브랜치 비교 범위. 원격 브랜치 파일이면 「편집↗」 자리가 원격 보기 단추·링크
    (`_rv_file_tool`, 결정 15)이고 그 단추의 `back` 이 이 화면(범위 포함)이다.

    `ask`(이슈 #20628) — 「여기서 묻기」 단추. 읽는 칸(`data-ask`)이 선 글자 파일 화면만 True 다. 폰의 「이 화면」 칸이 대신 누른다."""
    textual = kind not in ("image", "binary")
    key = spec["key"]
    query = _first(q, "q")
    blob = url(key, ref, "blob", path)
    wt_meta, wt_unc = "", wtv is not None and path in wtv.unc
    if wt_err:
        wt_meta = f'<span class="meta">{_err_text(wt_err)}</span>'
    elif wtv is not None:
        mode = f'{_mode_name(wtv)}{" · 미커밋" if wt_unc else ""}'
        commit_link = ("" if is_new else
                       f'<a href="{ui.addr(ui.esc(url(key, ref, "blob", path, wt="0")))}">커밋본 보기</a>')
        tail = f' · {commit_link}' if commit_link else ""
        if chip:
            try:
                fp0 = _far_file_fp(wtv.head, path) if wtv.wt.pc else _wt_file_fp(wtv.wt, path)
                # `data-wttfp0`(P38, 리뷰 M8 격상) — 렌더 시점의 트리 지문. `_wt_view` 가
                # 이미 구한 `wtv.all`(VIEW_ALL 의 Changes)로 `livediff._fp_of` 를 바로 써서
                # `git diff`/`status` 를 다시 안 돈다 — `livediff.fingerprint(wt, VIEW_ALL)`
                # 와 글자까지 같은 값이다(같은 함수, 이미 손에 든 재료로 부를 뿐). 이 값이
                # 없으면(=`fpT` 가 null 로 시작하면) wt.js 는 렌더부터 첫 트리 틱(10초)
                # 사이의 트리 변경을 기준선에 조용히 흡수해 놓쳤다(리뷰 M8 실측).
                import livediff
                tfp0 = livediff._fp_of(wtv.wt, wtv.all, livediff.VIEW_ALL).get("fp", "")
            except Exception as e:  # noqa: BLE001 — M11(재재리뷰) 지문만 실패 — 디스크 내용은 안 버린다
                # `_wt_view` 는 이미 성공해 디스크 내용을 들고 있다(그래서 여기 온다) —
                # "커밋본으로 물러났다" 는 거짓이다. 모드 표시는 살리고 자동 갱신
                # chip(`.wtstate`)만 빼며, 지문을 못 재서 자동 갱신이 안 된다는
                # **정확한** 사실만 한 줄 더한다.
                wt_meta = (f'{mode}{tail} · <span class="meta">작업 트리 지문 조회 실패 — '
                           f'자동 갱신 안 됨: {ui.esc(str(e) or e.__class__.__name__)}</span>')
            else:
                # `data-wtunc`(P32, 이슈 #746 Task 7) — wt.js 가 스왑마다 이 값을 살펴
                # 캐럿 blame 힌트·띠를 켜고 끈다. HEAD 줄 번호에 묶인 값이라 미커밋
                # 이면 못 믿는다(P1b 와 같은 판정, 서버는 이미 그때 data-annot 을
                # 뺀다 — 이 속성은 그 판정을 **클라이언트가 다시 읽을 자리**다).
                wtunc_attr = ' data-wtunc="1"' if wt_unc else ""
                wt_meta = (f'<span class="wtstate" data-wtfp="{ui.addr(ui.esc(url(key, ref, "blob", path, wtfp="f")))}"'
                           f' data-wttfp="{ui.addr(ui.esc(url(key, ref, "blob", path, wtfp="t")))}"'
                           f' data-wtfp0="{ui.esc(fp0)}" data-wttfp0="{ui.esc(tfp0)}"{wtunc_attr}>'
                           # 끊긴 PC 의 것에는 「방금 갱신」을 안 적는다. 지문은 그대로 보아 다시 닿으면 이어진다
                           + (f'{mode}{tail}</span>' if wtv.all.away else f'{mode} · <span class="wtago">방금</span> 갱신{tail}</span>'))
        else:
            wt_meta = f'{mode}{tail}'
    elif _first(q, "wt") == "0" and _wt_of(spec, ref, {}) is not None:
        wt_meta = f'<a href="{ui.addr(ui.esc(url(key, ref, "blob", path)))}">작업 트리 보기</a>'
    view = ([(blob, "렌더", "render"), (url(key, ref, "blob", path, v="src"), "코드", "code")]
            if _ext(path) == "md" else [(blob, "코드", "code")])
    if not is_new:
        view.append((url(key, ref, "blame", path, wt="0") if wt_unc else url(key, ref, "blame", path),
                     "blame", "blame"))
    annot = url(key, ref, "annot", path)
    seg = "".join(
        f'<a href="{ui.addr(ui.esc(u))}" data-view="{v}"'
        + (' title="커밋 기준 — 미커밋 줄은 빠진다"' if v == "blame" and wt_unc
           else f' data-annot="{ui.addr(ui.esc(annot))}" data-annot-ch="{BLAME_CHUNK_LINES}" title="줄마다 마지막 커밋"'
           if v == "blame" else "")
        + (' aria-current="true"' if v == current else "")
        + f'>{ui.esc(label)}</a>'
        for u, label, v in view)
    # 아이콘은 `ui.icon("이름")` 리터럴로 쥔다 — 폰트 부분집합의 이름 수집(`icon_scan`)이 튜플 칸의
    # 문자열은 못 본다(19회차 실측: 새 이름 셋이 재생성에서 빠졌다 — 빠지면 글자로 샌다).
    pages = () if is_new else (
        (url(key, ref, "log", path), "기록", ui.icon("history"), "log", "이 파일을 바꾼 커밋"),
        (url(key, ref, "pick", path, s=query), "문자열 기록", ui.icon("manage_search"), "pick",
         "문자열이 들어오고 나간 커밋(git log -S)"),
        (url(key, ref, "diff", path), "직전 diff", ui.icon("difference"), "diff", "직전 커밋과 비교"),
    )
    if not textual:                                  # G4-13 — 이진의 `git log -S` 는 막다른 길
        pages = tuple(p for p in pages if p[3] != "pick")
    mid = "".join(
        f'<a href="{ui.addr(ui.esc(u))}" title="{ui.esc(tip)}" data-pact="{act}"'
        + (' aria-current="page"' if act == current else "")
        + f'>{ic} {ui.esc(label)}</a>'
        for u, label, ic, act, tip in pages)
    tools = [(url(key, ref, "raw", path), "원문", ui.icon("description"), ' data-pact="raw"'),
             # 이 파일이 든 디렉터리로 좁힌 검색 — 새 파라미터 없이 좁힘 칸(`g`)을 채운다.
             (url(key, ref, g=_scope_glob(posixpath.dirname(path))), "이 폴더 검색", ui.icon("folder_open"), ' data-pact="dir"')]
    # Task 6 이 code-server 링크를 얹는다 — 단축키 e 처럼 새 탭에 연다(라벨의 ↗).
    # 이미지·이진은 편집기로 열 것이 아니다(G4-13).
    tools += [(u, label, ui.icon(ic), ' data-pact="edit" target="_blank" rel="noopener" title="code-server 에서 열기"')
              for u, label, ic in (extra_actions(spec, ref, sha, path) if textual else ())]
    right = "".join(f'<a href="{ui.addr(ui.esc(u))}"{attrs}>{ic} {ui.esc(label)}</a>' for u, label, ic, attrs in tools)
    if textual:
        # 원격 브랜치 파일(이슈 #1374 대응표 32) — 원격 브랜치는 워크트리가 없어 위 「편집↗」이 서지 않는다. 그 자리.
        act = {"code": "blob", "render": "blob", "": "diff"}.get(current, current)
        ab = {"a": _first(q, "a"), "b": _first(q, "b")} if act == "diff" else {}
        rv = _rv_file_tool(spec, ref, sha, path, url(key, ref, act, path, **ab, **(rng.keep() if rng else {})))
        if rv:
            # 떠 있는 메뉴의 「원격 보기」 칸이 대신 누를 것 — 폼이면 그 단추, 링크면 그 링크
            rv = rv.replace("<button", '<button data-pact="rv"', 1) if "<form" in rv else rv.replace("<a ", '<a data-pact="rv" ', 1)
            right += rv + _RV_TOOL_STYLE
    # 크기 글은 한 덩이(`.nw`, #760 G4-15) — 한국어 줄바꿈 규칙이 숫자와 「줄」 사이를 끊었다.
    plain = _size_text(size, nlines) or "이 시점엔 없음"
    size_txt = plain if size is None else f'<span class="nw">{plain}</span>'
    # 보기 토글은 글자 파일만 — 이미지·이진은 칸이 하나(「코드」)뿐인 토글이 되어 그림을 코드라
    # 부른다(G4-13). 무리째 빼도 `.acts` 는 flex 라 나머지 두 무리가 그대로 선다.
    seg_grp = f'<span class="seg" role="group" aria-label="보기">{seg}</span>' if textual else ""
    # 폰(`web/shell.css` `.filehead`)은 경로와 보기 토글 한 줄이고 나머지 동작은 떠 있는 메뉴의 칸이 이 DOM 을 대신 누른다
    # (`.acts` 가 판의 출처). 브랜치·sha·크기는 판의 꼬리에 서고, `.meta` 줄에서는 작업 트리 상태(`.fwt`)만 폰에 남는다.
    titled = " titled" if current in ("code", "render") else ""
    meta = (f'<span class="fbase">{ui.pill("idle", ref)} <span title="{ui.esc(sha)}">{ui.esc(sha[:10])}</span>'
            f' · {size_txt}{" · " if wt_meta else ""}</span>'
            + (f'<span class="fwt">{wt_meta}</span>' if wt_meta else ""))
    return (_gone_bar(ref, q, wtv)
            + f'<div class="card filehead{titled}"><div class="crumbs"><bdi dir="ltr">{_crumbs(spec, ref, path)}</bdi></div>'
            f'<p class="meta">{meta}</p>'
            f'<div class="acts">{seg_grp}'
            f'<span class="agrp" role="group" aria-label="이 파일의 다른 화면">{mid}</span>'
            f'<span class="agrp tools" role="group" aria-label="파일 도구">{right}</span></div>'
            # 경로 줄 오른쪽 끝이다(`web/herask.css`) — 링크 줄에 세우면 1280 에서 그 줄이 둘로 접혀 본문이 내려간다
            + (f'<button type="button" class="askopen" data-pact="ask" aria-haspopup="dialog">{ui.icon("dictionary")}<span>여기서 묻기</span>'
               f'<kbd>q</kbd></button>' if ask else "")
            + '</div>'
            + _FILEHEAD_NOSCRIPT)


def _gone_bar(ref, q, wtv):
    """파일 머리 위 띠(이슈 #1324) — 보는 판이 링크가 가리킨 판이 아님을 말한다. `gone=` 은
    `_gone_ref` 의 302 가, `wtgone=1` 은 작업 트리가 지워진 탭의 wt.js 가 다시 열며 싣는다.
    작업 트리가 되살아났으면(`wtv` 가 있다) `wtgone` 띠는 거짓이라 안 낸다."""
    gone = _first(q, "gone")
    if gone:
        msg = (f'가지 <code>{ui.esc(gone)}</code> 는 지워졌다 — '
               f'<code>{ui.esc(ref)}</code> 의 같은 경로를 보고 있다')
    elif _first(q, "wtgone") and wtv is None:
        msg = f'작업 트리가 지워졌다 — <code>{ui.esc(ref)}</code> 의 마지막 커밋본을 보고 있다'
    else:
        return ""
    return f'<div class="gonebar" role="status">{ui.icon("history")} {msg}</div>'


_BRANCH_MAP_TTL_SEC = 30
_BRANCH_MAP_CACHE = {}          # repo_path → (만료 monotonic, {브랜치: [워크트리 경로]})


def _branch_map(repo_path):
    """`codeopen.branch_map` 을 저장소별 30초 캐시로 — blob/log/blame/pick/diff 가
    **렌더마다** `git worktree list --porcelain` 을 띄웠다(위생 5). 워크트리를
    새로 만들면 편집 링크가 최대 30초 늦게 나타난다 — 뷰어는 이미 읽고 있으니
    그 지연은 손해가 아니다. 테스트는 `_BRANCH_MAP_CACHE.clear()` 로 비운다."""
    now = time.monotonic()
    hit = _BRANCH_MAP_CACHE.get(repo_path)
    if hit and hit[0] > now:
        return hit[1]
    got = codeopen.branch_map([repo_path])
    _BRANCH_MAP_CACHE[repo_path] = (now + _BRANCH_MAP_TTL_SEC, got)
    return got


_WORKTREE_MAP_CACHE = {}          # repo_path → (만료 monotonic, {슬러그: [워크트리 경로]})


def _worktree_map(repo_path):
    """`codeopen.worktree_map` 을 저장소별 30초 캐시로 — `_branch_map` 과 같은
    이유(렌더·요청마다 `git worktree list --porcelain` 을 또 안 띄운다).

    **`_branch_map` 과 다른 자리에 쓴다.** `branch_map` 은 브랜치 이름이 있는
    워크트리만 담는다(detached 는 `branch` 행이 없어 빠진다, codeopen.py
    문서) — 그래서 코드 코멘트 받는 쪽 목록(이슈 #746 P11)의 "이 저장소의
    다른 워크트리 전부" 가 그걸로는 detached 를 놓친다(리뷰 I2 실측:
    EdgeSquare 의 `.worktrees/latest-develop`·`.worktrees/nightly-full` 이
    trunk 아래 detached 로 있어, trunk 페이지가 그 안에서 도는 세션을
    최長-prefix 판정 없이 가로챘다). 슬러그(디렉터리 이름)만 알면 되는
    자리라 detached 를 포함하는 `worktree_map` 을 쓴다. 테스트는
    `_WORKTREE_MAP_CACHE.clear()` 로 비운다."""
    now = time.monotonic()
    hit = _WORKTREE_MAP_CACHE.get(repo_path)
    if hit and hit[0] > now:
        return hit[1]
    got = codeopen.worktree_map([repo_path])
    _WORKTREE_MAP_CACHE[repo_path] = (now + _BRANCH_MAP_TTL_SEC, got)
    return got


def extra_actions(spec, ref, sha, path):
    """code-server 편집 링크 — 그 브랜치가 워크트리에 **실체로 하나** 있을 때만.
    없으면 링크도 안내도 없다(뷰어가 이미 읽는다). sha 로 연 뷰엔 항상 없다."""
    base = codeopen.local_base()
    if dr is None or codecache.SHA40.match(ref) or not base:
        # code-server 주소가 없으면 링크를 안 그린다(이슈 #1050).
        return []
    paths = _branch_map(spec["path"]).get(ref) or []
    if len(paths) != 1:
        return []
    return [(dr.code_url(base, paths[0], path, None), "편집↗", "edit")]


def _load_blob(spec, snap, sha, path):
    """(kind, size, data). 스냅샷 파일은 `os.stat` 으로 크기를 재고 머리 8KB 로
    유형을 판정한 뒤 **텍스트만** 예산(`CODE_VIEW_MAX_BYTES`)까지 읽는다(위생 3 —
    `model.onnx` 86.2MiB 를 "이진 파일" 카드에 통째로 올리지 않는다). git show
    갈래(제외 확장자)는 확장자로 유형이 이미 정해져 있어 그대로 받는다."""
    full = _snap_file(snap, path)
    if full is None:
        data = read_blob(spec, snap, sha, path)
        return viewer_kind(path, data[:BLOB_SNIFF_BYTES]), len(data), data
    size = os.stat(full).st_size
    with open(full, "rb") as f:
        head = f.read(BLOB_SNIFF_BYTES)
        kind = viewer_kind(path, head)
        if kind in ("image", "binary"):
            return kind, size, b""
        rest = f.read(max(0, CODE_VIEW_MAX_BYTES - len(head)))
    return kind, size, head + rest


def _find_bar(find, q, *, case=False, word=False):
    """파일 안 찾기 — GET 폼이라 JS 없이도 서버(`?f=`)가 거른다. `BLOB_JS` 는 같은
    칸에서 타이핑에 따라 줄을 숨기고, submit 은 서버 경로 그대로다. `q`(문자열 기록
    검색어)는 hidden 으로 살려 pick 링크가 안 끊기게 한다.

    손잡이 둘(`fc`·`fw`)은 체크박스라 폼이 그대로 실어 보낸다 — 검색 화면의
    `w`·`c` 와 이름을 나눈 것은 `c` 가 이 라우트 계열에서 이미 펼치기 맥락
    줄수(`render_peek`)이기 때문이다."""
    keep = ui.hidden("q", _first(q, "q")) if _first(q, "q") else ""
    # 키 안내는 안내문이 아니라 `title`(마우스 툴팁)로 — 폰에선 칸이 ≈131px 라 안내문이
    # 여는 괄호에서 잘렸고, 터치 기기엔 f·↓↑·Esc 가 없다(#760 G4-10).
    return (f'<form class="codebar" method="get">{keep}{_tab_hidden()}'
            f'<input type="search" id="codef" name="f" value="{ui.esc(find)}" '
            f'maxlength="{codecache.Q_MAX}" placeholder="파일 안 찾기" '
            f'title="f · ↓↑ 이동 · Esc 로 풀고 줄 걷기" autocomplete="off">'
            f'<label class="opt"><input type="checkbox" id="findcase" name="fc" '
            f'value="1"{" checked" if case else ""}> 대소문자</label>'
            f'<label class="opt"><input type="checkbox" id="findword" name="fw" '
            f'value="1"{" checked" if word else ""}> 단어 단위</label>'
            f'<span class="opt" id="codefn"></span>'
            f'<button class="btn" type="submit">찾기</button></form>')


# 낱말 글자 — 단어 단위 판정에 쓴다. `str.isalnum()` 은 한글·한자까지 참이라
# 식별자 경계로는 넓다(`값value` 가 한 낱말이 된다). ASCII + `_` 로 못박는다.
_WORD = frozenset("abcdefghijklmnopqrstuvwxyz"
                  "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")


def _line_spans(row, needle, *, case=False, word=False):
    """`row` 안 `needle` 자리의 (시작, 끝) 목록 — 겹치지 않게 앞에서부터.

    **사용자 질의를 `re` 에 안 넣는다**(spec D3 와 같은 이유). 단어 단위는 매치
    양옆 글자가 낱말 글자인지 직접 본다 — `re.escape` + 낱말 경계 메타를 쓰는 것보다
    짧고 백트래킹 여지가 아예 없다. 대소문자 무시는 `str.lower` 로 비교용 창을 만드는데, 소문자
    로 **길이가 바뀌는** 줄(`İ` 등)은 자리 계산이 어긋나므로 그 줄만 구분 비교로
    떨어뜨린다 — 돌려주는 자리가 늘 원본 기준이라야 `<mark>` 가 글자를 안 자른다."""
    if not needle:
        return []
    hay, ndl = row, needle
    if not case:
        low = row.lower()
        if len(low) == len(row):
            hay, ndl = low, needle.lower()
    n = len(ndl)
    out, pos = [], hay.find(ndl)
    while pos >= 0:
        edge = (not word) or ((pos == 0 or hay[pos - 1] not in _WORD)
                              and (pos + n >= len(hay) or hay[pos + n] not in _WORD))
        if edge:
            out.append((pos, pos + n))
            pos = hay.find(ndl, pos + n)
        else:
            pos = hay.find(ndl, pos + 1)
    return out


def _find_lines(lines, src, find, *, case=False, word=False):
    """`?f=` 서버 필터 — 부분 문자열, **정규식이 아니다**(`_line_spans` 머리말).
    `lines` 의 `id="L<n>"` 은 원래 줄 번호라 남은 줄의 앵커는 그대로 산다. 걸러진
    줄은 문서에서 통째로 빠지므로 그 줄을 가리키는 아웃라인 `#L<n>` 은 `?f=`
    화면에선 안 듣는다(찾기를 비우면 다시 산다 — 명세 검증 "메서드를 누르면 그
    줄로" 는 `?f=` 없는 화면 기준).

    손잡이 둘은 URL 파라미터라 JS 가 꺼져도 산다 — 안내에 어떤 손잡이가 걸렸는지
    적는 것도 그래서다(눌린 칸을 못 보는 화면이 없어야 한다)."""
    keep = [i for i, s in enumerate(src) if _line_spans(s, find, case=case, word=word)]
    more = f" — {FIND_MAX_LINES}줄까지" if len(keep) > FIND_MAX_LINES else ""
    knobs = (" · 대소문자 구분" if case else "") + (" · 단어 단위" if word else "")
    note = (f'<p class="meta">{len(src):,}줄 중 {len(keep):,}줄 일치 — '
            f'<code>{ui.esc(find)}</code>{knobs}{more}</p>')
    return [lines[i] for i in keep[:FIND_MAX_LINES]], note


def _qmark_lines(lines, src, mode, query):
    """검색에서 온 `q` 를 뷰어 본문에서도 짚는다 — 줄 수를 **보존**한다(뒤이어
    도는 `_find_lines` 가 같은 인덱스로 거른다).

    갈래가 둘인 이유는 하이라이트다: pygments 가 만든 줄은 토큰 `<span>` 이 든
    HTML 이라 그 위에서 문자열을 갈면 태그 속을 자른다 — 그 갈래는 줄 배경
    (`data-qhit`)으로만 말하고, 평문 갈래에서만 글자를 `<mark>` 로 감싼다.
    이름은 먼저 grep 했다: `data-hit` 은 펼치기 조각(`render_peek`)이 이미 쓴다.

    자리는 `?f=` 와 **같은 스캔**이라 여기서도 질의가 `re` 로 안 간다 —
    `codecache.mark` 도 `spans` 를 받으면 질의를 보지 않는다."""
    if not query:
        return lines
    out = list(lines)
    for i, row in enumerate(src):
        if i >= len(out):
            break
        spans = _line_spans(row, query)
        if not spans:
            continue
        n = i + 1
        if mode == "hl":
            out[i] = out[i].replace(f'<div class="l" id="L{n}">',
                                    f'<div class="l" id="L{n}" data-qhit="1">', 1)
        else:
            out[i] = (f'<div class="l" id="L{n}" data-qhit="1">'
                      f'<span class="ln">{n}</span>'
                      f'{codecache.mark(row, query, False, spans=spans)}</div>')
    return out


def _outline(snap, path):
    """`.symbols` 에서 그 경로의 심볼만 접힌 목록으로 — 항목은 `#L<n>` 앵커라
    누르면 그 줄로 간다(`.code .l:target` 강조). 옛 스냅샷(색인 없음)·심볼 0개면
    아무것도 안 낸다. 색인 파싱은 `search._symbol_index` 와 같은 판단으로
    렌더당 1회(합성 60k 행·2.2MB 실측 `load` 23ms + 경로 필터 1.3ms)."""
    ix = symbols.load(snap.symbols) if snap.symbols else None
    if ix is None:
        return ""
    hits = [h for h in ix.of_path(path) if h.kind != "X"]     # X = 파일 자신
    if not hits:
        return ""
    rows = "".join(
        f'<a href="#L{ui.esc(h.line)}"><span class="ln">{ui.esc(h.line)}</span>'
        f'{ui.esc(h.name)} <span class="dim">{SYMBOL_KIND.get(h.kind, h.kind)}</span></a>'
        for h in hits[:OUTLINE_MAX])
    more = ""
    if len(hits) > OUTLINE_MAX:
        more = f'<p class="meta">{OUTLINE_MAX}개까지 — 나머지 {len(hits) - OUTLINE_MAX:,}개는 찾기로</p>'
    return _fold("outline", f"아웃라인 {len(hits):,}", f'<div class="outl">{rows}</div>{more}')


def _late_outline(path, text):
    """얇은 판의 아웃라인 자리 — 색인할 만한 파일에만 선다. 「화면 id」 는 저장소 전체에서 센 뒤에야 골라져 여기서 못 그린다."""
    if not symbols.may_index(path, text):
        return ""
    return f'<div data-late="outline">{_fold("outline", "아웃라인 — 스냅샷 준비 중", "")}</div>'


def _late_button(prev):
    """얇은 판의 화면 미리보기 카드 — 온전히 그리되 단추만 잠근다. 미리보기 서버는 푼 판의 파일을 열어 그 전에는 못 연다."""
    return prev.replace('<button ', '<button disabled data-late-btn="화면 미리보기" ', 1).replace(
        ">화면 미리보기</button>", ">화면 미리보기 — 준비 중</button>", 1)


def _late_failed(why):
    why = ui.esc(why[:200])
    return f'<div class="late-frag" data-why="{why}"><p class="meta">아웃라인 — 스냅샷을 못 만들었다: {why}</p></div>'


def render_late(spec, ref, sha, snap, path):
    """`…/blob/<경로>?frag=late` — 얇은 판으로 먼저 그린 파일 화면이 뒤에 채우는 조각(이슈 #20668, `web/codelate.js`).

    푼 판이 섰으면 아웃라인이다(심볼이 없으면 빈 뿌리). 아직이면 `data-again` 만 단 빈 뿌리이고 화면이 다시 묻는다. 풀기가 졌으면
    `data-why` 와 그 까닭 한 줄이다. 주소의 ref 는 sha 다 — 그사이 브랜치가 움직여도 화면이 그린 판을 묻는다."""
    if not snap.light:
        return Resp(200, _frag("late", _outline(snap, path)))
    why = codecache.build_error(spec["key"], sha)
    if why:
        return Resp(200, _late_failed(why))
    return Resp(200, '<div class="late-frag" data-again="1"></div>')


def render_peek(spec, ref, sha, snap, path, q):
    """히트 한 줄의 맥락 조각(`…/peek/<path>?l=<n>&c=<n>`).

    **rg 를 다시 안 돌린다** — 파일과 줄을 이미 아니 스냅샷 파일에서 그 구간만
    흘려 읽는다. 페이지 골격도 안 싣는다: 히트 줄 바로 아래에 끼워지는 조각이다.
    rg `-C` 로 한 번에 다 가져오지 않는 이유는 크기다 — 지금도 300줄 카드가
    폰에서 10,388px 인데 히트마다 ±3줄이면 그 4배다."""
    try:
        line = int(_first(q, "l"))
    except ValueError:
        raise NotFound("줄 번호가 없다")
    if line < 1:
        raise NotFound("줄 번호가 없다")
    try:
        ctx = max(0, min(PEEK_MAX_CONTEXT, int(_first(q, "c") or PEEK_CONTEXT)))
    except ValueError:
        ctx = PEEK_CONTEXT          # 쓰레기 `c` 는 404 가 아니라 기본값이다(맥락은 곁가지)
    lo, hi = max(1, line - ctx), line + ctx
    rows = codecache.read_lines(snap, path, lo, hi)
    if rows is None:
        # 스냅샷에서 뺀 확장자(이진·문서)는 트리에 실체가 없다 — 그때만 git 에서 꺼낸다.
        data = read_blob(spec, snap, sha, path, limit=CODE_VIEW_MAX_BYTES)
        rows = _src_lines(data.decode("utf-8", "replace"))[lo - 1:hi]
    lines, mode = code_lines(path, ("\n".join(rows) + "\n") if rows else "")
    body = _code_block(lines, mode, start=lo)
    return Resp(200, f'<div class="peek" data-first="{lo}" data-hit="{line}">{body}</div>')


# csv 표의 붙박이 머리 행(#760 G4-12) — csv 화면에만 싣는다(`hl_css` 와 같은 이유: 모든 화면에
# 얹지 않는다). 상자는 세로로도 구르는 스크롤 상자라야 th 의 sticky 가 걸린다(render_blob 주석).
_CSV_CSS = (".csvwrap{max-height:75vh;overflow:auto}"
            ".csvwrap th{position:sticky;top:0;z-index:1;background:var(--surface-2)}")


# ── 코드 추적(이슈 #749 명세 §7.8) ─────────────────────────────────────────
TRACE_LABEL = {"def": "정의", "ref": "사용처", "impl": "구현", "super": "상위"}


def _trace_text(r):
    """목록 행의 글 — 낱말 자리를 가운데 두고 자른 뒤 그 자리만 `<mark>`. escape 는
    `codecache.mark` 가 한다(spans 가 오면 질의 글자를 다시 안 본다)."""
    t, sp = codecache.snippet(r.text, r.spans)
    return codecache.mark(t, "", False, spans=sp)


def _trace_path(r):
    """목록 행의 경로 두 토막(#749 눈 게이트) — 디렉터리(`.trdir`)는 앞에서 줄고
    「파일명:줄」(`.trname`)은 남는다. 한 덩어리 끝 말줄임은 줄 번호부터 잘랐다. 줄어든
    경로의 전체는 title 이 싣는다. 두 토막 모두 `<bdi>` 로 싸 rtl 칸 안에서도 글자
    차례(끝의 `/`)가 그대로다."""
    d, _, name = r.path.rpartition("/")
    lead = f'<span class="trdir"><bdi>{ui.esc(d)}/</bdi></span>' if d else ""
    return (f'<span class="trpath" title="{ui.esc(r.path)}:{r.line}">{lead}'
            f'<span class="trname"><bdi>{ui.esc(name)}:{r.line}</bdi></span></span>')


def render_trace(spec, ref, sha, snap, path, q):
    """추적 조각 `…/trace/<경로>?op=def|ref|impl|super&w=<낱말>&l=<줄>`(이슈 #749 명세 §7.8).

    코드 화면의 `web/trace.js` 가 받아 커서 낱말 아래 목록으로 띄운다. 대상이 하나면
    뿌리에 `data-jump`(그 파일 blob 주소 `#L<줄>`)를 실어 목록 없이 바로 간다. 글은
    전부 여기서 escape 한다 — 클라이언트는 조각을 끼울 뿐이다. 주소는 `url()` 이 짓는다:
    다른 파일로 가는 링크에 탭(`t=`)을 실어 이전 파일이 탭에 남는다. 「커밋본 보기」
    (`wt=0`)로 보던 화면이면 도착 화면도 커밋본이다.

    작업 트리 보기(판 2)에서도 커밋 스냅샷의 색인으로 찾는다 — 미커밋 변경은 색인에
    없어 줄이 어긋날 수 있으므로 목록 머리에 「커밋 기준」을 적는다."""
    op = _first(q, "op")
    if op not in TRACE_LABEL:
        raise NotFound("모르는 추적: " + op[:20])
    word = _first(q, "w")
    if len(word) > codecache.Q_MAX or not codetrace.WORD.fullmatch(word):
        raise NotFound("추적할 낱말이 아니다")
    try:
        line = max(0, int(_first(q, "l") or "0"))
    except ValueError:
        line = 0                # 줄은 곁가지(커서 줄을 품는 타입) — 쓰레기면 없는 셈 친다
    ix = symbols.ensure(snap.root)
    if ix is None:
        raise NotFound("스냅샷이 사라졌다 — 새로고침하면 다시 만든다")
    # 보고 있는 파일이 스냅샷에 실제로 있는지 — 세 갈래(ref·impl·super)가 다 쓴다
    # (커밋 전 새 파일은 그 파일을 읽지 않고 「보고 있는 파일 먼저」기준으로만 쓴다).
    here_ok = _in_snapshot(snap, path)
    if op == "def":
        found = codetrace.defs(snap, ix, word, path)
    elif op == "ref":
        found = codetrace.refs(snap, ix, word, path, here_ok)
    elif op == "impl":
        found = codetrace.impls(snap, ix, word, path, line, here_ok)
    else:
        found = codetrace.supers(snap, ix, word, path, line, here_ok)
    key, rows = spec["key"], found.rows
    wt0 = "0" if _first(q, "wt") == "0" else None
    if op == "ref":
        n = f"{len(rows)}줄"
    elif found.capped:
        n = f"{found.total:,}개 중 {len(rows)}" if found.total else f"{len(rows)}개까지"
    else:
        n = str(len(rows))
    head = [f"<b>{TRACE_LABEL[op]}</b> <code>{ui.esc(word)}</code>", n]
    if op == "ref":
        head.append("글자 일치")
    if found.note:
        head.append(ui.esc(found.note))
    if _wt_of(spec, ref, q) is not None:
        head.append("커밋 기준")
    search = url(key, ref, "", "", q=word, w="1", c="s")
    body = "".join(
        f'<a class="trow" href="{ui.addr(ui.esc(url(key, ref, "blob", r.path, wt=wt0)))}#L{r.line}">'
        + _trace_path(r)
        + ('<span class="trdef">정의</span>' if op == "ref" and r.defn else "")
        + f'<span class="trtext">{_trace_text(r)}</span></a>'
        for r in rows)
    if found.error:
        tail = ui.alert("추적 실패", found.error)
    elif not rows:
        tail = (f'<p class="trnone">{ui.esc(found.why)} · '
                f'<a href="{ui.addr(ui.esc(search))}">검색 화면에서 찾기</a></p>')
    elif found.capped:
        more = ("검색 화면에서 찾기" if op != "ref" else
                f"검색 화면에서 모두(총 {found.total:,}줄)" if found.total else "검색 화면에서 모두")
        tail = f'<p class="trfoot"><a href="{ui.addr(ui.esc(search))}">{more}</a></p>'
    else:
        tail = ""
    jump = ""
    if len(rows) == 1 and not found.capped:
        u = url(key, ref, "blob", rows[0].path, wt=wt0)
        jump = f' data-jump="{ui.addr(ui.esc(u))}#L{rows[0].line}"'
    return Resp(200, f'<div class="trace" data-op="{op}"{jump}>'
                     f'<p class="trhead">{" · ".join(head)}</p>'
                     f'<div class="trrows">{ui.as_written(body)}</div>{tail}</div>')


def _md_links(spec, ref, snap, path, q, wtv=None):
    """코드 화면 md 렌더의 상대 링크 고리(이슈 #20402, 문서 화면 선례는 `docs_page._rel_href`). `[글](경로)` 의 경로를 이 md
    파일의 디렉터리 기준으로 풀어, 같은 저장소·같은 판에 파일이 있으면 그 blob 주소, 폴더면 tree 주소를 낸다. 저장소 밖으로
    나가거나 그 판에 없는 경로는 None(글자로 남는다 — 죽은 링크를 안 만든다). 렌더 보기가 머리글 id 와 줄 닻(`#L<n>`)을 달므로(이슈
    #20571) 행선지가 `.md` blob 이면 `#닻` 을 붙여 낸다. 다른 파일·폴더는 닻을 버린다(그 화면엔 머리글 id 가 없다).
    작업 트리 모드면 스냅샷에 없는 새 파일(`wtv.new_files`)도 행선지로 친다. 「커밋본 보기」(`wt=0`)는 그 뜻을 싣는다."""
    key = spec["key"]
    base = posixpath.dirname(path)
    wt0 = "0" if _first(q, "wt") == "0" else None
    extra = tuple(wtv.new_files) if wtv is not None else ()
    dirs = []                       # 폴더 집합은 폴더 링크가 처음 나올 때 한 번만 짓는다

    def is_dir(p):
        if not dirs:
            got = set()
            for f in list(snap.files) + list(extra):
                d = posixpath.dirname(f)
                while d and d not in got:
                    got.add(d)
                    d = posixpath.dirname(d)
            dirs.append(got)
        return p in dirs[0]

    def href(target):
        raw, _, frag = str(target or "").partition("#")
        if not raw or "\\" in raw or "\0" in raw:
            return None
        full = posixpath.normpath(posixpath.join(base, raw))
        if full == "..":
            return None
        if full.startswith("../") or full.startswith("/"):
            return None
        if full == ".":
            return url(key, ref, "tree", wt=wt0)
        if not raw.endswith("/") and (full in snap.fileset or full in extra):
            got = url(key, ref, "blob", full, wt=wt0)
            return f"{got}#{frag}" if frag and full.lower().endswith(".md") else got
        if is_dir(full):
            return url(key, ref, "tree", full, wt=wt0)
        return None
    return href


def render_blob(spec, ref, sha, snap, path, q, wtv=None, wt_err=""):
    if wtv is None and not wt_err:
        _wt, wtv, wt_err = _wt_pair(spec, ref, snap, q)
    # 미커밋 이름변경으로 옮겨진 옛 경로(이슈 #746 I2) — 스냅샷엔 그대로 있어(커밋
    # 시점 이름) `unc` 관문을 못 지나면 "깨끗한 스냅샷 파일" 인 척 보이게 된다.
    # `_wt_gone` 이 사실대로("옮겼다") 말하고 새 경로로 보낸다.
    moved_to = wtv.moved.get(path) if wtv is not None else None
    if moved_to is not None:
        return _wt_gone(spec, ref, sha, snap, path, q, wtv, "", moved_to=moved_to)
    unc = wtv is not None and path in wtv.unc
    if unc:
        kind, size, data, why, truncated = _load_work(wtv, path)
        if why:
            return _wt_gone(spec, ref, sha, snap, path, q, wtv, why)
    else:
        kind, size, data = _load_blob(spec, snap, sha, path)
        truncated = size > CODE_VIEW_MAX_BYTES
    if _first(q, "wtre") != "1":             # 자동 갱신의 재요청(wt.js)은 「최근」을 흔들지 않는다
        from search import touch_recent      # 순환 회피 — 모듈 로드 시점이 아니라 호출 시점
        touch_recent(spec["key"], path)
    key = spec["key"]
    text = data[:CODE_VIEW_MAX_BYTES].decode("utf-8", "replace") if kind not in ("image", "binary") else ""
    nlines = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
    # md 의 보기 모드(#717 눈 게이트 6) — 머리 보기 토글의 「렌더」/「코드」(19회차, 종전 「원문」 손잡이).
    md_src = kind == "md" and _first(q, "v") == "src"
    # 코드 카드 클래스(이슈 #746 판 2) — 작업 트리 모드면 wt.js(Task 7)가 붙들 표식을 단다.
    card = "card wtcode" if wtv is not None else "card"
    # 머리의 「방금 갱신」 광고(.wtstate)는 WT_JS 가 실제로 붙는 화면(코드·json·md·html)만
    # 켠다(P14, 재리뷰로 명확화 — csv·이미지·이진·지운 화면도 작업 트리 모드 표시·커밋본
    # 링크 자체는 그대로 두고, 그 광고만 뺀다 — blob_head 가 가른다). `is_new` 는 어느
    # 커밋에도 없는 경로(신규·미추적)라는 뜻 — 참이면 blob_head 가 기록·blame·문자열 기록·diff·
    # 커밋본 링크를 뺀다(P19·I4 — 넷 다 404 다).
    chip = kind in ("code", "json", "md", "html")
    # 자동 갱신 스크립트(이슈 #746 Task 7) — `.wtstate` chip 이 서는 화면에만 태운다
    # (P14, 재리뷰로 명확화 — `wtv is not None` 만으로는 넓다: chip 이 꺼진 kind
    # 에도 이 화면 몸통이 들어오면 광고 없는 채로 갱신기만 붙어 거짓을 낸다).
    wt_js_tag = f'<script>{ui.WT_JS}</script>' if wtv is not None and chip else ""
    # 코드 추적(이슈 #749) — BLOB_JS(`window._codeCaret`) 뒤에 싣는다. 조각 주소는 태그가
    # 나른다(`document.currentScript`). 「커밋본 보기」(wt=0)로 보던 화면이면 그 뜻을 싣는다.
    trace_url = url(key, ref, "trace", path, wt="0" if _first(q, "wt") == "0" else None)
    trace_tag = f'<script data-trace="{ui.addr(ui.esc(trace_url))}">{ui.TRACE_JS}</script>'
    is_new = path not in snap.fileset
    # raw 로 이 파일을 받을 수 있는가(P8 재재리뷰) — 스냅샷 raw(`read_blob`)는 상한이
    # 없어 늘 참이다. 작업 트리 raw(`unc`)는 `livediff.RAW_MAX_BYTES` 로 잘린다 —
    # blob 화면 예산(`CODE_VIEW_MAX_BYTES`, 훨씬 작다)과는 다른 값이라 따로 잰다.
    # 이미지·이진·csv 의 raw 링크·잘림 카드가 이 값으로 죽은 링크를 안 낸다.
    if unc:
        import livediff
        raw_ok = size <= livediff.RAW_MAX_BYTES
    else:
        raw_ok = True
    # 원격 브랜치 비교 범위(이슈 #1374 결정 36·85) — 위 띠(앞·다음), 레일 표식, 본문 칠(끝이 그린 끝 그대로일 때만).
    rng = _range_of(spec, ref, q) if wtv is None else None

    def marks(lines):
        if wtv is not None:
            return _wt_lines(wtv, spec, ref, path, lines, nlines, truncated)
        if rng is not None and rng.to == sha:
            return _range_lines(spec, ref, rng, path, lines, nlines, truncated)
        return lines, ""
    body = (_rail(spec, ref, sha, snap, path, q, wtv=wtv, rng=rng) + _tabstrip(spec, ref, path, action="blob")
            + (_band_card(spec, ref, sha, rng, path, "blob") if rng else "")
            + blob_head(spec, ref, sha, path, size, nlines, q,
                        current="render" if kind == "md" and not md_src else "code",
                        wtv=wtv, chip=chip, is_new=is_new, wt_err=wt_err, kind=kind, rng=rng, ask=kind not in ("image", "binary")))
    # 찾기 손잡이(`fc`·`fw`)와 검색에서 온 질의(`q`)는 갈래 둘이 똑같이 쓴다 —
    # 여기서 한 번만 읽는다. 값 검사는 `?f=` 와 같은 규약(길이 상한 + strip).
    fcase, fword = _first(q, "fc") == "1", _first(q, "fw") == "1"
    came_from = _first(q, "q").strip()[:codecache.Q_MAX]
    if kind == "image":
        if raw_ok:
            body += (f'<div class="card"><img src="{ui.addr(ui.esc(url(key, ref, "raw", path)))}" '
                     f'alt="{ui.esc(path)}" style="max-width:100%"></div>')
        else:
            # I4+M9 잔여(P8 재재리뷰) — raw 가 413 을 낼 주소를 <img src> 로 심지
            # 않는다(브라우저가 그 자리에 깨진 그림 아이콘만 그린다). 대신 크기만.
            body += (f'<div class="card">{ui.empty("이미지가 작업 트리 raw 예산을 넘는다")}'
                     f'<p class="meta">{size:,} B</p></div>')
    elif kind == "binary":
        if raw_ok:
            body += (f'<div class="card">{ui.empty("이진 파일")}<p class="meta">'
                     f'<a href="{ui.addr(ui.esc(url(key, ref, "raw", path)))}">raw 내려받기</a></p></div>')
        else:
            body += (f'<div class="card">{ui.empty("이진 파일")}'
                     f'<p class="meta">{size:,} B — 작업 트리 raw 예산을 넘어 못 받는다.</p></div>')
    elif kind == "md":
        # 렌더가 기본, 원문은 아래 접이 — 그리고 머리의 「원문」 손잡이가 `v=src` 로
        # **원문 모드**를 연다(#717 눈 게이트 6: 접이가 맨 아래라 눈에 안 띄었다).
        # 원문 모드는 일반 코드 갈래와 같은 꼴(찾기 칸·`?f=`·`#L<n>`·BLOB_JS)이고
        # 렌더가 접이로 내려간다. 되돌아가는 손잡이(「렌더」)는 같은 자리에 선다.
        lines, mode = code_lines(path, text)
        # 읽는 글이라 폭을 묶는다(`.mdread`, 이슈 #2310 판단 13) — 코드·표·미리보기는 폭 전부다.
        # 머리글 id 는 `/docs` 와 같은 길(Slugger + plain_heading)이고, 줄 닻 `id="L<n>"` 은 기본(렌더) 모드만 단다 — 원문 모드는
        # 코드 줄이 그 id 를 가지니 렌더 접이엔 안 단다(이슈 #20571, `esq-view <md>:<줄>` 주소가 렌더 블록에 닿게).
        slugger = docsections.Slugger()
        with textlinks.by(_pc_shown(ref)):
            md_body = mdrender.md_html(
                text, anchors=lambda raw: slugger(docsections.plain_heading(raw)),
                links=_md_links(spec, ref, snap, path, q, wtv), line_ids=not md_src)
        rendered = _ask_face(f'<div class="card mdread">{md_body}</div>')
        if md_src:
            find = _first(q, "f").strip()[:codecache.Q_MAX]
            src_lines = _src_lines(text)
            lines = _qmark_lines(lines, src_lines, mode, came_from)
            note = ""
            if find:
                lines, note = _find_lines(lines, src_lines, find, case=fcase, word=fword)
            lines, wt_note = marks(lines)
            note += wt_note
            body += (_find_bar(find, q, case=fcase, word=fword)
                     + _fold("mdview", "렌더", rendered)
                     + _ask_face(f'<div class="{card}">{note}{_code_block(lines, mode)}</div>')
                     + f'<script>{ui.BLOB_JS}{ui.BLAME_JS}{ui.ANNOT_JS}</script>' + trace_tag + wt_js_tag)
        else:
            if wtv is not None:
                # md 렌더 모드(기본 화면)는 이 카드가 **본문 전체**다 — wt.js(Task 7)
                # 가 이 카드를 통째로 간다(브리프 Step 4 — `wtcode wtmd`).
                rendered = _ask_face(f'<div class="card wtcode wtmd mdread">{md_body}</div>')
            # 이 화면엔 BLOB_JS 조차 없다(위 주석 "스크립트 없음") — 그래도 작업
            # 트리 모드면 wt.js 한 줄은 필요하다(본문 끝에 붙인다, 브리프 Step 3).
            # 렌더 카드가 줄 닻을 가졌으니 접힌 원문 줄은 id 를 뗀다(같은 id 가 둘이면 주소가 접힌 쪽으로 간다)
            # — 번호는 `data-n` 으로 남긴다: 코멘트 바구니(web/tray.js)가 접이 안 줄을 그것으로 담는다
            raw_lines = [_LN_ID_RE.sub(r'<div class="l" data-n="\1">', ln, count=1) for ln in lines]
            body += rendered + _fold("mdraw", "원문", _ask_face(_code_block(raw_lines, mode))) + wt_js_tag
    elif kind == "html":
        # **코드가 기본이고 미리보기는 접어 둔다**(#717 눈 게이트 A=1, 2026-09-22).
        # md 는 렌더 우선 그대로다 — md 는 읽는 문서고, 이 저장소의 html 은
        # 대부분 화면 원문(websquare.html 류)이라 사용자는 코드를 보러 온다.
        # 종전(렌더 우선·원문 접이)에서 뒤집었을 뿐 두 갈래 다 남아 있다.
        # 렌더는 `preview` 라우트를 iframe 으로 물린다(같은 문서를 srcdoc 로 심으면
        # 상대 리소스의 기준 URL 이 이 페이지가 되어 css·js 가 전부 어긋난다).
        # iframe `src` 는 접힌 채로도 즉시 싣는다 — 종전에도 매번 실렸고,
        # 스크립트가 죽어도 접이를 열면 그 자리에 있어야 한다.
        #
        # 찾기 칸(`?f=`)과 줄 앵커(`#L<n>`)는 검색 히트가 이 뷰로 들어오는 주
        # 진입로다(`hits` 가 `blob/<path>#L<n>` 을 낸다) — 원문이 늘 펼쳐져 있으니
        # 접이를 열 일 없이 곧장 닿는다(종전 리뷰 I1 의 회귀 지점이 사라진다).
        find = _first(q, "f").strip()[:codecache.Q_MAX]
        lines, mode = code_lines(path, text)
        src_lines = _src_lines(text)
        lines = _qmark_lines(lines, src_lines, mode, came_from)
        note = ""
        if find:
            lines, note = _find_lines(lines, src_lines, find, case=fcase, word=fword)
        # 미리보기(`preview` 라우트)는 **스냅샷만** 읽는다(작업 트리 모드를 모른다) —
        # 이슈 #746 P26. 신규 파일(`is_new`)은 스냅샷에 없어 그 라우트가 404 이므로
        # iframe·링크를 아예 안 심는다(404 를 심으면 비어 보이는 틀만 남는다). 미커밋
        # 수정(`unc`)은 스냅샷(=커밋본)을 보여 주는 것이므로 그 사실을 이름표로 단다
        # — 코드 카드는 지금 디스크인데 미리보기는 옛 커밋본이면 둘이 달라 보인다.
        fold = ""
        if not is_new:
            src = ui.esc(url(key, ref, "preview", path))
            stale = ('<p class="meta">미리보기는 커밋본 기준 — 미커밋 수정은 안 보인다.</p>'
                     if unc else "")
            preview = (f'<div class="card"><iframe class="htmlprev" src="{ui.addr(src)}" '
                       f'sandbox="allow-scripts" title="{ui.esc(path)} 미리보기"></iframe>'
                       f'{stale}'
                       f'<p class="meta"><a href="{ui.addr(src)}" target="_blank" rel="noopener">'
                       f'새 탭에서 열기</a></p></div>')
            fold = _fold("htmlprev", "미리보기", preview)
        lines, wt_note = marks(lines)
        note += wt_note
        # 순서는 일반 코드 갈래와 같다: 찾기 칸(sticky) → 접힌 것(미리보기) → 본문.
        body += (_find_bar(find, q, case=fcase, word=fword)
                 + fold
                 + _ask_face(f'<div class="{card}">{note}{_code_block(lines, mode)}</div>')
                 + f'<script>{ui.BLOB_JS}{ui.BLAME_JS}{ui.ANNOT_JS}</script>' + trace_tag + wt_js_tag)
    elif kind == "csv":
        # 맨 앞 BOM(U+FEFF)은 걷는다(#760 G4-12) — `decode("utf-8")` 이 남긴 그 글자가 첫 칸
        # 앞에 붙어 csv 가 인용 필드를 못 알아보고 `"Solution"` 을 따옴표째 냈다.
        rows = list(csv.reader(io.StringIO(text[1:] if text.startswith("\ufeff") else text)))
        shown = rows[:CSV_MAX_ROWS + 1]

        def tr(r, cell):
            return "<tr>" + "".join(f"<{cell}>{ui.esc(c)}</{cell}>" for c in r) + "</tr>"
        # 첫 행은 머리 행이다 — `<thead><th>` 로 내고 세로 스크롤 상자(`.csvwrap`) 안에서 위에
        # 붙박는다. 상자에 높이 상한을 주는 이유: `.tablewrap` 의 overflow-x 가 이미 스크롤
        # 조상이라, 상자가 세로로 안 구르면 sticky 가 페이지 스크롤에 끝내 안 걸린다.
        trs = ((f"<thead>{tr(shown[0], 'th')}</thead>" if shown else "")
               + (f"<tbody>{''.join(tr(r, 'td') for r in shown[1:])}</tbody>" if len(shown) > 1 else ""))
        if len(rows) > CSV_MAX_ROWS + 1:
            tail = (f'<p class="meta">{CSV_MAX_ROWS}행까지 — 전체는 raw</p>' if raw_ok else
                    f'<p class="meta">{CSV_MAX_ROWS}행까지 — 전체는 작업 트리 raw 예산을 넘어 못 받는다.</p>')
        else:
            tail = ""
        body += (f'<style>{_CSV_CSS}</style>'
                 + _ask_face(f'<div class="card"><div class="tablewrap csvwrap"><table class="csv">{trs}</table></div>{tail}</div>'))
    else:
        # `reformatted`(재리뷰 Important 1, P28) — json 재포맷(`sort_keys`·`indent=2`)이
        # 원문을 실제로 바꿨으면 참. 띠는 git diff 가 준 **원문** 줄 번호로 칠하는데, 화면은
        # 재포맷된 다른 줄 배치를 보여 주므로 그대로 두면 엉뚱한 줄에 「미커밋」 이 앉는다
        # (탐침: 키 순서가 바뀌면 표식이 통째로 다른 줄로 간다). 재포맷 안 됐으면(이미 그
        # 모양이었거나 json 이 아니면) 원문 줄과 화면 줄이 1:1 이라 표식을 그대로 켠다.
        reformatted = False
        if kind == "json":
            try:
                pretty = json.dumps(json.loads(text), indent=2, ensure_ascii=False, sort_keys=True) + "\n"
                reformatted = pretty != text
                text = pretty
            except ValueError:
                pass
        find = _first(q, "f").strip()[:codecache.Q_MAX]
        lines, mode = code_lines(path, text)
        src_lines = _src_lines(text)
        lines = _qmark_lines(lines, src_lines, mode, came_from)
        note = ""
        if find:
            lines, note = _find_lines(lines, src_lines, find, case=fcase, word=fword)
        if reformatted and ((wtv is not None and path in wtv.all.by_path) or (rng is not None and rng.to == sha)):
            note += ('<p class="meta">바뀐 줄 표식 없음 — 보기 좋게 다시 쓴 json 이라 '
                     '원본 줄 번호와 다르다.</p>')
        else:
            lines, wt_note = marks(lines)
            note += wt_note
        # 순서: 찾기 칸(sticky) → 아웃라인(접힘) → 본문. JS 는 본문 뒤 — `.code .l`
        # 이 다 그려진 뒤에 훑는다.
        # 아직 안 푼 판이면 푼 뒤에야 되는 둘은 자리를 먼저 잡고 뒤에 채운다(이슈 #20668, `render_late`).
        late = snap.light and not is_new
        prev = screen_preview(spec, sha, path, text, is_new=is_new, unc=unc)
        outline = "" if unc else _late_outline(path, text) if late else _outline(snap, path)
        if late and prev:
            prev = _late_button(prev)
        if late and (prev or outline):
            trace_tag += (f'<script data-late-src="{ui.addr(ui.esc(url(key, sha, "blob", path, frag="late", t=None)))}">'
                          f'{ui.CODELATE_JS}</script>')
        body += (prev
                 + _find_bar(find, q, case=fcase, word=fword) + outline
                 + _ask_face(f'<div class="{card}">{note}{_code_block(lines, mode)}</div>')
                 + f'<script>{ui.BLOB_JS}{ui.BLAME_JS}{ui.ANNOT_JS}</script>' + trace_tag + wt_js_tag)
    if truncated:
        # html 은 미리보기가 `preview` 라우트로 **전문**을 렌더한다 — 잘린 것은
        # 원문뿐이다(신규 파일은 미리보기 자체가 없다 — 위 P26 이라 이 문구도 뺀다).
        html_has_preview = kind == "html" and not is_new
        _what = ("원문은 " if html_has_preview else "") + f"{CODE_VIEW_MAX_BYTES:,} B 까지만 보여준다."
        if unc and is_new:
            # 신규 파일은 상한 없는 커밋본 raw 가 없다 — 작업 트리 raw 하나뿐이고,
            # 그 예산(`livediff.RAW_MAX_BYTES`, `raw_ok` 참조)을 넘으면 "전체를
            # 받을 길" 자체가 없다(I4). 안 넘으면(blob 화면 예산만 넘었을 뿐) raw
            # 자신은 여전히 전체를 낸다 — 없는 길처럼 말하지 않는다(P8 재재리뷰).
            if raw_ok:
                body += (f'<div class="card">{ui.alert("잘림", _what, "")}'
                         f'<p class="meta"><a href="{ui.addr(ui.esc(url(key, ref, "raw", path)))}">'
                         f'raw 로 전체</a></p></div>')
            else:
                body += f'<div class="card">{ui.alert("잘림", _what, "작업 트리 파일이라 전체를 받을 길이 없다 — 먼저 커밋하라.")}</div>'
        elif unc:
            # 커밋본이 있는 미커밋 파일 — 작업 트리 raw 는 같은 예산에 걸리지만
            # 커밋본 raw(`wt=0`)는 상한이 없다(`read_blob` 이 전체를 읽는다).
            body += (f'<div class="card">{ui.alert("잘림", _what, "")}'
                     f'<p class="meta"><a href="{ui.addr(ui.esc(url(key, ref, "raw", path, wt="0")))}">'
                     f'커밋본 raw 로 전체</a></p></div>')
        else:
            body += (f'<div class="card">{ui.alert("잘림", _what, "")}'
                     f'<p class="meta"><a href="{ui.addr(ui.esc(url(key, ref, "raw", path)))}">raw 로 전체</a></p></div>')
    if kind not in ("image", "binary"):
        body += ui.herask_tags("file", _token())
    # 크기와 줄 수는 부제에도 선다(이슈 #2310 판단 12) — 폰은 카드의 `.fbase` 를 감춘다.
    return Resp(200, ui.page(path.rsplit("/", 1)[-1], body, active="/code",
                             subtitle=f'{spec["label"]} · {ref} · {_size_text(size, nlines)}', acts=file_acts(body)))


def render_raw(spec, ref, sha, snap, path, q=None, wtv=None):
    if wtv is None and q is not None:
        _wt, wtv, _err = _wt_pair(spec, ref, snap, q)
        # P19(재리뷰) — raw 는 몸통이 순수 바이트라 메타 줄을 낼 자리가 없다. 조회
        # 실패를 조용히 스냅샷으로 무는 것(에러 페이지로 안 끄는 것)이 여기의 "보임"
        # 이다 — html 화면(`render_blob`)의 보이는 안내는 `blob_head` 가 진다.
    data = None
    if wtv is not None and wtv.moved.get(path) is not None:
        # I2 잔여(재리뷰) — 미커밋 이름변경의 옛 경로는 워크트리에 없다(옮겨졌다).
        # `wtv.unc` 는 새 경로로만 키가 서므로 이 관문이 없으면 스냅샷(커밋 시점
        # 이름) 바이트를 raw 가 그대로 내 "지금도 이 이름으로 있다" 는 거짓이
        # 된다 — 워크트리에서 지운 파일과 같은 대접(404)을 받아야 한다.
        raise NotFound(f"{path[:60]} — 작업 트리에서 {wtv.moved[path]} 로 옮겼다")
    if wtv is not None and path in wtv.unc:
        import livediff  # 순환 회피 — raw 예산(RAW_MAX_BYTES)에만 쓴다(P8 재재리뷰)
        _kind, _size, data, why, cut = _load_work(wtv, path, limit=livediff.RAW_MAX_BYTES)
        if why:
            raise NotFound(why)
        if cut:
            # P8(재재리뷰) — raw 는 blob 화면 예산(`CODE_VIEW_MAX_BYTES`, 2MB)이
            # 아니라 **raw 자신의** 예산(`livediff.RAW_MAX_BYTES`, `/live` 의 raw
            # 상한과 같은 값)으로 잘림을 정한다 — blob 예산은 코드 표시용이지 raw
            # 다운로드 상한이 아니다. `_read_work` 가 읽은 그 순간의 잘림(`cut`)
            # 으로 정한다(M5 재리뷰) — 별도 `os.path.getsize` 로 다시 재면 읽기와
            # 재기 사이에 파일이 줄어들 때 잘린 옛 바이트를 200 으로 내보낼 수
            # 있다(TOCTOU). 잘린 바이트를 원문인 척 내지 않는다(`render_preview`
            # 의 같은 자리 판정과 같은 모양).
            if path not in snap.fileset:
                # I4 — 신규 파일은 커밋본이 없어 `?wt=0` 안내가 그 자체로 404 다.
                # 없는 길을 알려주지 않는다.
                hint = "작업 트리 파일이라 전체를 받을 길이 없다 — 먼저 커밋하라.\n"
            else:
                hint = "?wt=0 커밋본 raw 로 받아라(그쪽은 이 상한이 없다).\n"
            return Resp(413, f"작업 트리 파일이 {livediff.RAW_MAX_BYTES:,} B 를 넘는다 — {hint}".encode(),
                        "text/plain; charset=utf-8")
    if data is None:
        data = read_blob(spec, snap, sha, path)
    ext = _ext(path)
    if ext in IMAGE_TYPES:
        headers = ()
        if ext == "svg":
            headers = (("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'"),)
        return Resp(200, data, IMAGE_TYPES[ext], headers)
    name = path.rsplit("/", 1)[-1]
    return Resp(200, data, "application/octet-stream",
                (("Content-Disposition", f'attachment; filename="{urllib.parse.quote(name)}"'),))


def _blob_size(spec, sha, path):
    """`git cat-file -s <sha>:<path>` — 바이트를 안 읽고 크기만 O(1) 로 잰다.
    판정을 못 하면 `None` 이고, 그 경우 **막지 않는다**(뒤의 `read_blob` 이 없는
    경로면 어차피 `NotFound` 를 낸다 — 여기서 fail-closed 로 굴면 정상 파일이
    git 일시 오류에 404 가 된다)."""
    try:
        p = subprocess.run(["git", "-C", spec["path"], "cat-file", "-s", f"{sha}:{path}"],
                           capture_output=True, timeout=gitlog.GIT_TIMEOUT_SEC)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if p.returncode != 0:
        return None
    try:
        return int(p.stdout.strip())
    except ValueError:
        return None


def render_preview(spec, ref, sha, snap, path):
    """브라우저가 렌더할 수 있는 타입으로 파일을 낸다(이슈 #368) — `raw` 가
    `attachment` 로 내려받기만 시키는 자리의 짝이다.

    **HTML 본체와 그 옆 상대 리소스가 같은 라우트를 쓴다.** iframe `src` 를 파일
    경로와 같은 모양(`…/preview/<path>`)으로 두었으므로 문서 안 `../a/x.css` 가
    브라우저에서 저절로 `…/preview/<그 경로>` 로 풀린다 — `<base>` 를 심을 필요가
    없고, 심으면 오히려 옛 경로가 박제된다.

    응답 헤더(`PREVIEW_HEADERS`)는 **타입과 무관하게 언제나** 붙는다. 경로 가드는
    호출부(`check_file`)가, 심링크 방어는 `_snap_file` 이 이미 졌다.

    **표 밖 확장자는 404 다.** jar·zip·exe 를 미리보기로 낼 값이 0인데 자동 발화
    표면만 넓힌다(`PREVIEW_MAX_BYTES` 주석 참조) — 그 갈래는 `raw` 가 진다.
    `svg` 가 `raw`(스크립트 원천 차단 CSP)와 다른 정책을 받는 것은 의도다: 여기서는
    opaque origin 안이라 스크립트가 돌아도 같은 저장소의 html 이 할 수 있는 것을
    넘지 않는다."""
    ctype = PREVIEW_TYPES.get(_ext(path))
    if ctype is None:
        raise NotFound("미리보기 대상이 아니다: " + path[:60])
    # **두 갈래 다 재고 나서 읽는다.** 스냅샷에 있으면 `os.stat`, 없으면(제외 확장자
    # = png·gif·jpg·jpeg·ico·woff·woff2) `git cat-file -s` 로 O(1) 이다. 후자를
    # 상한 밖에 두었더니 하필 증폭 시나리오의 그 경로(`<img src=…>`)가 통째로
    # 빠졌다(리뷰 M2) — 오늘은 저장소 최대가 5.35MB 라 무해하지만, **"실물이
    # 없다" 는 근거는 evidence 디렉터리가 커지면 조용히 뒤집힌다.** 근거가 아니라
    # 코드가 지키게 한다.
    full = _snap_file(snap, path)
    size = os.stat(full).st_size if full is not None else _blob_size(spec, sha, path)
    if size is not None and size > PREVIEW_MAX_BYTES:
        return Resp(413, f"{PREVIEW_MAX_BYTES:,} B 를 넘는다 — raw 로 받아라\n".encode(),
                    "text/plain; charset=utf-8", PREVIEW_HEADERS)
    data = read_blob(spec, snap, sha, path)
    if ctype.startswith("text/html"):
        import showroute        # 함수 안 — showroute 가 이 모듈을 부른다
        data = showroute.with_store(data)
    return Resp(200, data, ctype, PREVIEW_HEADERS)


def _dir_entries(snap, path, extra=()):
    """이 디렉터리의 (하위 디렉터리, 파일) — 둘 다 이름순. 스냅샷 `.files` 는
    평평한 목록이라 접두로 가른다. 트리 페이지와 레일이 **같은 목록**을 봐야
    한 쪽만 파일이 빠지는 일이 없다.

    `extra`: 스냅샷엔 없는 경로(작업 트리의 신규 파일, 이슈 #746) — `snap.files`
    뒤에 이어 붙여 같은 방식으로 접두를 가른다. 기본은 비어 있어 기존 호출은
    그대로다."""
    prefix = path + "/" if path else ""
    dirs, files = set(), []
    for f in (*snap.files, *extra):
        if not f.startswith(prefix):
            continue
        rest = f[len(prefix):]
        if "/" in rest:
            dirs.add(rest.split("/", 1)[0])
        else:
            files.append(rest)
    return sorted(dirs), sorted(files)


RAIL_DIR_MAX = 300      # 한 폴더가 이보다 많으면 레일에선 자르고 「여기서 검색」 으로 넘긴다
RAIL_FIND_MAX = 200     # 트리 필터 결과 상한 — 넘으면 자르고 「더 좁혀라」


def _name_matcher(q):
    """트리 필터의 패턴(#717 눈 게이트 3차) — `*` 는 아무 글자, `|` 는 또는. 그 밖은 글자
    그대로(부분 일치·대소문자 무시). 빈 갈래(`a|`)는 버린다 — 전부 빈 갈래면 None.
    `ui.TREE_JS` 의 폴백 `rx()` 가 같은 규칙을 JS 로 갖는다."""
    alts = [a.strip() for a in q.split("|") if a.strip()]
    if not alts:
        return None
    pat = "|".join(".*".join(re.escape(part) for part in a.split("*")) for a in alts)
    return re.compile(pat, re.IGNORECASE)


def _find_tree(snap, q, limit=RAIL_FIND_MAX):
    """스냅샷 **전체**에서 이름에 `q` 가 든 파일·폴더를 찾아 중첩 트리로 — 닫힌
    폴더 안까지(#717 눈 게이트 3: 종전 필터는 펼쳐진 DOM 만 걸렀다).

    반환 `(tree, n, truncated)`. `tree` 는 `{"d": {이름: 하위}, "f": [이름], "hit": bool}` 꼴 —
    파일 일치는 조상 폴더가 모두 서고(펼친 채), 폴더 이름 일치는 그 행만 선다(접힌 채 —
    자식은 `data-tree` 로 누를 때 온다. `src` 같은 이름이면 수천 파일이 딸려 온다).
    상한을 넘으면 `truncated` 로 자른다 — 셈은 일치 항목 수다(조상 행은 안 센다)."""
    matcher = _name_matcher(q)
    root = {"d": {}, "f": [], "hit": False}
    n, seen_dirs = 0, set()
    if matcher is None:
        return root, 0, False
    hit = matcher.search

    def node_for(parts):
        node = root
        for part in parts:
            node = node["d"].setdefault(part, {"d": {}, "f": [], "hit": False})
        return node

    for f in snap.files:
        parts = f.split("/")
        name = parts[-1]
        # 조상 폴더 이름 일치 — 파일마다 접두를 다시 안 훑는다(같은 폴더는 한 번).
        for i in range(1, len(parts)):
            d = "/".join(parts[:i])
            if d in seen_dirs:
                continue
            seen_dirs.add(d)
            if hit(parts[i - 1]):
                if n >= limit:
                    return root, n, True
                node_for(parts[:i])["hit"] = True
                n += 1
        if hit(name):
            if n >= limit:
                return root, n, True
            node_for(parts[:-1])["f"].append(name)
            n += 1
    return root, n, False


def _find_rows(spec, ref, tree, cur, changed, prefix="", depth=0, keep=None):
    """`_find_tree` 결과를 레일 행으로 — 마크업은 `_rail_rows` 와 같은 계약이다
    (`.tnode/.tdir[data-dir][data-tree]/.tfile[title]`, 들여쓰기 `--d`). 자식이 있는
    폴더는 펼친 채(`on` + `.tree-frag`), 이름만 일치한 빈 폴더는 접힌 채로 선다. `keep` 은 원격 브랜치 비교 범위
    (이슈 #1374 결정 36) — 줄 주소에 그대로 잇는다."""
    key = spec["key"]
    keep = keep or {}
    out = []
    for d in sorted(tree["d"]):
        sub = tree["d"][d]
        full = prefix + d
        cnt = sum(1 for p in changed if p.startswith(full + "/"))
        badge = f' <span class="badge">변경 {cnt}</span>' if cnt else ""
        kids = bool(sub["d"] or sub["f"])
        out.append(f'<div class="tnode" style="--d:{depth}">')
        out.append(
            f'<a class="tdir{" on" if kids else ""}" data-dir="{ui.esc(full)}" '
            f'href="{ui.addr(ui.esc(url(key, ref, "tree", full, **keep)))}" '
            f'data-tree="{ui.addr(ui.esc(url(key, ref, "tree", full, frag="1", **keep)))}">'
            f'{ui.esc(d)}/{badge}</a>')
        if kids:
            out.append('<div class="tree-frag">'
                       + _find_rows(spec, ref, sub, cur, changed, full + "/", depth + 1, keep=keep)
                       + '</div>')
        out.append("</div>")
    for f in sorted(tree["f"]):
        full = prefix + f
        st = changed.get(full)
        mark = " " + _status_pill(st) if st else ""
        cls = "tfile on" if full == cur else "tfile"
        out.append(f'<a class="{cls}" style="--d:{depth}" '
                   f'href="{ui.addr(ui.esc(url(key, ref, "blob", full, **keep)))}" '
                   f'title="{ui.esc(full)}">{ui.esc(f)}{mark}</a>')
    return "".join(out)


def _open_dirs(path, extra):
    """미리 펼칠 디렉터리 — 보고 있는 파일의 조상 전부 + 주소(`x=`)가 말하는 것.
    상태를 따로 저장하지 않는 이유는 여기 있다: 펼침이 **주소에서 파생**된다."""
    out = set()
    parts = [p for p in path.split("/") if p][:-1] if path else []
    for i in range(len(parts)):
        out.add("/".join(parts[:i + 1]))
    for d in extra:
        try:
            d = norm_path(d)
        except NotFound:
            continue
        if d:
            out.add(d)
    return out


def _rail_rows(spec, ref, snap, path, opens, cur, changed, depth=0, extra=(), unc=(), keep=None):
    """한 디렉터리의 행들. `opens` 에 든 하위 디렉터리는 **그 자리에서** 자식까지
    그린다(재귀) — 폴더를 누르면 페이지가 통째로 바뀌던 것이 이 판의 마찰이었다.

    폴더 행은 진짜 `href`(트리 페이지) + `data-tree`(조각) 둘을 함께 갖는다.
    `data-frag` 가 아니다 — 그건 사이트 전역 계약(`ui.FRAG_JS`, 모든 화면
    쉘에 실린다)이 페이지 로드 즉시 통째로 fetch 해 `replaceWith` 로 갈아
    끼우는 속성이라, 레일의 `.tdir` 가 그걸 쓰면 클릭 한 번 없이 뿌리 행이
    자기 자식으로 치환돼 `ui.TREE_JS` 의 클릭·`x=` 동기화가 엉뚱한 노드를
    잡는다(라이브 게이트 실측 — 리뷰 라운드 2).
    `ui.TREE_JS` 가 조각을 끼우고, 스크립트가 죽으면 `href` 로 이동해 산다.
    `--d` 는 들여쓰기 깊이로, CSS 가 padding 으로 환산한다.

    `extra`·`unc`(이슈 #746 판 2): `extra` 는 스냅샷 밖 신규 파일 목록(`_dir_entries`
    로 그대로 넘긴다), `unc` 는 미커밋 경로 집합 — 그 안의 파일 행엔 미커밋 점
    (`.wdot`)을 더 단다. 둘 다 기본은 비어 있어 작업 트리 모드가 아닌 호출은
    그대로다. `keep` 은 원격 브랜치 비교 범위(이슈 #1374 결정 36) — 폴더·파일 주소와 폴더 조각 주소에 잇는다(레일이
    펼친 폴더도 같은 범위로 센다)."""
    key = spec["key"]
    keep = keep or {}
    dirs, files = _dir_entries(snap, path, extra)
    prefix = path + "/" if path else ""
    out = []
    for d in dirs[:RAIL_DIR_MAX]:
        full = prefix + d
        n = sum(1 for p in changed if p.startswith(full + "/"))
        badge = f' <span class="badge">변경 {n}</span>' if n else ""
        on = full in opens
        out.append(f'<div class="tnode" style="--d:{depth}">')
        out.append(
            f'<a class="tdir{" on" if on else ""}" data-dir="{ui.esc(full)}" '
            f'href="{ui.addr(ui.esc(url(key, ref, "tree", full, **keep)))}" '
            f'data-tree="{ui.addr(ui.esc(url(key, ref, "tree", full, frag="1", **keep)))}">'
            f'{ui.esc(d)}/{badge}</a>')
        if on:
            out.append('<div class="tree-frag">'
                       + _rail_rows(spec, ref, snap, full, opens, cur, changed, depth + 1,
                                    extra=extra, unc=unc, keep=keep)
                       + '</div>')
        out.append("</div>")
    for f in files[:RAIL_DIR_MAX]:
        full = prefix + f
        st = changed.get(full)
        mark = " " + _status_pill(st) if st else ""
        if full in unc:
            mark += ' <span class="wdot" title="미커밋"></span>'
        cls = "tfile on" if full == cur else "tfile"
        out.append(f'<a class="{cls}" style="--d:{depth}" '
                   f'href="{ui.addr(ui.esc(url(key, ref, "blob", full, **keep)))}" '
                   f'title="{ui.esc(full)}">{ui.esc(f)}{mark}</a>')
    return "".join(out)


def _rail(spec, ref, sha, snap, path, q, is_dir=False, _changed=None, wtv=None, rng=None, find=""):
    """좌측 붙박이 트리. `chrome=0` 에서는 안 그린다(남의 칸 안이다).

    `snap` 은 `Snap`·`Pending`·`None` 셋 다 올 수 있고 **셋 다 정상**이다.
    스냅샷이 없으면 자리만 잡고 사실을 말한다 — 기다리지도, 만들지도 않는다.
    `render_changes` 가 스냅샷 앞에 서는 계약(#695 M)을 레일이 되돌리면 안 된다:
    `codecache.snapshot()` 은 캐시에 없으면 **그 자리에서 `git archive` 를 시작한다**.
    그래서 파일 화면이 아닌 두 곳(`render_changes`·`render_search`)은
    `codecache.load()`(완성된 것만, 없으면 None)로 받아 넘긴다.

    `_changed` : 호출자(`render_tree`)가 이미 같은 인자로 `_changed_set` 을
    구한 경우 그 결과 `(mb, changed)` 를 넘긴다 — 안 넘기면 여기서 다시 잰다.
    render_tree 는 자기 행 표식에도 같은 값이 필요해 이미 한 번 재므로, 넘기지
    않으면 렌더 한 번에 `merge-base` 가 두 번 뜬다(캐시가 없는 호출이라 그
    비용이 곧바로 서브프로세스 수에 찍힌다 — 실측: 트리 렌더 2회에 merge-base
    4회, `test_tree_marks_changed_files_and_dirs_and_caches_the_set` 의
    `== 2` 단언이 깨진다).

    `wtv`(이슈 #746 판 2) : 작업 트리 모드면 표식 재료를 `_changed_set` 대신
    여기서 뽑는다 — 브랜치 전체 변경(`wtv.changed`) · 신규 파일(`wtv.new_files`,
    스냅샷 밖이라 `_dir_entries` 가 따로 받아야 보인다) · 미커밋 집합(`wtv.unc`,
    파일 행의 `.wdot`). `_changed` 와 동시에 올 일은 없다(`render_tree` 는 아직
    `wtv` 를 안 넘긴다 — Task 6).

    `rng`(이슈 #1374 결정 36, `_RangeCtx`) : 원격 브랜치 비교 범위 — 표식을 그 범위의 이름 상태로 세고(`_changed` 가
    없을 때) 레일 머리·폴더·파일 주소에 범위를 잇는다. `find`(C33) : 레일 칸의 처음 값 — 트리 화면 GET 의 `q` 만
    넘긴다(`tree.js` 가 로드 때 그 값으로 한 번 거른다)."""
    if not ui.chrome_on():
        return ""
    keep = rng.keep() if rng else {}
    head = (f'<div class="railhead"><a href="{ui.addr(ui.esc(url(spec["key"], ref, "tree", **keep)))}">'
            f'{ui.icon("folder_open")} {ui.esc(ref)}</a></div>'
            # 트리 필터(#717 눈 게이트 2) — **펼쳐진 범위 안**을 이름으로 거른다.
            # 폼이 아니라 맨 입력이다: 서버 왕복이 없고(`ui.TREE_JS` 가 DOM 만
            # 숨긴다) Enter 를 쳐도 아무 데도 안 간다. 저장소 전체 파일 검색은
            # 머리의 `q=` 가 이미 맡고 있다(「경로 일치」가 최상단, 진단 반증 항목).
            '<input class="treefind" type="search" '
            + (f'value="{ui.esc(find)}" ' if find else "")
            + 'placeholder="트리에서 찾기 (t)" aria-label="트리에서 찾기" autocomplete="off">')
    # 머리+필터를 한 상자로 — `.railtop` 이 sticky 라 트리를 스크롤해도 위에 남는다.
    head = f'<div class="railtop">{head}</div>'
    if isinstance(snap, codecache.Pending):
        body = '<p class="meta">스냅샷 준비 중 — 잠시 뒤 새로고침.</p>'
    elif snap is None:
        # `render_changes`·`render_search` 는 `codecache.load()`(완성된 것만)로
        # 받으므로 `None` 은 "지금 뜨는 중"이 아니라 "아직 한 번도 안 떴다"다 —
        # 진행 신호가 없다(그 둘은 `get_snap` 을 안 부른다, #695 M). "준비 중"
        # 이라 하면 새로고침이 답이라는 거짓말이 된다: 브랜드 뉴 브랜치의
        # `/changes` 는 새로고침해도 영영 그대로다(pre-existing
        # `test_changes_skips_the_snapshot` 실측 — 온 페이지에 "준비 중" 이
        # 없어야 한다는 계약이 이미 있었다).
        body = '<p class="meta">아직 스냅샷이 없다 — 파일을 하나 열면 받는다.</p>'
    else:
        if wtv is not None:
            changed, extra_files, unc = wtv.changed, wtv.new_files, wtv.unc
        else:
            if _changed is not None:
                _mb, changed = _changed
            elif rng is not None:
                changed = _range_changed(spec, rng)
            else:
                _mb, changed = _changed_set(spec, sha, spec["base"])
            extra_files, unc = (), ()
        # 디렉터리 화면에서는 **그 디렉터리 자신**도 펼친다 — `_open_dirs` 는
        # "보고 있는 파일의 조상"을 내므로 `/tree/src` 면 아무것도 안 펼쳐진다.
        # 파일 화면(`path` 가 파일)에서는 `extra` 에 그 파일이 들어가도
        # `norm_path` 를 지나 디렉터리가 아닌 채 집합에 남을 뿐이라 무해하다.
        extra = list(q.get("x") or [])
        if is_dir and path:
            extra.append(path)
        opens = _open_dirs(path, extra)
        body = _rail_rows(spec, ref, snap, "", opens, path, changed, extra=extra_files, unc=unc, keep=keep)
    # 몸통은 `.railbody` 한 상자 — 트리 필터가 통째로 갈아 끼우고 되돌린다.
    # 폭 손잡이(#717 눈 게이트 3차 — 트리 칸만, 합격선 「밖」에서 사용자 요청으로 당김).
    # 레일의 형제로 fixed 배치 — 레일 안에 두면 overflow:auto 에 갇혀 스크롤과 함께 움직인다.
    # 코멘트 바구니 자리(이슈 #746 판 2 Task 9) — 레일과 한 응답을 타므로 `chrome=0`
    # 이면 `_rail` 자체가 위에서 `""` 를 돌려줘 바구니도 함께 빠진다(남의 칸 안이라
    # 그리지 않는다는 계약을 이 자리도 그대로 물려받는다). 토큰은 스레드 지역
    # `_token()`(`handle()` 이 요청마다 심는다) — 보내기 폼이 그 값을 그대로 진다.
    # `data-max`(fix round 1, 판정 P47) — 곳 수 상한의 SOT 는 `codeinbox.ITEMS_MAX`
    # 하나다(`codesend.clean()` 이 자르는 값과 같은 이름). tray.js 는 이 값을 읽어
    # 서버가 어차피 버릴 21번째부터는 담기 자체를 막는다.
    tq = urllib.parse.urlencode({"repo": spec["key"], "ref": ref})
    tray = (f'<div id="codetray" data-token="{ui.esc(_token())}" data-repo="{ui.esc(spec["key"])}"'
            f' data-ref="{ui.esc(ref)}" data-sha="{ui.esc(sha)}"'
            f' data-max="{codeinbox.ITEMS_MAX}"'
            f' data-targets="{ui.addr(ui.esc("/code-inbox/targets?" + tq))}"'
            f' data-send="{ui.base()}/code-inbox/send" data-status="{ui.base()}/code-inbox/status"></div>'
            f'<script>{ui.TRAY_JS}</script>')
    return (f'<aside class="coderail">{head}<div class="railbody">{body}</div></aside>'
            f'<div class="railgrip" role="separator" aria-orientation="vertical" tabindex="0" aria-label="트리 폭" '
            f'title="끌거나 ← → 로 트리 폭 조절 · 두 번 누르거나 Enter 로 기본 폭"></div>'
            f'<script>{ui.TREE_JS}</script>'
            + tray)


def render_tree(spec, ref, sha, snap, path, q=None, wtv=None):
    q = q or {}
    key = spec["key"]
    # base 대비 바뀐 파일 표식(이슈 #695 M) — 안 바뀐 행은 마크가 빈 문자열이라
    # 마크업이 그대로다. 삭제된 경로는 스냅샷에 없어 행이 안 서지만 디렉터리
    # 셈엔 든다(그 디렉터리에서 무언가 바뀐 건 사실이다).
    #
    # 작업 트리 모드(이슈 #746 Task 6) — `_dispatch_file` 은 새 폴더 갈래(스냅샷
    # 밖 폴더)에서만 `wtv` 를 채워 넘긴다; 그 밖(보통 디렉터리)은 여기서 직접
    # 구한다. `_wt_pair` 한 곳으로 모은다(P17a) — 실패하면(`wt_err`) 스냅샷
    # 표식으로 물러나되 **전체 페이지에서만** 그 사유를 한 줄 보인다(P19,
    # `blob_head` 와 같은 문구) — 조각(레일 폴더 펼침)엔 그 줄을 안 낀다(행
    # 목록만 오는 자리라 산문 줄이 끼면 모양이 깨진다).
    wt_err = ""
    if wtv is None:
        _wt, wtv, wt_err = _wt_pair(spec, ref, snap, q)
    # 원격 브랜치 비교 범위(이슈 #1374 결정 36) — 표식은 그 범위로 세고 줄·레일·칩 주소에 범위를 잇는다.
    rng = _range_of(spec, ref, q) if wtv is None else None
    keep = rng.keep() if rng else {}
    if wtv is not None:
        _mb, changed, extra_files, unc = "", wtv.changed, wtv.new_files, wtv.unc
    elif rng is not None:
        _mb, changed = rng.frm, _range_changed(spec, rng)
        extra_files, unc = (), ()
    else:
        _mb, changed = _changed_set(spec, sha, spec["base"])
        extra_files, unc = (), ()
    if _first(q, "frag") == "1" and _first(q, "q").strip():
        # 트리 필터(#717 눈 게이트 3) — 스냅샷 전체에서 이름 일치를 트리로 내려 레일
        # 몸통을 통째로 바꿔 끼운다(`ui.TREE_JS`). 경로(`path`)는 안 본다 — 필터는 ref
        # 전체가 대상이다. `cur` 는 조각이 모르니 빈 값(켜진 파일 표식은 잃는다).
        needle = _first(q, "q").strip()[:codecache.Q_MAX]
        tree, n, truncated = _find_tree(snap, needle)
        rows = _find_rows(spec, ref, tree, "", changed, keep=keep)
        if truncated:
            rows = (f'<p class="meta">{RAIL_FIND_MAX}건까지만 — 더 좁혀라.</p>' + rows)
        elif not n:
            rows = '<p class="meta">일치하는 이름이 없다.</p>'
        return Resp(200, _frag("tree", rows))
    if _first(q, "frag") == "1":
        # 레일이 폴더를 눌렀다 — 그 자식만 내려 **그 자리에서** 끼운다.
        # **깊이를 이어 붙인다.** 0 으로 두면 세 겹 아래의 자식이 뿌리와 같은
        # 들여쓰기로 서서 트리가 평평해진다(`--d` 가 padding 으로 환산된다).
        depth = len([x for x in path.split("/") if x]) if path else 0
        return Resp(200, _frag("tree", _rail_rows(spec, ref, snap, path, set(), "", changed,
                                                  depth=depth, extra=extra_files, unc=unc, keep=keep)))
    dirs, files = _dir_entries(snap, path, extra_files)
    prefix = path + "/" if path else ""

    def dmark(d):
        n = sum(1 for p in changed if p.startswith(prefix + d + "/"))
        return f' <span class="badge">변경 {n}</span>' if n else ""

    def fmark(f):
        st = changed.get(prefix + f)
        return " " + _status_pill(st) if st else ""
    # 행 앞 아이콘이 폴더와 파일을 가른다(#760 G4-22) — 종전엔 둘 다 같은 굵은 행이라 끝의
    # 「/」 하나로만 갈렸다(레일은 굵기로 가른다). `.row` 는 flex 라 아이콘이 `.row-main` 앞에
    # 제 칸으로 선다 — 이름 칸(`.row-name`) 마크업은 그대로다.
    rows = "".join(
        f'<a class="row" href="{ui.addr(ui.esc(url(key, ref, "tree", prefix + d, **keep)))}">{ui.icon("folder_open")}'
        f'<div class="row-main"><div class="row-name">{ui.esc(d)}/{dmark(d)}</div></div></a>' for d in dirs)
    rows += "".join(
        f'<a class="row" href="{ui.addr(ui.esc(url(key, ref, "blob", prefix + f, **keep)))}">{ui.icon("description")}'
        f'<div class="row-main"><div class="row-name">{ui.esc(f)}{fmark(f)}</div></div></a>' for f in files)
    crumbs = _crumbs(spec, ref, path, leaf=True) if path else f"<b>{ui.esc(spec['label'])}</b>/"
    # 이 디렉터리로 좁힌 검색 — 새 파라미터 없이 좁힘 칸(`g`)을 채운다.
    here = url(key, ref, g=_scope_glob(path))
    # 작업 트리 조회 실패는 전체 페이지에서만 보인다(P19) — 조각은 위에서 이미 반환했다.
    wt_note = f'<p class="meta">{_err_text(wt_err)}</p>' if wt_err else ""
    if wtv is not None and wtv.wt.pc:
        wt_note = f'<p class="meta">{_mode_name(wtv)}</p>'
    rng_note = (f'<p class="meta">{ui.esc(_range_label(spec, rng))} 범위로 표시한다 — 바뀐 파일 {len(changed):,}개가 든 '
                f'곳에 「변경」 표식</p>') if rng else ""
    # 레일 칸의 처음 값(C33) — 트리 화면 GET 의 `q`(랜딩 파일 찾기의 「트리에서 N개 모두 보기」가 싣는다).
    find = _first(q, "q").strip()[:codecache.Q_MAX]
    body = (_rail(spec, ref, sha, snap, path, q, is_dir=True, _changed=(_mb, changed), wtv=wtv, rng=rng, find=find)
            + _tabstrip(spec, ref, action="tree", subpath=path)
            + f'<div class="card"><div class="crumbs">{crumbs}</div>{wt_note}{rng_note}'
            f'{_nav_chips(spec, ref, "tree", rng)}'
            f'<p class="acts"><a href="{ui.addr(ui.esc(here))}">{ui.icon("folder_open")} '
            f'여기서 검색</a></p></div>'
            f'<div class="card"><div class="rows">{rows}</div></div>')
    return Resp(200, ui.page("트리", body, active="/code", subtitle=f'{spec["label"]} · {ref} · {path or "/"}',
                             stage_name="" if path else spec["label"]))   # 파일 목록(뿌리)은 저장소 이름, 폴더는 화면 이름


# ── 랜딩 ────────────────────────────────────────────────────────────────
#
# 이슈 #1374(spec 5.5, 결정 23·24·25·26·27·44·46·58·59·60·78·82·83): 카드 위 찾기 칸 하나가 두 저장소 카드를
# 함께 거른다(`web/codefind.js` 의 `WDFind.landing`). 브랜치·워크트리 줄은 서버가 **모두** 한 번 그리고(펼침 수 밖은
# `hidden`), 브라우저가 친 글자마다 거른다 — 칠 때는 접힌 줄도 선다. 파일은 2자부터 `/code/files` 조각을 묻는다.

# 안 칠 때 「다른 브랜치」가 보이는 줄 수 — 펼침 5 + 접이 15(결정 46). 칠 때는 `remotebranch.FIND_OTHER_MAX`(60).
BRANCHES_MAX = remotebranch.OPEN_ROWS + remotebranch.FOLD_OTHER
_SHA_FMT = "%H%x1f%aI%x1f%s"
_SHA_LIKE = re.compile(r"^[0-9a-fA-F]{7,40}$")
_HEX_ONLY = re.compile(r"^[0-9a-fA-F]+$")
RECENT_FILES_MAX = 200          # 파일 찾기가 「최근 연 파일」로 읽는 `code_recent` 줄 수(저장소마다)
_HELD_TIP = ("브랜치를 잡은 워크트리만 센다 — 기준 브랜치와 detached 워크트리는 빠져 /o 의 워크트리 수보다 적다")
HELD_COUNTS_PATH = "/code/held-counts"  # 첫 화면 뒤에 워크트리 셈 칸(`data-lcount`)을 채우는 조각(이슈 #20060 판 4)
HELD_COUNT_FAIL = " · 조회 실패"        # 셈 칸의 실패 글 — 서버 조회 실패와 쪽의 요청 실패가 같은 글을 쓴다
# 브랜치 줄 기억(이슈 #20060 판 4) — (저장소 키, 요청 접두, 탭 문맥) → {열쇠: 줄 HTML}. 줄 HTML 의 링크가 접두(사외 길
# `/…/c/<id>`)와 탭 문맥에 기대므로 접두마다 따로 든다 — 한 칸을 나눠 쓰면 사외 길과 바로 온 요청이 번갈아 올 때마다
# 줄 2,310개를 다시 짓는다. 그리기마다 그 칸을 새 사전으로 통째 갈아 끼우고(지난 그리기에 쓴 줄만 남는다), 저장소마다
# 최근에 쓴 칸 `ROW_MEMO_SLOTS` 개만 남긴다. 칸 꺼내기·바꿔 끼우기는 `_ROW_LOCK` 안에서 한다.
_ROW_MEMO = {}
_ROW_LOCK = threading.Lock()
ROW_MEMO_SLOTS = 4
ROW_MEMO_FRESH_DAYS = 8         # 커밋이 이보다 최근인 줄은 시각 글이 지금에 기대(`ui.ts` 7일 상대 시각) 기억하지 않는다
_META_MEMO = {}                 # sha → (at, subject) — 커밋은 바뀌지 않는다(이슈 #20060 판 4)
_META_MEMO_MAX = 1024
_META_LOCK = threading.Lock()


def _now():
    """랜딩 줄의 「지금」 — 시험이 갈아 끼운다."""
    return datetime.datetime.now()


def landing_target(ref, pick, go):
    """랜딩 「열기」·Enter 의 (저장소 키, ref) — 결정 23, 서버가 정한다. 저장소 순서는 `config.MERGE_REPOS` 등록 순이다
    (첫 저장소가 「EdgeSquare」 자리 — 기본 키 `MERGE_REPO_DEFAULT` 가 아니라 카드 순서와 같은 순서).
    빈 칸 → 첫 저장소 base. 정확한 이름(저장소 순으로 그 ref 목록에 있거나 단일형이 rev-parse 된다 — 16진 글자만인
    말은 짧은 sha 로 풀려 엉뚱한 커밋이 「정확한 이름」이 되지 않게 이 길에서 뺀다) → `pick=<키>:<ref>`(그 저장소 목록에
    있을 때만) → sha 모양(7~40 hex, 저장소 순으로 처음 풀린 곳의 전체 sha) → 친 글자 그대로 첫 저장소. 등록 저장소가
    없으면 None. `go` 는 빈 칸 제출의 표식이다(`parse_qs` 가 `ref=` 를 지운다)."""
    keys = list(config.MERGE_REPOS)
    if not keys:
        return None
    ref = (ref or "").strip()
    if not ref:
        return keys[0], config.MERGE_REPOS[keys[0]]["base"]
    for k in keys:
        spec = dict(config.MERGE_REPOS[k], key=k)
        if remotebranch.listed(spec, ref):
            return k, ref
        if _HEX_ONLY.match(ref):
            continue
        try:
            gitlog.resolve(spec["path"], _single_ref(ref))
            return k, ref
        except (NotFound, gitlog.GitError):
            pass
    k, _sep, r = (pick or "").partition(":")
    if k in config.MERGE_REPOS and remotebranch.listed(dict(config.MERGE_REPOS[k], key=k), r):
        return k, r
    if _SHA_LIKE.match(ref):
        for k in keys:
            try:
                return k, gitlog.resolve(config.MERGE_REPOS[k]["path"], ref.lower())
            except (NotFound, gitlog.GitError):
                pass
    return keys[0], ref


def render_landing(q):
    repo_key, ref = _first(q, "repo"), _first(q, "ref").strip()
    if repo_key:
        # 옛 주소(카드마다 칸이던 때의 `/code?repo=<키>&ref=`) 호환 — 그 저장소에서 연다.
        spec = config.merge_repo(repo_key)
        if spec is None:
            raise NotFound("저장소 없음: " + repo_key[:40])
        ref = _open_ref(dict(spec, key=repo_key), ref or spec["base"])
        return Resp(302, "", headers=(("Location", url(repo_key, ref, "changes")),))
    if ref or _first(q, "go"):
        got = landing_target(ref, _first(q, "pick"), _first(q, "go"))
        if got is None:
            raise NotFound("등록된 저장소가 없다")
        key, target = got
        target = _open_ref(dict(config.MERGE_REPOS[key], key=key), target)
        return Resp(302, "", headers=(("Location", url(key, target, "changes")),))
    fetched = fetchstate.parse_fetched(_first(q, "fetched")[:400])
    qv = _first(q, "q")[:200]
    repos = [(key, dict(spec, key=key)) for key, spec in config.MERGE_REPOS.items()]
    cards = [_landing_card(spec, fetched_no=fetched.get(key)) for key, spec in repos]
    running = any(fetchstate.state(key)["state"] == "run" for key, _spec in repos)
    blind = "".join(ui.alert("다른 PC 의 워크트리를 모른다", why, "아래 목록에 그 PC 의 것이 빠져 있다 — 없는 것이 아니다.")
                    for why in wtread.far_trees().lost.values())
    body = (_landing_find(qv, running=running) + blind + _landing_empty(repos)
            + f'<div class="cardgrid wide" id="lgrid" data-lgrid aria-live="polite">{"".join(cards)}</div>'
            f'<p class="meta" id="lkeys">필터 칸에서: 위·아래 화살표 {_cards_word(len(repos))}줄 고르기 · Enter 열기 · Esc 비우기. '
            f'칸 밖에서: f · / 필터 칸</p>')
    page = (f'<div data-land data-files-min="{remotebranch.FILE_FIND_MIN}" '
            f'data-files-delay="{remotebranch.FILE_FIND_DELAY_MS}" '
            f'data-heldcounts="{ui.esc(HELD_COUNTS_PATH)}" data-lcount-fail="{ui.esc(HELD_COUNT_FAIL)}">{body}</div>'
            + _LANDING_STYLE + _landing_remote_style()
            + (_LANDING_PHONE if ui.chrome_on() and not ui.slot_on() else "")   # 패널·칸엔 시트가 없어 행 안 단추를 남긴다
            + f'<script>{ui.FETCHPOLL_JS}</script>'
            + f'<script>{ui.FILTERBOX_JS}</script><script>{ui.CODEFIND_JS}</script>'
            + f'<script src="{ui.addr(ui.SWIPE_JS_URL)}"></script><script>{ui.CODELAND_JS}</script>')
    # 저장소 카드는 넓은 칸 격자에 나란히(#1078) — 안의 브랜치 행이 키 층의 항목이라 .tilegrid 가 아니다.
    sub = f"브랜치·파일 이름 일부를 치면 {_repos_word()}에서 바로 필터가 걸린다"
    # 보이는 찾기 칸(`data-wd-find`)이 서는 화면 — 머리 검색 단추의 `/` 표식을 뗀다(이슈 #1619, #1611 결정 31).
    return Resp(200, ui.page("코드", page, active="/code", subtitle=sub, findbox=True))


def _repos_word(n=None):
    """랜딩 글의 저장소 묶음 이름 — 등록한 저장소 수를 따른다(라이브 측정: 하나뿐인데 「두 저장소」라 했다).
    시안의 「두 저장소」는 둘일 때 그대로다."""
    n = len(config.MERGE_REPOS) if n is None else n
    return "두 저장소" if n == 2 else ("저장소" if n < 2 else "모든 저장소")


def _cards_word(n):
    """키 안내의 카드 마디(뒤에 「줄」이 붙는다) — 카드가 하나면 마디를 뺀다."""
    return "두 카드의 " if n == 2 else ("" if n < 2 else "모든 카드의 ")


def _landing_remote_style():
    import codepick                 # 순환 회피 — codepick 이 이 모듈을 최상단에서 import 한다
    return codepick._STYLE_REMOTE


def _landing_find(q, *, running=False):
    """카드 위 칸 하나(결정 58) — GET `/code`, `name=ref`, 숨은 `go=1`·`pick`. 칸은 공용 거르기 칸(`ui.filter_box`, 이슈
    #20007 판 3 결정 이력 6)이라 보이는 「찾기」 레이블과 「열기」 단추가 없다 — Enter(`enterkeyhint=go`)가 같은 일이고 빈 칸
    Enter 도 폼을 보낸다(web/codefind.js). `/` 는 `data-wd-find`(keys.js `focusSearch`), `f` 는 `data-wd-filter` 로 이 칸에
    온다. 지우기·Esc·주소 `q`·칸 안 수는 공용 모듈(web/filterbox.js) 몫이다. 자동 포커스하지 않는다.
    폼 곁의 「가져오기」(등록 저장소 모두)는 폰에서만 보인다(이슈 #2310) — `running`(한 저장소라도 받는 중)이면 꺼진 채 그리고
    받기가 끝나면 web/codefind.js 가 켠다."""
    import codepick                 # 순환 회피
    first = next(iter(config.MERGE_REPOS.values()), None) or {}
    tip = f'비우고 Enter 면 {first.get("label", "")} 의 {first.get("base", "")}'
    attrs = (f'data-delay="{remotebranch.FIND_DELAY_MS}" aria-controls="lgrid" aria-describedby="lkeys" '
             f'title="{ui.esc(tip)}"')
    return (f'<div class="card lfindcard"><form method="get" action="{ui.base()}/code" class="lfind" data-lform>'
            + ui.filter_box("브랜치·파일·커밋", "브랜치", q=q, keys=("f", "/"), name="ref", attrs=attrs)
            + '<input type="hidden" name="go" value="1"><input type="hidden" name="pick" value="" data-lpick></form>'
            + codepick._fetch_form("", running=running, back="/code", cls="lfetch lfall", back_attr=" data-lback") + '</div>')


def _landing_empty(repos):
    """두 저장소 모두 걸린 것이 없을 때 카드 위 하나(결정 44 r6) — 첫 줄은 공용 0건 줄(`ui.filter_zero` — 「「q」에 맞는
    브랜치가 없다」와 검색 창 단추, 이슈 #20007 판 3 결정 이력 6), 그 아래 받기 상태와 「가져오기」 하나(두 저장소를 받는다)."""
    import codepick                 # 순환 회피
    stamps = " · ".join(f'{ui.esc(spec["label"])} {fetchstate.status_html(key, notes=False)}' for key, spec in repos)
    return ('<div class="card lempty" data-lempty hidden role="status">'
            + ui.filter_zero("브랜치가")
            + f'<p class="stamp">{stamps}. 방금 올린 브랜치면 받아 와야 보인다.</p>'
            f'{codepick._fetch_form("", back="/code", cls="lfetch", back_attr=" data-lback")}</div>')


def _lead(label):
    """친 동안 줄 둘째 줄 앞에 서는 저장소 이름(결정 59) — `[data-lgrid][data-typing]` 일 때만 보인다(CSS)."""
    return f'<span class="lrepo">{ui.esc(label)} · </span>'


def _landing_mates(spec, rm, view):
    """팀원 묶음(결정 24·46·57) — /o 와 같은 원격 줄, 소제목 아래 받기 상태 글·「가져오기」·결과 문장(결정 16·17).
    팀원 브랜치가 없으면 묶음이 없다. 받기 조각 `group_html`."""
    import codepick                 # 순환 회피
    if not rm.mates:
        return ""
    lead = _lead(spec["label"])
    rows = [codepick._remote_row(rm, r, view, back="/code", new_tab=True, lead=lead, sheet=True) for r in rm.mates]
    running = fetchstate.state(rm.key)["state"] == "run"
    state = (f'<div class="pkstate lstate">{fetchstate.status_html(rm.key, notes=True)}<span class="grow"></span>'
             f'{codepick._fetch_form(rm.key, running=running, back="/code", cls="lfetch", back_attr=" data-lback")}'
             f'</div>' + fetchstate.sentence_html(rm.key, rm.fetched_no, ahead_count=len(rm.ahead)))
    return codepick._group("mates", "팀원 브랜치", rows, sub="본 뒤 올라온 것 먼저, 그다음 받은 순",
                           open_n=remotebranch.OPEN_ROWS, find_open=remotebranch.FIND_OPEN_ROWS,
                           label="팀원 브랜치", after_head=state)


def landing_fragment(key, q):
    """받기 조각(`fetchstate.SCREENS["landing"]`, spec 5.3) — 끝난 받기 뒤 그 카드의 팀원 묶음. 친 값은 쪽이 다시 건다."""
    import codepick                 # 순환 회피
    import remoteview
    spec = dict(config.merge_repo(key) or {}, key=key)
    rm = codepick._Remote(key, fetched_no=fetchstate.result(key).no)
    return {"group_html": _landing_mates(spec, rm, remoteview.view_state(key))}


fetchstate.SCREENS["landing"] = landing_fragment


def _landing_card(spec, *, fetched_no=None):
    """저장소 카드 하나 — 머리(이름·키·칠 때 「N개 걸림」) + 기준 → 팀원 → (내) 워크트리 → 다른 브랜치 → 최근 연
    스냅샷 → (칠 때) 파일(결정 24). git 실패는 **이 카드 안의 경고**로 접는다 — 다른 저장소 카드와 찾기 칸은 산다
    (랜딩이 통째로 "조회 실패" 가 되면 타이핑으로 들어갈 길까지 막힌다)."""
    import codepick                 # 순환 회피
    import remoteview
    key, label, base = spec["key"], spec["label"], spec["base"]
    recent = _recent_shas(key)
    held = _held_everywhere(spec)                       # 브랜치 → 워크트리 경로 목록(30초 캐시, 위생 5)과 다른 PC 의 것
    note, refs, meta = "", [], {}
    try:
        refs = remotebranch.all_refs(spec)
        meta = _commit_meta(spec, recent)
    except gitlog.GitError as e:
        note = ui.alert("브랜치 목록 실패", str(e), act=ui.reread())
    rm = codepick._Remote(key, fetched_no=fetched_no) if refs else None
    mates = {r.name for r in rm.mates} if rm else set()
    base_rows = [r for r in refs if not r.remote and r.name == base]
    held_rows = [r for r in refs if not r.remote and held.get(r.name) and r.name != base]
    other = [r for r in refs if r.name not in mates and not (not r.remote and (r.name == base or held.get(r.name)))]
    lead = _lead(label)
    # 워크트리 셈(「이 판 N개 · 미커밋 M개」)은 첫 화면에서 재지 않는다 — 줄에는 빈 칸만 두고 `/code/held-counts` 가
    # 뒤에 채운다(이슈 #20060 판 4: 워크트리 97개에 git 434번, 5.35초 중 4.61초). 줄은 기억한 것을 다시 쓴다.
    slot = (key, config.base_path(), _tabctx())
    now, old, fresh = _now(), _row_memo_take(slot), {}

    def row(r, wt_paths, *, base=False, more=False):
        return _memo_row(old, fresh, key, lead, r, wt_paths, now, base=base, more=more)

    parts = []
    if base_rows:
        r = base_rows[0]
        parts.append(codepick._group("base", "기준", [row(r, held.get(r.name) or [], base=True)], kind="local"))
    if rm:
        poll = f"/code/fetch-state?repo={key}&screen=landing"
        parts.append(f'<div data-fs-slot="group_html">{_landing_mates(spec, rm, remoteview.view_state(key))}</div>')
    if held_rows:
        rows = [row(r, held.get(r.name) or []) for r in held_rows]
        title = "내 워크트리"
        parts.append(codepick._group("held", title, rows, sub="브랜치를 잡은 것만", sub_tip=_HELD_TIP, kind="local",
                                     open_n=remotebranch.OPEN_ROWS, find_open=remotebranch.FIND_OPEN_ROWS, label=title))
    if other:
        rows = [row(r, [], more=i >= BRANCHES_MAX) for i, r in enumerate(other)]
        over = (f'다른 브랜치는 앞 {remotebranch.FIND_OTHER_MAX}개까지 — 더 좁혀라'
                f'(<span data-fovern>{len(other)}</span>개 걸림).')
        parts.append(codepick._group("other", "다른 브랜치", rows, kind="local", open_n=remotebranch.OPEN_ROWS,
                                     find_open=remotebranch.FIND_OPEN_ROWS, label="다른 브랜치",
                                     idle_max=BRANCHES_MAX, find_max=remotebranch.FIND_OTHER_MAX, over=over))
    _row_memo_put(slot, fresh)                          # 지난 그리기에 쓴 줄만 남긴다(통째 바꿔 끼우기)
    if recent:
        srows = "".join(_snapshot_row(key, sha, meta.get(sha)) for sha in recent)
        parts.append(f'<div data-g="snaps" data-fhide-typing><div class="sect"><span class="t">최근 연 스냅샷</span>'
                     f'</div>{srows}</div>')
    lines = ('<p class="meta lnone" data-lnone hidden role="status">「<span data-fq></span>」 — 이 저장소에는 걸린 것이 '
             '없다.</p>')
    lines += ('<p class="meta" data-lwait hidden>파일 이름을 찾는 중…</p>'
              f'<p class="meta" data-lshort hidden>파일 이름은 {remotebranch.FILE_FIND_MIN}자부터 찾는다.</p>')
    parts.append('<div class="lfiles" data-lfiles hidden></div>')
    attrs = f' data-lfiles-q="{ui.esc(f"/code/files?repo={key}")}"'
    if rm:
        attrs += (f' data-fetchpoll="{ui.esc(poll)}" data-since="{int(fetchstate.state(key)["fetch_no"])}" '
                  f'data-poll-ms="{remotebranch.POLL_MS}" data-err-max="{remotebranch.POLL_ERR_MAX}" '
                  f'data-seencounts="{ui.esc(f"/code/seen-counts?repo={key}")}" '
                  f'data-retry-ms="{remotebranch.SEEN_RETRY_MS}" data-retry-max="{remotebranch.SEEN_RETRY_MAX}"')
    return (f'<div class="card" data-lcard="{ui.esc(key)}"{attrs}><div class="card-head"><span class="card-title">'
            f'{ui.esc(label)}</span>{ui.pill("idle", key)}<span class="grow"></span>'
            f'<span class="meta" data-lhit hidden>0개 걸림</span></div>{note}'
            f'<div class="rows lbody" data-lbody>{lines}{"".join(parts)}</div></div>')


def _commit_meta(spec, shas):
    """sha → (at, subject). 저장소에서 사라진 sha(지워진 워크트리 브랜치의 스냅샷)는
    `--ignore-missing` 으로 조용히 빠진다 — 호출부가 "스냅샷 있음" 으로 낸다.
    shas 는 `_recent_shas` 가 SHA40 으로 거른 값이라 argv 에 그대로 넣어도 된다."""
    if not shas:
        return {}
    with _META_LOCK:
        meta = {sha: _META_MEMO[sha] for sha in shas if sha in _META_MEMO}
    missing = [sha for sha in shas if sha not in meta]
    if not missing:                                     # 커밋은 바뀌지 않는다 — 아는 sha 는 git 을 다시 안 부른다(#20060 판 4)
        return meta
    rc, out, _err = gitlog._run(spec["path"], "log", "--no-walk=unsorted", "--ignore-missing",
                                f"--format={_SHA_FMT}", *missing, "--")
    if rc != 0:
        return meta
    got = {}
    for line in out.splitlines():
        f = line.split("\x1f")
        if len(f) >= 3:
            got[f[0]] = (f[1], f[2])
    with _META_LOCK:                                    # 못 찾은 sha 는 기억하지 않는다 — 받은 뒤 생길 수 있다
        for sha, v in got.items():
            _META_MEMO.pop(sha, None)
            _META_MEMO[sha] = v
        while len(_META_MEMO) > _META_MEMO_MAX:
            _META_MEMO.pop(next(iter(_META_MEMO)))
    meta.update(got)
    return meta


def _ff(*fields):
    """거를 칸(`data-f`) — 칸 사이는 \\x1f(`codefind.js` 가 같은 글자로 가른다)."""
    return ui.esc("\x1f".join(str(x or "").replace("\x1f", " ") for x in fields))


def _row_memo_take(slot):
    """그 칸(저장소 키, 요청 접두, 탭 문맥)의 지난 그리기 줄 사전 — 없으면 빈 사전. 꺼낸 칸을 가장 최근으로 올린다."""
    with _ROW_LOCK:
        got = _ROW_MEMO.pop(slot, None)
        if got is not None:
            _ROW_MEMO[slot] = got
        return got or {}


def _row_memo_put(slot, fresh):
    """이번 그리기의 줄 사전으로 그 칸을 갈아 끼우고, 같은 저장소의 칸은 최근 `ROW_MEMO_SLOTS` 개만 남긴다."""
    with _ROW_LOCK:
        _ROW_MEMO.pop(slot, None)
        _ROW_MEMO[slot] = fresh
        same = [k for k in _ROW_MEMO if k[0] == slot[0]]
        for k in same[:-ROW_MEMO_SLOTS]:
            del _ROW_MEMO[k]


def _memo_row(old, fresh, key, lead, r, wt_paths, now, *, base=False, more=False):
    """`_branch_row` 를 기억해 쓴다(이슈 #20060 판 4 — 줄 2,310개를 매번 짓던 0.36초). 줄 HTML 이 기대는 값 전부가
    열쇠다: 줄 필드·워크트리 경로·base·more·머리글(요청 접두·탭 문맥은 `old`·`fresh` 칸이 가른다), 그리고 시각 글이
    지금에 기대므로 오늘 날짜. 커밋이 `ROW_MEMO_FRESH_DAYS` 보다 최근이면(상대 시각 「N시간 전」) 기억하지 않는다 — 기억한 줄과 새로
    그린 줄이 바이트로 같다. `old` 는 지난 그리기의 사전, `fresh` 는 이번 그리기가 채우는 사전이다."""
    dt, _has_time = ui._parse_ts(r.at)
    if dt is not None and abs((now - dt).total_seconds()) < ROW_MEMO_FRESH_DAYS * 86400:
        return _branch_row(key, lead, r, wt_paths, base=base, more=more, now=now)
    k = (lead, r.name, r.sha, r.at, r.subject, tuple(wt_paths), base, more, now.date())
    html_ = old.get(k)
    if html_ is None:
        html_ = _branch_row(key, lead, r, wt_paths, base=base, more=more, now=now)
    fresh[k] = html_
    return html_


def held_count_text(pr):
    """워크트리 셈 글 하나(`livediff.Probe`) — `/live` 목록과 같은 셈이고 조회가 실패한 워크트리만 「조회 실패」다.
    첫 화면 뒤 `/code/held-counts` 가 이 글을 줄의 `data-lcount` 칸에 채운다(문구는 여기 한 곳)."""
    if pr.unknown:
        return " · 모름" + (f"({_snap_clock(pr.snap_at)}에 떠 둔 것이 있다)" if pr.snap_at else "")
    return HELD_COUNT_FAIL if pr.err else f" · 이 판 {pr.n_all:,}개 · 미커밋 {pr.n_wt:,}개"


def held_counts_json(q=None):
    """GET `/code/held-counts` 몸 — (code, {워크트리 realpath: 셈 글}). 등록 저장소 전부의 브랜치를 잡은 워크트리를
    `livediff.probe_all_cached` **한 번**(한 열쇠, 8워커)으로 잰다 — 늘 그 자리에서 잰 값이다. `/live` 허용목록 밖
    저장소·목록에서 빠진 워크트리는 글이 없다(칸이 빈 채로 남는다 — 예전 줄도 셈을 안 달았다)."""
    import livediff                 # 순환 회피
    wanted = set()
    for key, spec in config.MERGE_REPOS.items():
        spec = dict(spec, key=key)
        if not _open_repo_root(spec):
            continue
        wanted |= {os.path.realpath(p) for ps in _branch_map(spec["path"]).values() for p in (ps or [])}
    far = list(wtread.far_trees().trees.values())
    if not wanted and not far:
        return 200, {}
    wts = [wt for wt in livediff.worktrees().values() if os.path.realpath(wt.path) in wanted] + far
    if not wts:
        return 200, {}
    return 200, {_held_key(p.wt if p.wt.pc else p.wt.path): held_count_text(p) for p in livediff.probe_all_cached(wts)}


def _held_key(p):
    """줄의 셈 칸 이름 — 이 PC 의 것은 실경로, 다른 PC 의 것(`WT`)은 `WT.key`."""
    return os.path.realpath(p) if isinstance(p, str) else p.key


def _held_name(p):
    return os.path.basename(p.rstrip("/")) if isinstance(p, str) else p.slug


def _held_everywhere(spec):
    """{브랜치: [이 PC 의 워크트리 경로, 다른 PC 의 `WT`, …]}. 관제소의 그 이름이 다른 브랜치면 다른 PC 의 것은 안 단다."""
    held = _branch_map(spec["path"])
    far = [w for w in _far_trees(spec) if w.branch and not (w.main and w.branch == spec["base"])]
    if not far:
        return held
    held, tips = {k: list(v or []) for k, v in held.items()}, _far_tips(spec["path"])
    for w in far:
        if _same_name(tips, w):
            held.setdefault(w.branch, []).append(w)
    return held


def _branch_row(key, lead, r, wt_paths, *, base=False, more=False, now=None):
    """로컬·원격 브랜치 줄(`remotebranch.RefRow`) — 목적지는 **변경 파일 목록**(IDE 형 진입점), 기준 줄만 파일 트리이고
    곁 링크 「변경 보기」가 변경 화면이다(결정 25). 폰에서는 기준 줄을 길게 누르면 판(`data-lsheet`, 이슈 #2310 → #20169 — 누름은 파일 트리)이라 판의 줄이 될 숨은
    링크 「파일 트리」를 둔다. 워크트리가 잡은 브랜치는 `/live` 목록과 같은 셈(「이 판 N개 ·
    미커밋 M개」)을 덧달 빈 칸(`data-lcount` = 워크트리 realpath)을 둔다 — 첫 화면 뒤 `/code/held-counts` 가
    채운다(이슈 #20060 판 4). 거르기 칸은 이름 하나(로컬 줄 — 결정 20), `more` 는 안 칠 때 숨는 줄(결정 46 — 펼침
    5 + 접이 15 밖). `now` 는 시각 글의 「지금」이다(줄 기억과 같은 값을 쓴다)."""
    name = r.name
    wt = "".join(" " + ui.pill("ok", "워크트리 " + _held_name(p), "edit")
                 for p in wt_paths)
    counts = "".join(f'<span data-lcount="{ui.esc(_held_key(p))}"></span>' for p in wt_paths)
    attrs = f' data-ref="{ui.esc(name)}" data-repo="{ui.esc(key)}" data-f="{_ff(name)}"'
    head = f'{lead}<code>{ui.esc(r.sha[:10])}</code> · {ui.esc(r.subject)}'
    if not more:                    # 폰 한 줄 꼬리에서 이 마디만 준다 — 2천 개 넘는 숨은 줄에는 요소를 더하지 않는다
        head = f'<span class="lcut">{head}</span>'
    inner = (f'<div class="row-name"><span data-fi="0">{ui.esc(name)}</span>{wt}</div>'
             f'<div class="row-detail">{head} · {ui.ts(r.at, now=now)}{counts}</div>')
    chg = url(key, name, "changes")
    if base:
        tree = url(key, name, "tree")
        return (f'<div class="row lbase"{attrs} data-href="{ui.esc(ui.url(tree))}" data-lsheet="{ui.esc(key)}:{ui.esc(name)}">'
                f'<a class="row-main" href="{ui.addr(ui.esc(tree))}" title="파일 트리로 간다">{inner}</a>'
                f'<a hidden href="{ui.addr(ui.esc(tree))}">{ui.icon("folder_open")}파일 트리</a>'
                f'<a class="pkside" href="{ui.addr(ui.esc(chg))}" title="변경 화면 — 미커밋 카드와 갈라진 뒤 비교">'
                f'{ui.icon("difference")}변경 보기</a></div>')
    return (f'<a class="row" href="{ui.addr(ui.esc(chg))}"{attrs}{" data-more hidden" if more else ""}>'
            f'<div class="row-main">{inner}</div></a>')


_LANDING_STYLE = ('<style>'
                  '.lfindcard{padding:10px 12px}'
                  '.lfind{display:flex;align-items:center;margin:0}'
                  '[data-lcard] .card-head .grow,.lbody .grow{flex:1}'
                  '.lbody .sect{flex-wrap:wrap}.lbody .sect .t{white-space:nowrap}'
                  '.lbody .sect .sub{flex:none;font-weight:400}'
                  '.lbody .sect .right{display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;font-weight:400}'
                  '.lbody details.fold>summary{padding:8px 12px;cursor:pointer;color:var(--muted);font-size:calc(12.5px * var(--uz, 1));'
                  'border-top:1px solid var(--border);list-style:none}'
                  '.lbody details.fold>summary::-webkit-details-marker{display:none}'
                  '.lbody .rvform{display:inline;margin:0}'
                  '.lbody>.meta,.lbody .pkover{margin:6px 12px}'
                  '.lrepo{display:none}[data-lgrid][data-typing] .lrepo{display:inline}'
                  '[data-lgrid] [data-repo].on{outline:2px solid var(--accent);outline-offset:-2px}'
                  '.lbase{flex-wrap:wrap}.lbase>.row-main{flex:1 1 260px;min-width:0}'
                  # 워크트리 알약은 줄 폭보다 길면 알약 안에서 감긴다(이슈 #20317 판 2 확인 — 좁은 마우스 창 171% 에서 알약 하나가 398px 로 문서를 31px 밀었다).
                  # 인라인 블록의 폭은 min(글 폭, 줄 폭)이라 줄에 들어가는 알약(100% 전부)은 오늘 꼴 그대로다. 폰 꼴(`_LANDING_PHONE`)은 뒤에서 nowrap·말줄임으로 덮는다
                  '[data-ref] .row-name>.pill{white-space:normal;overflow-wrap:anywhere}'
                  '.pkside{flex:none;font-size:calc(12.5px * var(--uz, 1));font-weight:600;color:var(--accent);text-decoration:none;'
                  'padding:4px 6px;border-radius:6px}'
                  '.pkside:hover{background:var(--surface-2)}'
                  '@media (pointer:coarse){.pkside{min-height:44px;display:inline-flex;align-items:center}}'
                  '.lfiles mark{background:var(--mark-bg);color:var(--text);font-weight:600;border-radius:2px;padding:0}'
                  '.lfile .row-detail{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}'
                  '@media (max-width:599px){.lfile .row-detail{white-space:normal;overflow-wrap:anywhere}}'
                  '.lempty p{margin:0 0 8px}.lempty form{margin:0}.lempty>.fbox-zero{padding:0 0 4px}'
                  '[data-lempty][hidden],[data-lbody][hidden],[data-lhit][hidden],[data-lnone][hidden],'
                  '[data-lwait][hidden],[data-lshort][hidden],[data-lfiles][hidden]{display:none!important}'
                  # 폰에만 서는 것(이슈 #2310) — 거르기 칸 옆 「가져오기」, 판에 옮겨 갈 줄 아이콘
                  '.lfall{display:none}[data-lsheet]>:not(.row-main) .msr{display:none}'
                  '</style>')
# 폰 꼴(이슈 #2310 판단 11·20) — 브랜치 한 건은 두 줄이고 행 안에 단추가 없다. 팀원·기준 행의 동작은 길게 누르면 여는 판으로 간다(누름은 도착지, 이슈 #20169)
# (web/codeland.js). `/o` 와 같이 쓰는 원격 줄 꼴(`codepick._STYLE_REMOTE`)을 덮으므로 그 뒤에 싣고 `[data-land]` 안에만 건다.
# 행이 2천 개가 넘어 앞 아이콘은 요소 대신 `::before` 로 그린다(글꼴 값은 셸의 접이 표식과 같다).
_LANDING_PHONE = ('<style>@media (max-width:1179px) and (pointer:coarse){'
                  '[data-land] .lfindcard{display:flex;align-items:center;gap:8px}'
                  '[data-land] .lfind{flex:1;min-width:0}'
                  '[data-land] .lfetch{display:none}'
                  '[data-land] .lfall{display:block;flex:none;margin:0}'
                  '[data-land] .lfall .btn{min-height:44px;font-size:calc(14px * var(--uz, 1));font-weight:600;white-space:nowrap}'
                  '[data-land] [data-lsheet]>:not(.row-main){display:none}'
                  # 가름줄은 아이콘 자리를 비우고 글 자리부터 긋는다
                  '[data-land] .row[data-ref]{flex-wrap:nowrap;gap:12px;box-sizing:border-box;min-height:64px;'
                  'border-image:linear-gradient(to right,transparent 44px,var(--border) 44px) 1}'
                  '[data-land] .row[data-ref]::before{content:"graph_1";flex:none;color:var(--muted);'
                  "font-family:'Material Symbols Rounded';font-weight:400;font-size:calc(20px * var(--uz, 1));line-height:1;"
                  "font-variation-settings:'FILL' 0,'wght' 400,'GRAD' 0,'opsz' 20}"
                  '[data-land] .row[data-ref]>.row-main{flex:1 1 0;min-width:0}'
                  '[data-land] [data-ref] .row-name{display:flex;align-items:center;gap:8px;font-size:calc(14px * var(--uz, 1));line-height:calc(22px * var(--uz, 1))}'
                  '[data-land] [data-ref] .row-name>*{flex:0 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}'
                  '[data-land] [data-ref] .row-name>.pill{flex-shrink:.3;max-width:50%;line-height:calc(18px * var(--uz, 1))}'
                  # 이름이 앞, 알약은 줄 오른쪽 끝 — 원격 줄은 알약이 이름보다 먼저 적혀 있다
                  '[data-land] [data-ref] .row-name>[data-fi]{order:-1;margin-right:auto}'
                  '[data-land] [data-ref] .row-detail{display:block;line-height:calc(18px * var(--uz, 1));white-space:nowrap;overflow:hidden;text-overflow:ellipsis}'
                  # 로컬 줄은 판이 없어 잘린 글을 볼 자리가 없다 — 커밋 제목만 줄고 시각과 「이 판 N개 · 미커밋 M개」는 남는다
                  '[data-land] [data-ref] .row-detail:has(>.lcut){display:flex;white-space:pre}'
                  '[data-land] [data-ref] .row-detail>.lcut{flex:0 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis}'
                  '[data-land] [data-ref] .row-detail:has(>.lcut)>:not(.lcut){flex:none}'
                  '[data-land] .pksplit .fix,[data-land] .pksplit .ell{display:inline;white-space:nowrap}'
                  '[data-land] .seenc.never{color:var(--warn)}'
                  '[data-land] .fsres{margin:0 12px 8px}'
                  # 거르는 동안 행에 서는 저장소 이름과 칠한 글자는 그 행의 판에서도 같은 꼴이다
                  'body:has([data-typing]) .sheet .lrepo{display:inline}'
                  'body:has([data-typing]) .sheet mark{background:var(--mark-bg);color:var(--text);border-radius:2px;padding:0}'
                  '}</style>')


# ── 파일 찾기(결정 27·82) ─────────────────────────────────────────────────

def _recent_paths(key):
    """그 저장소의 최근 연 파일 → 순위(0 이 가장 최근). 트래커 `code_recent`(결정 82). 못 읽으면 빈 사전."""
    import tracker                  # codeview 는 tracker 를 머리에서 싣지 않는다(search 와 같은 길)
    try:
        conn = tracker.connect()
        try:
            rows = conn.execute("SELECT path FROM code_recent WHERE repo=? ORDER BY at DESC LIMIT ?",
                                (key, RECENT_FILES_MAX)).fetchall()
        finally:
            conn.close()
    except Exception:                                   # noqa: BLE001 — 기록 때문에 찾기가 죽지 않게
        return {}
    out = {}
    for row in rows:
        out.setdefault(row[0], len(out))
    return out


def _file_hits(files, terms, recent):
    """경로마다 순위 — 최근 연 파일 → 이름이 첫 말과 같음 → 그 말로 시작 → 이름에 모든 말이 듦 → 경로에만 듦.
    말은 모두 경로에 들어야 한다(대소문자 무시). 같은 순위 안은 최근 순위·짧은 경로·경로 글자 순."""
    t0, hits = terms[0], []
    for p in files:
        low = p.lower()
        if not all(t in low for t in terms):
            continue
        name = low.rsplit("/", 1)[-1]
        in_name = all(t in name for t in terms)
        s = 0 if p in recent else 4 if not in_name else 1 if name == t0 else 2 if name.startswith(t0) else 3
        hits.append((s, recent.get(p, 1 << 30), len(p), p))
    hits.sort()
    return [(h[3], h[0] == 0) for h in hits]


def _mark_terms(text, terms):
    low, spans = text.lower(), []
    for t in terms:
        i = low.find(t)
        while t and i >= 0:
            spans.append((i, i + len(t)))
            i = low.find(t, i + len(t))
    spans.sort()
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    out, at = [], 0
    for a, b in merged:
        out.append(ui.esc(text[at:a]) + "<mark>" + ui.esc(text[a:b]) + "</mark>")
        at = b
    return "".join(out) + ui.esc(text[at:])


def _files_resp(body, total):
    return Resp(200, body, ctype="text/html; charset=utf-8",
                headers=(("X-Total", str(int(total))), ("Cache-Control", "no-store")))


def render_files(q):
    """GET `/code/files` — 랜딩 파일 찾기 조각(결정 27). `repo`·`q`(공백 뺀 2자 밑이면 빈 조각). 그 저장소 기준
    브랜치 sha 의 파일 목록에서 `remotebranch.FILE_FIND_ROWS` 줄과 「트리에서 N개 모두 보기」(→ 트리 `?q=`)를 내고,
    머리 `X-Total` 이 걸린 수다.
    줄은 기준 브랜치의 지금 파일 화면이다."""
    key = _first(q, "repo")
    spec = config.merge_repo(key)
    if spec is None:
        return Resp(404, "모르는 저장소", ctype="text/plain; charset=utf-8")
    text = _first(q, "q")[:codecache.Q_MAX]
    terms = text.lower().split()
    if len("".join(terms)) < remotebranch.FILE_FIND_MIN:
        return _files_resp("", 0)
    base = spec["base"]
    try:
        sha = gitlog.resolve(spec["path"], base)
        snap = codecache.glance(key, sha)          # 경로만 견준다 — 저장소를 풀지 않는다(이슈 #20668)
    except (NotFound, gitlog.GitError, ValueError) as e:
        return _files_resp(f'<p class="meta" role="status">파일 목록을 못 읽었다 — {ui.esc(str(e)[:200])}</p>', 0)
    hits = _file_hits(snap.files, terms, _recent_paths(key))
    if not hits:
        return _files_resp("", 0)
    lead = _lead(spec["label"])
    rows = []
    for p, was_recent in hits[:remotebranch.FILE_FIND_ROWS]:
        d, _s, n = p.rpartition("/")
        tag = " " + ui.pill("idle", "최근 연 파일") if was_recent else ""
        rows.append(f'<a class="row lfile" href="{ui.addr(ui.esc(url(key, base, "blob", p)))}" data-repo="{ui.esc(key)}" '
                    f'data-lfile data-path="{ui.esc(p)}">{ui.icon("description")}<div class="row-main">'
                    f'<div class="row-name">{_mark_terms(n, terms)}{tag}</div>'
                    f'<div class="row-detail">{lead}{_mark_terms(d + "/" if d else "", terms)}</div></div></a>')
    if len(hits) > remotebranch.FILE_FIND_ROWS:
        tree = url(key, base, "tree", q=text)
        rows.append(f'<a class="row" href="{ui.addr(ui.esc(tree))}" data-repo="{ui.esc(key)}" data-lfile data-tree>'
                    f'<div class="row-main"><div class="row-name">트리에서 {len(hits):,}개 모두 보기</div></div></a>')
    head = (f'<div class="sect"><span class="t">파일 — {ui.esc(base)} 에서</span><span class="grow"></span>'
            f'<span class="right">{len(hits):,}개</span></div>')
    return _files_resp(head + "".join(rows), len(hits))


def _open_repo_root(spec):
    """이 저장소가 `/live` 허용목록(`config.CODE_OPEN_REPOS`)에 들 때만 그 realpath,
    아니면 빈 문자열. 밖이면 `livediff.worktrees()` 가 어차피 이 저장소를 안 담으니
    `git worktree list` 를 부를 이유가 없다(git 0회 — 테스트 격리이기도 하다)."""
    root = os.path.realpath(spec["path"])
    allowed = {os.path.realpath(r) for r in config.CODE_OPEN_REPOS}
    return root if root in allowed else ""


def _live_wt(spec, held_path):
    """워크트리 절대경로 → `livediff.WT`(= `/live/<slug>` 로 닿는 실체). 없으면 None.
    슬러그는 `livediff.worktrees()` 의 것이라야 한다 — 저장소 간 겹친 이름은 거기서
    통째로 빠지므로 여기서 basename 으로 지어 내면 404 링크가 된다."""
    import livediff                 # 순환 회피 — livediff 가 이 모듈을 최상단에서 import 한다
    if not _open_repo_root(spec):
        return None
    want = os.path.realpath(held_path)
    for wt in livediff.worktrees().values():
        if os.path.realpath(wt.path) == want:
            return wt
    return None


# ── 다른 PC 의 워크트리(이슈 #20676 판 5) ───────────────────────────────────
#
# 이 PC 의 워크트리와 같은 화면으로 연다. 커밋된 내용은 관제소의 저장소에서, 그 위의 바뀐 것은 그 PC 에서 온다. 둘의 커밋이 다르면 없는
# 줄을 칠하므로 화면을 그리기 전에 맞춘다(`_meet`). 브랜치 이름은 두 가지다. 관제소의 `refs/heads/<이름>` 이 그 PC 의 것이면 이름
# 그대로이고, 관제소에 같은 이름의 다른 브랜치가 있거나 여러 PC 에 펴져 있으면 `refs/pc/<PC>/heads/<이름>` 이다(`far_name`).

_WORK_ACTIONS = ("blob", "raw", "tree", "wtdiff", "trace")      # 작업 트리를 겹쳐 그리는 동작
_FAR = threading.local()        # 이 요청이 읽은 (WT, (이 판 전체, 지금 편집 중) 또는 예외)
_FAR_REF = re.compile(r"refs/pc/([^/]+)/heads/(.+)")
_FAR_TIPS_SEC = 10
_FAR_TIPS = {}                  # 저장소 → (만료 monotonic, {ref: sha})
_CARRY = {}                     # (저장소 키, ref) → (만료 monotonic, 남은 초). `_brought` 의 302 를 따라온 요청이 앞 요청의 몫을 이어 쓴다
_CARRY_SEC = 10


class _Committed(Exception):
    """작업 트리를 못 읽은 것이 아니라 이 이름으로는 커밋본이 맞다."""


class _Because(str):
    """`wt_err` 가운데 실패가 아닌 까닭 — 앞에 「조회 실패」를 안 붙인다."""

    def __new__(cls, e):
        return super().__new__(cls, str(e))


def _err_text(why):
    return ("커밋본 — " if isinstance(why, _Because) or why.startswith(wtread.SLOW) else "작업 트리 조회 실패 — 커밋본: ") + ui.esc(why)


def _mode_name(wtv):
    pc, ch = wtv.wt.pc, wtv.all
    if not pc:
        return "작업 트리"
    if not ch.away:
        return f"{pcmark.label(pc)} 작업 트리"
    import livediff                 # 순환 회피
    return ui.esc(livediff.snap_text(wtv.wt, ch))


def _snap_clock(iso):
    import livediff                 # 순환 회피
    return livediff._clock(iso)


def _far_trees(spec):
    return [w for w in wtread.far_trees().trees.values() if w.repo == spec["path"]]


def _holders(spec, ref):
    """이 ref 를 잡은 워크트리 `(이 PC 의 경로들, 다른 PC 의 WT 들)`. 기준 브랜치를 편 다른 PC 의 본체는 안 센다 — PC 마다 하나씩 있다."""
    far, one = _far_trees(spec), _FAR_REF.fullmatch(ref)
    if one:
        return [], [w for w in far if (w.pc, w.branch) == one.groups()]
    return _branch_map(spec["path"]).get(ref) or [], [w for w in far if w.branch == ref and not (w.main and ref == spec["base"])]


def _far_tips(repo_path, fresh=False):
    """{ref: sha} — `refs/heads` 와 다른 PC 에서 받은 것. 못 읽으면 빈 사전이고 기억하지 않는다."""
    now, hit = time.monotonic(), _FAR_TIPS.get(repo_path)
    if hit and hit[0] > now and not fresh:
        return hit[1]
    try:
        out = gitlog._git(repo_path, "for-each-ref", "--format=%(objectname) %(refname)", "refs/heads", "refs/pc")
    except gitlog.GitError:
        return {}
    got = {name: sha for sha, _sp, name in (ln.partition(" ") for ln in out.splitlines())}
    _FAR_TIPS[repo_path] = (now + _FAR_TIPS_SEC, got)
    return got


def _same_name(tips, wt):
    """관제소의 `refs/heads/<브랜치>` 가 그 PC 의 그 브랜치인가."""
    own = tips.get(f"refs/heads/{wt.branch}")
    return bool(own) and own in (tips.get(f"refs/pc/{wt.pc}/heads/{wt.branch}"), tips.get(f"refs/pc/{wt.pc}/shown/{wt.branch}"))


def far_name(wt):
    """다른 PC 의 워크트리를 여는 `/code` 주소의 ref. 브랜치가 없으면(detached) 빈 글. 창구에 안 묻는다."""
    if not wt.branch:
        return ""
    paths, far = _holders({"path": wt.repo, "base": wt.trunk}, wt.branch)
    alone = not paths and len(far) == 1
    return wt.branch if alone and _same_name(_far_tips(wt.repo), wt) else f"refs/pc/{wt.pc}/heads/{wt.branch}"


def _far_wt(spec, ref):
    """이 ref 가 다른 PC 의 워크트리 하나를 가리키면 그것. 이 PC 의 것이면 None 이고 `git worktree list` 를 새로 안 띄운다."""
    if not _far_trees(spec) or not _open_repo_root(spec) or codecache.SHA40.match(ref):
        return None
    paths, far = _holders(spec, ref)
    return far[0] if not paths and len(far) == 1 else None


def _has_commit(spec, sha):
    return bool(sha) and gitlog._run(spec["path"], "cat-file", "-e", f"{sha}^{{commit}}")[0] == 0


def _pull(spec, wt):
    """그 PC 의 브랜치를 화면의 몫 안에서 받는다 → 못 받은 까닭(받았으면 빈 글). 몫을 넘는 큰 받기는 뒤의 모음이 끝낸다."""
    try:
        import gather
        with wtread.spent(wtread.SCREEN_SEC) as sec:
            got = gather.pull(spec["key"], wt.pc, wt.branch or None, sec=sec)
    except Exception as e:  # noqa: BLE001 — 받기에 져도 화면은 커밋본으로 선다
        return str(e) or e.__class__.__name__
    finally:
        _FAR_TIPS.pop(spec["path"], None)
    return str((got or {}).get("why") or "")


def _meet(spec, ref, sha, q, card=False):
    """다른 PC 의 워크트리면 그 PC 의 바뀐 것을 읽고, 화면이 읽을 커밋을 그 PC 의 HEAD 로 맞춰 준다. 관제소에 없는 커밋이면 먼저 받는다.
    읽은 것이나 진 까닭은 `_FAR` 에 두어 뒤의 그리기가 다시 안 묻는다."""
    wt = None if _first(q, "wt") == "0" else _far_wt(spec, ref)
    if wt is None or (wt.main and not card):        # 본체는 미커밋 카드에만 선다(`_wt_of` 의 `skip_main`)
        return sha
    try:
        got = wtread.pair(wt)
    except Exception as e:  # noqa: BLE001 — `_wt_pair`·미커밋 카드가 까닭을 적는다
        _FAR.v = (wt, e)
        return sha
    _FAR.v, head = (wt, got), got[1].head
    if head == sha:
        return sha
    why = "" if _has_commit(spec, head) else _pull(spec, wt) or "받았는데도 그 커밋이 없다"
    if why and not _has_commit(spec, head):
        _FAR.v = (wt, gitlog.GitError(f"{wt.pc} 의 커밋 {head[:10]} 을 아직 못 받았다: {why}"))
        return sha
    if not _FAR_REF.fullmatch(ref) and not _same_name(_far_tips(spec["path"], fresh=True), wt):
        _FAR.v = (wt, _Committed(f"관제소의 {ref} 는 {wt.pc} 의 같은 이름 브랜치와 다른 것이다. "
                                 f"{wt.pc} 의 것은 refs/pc/{wt.pc}/heads/{wt.branch} 로 연다"))
        return sha
    return head


def _far_pair(wt):
    """`wtread.pair` — 이 요청이 이미 읽었으면 그것이다."""
    had = getattr(_FAR, "v", None)
    got = had[1] if had and had[0] == wt else wtread.pair(wt)
    if isinstance(got, Exception):
        raise got
    return got


def _carried(repo_key, ref):
    """이 요청이 다른 PC 를 기다릴 수 있는 초. `_brought` 의 302 를 따라온 요청이면 앞 요청이 남긴 것이다."""
    until, left = _CARRY.pop((repo_key, ref), (0, 0))
    return left if time.monotonic() < until else wtread.SCREEN_SEC


def _brought(repo_key, ref, action, sub, q):
    """관제소에 없는 ref 가 다른 PC 에 펴져 있으면 받아서 그 이름으로 다시 연다. 아니면 None."""
    spec = config.merge_repo(repo_key)
    try:
        wt = spec and _far_wt(dict(spec, key=repo_key), _single_ref(ref))
    except NotFound:
        return None
    if not wt:
        return None
    why = _pull(dict(spec, key=repo_key), wt)
    left = wtread.page_left()
    tips = _far_tips(spec["path"], fresh=True)
    for name in (f"refs/heads/{ref}", f"refs/pc/{wt.pc}/heads/{wt.branch}"):
        if name in tips:
            to = name.removeprefix("refs/heads/")
            _CARRY[repo_key, to] = (time.monotonic() + _CARRY_SEC, left)
            return Resp(302, "", headers=(("Location", url(repo_key, to, action, norm_path(sub), **q)),))
    raise _NotYet(f"{ref} 는 {wt.pc} 에 있는데 아직 못 받았다" + (f" · {why}" if why else ""))


def _pc_shown(ref):
    """이 화면이 보이는 판이 다른 PC 의 것이면 그 PC, 아니면 빈 글 — 글 속 절대 경로가 가리키는 PC 다."""
    had, one = getattr(_FAR, "v", None), _FAR_REF.fullmatch(ref)
    return one[1] if one else had[0].pc if had and not isinstance(had[1], _Committed) else ""


def _spread(spec, ref):
    """이 브랜치가 여러 PC 에 펴져 있어 커밋본으로 물러났으면 그 까닭, 아니면 빈 글."""
    if not _far_trees(spec) or not _open_repo_root(spec) or codecache.SHA40.match(ref):
        return ""
    paths, far = _holders(spec, ref)
    if not far or len(paths) + len(far) < 2:
        return ""
    where = [*(["관제소 PC"] if paths else []), *sorted({w.pc for w in far})]
    return _Because(f"이 브랜치가 {', '.join(where)} 에 함께 펴져 있다")


def _spread_card(spec, ref):
    why = _spread(spec, ref)
    if not why:
        return ""
    links = "".join(f'<div class="row"><a class="row-main" href="{ui.addr(ui.esc(url(spec["key"], far_name(w), "changes")))}">'
                    f'<div class="row-name">{ui.esc(w.slug)}</div></a></div>' for w in _holders(spec, ref)[1])
    return (f'<div class="card"><div class="card-head"><span class="card-title">미커밋</span></div>'
            f'<p class="meta">{ui.esc(why)}. PC 마다 따로 연다.</p><div class="rows">{links}</div></div>')


def _unknown_pcs(spec, ref):
    """이 ref 를 펴 두었을 수 있는데 워크트리 목록을 모르는 PC → 까닭. 그 PC 에서 받은 같은 이름의 브랜치가 있을 때만이다 — 기준 브랜치는 PC 마다
    있어 세지 않는다. 모르는 PC 가 없으면 아무것도 안 묻는다."""
    lost, one = wtread.far_trees().lost, _FAR_REF.fullmatch(ref)
    if not lost or not _open_repo_root(spec) or codecache.SHA40.match(ref) or ref == spec["base"]:
        return {}
    pcs = [one[1]] if one else sorted(m[1] for name in _far_tips(spec["path"]) if (m := _FAR_REF.fullmatch(name)) and m[2] == ref)
    return {pc: why for pc in pcs if (why := lost.get(pc) or lost.get(""))}


def _unknown_text(spec, ref):
    return _Because(" · ".join(f"{pc} 의 커밋 안 한 것은 모른다({why})" for pc, why in got.items())) if (got := _unknown_pcs(spec, ref)) else ""


def _unknown_card(spec, ref):
    return "".join('<div class="card"><div class="card-head"><span class="card-title">미커밋 — ' + ui.esc(pc) + "</span></div>"
                   + ui.alert("미커밋 — 모름", why, "바뀐 것이 없는 것이 아니다.") + "</div>" for pc, why in _unknown_pcs(spec, ref).items())


def _far_file_fp(ch, path):
    """다른 PC 의 파일 지문 — `ch` 는 HEAD 대비 바뀐 것. 끊겨서 떠 둔 것으로 물러나거나 다시 이어진 것도 바뀐 것이다."""
    c = ch.by_path.get(path)
    return hashlib.sha1(f"{ch.head}:{c.sig if c else 'clean'}:{ch.snap}".encode()).hexdigest()[:16]


def _far_fp(spec, wt, path, tree):
    """자동 갱신의 지문 — 물음 하나에 창구 한 번. 안 닿고 떠 둔 것도 없으면 `{"away": PC}` 라 화면이 있던 것을 둔 채 물러선다."""
    import livediff
    headers = (("Cache-Control", "no-store"),)
    try:
        ch = livediff.changes(wt, livediff.VIEW_ALL if tree else livediff.VIEW_WT)
    except livediff.NoWorktree:
        return Resp(404, '{"error": "작업 트리 보기가 아니다"}', ctype="application/json")
    except livediff.Unknown:
        return Resp(200, json.dumps({"away": wt.pc}), ctype="application/json", headers=headers)
    # 아직 안 받은 커밋이면 파일이 있는지 여기서 모른다 — 404 로 답하면 화면이 「지워졌다」로 읽는다
    if path not in ch.by_path and _has_commit(spec, ch.head) and gitlog._run(spec["path"], "cat-file", "-e", f"{ch.head}:{path}")[0]:
        return Resp(404, '{"error": "작업 트리 보기가 아니다"}', ctype="application/json")
    fp = livediff._fp_of(wt, ch, livediff.VIEW_ALL).get("fp", "") if tree else _far_file_fp(ch, path)
    return Resp(200, json.dumps({"fp": fp}), ctype="application/json", headers=headers)


# ── 작업 트리 보기(이슈 #746 판 2) ─────────────────────────────────────────
# 워크트리가 하나 붙은 **기능** 브랜치 ref 는 지금 디스크를 보여 준다(미커밋 포함). 판정은
# `_uncommitted_card` 와 같되(브랜치 · 워크트리 정확히 하나 · `/live` 허용목록) 본 체크아웃은
# 뺀다(계획서 결정 이력 — 가장 자주 여는 ref 가 요청마다 git status 두 번을 지고, bg 세션은
# 본 체크아웃을 안 고친다). 디스크에서 읽는 경로는 변경 집합(`livediff.changes`) 안의 것뿐이다
# — `livediff.check_path` 가 지키는 관문을 그대로 물려받는다. 변경 집합 밖의 파일은 스냅샷을
# 읽는다(HEAD 와 같은 바이트). 그래서 `.gitignore` 된 파일은 이 경로로 절대 안 읽힌다.

def _solo_wt(spec, ref, *, skip_main=False):
    """이 ref 를 잡은 워크트리가 **정확히 하나**이고 `/live` 허용목록 안이면 그
    `livediff.WT`, 아니면 None. `_wt_of` 와 `_uncommitted_card` 가 함께 쓰는
    판정 한 벌이다(P17c 리팩토링 — 종전엔 두 곳에 같은 세 줄이 따로 있었다).

    `skip_main`(M6 재리뷰) — 참이면 본 체크아웃(`paths[0] == spec["path"]`)일 때
    **`_live_wt` 를 부르기 전에** None 을 낸다. `_live_wt` → `livediff.worktrees()`
    는 캐시가 없는 진짜 `git worktree list` 서브프로세스라, 본 체크아웃 제외를
    `_live_wt` 호출 *뒤*(`wt.path` 비교)로 미루면 가장 자주 여는 ref(본 체크아웃의
    develop·main)가 렌더마다 그 비용을 문다 — `_branch_map` 로 이미 `paths[0]`
    을 아는 시점에 비교하면 그 서브프로세스 자체가 안 뜬다. `_wt_of` 가 참으로
    부른다. `_uncommitted_card` 는 기본값(거짓)을 쓴다 — 본 체크아웃에도
    서는 것이 종전 동작이고, 이 리팩토링으로 바뀌면 안 된다.

    **`/live` 허용목록 확인이 `_branch_map` 보다 먼저다.** 허용목록 밖이면
    `_live_wt` 가 결국 None 을 낼 값인데, 그 전에 `_branch_map`(`git worktree
    list`, 캐시 없으면 진짜 서브프로세스)을 부르면 허용목록 밖 저장소에도
    불필요한 git 호출이 나간다. 이 함수는 이제 `_dispatch_file` 의 「스냅샷에
    없는 경로」 갈래(이슈 #746)에서 **모든 missing-path 요청마다** 도므로(종전엔
    `/changes` 화면 1회뿐이었다), `_open_repo_root` 의 git-0회 계약(그 함수
    자신의 주석)이 여기서도 지켜져야 한다 — 안 그러면 `test_bad_or_missing_
    path_is_404_after_snapshot`(경로 검사 뒤 git 호출 0회 전제)가 깨진다(실측)."""
    if not _open_repo_root(spec) or codecache.SHA40.match(ref):
        return None
    paths, far = _holders(spec, ref)
    if len(paths) + len(far) != 1:
        return None
    if far:
        return None if skip_main and far[0].main else far[0]
    if skip_main and os.path.realpath(paths[0]) == os.path.realpath(spec["path"]):
        return None
    return _live_wt(spec, paths[0])


@dataclasses.dataclass
class WtView:
    wt: object               # livediff.WT
    all: object               # livediff.Changes — 이 판 전체(갈림점 대비 · 미추적 포함)
    head: object              # livediff.Changes — HEAD 대비(미커밋만)
    changed: dict             # 레일 표식 {경로: 코드}
    new_files: tuple          # 스냅샷에 없는 경로 — 레일에 끼우고 blob·raw 관문이 연다
    moved: dict = dataclasses.field(default_factory=dict)   # 옛 경로 → 새 경로(미커밋 이름변경, 이슈 #746 I2)

    @property
    def unc(self):
        return self.head.by_path


def _wt_of(spec, ref, q):
    """작업 트리 모드의 `livediff.WT`, 아니면 None. `?wt=0` 은 사람이 「커밋본 보기」를 고른
    것이다. 판정은 `_solo_wt`(P17c) 다 — 본 체크아웃 제외는 `skip_main=True` 로
    `_live_wt` 호출 전에 걸러(M6 재리뷰), 본 체크아웃 렌더마다 `git worktree
    list` 를 새로 뜨지 않는다."""
    if _first(q, "wt") == "0":
        return None
    return _solo_wt(spec, ref, skip_main=True)


def _wt_view(wt, snap):
    """한 요청의 작업 트리 재료. `livediff.changes` 를 두 번 부른다(각 0.1~0.5초 — livediff
    머리말 실측) — 그래서 요청마다 한 번만 만들어 넘긴다(`_wt_pair` 가 그 한 곳이다).

    **미커밋 이름변경(이슈 #746 I2)**: porcelain 은 새 경로로만 키가 선다(`R
    새경로` 행, `c.orig` 가 옛 경로) — 옛 경로는 `by_path` 의 키가 아니다. 그대로
    두면 옛 경로는 스냅샷(커밋 시점 이름)엔 그대로 있어 **아무 표식도 없는 "깨끗한
    파일"** 로 보이는데, 디스크엔 이제 없다(재리뷰 Important 2). `ch_head`(HEAD 대비
    = 지금 미커밋된 것만)의 이름변경 행에서 옛 경로를 모아 `moved` 로 낸다 — `ch_all`
    이 아니라 `ch_head` 인 이유: 이름변경 자체가 **미커밋**이어야 옛 경로가 스냅샷에
    남아 있으면서 디스크엔 없는 이 모순이 생긴다(브랜치에서 이미 커밋된 이름변경은
    스냅샷도 새 이름이라 옛 경로가 애초에 안 보인다). `changed` 에도 "이름변경"(R)
    표식으로 얹어 레일이 그 옛 행을 깨끗한 채로 두지 않는다."""
    import livediff                 # 순환 회피 — livediff 가 이 모듈을 최상단에서 import 한다
    if wt.pc:
        ch_all, ch_head = _far_pair(wt)
    else:
        ch_all = livediff.changes(wt, livediff.VIEW_ALL)
        ch_head = livediff.changes(wt, livediff.VIEW_WT)
    files = getattr(snap, "fileset", None)
    new = () if files is None else tuple(sorted(
        p for p, c in ch_all.by_path.items() if c.code != "D" and p not in files))
    moved = {c.orig: p for p, c in ch_head.by_path.items() if c.orig and c.orig not in ch_head.by_path}
    changed = {p: c.code for p, c in ch_all.by_path.items()}
    for p, c in ch_head.by_path.items():
        # P55(이슈 #746, 독립 점검 실측) — 이 브랜치의 커밋으로 더해졌다가 지금
        # 작업 트리에서 미커밋으로 지운 경로는 갈림점(merge-base) 대비 순증감이
        # 0이라 `ch_all` 에 아예 안 잡힌다(있다가 없어진 게 아니라 애초에 없던
        # 것과 같은 diff). 그런데 목록은 HEAD 스냅샷에서 나와 그 경로가 여전히
        # 있다 — 표식 없이 "깨끗한 파일" 처럼 보인다. `ch_head`(HEAD 대비)는
        # 이 지움을 그대로 D 로 내므로 여기서 얹는다. `p not in changed` 로
        # `ch_all` 의 기존 판정(그 경로가 다른 이유로 이미 잡혀 있는 경우)은
        # 덮지 않는다 — 아래 `moved` 루프가 이 뒤에 와 이름변경 경로는 그
        # 루프가 최종 승자다.
        if c.code == "D" and p not in changed:
            changed[p] = "D"
    for old in moved:
        # **덮어쓴다** — `setdefault` 가 아니다. `ch_all`(`git diff --name-status`)
        # 은 이 경로를 독립된 `D`(삭제)로 이미 채워 뒀을 수 있다 — `diff.renames`
        # 는 기본으로 켜져 있다(재리뷰로 정정: "이름변경 인식을 안 켠다" 는 옛
        # 문구가 틀렸다, 실측 `git diff --find-renames --name-status HEAD` 도
        # 같은 결과). 실제로 놓치는 자리는 **갈림점(merge-base)처럼 두 커밋 이상
        # 떨어진 기준과 비교할 때**다 — 그사이 커밋(`src/a.py` 의 내용이 한 번
        # 더 바뀐 것 등)까지 겹치면 옛/새 파일의 유사도가 낮아져 짝짓기를 놓친다
        # (실측: 같은 diff 를 HEAD 기준으로 돌리면 `R100` 이 잡히는데 merge-base
        # 기준으로 돌리면 안 잡혔다). 옛 경로는 지워진 게 아니라 **옮겨졌다** —
        # 레일이 "삭제" 로 잘못 말하면 안 된다.
        changed[old] = "R"
    return WtView(wt, ch_all, ch_head, changed, new, moved)


def _wt_pair(spec, ref, snap, q):
    """(`wt`, `wtv`, `wt_err`) 세 값 — 작업 트리 모드가 아니면 `wtv` 는 None 이고
    `wt_err` 는 빈 문자열. 호출부 네 곳(`render_blob`·`_dispatch_file`·`render_raw`·
    `render_tree`)이 `_wt_of`+`_wt_view` 두 줄을 따로 붙이지 않게 한 곳에 모은다(P17a).

    `_wt_view` 가 실패하면(git 오류 등) 스냅샷 모드로 물러난다(P19, 재리뷰로 개정) —
    `_uncommitted_card` 의 같은 판단(`livediff.changes` 실패를 잡아 그 카드만 접고
    나머지는 살리는 자리)과 같은 이유로, 「조회 실패」 페이지로 통째로 끌지 않는다:
    오늘의 동작(커밋 스냅샷)이 작업 트리 조회 실패보다 낫다. **단 물러남은 눈에
    보여야 한다** — 사유를 `wt_err` 로 함께 낸다(개정 전엔 `wtv=None` 하나로
    합쳐 스냅샷 모드와 "조회 실패해서 스냅샷으로 물러남"을 구분 못 했다 — 사용자가
    작업 중인 파일을 보고 있다고 믿었는데 실은 옛 스냅샷이면 그 착각이 더 위험하다).
    호출부(`blob_head`)가 이 사유를 메타 줄로 낸다."""
    import livediff                 # 순환 회피
    wt = _wt_of(spec, ref, q)
    if wt is None:
        return None, None, "" if _first(q, "wt") == "0" else _spread(spec, ref) or _unknown_text(spec, ref)
    try:
        return wt, _wt_view(wt, snap), ""
    except (_Committed, livediff.Unknown) as e:
        return wt, None, _Because(e)
    except Exception as e:  # noqa: BLE001 — 작업 트리 조회 실패는 스냅샷 모드로 물러난다(P19)
        return wt, None, str(e) or e.__class__.__name__


def _load_work(wtv, path, limit=None):
    """(kind, size, data, 사유, 잘림) — 미커밋 파일을 디스크에서 읽는다. 사유가 있으면
    못 읽은 것이다(지웠다 · 심링크가 워크트리 밖을 가리킨다 · 권한). `잘림` 은
    `_read_work` 가 읽은 그 순간의 판정(`cut`)을 그대로 넘긴다(M5 재리뷰) —
    `render_raw` 의 413 은 이 값으로 정한다. 별도 `os.path.getsize` 로 다시 재면
    읽기와 재기 사이에 파일이 줄어들 때 잘린 옛 바이트를 200 으로 내보낼 수 있다
    (TOCTOU).

    `limit` 기본값은 `CODE_VIEW_MAX_BYTES`(코드 화면 예산, 2MB) — `render_blob`
    이 이 기본값으로 부른다. `render_raw` 는 `livediff.RAW_MAX_BYTES`(16MB, `/live`
    의 raw 상한과 같은 값)를 넘겨 부른다(P8 재재리뷰 — raw 는 blob 화면 예산이
    아니라 raw 자신의 예산으로 잘림을 정해야 한다).

    `size` 는 디스크 실 크기다 — 단 **심링크는 재지 않는다**(P25). `work_file`
    은 심링크를 그 글자(`os.readlink`)로 낸다(따라가지 않는다, `_read_work` 의
    같은 정책) — `os.path.getsize` 는 심링크를 따라가므로 그대로 두면 가리키는
    대상의 실 크기가 새 나간다(대상이 `.gitignore` 됐을 수도 있다)."""
    import livediff
    limit = CODE_VIEW_MAX_BYTES if limit is None else limit
    c = wtv.head.by_path[path]
    if wtv.wt.pc and c.code != "D" and limit == CODE_VIEW_MAX_BYTES:
        try:
            wtread.fetch(wtv.wt, [c], work=limit)       # 차이와 내용을 한 번에 — 뒤의 줄 칠(`_wt_lines`)이 같은 차이를 쓴다
        except gitlog.GitError as e:
            return None, None, b"", str(e), False
    data, why, cut = livediff._read_work(wtv.wt, c, limit)
    if why:
        return None, None, b"", why, False
    if wtv.wt.pc:
        size = c.sig.partition(":")[2]
        return viewer_kind(path, data[:8192]), int(size) if cut and size.isdigit() else len(data), data, "", cut
    full = livediff.work_file(wtv.wt, path)
    try:
        size = len(data) if (full is None or os.path.islink(full)) else os.path.getsize(full)
    except OSError:
        size = len(data)
    return viewer_kind(path, data[:8192]), size, data, "", cut


def _wt_file_fp(wt, path):
    """파일 지문 — HEAD sha + 디스크 stat(mtime_ns·크기·inode). git status 없이 싸다(2초 폴링용).

    **`lstat` 다, `stat` 이 아니다**(P25) — 심링크를 따라가면 가리키는 대상이
    바뀔 때마다(대상이 워크트리 밖이거나 `.gitignore` 됐어도) 지문이 흔들려
    "방금 갱신" 이 대상 파일의 변경까지 광고한다. `livediff._stat_sig` 와 같은
    정책(그쪽은 이미 `lstat`)."""
    import livediff
    head = gitlog._git(wt.path, "rev-parse", "HEAD").strip()
    full = livediff.work_file(wt, path)
    try:
        st = os.lstat(full) if full else None
    except OSError:
        st = None
    raw = f"{head}:{st.st_mtime_ns}:{st.st_size}:{st.st_ino}" if st else f"{head}:gone"
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def _wt_status_has(wt, path):
    """이 경로가 git 추적 파일이거나 status 에 서는가(미추적 새 파일) — 지문의 경로 관문.
    `.gitignore` 된 파일은 둘 다 아니다(status 가 안 낸다)."""
    lit = f":(literal){path}"
    return bool(gitlog._git(wt.path, "ls-files", "-z", "--", lit).strip("\0")
                or gitlog._git(wt.path, "status", "--porcelain=v1", "-z", "-uall", "--", lit).strip("\0"))


def _wt_fp(spec, ref, sub, q):
    """GET blob/<경로>?wtfp=f|t — 자동 갱신(wt.js, 이슈 #746 Task 7)의 지문. **스냅샷을
    기다리지 않는다** — Claude 가 커밋하면 브랜치 끝 sha 가 바뀌어 새 스냅샷이 1~3초
    「준비 중」인데, 그동안에도 지문은 서야 한다(`handle()` 이 `_dispatch_file` 의
    스냅샷 대기 갈래보다 앞에서 이 갈래로 보낸다).

    `wtfp=t`(트리 지문, 10초 폴링)도 **그 파일**(`p`) 관문을 먼저 지난다 — 다른 화면을
    열어 둔 채 남의(gitignore 된) 경로를 걸어 트리 지문을 캐는 것을 막는다. 값 자체는
    트리 전체(`livediff.fingerprint(wt, VIEW_ALL)`)라 `p` 가 이 판의 변경 집합에
    있든 없든 같다 — 관문만 그 경로 몫이다."""
    import livediff
    p = norm_path(sub)
    wt = _wt_of(spec, ref, q)
    if wt is not None and wt.pc and p:
        return _far_fp(spec, wt, p, _first(q, "wtfp") == "t")
    if wt is None and p and _first(q, "wt") != "0" and (pcs := _unknown_pcs(spec, ref)):
        return Resp(200, json.dumps({"away": ", ".join(pcs)}), ctype="application/json", headers=(("Cache-Control", "no-store"),))
    if wt is None or not p or not _wt_status_has(wt, p):
        return Resp(404, '{"error": "작업 트리 보기가 아니다"}', ctype="application/json")
    fp = (livediff.fingerprint(wt, livediff.VIEW_ALL).get("fp", "") if _first(q, "wtfp") == "t"
          else _wt_file_fp(wt, p))
    return Resp(200, json.dumps({"fp": fp}), ctype="application/json",
                headers=(("Cache-Control", "no-store"),))


def _wt_gone(spec, ref, sha, snap, path, q, wtv, why, moved_to=None):
    """작업 트리에서 못 읽은 미커밋 파일(지움 · 밖을 가리키는 심링크 · 미커밋 이름변경으로
    옮겨진 옛 경로) — 빈 코드 대신 사실을 말한다.

    머리는 chip 없이 낸다(`chip=False`, P14) — 이 화면엔 코드 카드가 없어 WT_JS(Task 7)
    가 달릴 자리가 없으므로 「방금 갱신」 자동 갱신 광고를 달면 거짓말이 된다(모드
    표시·커밋본 링크 자체는 `blob_head` 가 그대로 낸다 — chip 은 그 광고 한 조각만
    끈다). `is_new` 는 스냅샷에도 없는 경로(신규·미추적인데 못 읽은 경우 — 가령 밖을
    가리키는 심링크)면 참이라 기록·blame·문자열 기록·diff·**커밋본 보기**(스냅샷에 없으니
    그 링크도 404 다, I4)를 함께 뺀다(P19).

    `moved_to`(이슈 #746 I2) — 미커밋 이름변경의 옛 경로면 그 새 경로. 옛 경로는
    스냅샷엔 그대로 있어(커밋 시점 이름) 「지웠다」·「못 읽었다」 어느 쪽도 아니다 —
    「옮겼다」 로 따로 말하고 새 경로 링크를 첫머리에 얹는다."""
    key = spec["key"]
    is_new = path not in snap.fileset
    c = wtv.unc.get(path)
    if moved_to is not None:
        title, why = "작업 트리에서 옮겼다", f"지금은 {moved_to} 다."
    elif c is not None and c.code == "D":
        title = "작업 트리에서 지웠다"
    else:
        title = "작업 트리를 읽는 데 오래 걸린다" if why.startswith(wtread.SLOW) else "작업 트리에서 못 읽었다"
    links = []
    if moved_to is not None:
        links.append(f'<a href="{ui.addr(ui.esc(url(key, ref, "blob", moved_to)))}">옮긴 파일 보기</a>')
    if not is_new:
        links.append(f'<a href="{ui.addr(ui.esc(url(key, ref, "blob", path, wt="0")))}">커밋본 보기</a>')
    if path in wtv.all.by_path:
        # 이슈 #746 판 2(Task 5) — 못 읽은 이유가 삭제든 못 읽는 심링크든, 그 경로가
        # 이 판의 변경 집합 안이면 그 diff(지움 자체도 diff 다)로 갈 길을 남긴다.
        links.append(f'<a href="{ui.addr(ui.esc(url(key, ref, "wtdiff", path)))}">이 판의 변경</a>')
    meta = f'<p class="meta">{" · ".join(links)}</p>' if links else ""
    body = (_rail(spec, ref, sha, snap, path, q, wtv=wtv) + _tabstrip(spec, ref, path, action="blob")
            + blob_head(spec, ref, sha, path, None, 0, q, wtv=wtv, chip=False, is_new=is_new)
            + f'<div class="card">{ui.alert(title, why)}{meta}</div>')
    return Resp(200, ui.page(path.rsplit("/", 1)[-1], body, active="/code",
                             subtitle=f'{spec["label"]} · {ref}', acts=file_acts(body)))


def _diff_marks(text):
    """unified diff 한 벌 → (종류 {새 줄: 'wadd'|'wmod'}, 지운 자리 {새 줄}, 덩이 머리 [새 줄]).

    IntelliJ 변경 띠 규칙이다. 지운 줄 바로 뒤의 추가 줄은 「수정」, 지운 줄 없이 온 추가 줄은
    「추가」, 추가 없이 지우기만 한 자리는 그다음 새 줄에 「지움」 표식을 단다. 덩이 머리는 바뀐
    줄이 이어진 한 덩이의 첫 새 줄이다 — 띠의 펼치기 손잡이가 거기 하나만 선다.

    새 줄 시작 번호는 `_HUNK_RE`(줄 blame 조각이 이미 쓰는 것)의 둘째 무리다 — 같은 뜻의
    정규식을 두 벌 안 둔다(P17b)."""
    kinds, dels, heads = {}, set(), []
    new, had_del, had_add, in_hunk = 0, False, False, False
    for ln in text.splitlines():
        m = _HUNK_RE.match(ln)
        if m or (in_hunk and not ln.startswith(("-", "+", "\\"))):
            if had_del and not had_add:
                dels.add(new)
            had_del = had_add = False
            if m:
                new, in_hunk = int(m.group(2)), True
            else:
                new += 1                      # 문맥 줄
            continue
        if not in_hunk or ln.startswith("\\"):
            continue
        if not (had_del or had_add):
            heads.append(new)
        if ln.startswith("-"):
            had_del = True
        else:
            kinds[new] = "wmod" if had_del else "wadd"
            had_add = True
            new += 1
    if had_del and not had_add:
        dels.add(new)
    return kinds, dels, heads


def _wt_marks(base_text, head_text):
    """→ ({줄: 클래스}, 펼치기 손잡이 줄). 모양은 이 판 전체(갈림점 대비)가, 진함(`wunc`)은 HEAD
    대비 미커밋이 정한다(사용자 결정 2026-09-23 「이 판 전체 대비」). 미커밋이 커밋분을 갈림점
    모양으로 되돌린 줄은 HEAD diff 에만 있다 — 그 줄도 미커밋이라 칠한다."""
    bk, bd, bh = _diff_marks(base_text)
    hk, hd, _hh = _diff_marks(head_text) if head_text else ({}, set(), [])
    cls = {}

    def add(n, c):
        v = cls.setdefault(n, [])
        if c not in v:
            v.append(c)

    for n, k in bk.items():
        add(n, k)
    for n in bd:
        add(n, "wdel")
    for n, k in hk.items():
        if not any(c in ("wadd", "wmod") for c in cls.get(n, [])):
            add(n, k)
        add(n, "wunc")
    for n in hd:
        add(n, "wdel")
        add(n, "wunc")
    return {n: " ".join(v) for n, v in cls.items()}, bh


_L_HEAD_RE = re.compile(r'^<div class="l" id="L(\d+)"((?: data-qhit="1")?)><span class="ln">(\d+)</span>')


def _wt_lines(wtv, spec, ref, path, lines, nlines, truncated):
    """작업 트리 모드의 바뀐 줄 표식을 줄 HTML 에 입힌다 → (줄 HTML 목록, 안내 — 표식 조회
    자체가 실패했을 때만 비어 있지 않다). **`_qmark_lines`·`_find_lines` 뒤에** 부른다 — 둘은
    `<div class="l" id="L<n>">` 를 글자 그대로 찾아 고치므로 클래스를 먼저 붙이면 검색 강조가
    조용히 빠진다(그래서 이 정규식이 `data-qhit` 를 허용한다).

    `truncated`(재리뷰 Important 4, P29) — `nlines` 가 파일의 끝인지 **잘린 자리**일 뿐인지
    가른다. 잘리지 않았으면 파일 끝 뒤의 지움을 마지막 줄 밑변(`wdelend`)으로 옮긴다(종전
    그대로). 잘렸으면 옮기지 않고 **버린다** — `nlines` 뒤의 표식은 화면 밖(안 보이는 줄)의
    변경이라, 마지막으로 보이는 줄에 몰아 붙이면 그 줄이 안 바뀌었어도 바뀐 것처럼 거짓말한다.

    조회 실패(재리뷰 Important 5, P30)는 표식 없이 조용히 넘기지 않는다 — 이 모듈은 작업
    트리 조회 실패를 눈에 보이게 말하는 규칙이 이미 있다(P19 개정, `blob_head` 의
    `wt_err`·지문 실패 문구와 같은 결). 사유를 안내 문자열로 돌려주면 호출부가 코드 카드의
    `note` 자리에 싣는다."""
    import livediff
    if wtv is None:
        return lines, ""
    c = wtv.all.by_path.get(path)
    if c is None or c.code == "D":
        return lines, ""
    try:
        base_text = livediff._diff_text(wtv.wt, wtv.all, c)
        hc = wtv.head.by_path.get(path)
        head_text = livediff._diff_text(wtv.wt, wtv.head, hc) if hc is not None else ""
    except gitlog.GitError as e:
        return lines, (f'<p class="meta">바뀐 줄 표식 조회 실패: '
                       f'{ui.esc(str(e) or e.__class__.__name__)}</p>')
    cls, heads = _wt_marks(base_text, head_text)
    key = spec["key"]
    return _paint_lines(lines, cls, heads, nlines, truncated, url(key, ref, "wtdiff", path),
                        lambda n: url(key, ref, "wtdiff", path, frag="1", at=str(n))), ""


def _paint_lines(lines, cls, heads, nlines, truncated, page, frag_at):
    """{줄: 클래스}·덩이 머리 줄을 줄 HTML 에 입힌다 — 작업 트리 모드(`_wt_lines`)와 원격 브랜치 비교 범위
    (`_range_lines`)가 함께 쓴다. `page` 는 펼치기 손잡이의 진짜 주소, `frag_at(n)` 은 그 줄 둘레 diff 조각.
    잘림(`truncated`)과 파일 끝 뒤 지움(`wdelend`) 처리는 `_wt_lines` 머리말이 정본이다."""
    cls = dict(cls)
    if nlines and any(n > nlines for n in cls):
        if truncated:
            for n in [k for k in cls if k > nlines]:
                cls.pop(n)
        else:
            tail = " ".join("wdelend" if x == "wdel" else x
                            for n in sorted(k for k in cls if k > nlines) for x in cls.pop(n).split())
            cls[nlines] = " ".join(dict.fromkeys((cls.get(nlines, "") + " " + tail).split()))
    anchors = set()
    for n in heads:
        if truncated and n > nlines:
            continue                  # P29 — 잘린 본문 밖의 펼치기 손잡이도 표식과 함께 버린다
        anchors.add(min(n, nlines) if nlines else n)
    out = []
    for ln in lines:
        m = _L_HEAD_RE.match(ln)
        n = int(m.group(1)) if m else 0
        if not m or n not in cls:
            out.append(ln)
            continue
        a = ""
        if n in anchors:
            a = (f'<a class="wm" href="{ui.addr(ui.esc(page))}" data-diff="{ui.addr(ui.esc(frag_at(n)))}" '
                 f'title="이 자리의 변경 펼치기"></a>')
        out.append(f'<div class="l {cls[n]}" id="L{n}"{m.group(2)}>'
                   f'<span class="ln">{m.group(3)}</span>{a}{ln[m.end():]}')
    return out


def render_wtdiff(spec, ref, sha, snap, path, q, wtv):
    """작업 트리 diff — 이 판 전체(갈림점 → 지금 디스크). `frag=1&at=<줄>` 이면 그 줄 둘레만
    조각으로 낸다(`BLAME_JS` 의 `data-diff` 계약 — 띠의 펼치기 손잡이가 부른다).

    **모양(조각 vs 문서)과 내용(창 vs 전체)은 딴 축이다**(재리뷰 Minor 2, 전역 제약 위반으로
    격상 — P31). `frag=1` 이면 `at` 값과 무관하게 늘 조각으로 낸다 — `render_diff`/`_diff_out`
    이 이미 그 모양이다(codeview.py 의 `_diff_out`): 조각 요청을 문서째 내면 받는 쪽이
    `template.innerHTML` 에 그 문서를 통째로 삼킨다. 창(`_diff_window`)은 `at > 0` 일 때만
    쓴다 — `frag` 없이 `at` 만 와도(예: 주소를 손으로 고친 경우) 전체 페이지는 전체 diff 를
    보여준다(창은 조각 전용 개념)."""
    import livediff
    if dr is None:
        raise gitlog.GitError(f"diff-report 모듈을 못 찾았다: {DIFF_REPORT_DIR}")
    key = spec["key"]
    text = livediff._diff_text(wtv.wt, wtv.all, wtv.all.by_path[path])
    at = _int_param(q, "at", 0, 10 ** 9)
    frag = _first(q, "frag") == "1"
    if frag and at > 0:
        fhead, fbody, tgt, above, below, _total = _diff_window(text, at, DIFF_AT_WIN, DIFF_AT_WIN)
        body, _trunc, shown = dr.render_diff("\n".join(fhead + fbody) + "\n",
                                             len(fhead) + len(fbody) + 1, side=False, words=True)
        body = _mark_target(body, shown, len(fbody), tgt)
        more = (f'<p class="meta"><a href="{ui.addr(ui.esc(url(key, ref, "wtdiff", path)))}">'
                f'이 파일의 변경 전체</a></p>') if (above or below) else ""
        card = f'<div class="card"><div class="diff">{ui.as_written(body) if body else ui.empty("차이 없음")}</div>{more}</div>'
    else:
        body, trunc, shown = dr.render_diff(text, dr.MAX_FILE_LINES, side=False, words=True)
        # 줄 수에서 `@@` 덩어리 머리 행은 뺀다(#760 G5-17) — `shown` 은 그 행까지 세어, 새 파일이면
        # 바로 위 파일 머리의 「337줄」 옆에 「338줄」 이 섰다. 행 모양은 `_mark_target` 과 같은 계약.
        lines = shown - body.count('<div class="l h">')
        head = (f'<p class="meta">{ui.esc(wtv.all.base_label)} → 지금 디스크 · {lines}줄'
                f'{" · 잘림" if trunc else ""}</p>')
        card = f'<div class="card">{head}<div class="diff">{ui.as_written(body) if body else ui.empty("차이 없음")}</div></div>'
    if frag:
        return Resp(200, f'<div class="diff-frag">{card}</div>')
    return _file_page(spec, ref, sha, snap, path, q, "작업 트리 diff", card, action="wtdiff", wtv=wtv)


def _snapshot_row(key, sha, meta):
    detail = f'{ui.esc(meta[1])} · {ui.ts(meta[0])}' if meta else "스냅샷 있음"
    return (f'<a class="row" href="{ui.addr(ui.esc(url(key, sha)))}" data-repo="{ui.esc(key)}"><div class="row-main">'
            f'<div class="row-name"><code>{ui.esc(sha[:10])}</code></div>'
            f'<div class="row-detail">{detail}</div></div></a>')


def _recent_shas(repo_key, limit=5):
    d = os.path.join(config.CODE_CACHE_ROOT, repo_key)
    if not os.path.isdir(d):
        return []
    rows = []
    for name in os.listdir(d):
        p = os.path.join(d, name)
        if codecache.SHA40.match(name) and os.path.isdir(p):
            rows.append((os.stat(p).st_mtime, name))
    rows.sort(reverse=True)
    return [n for _m, n in rows[:limit]]


# ── 검색 ────────────────────────────────────────────────────────────────

def _refs_param(q):
    raw = _first(q, "refs")
    refs = [r.strip() for r in raw.split(",") if r.strip()]
    return refs


def _repos_param(q):
    """`<repo>:<ref>` 쌍 목록. **모르는 저장소 키는 조용히 버린다** — 이 조각은
    400 을 안 내는 계약이라(AJAX 로 갈아 끼운다) 검증 실패가 곧 무시다.
    `config.merge_repo` 는 등록 밖 키에 None 을 주므로(fail-closed) 그 하나로
    거른다. ref 자체는 여기서 안 본다 — `resolve_ref` 의 `_single_ref` 가 본다."""
    out = []
    for tok in _first(q, "repos").split(","):
        key, _, r = tok.strip().partition(":")
        if key and r and config.merge_repo(key) is not None:
            out.append((key, r))
        if len(out) >= REPOS_MAX:
            break
    return out


def _other_repo(repo_key):
    """폼의 횡단 칸이 권할 상대 저장소 `(키, spec)`. **`claude:main` 을 박지
    않는다**: 박아 두면 claude-home 쪽에서 연 화면이 자기 자신을 권하고, edge 의
    base 가 `develop` 인 것도 잃는다. 등록 목록에서 자기 아닌 첫 저장소를 든다."""
    for key, spec in config.MERGE_REPOS.items():
        if key != repo_key:
            return key, spec
    return None, None


def _opt_qs(opts):
    """손잡이 dict → `url()` 이 받는 질의 kwargs. 빈 값은 `url()` 이 떨어내므로
    기본 상태면 파라미터가 안 붙는다. 매핑은 `_page_nav` 와 **같은 것**이라야
    한다 — 다르면 되살린 질의와 장을 넘긴 질의가 서로 다른 결과를 낸다."""
    o = opts or {}
    case = o.get("case") or "auto"
    return {"c": case if case in ("s", "i") else "", "w": "1" if o.get("word") else ""}


def _recent_q_card(repo_key, ref):
    """빈 질의 화면이 되돌려주는 지난 질의. 링크의 저장소·ref 는 **지금 보고 있는
    화면**의 것이다(적힌 것이 아니라) — 그 저장소를 보러 온 자리에서 남의 저장소로
    튀면 안 된다. 질의와 손잡이만 되살린다. 행 이름은 한 줄에서 말줄임하고(CSS
    `.recent-q`) 전문은 title 로 남긴다 — 붙여 넣은 긴 질의가 다섯 줄로 늘어졌다(#760 G4-6)."""
    import search                   # 순환 회피 — search 가 이 모듈을 최상단에서 import 한다
    rq = search.recent_queries()
    if not rq:
        return ""
    rows = "".join(
        f'<a class="row" href="{ui.addr(ui.esc(url(repo_key, ref, q=r["q"], **_opt_qs(r["opts"]))))}"'
        f' title="{ui.esc(r["q"])}">'
        f'<div class="row-main"><div class="row-name">{ui.esc(r["q"])}</div></div></a>'
        for r in rq)
    return _fold("recent-q", f"최근 검색 {len(rq)}", f'<div class="rows recent-q">{rows}</div>', True)


def render_search(spec, ref, sha, q):
    query = _first(q, "q")
    regex = _first(q, "mode") == "re"
    refs = _refs_param(q)
    opts = _opts_param(q)
    hits_url = url(spec["key"], ref, "hits")
    # 횡단 칸 — 등록 저장소가 둘이라 체크박스 하나면 족하다. 값은 **상대 저장소와
    # 그 저장소의 base** 라 어느 쪽 화면에서 열어도 맞는다.
    cross_key, cross_spec = _other_repo(spec["key"])
    cross_box, cross_on = "", False
    if cross_key:
        pair = f'{cross_key}:{cross_spec["base"]}'
        cross_on = any(k == cross_key for k, _r in _repos_param(q))
        cross_box = (f'<label class="opt"><input type="checkbox" id="codeall" name="repos" '
                     f'value="{ui.esc(pair)}"{" checked" if cross_on else ""}> '
                     f'{ui.esc(cross_spec["label"])} 도</label>')
    # 값 칸 넷(좁힘·변경분·같이 볼 ref·횡단)은 「범위」 접이로 내린다(이슈 #390 A안).
    # 넷을 첫 줄에 두면 폼이 결과를 480px 아래로 밀었고, 줄바꿈을 브라우저에 맡긴
    # 탓에 폰에서 검색 단추가 「같이 볼 ref」 위에 섰다(실측 y=363 vs 418).
    # **하나라도 값이 있으면 열어서 낸다** — 접힌 좁힘이 결과를 줄이면 사용자는
    # 줄어든 이유를 읽을 자리가 없다. 배지는 켜진 칸 수고 0이면 안 그린다.
    scope_on = sum((bool(_first(q, "g").strip()), bool(opts["ch"]),
                    bool(refs), bool(cross_on)))
    badge = f'<span class="badge">{scope_on}</span>' if scope_on else ""
    form = (
        f'<form class="codebar codefind" method="get" action="{ui.addr(ui.esc(url(spec["key"], ref)))}">'
        f'{_tab_hidden()}'
        f'<div class="cb-main">'
        f'<input type="search" id="codeq" name="q" value="{ui.esc(query)}" '
        # 안내문은 짧게(#760 G4-5) — 폰에선 손잡이 셋이 한 줄을 나눠 칸이 ≈177px 라 긴 글이 글자 중간에서 잘렸다.
        f'data-hits="{ui.addr(ui.esc(hits_url))}" placeholder="본문·경로 찾기" '
        f'autocomplete="off" autofocus enterkeyhint="search">'
        f'<span class="cb-tog">'
        # 대소문자는 **값이 셋**(자동·구분·무시)이라 체크박스로 못 쪼갠다 — select 를
        # 손잡이 모양으로 입힌다. id·name·값 셋은 그대로다(`ui.CODE_JS` 가 `.value` 를
        # 읽고 /search 코드 탭이 같은 문법을 쓴다). 툴팁은 `title` 만 쓴다 — `ui.tip()`
        # 의 상자는 `::after` 라 교체 요소(select)에는 애초에 안 그려진다.
        f'<select class="tbtn" id="codecase" name="c" title="대소문자 — 자동·구분·무시">'
        f'<option value="">Aa 자동</option>'
        f'<option value="s"{" selected" if opts["case"] == "s" else ""}>Aa 구분</option>'
        f'<option value="i"{" selected" if opts["case"] == "i" else ""}>Aa 무시</option>'
        f'</select>'
        f'<label class="tbtn"{ui.tip("단어 단위 — 낱말 경계에서만 맞춘다")}>'
        f'<input type="checkbox" id="codeword" name="w" value="1"'
        f'{" checked" if opts["word"] else ""}><span>W</span></label>'
        f'<label class="tbtn"{ui.tip("정규식으로 찾는다")}>'
        f'<input type="checkbox" id="codere" name="mode" value="re"'
        f'{" checked" if regex else ""}><span>.*</span></label>'
        f'</span>'
        f'<button type="submit" class="btn" aria-label="찾기">{ui.icon("search")}</button>'
        f'</div>'
        f'<details class="cb-adv"{" open" if scope_on else ""}>'
        f'<summary>범위{badge}</summary>'
        f'<div class="cb-grid">'
        f'<input type="search" id="codeg" name="g" value="{ui.esc(_first(q, "g"))}" '
        f'placeholder="좁히기 — *.java, !docs/**" autocomplete="off">'
        f'<input type="text" id="codech" name="ch" value="{ui.esc(_first(q, "ch"))}" '
        f'placeholder="변경분만 — 견줄 base(예: develop)" autocomplete="off">'
        f'<input type="text" id="coderefs" name="refs" value="{ui.esc(",".join(refs))}" '
        f'placeholder="같이 볼 ref — 쉼표로 {REFS_MAX}개까지" autocomplete="off" '
        f'enterkeyhint="search" maxlength="{REFS_MAX * 130}">'
        + cross_box +
        f'</div></details></form>')
    hits = (render_hits(spec, ref, sha, q).body if query.strip()
            else _hits_root(_recent_q_card(spec["key"], ref))) + f"<script>{ui.FOLDALL_JS}</script>"
    # 머리 줄과 하위 이동 칩은 **한 카드 안**이다 — 칩 띠가 본문 첫 요소로 서면
    # `ui.CSS` 의 `body > .top + .chips` 가 서브탭으로 오인해 폰에서 걷는다.
    # 「트리」 링크는 바로 아래 칩(변경 · 트리 · 검색)이 대신한다 — 같은 목적지가 두 크기로
    # 서 있었다(#760 G4-16, 칩 도입 전의 잔재).
    head = (f'<div class="card"><p class="meta">{ui.esc(spec["label"])} · <code>{ui.esc(ref)}</code> '
            f'<span title="{ui.esc(sha)}">{ui.esc(sha[:10])}</span> · '
            f'<a href="{ui.base()}/code">다른 ref</a></p>'
            f'{_nav_chips(spec, ref, "search")}</div>')
    # 최근 화면 칩 이름(이슈 #390 보정 2) — h1 이 고정 "코드" 라 안 대면 질의가 다른
    # 방문 둘이 같은 이름의 칩으로 선다. 그 방문을 가르는 값은 질의다.
    # 탭을 닫아도 이 검색이 안 날아가게 — `render_hits`(위 `hits`)가 이미 자기
    # 조각 재조회에 싣는 값(`_hits_url`)과 같은 집합이다. `off` 는 빼는데,
    # 그건 hits 조각의 페이지 위치지 이 화면 자체의 상태가 아니다.
    # 레일은 스냅샷을 스스로 안 잡는다 — `get_snap` 이 아니라 `codecache.load`
    # (완성된 것만, 없으면 None). `snapshot()` 을 부르면 검색 화면을 열 때마다
    # `git archive` 가 뜬다(#695 M 을 되돌린다).
    rail = _rail(spec, ref, sha, codecache.load(spec["key"], sha), "", q)
    strip = _tabstrip(spec, ref, action="", q=query, mode="re" if regex else "",
                      c=opts["case"] if opts["case"] != "auto" else "",
                      w="1" if opts["word"] else "", g=_first(q, "g"), ch=opts["ch"],
                      refs=",".join(refs) if refs else "", repos=_first(q, "repos"))
    return Resp(200, ui.page("코드", rail + strip + head + form + hits, active="/code",
                             subtitle=f'{spec["label"]} · {ref}',
                             recent=f"코드 · {query}" if query.strip() else "", findbox=True,
                             stage_name="코드 검색"))     # 뒤로 단추 이름 — 첫 화면의 「코드」와 가른다(이슈 #20682 F10)


def _hits_root(inner, refetch=None, mem=""):
    """`mem` 은 펼침 기억 자리(이슈 #20681, `web/foldall.js`) — 질의까지 든 주소라 다른 질의의 펼침과 안 섞인다."""
    attr = f' data-refetch="{ui.addr(ui.esc(refetch))}"' if refetch else ""
    attr += f' data-foldmem="code:{ui.esc(mem)}" data-foldbox="hits"' if mem else ""
    return f'<div id="hits"{attr}>{inner}</div>'


def render_hits(spec, ref, sha, q):
    """조각 — `#hits` 루트 하나. ref 여러 개면 절이 갈린다."""
    query = _first(q, "q")
    regex = _first(q, "mode") == "re"
    globs = _globs_param(q)
    opts = _opts_param(q)
    if not query.strip():
        return Resp(200, _hits_root(""))
    # 지난 질의는 **첫 장에서만** 적는다 — 장마다 적으면 같은 질의가 표를 채워
    # 다른 질의를 상한 밖으로 민다. 기록 실패는 `touch_query` 가 삼킨다.
    if opts["off"] == 0:
        import search               # 순환 회피 — search 가 이 모듈을 최상단에서 import 한다
        search.touch_query(spec["key"], ref, query, opts)
    # 대상은 `(저장소, ref, sha)` 3튜플이다 — 같은 저장소의 다른 ref(`refs=`)와
    # 다른 저장소(`repos=`)가 한 목록에 섞인다. **현재 저장소·ref 가 늘 첫 절**이다.
    targets = [(spec["key"], ref, sha)]
    labels = {spec["key"]: spec["label"]}
    extra = _refs_param(q)
    note = ""
    if len(extra) > REFS_MAX:
        note = f'<p class="meta">동시 검색은 {REFS_MAX}개까지 — 앞 {REFS_MAX}개만.</p>'
        extra = extra[:REFS_MAX]
    for r in extra:
        try:
            _s, s2 = resolve_ref(spec["key"], r)
            targets.append((spec["key"], r, s2))
        except NotFound as e:
            note += f'<p class="meta">{ui.esc(str(e))}</p>'
    repos = _repos_param(q)
    for rk, r in repos:
        if any(rk == k and r == x for k, x, _s in targets):
            continue                     # 같은 (저장소, ref) 를 두 번 훑지 않는다
        try:
            rspec, s2 = resolve_ref(rk, r)
        except (NotFound, gitlog.GitError) as e:
            # 저장소째로 못 여는 경우(경로 결함·rev-parse 128)도 그 절만 접는다 —
            # 여기서 새면 `handle()` 이 조각 전체를 실패 카드 하나로 바꾼다.
            note += f'<p class="meta">{ui.esc(str(e))}</p>'
            continue
        labels[rk] = rspec["label"]
        targets.append((rk, r, s2))
    # 저장소가 섞이면 절 머리에 라벨을 붙인다 — 두 저장소에 같은 이름 브랜치가
    # 흔해서(`main`) ref 만으로는 어느 쪽 결과인지 화면에서 못 가른다.
    mixed = len({k for k, _r, _s in targets}) > 1
    sections, totals, refetch, truncated = [], [], None, False
    # 정의 카드는 **첫 절에만** 낸다. 절마다 내면 `refs=` 가 8개까지라
    # 여덟이 서로를 밀어내며 타건마다 색인을 최대 8회 판다(1회 28ms ·
    # 디바운스 150ms). 캐시 슬롯을 늘리는 쪽은 답이 아니다 — 색인 하나가
    # 상주 17.5MB(49,915행, tracemalloc 실측)라 9칸이면 약 158MB 다.
    # 절을 세어 통째로 끄는 쪽(첫 수리)은 비용이 요구하지 않는 기능 손실이었다
    # — 횡단을 켜 둔 사용자가 정의 딥링크를 영영 못 봤다(재리뷰 I-B).
    defs_left = True
    # 재조회(스냅샷 준비 중)도 장 이동(`_page_nav`)도 **손잡이를 그대로 들고** 다시
    # 와야 한다 — 안 실으면 첫 조회가 준비 중에 걸린 사용자만 대소문자·단어 단위·장이
    # 기본값으로 되돌아가고, 장을 넘기면 횡단 절이 통째로 사라진다(리뷰 I-3 실측).
    # 그래서 목록을 두 곳에 두지 않고 `nav` 하나를 둘이 나눠 쓴다. `url()` 이 빈 값·
    # False 를 떨어내므로 기본 상태의 URL 은 예전과 글자까지 같다.
    nav = {"key": spec["key"], "ref": ref, "refs": ",".join(extra),
           "repos": ",".join(f"{k}:{r}" for k, r in repos)}
    self_url = _hits_url(nav, query, regex, globs, opts, opts["off"])
    for rk, r, s in targets:
        title = f"{labels[rk]} · {r}" if mixed else (r if len(targets) > 1 else "")
        name = title or r
        try:
            snap = get_snap(rk, s)
        except (gitlog.GitError, ValueError) as e:
            # 한 대상의 스냅샷 실패(git archive/tar 결함·잘못된 sha)가 나머지
            # 건강한 대상의 결과까지 통째로 삼키면 안 된다 — 그 절만 실패로
            # 접고 다음으로 넘어간다. 저장소가 섞여도 같은 격리다.
            sections.append(ui.alert(f"{name} — 스냅샷 실패", str(e)))
            continue
        if isinstance(snap, codecache.Pending):
            refetch = self_url
            sections.append(f'<div class="card"><span class="busy">{ui.esc(name)} — 스냅샷 준비 중 '
                            f'(첫 조회 1~3초)</span></div>')
            continue
        html_, more, summary = _hits_section(rk, r, snap, query, regex, title, globs, opts,
                                             nav=nav, defs=defs_left)
        defs_left = False        # 색인 파기는 질의당 한 번뿐이다(아래 이유)
        sections.append(html_)
        if summary:
            totals.append(summary)
        truncated = truncated or more
    # 장 이동 손잡이는 조각에 **하나**다 — 절 뒤에 한 번(`_hits_section` 주석의
    # 근거). 한 절이라도 뒤가 더 있으면 `더 보기` 가 서고, `이전` 은 `off` 만 본다
    # — 손으로 친 `off` 로 끝을 넘어선 장에서도 돌아갈 길이 있어야 한다.
    more_href = _more_href(nav, query, regex, globs, opts, truncated)
    nav_html = _page_nav(nav, query, regex, globs, opts, more_href)
    return Resp(200, _hits_root(_hits_head(totals, more_href) + note
                                + "".join(sections) + nav_html, refetch, mem=_hits_url(nav, query, regex, globs, opts, 0)))


def _opts_param(q):
    """손잡이 넷(`c`·`w`·`off`·`ch`)을 한 번에 읽는다. 모르는 값은 기본으로 접는다 —
    이 조각은 **400 을 내지 않는 계약**이라(AJAX 로 갈아 끼운다) 검증 실패가 곧
    기본값이다. `off` 는 0..`OFF_MAX` 로 자른다."""
    c = _first(q, "c")
    try:
        off = max(0, min(OFF_MAX, int(_first(q, "off"))))
    except (TypeError, ValueError):
        off = 0
    return {"case": c if c in ("s", "i") else "auto",
            "word": _first(q, "w") == "1",
            "off": off,
            "ch": _first(q, "ch").strip()}


def _hits_url(nav, query, regex, globs, o, off):
    """`hits` 조각 URL 한 벌 — 재조회(`self_url`)와 장 이동(`_page_nav`)이 **같은
    함수**로 만든다. 손잡이 목록이 두 곳에 갈려 있으면 한쪽만 잃는다.

    `nav` 는 **본 저장소·ref + 횡단 손잡이**다(절의 것이 아니다). 절마다 제
    저장소로 만들면 ① 그 URL 이 `repos` 를 자기 자신으로 들어 나머지 절이 사라지고
    ② 조각을 갈아 끼운 뒤 주소창을 고치는 JS(`ui.CODE_JS` 의 `data-page` 갈래)가
    **지금 경로에 남의 저장소 질의**를 붙인다 — 그 JS 는 경로를 `location.pathname`
    에서 가져오기 때문이다. 본 저장소로 만들면 둘 다 애초에 안 생긴다.

    `url()` 이 빈 값·False 를 떨어내므로 기본 상태면 파라미터가 안 붙는다."""
    return url(nav["key"], nav["ref"], "hits", q=query, mode="re" if regex else "",
               refs=nav.get("refs", ""), repos=nav.get("repos", ""),
               g=",".join(globs or []), c=o["case"] if o["case"] != "auto" else "",
               w="1" if o["word"] else "", ch=o.get("ch", ""),
               off=str(off) if off else "")


def _more_href(nav, query, regex, globs, o, truncated):
    """`더 보기` 주소, 없으면 빈 문자열. 같은 단추가 결과 머리(`_hits_head`)와 장 이동
    손잡이(`_page_nav`) 두 자리에 서므로 주소를 **한 곳에서** 짓는다 — 두 곳에서
    지으면 한쪽만 손잡이를 잃는 갈래가 생긴다(리뷰 I-3 이 겪은 자리)."""
    if not truncated or o["off"] + HITS_PAGE > OFF_MAX:
        return ""
    return _hits_url(nav, query, regex, globs, o, o["off"] + HITS_PAGE)


def _hits_head(totals, more_href):
    """결과 머리(이슈 #390 보정 1) — 총계를 `#hits` 의 맨 앞에 세운다.

    꼬리에만 두면 300줄을 다 스크롤해야 "잘렸다"를 안다(실측: 데스크톱 문서
    4,449px 중 y=4,335 — 98% 지점). 꼬리는 그대로 둔다.

    `totals` 는 절마다 한 줄이고 **이미 escape 된 글자**다(`_hits_section` 이
    절 이름만 escape 하고 나머지는 제가 지은 수다). 히트가 하나도 없으면 빈
    문자열 — 0건 카드 위에 빈 머리를 세우지 않는다."""
    if not totals:
        return ""
    tots = "".join(f'<span class="tot">{t}</span>' for t in totals)
    more = (f'<a class="morelink" data-page href="{ui.addr(ui.esc(more_href))}">더 보기 →</a>'
            if more_href else "")
    return f'<div class="hitshead"><span class="tots">{tots}</span>{ui.foldall_btn("hits", cls="slim")}{more}</div>'


def _page_nav(nav, query, regex, globs, o, more_href):
    """`이전`/`더 보기` — 둘 다 `hits` 조각 URL 이고 손잡이를 전부 싣는다.
    `더 보기` 주소는 `_more_href` 가 이미 지은 것을 받는다(결과 머리와 같은 것)."""
    parts = []
    if o["off"] > 0:
        prev = _hits_url(nav, query, regex, globs, o, max(0, o["off"] - HITS_PAGE))
        parts.append(f'<a class="btn" data-page href="{ui.addr(ui.esc(prev))}">이전</a>')
    if more_href:
        parts.append(f'<a class="btn" data-page href="{ui.addr(ui.esc(more_href))}">더 보기</a>')
    return f'<p class="pagenav">{"".join(parts)}</p>' if parts else ""


def _scope_glob(path):
    """디렉터리 하나로 좁히는 glob. **새 파라미터를 만들지 않는다** — 기존 좁힘
    칸(`g`)을 채운다. 손잡이가 둘이면 서로를 부정하는 조합이 생긴다."""
    return f"/{path}/**" if path else "**"   # 앞 `/` — 경로 말 규칙(#1721)에서 그 폴더 하나로 매인다(없으면 어느 깊이든)


def _in_snapshot(snap, rel):
    """`rel` 이 이 스냅샷 **안의 실제 파일**인가 — rg argv 에 실어도 되는지의 답.

    `os.path.exists` 하나로는 모자란다. 그 함수는 심링크를 **따라가고**, rg 도
    명시 인자로 준 심링크는 따라간다 — claude-home 은 추적 심링크가 22개고 그중
    몇은 다른 저장소의 살아 있는 작업 트리를 절대경로로 가리킨다(실측 2026-09-07
    독립 리뷰 I-2: `project-configs/EdgeSquare/skills/evolving-ui` → 홈 아래 EdgeSquare
    체크아웃의 `.claude-shared/skills/evolving-ui` 절대경로). 그대로 두면
    변경분 검색이 **스냅샷 밖 현재 트리**를 훑고, 그 히트의 blob 링크는 `.files`
    밖이라 열리지도 않는다 — 있지도 않은 자리를 가리키는 결과다.

    `realpath` 로 따라간 자리가 스냅샷 뿌리 안인지 보고, `isfile` 로 디렉터리를
    떨어낸다(심링크→디렉터리는 rg 가 재귀 대상으로 삼는다). 매달린 심링크는
    `isfile` 이 False 라 함께 걸린다.

    **잎만 따라가면 충분하다** — 이탈은 중간 디렉터리가 심링크여도 생기지만,
    그런 트리는 git 이 애초에 못 담는다(`a/b` 가 심링크면 `a/b/c` 를 추적할 수
    없다). `rel` 은 `changed_files`(git)와 `.files`(ls-tree) 를 모두 통과한 값이라
    잎 검사로 닫힌다. 전건 `realpath` 는 같은 답에 15배를 쓴다(실측 16,655개:
    37ms → 560ms) — 상한을 넘겨 스코프를 버릴 요청까지 그 값을 내게 된다."""
    path = os.path.join(snap.root, rel)
    if os.path.islink(path):
        root = os.path.realpath(snap.root)
        path = os.path.realpath(path)
        if not (path == root or path.startswith(root + os.sep)):
            return False
    return os.path.isfile(path)


def _changed_scope(repo_key, ref, base, snap):
    """(files, note) — `files` 가 None 이면 스코프를 **적용하지 않는다**. 빈
    목록(`[]`)은 뜻이 다르다: "훑을 파일이 0건" 이라 rg 를 돌릴 이유가 없다.

    `snap` 을 받는 이유는 **바뀐 파일과 스냅샷 디스크에 있는 파일이 같지
    않아서**다(목록 `.files` 가 아니라 디스크다 — 아래 필터가 그 이유를 적었다).
    `gitlog.changed_files` 는 삭제만 뺀다(`--diff-filter=d`) — 그 함수 머리말이
    "삭제된 경로를 rg 인자로 넘기면 rc 2 가 되어 검색 전체가 죽는다" 고 적어 둔
    바로 그 실패 모드인데, 부재의 출처가 하나 더 있다: `CODE_SNAPSHOT_EXCLUDE_DIRS`
    로 스냅샷에서 통째로 빠지는 디렉터리(edge 의 `agent-win`)다. 커밋엔 있으니
    diff 에 뜨고 스냅샷엔 없으니 rg 가 죽는다(실측 2026-09-07 이슈 #390:
    `develop~2` 는 285개 중 17개, `develop~30` 은 696개 중 63개가 부재).
    **넓은 질의는 이 버그를 숨긴다** — 300줄을 채우면 rg 를 다 읽기 전에 끊어
    rc 를 안 보므로 멀쩡해 보이고, 좁은 질의에서만 "검색 실패" 로 터진다.

    `base` 는 화면에서 그대로 오는 값이고 `f"{base}...{ref}"` 로 **git argv 한
    칸**이 된다 — 검증을 건너뛰면 `--output=<경로>` 가 rc 0 으로 그 경로에 파일을
    만든다(컨트롤러 실측 2026-09-07: 실제로 생겼다). 그래서 git 앞에
    `_single_ref`(= `gitlog.REV_RE` + 범위 거부)를 세운다. 규칙 밖이면 git 0회로
    스코프를 접고 알린다 — 이 조각은 400 을 내지 않는 계약이라 거부가 곧 알림이다.

    상한을 넘으면 **조용히 자르지 않는다**. 자르면 안 훑은 파일을 두고 "이 파일엔
    없다" 는 거짓 결론이 나온다 — 스코프를 빼고 그렇다고 말한다."""
    try:
        base = _single_ref(base)
        spec = gitlog.repo_spec(repo_key)
        ref = _open_ref(spec, ref)          # 화면의 ref — 괄호 든 이름은 목록 소속 대조(#1374 결정 38)
        files = gitlog.changed_files(spec["path"], base, ref)
    except (gitlog.GitError, NotFound, ValueError) as e:
        return None, ui.alert("변경분 스코프를 적용하지 못했다", str(e),
                              "견줄 base 는 단일 ref 여야 한다.")
    if not files:
        return [], (f'<div class="card">'
                    f'{ui.empty(f"이 ref 는 {base} 대비 바뀐 파일이 없다")}</div>')
    changed = len(files)
    # 멤버십만으로는 **rg 가 열 수 있는지**를 못 가른다. `.files` 는 커밋에 든
    # 파일 전부를 담는 정본이고(미리보기가 "이 커밋의 파일인가" 를 그 목록으로
    # 판정한다 — `test_preview.py` 의 `bg_code01.png` 갈래), 안 풀린 파일도 거기
    # 그대로 있다. 부재의 출처는 둘 다다: `CODE_SNAPSHOT_EXCLUDE`(확장자)와
    # `CODE_SNAPSHOT_EXCLUDE_DIRS`(디렉터리). 그래서 **디스크가 답한다**.
    # 목록만 믿었을 때 실측된 실패(2026-09-07 이슈 #390 라이브 게이트 [24]):
    # `rg: agent-win/build/WebTop/<사이트 이름>/Dev/base.json: IO error … No such file`
    # — rc 2 라 검색 **전체**가 「검색 실패」가 됐다.
    files = [f for f in files if f in snap.fileset and _in_snapshot(snap, f)]
    # 전부 스냅샷 밖이면 훑을 게 0건이라 `[]` 로 흐르지만, **"바뀐 파일이 없다"
    # 와 같은 말이 아니다** — 바뀌긴 했는데 이 스냅샷이 안 담는 자리다. 같은
    # 문구로 뭉개면 "그 디렉터리엔 없다" 는 거짓 결론을 준다.
    if not files:
        none = ui.empty(f"{base} 대비 바뀐 {changed:,}개 파일이 모두 이 스냅샷 밖이다")
        return [], f'<div class="card">{none}</div>'
    if len(files) > CHANGED_MAX_FILES:
        return None, (f'<p class="meta">변경 파일이 {len(files):,}개로 '
                      f'{CHANGED_MAX_FILES}개를 넘는다 — 스코프를 적용하지 않았다. '
                      f'좁힘 칸으로 줄여라.</p>')
    # 뺀 게 있으면 **뺐다고 말한다** — 안 말하면 "바뀐 285개에서 찾았다" 는
    # 문장이 실제로 훑은 268개를 덮어, 안 훑은 자리를 두고 없다고 읽게 만든다.
    skipped = ("" if len(files) == changed else
               f' {changed - len(files):,}개는 이 스냅샷에 없어 뺐다.')
    return files, (f'<p class="meta">{ui.esc(base)} 대비 바뀐 {len(files):,}개 '
                   f'파일에서만 찾는다.{skipped}</p>')


def _globs_param(q):
    """좁힘 칸 `g` — 사람이 친 **경로 말** 조각(`codecache.path_words`: 쉼표로 가르되 `{…}` 안 쉼표는 안 가른다,
    `GLOBS_MAX` 개까지). rg glob 으로 펴는 일은 찾는 자리(`_hits_section`)가 `codecache.path_scope` 로 한다 — 통합검색
    창의 경로 칸과 한 함수로 읽어야 창 → /code 이어보기가 같은 파일을 고른다(이슈 #1721). 여기서 펴지 않는 까닭: 장
    이동 주소·입력 칸이 사람이 친 말을 그대로 되싣게."""
    return codecache.path_words(_first(q, "g"))


def _defs_card(repo_key, ref, snap, query):
    """질의가 심볼 이름과 **정확히** 같을 때만(대소문자 무시) 정의 카드를 낸다.

    부분 일치로 내면 흔한 낱말마다 카드가 떠 소음이 된다 — 정의로 가고 싶을 때는
    이름을 온전히 친다. 색인이 없는 옛 스냅샷은 조용히 건너뛴다(빈 문자열 — 이
    조각은 400 도 예외도 내지 않는 계약이다).

    **정의와 사용처를 가르는 것은 색인이 아니라 `w=1` 재질의 한 번이다** — 색인은
    선언 꼴까지만 알아서(`symbols` 머리말) 참조를 세지 못한다."""
    if not getattr(snap, "symbols", None):
        return ""
    idx = symbols.load(snap.symbols)
    if idx is None:
        return ""
    q = query.strip()
    want = q.lower()
    if not want:
        return ""
    # `find` 는 접두·약어·부분수열까지 내주니 정확히 같은 것만 남긴다. 상한의
    # 몇 배를 받아서 거르는 게 안전한 이유는 정렬이다 — 정확 일치는 tier 1 안에서
    # 이름 길이가 최소라 늘 앞에 선다(`Index.find`: tier → len(name) → 경로 → 줄).
    rows = [r for r in idx.find(q, None, DEFS_MAX * 4)
            if r.name.lower() == want][:DEFS_MAX]
    if not rows:
        return ""
    body = "".join(
        f'<a class="row" href="{ui.addr(ui.esc(url(repo_key, ref, "blob", r.path)))}#L{ui.esc(r.line)}">'
        f'<div class="row-main"><div class="row-name">{ui.esc(r.name)}</div>'
        f'<div class="row-detail">{ui.esc(SYMBOL_KIND.get(r.kind, r.kind))} · '
        f'{ui.esc(r.path)}:{ui.esc(r.line)}</div></div></a>'
        for r in rows)
    uses = url(repo_key, ref, "", "", q=q, w="1")
    return (f'<div class="card defs"><p class="meta">정의 {len(rows)}'
            f' · <a href="{ui.addr(ui.esc(uses))}">사용처 모두</a></p>'
            f'<div class="rows">{body}</div></div>')


def _hits_section(repo_key, ref, snap, query, regex, titled, globs=None, opts=None,
                  nav=None, defs=True):
    """`titled` 는 **절 머리 문자열**이다(빈 값이면 머리 없음) — 절이 하나뿐이면
    호출자가 빈 값을, 저장소가 섞이면 `<라벨> · <ref>` 를 준다.

    `nav` 는 장 이동 URL 이 들 손잡이 묶음(`_hits_url`)이다 — 절의 것이 아니라
    **본 저장소·ref** 다. `defs` 는 정의 카드를 낼지다(절이 하나일 때만).

    반환은 `(HTML, 뒤가 더 있나, 요약)` 세 칸이다. 장 이동 손잡이를 **여기서 안
    그린다** — 장은 조각 전체의 성질이라(같은 `off` 를 절마다 쓴다) 절마다 그리면
    같은 주소의 단추가 절 수만큼 서고, 읽는 사람은 그 중 어느 것이 무엇인지 못
    가른다. 그 판단만 호출자에게 올린다.

    `요약` 은 꼬리와 **같은 글자**의 총계 한 줄이다(절 이름이 있으면 앞에 붙는다).
    호출자가 그것으로 결과 머리를 세운다 — 총계를 두 곳에서 지으면 한쪽이 스코프를
    빠뜨려 화면이 서로 다른 수를 말한다. 히트가 있는 갈래에서만 낸다: 0건·실패는
    카드가 이미 맨 위에 있어 그 위에 머리를 더 세우면 같은 말을 두 번 한다."""
    o = opts or {"case": "auto", "word": False, "off": 0, "ch": ""}
    nav = nav or {"key": repo_key, "ref": ref}
    out, summary = [], ""
    if titled:
        out.append(f'<p class="meta"><b>{ui.esc(titled)}</b></p>')
    # 정의 카드는 절의 **맨 위**다(경로 일치보다도 위) — 이름을 온전히 쳤다면
    # 찾는 것이 정의일 때가 많다. 절 머리 아래에 두는 이유는 `titled` 가 절 이름
    # 문자열이라(Task 6) 그 위에 두면 카드가 앞 절에 붙어 보이기 때문이다.
    #
    # **절이 여럿이면 안 낸다.** 색인 슬롯은 2개(`symbols.LOADED_MAX`)인데 절은
    # 8개(`REFS_MAX`)까지라, 절마다 카드를 내면 여덟이 서로를 밀어내며 타건마다
    # 색인을 최대 8회 판다(1회 28ms · 디바운스 150ms). 슬롯을 늘리는 쪽은 답이
    # 아니다 — 색인 하나가 상주 17.5MB(49,915행, tracemalloc 실측)라 9칸이면 긴
    # 수명 프로세스에서 약 158MB 다. 절이 여럿이면 "어디에 정의됐나" 의 답도
    # 애초에 하나가 아니다.
    if defs:
        out.append(_defs_card(repo_key, ref, snap, query))
    # 변경분 스코프(`ch=`) — 바뀐 파일이 **0건이면 rg 를 0회** 돌리고 여기서
    # 끝낸다. 답이 이미 나왔는데 트리 전체를 훑으면 "바뀐 것 중에" 라는 물음을
    # 배신한다. None 은 스코프 없음(상한 초과·거부)이라 `files=None` 으로 흐른다.
    # 좁힘 칸은 경로 말이다(이슈 #1721) — 통합검색 창과 같은 함수(`codecache.path_scope`)로 rg glob 으로 펴고 대소문자를
    # 안 가린다. 비었으면 옛 그대로(rg 에 `-g` 도 `--glob-case-insensitive` 도 안 붙는다).
    scope = codecache.path_scope(globs)
    if scope is not None and scope.error:
        return "".join(out) + ui.alert("검색 실패", scope.error), False, summary
    pglobs = list(scope.globs) if scope is not None else None
    files, scope_note = None, ""
    if o.get("ch"):
        files, scope_note = _changed_scope(repo_key, ref, o["ch"], snap)
        # rg 는 이름으로 준 파일에 `-g` 를 걸지 않는다 — 좁힘은 여기서 같은 매처로 건다.
        if files and scope is not None:
            files = [f for f in files if scope.match(f)]
            if not files:
                return ("".join(out) + f'<div class="card">{ui.empty("바뀐 파일 중 경로 칸에 맞는 파일이 없다")}</div>',
                        False, summary)
        if files == []:
            return "".join(out) + scope_note, False, summary
    out.append(scope_note)
    # 경로 일치는 **페이징 대상이 아니다** — `path_hits` 는 `off` 를 모르고 매
    # 페이지 같은 목록을 낸다. 2페이지 이후에도 내면 같은 절이 통째로 겹치므로
    # 첫 장에서만 낸다(그때만 rg 도 아닌 목록 훑기가 도는 이득도 딸려 온다).
    paths = codecache.path_hits(snap, query) if o["off"] == 0 else []
    # ⚠ `skip` 을 켜면 `max_lines` 도 같이 키워야 한다 — 잘림 판정이 **버린 줄까지
    # 포함한** 총량으로 서기 때문이다(실측: `max_lines=5, skip=5` 는 히트 0건).
    # 그래야 잘림이 페이지와 무관하게 질의만의 함수로 남는다.
    res = codecache.grep(snap, query, regex=regex, globs=pglobs, glob_ci=scope is not None,
                         case=o["case"], word=o["word"], files=files,
                         skip=o["off"], max_lines=o["off"] + HITS_PAGE + 1)
    # 상한 **너머 한 줄**을 더 읽어 "뒤가 더 있나" 만 본다(설계 A2). 그 줄은 판정
    # 몫이라 화면에 실으면 안 된다 — 실으면 꼬리가 `1–301` 이 되고 301번째 줄이
    # 든 파일이 1·2페이지에 겹친다. 잘림도 그 줄의 유무로 다시 센다: `grep` 의
    # 판정은 상한을 *정확히* 채운 질의까지 잘렸다고 해(실측: 300줄짜리 질의가
    # 빈 2페이지로 가는 `더 보기` 를 냈고 안 잘린 질의에 총계까지 셌다) 여기서
    # 한 칸 물린다. 아래 묶음(`by`)·표시 범위는 **자른 뒤**로 센다.
    hits = res.hits[:HITS_PAGE]
    truncated = res.truncated or len(res.hits) > HITS_PAGE
    # 저장소를 섞은 검색은 브랜치 이름이 같을 수 있다 — 접이 id 가 겹치면 둘째 절 머리가 첫 절을 여닫는다(이슈 #20681)
    slug = re.sub(r'[^a-z0-9]', '-', (f"{repo_key}-{ref}" if (nav or {}).get("repos") else ref).lower())
    if paths:
        rows = "".join(
            f'<a class="row" href="{ui.addr(ui.esc(url(repo_key, ref, "blob", p)))}">'
            f'<div class="row-main"><div class="row-name">{codecache.mark(p, query, False)}</div>'
            '</div></a>' for p in paths)
        # `/` 든 질의는 경로를 찾는 것이다. 본문이 0건(오류 포함)이면 경로 일치가
        # 답의 전부인데 접힌 채 두면 "없다" 로 읽힌다 — 실측:
        # `ClusterSseEmitterService.java` 로 찾으면 파일은 있는데 화면은 빈 카드였다.
        opened = "/" in query or not hits
        out.append(_fold(f"ph-{slug}",
                         f"경로 일치 {len(paths)}{'+' if len(paths) >= codecache.PATH_HITS_MAX else ''}",
                         f'<div class="rows">{rows}</div>', opened, keep=f"ph/{repo_key}/{ref}"))
    # 오류면 alert 만 — rc 2 의 부분 히트가 `res.hits` 에 남아도(Task 14 위생 1)
    # 그건 /search 본문 탭 몫이고 이 조각은 안 낸다(R23, 드문 경로라 UI 는 그대로).
    if res.error:
        out.append(ui.alert("검색 실패", res.error))
    elif not hits:
        # `off` 가 이 절의 **끝을 넘었을 뿐**인데 "일치 없음" 이라고 하면 거짓말이다
        # — 앞 장엔 있었다. 절 하나가 앞 장에서 끝나는 일은 절이 여럿이면 예사라
        # (같은 `off` 를 절마다 쓴다) 첫 장의 진짜 0건과 문구를 가른다.
        msg = "이 절은 이 장에는 없다" if o["off"] else "일치 없음"
        out.append(f'<div class="card">{ui.empty(msg)}<p class="meta">· {res.ms}ms</p></div>')
    else:
        by = {}
        for p, n, t, sp in hits:
            by.setdefault(p, []).append((n, t, sp))
        cards = []

        # 증적 로그(`evidence/*.log`·`*.diff`)가 상한을 채워 코드를 밀어내니
        # 카드 순서에서 뒤로 민다 — rg 의 경로 정렬은 그대로라 결과 집합은
        # 질의만의 함수로 남고, 가중 안에서는 경로순이다.
        def _rank(p):
            return (1 if p.startswith(("evidence/", "docs/superpowers/evidence/")) else 0, p)
        for i, p in enumerate(sorted(by, key=_rank)):
            lines = by[p]
            # **`q` 를 실어 보낸다** — 뷰어의 `_qmark_lines`(본문 `data-qhit`)와
            # 블롭 머리의 「문자열 기록」(`s=<질의>`)은 blob URL 의 `?q=` 를 먹는데, 그
            # URL 을 내는 producer 가 한 곳도 없어 소비자만 살아 있었다(이슈 #390
            # 실측: `codeview`·`search` 통틀어 `blob` 링크에 `q=` 0곳 — 손으로
            # 붙이면 `data-qhit` 174줄이 정상으로 그려진다). 정규식 질의여도
            # 그대로 싣는다: 저쪽 스캔은 `?f=` 와 같은 평문이라 안 맞으면 조용히
            # 0줄이고, 「문자열 기록」 손잡이는 그때도 값을 쓴다.
            body = "".join(
                f'<a class="hit row" '
                f'href="{ui.addr(ui.esc(url(repo_key, ref, "blob", p, q=query)))}#L{n}">'
                f'<span class="ln">{n}</span>{_hit_text(t, sp, query, regex)}</a>'
                for n, t, sp in lines)
            more = "+" if len(lines) >= codecache.HITS_PER_FILE else ""
            head = (f'<span class="hits-path">{_short_path(p)}</span>'
                    f'<span class="dim">{len(lines)}{more}줄</span>')
            # 파일별 접이 — 300줄이 한 카드에 쏟아지면 폰에서 10,388px 다. 앞
            # HITS_OPEN_FILES 개만 펼치고 나머지는 머리(경로·줄 수)만 보인다.
            cards.append(_fold(f"hf-{slug}-{i}", head, ui.as_written(body), i < HITS_OPEN_FILES, raw=True,
                               keep=f"{repo_key}/{ref}/{p}"))
        # 총계는 **잘렸을 때만** 센다 — 안 잘렸으면 화면이 이미 정확한 수를 쥐고
        # 있어 150ms 디바운스 안에 rg 를 한 번 더 넣을 이유가 없다. 그리고 **잘린
        # 그 검색과 같은 대상**을 세야 한다 — `files` 를 빼면 `ch=` 로 좁힌 검색의
        # 분모가 트리 전체가 되어 화면이 거짓말한다(리뷰 I-1 실측: 101파일 303줄로
        # 좁혔는데 꼬리는 `315줄 · 105파일 중 1–300`).
        total = codecache.count(snap, query, regex=regex, globs=pglobs, glob_ci=scope is not None,
                                case=o["case"], word=o["word"],
                                files=files) if truncated else None
        shown_from = o["off"] + 1
        shown_to = o["off"] + len(hits)
        if total:
            tot = (f'{total[0]:,}줄 · {total[1]:,}파일 중 '
                   f'{shown_from:,}–{shown_to:,} · {res.ms}ms')
        elif truncated:
            # 총계를 못 냈다(rg 부재·타임아웃) — 옛 문구로 떨어진다(fail-soft).
            tot = f'{shown_from:,}–{shown_to:,}줄 표시 — 더 좁혀라 · {res.ms}ms'
        elif o["off"]:
            # 안 잘린 **마지막 장**이다. 여기서 페이지 줄 수만 내면 그게 총계처럼
            # 읽힌다(2페이지 15줄이 '15줄') — 범위를 같이 낸다.
            tot = f'{shown_from:,}–{shown_to:,}줄 · {len(by)}파일 · {res.ms}ms'
        else:
            tot = f'{len(hits)}줄 · {len(by)}파일 · {res.ms}ms'
        # 절 이름은 요약에만 붙는다 — 카드 꼬리는 이미 그 절 안에 있어 제 이름을
        # 다시 말할 이유가 없지만, 머리에서는 절이 여럿이면 어느 절의 수인지 갈린다.
        summary = (f'{ui.esc(titled)} ' if titled else "") + tot
        out.append(f'<div class="card hits">{"".join(cards)}'
                   f'<p class="meta">{tot}</p></div>')
    return "".join(out), truncated, summary


def _hit_text(t, sp, query, regex):
    """히트 한 줄 — 매치 중심으로 자른 뒤 rg 가 준 자리로 마크한다(두 모드 공통).
    `t` 는 `rstrip("\\n")` 만 한 원문이라 `strip()` 을 여기서 하면 안 된다 —
    앞 공백은 `snippet` 이 지우면서 spans 를 함께 옮긴다(R19)."""
    t2, sp2 = codecache.snippet(t, sp)
    return codecache.mark(t2, query, regex, spans=sp2)


def _short_path(p):
    """전체 경로를 보낸다 — 데스크톱은 모듈(main/test)까지 보여야 하고, 폰에서만
    CSS(`.hits-path .phead{display:none}`)가 앞을 숨기고 `…/` 를 붙인다. 마지막
    세 조각이 꼬리(파일명이 살아야 한다)."""
    parts = p.split("/")

    def join(ps):
        # 「/」 뒤 `<wbr>` — 폰에서 파일 이름 글자 중간이 아니라 경로 마디에서 먼저 끊긴다(#760 G4-15)
        return "/<wbr>".join(ui.esc(x) for x in ps)
    if len(parts) <= 3:
        return join(parts)
    return (f'<span class="phead">{join(parts[:-3])}/<wbr></span>'
            f'<span class="ptail">{join(parts[-3:])}</span>')


def _fold(tid, head, content, opened=False, raw=False, keep=""):
    """`raw=True` 면 `head` 를 HTML 로 그대로 쓴다(호출자가 escape 했다) — 파일
    접이 머리의 경로 span 이 그 경우다. 기본은 텍스트로 보고 escape 한다.
    `keep` 은 펼침을 기억할 이름이다(이슈 #20681) — 차례 번호는 질의마다 다른 파일을 가리켜 경로로 짓는다."""
    h = head if raw else ui.esc(head)
    if dr is not None:
        return dr.fold(tid, h, content, open_=opened, attrs=ui.fold_keep(keep) if keep else "")
    return f'<div class="f"><div class="fh">{h}</div><div class="fc">{content}</div></div>'
