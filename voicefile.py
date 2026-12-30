"""음성 메시지의 녹음 소리 자리와 보존(이슈 #20346, 설계서 `specs/2026-12-11-20253-pan5-voice.md` 3.2·3.4).

소리는 첨부(`issue_file`)가 아니라 따로 둔 `<상태 뿌리>/voice/<이슈>/<대화 행 id>.webm` 에 둔다 — 생체 정보라 팀 서버로 안 가고
백업에 안 담기며 설정 `talk.voice_keep` 뒤에 지운다. 대화 행 id 는 관제소 하나에서 겹치지 않는다(AUTOINCREMENT). 이슈를
팀으로 올리면 아직 안 간 행이 새 번호로 옮겨 가고(`chatstt._follow`) 소리는 옛 번호 폴더에 남으므로, 이슈 폴더에 없으면
`voice/*/<행 id>.webm` 으로 찾는다.

`issue_file` 이 이 모듈을 싣으므로 가볍게 둔다 — 설정(`defaults`)은 쓰는 함수 안에서 싣는다.
"""
import datetime
import os
import shutil
import tempfile
import time

import wdhome

ROOT = None             # 시험이 갈아 끼운다. 비면 부를 때 상태 뿌리에서 끌어낸다(`root`)
KEEP_KEY = "talk.voice_keep"
HARD_DAYS = 7           # 어떤 행이든 이 날을 넘기면 지운다
ORPHAN_SECS = 3600      # 행이나 이슈가 없는 파일이 이 나이를 넘기면 지운다
_WEBM_HEAD = b"\x1a\x45\xdf\xa3"
_DAY = 86400


def root():
    """지금 소리 뿌리."""
    return ROOT or wdhome.path("voice")


def _dir(iid):
    return os.path.join(root(), str(int(iid)))


def path_for(iid, cid):
    """그 행의 소리가 설 자리(있는지는 안 본다)."""
    return os.path.join(_dir(iid), f"{int(cid)}.webm")


def is_webm(data):
    """webm(EBML) 머리인가."""
    return data[:4] == _WEBM_HEAD


def _private_dir(d):
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)


def _write(d, p, data):
    _private_dir(root())
    _private_dir(d)
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")       # 0600
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def save(iid, cid, data):
    """소리를 쓰고(폴더 0700·파일 0600, 원자 교체) 그 경로를 낸다. 못 쓰면 OSError."""
    d, p = _dir(iid), path_for(iid, cid)
    try:
        _write(d, p, data)
    except FileNotFoundError:       # 하루 정리가 빈 폴더를 걷는 사이 — 한 번 더
        _write(d, p, data)
    return p


def _issue_dirs():
    """뿌리 아래 이슈 폴더 경로들. 심링크는 안 따라간다."""
    try:
        with os.scandir(root()) as it:
            return [e.path for e in it if e.is_dir(follow_symlinks=False)]
    except OSError:
        return []


def _all(iid, cid):
    """그 행의 소리 파일들 — 그 이슈 폴더 것이 앞이다."""
    mine = path_for(iid, cid)
    name = os.path.basename(mine)
    paths = [mine] + [os.path.join(d, name) for d in _issue_dirs() if d != os.path.dirname(mine)]
    return [p for p in paths if not os.path.islink(os.path.dirname(p)) and not os.path.islink(p) and os.path.isfile(p)]


def may_have(created, now=None):
    """이때(ISO) 선 행이 소리를 가질 수 있나 — 보존 상한에 하루 정리의 간격을 더한 날을 넘겼으면 파일을 찾지 않는다(없는 소리는 모든 이슈 폴더를
    훑어야 없다고 안다). 때를 못 읽으면 있을 수 있다."""
    try:
        at = datetime.datetime.fromisoformat(created).timestamp()
    except (TypeError, ValueError):
        return True
    return (time.time() if now is None else now) - at < (HARD_DAYS + 2) * _DAY


def find(iid, cid):
    """그 행의 소리 경로, 없으면 None."""
    return next(iter(_all(iid, cid)), None)


def _unlink(path):
    try:
        os.remove(path)
    except OSError:
        return False
    return True


def remove(iid, cid):
    """그 행의 소리를 지운다. 없어도 말이 없다."""
    for p in _all(iid, cid):
        _unlink(p)


def remove_issue(iid):
    """이슈 삭제에 딸려 오는 정리."""
    try:
        shutil.rmtree(_dir(iid))
    except (OSError, ValueError):
        pass


def _keep_days(conn):
    import defaults
    return int(defaults.get(conn, KEEP_KEY))


def after_text(conn, iid, cid):
    """받아쓴 글이 행에 선 뒤 부른다 — 설정이 「바로 지운다」면 소리를 지운다."""
    if _keep_days(conn) == 0:
        remove(iid, cid)


def _expired(conn, name, age, days):
    """지울 파일인가. `name` 은 파일 이름, `age` 는 초, `days` 는 설정 날수."""
    if age > HARD_DAYS * _DAY:
        return True
    stem, ext = os.path.splitext(name)
    row = None
    if ext == ".webm" and stem.isdigit():
        # 이슈를 지워도 대화 행은 남고, 팀으로 올려 번호가 바뀐 이슈의 소리는 옛 폴더에 있다 — 이슈가 없으면 행이 없는 것과 같다
        row = conn.execute("SELECT state, voice_dur, text, issue_id FROM issue_session_chat WHERE id=?", (int(stem),)).fetchone()
        if row is not None and conn.execute("SELECT 1 FROM issue WHERE id=?", (row[3],)).fetchone() is None:
            row = None
    if row is None:
        return age > ORPHAN_SECS
    # 받아쓰는 중(`stt`)과 실패한 받아쓰기는 다시 받아쓸 소리라 상한까지 둔다
    waiting = row[0] == "stt" or (row[0] == "failed" and row[1] > 0 and row[2] == "")
    return not waiting and age > days * _DAY


def prune(conn, now=None):
    """보존 기한이 지난 소리를 지우고 빈 폴더를 걷는다 — 지운 파일 수."""
    now = time.time() if now is None else now
    dirs = _issue_dirs()
    if not dirs:
        return 0
    days, n = _keep_days(conn), 0
    for d in dirs:
        try:
            with os.scandir(d) as it:
                files = [e for e in it if e.is_file(follow_symlinks=False)]
        except OSError:
            continue
        for e in files:
            try:
                age = now - e.stat(follow_symlinks=False).st_mtime
            except OSError:
                continue
            if _expired(conn, e.name, age, days) and _unlink(e.path):
                n += 1
        try:
            os.rmdir(d)     # 빈 폴더만 지워진다
        except OSError:
            pass
    return n
