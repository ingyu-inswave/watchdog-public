"""issue_file — 이슈 첨부 파일 보관·내려받기(이슈 #70 4항).

이슈 처리에 참고할 파일(캡처·로그·문서)을 이슈에 붙여 둔다 — 발사되는 세션의
프롬프트에 내려받기 명령이 실리므로, 사람이 폰에서 올린 파일이 그대로 세션의
참고자료가 된다.

저장은 issue_report 와 같은 두 겹이다: **메타는 tracker DB**(`issue_file`),
**본문은 파일**(`FILES_DIR/<issue_id>/<fid>` — 확장자 없음, 원본 이름은 DB 가
정본). 권한(700/600)·원자 교체·실패 시 행 롤백 계약도 같다.

**내려받기 전용이다(인라인 렌더 금지).** 업로드 파일은 임의 바이트라, 콘솔
오리진에서 Content-Type 을 믿고 렌더하면 리포트 열람이 CSP 로 막은 바로 그
표면(임의 HTML → 콘솔 토큰 탈취)이 다시 열린다. 그래서 서빙은 항상
`application/octet-stream` + `nosniff` + attachment 다.

**예외 하나 — 대화 썸네일**(이슈 #769 spec 7.1). `/issues/<id>/file/<fid>/img` 는 앞
바이트가 JPEG·PNG·GIF·WebP 일 때만 그 형식으로 인라인 서빙하고(`sessionchat.raster_type`),
그 밖은 404 다. `nosniff` 와 `Content-Security-Policy: default-src 'none'; sandbox` 를 함께
단다. 문서로 해석될 응답을 한 번도 내지 않는 조건이라 위 원칙이 막으려던 표면이 안 열린다.

multipart 파서를 직접 든다 — 브라우저 파일 업로드는 multipart/form-data 인데
표준 라이브러리의 cgi 모듈이 3.13 에서 제거됐다. 개인 도구 규모라 브라우저가
만드는 정형 입력만 감당하면 된다(경계 밖 입력은 조용히 버리지 않고 400).

**한 번에 여러 개를 받는다**(이슈 #477 5항). 상한이 세 겹(파일 하나
`MAX_FILE_BYTES`·제출 총량 `MAX_UPLOAD_BYTES`·제출 개수 `MAX_UPLOAD_FILES`)이고,
부분 실패는 파일별로 저장/거절을 가른 뒤 **결과 화면이 파일마다 사유를 말한다**
— 조용히 빠지는 파일이 이 기능의 유일한 실패 양식이라 거기에 그물을 걸었다."""
import os
import re
import shutil
import sqlite3
import urllib.parse

import prompt_pieces
import tracker
import ui
from config import OPS_SVC_BASE

FILES_DIR = os.environ.get("WATCHDOG_FILES_DIR",
                           os.path.expanduser("~/.watchdog/files"))

# 파일 **하나**의 상한. 화면 녹화(실측 47MB 가 20MB 상한에 거절, 이슈 #1312)에
# 여유를 두되 무한은 아니다(콘솔이 본문을 메모리로 읽는다 — 리포트 8MB 와 같은
# 논거). project_file 도 이 값을 공유하고, console.post_max_bytes 가 프로젝트
# 첨부 경로에 그대로 쓴다.
MAX_FILE_BYTES = 200 * 1024 * 1024

# 한 번 제출의 **총량** 상한(이슈 #477 5항, 다중 선택). 파일 하나 상한만 두면
# N 파일 × 200MB 가 그대로 들어와 상주 콘솔이 통째로 눕는다.
#
# **300MB 의 근거 — 2026-10-27 tracemalloc 실측(추정 아님, 이슈 #1312)**:
#   본문  60MB · 3파트  → 파서 추가 peak  60MB · 35ms  (옛 파서 140MB · 70ms)
#   본문 200MB · 1파트  → 파서 추가 peak 200MB · 118ms (옛 파서 600MB · 354ms)
#   본문 300MB · 20파트 → 파서 추가 peak 300MB · 174ms
# parse_multipart 가 경계를 오프셋으로 짚고 파트 본문만 한 번 복사하므로 **추가
# peak = 본문의 1배**다(옛 파서는 split·슬라이스·partition 세 번 복사로 2.1~3배).
# 콘솔이 들고 있는 본문 자체까지 더하면 한 요청이 본문의 약 2배를 잡는다 —
# 300MB 면 약 600MB. ThreadingHTTPServer 라 동시 업로드마다 그 몫이 또 붙어도
# 동시 3건 2GB 안쪽이라 hp타워(가용 44GB)가 버틴다.
# **더 올리려면 숫자가 아니라 본문을 디스크로 흘려 써라** — 요청 본문을 통째로
# rfile.read 하는 한 2배는 바닥이다.
MAX_UPLOAD_BYTES = 300 * 1024 * 1024

# 한 번 제출의 파일 **개수** 상한. 총량만으로는 600B 짜리 10만 개를 못 막는다 —
# 파트 수만큼 INSERT·파일 쓰기가 요청 스레드 위에서 돈다.
MAX_UPLOAD_FILES = 20


def _dir(iid):
    return os.path.join(FILES_DIR, str(int(iid)))


def path_for(iid, fid):
    """저장 경로 — 두 인자 int() 강제로 경로 조각이 섞일 수 없다(issue_report
    와 같은 계약). 확장자를 안 붙인다: 원본 이름(DB)이 정본이고, 업로드 이름의
    확장자를 경로에 넣으면 그 문자열이 파일시스템에 닿는 표면이 된다."""
    return os.path.join(_dir(iid), str(int(fid)))


class PartialSave(Exception):
    """파일 쓰기 실패 후 메타 행 롤백까지 실패했다 — 유령 행(목록엔 뜨는데
    내려받기 404)이 남았을 수 있다. 호출자가 "아무것도 바뀌지 않았다"로 접으면
    거짓이 된다(독립 리뷰 I3, post-create 실패 정직 보고 컨벤션)."""


def save(conn, iid, name, data, note=""):
    """첨부 한 건 저장 → fid. 이슈가 없으면 None. DB 행 먼저, 파일 실패 시
    행 롤백 — 순서·이유 모두 issue_report.save 와 같다. 롤백 자체가 죽으면
    (3-writer 락 등) PartialSave 로 구분해 올린다."""
    if tracker.get(conn, iid) is None:
        return None
    fid = tracker.add_file(conn, iid, name, len(data), note)
    try:
        os.makedirs(_dir(iid), mode=0o700, exist_ok=True)
        p = path_for(iid, fid)
        tmp = p + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
    except OSError:
        try:
            tracker.delete_file(conn, iid, fid)
        except sqlite3.Error as e:
            raise PartialSave(str(e)) from e
        raise
    return fid


def read(conn, iid, fid):
    """본문 바이트 — DB 에 그 이슈 소속 행이 있을 때만(issue_report.read 와
    같은 경계). 없으면 None."""
    if tracker.get_file(conn, iid, fid) is None:
        return None
    try:
        with open(path_for(iid, fid), "rb") as f:
            return f.read()
    except (OSError, ValueError):
        return None


def delete(conn, iid, fid):
    """행 + 파일. 행 먼저 — 순서·이유 모두 issue_report.delete 와 같다."""
    if tracker.get_file(conn, iid, fid) is None:
        return False
    tracker.delete_file(conn, iid, fid)
    try:
        os.remove(path_for(iid, fid))
    except (OSError, ValueError):
        pass
    return True


def delete_all_files(iid):
    """이슈 삭제에 딸려 오는 정리 — issue_report.delete_all_files 와 같은 계약."""
    try:
        shutil.rmtree(_dir(iid))
    except (OSError, ValueError):
        pass


# ── multipart/form-data 파서 ────────────────────────────────────────────

_BOUNDARY_RE = re.compile(r'boundary=(?:"([^"]+)"|([^\s;]+))')
_NAME_RE = re.compile(r';\s*name=(?:"((?:[^"\\]|\\.)*)"|([^\s;]+))')
_FILENAME_RE = re.compile(r';\s*filename=(?:"((?:[^"\\]|\\.)*)"|([^\s;]+))')


def _cd_value(m):
    """Content-Disposition 파라미터 매치 → 값. 브라우저는 큰따옴표 안에
    `\\"` 이스케이프를 쓴다(RFC 와 다르지만 실측 관행)."""
    raw = m.group(1) if m.group(1) is not None else m.group(2)
    return raw.replace('\\"', '"').replace("\\\\", "\\")


def parse_multipart(body, content_type):
    """multipart/form-data 본문 → (fields, files). 형식이 아니면 (None, None).

    fields 는 {name: [값, …]}(parse_qs 와 같은 꼴 — 호출자가 _f 헬퍼를 그대로
    쓴다), files 는 [{"name", "filename", "data"}]. filename 이 있는 파트만
    파일이다(브라우저 계약). 빈 파일 선택(<input type=file> 미선택 제출)은
    filename="" 로 오므로 파일 목록에서 뺀다.

    파트 헤더는 latin-1 로 읽는다 — 브라우저(Chrome·Safari)는 filename 을
    UTF-8 바이트 그대로 싣는다(RFC 5987 filename* 는 form 업로드에선 안 쓴다).
    그래서 latin-1 디코드 후 UTF-8 로 되감는다(깨지면 원문 유지)."""
    m = _BOUNDARY_RE.search(content_type or "")
    if not m or not (content_type or "").lstrip().startswith("multipart/"):
        return None, None
    boundary = (m.group(1) or m.group(2)).encode("latin-1")
    delim = b"--" + boundary
    fields, files = {}, []
    # 본문은 `--boundary\r\n part \r\n--boundary\r\n … --boundary--` 꼴이다.
    # 경계 사이를 **오프셋으로만** 짚는다 — split·슬라이스·partition 으로 조각을
    # 만들면 파일 바이트가 세 번 복사된다(MAX_UPLOAD_BYTES 주석의 실측). 복사는
    # 파트 본문을 꺼내는 마지막 한 번뿐이다. 첫 경계 앞(프리앰블)과 마지막 경계
    # 뒤(`--\r\n` 에필로그)는 파트가 아니다.
    pos = body.find(delim)
    while pos >= 0:
        a = pos + len(delim)
        nxt = body.find(delim, a)
        if nxt < 0:
            break
        pos, b = nxt, nxt
        if b - a <= 4 and body[a:b] in (b"--", b"--\r\n"):
            break
        if body.startswith(b"\r\n", a, b):
            a += 2
        if body.endswith(b"\r\n", a, b):
            b -= 2
        sep = body.find(b"\r\n\r\n", a, b)
        if sep < 0:
            return None, None            # 헤더 없는 파트 — 형식 위반은 통째 거절
        headers = body[a:sep].decode("latin-1", "replace")
        data = body[sep + 4:b]
        cd = ""
        for line in headers.split("\r\n"):
            if line.lower().startswith("content-disposition:"):
                cd = line
                break
        nm = _NAME_RE.search(cd)
        if not nm:
            continue                     # pos 는 위에서 이미 다음 경계로 옮겼다
        name = _fix_latin1(_cd_value(nm))
        fm = _FILENAME_RE.search(cd)
        if fm is not None:
            filename = _fix_latin1(_cd_value(fm))
            if filename:
                # 경로 조각 제거 — 옛 IE 는 전체 경로를 실었고, 값은 어차피
                # DB 의 표시용 이름일 뿐이지만 싼 방어다.
                filename = filename.replace("\\", "/").rsplit("/", 1)[-1]
                files.append({"name": name, "filename": filename, "data": data})
            continue
        fields.setdefault(name, []).append(
            data.decode("utf-8", "replace"))
    return fields, files


def _fix_latin1(s):
    """latin-1 로 읽힌 UTF-8 바이트를 되감는다. 이미 ASCII 면 무변화, 되감기가
    깨지면(진짜 latin-1 텍스트) 원문 유지."""
    try:
        return s.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s


# ── 핸들러·헤더 ─────────────────────────────────────────────────────────

def handle_upload(iid, form_fields, form_files):
    """POST /issues/<id>/file (multipart) — (code, body, location).
    폼 핸들러 계약(issues.handle_* 와 같음). 토큰 검증은 console 몫(다른 폼과
    같은 자리에서 하도록 필드만 넘겨받는다).

    **여러 파일을 한 번에 받는다**(이슈 #477 5항). 부분 실패 정책은
    **파일별 최선 저장 + 결과 화면**이다 — 전부 취소(all-or-nothing)로 접지
    않는다. 근거 둘: ① 본문은 이 지점에 오기 전에 이미 통째로 메모리에 올라와
    있어, 되돌린다고 아끼는 자원이 없다 ② 폰에서 사진 열 장을 골라 올렸는데 한
    장이 상한을 넘었다고 열 장을 다시 고르게 하는 쪽이 훨씬 비싸다.
    대신 **조용히 빠지는 파일은 없다** — 한 건이라도 거절되면 302 로 돌려보내지
    않고 파일마다 저장/거절과 사유를 적은 결과 화면(`_result_page`)을 낸다.
    전부 성공하면 종전과 같이 이슈 상세로 302(화면의 첨부 목록이 결과다).

    `evidence=1` 체크박스(이슈 #354)는 **이번 제출에 저장된 전부**에 걸린다 —
    한 벌의 검증 산출물을 한 번에 올리는 것이 이 칸의 쓰임새다.
    `save()` 자체는 손대지 않는다(증적 표식은 판정 화면의 관심사이지 저장
    성패와는 무관한 축이라 실패 처리를 갈라 둘 이유가 없다).

    설명(`note`, 이슈 #1288)은 `upload_notes` 가 파일마다 짝짓는다.

    기술지원 이슈(태그 `기술지원`, 이슈 #2022)에 사람이 화면에서 올린 것(출처 `web`)이면 이번 제출에 저장된
    파일들을 그 이슈의 산 세션에 넘긴다(`sessionchat.forward` — 이름·경로·설명). 넘기기 실패는 저장을 막지 않는다."""
    kind, got = _upload(iid, form_fields, form_files)
    if kind == "none":
        return 200, ui.page(
            "이슈", ui.alert("올릴 파일이 없다", "파일을 고르고 다시 눌러라.")
            + _back(iid), active="/issues"), ""
    if kind == "db":
        return 200, ui.page(
            "이슈", ui.alert("저장하지 못했다", got,
                           "다시 시도해라 — 아무것도 바뀌지 않았다.")
            + _back(iid), active="/issues"), ""
    if kind == "missing":
        return 404, ui.page("이슈", ui.empty("없는 이슈다"),
                            active="/issues"), ""
    if all(ok for _n, ok, _why in got):
        return 200, "", f"/issues/{int(iid)}"
    return 200, _result_page(iid, got), ""


def handle_upload_json(iid, form_fields, form_files):
    """POST /issues/<id>/file 에 `fmt=json` 이 실린 제출 → (code, 답 사전). 새 이슈 판의 「다시 올리기」(이슈 #2344 판 3,
    r1 점검 문항 7)가 판이 들고 있던 실패 파일만 다시 보낸다 — 화면은 HTML 결과 쪽이 아니라 파일마다의 성패가 필요하다.
    답은 `{ok, uploaded:[이름], failed:[{name, why}]}` 이고 `ok` 는 모두 올랐나다. 저장 규칙은 HTML 길과 같은
    `store_files` 다(종전 HTML·302 길은 그대로)."""
    kind, got = _upload(iid, form_fields, form_files)
    if kind == "none":
        return 400, {"ok": False, "uploaded": [], "failed": [], "why": "올릴 파일이 없다"}
    if kind == "db":
        return 500, {"ok": False, "uploaded": [], "failed": [], "why": f"저장하지 못했다 — {got}"}
    if kind == "missing":
        return 404, {"ok": False, "uploaded": [], "failed": [], "why": "없는 이슈다"}
    return 200, upload_answer(got)


def upload_answer(results):
    """`store_files` 의 results → `{ok, uploaded, failed}`(JSON 답 칸)."""
    return {"ok": all(ok for _n, ok, _w in results),
            "uploaded": [n for n, ok, _w in results if ok],
            "failed": [{"name": n, "why": w} for n, ok, w in results if not ok]}


def _upload(iid, form_fields, form_files):
    """첨부 카드 제출 한 건의 알맹이 → (갈래, 값). 갈래 `none`(파일 없음)·`db`(연결 실패, 값은 사유)·`missing`(없는 이슈)·
    `ok`(값은 `store_files` 의 results). HTML 길(`handle_upload`)과 JSON 길(`handle_upload_json`)이 같이 부른다."""
    if not form_files:
        return "none", None
    evidence = (form_fields.get("evidence") or [""])[0] == "1"
    notes = upload_notes(form_fields, len(form_files))
    try:
        conn = tracker.connect()
    except sqlite3.Error as e:
        return "db", str(e) or e.__class__.__name__
    try:
        if tracker.get(conn, iid) is None:
            return "missing", None
        results, saved = store_files(conn, iid, form_files, notes, evidence=evidence)
        if saved and tracker.src_kind_now() == "web":
            # 기술지원 이슈(이슈 #2022) — 사람이 첨부 카드로 올린 파일은 산 세션에 새 턴으로 넘긴다(경로를 본문에).
            # 늦은 import — sessionchat 이 이 모듈을 싣는다. 실패는 `forward` 가 로그 한 줄로 삼킨다.
            import sessionchat
            sessionchat.forward(conn, iid, files=saved)
    finally:
        conn.close()
    return "ok", results


def store_files(conn, iid, form_files, notes, *, evidence=False):
    """한 번 제출의 파일들을 이슈 `iid` 에 저장한다 → (results, saved).

    `results` 는 파일마다 (이름, 저장됨?, 사유·크기), `saved` 는 저장한 것의 (이름, 경로, 설명, fid). 상한(파일 하나
    `MAX_FILE_BYTES`·한 번 `MAX_UPLOAD_BYTES`·개수 `MAX_UPLOAD_FILES`)과 0 바이트 거절은 이 한 자리에서 잰다 — 첨부 카드
    (`handle_upload`)와 새 이슈 판의 한 번 길(`newissue.handle_post`, 이슈 #2344 판 3)이 같은 규칙을 쓰게 뺐다. 이슈가
    있는지는 부르는 쪽이 이미 쟀다. `notes` 는 파일 수와 같은 길이다(`upload_notes`)."""
    results, total, saved = [], 0, []
    # 개수 상한은 **저장한 수**로 센다(독립 리뷰 Minor). 원본 part 인덱스로
    # 세면 빈 파일 5개 + 정상 20개를 한 번에 올렸을 때 실제 저장은 15건인데
    # 뒤 5건이 "한 번에 20개까지" 로 거절돼, 화면 문구가 실제로 일어난 일을
    # 안 말한다. 막으려던 것(요청 스레드에서 도는 INSERT·파일 쓰기 수)도
    # 저장한 수가 정확한 축이다.
    stored = 0
    for f, note in zip(form_files, notes):
        name, data = f["filename"], f["data"]
        if stored >= MAX_UPLOAD_FILES:
            results.append((name, False,
                            f"한 번에 {MAX_UPLOAD_FILES}개까지 — 나눠 올려라"))
            continue
        if not data:
            results.append((name, False, "0 바이트 — 저장하지 않는다"))
            continue
        if len(data) > MAX_FILE_BYTES:
            results.append((name, False,
                            f"{_size_label(len(data))} — 파일 하나 상한 "
                            f"{_size_label(MAX_FILE_BYTES)} 초과"))
            continue
        if total + len(data) > MAX_UPLOAD_BYTES:
            results.append((name, False,
                            f"{_size_label(len(data))} — 한 번 제출 총량 상한 "
                            f"{_size_label(MAX_UPLOAD_BYTES)} 초과, 나눠 올려라"))
            continue
        try:
            fid = save(conn, iid, name, data, note)
            if fid is not None and evidence:
                conn.execute("UPDATE issue_file SET evidence=1 WHERE id=?",
                             (fid,))
                conn.commit()
        except PartialSave as e:
            # 파일은 안 남고 메타 행만 남았을 수 있다 — "아무것도 안 바뀜"은
            # 거짓이다. 남은 유령 행은 목록의 삭제 버튼으로 지울 수 있다.
            results.append((name, False,
                            "저장 실패 — 목록에 빈 첨부가 남았을 수 있다"
                            f"({str(e) or '롤백 실패'}). 내려받기가 안 되는 "
                            "첨부가 보이면 삭제 버튼으로 지워라"))
            continue
        except (OSError, sqlite3.Error) as e:
            results.append((name, False,
                            f"저장 실패 — {str(e) or e.__class__.__name__}"))
            continue
        if fid is None:                  # 저장 도중 이슈가 사라졌다
            results.append((name, False, "없는 이슈다"))
            continue
        total += len(data)
        stored += 1
        saved.append((name, path_for(iid, fid), note, fid))
        results.append((name, True, _size_label(len(data))))
    return results, saved


def upload_notes(form_fields, n):
    """업로드 폼의 `note` 값들 → 파일 n 개에 하나씩 짝지은 설명 목록(이슈 #1288).

    폼에는 설명 칸이 하나 있고, 여러 파일을 고르면 `NOTE_JS` 가 그 칸을 끄고
    파일마다 칸을 하나씩 세운다 — 브라우저는 파일 순서대로 싣는다. 그래서
    값 개수가 파일 수와 같으면 순서대로 짝짓고, 아니면(JS 없이 여러 파일을
    고른 제출) 한 칸의 값이 이번 제출 전부에 붙는다 — 증적 체크박스와 같은
    「이번 제출 전부」 규칙이다."""
    vals = form_fields.get("note") or []
    if len(vals) == n:
        return list(vals)
    return [vals[0] if vals else ""] * n


def handle_note(iid, fid, form):
    """POST /issues/<id>/file/<fid>/note — 첨부 설명 고치기(이슈 #1288). 빈 값은
    설명 지우기다(이름만 보이던 예전 모양으로 돌아간다). 없는 fid 는 조용히
    상세로 — 삭제와 같은 계약(이미 지워진 첨부를 다른 탭에서 고친 경우)."""
    note = (form.get("note") or [""])[0]
    try:
        conn = tracker.connect()
        try:
            tracker.set_file_note(conn, iid, fid, note)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 200, ui.page(
            "이슈", ui.alert("저장하지 못했다", str(e) or e.__class__.__name__,
                           "다시 시도해라 — 아무것도 바뀌지 않았다.")
            + _back(iid), active="/issues"), ""
    return 200, "", f"/issues/{int(iid)}#file{int(fid)}"


def _result_page(iid, results):
    """부분 실패 결과 화면 — results 는 [(이름, 저장됨?, 사유)].

    **한 줄에 파일 하나씩** 낸다. 합계만 내면 "5개 중 3개"까지는 보이는데 *어느*
    둘이 빠졌는지는 안 보여, 사람이 목록을 눈으로 대조해야 조용한 누락을 안
    만든다(이 화면이 존재하는 이유)."""
    ok = [r for r in results if r[1]]
    bad = [r for r in results if not r[1]]
    head = ui.alert(
        "일부 파일이 저장되지 않았다" if ok else "저장된 파일이 없다",
        f"{len(results)}개 중 {len(ok)}개 저장 · {len(bad)}개 거절",
        "거절된 파일만 다시 고르면 된다 — 저장된 파일은 그대로 남아 있다.")
    items = "".join(
        '<div class="row"><div class="row-main"><div class="row-name">'
        f'{ui.icon("check_circle") if saved else ui.icon("warning")} '
        f'{ui.esc(name)}'
        + (ui.pill("ok", "저장됨") if saved else ui.pill("bad", "거절")) +
        f'</div><div class="row-detail">{ui.esc(why)}</div></div></div>'
        for name, saved, why in results)
    card = ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("upload")} 업로드 결과</span>'
            f'</div><div class="rows">{items}</div></div>')
    return ui.page("이슈", head + card + _back(iid), active="/issues")


def _back(iid):
    return (f'<p class="meta"><a href="{ui.base()}/issues/{int(iid)}">← 이 이슈로 돌아가기'
            '</a></p>')


def download_headers(row, fid):
    """내려받기 헤더 목록. ASCII 폴백 filename(원본 확장자만 살린다 — RFC 6266
    은 latin-1 이라 한글 이름이 깨진다) + `filename*`(UTF-8 원본 이름, 현대
    브라우저가 우선한다). nosniff 는 필수 — octet-stream 을 무시하고 냄새 맡는
    브라우저가 HTML 을 렌더하면 인라인 금지가 무너진다."""
    name = row["name"]
    ext = ""
    if "." in name:
        tail = name.rsplit(".", 1)[1]
        if re.fullmatch(r"[A-Za-z0-9]{1,10}", tail):
            ext = "." + tail.lower()
    fallback = f"file{int(fid)}{ext}"
    # safe="" — 기본값(safe="/")이면 '/' 가 비인코딩으로 남아 RFC 5987 위반
    # (업로드 경로는 슬래시를 걷어내지만 tracker.add_file 직접 유입은 아니다).
    quoted = urllib.parse.quote(name, safe="")
    return [
        ("Content-Type", "application/octet-stream"),
        ("X-Content-Type-Options", "nosniff"),
        ("Content-Disposition",
         f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{quoted}'),
    ]


def _size_label(n):
    if n < 1024:
        return f"{n}B"
    if n < 1024 * 1024:
        return f"{n // 1024}KB"
    return f"{n / (1024 * 1024):.1f}MB"


def _sq(s):
    """셸 작은따옴표 이스케이프 — 이름에 ' 가 있으면 curl 명령이 깨지거나
    주입된다(독립 리뷰 Minor)."""
    return "'" + str(s).replace("'", "'\\''") + "'"


def prompt_label(r):
    """발사 프롬프트 첨부 줄의 머리(이슈 #1288) — 설명이 있으면 `설명 — 이름`,
    없으면 이름만(종전 바이트 그대로). 설명은 사람 글이라 `protect` 로 감싼다 —
    그 속 `{wd_…}` 를 실행기가 채우면 안 된다(CLAUDE.md 「배포」)."""
    note = (r.get("note") or "").strip()
    if not note:
        return r["name"]
    return f"{prompt_pieces.protect(note)} — {r['name']}"


def prompt_block(iid, rows):
    """발사 프롬프트의 첨부 절('' 또는 '\\n첨부 파일…\\n'). 첨부 없는 이슈는
    빈 문자열 — 종전 프롬프트와 바이트 동일(전문 등가 테스트가 고정)."""
    if not rows:
        return ""
    lines = "\n".join(
        f"- {prompt_label(r)} ({_size_label(r['bytes'])}) → "
        f"curl -s -o {_sq(r['name'])} "
        f"'{OPS_SVC_BASE}/issues/{int(iid)}/file/{r['id']}'"
        for r in rows)
    return f'\n첨부 파일(참고자료 — 내려받아 확인하라):\n{lines}\n'


# 업로드 진행률(이슈 #477 5항) — **점진적 향상**이다.
#
# 계약 셋을 지킨다.
# ① JS 가 없거나 이 스크립트가 던지면 **평범한 폼 제출**이 그대로 간다 —
#    위험한 준비(FormData·XHR 생성)를 `preventDefault()` **앞**에서 끝내고,
#    하나라도 어긋나면 가로채지 않고 물러난다. preventDefault 뒤에 실패하면
#    되돌릴 수가 없어 업로드가 통째로 증발한다.
# ② 착지점이 같다 — 302 면 XHR 이 따라간 최종 주소로 이동하고(주소창까지 맞다),
#    200(결과 화면)이면 그 HTML 로 문서를 바꿔 쓴다. 둘 다 폼 제출과 같은 화면.
# ③ 카드가 한 화면에 둘 이상 뜰 수 있다(이슈 상세의 첨부 카드 + 판정 회차의
#    증적 카드) — 그래서 **위임 한 벌**만 걸고 창 표식으로 중복 등록을 막는다.
#    id 를 안 쓰는 이유도 같다(같은 id 가 둘이면 막대가 엉뚱한 폼에서 움직인다).
# ui.SUBMIT_GUARD_JS 와는 충돌하지 않는다 — 그쪽은 `defaultPrevented` 면 비켜선다.
UPLOAD_JS = """
(function(){
  if(window.__esqUploadHooked)return;
  if(!window.FormData||!window.XMLHttpRequest)return;
  window.__esqUploadHooked=1;
  function mb(n){return Math.round(n/1048576*10)/10;}
  document.addEventListener('submit',function(e){
    var f=e.target;
    if(!f||!f.classList||!f.classList.contains('upload-form'))return;
    var bar=f.querySelector('progress.upbar'),note=f.querySelector('.upnote');
    if(!bar||!note)return;
    var fd,x;
    try{fd=new FormData(f);x=new XMLHttpRequest();}catch(err){return;}
    if(!x.upload)return;
    e.preventDefault();
    var btn=f.querySelector('button[type=submit]');
    if(btn)btn.disabled=true;
    bar.hidden=false;bar.value=0;note.textContent='올리는 중… 0%';
    x.upload.onprogress=function(ev){
      if(!ev.lengthComputable){note.textContent='올리는 중…';return;}
      var pct=Math.round(ev.loaded*100/ev.total);
      bar.value=pct;
      note.textContent='올리는 중… '+pct+'% ('+mb(ev.loaded)+'/'+mb(ev.total)+'MB)';
    };
    x.onload=function(){
      if(x.responseURL&&x.responseURL!==f.action){location.href=x.responseURL;return;}
      try{document.open();document.write(x.responseText);document.close();}
      catch(err){location.href=f.action;}
    };
    x.onerror=x.onabort=function(){
      bar.hidden=true;
      if(btn)btn.disabled=false;
      note.textContent='올리지 못했다 — 연결이 끊겼다. 다시 눌러라.';
    };
    x.open('POST',f.action);
    x.send(fd);
  });
})();
"""


# 여러 파일 설명 칸(이슈 #1288) — **점진적 향상**이다. 파일을 둘 이상 고르면 한 칸짜리
# 설명(`.fnote-one`)을 끄고 파일마다 칸을 세운다(`.fnote-each`). 끈 칸은 `disabled` 라
# 제출에 안 실리므로 서버(`upload_notes`)는 파일 수와 같은 개수의 값을 받는다. JS 가
# 없으면 한 칸이 그대로 실려 이번 제출 전부에 붙는다. 프로젝트 첨부는 한 파일씩이라
# 이 스크립트가 없다. UPLOAD_JS 와 같은 위임 한 벌·창 표식 규칙이다.
NOTE_JS = """
(function(){
  if(window.__esqNoteHooked)return;
  window.__esqNoteHooked=1;
  document.addEventListener('change',function(e){
    var i=e.target;
    if(!i||i.type!=='file'||!i.form||!i.form.classList.contains('upload-form'))return;
    var one=i.form.querySelector('input.fnote-one'),box=i.form.querySelector('.fnote-each');
    if(!one||!box)return;
    box.textContent='';
    var n=i.files?i.files.length:0;
    one.hidden=one.disabled=n>1;
    if(n<2)return;
    for(var k=0;k<n;k++){
      var t=document.createElement('input');
      t.type='text';t.name='note';t.maxLength=one.maxLength;
      t.placeholder=i.files[k].name+' — 설명 (선택)';
      t.value=one.value;
      box.appendChild(t);
    }
  });
})();
"""


def note_form(action, token, note):
    """첨부 설명 고치기 접이(이슈 #1288) — 행 아랫줄(`row-detail`) 끝에 작은 손잡이로
    붙는다. 행마다 한 줄을 따로 쓰면 첨부 목록 높이가 두 배가 된다(6행 실측). 열면 폼이
    그 줄 아래로 펼쳐진다(`web/shell.css` 의 `details.fnote`). 빈 저장은 설명 지우기다.
    `action` 은 접두 없는 앱 경로다(접두는 여기서 붙인다)."""
    label = "설명 고치기" if note else "설명 달기"
    return ('<details class="fold-inline fnote">'
            f'<summary aria-label="{label}"{ui.tip(label)}>{ui.icon("edit_note")} 설명</summary>'
            f'<form action="{ui.url(action)}" method="post">' + ui.hidden("token", token)
            + f'<input type="text" name="note" value="{ui.esc(note)}" '
            f'maxlength="{tracker.FILE_NOTE_MAX}" '
            'placeholder="무슨 파일인지 한 줄 — 비우면 파일 이름만 보인다">'
            + '<div class="btns end"><button type="submit" class="btn sm"'
            + ui.tip("이 첨부의 설명을 저장한다") + '>저장</button></div></form></details>')


def row_main(r, href, *, evidence=False, note_action="", token=""):
    """첨부 한 행의 본문(`row-main`) — 이슈 첨부 카드·회차 증적 상자·프로젝트 첨부
    카드가 한 벌을 쓴다(이슈 #1288). 설명이 있으면 설명이 행 이름이 되고 원본
    파일명은 아래 줄 맨 앞으로 간다 — 내려받으면 그 이름으로 저장되니 숨기지는
    않는다. `note_action` 이 있으면 설명 고치기 접이를 단다(증적 상자는 목록만이다).
    `href`·`note_action` 은 접두 없는 앱 경로다 — 접두는 여기서 한 번 붙인다."""
    note = (r.get("note") or "").strip()
    detail = ((f'{ui.esc(r["name"])} · ' if note else "")
              + f'{ui.ts(r["created"])} · {ui.esc(_size_label(r["bytes"]))} · '
              f'<a href="{ui.url(href)}" download>{ui.icon("download")} 내려받기</a>'
              + (" · " + note_form(note_action, token, note) if note_action else ""))
    return ('<div class="row-main"><div class="row-name">'
            f'{ui.icon("attach_file")} {ui.esc(note or r["name"])}'
            + (ui.pill("ok", "증적") if evidence else "") + '</div>'
            f'<div class="row-detail">{detail}</div></div>')


def render_card(token, iid, rows):
    """이슈 상세의 첨부 카드. 리포트 카드와 달리 **폼이 있다** — 첨부는 사람이
    폰·PC 브라우저에서 올리는 것이라 화면이 입구다. 파일이 없으면 카드는
    접힌 업로드 폼만 남는다(빈 목록 절을 그리지 않는다).

    **증적 표식**(이슈 #354) — `evidence=1` 인 행은 이름 옆에 알약을 단다.
    검증 산출물(테스트·빌드 출력·캡처)과 참고자료를 가르는 유일한 시각
    표식이라, 회차 상자가 이 알약이 없는 행은 아예 안 보여준다
    (verdict.round_parts — 이슈 상세 타임라인의 회차 시작 상자)."""
    items = "".join(
        f'<div class="row" id="file{int(r["id"])}">'
        + row_main(r, f'/issues/{int(iid)}/file/{r["id"]}',
                   evidence=bool(r.get("evidence")), token=token,
                   note_action=f'/issues/{int(iid)}/file/{r["id"]}/note')
        + f'<form action="{ui.base()}/issues/{int(iid)}/file/{r["id"]}/delete" '
        'method="post" onsubmit="return confirm(\'이 첨부를 지울까요? '
        '되돌릴 수 없습니다\')">'
        f'{ui.hidden("token", token)}'
        f'<button type="submit" class="btn sm danger" aria-label="첨부 지우기"{ui.tip("이 첨부 파일을 지운다")}>'
        f'{ui.icon("delete")}</button>'
        '</form></div>' for r in rows)
    rows_html = f'<div class="rows">{items}</div>' if rows else ""
    form = ('<details class="fold-inline">'
            f'<summary>{ui.icon("add")} 파일 올리기</summary>'
            f'<form class="upload-form" action="{ui.base()}/issues/{int(iid)}/file" '
            'method="post" enctype="multipart/form-data">'
            f'{ui.hidden("token", token)}'
            '<input type="file" name="file" multiple>'
            f'<input type="text" name="note" class="fnote-one" maxlength="{tracker.FILE_NOTE_MAX}" '
            'placeholder="설명 (선택) — 무슨 파일인지 한 줄, 예: 회의 화이트보드 사진">'
            '<div class="fnote-each"></div>'
            '<label style="display:block;margin:6px 0">'
            '<input type="checkbox" name="evidence" value="1"> '
            '증적(검증 산출물 — 테스트·빌드 출력·캡처) — 참고자료면 비워 둔다'
            '</label>'
            # 진행률 막대는 **hidden 으로 태어난다** — JS 가 없으면 영영 안
            # 보이고(죽은 막대를 안 보여 준다), 가로채기가 실제로 걸린 뒤에만
            # 스크립트가 걷는다.
            '<progress class="upbar" max="100" value="0" hidden '
            'style="width:100%;margin:4px 0"></progress>'
            '<div class="upnote row-detail"></div>'
            '<div class="btns"><button type="submit" class="btn wide"'
            + ui.tip("이 이슈의 참고자료로 붙인다 — 발사되는 세션의 프롬프트에 내려받기 명령이 실린다")
            + f'>{ui.icon("upload")} 올리기</button></div></form>'
            '<div class="row-detail">여러 개 고를 수 있다 — 파일 하나 '
            f'{_size_label(MAX_FILE_BYTES)}, 한 번에 {MAX_UPLOAD_FILES}개·총 '
            f'{_size_label(MAX_UPLOAD_BYTES)}까지</div>'
            f'</details><script>{UPLOAD_JS}{NOTE_JS}</script>')
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("attach_file")} 첨부 파일</span>'
            + (ui.pill("idle", str(len(rows))) if rows else "")
            + f'</div>{rows_html}{form}</div>')
