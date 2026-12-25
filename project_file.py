"""project_file — 프로젝트 첨부 파일 보관·내려받기(이슈 #240 1항).

`issue_file` 의 **project_id 축 미러**다. 프로젝트에 참고자료(제안서·캡처·
고객 회신)를 붙여 두면, 그 프로젝트에 연결된 이슈로 발사되는 세션의 프롬프트에
내려받기 명령이 실린다 — 이슈 첨부와 같은 목적, 다른 축.

파서·내려받기 헤더·크기 표기·셸 이스케이프·상한은 전부 `issue_file` 에서
가져다 쓴다(같은 계약을 두 벌 두지 않는다). 새로 드는 것은 **저장 루트·표·
라우트·카드**뿐이다.

저장 루트는 이슈 첨부와 **분리**한다(`~/.watchdog/project-files`) — 같은 루트에
두면 `<int>` 폴더가 이슈 id 와 프로젝트 id 로 충돌한다(이슈 #7 첨부와 프로젝트
#7 첨부가 한 폴더에 섞여 fid 가 겹치는 순간 남의 파일을 내려준다).

**내려받기 전용**(인라인 렌더 금지)인 이유는 issue_file 모듈 주석 그대로다."""
import os
import shutil
import sqlite3

import issue_file
import issue_file_view
import prompt_pieces
import tracker
import ui
from config import OPS_SVC_BASE
from issue_file import PartialSave, _size_label, _sq  # noqa: F401
from issue_file_view import download_headers  # noqa: F401
import wdhome

FILES_DIR = os.environ.get("WATCHDOG_PROJECT_FILES_DIR",
                           wdhome.path("project-files"))

# 상한은 이슈 첨부와 공유 — console.post_max_bytes 가 issue_file 값을 그대로 쓴다.
MAX_FILE_BYTES = issue_file.MAX_FILE_BYTES


def _dir(pid):
    return os.path.join(FILES_DIR, str(int(pid)))


def path_for(pid, fid):
    """저장 경로 — 두 인자 int() 강제(issue_file.path_for 와 같은 계약)."""
    return os.path.join(_dir(pid), str(int(fid)))


def save(conn, pid, name, data, note=""):
    """첨부 한 건 저장 → fid. 프로젝트가 없으면 None. DB 행 먼저, 파일 실패 시
    행 롤백, 롤백까지 죽으면 PartialSave — issue_file.save 와 같다."""
    if tracker.project_get(conn, int(pid)) is None:
        return None
    fid = tracker.add_project_file(conn, pid, name, len(data), note)
    try:
        os.makedirs(_dir(pid), mode=0o700, exist_ok=True)
        p = path_for(pid, fid)
        tmp = p + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
    except OSError:
        try:
            tracker.delete_project_file(conn, pid, fid)
        except sqlite3.Error as e:
            raise PartialSave(str(e)) from e
        raise
    return fid


def read(conn, pid, fid):
    """본문 바이트 — 그 프로젝트 소속 행이 있을 때만. 없으면 None."""
    if tracker.get_project_file(conn, pid, fid) is None:
        return None
    try:
        with open(path_for(pid, fid), "rb") as f:
            return f.read()
    except (OSError, ValueError):
        return None


def delete(conn, pid, fid):
    """행 + 파일. 행 먼저(issue_file.delete 와 같은 순서·이유)."""
    if tracker.get_project_file(conn, pid, fid) is None:
        return False
    tracker.delete_project_file(conn, pid, fid)
    try:
        os.remove(path_for(pid, fid))
    except (OSError, ValueError):
        pass
    return True


def delete_all_files(pid):
    """프로젝트 삭제에 딸려 오는 정리 — 행은 tracker.project_delete 가 지운다."""
    try:
        shutil.rmtree(_dir(pid))
    except (OSError, ValueError):
        pass


# ── 핸들러·카드·프롬프트 ────────────────────────────────────────────────

def handle_upload(key, form_fields, form_files):
    """POST /projects/<key>/file (multipart) — (code, body, location).
    토큰 검증은 console 몫(issue_file_view.handle_upload 와 같은 분업)."""
    if not form_files:
        return 200, ui.page(
            "프로젝트", ui.alert("올릴 파일이 없다", "파일을 고르고 다시 눌러라.")
            + _back(key), active="/projects"), ""
    f = form_files[0]
    if not f["data"]:
        return 200, ui.page(
            "프로젝트", ui.alert("빈 파일이다", "0 바이트는 저장하지 않는다.")
            + _back(key), active="/projects"), ""
    try:
        conn = tracker.connect()
        try:
            row = tracker.project_get(conn, key)
            if row is None:
                return 404, ui.page("프로젝트", ui.empty("없는 프로젝트다"),
                                    active="/projects"), ""
            note = (form_fields.get("note") or [""])[0]
            fid = save(conn, row["id"], f["filename"], f["data"], note)
        finally:
            conn.close()
    except PartialSave as e:
        # 파일은 안 남고 메타 행만 남았을 수 있다 — "아무것도 안 바뀜"은
        # 거짓이다(issue_file 과 같은 정직 보고).
        return 200, ui.page(
            "프로젝트", ui.alert("저장 실패 — 목록에 빈 첨부가 남았을 수 있다",
                             str(e) or "롤백 실패",
                             "파일은 저장되지 않았다. 목록에 내려받기가 안 되는 "
                             "첨부가 보이면 삭제 버튼으로 지워라.")
            + _back(key), active="/projects"), ""
    except (OSError, sqlite3.Error) as e:
        return 200, ui.page(
            "프로젝트", ui.alert("저장하지 못했다", str(e) or e.__class__.__name__,
                             "다시 시도해라 — 아무것도 바뀌지 않았다.")
            + _back(key), active="/projects"), ""
    if fid is None:
        return 404, ui.page("프로젝트", ui.empty("없는 프로젝트다"),
                            active="/projects"), ""
    return 200, "", f"/projects/{key}"


def handle_note(key, fid, form):
    """POST /projects/<key>/file/<fid>/note — issue_file_view.handle_note 의 프로젝트 축 미러(이슈 #1288)."""
    note = (form.get("note") or [""])[0]
    try:
        conn = tracker.connect()
        try:
            row = tracker.project_get(conn, key)
            if row is None:
                return 404, ui.page("프로젝트", ui.empty("없는 프로젝트다"),
                                    active="/projects"), ""
            saved = tracker.set_project_file_note(conn, row["id"], fid, note)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 200, ui.page(
            "프로젝트", ui.alert("저장하지 못했다", str(e) or e.__class__.__name__,
                             "다시 시도해라 — 아무것도 바뀌지 않았다.")
            + _back(key), active="/projects"), ""
    if not saved:
        return 404, ui.page("프로젝트", issue_file_view.note_gone(note) + _back(key), active="/projects"), ""
    return 200, "", f"/projects/{key}#file{int(fid)}"


def _back(key):
    return (f'<p class="meta"><a href="{ui.base()}/projects/{ui.esc(key)}">'
            '← 이 프로젝트로 돌아가기</a></p>')


def prompt_block(key, rows):
    """발사 프롬프트의 프로젝트 첨부 절('' 또는 '\\n첨부 파일…\\n'). 첨부 없는
    프로젝트는 빈 문자열 — 종전 프롬프트와 바이트 동일(기존 테스트가 고정)."""
    if not rows:
        return ""
    lines = "\n".join(
        f"- {issue_file_view.prompt_label(r)} ({_size_label(r['bytes'])}) → "
        f"{{wd_curl}} -s -o {prompt_pieces.protect(_sq(r['name']))} "
        f"'{OPS_SVC_BASE}/projects/{key}/file/{r['id']}'"
        for r in rows)
    return f'\n프로젝트 첨부 파일(참고자료 — 내려받아 확인하라):\n{lines}\n'


def render_card(token, key, rows):
    """프로젝트 상세의 첨부 카드 — issue_file_view.render_card 와 같은 모양. 첨부가 없으면 카드 대신 접이 한 줄(`ui.empty_fold`)이다.

    두 접이에 `data-fresh-ok` 를 달지 않는다 — 고른 파일은 신선도가 「친 것」으로 못 세니(`web/fresh.js` `NOVAL`) 편 접이가 다시 받기를 막는다."""
    k = ui.esc(key)
    items = "".join(
        f'<div class="row" id="file{int(r["id"])}">'
        + issue_file_view.row_main(r, f'/projects/{k}/file/{r["id"]}', token=token,
                              note_action=f'/projects/{k}/file/{r["id"]}/note')
        + f'<form action="{ui.base()}/projects/{k}/file/{r["id"]}/delete" '
        'method="post" onsubmit="return confirm(\'이 첨부를 지울까요? '
        '되돌릴 수 없습니다\')">'
        f'{ui.hidden("token", token)}'
        f'<button type="submit" class="btn sm danger" aria-label="첨부 지우기"{ui.tip("이 첨부 파일을 지운다")}>'
        f'{ui.icon("delete")}</button>'
        '</form></div>' for r in rows)
    form = (f'<form data-share-at="file:p:{k}" action="{ui.base()}/projects/{k}/file" method="post" '
            f'enctype="multipart/form-data" data-draft="file-up:p:{k}">'
            f'{ui.hidden("token", token)}'
            '<input type="file" name="file">'
            f'<input type="text" name="note" maxlength="{tracker.FILE_NOTE_MAX}" '
            'placeholder="설명 (선택) — 무슨 파일인지 한 줄, 예: KB 일정표 사진">'
            '<div class="btns"><button type="submit" class="btn wide"'
            + ui.tip("이 프로젝트의 참고자료로 붙인다 — 연결 이슈로 발사되는 세션의 프롬프트에 내려받기 명령이 실린다")
            + f'>{ui.icon("upload")} 올리기</button></div></form>')
    if not rows:
        return ui.empty_fold("attach_file", "첨부 없음", "추가", "file-none", form)
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("attach_file")} 첨부 파일</span>'
            f'{ui.pill("idle", str(len(rows)))}</div><div class="rows">{items}</div>'
            '<details class="fold-inline" data-keep-tab="file-add">'
            f'<summary>{ui.icon("add")} 파일 올리기</summary>{form}</details></div>')
