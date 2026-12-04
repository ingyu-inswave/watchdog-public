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
import sqlite3
import subprocess
import sys
import tarfile
import urllib.parse

import codeview
import config
import requirement
import tracker
import ui
from config import OPS_SVC_BASE

REPORTS_DIR = os.environ.get("WATCHDOG_REPORTS_DIR",
                             os.path.expanduser("~/.watchdog/reports"))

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


def report_view_headers(nonce):
    """리포트 **열람** 응답 헤더(이슈 #1132) — `REPORT_CSP` 에 nonce 하나만 연다. 열람 창에 얹는
    화면 마킹(`ui.mark_float`)의 스크립트가 그 nonce 를 들고, 리포트 본문의 스크립트는 nonce 를 몰라
    계속 막힌다. `connect-src 'self'` 는 마킹의 담기·알약(`/inbox/mark`) 몫이다.
    **script-src 에 'unsafe-inline'·'self' 를 넣지 마라** — 본문이 콘솔 토큰을 긁는 길이 다시 열린다.
    내려받기(`?dl=1`)는 저장본 그대로라 스크립트가 없고 `REPORT_VIEW_HEADERS` 를 그대로 쓴다."""
    # base-uri 'none' — 본문의 `<base href>` 가 마킹의 상대 주소(/inbox/…)를 딴 데로 돌리지 못하게. 저장 리포트
    # 1034건에 `<base` 는 0건이라(2026-10-16 실측) 본문 링크가 깨질 일이 없다.
    csp = f"{REPORT_CSP}; script-src 'nonce-{nonce}'; connect-src 'self'; base-uri 'none'"
    return (("X-Content-Type-Options", "nosniff"),
            ("Content-Security-Policy", csp))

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


def _dir(iid):
    return os.path.join(REPORTS_DIR, str(int(iid)))


def path_for(iid, rid):
    """저장 경로. 두 인자를 int() 로 강제하므로 경로 조각이 섞일 수 없다 —
    비정수면 ValueError 로 죽는다(조용한 기본 경로 없음)."""
    return os.path.join(_dir(iid), f"{int(rid)}.html")


def save(conn, iid, title, data, *, commit_sha="", no_change_reason=""):
    """리포트 한 장 저장 → rid. 이슈가 없으면 None.

    순서는 DB INSERT → 파일 쓰기다. 파일이 먼저면 rid 를 모르고, 파일 쓰기가
    실패했을 때 **행만 남아 목록에 '열 수 없는 리포트'가 뜨는 것**이 더 나쁘므로
    실패하면 행을 지워 되돌린다(부분 상태를 남기지 않는다).

    `commit_sha`·`no_change_reason` 은 요건 리포트 관문(`requirement_gate`)이 통과시킨 값이다."""
    if tracker.get(conn, iid) is None:
        return None
    # 「당신이 할 일」(이슈 #1478)은 리포트 행과 한 트랜잭션으로 넣는다(`tracker.add_report` 의 `todos`). 옛 리포트는
    # meta 가 없어 아무것도 안 들어간다(소급 파싱은 안 한다). 팀 모드에는 할 일 화면이 없어 넣지 않는다 — 주인 없는
    # 행은 아무도 못 지우고 쌓이기만 한다.
    nexts = [] if config.is_team() else extract_next(data)
    rid = tracker.add_report(conn, iid, title, len(data),
                             verdict=extract_verdict(data),
                             commit_sha=commit_sha, no_change_reason=no_change_reason, todos=nexts)
    try:
        # 리포트 본문엔 소스 diff 가 들어간다 — `~/.watchdog` 의 다른 비밀값
        # (token·ttyd-cred)과 같은 권한(700/600)으로 맞춘다.
        os.makedirs(_dir(iid), mode=0o700, exist_ok=True)
        p = path_for(iid, rid)
        tmp = p + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)          # 원자 교체 — 반쯤 쓰인 파일을 열지 않게
    except OSError:
        tracker.delete_report(conn, iid, rid)
        tracker.drop_report_todos(conn, rid)     # 업로드가 실패했다 — 함께 넣은 할 일도 걷는다
        raise
    return rid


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

    `codeview.norm_path` 와 같은 규칙(`..`·절대·NUL·비정규형 거절)에 **타입 표**
    (`codeview.PREVIEW_TYPES`)를 더한다. 표 밖 확장자는 받지도 내지도 않는다 —
    미리보기와 같은 이유(자동 발화 표면을 넓힐 뿐 값이 없다)다."""
    try:
        p = codeview.norm_path(rel)
    except codeview.NotFound as e:
        raise ValueError(str(e)) from None
    if not p or p.endswith("/"):
        raise ValueError(f"파일 경로가 아니다: {rel!r}")
    if codeview.PREVIEW_TYPES.get(codeview._ext(p)) is None:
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
    report, files, total = None, {}, 0
    try:
        tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:")
    except tarfile.TarError as e:
        raise ValueError(f"tar 가 아니다: {e}") from None
    with tf:
        for m in tf:
            if not m.isreg():
                raise ValueError(f"정규 파일이 아닌 멤버: {m.name[:60]}")
            if m.name == _TAR_REPORT:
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
    if report is None:
        raise ValueError("tar 에 report.html 이 없다")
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


def save_with_bundle(conn, iid, title, data, files, **meta):
    """리포트 + 묶음 저장 → rid. 묶음 쓰기가 깨지면 리포트도 지운다 — 링크가
    죽은 리포트가 성공 URL 과 함께 남는 것이 `save` 가 막는 그 부분 상태다.
    `meta` 는 `save` 의 키워드(`commit_sha`·`no_change_reason`) 그대로다."""
    rid = save(conn, iid, title, data, **meta)
    if rid is None or not files:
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
            return f.read(), codeview.PREVIEW_TYPES[codeview._ext(rel)]
    except OSError:
        return None


def asset_url(iid, rid, rel=""):
    """묶음 파일 주소(콘솔 접두 포함). 경로 조각은 percent-encode 한다."""
    return (f"{ui.base()}/issues/{int(iid)}/report/{int(rid)}/a/"
            + urllib.parse.quote(rel))


def with_bundle_links(iid, rid, data):
    """열람 응답에서 `href="bundle:<경로>"` 를 묶음 주소로 바꾼다. 저장본은 그대로다
    (`?dl=1` 로 받은 파일엔 `bundle:` 가 남는다 — 관제소 밖에서는 묶음이 없다)."""
    if b'href="bundle:' not in data:
        return data
    base = asset_url(iid, rid).encode("utf-8")
    return _BUNDLE_HREF.sub(
        lambda m: b'href="' + base + urllib.parse.quote(
            html.unescape(m.group(1).decode("utf-8", "replace"))).encode() + b'"',
        data)


def delete(conn, iid, rid):
    """행 + 파일. 파일이 이미 없어도 행은 지운다(고아 행을 남기지 않는다).

    **행을 먼저 지운다.** 파일부터 지우면 그 다음 DB 쓰기가 실패했을 때(writer
    셋이 붙는 DB 라 `database is locked` 가 실재한다) 파일 없는 행이 남아 카드에
    링크가 계속 뜨고 누르면 404 다 — `save` 가 롤백까지 넣어 막은 바로 그
    상태다(리뷰 I3). 순서를 뒤집으면 실패 시 남는 것은 화면에 안 보이는 고아
    파일이고, 그건 delete_all_files 가 이미 '삼켜도 되는 것'으로 다루는 쪽이다."""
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
# 거절 이유 한 조각의 글자 수 — 거절문 전체가 300자 안이어야 CLI 의 `body[:300]` 에서 안 잘린다.
_GATE_WHY_CHARS = 90


def requirement_gate(row, files, commit, no_change, had_check=False):
    """요건 리포트 관문 → `(거절문, 저장할 커밋, 저장할 이유)`. 거절문이 비면 통과다(설계 6.7).

    이슈가 어느 요건에도 안 속하면 지금과 똑같이 통과한다(둘 다 빈 값으로 저장). 요건 이슈는 셋 중 하나로 지난다.
    ① 그 이슈에 점검이 있었고(`had_check` — `handle_upload` 가 `requirement.check_rounds` 로 재서 넘긴다) `commit` 이
    커밋 해시면 커밋을 저장한다. ② 묶음 뿌리의 `CHECK_FILE` 이 형식에 맞고 `commit` 이 커밋 해시면 커밋을 저장한다 —
    배포 전에 뜬 세션이 옛 절차로 올리는 길이라 남긴다(지우면 그 세션의 업로드가 거절된다). ③ 비지 않은 이유가 있으면
    이유를 저장한다. 셋 다 아니면 한 줄 거절문을 낸다 — 점검이 있었으면 커밋 문제, 없었으면 `req-check record` 를
    먼저 안내한다. 둘 다 `--no-visible-change` 길을 함께 적는다."""
    rid = requirement.req_of(row)
    if rid is None:
        return "", "", ""
    commit = commit or ""
    check = (files or {}).get(requirement.CHECK_FILE)
    check_why = (requirement.check_result(check) if check is not None
                 else "이 이슈에 받는 사람 점검 기록이 없다")
    checked = had_check or (check is not None and not check_why)
    if checked:
        if COMMIT_RE.fullmatch(commit):
            return "", commit, ""
        why = (f"--commit {commit[:20]!r} 이 커밋 해시(16진 소문자 7~40자)가 아니다" if commit
               else "--commit 이 없다")
    else:
        why = check_why
    reason = " ".join((no_change or "").split())
    if reason:
        return "", "", reason
    why = why if len(why) <= _GATE_WHY_CHARS else why[:_GATE_WHY_CHARS - 1] + "…"
    iid = int(row["id"])
    skip = f" · 보이는 변화가 없으면 issue-report {iid} <파일> --no-visible-change \"<이유>\""
    if checked:
        return (f"요건 #{rid} 의 리포트라 커밋이 있어야 한다({why}). "
                f"고칠 명령: issue-report {iid} <파일> --commit \"$(git -C <워크트리> rev-parse HEAD)\"" + skip), "", ""
    return (f"요건 #{rid} 의 리포트라 받는 사람 점검이 있어야 한다({why}). "
            f"고칠 명령: req-check record {iid} <점검 결과 파일> 뒤 issue-report {iid} <파일> --commit <sha>"
            + skip), "", ""


def handle_upload(iid, title, data, ctype="", *, commit="", no_change=""):
    """`POST /issues/<id>/report` — (code, 평문 본문).

    이 라우트만 **폼이 아니라 raw 본문**을 받는다(HTML 파일 그대로). 이유는
    크기다: urlencoded 로 싸면 UTF-8 한글이 percent-encoding 으로 약 3배 부풀어
    수백 KB 리포트가 상한을 넘고, 그 절단은 조용하다. 응답도 HTML 이 아니라
    **리포트 URL 한 줄**이다 — 부르는 쪽이 사람이 아니라 CLI(`bin/issue-report`)라
    그 값이 곧 사용자에게 건넬 링크가 된다.

    빈 본문은 400 — 만들다 만 파일을 올려 놓고 '붙였다'로 읽히면 안 된다.

    `ctype` 이 `TAR_CTYPE` 이면 본문은 리포트 + 시안 묶음 한 벌이다(이슈 #1216,
    `bin/issue-report --assets`). 한 요청으로 받는 이유는 원자성이다 — 리포트를 먼저
    올리고 묶음을 따로 올리면 둘째가 실패했을 때 죽은 링크를 든 리포트가 남는다.
    묶음 링크(`bundle:`)가 묶음에 없으면 어느 쪽이든 400 이다.

    요건에 속한 이슈면 저장 앞에서 `requirement_gate` 를 지난다(쿼리 `?commit=`·`?no_change=`). 그 이슈에 점검이
    있었는지(`requirement.check_rounds`)는 행을 읽은 연결로 재서 넘긴다. 이유로 지나면 이슈 로그에
    `[점검 생략] <이유>` 한 줄을 남긴다."""
    if not data:
        return 400, "empty body"
    files = {}
    if (ctype or "").split(";")[0].strip().lower() == TAR_CTYPE:
        try:
            data, files = unpack_upload(data)
        except ValueError as e:
            return 400, f"묶음 거절: {e}"
        if not data:
            return 400, "empty body"
    # 라우트 문턱(`max_upload_bytes`)은 묶음 몫까지 넉넉하다 — 리포트 본문 상한은 여기서 다시 잰다.
    if len(data) > MAX_REPORT_BYTES:
        return 413, (f"리포트가 상한을 넘는다: {len(data) // 1024}KB > "
                     f"{MAX_REPORT_BYTES // 1024}KB")
    why = check_bundle_links(data, files)
    if why:
        return 400, why
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, f"없는 이슈: #{iid}"
            had_check = requirement.req_of(row) is not None and requirement.check_rounds(conn, iid) > 0
            why, commit_sha, reason = requirement_gate(row, files, commit, no_change, had_check)
            if why:
                return 400, why
            rid = save_with_bundle(conn, iid, title, data, files,
                                   commit_sha=commit_sha, no_change_reason=reason)
            if rid is not None and reason:
                # 리포트는 이미 커밋됐다 — 로그 한 줄 실패로 500 을 내면 세션이 다시 올려 리포트가 둘이 된다.
                try:
                    tracker.add_log(conn, iid, f"[점검 생략] {reason}")
                except sqlite3.Error as e:
                    print(f"issue_report: #{iid} 리포트 {rid} 의 [점검 생략] 로그 실패: {e}", file=sys.stderr)
        finally:
            conn.close()
    except (OSError, sqlite3.Error) as e:
        return 500, f"저장 실패: {e or e.__class__.__name__}"
    if rid is None:
        return 404, f"없는 이슈: #{iid}"
    return 200, f"{OPS_SVC_BASE}/issues/{int(iid)}/report/{rid}"


# 열람 응답 앞에 얹는 복귀 바(이슈 #240 E3-5, #189 1항) — 리포트는 한 화면을
# 통째로 차지해 "어느 이슈의 몇 번째 결과인가"와 돌아갈 길이 없었다. 저장본은
# 손대지 않는다: 응답을 만들 때 `<body>` 바로 뒤에 끼워 넣을 뿐이라 `?dl=1`
# 로 받는 파일·디스크의 바이트는 그대로다(test: 바를 빼면 저장본과 동일).
# CSP 가 `style-src 'unsafe-inline'` 만 열어 두므로 **인라인** 스타일만 산다 —
# style 속성과 바에 딸린 `<style>` 조각(아래 _BAR_CSS)이다. 외부 CSS·스크립트는
# 못 싣는다. 바가 제 규칙을 걸 때도 클래스가 아니라 `data-issue-bar` 속성으로
# 고른다: 리포트 CSS 의 클래스와 부딪히면 서로를 조용히 덮는다.
_BAR_STYLE = ("position:sticky;top:0;z-index:2147483000;display:flex;gap:8px;"
              "align-items:center;flex-wrap:wrap;padding:7px 12px;"
              "background:#1f2430;color:#e7e9ee;border-bottom:1px solid #3a4152;"
              "font-size:13px;line-height:1.4;font-family:-apple-system,"
              "BlinkMacSystemFont,'Segoe UI',Roboto,'Noto Sans KR',sans-serif")
_BAR_LINK_STYLE = ("margin-left:auto;color:#9ec1ff;text-decoration:none;"
                   "font-weight:650;white-space:nowrap;padding:6px 0")
# 폰에선 한 줄(#760 G2-15) — 이슈 제목 두 줄 + 회차 줄로 바가 90px(폰 화면의 11%)을
# 잡고 스크롤 내내 따라왔다. 좁은 폭에서만 줄바꿈을 막고 두 제목을 말줄임한다 —
# 데스크톱은 폭이 넉넉해 전문을 그대로 둔다. 바의 flex-wrap 은 style 속성이라
# 특이도로는 못 이긴다(그래서 !important). 리포트 본문의 「← 관제소 이슈」(p.back)는
# 바의 「→ 관제소 이슈로」와 목적지가 같으면 열람에서는 숨긴다(`view_bar` 가 이슈
# 번호로 고른다) — 바가 안 붙는 내려받은 파일에서는 그대로 보인다. **같을 때만**
# 숨긴다: 저장 리포트 407장 중 8장은 다른 이슈로 돌아가고(2026-09-25 실측), 업로드된
# 남의 리포트도 제 뜻으로 p.back 을 쓸 수 있다. 꺾쇠(`>` 자식 결합자)는 쓰지 않는다:
# 바 전체의 꺾쇠 짝을 재는 그물(test_issue240_ux_alpha E3-5)이 있다.
_BAR_CSS = ("@media (max-width:640px){"
            "[data-issue-bar]{flex-wrap:nowrap!important}"
            "[data-issue-bar] b,[data-issue-bar] span{min-width:0;overflow:hidden;"
            "text-overflow:ellipsis;white-space:nowrap}}")
_BODY_OPEN = re.compile(rb"<body\b[^>]*>", re.IGNORECASE)
# 머리 요소만 이어진 앞머리. `<body>` 없이 머리 요소 뒤에 곧장 본문이 오는 문서
# (야간·낡음·브리핑 리포트 템플릿이 그 꼴이다)에서 파서가 body 를 여는 자리다 —
# 그 앞(doctype 앞)에 끼우면 quirks 모드로 떨어지고, 머리 가운데 끼우면 머리가 둘로
# 갈린다. 머리 요소가 하나도 없으면 길이 0 이라 종전처럼 맨 앞이다. 앞의 BOM, 어디든
# 선 주석, 머리의 `<script>` 도 건넌다 — 거기서 멈추면 doctype 앞이나 머리 가운데에
# 끼우고, 그 뒤에 선 viewport 를 못 봐 한 벌을 더 끼운다(#760 리뷰 1라운드 Minor).
_HEAD_RUN = re.compile(
    rb"\A(?:\xef\xbb\xbf)?\s*(?:<!--.*?-->\s*)*(?:<!doctype\b[^>]*>\s*)?"
    rb"(?:<!--.*?-->\s*)*(?:<html\b[^>]*>\s*)?(?:<head\b[^>]*>\s*)?"
    rb"(?:(?:<meta\b[^>]*>|<link\b[^>]*>|<base\b[^>]*>|<!--.*?-->"
    rb"|<title\b[^>]*>.*?</title>|<style\b[^>]*>.*?</style>"
    rb"|<script\b[^>]*>.*?</script>)\s*)*",
    re.IGNORECASE | re.DOTALL)
VIEWPORT_META = b'<meta name="viewport" content="width=device-width,initial-scale=1">'
# viewport 가 없던 옛 저장본에 viewport 와 함께 끼우는 폰 규칙 — 생성기의 새 템플릿
# (`briefing._REPORT_CSS` — 옛 야간·낡음 생성기도 같은 규칙을 들었다, #742 에서 걷었다)이
# 가진 것과 같다.
# viewport 만 넣으면 옛 파일은 표가 실제 폭으로 서면서 긴 코드 토큰에 밀려 화면 밖으로
# 넘쳤다(A/B 스윕 실측: 낡음 리포트 폰 가로 넘침 0 → 310px, 제목 열이 화면 밖).
_OLD_STORED_PHONE_CSS = b"<style>@media (max-width:40rem){body{overflow-wrap:anywhere}}</style>"
_VIEWPORT_RE = re.compile(rb"<meta\b[^>]*\bname\s*=\s*[\"']?viewport\b", re.IGNORECASE)


def view_bar(iid, issue_title, report_title):
    """바 한 줄(str). `#N 제목 · 회차 제목 → 관제소 이슈로`."""
    iid = int(iid)
    return (f'<style>p.back:has(a[href$="/issues/{iid}"]){{display:none}}{_BAR_CSS}</style>'
            f'<div style="{_BAR_STYLE}" data-issue-bar="{iid}">'
            f'<b style="font-weight:650">#{iid} {ui.esc(issue_title)}</b>'
            # 구분점은 줄지 않는다 — 폰 말줄임 규칙이 span 에 걸리는데, 이 한
            # 글자가 줄면 「·」 가 말줄임표로 바뀐다.
            f'<span style="opacity:.6;flex:none">·</span>'
            f'<span>{ui.esc(report_title)}</span>'
            f'<a href="{ui.base()}/issues/{iid}" style="{_BAR_LINK_STYLE}">→ 관제소 이슈로</a>'
            '</div>')


# 같은 이슈의 다른 리포트 안내 — 한 이슈에 리포트가 여럿이어도 열람 화면은 제 것 하나만
# 보여 줘서, 알림·닫기 문구·검색 같은 직접 링크로 들어온 사람이 앞선 리포트나 더 새 리포트를
# 모르고 지나갔다. 리포트가 둘 이상일 때만 바 아래에 붙인다(하나면 바는 종전과 바이트 동일).
# 더 새 리포트가 있으면 강조색 줄을 먼저 세운다 — 지난 리포트를 최신으로 읽는 쪽이 앞선
# 리포트를 모르는 쪽보다 비싸다. 바와 같은 CSP 제약이라 style 속성만 쓰고 class 는 안 단다
# (`ui.ts` 도 class 를 달아 시각은 직접 줄인다). 바(sticky)와 달리 따라오지 않는다 —
# 여는 순간 보이면 되고, 따라오면 본문을 가린다.
_NAV_FONT = ("font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,"
             "'Noto Sans KR',sans-serif;font-size:13px;line-height:1.5")
_NAV_STYLE = ("display:flex;flex-wrap:wrap;gap:2px 14px;align-items:center;padding:6px 12px;"
              "background:#262c3a;color:#e7e9ee;border-bottom:1px solid #3a4152;" + _NAV_FONT)
_NAV_WARN_STYLE = ("padding:8px 12px;background:#4a3a12;color:#ffe3a3;"
                   "border-bottom:1px solid #8a6a1e;font-weight:600;" + _NAV_FONT)
_NAV_LINK = "color:#9ec1ff;text-decoration:none;font-weight:650;white-space:nowrap"
_NAV_WARN_LINK = "color:#ffd36b;text-decoration:underline;font-weight:700;white-space:nowrap"
_NAV_MUTED = "opacity:.7"


def _short_ts(raw):
    """`YYYY-MM-DD HH:MM` — 못 읽으면 원문. 바 안이라 `ui.ts`(class 를 단다)를 못 쓴다."""
    d, _has_time = ui._parse_ts(raw)
    return d.strftime("%Y-%m-%d %H:%M") if d else (raw or "")


def report_rounds(conn, iid, reports):
    """리포트 id → 회차 번호(첫 회차보다 이르면 없음). 경계 규칙은 이슈 상세 타임라인과
    한 벌이다(`timeline._round_of`) — 두 화면이 같은 리포트를 다른 회차로 부르면 안 된다."""
    import timeline     # timeline 이 이 모듈을 import 한다 — 맨 위에 두면 순환
    starts = [timeline.norm(s["created"])
              for s in reversed(tracker.sessions_for(conn, iid))]
    out = {}
    for r in reports:
        n = timeline._round_of(starts, timeline.norm(r["created"]))
        if n:
            out[r["id"]] = n
    return out


def sibling_nav(iid, rid, reports, rounds=None):
    """같은 이슈 리포트 안내(str) — `reports` 는 `tracker.reports_for` 꼴(새것부터).
    둘 미만이거나 `rid` 가 목록에 없으면 빈 문자열."""
    iid, rid, rounds = int(iid), int(rid), rounds or {}
    asc = sorted(reports, key=lambda r: r["id"])
    ids = [r["id"] for r in asc]
    if len(asc) < 2 or rid not in ids:
        return ""
    n, k = len(asc), ids.index(rid) + 1
    path = lambda r: f'/issues/{iid}/report/{int(r["id"])}'                # noqa: E731
    newer = n - k
    out = []
    if newer:
        last = asc[-1]
        out.append(f'<div style="{_NAV_WARN_STYLE}" data-report-newer="{newer}">'
                   f'이 리포트 뒤에 새 결과 리포트가 {newer}건 있다. '
                   f'최신은 「{ui.esc(last["title"])}」({ui.esc(_short_ts(last["created"]))}) '
                   f'<a href="{ui.url(path(last))}" style="{_NAV_WARN_LINK}">최신 리포트 열기 →</a></div>')
    parts = [f'<b style="font-weight:650">결과 리포트 {k}/{n}</b>'
             + (f' <span style="{_NAV_MUTED}">· 최신</span>' if not newer else "")]
    if k > 1:
        parts.append(f'<a href="{ui.url(path(asc[k - 2]))}" style="{_NAV_LINK}">◀ 이전 리포트</a>')
    if newer:
        parts.append(f'<a href="{ui.url(path(asc[k]))}" style="{_NAV_LINK}">다음 리포트 ▶</a>')
    items = []                                      # 번호는 시간순 k — <ol> 자동 번호는 안 쓴다
    for i in range(n, 0, -1):                       # 새것부터 — 이슈 카드와 같은 순서
        r = asc[i - 1]
        rnd = f'{rounds[r["id"]]}회차 · ' if rounds.get(r["id"]) else ""
        head = f'{i}. {rnd}{ui.esc(r["title"])}'
        when = f' <span style="{_NAV_MUTED}">— {ui.esc(_short_ts(r["created"]))}</span>'
        if r["id"] == rid:
            head = f'<b>{head}</b>{when} <span style="{_NAV_MUTED}">(지금 보는 리포트)</span>'
        else:
            head = f'<a href="{ui.url(path(r))}" style="{_NAV_LINK};white-space:normal">{head}</a>{when}'
        verdict = (r.get("verdict") or "").strip()
        if verdict:
            if len(verdict) > 160:
                verdict = verdict[:159] + "…"
            head += f'<div style="{_NAV_MUTED};font-size:12px">{ui.esc(verdict)}</div>'
        items.append(f'<li style="margin:3px 0">{head}</li>')
    parts.append(f'<details style="flex-basis:100%"><summary style="cursor:pointer;{_NAV_LINK}">'
                 f'이 이슈의 결과 리포트 {n}건 모두 보기</summary>'
                 f'<ul style="list-style:none;margin:4px 0;padding-left:12px">{"".join(items)}</ul>'
                 '</details>')
    out.append(f'<div style="{_NAV_STYLE}" data-report-nav="{iid}">' + "".join(parts) + '</div>')
    return "".join(out)


def inject_bar(data, bar):
    """저장본 bytes 앞에 바를 끼운다 — `<body …>` 바로 뒤, 없으면 머리 요소 뒤
    (`_HEAD_RUN`, 머리도 없으면 맨 앞). doctype 앞에 두면 quirks 모드로 떨어져
    리포트 CSS 가 달리 그려진다 — `<body>` 없는 야간·낡음·브리핑 리포트에 이
    함수를 쓰게 되면서(#760 G6-2) 「없으면 맨 앞」이 바로 그 자리가 됐다."""
    if not isinstance(bar, bytes):
        bar = bar.encode("utf-8")
    m = _BODY_OPEN.search(data)
    at = m.end() if m else _HEAD_RUN.match(data).end()
    return data[:at] + bar + data[at:]


def inject_viewport(data):
    """머리에 viewport 선언이 없으면 머리 끝에 끼운다(#760 G6-1). 있으면 그대로.

    선언이 없으면 폰은 문서를 980px 로 그린 뒤 화면 폭에 맞춰 줄인다 — 알림을 눌러
    여는 야간·낡음 리포트가 40% 크기(표 글자 5px 안팎)로 떴다. 생성기에도 넣었지만
    이미 디스크에 쌓인 옛 파일은 서빙할 때 고친다. 저장본은 손대지 않는다.

    선언을 끼울 때는 폰 규칙(`_OLD_STORED_PHONE_CSS`)도 함께 끼운다 — 선언이 없다는
    것이 곧 새 템플릿의 규칙도 없는 옛 파일이라는 뜻이다. 선언이 있는 새 파일은 제
    CSS 에 같은 규칙을 이미 갖고 있어 아무것도 더하지 않는다."""
    at = _HEAD_RUN.match(data).end()
    if _VIEWPORT_RE.search(data[:at]):
        return data
    return data[:at] + VIEWPORT_META + _OLD_STORED_PHONE_CSS + data[at:]


# 저장 리포트(야간·낡음·브리핑) 열람 바(#760 G6-2) — 이슈 리포트 바와 같은 색·같은
# 주입(`inject_bar`)이되 **따라오지 않는다**(sticky 없음). 그 바가 폰 화면 11% 를
# 계속 가린 것이 G2-15 다. 폰 알림으로 새 탭에 열면 뒤로 가기 기록도 없어, 이 줄이
# 관제소로 돌아가는 유일한 길이다 — 그래서 링크 칸을 44px 로 세운다(글자 18px +
# 위아래 13px, 바 자체는 위아래 여백 0).
_STORED_BAR_STYLE = ("display:flex;flex-wrap:wrap;gap:0 4px;align-items:center;"
                     "padding:0 8px;background:#1f2430;color:#e7e9ee;"
                     "border-bottom:1px solid #3a4152;font-size:13px;line-height:1.4;"
                     "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,"
                     "'Noto Sans KR',sans-serif")
_STORED_LINK_STYLE = ("color:#9ec1ff;text-decoration:none;font-weight:650;"
                      "white-space:nowrap;padding:13px 6px")


def stored_view_bar(links):
    """저장 리포트 복귀 줄(str) — `links` 는 (주소, 글자) 목록, 첫 칸이 「←」 복귀다."""
    items = "".join(f'<a href="{ui.addr(ui.esc(href))}" style="{_STORED_LINK_STYLE}">'
                    f'{ui.esc(label)}</a>' for href, label in links)
    return f'<div style="{_STORED_BAR_STYLE}" data-stored-bar="1">{items}</div>'


def with_stored_view(data, links):
    """저장 리포트 열람 응답 — viewport 를 채우고 복귀 줄을 얹는다(#760 G6-1·G6-2).
    CSP(REPORT_CSP)는 인라인 style 만 열어 두는데 둘 다 그 안이다(meta·링크는 CSP
    대상이 아니다)."""
    return inject_bar(inject_viewport(data), stored_view_bar(links))


def with_view_bar(conn, iid, rid, data, nonce=None):
    """열람 응답용 — 이슈·회차 제목을 DB 에서 읽어 바를 얹는다. 행이 없으면
    (read 가 통과했으니 실제론 없다) 바 없이 원문.

    `nonce` 가 오면 바 뒤에 화면 마킹 묶음(`ui.mark_float`, 이슈 #1132)도 얹는다 — 응답 헤더는
    같은 nonce 로 `report_view_headers` 를 써야 스크립트가 돈다. 바·마킹이 본문 앞(`<body>` 바로 뒤)에
    서고, mark.js 는 `.topmark.markfloat` 를 먼저 집으므로 본문의 `.topmark` 를 토글로 잡지 않는다."""
    issue = tracker.get(conn, iid)
    rep = tracker.get_report(conn, iid, rid)
    if issue is None or rep is None:
        return data
    bar = view_bar(iid, issue["title"], rep["title"])
    reports = tracker.reports_for(conn, iid)
    if len(reports) > 1:
        bar += sibling_nav(iid, rid, reports, report_rounds(conn, iid, reports))
    if nonce:
        bar += ui.mark_float(nonce)
    return inject_bar(with_bundle_links(iid, rid, data), bar)


def _size_label(n):
    if n < 1024:
        return f"{n}B"
    if n < 1024 * 1024:
        return f"{n // 1024}KB"
    return f"{n / (1024 * 1024):.1f}MB"


def render_row(token, iid, r):
    """리포트 한 행(제목, 시각, 크기, 내려받기, 열기, 지우기) — 카드와 이슈 상세 타임라인의 리포트 상자
    (`timeline.py`, 이슈 #1081)가 같은 행을 쓴다."""
    return (
        '<div class="row"><div class="row-main"><div class="row-name">'
        f'{ui.icon("description")} {ui.esc(r["title"])}</div>'
        f'<div class="row-detail">'
        f'{ui.ts(r["created"])} · '
        f'{ui.esc(_size_label(r["bytes"]))} · '
        f'<a href="{ui.base()}/issues/{int(iid)}/report/{r["id"]}?dl=1" download>'
        f'{ui.icon("download")} 내려받기</a></div></div>'
        f'<a class="btn ghost" href="{ui.base()}/issues/{int(iid)}/report/{r["id"]}" '
        'target="_blank" rel="noopener" style="flex:none">'
        f'{ui.icon("visibility")} 열기</a>'
        f'<form action="{ui.base()}/issues/{int(iid)}/report/{r["id"]}/delete" '
        'method="post" onsubmit="return confirm(\'이 리포트를 지울까요? '
        '되돌릴 수 없습니다\')">'
        f'{ui.hidden("token", token)}'
        f'<button type="submit" class="btn sm danger" aria-label="리포트 지우기"{ui.tip("이 리포트를 지운다")}>'
        f'{ui.icon("delete")}</button>'
        '</form></div>')


def render_card(token, iid, rows):
    """이슈 상세의 리포트 카드. 업로드 폼은 두지 않는다 — 리포트는 세션이
    `bin/issue-report` 로 올리는 것이고, 폰에서 HTML 파일을 고를 일이 없다.

    **제목은 글자, 링크는 짧은 토큰(열기·내려받기)** — 커밋 제목과 같은
    원칙이다(console-screens.md, 이슈 #240 E3-9): 폰에서 긴 제목 전체가
    링크면 스크롤하려다 눌린다. 열기는 새 탭(target=_blank): 리포트는 통째로
    한 화면이라 이슈 상세를 덮으면 돌아올 길이 '뒤로'뿐이다.

    **열기는 행 오른쪽 단추다**(#760 F4-f) — 아래 줄 링크일 때 폰에서 45×29 였다.
    상세줄 링크를 44px 로 키우는 길은 막혀 있다(web/shell.css `.row-detail a` 주석 — 윗줄을
    가로챈다). 단추(`.btn`)는 터치에서 44px 하한을 이미 받는다. `flex:none` 인 이유:
    `.btn` 의 flex:1 이 행 안에서 폭을 반쯤 가져간다.

    **다운로드는 같은 URL 의 `?dl=1`**(console.report_download_headers 가
    Content-Disposition 을 붙인다) — 사본을 따로 만들지 않으므로 화면에서 본
    것과 받은 파일이 어긋날 수 없다. 열기와 내려받기는 다른 토큰이다 — 폰에서
    열려다 파일을 받아 버리는 일이 없게.

    **리포트가 없으면 카드 자체를 안 그린다**(빈 문자열) — 누를 것도 채울 것도
    없는 빈 상자를 상세 맨 위에 두면 대부분의 이슈에서 본문이 한 화면 밀린다
    (오늘 화면의 '빈 섹션 미렌더'와 같은 판단)."""
    if not rows:
        return ""
    # 가장 최근 한 건만 편다(이슈 #802) — rows 는 새것부터(tracker.reports_for).
    # 나머지는 「이전 결과 리포트 N」 안에 종전과 같은 행으로 선다.
    older = ""
    if len(rows) > 1:
        older = ('<details class="fold-inline"><summary>'
                 f'이전 결과 리포트 {len(rows) - 1}</summary><div class="rows">'
                 + "".join(render_row(token, iid, r) for r in rows[1:]) + '</div></details>')
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("description")} 결과 리포트</span>'
            f'{ui.pill("idle", str(len(rows)))}</div>'
            f'<div class="rows">{render_row(token, iid, rows[0])}</div>{older}</div>')
