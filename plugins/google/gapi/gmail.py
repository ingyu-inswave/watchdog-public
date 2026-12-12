#!/usr/bin/env python3
"""Gmail IMAP CLI - 메일 읽기/검색/답장 도구"""

import datetime
import imaplib
import smtplib
import email
import email.utils
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email.mime.image import MIMEImage
from email import encoders
from email.header import Header, decode_header
import argparse
import json
import mimetypes
import os
import re
import shlex
import sys
import time

import gpaths

# 앱 비밀번호는 스크립트 옆이 아니라 상태 자리에 있다(판 F) — 자리 규칙은 gpaths.py.
CONFIG_PATH = gpaths.state_path("config.json")


def load_config():
    if not os.path.exists(CONFIG_PATH):
        print("설정 파일이 없습니다. 먼저 setup을 실행하세요:")
        # 자리표시를 `<…>` 로 둔다 — `YOUR_APP_PASSWORD` 형태는 secret-scrub 의
        # 비밀번호 자리 패턴에 걸려 **커밋본에서만** `[REDACTED-CLI-PASSWORD]` 로
        # 바뀐다. 작업 트리는 멀쩡해 보이므로 그 훼손은 조용하다(2026-09-22 실측).
        print("  python3 gmail.py setup --email <메일주소> --password <앱 비밀번호>")
        sys.exit(1)
    with open(CONFIG_PATH) as f:
        return json.load(f)


def save_config(email_addr, password):
    config = {"email": email_addr, "password": password}
    gpaths.ensure_parent(CONFIG_PATH)
    with open(CONFIG_PATH, "w") as f:
        json.dump(config, f)
    os.chmod(CONFIG_PATH, 0o600)
    print(f"설정 저장 완료: {CONFIG_PATH}")


def decode_mime_header(value):
    if value is None:
        return ""
    parts = decode_header(value)
    result = []
    for part, charset in parts:
        if isinstance(part, bytes):
            result.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            result.append(part)
    return "".join(result)


def get_body(msg):
    if msg.is_multipart():
        for part in msg.walk():
            content_type = part.get_content_type()
            if content_type == "text/plain":
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset() or "utf-8"
                    return payload.decode(charset, errors="replace")
        # plain text 없으면 html fallback
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset() or "utf-8"
                    return "[HTML]\n" + payload.decode(charset, errors="replace")
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            return payload.decode(charset, errors="replace")
    return "(본문 없음)"


# ── 첨부(이슈 #1461) ──────────────────────────────────────────────────────
# read 가 본문만 찍어 첨부가 있다는 사실이 통째로 안 보였다(2026-11-04 실측 —
# 209KB xml 첨부를 세션이 놓쳤다). 그래서 read 는 본문 뒤에 첨부 목록을
# **항상** 찍는다. 없으면 「첨부 없음」 한 줄 — 비어 있는 것과 안 본 것을 가른다.

ATTACH_SEP = "=" * 60


def _part_filename(part):
    """파트 파일명 → 사람이 읽는 글자. RFC 2231(filename*=) 은 get_filename 이
    풀고, RFC 2047(=?UTF-8?B?…?=) 인코딩어는 decode_mime_header 가 푼다."""
    name = part.get_filename()
    if not name:
        name = part.get_param("name")
        if isinstance(name, tuple):                       # RFC 2231 3-튜플
            name = email.utils.collapse_rfc2231_value(name)
    return decode_mime_header(name) if name else ""


def _part_bytes(part):
    if part.get_content_type() == "message/rfc822":
        inner = part.get_payload()
        if isinstance(inner, list) and inner:
            return inner[0].as_bytes()
        return b""
    return part.get_payload(decode=True) or b""


def collect_parts(msg):
    """메시지 → (첨부, 인라인) 두 목록. 각 원소는 {name,size,ctype,cid,part}.

    - 첨부: disposition 이 attachment 이거나, 파일명이 있는데 inline+Content-ID
      (본문에 박힌 그림) 가 아닌 파트. 첨부된 메일(message/rfc822)도 첨부 하나로
      세고 그 안으로는 내려가지 않는다 — 내려가면 그 메일의 본문이 섞인다.
    - 인라인: Content-ID 가 있고 disposition 이 attachment 가 아닌 비텍스트 파트
      (서명 로고 등). 본문 그림이라 첨부와 따로 보인다.
    - 파일명 없는 text/plain·text/html 은 본문이라 어느 쪽에도 안 든다."""
    attachments, inline = [], []

    def visit(part):
        ctype = part.get_content_type()
        if part.is_multipart() and ctype != "message/rfc822":
            for sub in part.get_payload():
                visit(sub)
            return
        disp = (part.get_content_disposition() or "").lower()
        name = _part_filename(part)
        cid = (part.get("Content-ID") or "").strip().strip("<>")
        if disp != "attachment" and cid and not ctype.startswith("text/"):
            bucket = inline
        elif disp == "attachment" or name or ctype == "message/rfc822":
            bucket = attachments
        else:
            return                                        # 본문 파트
        bucket.append({"name": name, "size": len(_part_bytes(part)),
                       "ctype": ctype, "cid": cid, "part": part})

    if msg.is_multipart():
        for sub in msg.get_payload():
            visit(sub)
    return attachments, inline


def human_size(n):
    if n < 1024:
        return f"{n}B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f}KB"
    return f"{n / 1024 / 1024:.1f}MB"


def format_parts(attachments, inline):
    """read 출력 끝에 붙는 첨부 절. 줄 형식은 assist.parse_read 가 읽는다."""
    lines = [ATTACH_SEP]
    if attachments:
        lines.append(f"첨부 {len(attachments)}개:")
        for i, a in enumerate(attachments, 1):
            lines.append(f"  [{i}] {a['name'] or '(이름 없음)'} · "
                         f"{human_size(a['size'])} · {a['ctype']}")
    else:
        lines.append("첨부 없음")
    if inline:
        lines.append(f"인라인 이미지 {len(inline)}개(본문에 박힌 그림 — 첨부 아님):")
        for i, a in enumerate(inline, 1):
            lines.append(f"  [i{i}] {a['name'] or '(이름 없음)'} · "
                         f"{human_size(a['size'])} · {a['ctype']} · cid:{a['cid']}")
    return "\n".join(lines)


def safe_filename(name, index):
    """보낸 사람이 정한 파일명 → 폴더 밖으로 못 나가는 basename.

    `../../x`·`C:\\x\\y`·`/etc/passwd` 같은 이름은 마지막 조각만 남긴다. 빈 이름,
    `.`·`..`, 숨김 접두 점은 `attachment-<번호>` 로 바꾸거나 점을 뗀다. 제어
    문자는 `_` 로."""
    base = (name or "").replace("\\", "/").split("/")[-1]
    base = re.sub(r"[\x00-\x1f\x7f]", "_", base).strip().lstrip(".")
    return base or f"attachment-{index}"


def save_attachments(attachments, folder, out=print):
    """첨부를 folder 에 쓴다. 같은 이름이 있으면 덮지 않고 ` (2)` 를 붙인다.
    돌려주는 값은 [(경로, 크기)]."""
    folder = os.path.abspath(os.path.expanduser(folder))
    os.makedirs(folder, exist_ok=True)
    saved = []
    for i, a in enumerate(attachments, 1):
        fname = safe_filename(a["name"], i)
        stem, ext = os.path.splitext(fname)
        path, n = os.path.join(folder, fname), 1
        while os.path.lexists(path):
            n += 1
            path = os.path.join(folder, f"{stem} ({n}){ext}")
        data = _part_bytes(a["part"])
        # O_EXCL — exists 검사와 쓰기 사이에 끼어든 파일·심링크를 덮지 않는다.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        saved.append((path, len(data)))
        out(f"저장: {path} · {human_size(len(data))}")
    if not attachments:
        out("저장할 첨부가 없습니다.")
    return saved


def count_attachments_bodystructure(bs):
    """BODYSTRUCTURE 응답 조각 → 첨부 수(disposition "attachment" 개수)."""
    return len(re.findall(rb'\(\s*"attachment"', bs or b"", re.I))


def _fetch_attach_counts(imap, ids):
    """목록용 첨부 수 — **별도 FETCH 한 번**으로 받는다. 헤더 FETCH 에 얹으면
    BODYSTRUCTURE 안 리터럴({n})이 튜플을 쪼개 _parse_fetch_batch 가 그 통을
    통째로 버릴 수 있어서다. 응답 조각을 이어 붙여 시퀀스 번호로 다시 자른다.
    실패하면 {} — 목록 자체는 첨부 표시 없이 그대로 나간다."""
    try:
        status, data = imap.fetch(b",".join(ids), "(BODYSTRUCTURE)")
    except Exception:                                    # noqa: BLE001
        return {}
    if status != "OK":
        return {}
    blob = b""
    for item in data or []:
        if isinstance(item, tuple):
            blob += b" ".join(x for x in item if isinstance(x, bytes)) + b" "
        elif isinstance(item, bytes):
            blob += item + b" "
    out = {}
    marks = list(re.finditer(rb"(?:^|\s)(\d+) \(BODYSTRUCTURE", blob))
    for k, m in enumerate(marks):
        end = marks[k + 1].start() if k + 1 < len(marks) else len(blob)
        out[int(m.group(1))] = count_attachments_bodystructure(blob[m.end():end])
    return out


def connect_imap(config):
    imap = imaplib.IMAP4_SSL("imap.gmail.com")
    imap.login(config["email"], config["password"])
    return imap


def get_drafts_folder(imap):
    """IMAP LIST에서 \\Drafts 플래그가 있는 폴더 이름을 찾는다."""
    status, folders = imap.list()
    for f in folders:
        decoded = f.decode()
        if "\\Drafts" in decoded:
            # '"[Gmail]/&x4TC3Lz0rQDVaA-"' 같은 형태에서 폴더명 추출
            name = decoded.split(' "/" ')[-1].strip('"')
            return f'"{name}"'
    return '"[Gmail]/Drafts"'


def cmd_list(args):
    config = load_config()
    imap = connect_imap(config)
    folder = getattr(args, 'folder', None) or "INBOX"
    folder = _resolve_folder(imap, folder)
    imap.select('"' + folder + '"')

    if args.query:
        # Gmail IMAP 검색 — 검색어는 명령 문자열에 넣지 않고 UTF-8 literal 로 싣는다.
        # imaplib 은 명령 인자를 ASCII 로 인코딩해 한글 검색어에서 UnicodeEncodeError
        # 로 죽는다(이슈 #1702). literal 이면 따옴표 이스케이프도 필요 없다.
        imap.literal = args.query.encode("utf-8")
        status, data = imap.search("UTF-8", "X-GM-RAW")
    elif args.unread:
        status, data = imap.search(None, "UNSEEN")
    else:
        status, data = imap.search(None, "ALL")

    ids = data[0].split()
    if not ids:
        print("메일이 없습니다.")
        imap.logout()
        return

    # 최신순으로 제한
    ids = ids[-args.limit:]
    ids.reverse()

    # 통마다 FETCH 한 번(N+1)은 20통 실측 9.2초로 목록을 지배했다(2026-08-14).
    # 한 번의 FETCH 로 전부 받고, 서버가 시퀀스 오름차순으로 답하므로 출력은
    # ids(최신순) 순서로 되맞춘다. 출력 형식은 종전과 동일해야 한다 —
    # 관제소 assist.parse_mail 이 이 블록 형식을 그대로 읽는다(불변 계약).
    # `--with-meta` 는 INTERNALDATE 도 받는다 — **임시보관함 초안엔 Date 헤더가
    # 없다**(IMAP APPEND 로 넣기 때문. 2026-09-22 실측: 초안 25통 전부 `[UID:n] `
    # 뒤가 비었다). 초안이 며칠 묵었는지 재려면 서버가 든 수신시각밖에 없다.
    meta_on = getattr(args, "with_meta", False)
    fields = "FROM SUBJECT DATE MESSAGE-ID" if meta_on else "FROM SUBJECT DATE"
    items = f"(BODY.PEEK[HEADER.FIELDS ({fields})] FLAGS"
    items += " INTERNALDATE X-GM-THRID)" if meta_on else ")"
    status, msg_data = imap.fetch(b",".join(ids), items)
    batch = _parse_fetch_batch(msg_data)
    attach = _fetch_attach_counts(imap, ids)
    for mid in ids:
        got = batch.get(int(mid))
        if not got:
            continue
        raw, meta = got
        msg = email.message_from_bytes(raw)

        subject = decode_mime_header(msg["Subject"])
        sender = decode_mime_header(msg["From"])
        date = msg["Date"] or ""

        print(f"[UID:{mid.decode()}] {date}")
        print(f"  From: {sender}")
        print(f"  Subject: {subject}")
        # 첨부가 있을 때만 붙는 줄 — assist.parse_mail 은 모르는 접두를 버린다.
        if attach.get(int(mid)):
            print(f"  📎 첨부 {attach[int(mid)]}개")
        if getattr(args, "with_meta", False):
            seen = False
            fmatch = re.search(rb"FLAGS \(([^)]*)\)", meta)
            if fmatch and rb"\Seen" in fmatch.group(1):
                seen = True
            print(f"  Message-ID: {msg.get('Message-ID') or ''}")
            print(f"  Unread: {'no' if seen else 'yes'}")
            # 줄을 **뒤에** 더한다 — 앞 세 줄은 구형식 불변 계약이고
            # assist.parse_mail 은 모르는 접두를 버리므로 기존 독자는 안 바뀐다.
            print(f"  Internal-Date: {_internal_date(meta)}")
            # 스레드 id(IMAP X-GM-THRID) — 같은 스레드 메일을 한 요건에 잇는 관제소 접수가 읽는다(이슈 #1556).
            # 못 읽으면 줄 자체를 내지 않는다 — 읽는 쪽이 빈 값으로 받는다.
            thread = _thread_id(meta)
            if thread:
                print(f"  Thread-Id: {thread}")
        print()

    imap.logout()


def _internal_date(meta):
    """FETCH 메타 bytes → INTERNALDATE 의 ISO 문자열(오프셋 포함). 못 읽으면 "".

    imaplib.Internaldate2tuple 은 `INTERNALDATE "..."` 를 **포함한** 응답 줄을
    통째로 받는 API 라 따로 잘라 넘기지 않는다. 그리고 돌려주는 struct_time 은
    UTC 가 아니라 **로컬시각**이다(`time.localtime` 을 거친다) — UTC 로 못박으면
    서울에서 9시간 어긋난 값이 나간다. 그래서 `time.mktime` 으로 로컬 해석해
    epoch 을 얻은 뒤 UTC aware 로 되돌린다."""
    if not meta:
        return ""
    try:
        tt = imaplib.Internaldate2tuple(meta)
    except Exception:                                    # noqa: BLE001
        return ""
    if not tt:
        return ""
    return datetime.datetime.fromtimestamp(
        time.mktime(tt), tz=datetime.timezone.utc).isoformat()


def _thread_id(meta):
    """FETCH 메타 bytes → Gmail 스레드 id(숫자 문자열). 못 읽으면 "".

    X-GM-THRID 는 Gmail 이 스레드마다 매기는 64비트 숫자다(2026-11-07 실측: `X-GM-THRID 1881145056616080985`).
    Message-ID 와 달리 같은 스레드의 모든 메일이 같은 값을 갖는다."""
    m = re.search(rb"X-GM-THRID (\d+)", meta or b"")
    return m.group(1).decode() if m else ""


def _fetch_thread_id(imap, seq):
    """메일 한 통의 스레드 id — 별도 FETCH 한 번. `read` 의 RFC822 응답 조각 사이에 속성이 끼는 자리를 피하려고
    따로 받는다(읽음 표시는 안 바뀐다). 실패하면 ""."""
    try:
        status, data = imap.fetch(seq if isinstance(seq, bytes) else str(seq).encode(), "(X-GM-THRID)")
    except Exception:                                    # noqa: BLE001
        return ""
    if status != "OK":
        return ""
    blob = b" ".join(x if isinstance(x, bytes) else b" ".join(y for y in x if isinstance(y, bytes))
                     for x in data or [] if isinstance(x, (bytes, tuple)))
    return _thread_id(blob)


def _parse_fetch_batch(data):
    """여러 통짜리 FETCH 응답 → {시퀀스번호: (헤더 bytes, 속성 bytes)}.

    imaplib 은 메시지마다 (프리픽스+리터럴) 튜플을 주는데, 리터럴 **뒤에** 남은
    속성(FLAGS 등)은 별도 bytes 원소로 이어진다 — Gmail 은 실제로 FLAGS 를
    앞뒤 어느 쪽에도 놓는다(단건 fetch 시절 코드도 두 곳을 나눠 봤다). 튜플만
    세면 뒤따르는 속성이 버려져 안읽음 판정이 조용히 무너지므로, 튜플 뒤
    bytes 를 직전 메시지의 속성에 잇는다.

    같은 시퀀스 번호의 튜플이 두 번 오면 뒤가 앞을 덮는다 — 리터럴 하나짜리
    FETCH 한 번엔 실제로 안 오는 형상이라 전제로 둔다."""
    out = {}
    cur = None
    for item in data or []:
        if isinstance(item, tuple) and len(item) >= 2:
            prefix = item[0] or b""
            try:
                cur = int(prefix.split(b" ", 1)[0])
            except ValueError:
                cur = None
                continue
            out[cur] = [item[1] or b"", prefix]
        elif isinstance(item, bytes) and cur is not None:
            out[cur][1] += b" " + item
    return {k: (raw, meta) for k, (raw, meta) in out.items()}


def _resolve_folder(imap, folder_name):
    """폴더 단축명을 IMAP 실제 폴더명으로 변환한다."""
    flag_map = {
        "sent": "\\Sent",
        "drafts": "\\Drafts",
        "all": "\\All",
        "trash": "\\Trash",
        "spam": "\\Junk",
    }
    if folder_name in flag_map:
        target_flag = flag_map[folder_name]
        status, folders = imap.list()
        for f in folders:
            decoded = f.decode()
            if target_flag in decoded:
                return decoded.split(' "/" ')[-1].strip('"')
    return folder_name


class DraftDeleteError(Exception):
    """delete-draft 가 멈춘 이유. 메시지는 사용자에게 그대로 보인다."""


class DraftSaveError(Exception):
    """초안 저장(APPEND) 자체가 실패했다 — 새 판이 없다."""


def _uid_search_all(imap):
    status, data = imap.uid("SEARCH", None, "ALL")
    if status != "OK":
        raise DraftDeleteError(f"UID SEARCH 실패: {status} {data}")
    return set((data[0] or b"").split())


def delete_drafts(imap, seqs, subject, execute=False, out=print, expect_uids=None):
    """임시보관함에서 순번 seqs 의 초안을 지우고 지운 UID 목록을 돌려준다.

    순번은 list 가 찍는 [UID:n] 이다(이름과 달리 순번). 순번은 맨 앞 FETCH 에서
    한 번만 쓴다 — 같은 세션에서 UID 와 제목을 받아 제목을 대조하고, 그 뒤로는
    UID 명령만 쓴다. Gmail 은 Drafts 에서 COPY 하는 순간 라벨을 떼어 뒤 메시지
    순번을 당기므로, 순번으로 STORE 하면 바로 다음 초안에 붙는다(gmail
    CLAUDE.md 함정 ⑤). UID 는 COPY 뒤에도 안 밀린다.

    순번은 미리보기와 실행 사이에도 밀린다 — 사람이 Gmail 에서 초안을 열어 다시
    저장하면 새 UID 로 바뀌며 자리가 움직여, 같은 제목의 다른 판이 그 순번에 온다
    (#2017). 그래서 실행(execute=True)은 미리보기가 찍은 UID 를 expect_uids 로
    받아야 하고, 지금 해석한 UID 집합이 그와 다르면 아무것도 바꾸지 않고 멈춘다.

    execute=False 면 대조까지만 하고 아무것도 바꾸지 않는다. IMAP 은 status 를
    안 보면 fail-open 이라(함정 ④) 응답마다 확인하고, 끝나면 사라진 UID 집합이
    지우려던 집합과 같은지 대조한다."""
    drafts = get_drafts_folder(imap)
    trash = _resolve_folder(imap, "trash")
    if trash == "trash":
        raise DraftDeleteError("LIST 에 \\Trash 플래그 폴더가 없다 — 휴지통을 못 찾았다")
    trash = '"' + trash + '"'
    status, _ = imap.select(drafts)
    if status != "OK":
        raise DraftDeleteError(f"임시보관함 SELECT 실패: {status}")

    seqs = sorted({int(s) for s in seqs})
    status, data = imap.fetch(",".join(map(str, seqs)),
                              "(UID BODY.PEEK[HEADER.FIELDS (SUBJECT)])")
    if status != "OK":
        raise DraftDeleteError(f"FETCH 실패: {status} {data}")
    found = {}
    for item in data or []:
        if not (isinstance(item, tuple) and len(item) >= 2):
            continue
        m = re.match(rb"(\d+) \(.*?\bUID (\d+)", item[0] or b"")
        if not m:
            continue
        got = decode_mime_header(email.message_from_bytes(item[1] or b"")["Subject"])
        found[int(m.group(1))] = (m.group(2), got)

    missing = [s for s in seqs if s not in found]
    if missing:
        raise DraftDeleteError(f"임시보관함에 없는 순번: {missing}")
    for s in seqs:
        uid, got = found[s]
        out(f"{'  ' if got == subject else '✗ '}순번 {s} → UID {uid.decode()}  {got}")
    wrong = [s for s in seqs if found[s][1] != subject]
    if wrong:
        raise DraftDeleteError(f"제목이 다른 초안 {len(wrong)}건이 있어 멈췄다(바뀐 것 없음)")

    uids = [found[s][0] for s in seqs]
    uid_text = " ".join(u.decode() for u in uids)
    if expect_uids is not None:
        expected = {str(u).strip() for u in expect_uids}
        if expected != {u.decode() for u in uids}:
            raise DraftDeleteError(
                f"UID 가 미리보기와 다르다 — 기대 {' '.join(sorted(expected))}, "
                f"지금 순번이 가리키는 것 {uid_text}. 그 사이 초안이 바뀌어 순번이 밀렸다"
                "(바뀐 것 없음). 미리보기부터 다시 하라")
    elif execute:
        raise DraftDeleteError("--yes 에는 --expect-uid 가 필요하다 — 미리보기가 찍은 "
                               "UID 를 그대로 넘겨라(바뀐 것 없음)")
    before = _uid_search_all(imap)
    if not execute:
        seq_text = " ".join(map(str, seqs))
        out(f"미리보기: {len(uids)}건을 지운다(임시보관함 {len(before)}건 → "
            f"{len(before) - len(uids)}건). 실행은 --yes --expect-uid {uid_text}")
        out(f"  다음 명령: delete-draft {seq_text} --subject {shlex.quote(subject)} "
            f"--yes --expect-uid {uid_text}")
        return []

    after = _trash_uids(imap, uids, trash, before)
    out(f"지웠다: {len(uids)}건 UID {uid_text}(임시보관함 {len(before)}건 → {len(after)}건, 휴지통 30일 보관)")
    return uids


def _trash_uids(imap, uids, trash, before):
    """선택된 임시보관함에서 uids 를 휴지통으로 옮기고 남은 UID 집합을 돌려준다.

    UID 로만 움직인다(순번은 COPY 순간 밀린다 — 함정 ⑤). 단계마다 status 를 보고
    (함정 ④), 끝나면 사라진 UID 가 uids 와 같은지 before 와 대조한다."""
    for uid in uids:
        status, data = imap.uid("COPY", uid, trash)
        if status != "OK":
            raise DraftDeleteError(f"UID {uid.decode()} 휴지통 COPY 실패({status} {data}) — "
                                   "여기서 멈췄다. 앞선 건은 이미 휴지통에 있다")
    for uid in uids:
        status, data = imap.uid("STORE", uid, "+FLAGS", "(\\Deleted)")
        if status != "OK":
            raise DraftDeleteError(f"UID {uid.decode()} STORE 실패: {status} {data}")
    status, data = imap.expunge()
    if status != "OK":
        raise DraftDeleteError(f"EXPUNGE 실패: {status} {data}")

    after = _uid_search_all(imap)
    gone = before - after
    if gone != set(uids):
        raise DraftDeleteError(
            f"건수 대조 실패 — 지우려던 {len(uids)}건, 사라진 것 {len(gone)}건"
            f"(UID {sorted(int(u) for u in gone)}). 휴지통을 확인하라")
    return after


# 도구가 넣은 초안의 갈래 표지(이슈 #2137). 같은 갈래의 새 판을 넣으면 옛판을 휴지통으로
# 옮긴다. 표지 없는 초안은 건드리지 않는다 — 사람이 Gmail 웹에서 고쳐 저장한 판은 Gmail 이
# 메시지를 새로 짜며 이 머리를 떨어뜨리므로(가정, 웹 편집은 실측 전), 사람 손이 닿은 판이 남는다.
FAMILY_HEADER = "X-Draft-Family"


def draft_place(msg):
    """리포트 「당신이 할 일」에 붙일 처리 자리(관제소 이슈 #2154) — `diff-report --next "<라벨>=<할 일> => <이 값>"`.
    Message-ID 가 아니라 제목으로 찾는다: 사람이 웹에서 초안을 고쳐 저장하면 메시지가 새로 짜여도 제목은 남는다.
    검색어 안 따옴표는 구 끝으로 읽히니 뺀다."""
    subject = (decode_mime_header(msg["Subject"]) or "").replace('"', " ").strip()
    return f'gmail:in:drafts subject:"{subject}"'


def save_draft(imap, msg, family, keep_old=False, out=print):
    """msg 를 임시보관함에 넣고, 같은 갈래(family)의 옛 초안을 휴지통으로 옮긴다.

    저장이 먼저고 정리는 그 뒤다 — 정리가 실패해도 새 판은 이미 있다(옛판이 남을 뿐).
    그래서 정리 실패는 DraftDeleteError 로 알리되 저장을 되돌리지 않는다. 돌려주는 값은
    휴지통으로 옮긴 옛판의 UID 목록이다."""
    msg[FAMILY_HEADER] = Header(family, "utf-8").encode()
    drafts = get_drafts_folder(imap)
    status, data = imap.append(drafts, "\\Draft", None, msg.as_bytes())
    if status != "OK":
        raise DraftSaveError(f"임시보관함 APPEND 실패: {status} {data}")
    out("임시보관함에 저장했습니다.")
    out(f"할 일 주소: {draft_place(msg)}")
    if keep_old:
        return []
    m = re.search(rb"APPENDUID \d+ (\d+)", (data or [b""])[0] or b"")
    if not m:
        raise DraftDeleteError("새 초안 UID 를 못 받아(APPENDUID 없음) 옛판 정리를 건너뛰었다")
    new_uid = m.group(1)

    trash = _resolve_folder(imap, "trash")
    if trash == "trash":
        raise DraftDeleteError("LIST 에 \\Trash 플래그 폴더가 없어 옛판 정리를 건너뛰었다")
    status, _ = imap.select(drafts)
    if status != "OK":
        raise DraftDeleteError(f"임시보관함 SELECT 실패: {status}")
    status, data = imap.uid("FETCH", "1:*",
                            f"(UID BODY.PEEK[HEADER.FIELDS (SUBJECT {FAMILY_HEADER.upper()})])")
    if status != "OK":
        raise DraftDeleteError(f"FETCH 실패: {status} {data}")
    subject = decode_mime_header(msg["Subject"])
    old, untagged = [], 0
    for item in data or []:
        if not (isinstance(item, tuple) and len(item) >= 2):
            continue
        um = re.search(rb"\bUID (\d+)", item[0] or b"")
        if not um or um.group(1) == new_uid:
            continue
        hdr = email.message_from_bytes(item[1] or b"")
        got = hdr[FAMILY_HEADER]
        if got is None:
            if decode_mime_header(hdr["Subject"]) == subject:
                untagged += 1
            continue
        if decode_mime_header(got) == family:
            old.append(um.group(1))
    if old:
        before = _uid_search_all(imap)
        _trash_uids(imap, old, '"' + trash + '"', before)
        out(f"같은 갈래 옛판 {len(old)}건을 휴지통으로 옮겼습니다(30일 보관): {family}")
    if untagged:
        out(f"같은 제목의 표지 없는 초안 {untagged}건은 남겼습니다(사람이 고친 판일 수 있음)")
    return old


def prune_drafts(imap, older_than_days, execute=False, now=None, out=print):
    """임시보관함에서 저장한 지 older_than_days 일 넘은 초안을 휴지통으로 옮긴다(이슈 #2138).

    나이는 INTERNALDATE 로 잰다 — 초안은 APPEND 로 들어가 Date 머리가 비어 있다(cmd_list
    주석). 수신시각을 못 읽은 초안은 나이를 모르니 건드리지 않고 `unmeasured` 로 센다. 한 통도
    못 읽었으면 재는 눈이 없어진 것이라 멈춘다 — 「옮길 것 없음」으로 흘리면 거짓 초록이다.

    execute=False 면 고르기까지만 한다. 고른 UID 는 같은 세션에서 바로 옮기고(순번을 쓰지 않는다),
    이동은 delete-draft 와 같은 `_trash_uids`(UID 로만, 전후 대조)다.

    돌려주는 dict: total(임시보관함 통수) · unmeasured · candidates([{uid, subject, internal}],
    오래된 순) · moved(옮긴 수, 미리보기면 0) · left(옮긴 뒤 통수)."""
    if older_than_days < 1:
        raise DraftDeleteError(f"--older-than 는 1 이상이어야 한다(받은 값 {older_than_days})")
    now = now or datetime.datetime.now(datetime.timezone.utc)
    cutoff = now - datetime.timedelta(days=older_than_days)
    drafts = get_drafts_folder(imap)
    trash = _resolve_folder(imap, "trash")
    if trash == "trash":
        raise DraftDeleteError("LIST 에 \\Trash 플래그 폴더가 없다 — 휴지통을 못 찾았다")
    status, _ = imap.select(drafts)
    if status != "OK":
        raise DraftDeleteError(f"임시보관함 SELECT 실패: {status}")

    before = _uid_search_all(imap)
    rows = []
    if before:
        # 빈 임시보관함에 `1:*` 를 보내지 않는다 — 서버에 따라 BAD 가 온다.
        status, data = imap.uid("FETCH", "1:*",
                                "(UID INTERNALDATE BODY.PEEK[HEADER.FIELDS (SUBJECT)])")
        if status != "OK":
            raise DraftDeleteError(f"FETCH 실패: {status} {data}")
        # 속성(INTERNALDATE 등)은 리터럴 앞이나 뒤에 온다 — `_parse_fetch_batch` 와 같은 이유로
        # 튜플 뒤 bytes 를 직전 메시지의 속성에 잇는다. 단 `<순번> (` 로 시작하는 bytes 는 리터럴 없이
        # 온 **다음 메시지의 응답 줄**이라 새 행을 연다 — 앞 행에 이으면 `Internaldate2tuple` 의 탐욕
        # 매치가 뒤 메시지의 시각을 앞 메시지 나이로 읽어 새 초안이 휴지통으로 간다(#2138 리뷰 재현).
        for item in data or []:
            if isinstance(item, tuple) and len(item) >= 2:
                rows.append([item[0] or b"", item[1] or b""])
            elif isinstance(item, bytes) and re.match(rb"\d+ \(", item):
                rows.append([item, b""])
            elif isinstance(item, bytes) and rows:
                rows[-1][0] += b" " + item
    unmeasured = 0
    measured = 0
    candidates = []
    for meta, raw in rows:
        um = re.search(rb"\bUID (\d+)", meta)
        if not um:
            continue
        # 한 행에 수신시각이 둘 이상이면 어느 메시지 것인지 모른다 — 나이를 모르는 것으로 둔다.
        at = (_parse_internal(_internal_date(meta))
              if len(re.findall(rb"\bINTERNALDATE\b", meta)) == 1 else None)
        if at is None:
            unmeasured += 1
            continue
        measured += 1
        if at < cutoff:
            candidates.append({
                "uid": um.group(1).decode(),
                "subject": decode_mime_header(email.message_from_bytes(raw)["Subject"]),
                "internal": at.isoformat(),
                "days": (now - at).days,
            })
    if before and not measured:
        # 초안이 있는데 나이를 잰 것이 0 — 응답 행이 비었거나 UID 를 못 찾은 경우도 여기 든다.
        raise DraftDeleteError(f"초안 {len(before)}통 — 수신시각을 한 통도 못 읽었다(바뀐 것 없음)")
    candidates.sort(key=lambda c: c["internal"])
    result = {"older_than": older_than_days, "total": len(before), "unmeasured": unmeasured,
              "candidates": candidates, "moved": 0, "left": len(before)}

    for c in candidates:
        out(f"  UID {c['uid']}  {c['internal'][:10]} ({c['days']}일)  {c['subject']}")
    note = f" · 수신시각 못 읽어 둔 것 {unmeasured}통" if unmeasured else ""
    if not candidates:
        out(f"{older_than_days}일 넘은 초안 없음(임시보관함 {len(before)}건){note}")
        return result
    if not execute:
        out(f"미리보기: {older_than_days}일 넘은 초안 {len(candidates)}건을 휴지통으로 옮긴다"
            f"(임시보관함 {len(before)}건 → {len(before) - len(candidates)}건){note}. "
            "실행은 --yes")
        return result

    uids = [c["uid"].encode() for c in candidates]
    after = _trash_uids(imap, uids, '"' + trash + '"', before)
    result["moved"], result["left"] = len(uids), len(after)
    out(f"옮겼다: {older_than_days}일 넘은 초안 {len(uids)}건을 휴지통으로"
        f"(임시보관함 {len(before)}건 → {len(after)}건, 휴지통 30일 보관){note}")
    return result


def _parse_internal(value):
    """`_internal_date` 의 ISO 문자열 → aware datetime. 빈 값·못 읽는 값은 None."""
    if not value:
        return None
    try:
        return datetime.datetime.fromisoformat(value)
    except ValueError:
        return None


def cmd_prune_drafts(args):
    config = load_config()
    imap = connect_imap(config)
    quiet = (lambda *_: None) if args.json else print
    try:
        result = prune_drafts(imap, args.older_than, execute=args.yes, out=quiet)
    except DraftDeleteError as e:
        print(f"멈춤: {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        # 옮긴 뒤 logout 이 깨져도 결과 줄은 나가야 한다 — 안 나가면 잡이 실패로 읽고 건수 알림이 사라진다.
        try:
            imap.logout()
        except Exception:                                # noqa: BLE001
            pass
    if args.json:
        print(json.dumps(result, ensure_ascii=False))


def cmd_delete_draft(args):
    config = load_config()
    imap = connect_imap(config)
    try:
        delete_drafts(imap, args.seq, args.subject, execute=args.yes,
                      expect_uids=args.expect_uid)
    except DraftDeleteError as e:
        print(f"멈춤: {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        imap.logout()


def cmd_read(args):
    config = load_config()
    imap = connect_imap(config)
    folder = getattr(args, 'folder', None) or "INBOX"
    resolved = _resolve_folder(imap, folder)
    imap.select('"' + resolved + '"')

    uid = args.uid
    status, msg_data = imap.fetch(uid.encode(), "(RFC822)")
    if status != "OK":
        print(f"메일을 찾을 수 없습니다: UID {uid}")
        imap.logout()
        return

    raw = msg_data[0][1]
    msg = email.message_from_bytes(raw)

    print(f"From: {decode_mime_header(msg['From'])}")
    print(f"To: {decode_mime_header(msg['To'])}")
    if msg["Cc"]:
        print(f"Cc: {decode_mime_header(msg['Cc'])}")
    print(f"Date: {msg['Date']}")
    print(f"Subject: {decode_mime_header(msg['Subject'])}")
    print(f"Message-ID: {msg['Message-ID']}")
    thread = _fetch_thread_id(imap, uid)
    if thread:
        print(f"Thread-Id: {thread}")
    print("-" * 60)
    print(get_body(msg))
    attachments, inline = collect_parts(msg)
    print(format_parts(attachments, inline))
    folder_out = getattr(args, "save_attachments", None)
    if folder_out:
        save_attachments(attachments, folder_out)

    imap.logout()


def _save_draft_cli(config, msg, args):
    """send·reply 의 --draft 공통 끝. 저장 실패는 종료코드 1, 옛판 정리 실패는 경고만 —
    새 판은 이미 들어갔으니 부른 쪽(주간 현황 잡 등)이 저장 실패로 알리면 거짓이다."""
    family = args.family or decode_mime_header(msg["Subject"])
    imap = connect_imap(config)
    try:
        save_draft(imap, msg, family, keep_old=args.keep_old)
    except DraftSaveError as e:
        print(f"저장 실패: {e}", file=sys.stderr)
        sys.exit(1)
    except DraftDeleteError as e:
        print(f"경고: 옛판 정리 못 함 — {e}", file=sys.stderr)
    finally:
        imap.logout()


def reply_recipients(original, me, *, sender_only=False):
    """답장의 (To, Cc) 문자열 — 기본은 전체 회신이다(이슈 #20079).

    To 는 원본의 Reply-To(없으면 From)에 원본 To 를 더하고, Cc 는 원본 Cc 다. 내 주소(`me`)는 어디서든 빼고, 앞에
    나온 주소가 이긴다(대소문자 무시). 내가 보낸 메일에 답하면 보낸 사람이 나라서 빠지니 원본 To 가 받는 사람이 된다.
    `sender_only` 는 종전 꼴 — 보낸 사람(Reply-To 또는 From) 하나에게만 보낸다. 참조가 빠지면 받는 쪽 스레드에서
    그 사람들이 대화를 놓친다(#20077 회신이 참조 5명을 잃었다)."""
    me = (me or "").strip().lower()
    seen = set()

    def pick(*values):
        out = []
        # 원문 헤더를 짝으로 나눈 뒤 이름만 푼다 — 먼저 풀면 encoded-word 이름 속 쉼표가 주소를 가른다
        for name, addr in email.utils.getaddresses([str(v) for v in values if v]):
            key = addr.strip().lower()
            if not key or "@" not in key or key == me or key in seen:
                continue
            seen.add(key)
            out.append(email.utils.formataddr((decode_mime_header(name), addr.strip())))
        return out

    sender = original["Reply-To"] or original["From"]
    if sender_only:
        to = pick(sender)
        return ", ".join(to), ""
    to = pick(sender, original["To"])
    cc = pick(original["Cc"])
    if not to and cc:          # 받는 사람이 나뿐이던 메일 — 참조를 받는 사람으로 올린다
        to, cc = cc[:1], cc[1:]
    return ", ".join(to), ", ".join(cc)


def _signature_or_exit():
    """send·reply 의 서명 — 설정을 못 읽으면 보내지 않고 1 로 끝난다(서명 없는 메일이 조용히 나가지 않게)."""
    try:
        return load_signature()
    except Exception as e:  # sitecfg.SiteError — 경로로 실은 모듈이라 이름으로 못 잡는다
        print(f"서명 설정을 읽지 못했습니다(site.toml [plugins.google] mail_signature): {e}", file=sys.stderr)
        print("  고치거나 이번 한 번만 --no-signature 로 보내세요.", file=sys.stderr)
        sys.exit(1)


def cmd_reply(args):
    config = load_config()

    # 원본 메일 읽기
    imap = connect_imap(config)
    imap.select("INBOX")
    status, msg_data = imap.fetch(args.uid.encode(), "(RFC822)")
    if status != "OK":
        print(f"메일을 찾을 수 없습니다: UID {args.uid}")
        imap.logout()
        return

    original = email.message_from_bytes(msg_data[0][1])
    imap.logout()

    # 답장 구성 — 기본은 전체 회신(이슈 #20079): 원본의 받는 사람과 참조를 잇는다
    to, cc = reply_recipients(original, config["email"], sender_only=args.sender_only)
    sig, sig_html = ("", "") if getattr(args, "no_signature", False) else _signature_or_exit()
    subject = decode_mime_header(original["Subject"])
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"
    reply = build_message(config, to, subject, args.body, cc=cc or None, signature=sig, signature_html=sig_html)

    if original["Message-ID"]:
        reply["In-Reply-To"] = original["Message-ID"]
        refs = (original["References"] or "").split()
        if original["Message-ID"] not in refs:
            refs.append(original["Message-ID"])
        reply["References"] = " ".join(refs)

    if args.draft:
        _save_draft_cli(config, reply, args)
    else:
        # SMTP로 발송
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
            smtp.login(config["email"], config["password"])
            smtp.send_message(reply)
        print(f"답장 발송 완료: {reply['To']}")


def encode_addr_header(value):
    """주소 목록 헤더(To·Cc) 값을 이름만 RFC 2047 로 감싼 ASCII 로 만든다(이슈 #2116).

    MIMEText 기본 policy(compat32)에 한글 든 문자열을 그대로 넣으면 값 전체가
    encoded-word 하나로 감싸져 주소까지 인코딩되고, 받는 쪽은 그것을 이름 하나로 읽는다.
    그래서 짝으로 나눠 이름만 인코딩한다. 이미 encoded-word 인 이름(답장 원본의 From 등)은
    풀었다가 다시 감싼다 — 그대로 두면 따옴표에 갇혀 글자 그대로 보인다.
    """
    out = []
    for name, addr in email.utils.getaddresses([value]):
        if not addr or "@" not in addr:
            raise ValueError(f"주소를 읽지 못했습니다: {value!r}")
        if "=?" in name:
            name = decode_mime_header(name)
        out.append(email.utils.formataddr((name, addr), charset="utf-8"))
    return ", ".join(out)


def gmail_inline_ids(html, inline_images):
    """--inline 이름을 Gmail 자체 꼴(`ii_…`)로 바꾼다 → (고친 HTML, [(id, 파일경로)]).

    Gmail 웹은 IMAP 으로 넣은 초안을 열 때 다시 저장하면서 이 꼴이 아닌 cid 그림 파트를 버린다.
    Content-ID 와 X-Attachment-Id 가 같은 `ii_…` 값이면 남는다(2026-12-04 실측, 이슈 #2369).
    실측한 id 는 영문자와 숫자뿐이라 다른 글자는 뺀다.
    """
    ids, out = {}, []
    for n, (name, filepath) in enumerate(inline_images, 1):
        base = re.sub(r"[^A-Za-z0-9]", "", name.removeprefix("ii_"))
        new = f"ii_{base or n}"
        while any(new == used for used, _ in out):
            new += f"x{n}"
        ids.setdefault(name, new)
        out.append((new, filepath))
    # 긴 이름부터 + 뒤 경계 — chart1 이 chart10 의 앞부분을 먹지 않는다
    names = "|".join(re.escape(k) for k in sorted(ids, key=len, reverse=True))
    html = re.sub(rf"cid:({names})(?=[\"'\s>)]|$)", lambda m: f"cid:{ids[m[1]]}", html)
    return html, out


def load_signature():
    """서명 — 사이트 설정 `[plugins.google]` 의 `mail_signature`(평문)와 `mail_signature_html`(HTML 블록) 짝(이슈 #20174).

    없거나 빈 값이면 빈 글이다. HTML 블록은 Gmail 웹에 저장한 서명(로고·표)을 그대로 옮긴 것이고, 평문은 그 서명의
    평문 대체본이다 — 받는 쪽이 어느 대체본을 보든 서명이 선다. 공개본에 이름·전화를 두지 않으려고 둘 다 사이트
    설정에만 있다. 깨진 site.toml 은 `sitecfg.SiteError` 로 올라간다 — 조용히 빈 서명으로 떨어지면 서명 없는 메일이
    나간 줄 아무도 모른다. `sitecfg` 는 관제소 트리 맨 위에 있고 표준 라이브러리만 쓰니 경로로 싣는다(이 파일은
    맨 `python3` 로도, 대리 파일로도 돈다)."""
    import importlib.util
    root = os.path.normpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", ".."))
    path = os.path.join(root, "sitecfg.py")
    if not os.path.isfile(path):
        return "", ""
    spec = importlib.util.spec_from_file_location("_gmail_sitecfg", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sect = mod.section("google")
    out = []
    for key in ("mail_signature", "mail_signature_html"):
        v = sect.get(key) or ""
        if not isinstance(v, str):
            raise mod.SiteError(f"[plugins.google] {key} 는 글이어야 한다: {v!r}")
        out.append(v.strip("\n"))
    return tuple(out)


def _sig_lines(text):
    """견주기용 줄 — 빈 줄과 구분 줄(`--`·`-- `)을 빼고 공백을 접는다."""
    out = []
    for line in text.split("\n"):
        s = " ".join(line.split())
        if s and s != "--":
            out.append(s)
    return out


def has_signature(text, signature):
    """본문 끝에 이미 서명이 있나 — 서명의 줄이 본문 마지막 줄들과 같으면 있다(두 번 붙이지 않는다).

    끝에서만 본다 — 여는 말 「응용솔루션팀 이인규입니다.」 처럼 본문 중간에 서명 글 한 조각이 있어도 서명은 붙는다."""
    want = _sig_lines(signature)
    have = _sig_lines(text)
    return bool(want) and have[-len(want):] == want


def add_signature(body, signature):
    """평문 본문 끝에 빈 줄 하나를 두고 서명을 붙인다. 서명이 비었거나 이미 있으면 그대로."""
    if not signature or has_signature(body, signature):
        return body
    if not body.strip():
        return signature + "\n"
    return body.rstrip("\n") + "\n\n" + signature + "\n"


def strip_signature(body, signature):
    """본문 끝의 평문 서명(앞 구분 줄 `--`·빈 줄 포함)을 뗀 본문. 끝에 없으면 그대로."""
    if not has_signature(body, signature):
        return body
    lines = body.rstrip("\n").split("\n")
    left = len(_sig_lines(signature))
    while lines and left:
        if _sig_lines(lines[-1]):
            left -= 1
        lines.pop()
    while lines and (not lines[-1].strip() or lines[-1].strip() == "--"):
        lines.pop()
    return "\n".join(lines) + "\n"


GMAIL_SIG_MARK = 'class="gmail_signature"'     # Gmail 웹이 서명 블록에 다는 표지 — 있으면 이미 서명이 있다


def plain_to_html(body):
    """평문 본문을 줄 그대로 감싼 HTML — HTML 서명을 실을 대체본용. 줄바꿈·공백을 그대로 둔다(pre-wrap)."""
    import html as _html
    return ('<div dir="ltr" style="white-space:pre-wrap">' + _html.escape(body.rstrip("\n")) + "</div>")


def add_signature_html(html_body, signature, signature_html=""):
    """HTML 본문 끝(`</body>` 앞, 없으면 맨 끝)에 서명을 붙인다. HTML 블록이 있으면 그것을, 없으면 평문 서명을
    줄마다 `<br>` 로 붙인다. Gmail 서명 표지나 같은 평문 서명이 이미 있으면 그대로 둔다."""
    import html as _html
    from html2text import html_to_text
    if not signature and not signature_html:
        return html_body
    if GMAIL_SIG_MARK in html_body or 'class="mail-signature"' in html_body:
        return html_body
    if signature and has_signature(html_to_text(html_body), signature):
        return html_body
    if signature_html:
        block = f"\n<br><div>{signature_html}</div>\n"
    else:
        lines = "<br>\n".join(_html.escape(line) for line in signature.split("\n"))
        block = f'\n<div class="mail-signature"><br>\n{lines}\n</div>\n'
    i = html_body.lower().rfind("</body>")
    if i < 0:
        return html_body + block
    return html_body[:i] + block + html_body[i:]


def build_message(config, to, subject, body, cc=None, attachments=None, html=None, inline_images=None,
                  signature="", signature_html=""):
    if signature_html and not html:
        # 평문 메일이어도 HTML 서명(로고·표)을 실으려면 HTML 대체본이 있어야 한다 — 본문은 줄 그대로 감싼다
        # 본문 끝에 이미 평문 서명이 있으면 HTML 쪽은 그것을 떼고 Gmail 서명 블록으로 바꿔 단다
        html = plain_to_html(strip_signature(body, signature) if signature else body)
    if signature or signature_html:
        body = add_signature(body, signature)
        if html:
            html = add_signature_html(html, signature, signature_html)
    if attachments or html or inline_images:
        msg = MIMEMultipart("mixed")
        if html:
            # inline 이미지가 있으면 related로 HTML+이미지를 묶는다
            if inline_images:
                html, inline_images = gmail_inline_ids(html, inline_images)
                related = MIMEMultipart("related")
                alt = MIMEMultipart("alternative")
                alt.attach(MIMEText(body, "plain", "utf-8"))
                alt.attach(MIMEText(html, "html", "utf-8"))
                related.attach(alt)
                for cid, filepath in inline_images:
                    with open(filepath, "rb") as f:
                        img_data = f.read()
                    ext = os.path.splitext(filepath)[1].lstrip(".").lower()
                    if ext == "jpg":
                        ext = "jpeg"
                    img = MIMEImage(img_data, _subtype=ext)
                    img.add_header("Content-ID", f"<{cid}>")
                    img.add_header("X-Attachment-Id", cid)
                    img.add_header("Content-Disposition", "inline", filename=os.path.basename(filepath))
                    related.attach(img)
                msg.attach(related)
            else:
                alt = MIMEMultipart("alternative")
                alt.attach(MIMEText(body, "plain", "utf-8"))
                alt.attach(MIMEText(html, "html", "utf-8"))
                msg.attach(alt)
        else:
            msg.attach(MIMEText(body, "plain", "utf-8"))
        for filepath in (attachments or []):
            # 형식은 확장자로 — octet-stream 이면 Gmail 이 PNG 를 그림으로 안 보인다
            ctype, encoding = mimetypes.guess_type(filepath)
            if ctype is None or encoding is not None:
                ctype = "application/octet-stream"
            maintype, subtype = ctype.split("/", 1)
            part = MIMEBase(maintype, subtype)
            with open(filepath, "rb") as f:
                part.set_payload(f.read())
            encoders.encode_base64(part)
            filename = os.path.basename(filepath)
            part.set_param("name", ("utf-8", "", filename))
            part.add_header("Content-Disposition", "attachment", filename=("utf-8", "", filename))
            msg.attach(part)
    else:
        msg = MIMEText(body, "plain", "utf-8")
    if to:
        msg["To"] = encode_addr_header(to)
    msg["From"] = config["email"]
    msg["Subject"] = subject
    if cc:
        msg["Cc"] = encode_addr_header(cc)
    return msg


def cmd_send(args):
    if not args.draft and not args.to:
        print("--to 없이는 발송할 수 없습니다(--draft 만 수신자 생략 가능)."); sys.exit(1)
    config = load_config()
    body = args.body
    if args.file:
        with open(args.file, "r") as f:
            body = f.read()

    attachments = args.attach if args.attach else None
    html = None
    if args.html:
        with open(args.html, "r") as f:
            html = f.read()
    # --inline cid:파일경로 형식 파싱
    inline_images = None
    if args.inline:
        inline_images = []
        for item in args.inline:
            cid, filepath = item.split(":", 1)
            inline_images.append((cid, filepath))
    sig, sig_html = ("", "") if getattr(args, "no_signature", False) else _signature_or_exit()
    try:
        msg = build_message(config, args.to, args.subject, body, cc=args.cc, attachments=attachments, html=html,
                            inline_images=inline_images, signature=sig, signature_html=sig_html)
    except ValueError as e:
        print(e); sys.exit(1)

    if args.draft:
        _save_draft_cli(config, msg, args)
    else:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
            smtp.login(config["email"], config["password"])
            smtp.send_message(msg)
        print(f"발송 완료: {args.to}")


def main():
    parser = argparse.ArgumentParser(description="Gmail CLI")
    sub = parser.add_subparsers(dest="command")

    # setup
    p_setup = sub.add_parser("setup", help="이메일/앱비밀번호 설정")
    p_setup.add_argument("--email", required=True)
    p_setup.add_argument("--password", required=True)

    # list
    p_list = sub.add_parser("list", help="메일 목록")
    p_list.add_argument("--limit", type=int, default=10)
    p_list.add_argument("--query", type=str, help="Gmail 검색어")
    p_list.add_argument("--unread", action="store_true", help="읽지 않은 메일만")
    p_list.add_argument("--folder", type=str, default="INBOX", help="폴더 (sent, drafts, all, trash)")
    p_list.add_argument("--with-meta", action="store_true", help="Message-ID·읽음(Unread) 상태 포함")

    # read
    p_read = sub.add_parser("read", help="메일 읽기")
    p_read.add_argument("uid", help="메일 UID")
    p_read.add_argument("--folder", type=str, default="INBOX", help="폴더 (sent, drafts, all, trash)")
    p_read.add_argument("--save-attachments", metavar="폴더",
                        help="첨부를 이 폴더에 저장(파일명은 basename 만, 같은 이름은 덮지 않음)")

    # reply
    p_reply = sub.add_parser("reply", help="메일 답장")
    p_reply.add_argument("uid", help="원본 메일 UID")
    p_reply.add_argument("--body", required=True, help="답장 내용")
    p_reply.add_argument("--draft", action="store_true", help="임시보관함에 저장")
    p_reply.add_argument("--no-signature", action="store_true",
                         help="서명을 붙이지 않는다(서명은 site.toml [plugins.google] mail_signature·mail_signature_html)")
    p_reply.add_argument("--sender-only", action="store_true",
                    help="보낸 사람에게만 답한다(기본은 전체 회신 — 원본 받는 사람·참조를 잇는다)")
    p_reply.add_argument("--family", metavar="이름",
                    help="--draft 의 갈래 이름(기본=제목). 같은 갈래의 옛 초안은 저장 뒤 휴지통으로")
    p_reply.add_argument("--keep-old", action="store_true",
                    help="--draft 로 저장할 때 같은 갈래 옛 초안을 지우지 않는다")

    # send
    p_send = sub.add_parser("send", help="메일 보내기")
    p_send.add_argument("--to", default="", help="받는이(발송 시 필수, --draft는 생략 가능)")
    p_send.add_argument("--subject", required=True)
    p_send.add_argument("--body", default="", help="본문 텍스트")
    p_send.add_argument("--file", type=str, help="본문을 파일에서 읽기")
    p_send.add_argument("--cc", type=str, help="참조 (콤마 구분)")
    p_send.add_argument("--attach", nargs="+", help="첨부파일 경로")
    p_send.add_argument("--inline", nargs="+", help="인라인 이미지 (cid:파일경로 형식)")
    p_send.add_argument("--html", type=str, help="HTML 본문 파일 경로")
    p_send.add_argument("--draft", action="store_true", help="임시보관함에 저장")
    p_send.add_argument("--no-signature", action="store_true",
                        help="서명을 붙이지 않는다(서명은 site.toml [plugins.google] mail_signature·mail_signature_html)")
    p_send.add_argument("--family", metavar="이름",
                    help="--draft 의 갈래 이름(기본=제목). 같은 갈래의 옛 초안은 저장 뒤 휴지통으로")
    p_send.add_argument("--keep-old", action="store_true",
                    help="--draft 로 저장할 때 같은 갈래 옛 초안을 지우지 않는다")

    # delete-draft
    p_deld = sub.add_parser("delete-draft", help="임시보관함 초안 삭제(휴지통으로, 기본은 미리보기)")
    p_deld.add_argument("seq", nargs="+", help="list --folder drafts 의 [UID:n] 번호(순번)")
    p_deld.add_argument("--subject", required=True, help="지울 초안의 제목 — 하나라도 다르면 멈춘다")
    p_deld.add_argument("--yes", action="store_true",
                        help="미리보기 대신 실제로 지운다 — --expect-uid 가 함께 있어야 한다")
    p_deld.add_argument("--expect-uid", nargs="+", metavar="UID",
                        help="미리보기가 찍은 UID — 실행 때 순번이 가리키는 UID 가 다르면 멈춘다")

    # prune-drafts
    p_prune = sub.add_parser("prune-drafts",
                             help="저장한 지 N일 넘은 초안을 휴지통으로(기본은 미리보기)")
    p_prune.add_argument("--older-than", type=int, required=True, metavar="일",
                         help="이 일수보다 오래된 초안(수신시각 INTERNALDATE 기준)")
    p_prune.add_argument("--yes", action="store_true", help="미리보기 대신 실제로 옮긴다")
    p_prune.add_argument("--json", action="store_true",
                         help="결과를 JSON 한 줄로(배치 잡이 읽는다)")

    args = parser.parse_args()
    if args.command == "setup":
        save_config(args.email, args.password)
    elif args.command == "list":
        cmd_list(args)
    elif args.command == "read":
        cmd_read(args)
    elif args.command == "reply":
        cmd_reply(args)
    elif args.command == "send":
        cmd_send(args)
    elif args.command == "delete-draft":
        cmd_delete_draft(args)
    elif args.command == "prune-drafts":
        cmd_prune_drafts(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
