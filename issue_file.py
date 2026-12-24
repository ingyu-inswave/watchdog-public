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
그 밖은 404 다. `nosniff` 와 `Content-Security-Policy: default-src 'none'; sandbox allow-same-origin` 를 함께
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

import tracker
import voicefile
import wdhome

FILES_DIR = os.environ.get("WATCHDOG_FILES_DIR",
                           wdhome.path("files"))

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


SMALL_DIR = "small"      # 줄인 사본의 폴더 이름 — 첨부는 숫자 이름이라 겹치지 않는다. 백업이 이 이름을 뺀다(`state_backup`)


def small_path(iid, fid):
    """줄인 사본의 자리(이슈 #20568 판 3) — `<첨부 폴더>/<이슈>/small/<첨부>`. 만드는 것은 `imgcap` 이고, 자리와 지우기만 여기가 든다.
    첨부 폴더 밖에 두지 않는다 — 세션이 묻지 않고 읽는 허용 줄이 `files/**` 하나라, 밖이면 권한 창에서 멈춘다."""
    return os.path.join(_dir(iid), SMALL_DIR, str(int(fid)))


class PartialSave(Exception):
    """파일 쓰기 실패 후 메타 행 롤백까지 실패했다 — 유령 행(목록엔 뜨는데
    내려받기 404)이 남았을 수 있다. 호출자가 "아무것도 바뀌지 않았다"로 접으면
    거짓이 된다(독립 리뷰 I3, post-create 실패 정직 보고 컨벤션)."""


def save(conn, iid, name, data, note="", *, at=None):
    """첨부 한 건 저장 → fid. 이슈가 없으면 None. DB 행 먼저, 파일 실패 시
    행 롤백 — 순서·이유 모두 issue_report.save 와 같다. 롤백 자체가 죽으면
    (3-writer 락 등) PartialSave 로 구분해 올린다. `at` 은 첨부의 원래 시각이고 없으면 지금이다
    (`tracker.add_file` 의 같은 인자, 이슈 #2294 판 B 3.3).

    **서버 먼저(이슈 #2294 판 C 3.5).** 합류한 콘솔의 팀 이슈면 서버에 먼저 올려 서버 번호로 넣는다. 그 뒤 본문 쓰기가
    실패하면 행을 지우지 않고(`PartialSave` 도 아니다 — 본문은 서버에 있다) 내려받기 줄을 세우고 fid 를 돌려준다.
    못 닿으면 지금 길(개인 번호대의 임시 첨부)이고 보낼 칸 줄에 그 요청을 얼린다. 다시 보내도 같을 거절이면 그 줄을 막는다."""
    if tracker.get(conn, iid) is None:
        return None
    frozen = None
    ts = tracker.teamsync_for_issue(conn, iid)
    if ts is not None:
        at = at or tracker._now()   # 서버 먼저와 임시 행이 같은 시각 — 다시 보내기가 같은 쿼리가 되게
        r, req = ts.send_first(conn, "file", {"issue_id": iid, "name": name, "note": note, "evidence": 0,
                                              "created": at, "data": data})
        got = ts.apply_file_created(conn, iid, r.body) if r.ok else None
        if got is not None:
            fid, sha = got
            try:
                _write(iid, fid, data)
                ok = True
            except OSError:
                ok = False      # 서버 행은 지울 수 없다 — 본문은 서버에서 받는다(spec 3.3 끝)
            ts.body_written(conn, "file", fid, iid, sha, ok)
            return fid
        frozen = ts.frozen(r, req)
    fid = tracker.add_file(conn, iid, name, len(data), note, at=at, frozen=frozen)
    try:
        _write(iid, fid, data)
    except OSError:
        try:
            tracker.delete_file(conn, iid, fid)
        except sqlite3.Error as e:
            raise PartialSave(str(e)) from e
        raise
    if frozen is not None:
        ts.hold_refused(conn, "file", fid, r)
    return fid


def _write(iid, fid, data):
    """본문을 `path_for(iid, fid)` 에 쓴다(700/600, 원자 교체) — 실패는 OSError."""
    os.makedirs(_dir(iid), mode=0o700, exist_ok=True)
    p = path_for(iid, fid)
    tmp = p + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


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
    tracker.refuse_team_locked(conn, "issue_file", iid, fid)   # 팀 이슈의 서버에 간 행(이슈 #2294 판 C 3.3)
    if tracker.get_file(conn, iid, fid) is None:
        return False
    tracker.delete_file(conn, iid, fid)
    for p in (path_for(iid, fid), small_path(iid, fid)):
        try:
            os.remove(p)
        except (OSError, ValueError):
            pass
    return True


def delete_all_files(iid):
    """이슈 삭제에 딸려 오는 정리 — issue_report.delete_all_files 와 같은 계약. 음성 메시지 소리(`voicefile`)도 함께 지운다."""
    voicefile.remove_issue(iid)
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

def upload_answer(results):
    """`store_files` 의 results → `{ok, uploaded, failed}`(JSON 답 칸)."""
    return {"ok": all(ok for _n, ok, _w in results),
            "uploaded": [n for n, ok, _w in results if ok],
            "failed": [{"name": n, "why": w} for n, ok, w in results if not ok]}


def store_files(conn, iid, form_files, notes, *, evidence=False):
    """한 번 제출의 파일들을 이슈 `iid` 에 저장한다 → (results, saved).

    `results` 는 파일마다 (이름, 저장됨?, 사유·크기), `saved` 는 저장한 것의 (이름, 경로, 설명, fid). 상한(파일 하나
    `MAX_FILE_BYTES`·한 번 `MAX_UPLOAD_BYTES`·개수 `MAX_UPLOAD_FILES`)과 0 바이트 거절은 이 한 자리에서 잰다 — 첨부 카드
    (`issue_file_view.handle_upload`)와 새 이슈 판의 한 번 길(`newissue.handle_post`, 이슈 #2344 판 3)이 같은 규칙을 쓰게 뺐다. 이슈가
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
