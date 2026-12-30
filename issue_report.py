"""issue_report — 이슈에 붙는 결과 리포트 보관·열람(이슈 #24).

세션이 만든 변경 리포트를 메일로만 보내면 받은편지함에서 섞이고, 링크로만 주면
임시 서버(diff-report `serve`)가 내려가는 순간 사라진다. 그래서 리포트 본문을
관제소가 넘겨받아 보관하고, 그 이슈 상세에서 열게 한다 — "이 이슈의 결과가
어디 있나"가 이슈 하나로 닫힌다.

저장은 두 겹이다. **메타는 tracker DB**(`issue_report`), **본문은 파일**
(`REPORTS_DIR/<issue_id>/<rid>.html`). 리포트 한 장이 수십~수백 KB 라(실측
57KB~410KB) DB 에 넣으면 목록 조회가 본문까지 끌고 온다.

본문은 남이 아니라 내가 만든 HTML 이지만 **임의 HTML 을 콘솔과 같은 오리진에
띄우는 것**이라, 서빙 쪽(console)이 CSP 로 스크립트를 막는다. 이 모듈은 저장
경로가 정수 두 개(issue_id·rid)로만 만들어지게 해서 경로 장난을 막는다."""
import html
import io
import json
import os
import posixpath
import re
import shutil
import subprocess
import tarfile
import urllib.parse

import config
import pathrule
import tracker
import wdhome

REPORTS_DIR = os.environ.get("WATCHDOG_REPORTS_DIR",
                             wdhome.path("reports"))

# 보관된 리포트를 낼 때 붙이는 보안 헤더. **상수로 빼 둔 이유가 있다** — 헤더를
# do_GET 안에 인라인으로 두었더니 CSP 를 `default-src *` 로 바꿔도 전체 스위트가
# 초록이었다(리뷰 I1, 변이 실측). 여기 있으면 테스트가 문자열을 직접 잰다.
# 콘솔(`console.REPORT_CSP`·`REPORT_VIEW_HEADERS`)은 같은 이름의 별칭이고, 브리핑 리포트를
# 내는 플러그인도 이것을 쓴다(판 G — 플러그인은 console 을 import 하지 못해 핵심 모듈로 올렸다).
#
# `sandbox` 를 쓰지 않는 이유: 리포트의 '라이브 확인' 링크 이동까지 죽는다.
REPORT_CSP = ("default-src 'none'; style-src 'unsafe-inline'; "
              "img-src data:; font-src data:; form-action 'none'")
REPORT_VIEW_HEADERS = (("X-Content-Type-Options", "nosniff"),
                       ("Content-Security-Policy", REPORT_CSP))


# 업로드 상한. diff-report 실측 최대가 411KB 라 여유를 크게 두되, 무한은 아니다
# (콘솔이 본문을 메모리로 읽는다). console.post_max_bytes 가 이 값을 쓴다.
MAX_REPORT_BYTES = 8 * 1024 * 1024

# diff-report 산출물 식별 마커(이슈 #238) — diff_report.py 가 head 에 박는다.
# 문자열을 바꾸면 그쪽도 함께 바꿔라.
GENERATOR_MARK = b'<meta name="generator" content="diff-report">'

# 판정 한 문장(이슈 #703) — diff_report.py 가 generator 마커 옆에 박는다.
# **문자열을 바꾸면 양쪽을 함께 고쳐라** — GENERATOR_MARK 와 같은 계약이다.
VERDICT_RE = re.compile(
    rb'<meta name="dr-verdict" content="([^"]*)"', re.IGNORECASE)


def extract_verdict(data):
    """리포트 바이트에서 판정 한 문장. 없으면 ''.

    없는 것은 오류가 아니다 — 이 판 이전에 올라간 리포트에는 마커가 없고,
    `--plain` 손수 리포트는 애초에 HTML 이 아니다. 업로드를 막지 않는다."""
    m = VERDICT_RE.search(data or b"")
    if not m:
        return ""
    try:
        return html.unescape(m.group(1).decode("utf-8", "replace")).strip()
    except Exception:  # noqa: BLE001 — 판정을 못 읽는 것이 업로드를 막으면 안 된다
        return ""


# 「당신이 할 일」(이슈 #1478) — diff_report.py 가 dr-verdict 옆에 박는 [라벨, 할 일] 쌍의 JSON 목록.
# **문자열을 바꾸면 양쪽을 함께 고쳐라** — VERDICT_RE 와 같은 계약이다.
NEXT_RE = re.compile(
    rb'<meta name="dr-next" content="([^"]*)"', re.IGNORECASE)


def extract_next(data):
    """리포트 바이트에서 [(라벨, 할 일)] 목록. 없거나 모양이 틀리면 [].

    extract_verdict 와 같이 어떤 입력에도 던지지 않는다 — 할 일을 못 읽는 것이 업로드를 막으면 안 된다.
    할 일이 빈 쌍은 버린다(항목으로 올려 봐야 누를 것이 없다)."""
    m = NEXT_RE.search(data or b"")
    if not m:
        return []
    try:
        raw = json.loads(html.unescape(m.group(1).decode("utf-8", "replace")))
    except Exception:  # noqa: BLE001
        return []
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            continue
        label, text = item
        if not isinstance(label, str) or not isinstance(text, str) or not text.strip():
            continue
        out.append((label.strip(), text.strip()))
    return out

# 거절 안내 — 도구 자리는 관제소 CLI(`config.CLI_BIN` 의 `watchdog diff-report`, 이슈 #1052 규칙)다. claude-home 의
# 옛 자리를 적지 않는다(이슈 #2294 판 A — 관제소가 claude-home 밖으로 나가도 이 안내가 산다).
_HANDMADE_REFUSAL = """도구 산출물이 아니다 — 손글씨 HTML 은 결과 리포트가 아니다(이슈 #238).
결과 리포트는 watchdog:session-report 스킬 절차대로 diff-report 로 만든다:
  {cli_bin}/watchdog diff-report \\
    --repo <저장소> --range '<범위>' --out /tmp/report-<주제>.html \\
    --title "<이슈번호 · 주제>" --verdict "<한 문장>" --verify "<라벨>=<확인방법>"
범위: 머지 전(워크트리)=develop..HEAD · 머지 후(메인 트리)=<머지커밋>^..<머지커밋>
— 머지 큐가 워크트리를 지웠어도 메인 트리에서 머지 커밋 범위로 만들 수 있다.
diff 가 없는 작업(조사·점검·운영 조치)도 --range 없이 --proof 로 만든다. diff-report 를
거치지 않은 손글씨 HTML 만 --plain "<사유>" 로 올린다 — 빈 사유는 거절."""


def gate_handmade(data, reason, title):
    """손글씨 조각 업로드 게이트(이슈 #238) → (ok, title | 거절 메시지).

    08-27 밤부터 세션들이 diff-report 를 건너뛰고 1~5KB 조각을 올려 리포트
    품질이 무너졌다(229·233·234·236·237 실측). 마커 있는 도구 산출물은 그대로,
    없는 HTML 은 사유(--plain)가 있을 때만 통과시키되 **사유를 제목에 박아**
    이슈 카드에서 손글씨임이 보이게 한다 — 조용한 우회가 굳는 것이 이 게이트가
    막는 사고라서, 탈출구는 열어 두되 흔적 없이는 못 지나간다."""
    if GENERATOR_MARK in data:
        return True, title
    if not (reason or "").strip():
        return False, _HANDMADE_REFUSAL.format(cli_bin=config.CLI_BIN)
    reason = reason.strip()
    return True, (f"{title} · 손글씨({reason})" if title
                  else f"손글씨 리포트({reason})")


# ── 「내 PC」 주소로 가는 링크(이슈 #20826) ───────────────────────────────────
# 세션이 작업하는 동안만 띄우는 사본의 주소(127.0.0.1·localhost)는 다른 기기에서 안 열리고, 이슈가 닫히면 관제소 PC
# 에서도 안 열린다. 새 리포트는 올릴 때 거절하고(`loop_links`), 이미 있는 리포트는 열 때 바꿔 보인다
# (`issue_report_view.with_open_links`).
A_OPEN = re.compile(rb'<a\b[^>]*?\bhref=(["\'])(https?://[^"\']+)\1[^>]*>', re.IGNORECASE)


def loop_url(raw):
    """href 바이트(escape 된 것)가 다른 기기에서 안 열리는 「내 PC」 주소면 푼 주소(str), 아니면 ''. 관제소 자신의 주소는
    뺀다 — 관제소를 루프백으로 쓰는 PC 에서는 그것이 여는 주소다."""
    url = html.unescape(raw.decode("utf-8", "replace"))
    try:
        p = urllib.parse.urlsplit(url)
    except ValueError:
        return ""
    if not config.says_here(p.hostname):
        return ""
    try:
        port = p.port or {"http": 80, "https": 443}[p.scheme.lower()]
    except ValueError:              # `:<포트>`·`:8713)에` — 글에서 딴 주소라 포트 자리에 글자가 붙었다. 관제소 주소일 수 없다
        return url
    return "" if config.is_console(p.scheme.lower(), p.hostname, port) else url


def loop_links(data):
    """리포트 본문의 누르는 「내 PC」 주소 목록(나온 순서, 중복 없음)."""
    return list(dict.fromkeys(u for m in A_OPEN.finditer(data or b"") if (u := loop_url(m[2]))))


def check_loop_links(data):
    """올리는 리포트에 「내 PC」 주소로 가는 링크가 있으면 거절 문구, 없으면 ''."""
    bad = loop_links(data)
    if not bad:
        return ""
    return (f"이 PC 에서만 열리는 링크가 {len(bad)}개 있다({', '.join(bad[:2])}). 리포트를 다시 만들어 올려라. "
            "항목표에 사용자가 볼 자리 place 를 적고(\"이슈 목록 => /issues\"), 띄워 둔 자리는 watchdog show 가 찍는 주소로 싣는다")


def _dir(iid):
    return os.path.join(REPORTS_DIR, str(int(iid)))


def path_for(iid, rid):
    """저장 경로. 두 인자를 int() 로 강제하므로 경로 조각이 섞일 수 없다 —
    비정수면 ValueError 로 죽는다(조용한 기본 경로 없음)."""
    return os.path.join(_dir(iid), f"{int(rid)}.html")


def save(conn, iid, title, data, *, commit_sha="", no_change_reason="", at=None, _remote=True, _frozen=None):
    """리포트 한 장 저장 → rid. 이슈가 없으면 None.

    순서는 DB INSERT → 파일 쓰기다. 파일이 먼저면 rid 를 모르고, 파일 쓰기가
    실패했을 때 **행만 남아 목록에 '열 수 없는 리포트'가 뜨는 것**이 더 나쁘므로
    실패하면 행을 지워 되돌린다(부분 상태를 남기지 않는다).

    `commit_sha`·`no_change_reason` 은 요건 리포트 관문(`requirement_gate`)이 통과시킨 값이다.
    `at` 은 리포트의 원래 시각이고 없으면 지금이다(`tracker.add_report` 의 같은 인자, 이슈 #2294 판 B 3.3).

    **서버 먼저(이슈 #2294 판 C 3.5).** 합류한 콘솔의 팀 이슈면(`_remote` 일 때 — 묶음이 있으면 `save_with_bundle`
    이 올리고 여기는 `_remote=False`) 서버에 먼저 올려 서버 번호로 넣는다. 그 뒤 본문 쓰기가 실패하면 행을 지우지
    않는다 — 본문은 서버에 있으니 내려받기 줄을 세우고 rid 를 돌려준다. 못 닿으면 지금 길(개인 번호대의 임시
    리포트)이고 보낼 칸 줄에 그 요청을 얼린다(`_frozen`)."""
    if tracker.get(conn, iid) is None:
        return None
    if _remote:
        ts = tracker.teamsync_for_issue(conn, iid)
        if ts is not None:
            at = at or tracker._now()   # 서버 먼저와 임시 행이 같은 시각 — 다시 보내기가 같은 쿼리가 되게
            rid, _frozen = _server_first(conn, ts, iid, title, data, None, at=at, commit_sha=commit_sha,
                                         no_change_reason=no_change_reason)
            if rid is not None:
                return rid
    # 「당신이 할 일」(이슈 #1478)은 리포트 행과 한 트랜잭션으로 넣는다(`tracker.add_report` 의 `todos`). 옛 리포트는
    # meta 가 없어 아무것도 안 들어간다(소급 파싱은 안 한다).
    nexts = extract_next(data)
    rid = tracker.add_report(conn, iid, title, len(data),
                             verdict=extract_verdict(data),
                             commit_sha=commit_sha, no_change_reason=no_change_reason, todos=nexts, at=at,
                             frozen=_frozen)
    try:
        _write_report(iid, rid, data)
    except OSError:
        tracker.delete_report(conn, iid, rid)
        tracker.drop_report_todos(conn, rid)     # 업로드가 실패했다 — 함께 넣은 할 일도 걷는다
        raise
    return rid


def _write_report(iid, rid, data):
    """본문을 `path_for(iid, rid)` 에 쓴다 — 실패는 OSError."""
    # 리포트 본문엔 소스 diff 가 들어간다 — `~/.watchdog` 의 다른 비밀값
    # (token·ttyd-cred)과 같은 권한(700/600)으로 맞춘다.
    os.makedirs(_dir(iid), mode=0o700, exist_ok=True)
    p = path_for(iid, rid)
    tmp = p + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)          # 원자 교체 — 반쯤 쓰인 파일을 열지 않게


def _server_first(conn, ts, iid, title, data, files, *, at, commit_sha="", no_change_reason=""):
    """팀 이슈 리포트를 서버에 먼저 올린다(묶음이 있으면 tar 한 번) → `(rid, None)` 이면 서버 행을 넣고 본문까지
    썼다(못 쓴 본문은 내려받기 줄), `(None, 얼린 값)` 이면 서버에 못 만들었다 — 부르는 쪽이 임시 리포트로 간다."""
    r, req = ts.send_first(conn, "report", {"issue_id": iid, "title": title, "commit_sha": commit_sha,
                                            "no_change_reason": no_change_reason, "created": at, "html": data,
                                            "files": files or None})
    got = ts.apply_report_created(conn, iid, r.body) if r.ok else None
    if got is None:
        return None, ts.frozen(r, req)
    rid, sha = got
    ok = True
    try:
        _write_report(iid, rid, data)
    except OSError:
        ok = False              # 서버 행은 지울 수 없다 — 본문은 서버에서 받는다(spec 3.3 끝)
    if ok and files:
        try:
            _write_bundle(iid, rid, files)
        except OSError as e:
            # 내려받기 줄이 본문과 함께 서버의 묶음도 되받는다(판 5 결함 2, `teampull._fetch_bundle`). 알림은 그대로 둔다.
            ok = False
            _bundle_lost(iid, rid, e)
    ts.body_written(conn, "report", rid, iid, sha, ok)
    return rid, None


def _bundle_lost(iid, rid, exc):
    """서버 행 리포트의 묶음을 디스크에 못 썼다 — stderr 경고와 `team` 알림 한 건(알림 실패는 삼킨다)."""
    import sys
    msg = f"리포트 {rid} 의 묶음을 디스크에 못 썼다 — 본문만 남았다"
    print(f"[issue_report] #{iid} {msg}: {exc!r}", file=sys.stderr)
    try:
        import notify
        notify.emit_detail("team", msg, body=f"#{iid} 리포트 {rid}", url=f"{config.OPS_SVC_BASE}/issues/{iid}",
                           issue_id=iid, about="", gist=f"리포트 {rid} 의 묶음을 못 썼다 — 본문만 남았다")
    except Exception as e:  # noqa: BLE001 — 알림 실패가 저장을 멈추지 않는다
        print(f"[issue_report] 알림 실패: {e!r}", file=sys.stderr)


def read(conn, iid, rid):
    """본문 바이트. DB 에 그 이슈 소속 행이 있을 때만 읽는다 — 파일 존재만 보고
    읽으면 이슈 경계를 넘는 조회가 가능해진다(`/issues/1/report/<남의 rid>`)."""
    if tracker.get_report(conn, iid, rid) is None:
        return None
    try:
        with open(path_for(iid, rid), "rb") as f:
            return f.read()
    except (OSError, ValueError):
        return None


# ── 시안 묶음(이슈 #1216) ─────────────────────────────────────────────────────
# 리포트 「라이브 확인」의 시안 링크는 잡 임시 폴더를 `http.server` 로 띄운 것이라
# 잡이 지워지면 함께 죽었다. 리포트를 올릴 때 그 폴더를 같이 넘겨받아
# `<rid>.d/` 에 두고 `/issues/<iid>/report/<rid>/a/<경로>` 로 낸다. 리포트 안의 링크는
# `bundle:<경로>` 로 적히고(diff-report `--live "라벨=bundle:proto.html"`), 열람 때
# `with_bundle_links` 가 그 주소로 바꾼다 — 리포트를 만들 때는 rid 를 모르기 때문이다.
#
# 묶음은 **리포트와 같은 자리**(`REPORTS_DIR/<iid>/`)에 둔다. 백업(`state_backup`)의
# `reports` 트리가 하위 디렉터리까지 통째로 담고, 이슈 삭제(`delete_all_files`)도
# 그 디렉터리를 통째로 지우므로 둘 다 따로 등록할 것이 없다.
#
# 상한: 한 묶음 8MiB·파일 200개. 리포트 상한(8MiB)과 같은 값이라 한 번 올리는
# 양이 16MiB 를 못 넘는다. 시안 묶음 실측은 56KB(#1213 의 proto.html·index.html)다.
# 백업은 `reports/` 를 스냅샷마다 통째 복사한다 — 2026-10-20 실측 `reports/` 750MB 에
# 리포트 1,096장이니, 열 장에 한 장꼴로 1MB 묶음이 붙어도 이 트리가 하루 몇 MB 늘
# 뿐이고 하루 2.24GB(`state_backup.KEEP_DAYS` 주석) 추정을 흔들지 않는다. 상한까지 꽉
# 찬 묶음이 매일 붙는 쓰임이 생기면 그때 다시 재라.
MAX_BUNDLE_BYTES = 8 * 1024 * 1024
MAX_BUNDLE_FILES = 200
BUNDLE_SCHEME = "bundle:"


def max_upload_bytes():
    """업로드 한 번의 상한(콘솔 `POST_ROUTES` 가 부를 때 읽는다) — 리포트 + 묶음 + tar 머리
    (멤버당 512B 두 장, PAX 확장 머리 포함)의 넉넉한 몫. **상수로 얼리지 마라** — 두 상수를
    바꿨을 때(테스트 monkeypatch 포함) 413 문턱이 따라가야 한다(test_routes). 평문 리포트는
    이 문턱 안에서 `handle_upload` 가 `MAX_REPORT_BYTES` 로 다시 잰다."""
    return MAX_REPORT_BYTES + MAX_BUNDLE_BYTES + 1024 * 1024
# 업로드 한 벌(리포트 + 묶음)을 싣는 tar 의 이름 — 리포트는 `report.html`, 묶음은
# `a/<경로>` 다. 형식을 바꾸면 `bin/issue-report` 의 `pack_upload` 도 함께 바꿔라
# (같은 모듈 함수라 한 군데다).
TAR_CTYPE = "application/x-tar"
_TAR_REPORT = "report.html"
_TAR_ASSET = "a/"
# 리포트 본문 안 묶음 링크. diff-report 는 `html.escape` 한 href 로 적는다.
_BUNDLE_HREF = re.compile(rb'href="bundle:([^"]*)"')


def bundle_dir(iid, rid):
    """묶음 디렉터리. `path_for` 와 같은 이유로 둘 다 int() 다."""
    return os.path.join(_dir(iid), f"{int(rid)}.d")


def bundle_rel(rel):
    """묶음 안 상대 경로를 정규형으로 → 문자열. 어긋나면 ValueError.

    `pathrule.norm_path` 와 같은 규칙(`..`·절대·NUL·비정규형 거절)에 **타입 표**
    (`pathrule.PREVIEW_TYPES`)를 더한다. 표 밖 확장자는 받지도 내지도 않는다 —
    미리보기와 같은 이유(자동 발화 표면을 넓힐 뿐 값이 없다)다."""
    try:
        p = pathrule.norm_path(rel)
    except pathrule.NotFound as e:
        raise ValueError(str(e)) from None
    if not p or p.endswith("/"):
        raise ValueError(f"파일 경로가 아니다: {rel!r}")
    if pathrule.PREVIEW_TYPES.get(pathrule._ext(p)) is None:
        raise ValueError(f"묶음에 못 싣는 형식이다: {p}")
    return p


def bundle_links(data):
    """리포트 본문이 가리키는 묶음 경로 목록(나온 순서, 중복 없음).
    href 는 html.escape 된 글이라 `&amp;` 를 되돌린다."""
    out = []
    for m in _BUNDLE_HREF.finditer(data or b""):
        rel = html.unescape(m.group(1).decode("utf-8", "replace"))
        if rel not in out:
            out.append(rel)
    return out


def check_bundle_links(data, names):
    """리포트의 `bundle:` 링크가 모두 묶음 안에 있는가 → 거절 문구('' 이면 통과).
    묶음 없이 올린 리포트에 링크가 있으면 그 링크는 처음부터 죽은 것이다."""
    links = bundle_links(data)
    if not links:
        return ""
    if not names:
        return ("리포트에 시안 묶음 링크가 있는데 묶음이 없다 — "
                f"--assets <폴더> 를 함께 줘라: {', '.join(links[:5])}")
    missing = [r for r in links if r not in names]
    if missing:
        return f"묶음에 없는 링크: {', '.join(missing[:5])}"
    return ""


def collect_bundle(folder):
    """폴더 → {상대경로: 바이트}. 어긋나면 ValueError(사람이 읽을 이유 하나).

    심링크는 거절한다 — 따라가면 폴더 밖 파일(토큰 등)이 묶음에 실려 관제소로
    나간다. `.` 으로 시작하는 이름(`.git`·`.DS_Store`)은 건너뛴다."""
    folder = os.path.abspath(os.path.expanduser(folder))
    if not os.path.isdir(folder):
        raise ValueError(f"폴더가 아니다: {folder}")
    files, total, bad = {}, 0, []
    for root, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for d in dirs:
            if os.path.islink(os.path.join(root, d)):
                bad.append(os.path.relpath(os.path.join(root, d), folder) + " (심링크)")
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
        for n in sorted(names):
            if n.startswith("."):
                continue
            full = os.path.join(root, n)
            rel = os.path.relpath(full, folder).replace(os.sep, "/")
            if os.path.islink(full) or not os.path.isfile(full):
                bad.append(rel + " (심링크·특수 파일)")
                continue
            try:
                rel = bundle_rel(rel)
            except ValueError as e:
                bad.append(str(e))
                continue
            # 읽기 **전에** 잰다 — 엉뚱한 폴더(node_modules 가 든 저장소)를 주면 다 읽기 전에 멈춘다.
            total += os.path.getsize(full)
            if total > MAX_BUNDLE_BYTES or len(files) >= MAX_BUNDLE_FILES:
                raise ValueError(f"묶음이 상한을 넘는다({MAX_BUNDLE_BYTES // 1024}KB·"
                                 f"파일 {MAX_BUNDLE_FILES}개) — 시안 폴더만 줘라")
            with open(full, "rb") as f:
                files[rel] = f.read()
    if bad:
        raise ValueError("묶음에 못 싣는다 — " + " · ".join(bad[:5]))
    _check_bundle_size(files, total)
    return files


def _check_bundle_size(files, total):
    if not files:
        raise ValueError("빈 묶음이다")
    if len(files) > MAX_BUNDLE_FILES:
        raise ValueError(f"묶음 파일이 너무 많다: {len(files)} > {MAX_BUNDLE_FILES}")
    if total > MAX_BUNDLE_BYTES:
        raise ValueError(f"묶음이 상한을 넘는다: {total // 1024}KB > "
                         f"{MAX_BUNDLE_BYTES // 1024}KB")


def pack_upload(report, files):
    """리포트 + 묶음 → 업로드 본문(tar 바이트). `unpack_upload` 의 짝."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for name, data in [(_TAR_REPORT, report)] + [
                (_TAR_ASSET + rel, b) for rel, b in sorted(files.items())]:
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            ti.mode = 0o600
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def unpack_upload(data):
    """업로드 tar → (리포트 바이트, {상대경로: 바이트}). 어긋나면 ValueError.

    **아무것도 디스크에 풀지 않는다** — 멤버를 하나씩 메모리로 읽으며 이름을
    `bundle_rel` 로 다시 잰다. `extractall` 을 쓰지 않는 이유가 그것이다(경로 탈출·
    심링크·장치 파일이 tar 의 고전 함정이다). 정규 파일이 아닌 멤버는 거절한다."""
    report, files = _read_tar(data, with_report=True)
    if report is None:
        raise ValueError("tar 에 report.html 이 없다")
    return report, files


def unpack_bundle(data):
    """묶음만 든 tar(서버 `GET /reports/<rid>/bundle`, `a/<경로>` 멤버) → {상대경로: 바이트}. 어긋나면 ValueError.

    팀 받기가 다른 PC 에서 올린 리포트의 묶음을 풀 때 쓴다(이슈 #2294 판 5 결함 2) — `unpack_upload` 와 같은 검사
    (정규형 경로·타입 표·정규 파일만·상한·파일/디렉터리 겹침)를 같은 한 벌로 지나고, `report.html` 멤버는 모르는 멤버로
    거절한다."""
    _report, files = _read_tar(data, with_report=False)
    return files


def _read_tar(data, *, with_report):
    """`unpack_upload`·`unpack_bundle` 의 한 벌 — (리포트 바이트 또는 None, {상대경로: 바이트}). `with_report` 가 거짓이면
    `report.html` 도 모르는 멤버다."""
    report, files, total = None, {}, 0
    try:
        tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:")
    except tarfile.TarError as e:
        raise ValueError(f"tar 가 아니다: {e}") from None
    with tf:
        for m in tf:
            if not m.isreg():
                raise ValueError(f"정규 파일이 아닌 멤버: {m.name[:60]}")
            if with_report and m.name == _TAR_REPORT:
                if report is not None or m.size > MAX_REPORT_BYTES:
                    raise ValueError("report.html 이 둘이거나 상한을 넘는다")
                report = tf.extractfile(m).read()
                continue
            if not m.name.startswith(_TAR_ASSET):
                raise ValueError(f"모르는 멤버: {m.name[:60]}")
            rel = bundle_rel(m.name[len(_TAR_ASSET):])
            if rel in files:
                raise ValueError(f"겹치는 멤버: {rel}")
            # 읽기 **전에** 잰다 — 상한 밖 멤버를 메모리로 끌어오지 않게.
            total += m.size
            if total > MAX_BUNDLE_BYTES or len(files) >= MAX_BUNDLE_FILES:
                raise ValueError(f"묶음이 상한을 넘는다({MAX_BUNDLE_BYTES // 1024}KB·"
                                 f"파일 {MAX_BUNDLE_FILES}개)")
            files[rel] = tf.extractfile(m).read()
    if with_report and report is None:
        return None, files
    # 파일과 디렉터리 이름이 겹치면(`x.html` 과 `x.html/y.css`) 쓰기에서 500 이 난다 — 여기서 400 으로.
    for rel in files:
        parts = rel.split("/")
        for i in range(1, len(parts)):
            if "/".join(parts[:i]) in files:
                raise ValueError(f"파일과 디렉터리 이름이 겹친다: {'/'.join(parts[:i])}")
    _check_bundle_size(files, total)
    return report, files


def _write_bundle(iid, rid, files):
    """묶음을 임시 디렉터리에 다 쓴 뒤 한 번에 이름을 바꾼다 — 반쯤 쓰인 묶음이
    열람 경로에 서지 않게. 권한은 리포트 본문과 같다(700/600)."""
    final = bundle_dir(iid, rid)
    tmp = final + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, mode=0o700)
    try:
        for rel, data in files.items():
            p = os.path.join(tmp, *rel.split("/"))
            os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
            with open(p, "wb") as f:
                f.write(data)
            os.chmod(p, 0o600)
        os.replace(tmp, final)
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def save_with_bundle(conn, iid, title, data, files, *, at=None, **meta):
    """리포트 + 묶음 저장 → rid. 묶음 쓰기가 깨지면 리포트도 지운다 — 링크가
    죽은 리포트가 성공 URL 과 함께 남는 것이 `save` 가 막는 그 부분 상태다.
    `meta` 는 `save` 의 키워드(`commit_sha`·`no_change_reason`) 그대로고 `at` 은 `save` 의 같은 인자다.

    합류한 콘솔의 팀 이슈에 묶음이 있으면 `pack_upload` 의 tar 로 서버에 한 번 올린다(이슈 #2294 판 C 3.5). 서버 행이면
    본문·묶음 쓰기가 실패해도 지우지 않고 내려받기 줄을 세운다. 안의 `save` 는 서버를 다시 부르지 않는다."""
    if not files:
        return save(conn, iid, title, data, at=at, **meta)
    if tracker.get(conn, iid) is None:
        return None
    frozen = None
    ts = tracker.teamsync_for_issue(conn, iid)
    if ts is not None:
        at = at or tracker._now()
        rid, frozen = _server_first(conn, ts, iid, title, data, files, at=at, **meta)
        if rid is not None:
            return rid
    rid = save(conn, iid, title, data, at=at, _remote=False, _frozen=frozen, **meta)
    if rid is None:
        return rid
    try:
        _write_bundle(iid, rid, files)
    except OSError:
        delete(conn, iid, rid)
        # 업로드 자체가 실패했으니 막 넣은 할 일도 걷는다 — 세션이 다시 올리면 같은 줄이 두 번 남는다(이슈 #1478).
        tracker.drop_report_todos(conn, rid)
        raise
    return rid


def read_asset(conn, iid, rid, rel):
    """묶음 파일 → (바이트, content-type). 없거나 어긋나면 None.

    `read` 와 같이 **행이 그 이슈 소속일 때만** 읽는다. 경로는 `bundle_rel` 로
    정규형·타입 표를 재고, 실체 경로가 묶음 디렉터리 밖이면(심링크) 거절한다 —
    `preview._confined_full` 과 같은 realpath 가둠이다."""
    if tracker.get_report(conn, iid, rid) is None:
        return None
    try:
        rel = bundle_rel(rel)
        root = os.path.realpath(bundle_dir(iid, rid))
    except ValueError:
        return None
    full = os.path.join(root, *rel.split("/"))
    if not os.path.realpath(full).startswith(root + os.sep):
        return None
    try:
        if os.path.getsize(full) > MAX_BUNDLE_BYTES:
            return None
        with open(full, "rb") as f:
            return f.read(), pathrule.PREVIEW_TYPES[pathrule._ext(rel)]
    except OSError:
        return None


def delete(conn, iid, rid):
    """행 + 파일. 파일이 이미 없어도 행은 지운다(고아 행을 남기지 않는다).

    **행을 먼저 지운다.** 파일부터 지우면 그 다음 DB 쓰기가 실패했을 때(writer
    셋이 붙는 DB 라 `database is locked` 가 실재한다) 파일 없는 행이 남아 카드에
    링크가 계속 뜨고 누르면 404 다 — `save` 가 롤백까지 넣어 막은 바로 그
    상태다(리뷰 I3). 순서를 뒤집으면 실패 시 남는 것은 화면에 안 보이는 고아
    파일이고, 그건 delete_all_files 가 이미 '삼켜도 되는 것'으로 다루는 쪽이다."""
    tracker.refuse_team_locked(conn, "issue_report", iid, rid)   # 팀 이슈의 서버에 간 행(이슈 #2294 판 C 3.3)
    if tracker.get_report(conn, iid, rid) is None:
        return False
    tracker.delete_report(conn, iid, rid)
    try:
        os.remove(path_for(iid, rid))
    except (OSError, ValueError):
        pass
    shutil.rmtree(bundle_dir(iid, rid), ignore_errors=True)
    return True


def delete_all_files(iid):
    """이슈 삭제에 딸려 오는 정리 — 파일만 지운다(행은 이슈와 함께 tracker 가
    지운다). 실패는 삼킨다: 이슈 삭제는 이미 끝났고, 남은 파일은 디스크만
    차지할 뿐 화면에 나타나지 않는다."""
    try:
        shutil.rmtree(_dir(iid))
    except (OSError, ValueError):
        pass


# 요건 리포트 관문(요건 줄 9단계, 이슈 #1556) — 요건에 속한 이슈의 리포트는 받는 사람 점검 결과와 그 커밋을 싣거나,
# 보이는 변화가 없다는 이유를 적어야 올라간다. 점검 결과는 형식만 본다(`requirement.check_result` — 물음이 원자료와
# 맞는지는 대조하지 않는다). 서버는 커밋을 꼴만 본다(관제소가 그 저장소를 다 갖고 있지 않다) — 저장소에 있는지는
# 올리는 쪽 CLI 가 `resolve_commit` 으로 재고 40자로 풀어 보낸다(이슈 #1822).
COMMIT_RE = re.compile(r"[0-9a-f]{7,40}")
# 저장소를 모를 때 마지막으로 찾아보는 자리 — 요건 리포트 대부분이 EdgeSquare 커밋을 싣는다.
EDGESQUARE_MAIN = os.path.expanduser("~/git/EdgeSquare")


def commit_repos(explicit="", cwd="", assets=""):
    """`--commit` 을 찾아볼 저장소 후보(순서대로, 중복 없이). `--repo` 를 줬으면 그 하나뿐이다 — 준 저장소에
    없는 커밋을 다른 저장소에서 찾아 받으면 비교 기준이 엉뚱한 저장소를 가리킨다. 안 줬으면 지금 자리, `--assets`
    폴더, EdgeSquare 메인 체크아웃 순이다(git 저장소가 아닌 자리는 `resolve_commit` 이 건너뛴다)."""
    if explicit:
        return [explicit]
    out = []
    for p in (cwd, assets, EDGESQUARE_MAIN):
        if p and p not in out:
            out.append(p)
    return out


def resolve_commit(sha, repos):
    """`sha` 를 `repos` 에서 차례로 찾아 `(40자 sha, 찾은 저장소, "")` 또는 `("", "", 거절문)` 을 낸다.

    16진 7~40자가 아니면 git 에 묻지 않고 거절한다 — `HEAD`·브랜치 이름도 `rev-parse` 는 풀지만 그건 올리는
    순간의 값이라 기록이 되지 못한다. 대문자는 소문자로 받는다(서버 `COMMIT_RE` 가 소문자만 받는다)."""
    want = (sha or "").strip().lower()
    if not COMMIT_RE.fullmatch(want):
        return "", "", (f"--commit {sha[:20]!r} 이 커밋 해시(16진 7~40자)가 아니다 — "
                        "고칠 명령: --commit \"$(git -C <워크트리> rev-parse HEAD)\"")
    tried = []
    for repo in repos:
        if not os.path.isdir(repo):
            continue
        r = subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "--quiet", want + "^{commit}"],
                           capture_output=True, text=True)
        if r.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", r.stdout.strip()):
            return r.stdout.strip(), repo, ""
        # git 저장소가 아닌 자리는 후보로 치지 않는다(거절문에 안 싣는다)
        top = subprocess.run(["git", "-C", repo, "rev-parse", "--git-dir"], capture_output=True, text=True)
        if top.returncode == 0:
            tried.append(repo)
    where = ", ".join(tried) if tried else "(찾아본 git 저장소 없음)"
    return "", "", (f"--commit {want} 이 저장소에 없다(찾아본 곳: {where}) — 짧은 sha 를 손으로 옮기다 틀리면 "
                    "이렇게 된다. 고칠 명령: --commit \"$(git -C <리포트를 만든 워크트리> rev-parse HEAD)\" "
                    "· 다른 저장소의 커밋이면 --repo <그 저장소> 를 더한다")
