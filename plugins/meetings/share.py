"""회의록 메일 공유 — 참석자 자동 제안(people.json) + gmail CLI 발송.

관제소는 wg0 개인 VPN이라 팀원이 직접 못 들어온다 — 공유는 정리본을 메일 한
통으로 내보내는 것이다. 발송은 기존 gmail 도구 재사용: gmail.py 는 표준
라이브러리(smtplib)만 써서 시스템 python3 로 돈다(gcal 과 달리 venv 불요,
assist 의 gmail.py 호출과 같은 방식).

이름→이메일 매핑(people.json)은 폼에서 채워 보내면 자동 저장된다 — 사전
등록 화면을 따로 두지 않는 대신 첫 발송이 곧 등록이다.
"""
import hashlib
import json
import os
import re
import subprocess
import time

import config
import ui
import wdhome

GMAIL_DIR = os.path.expanduser("~/.claude/tools/gmail")
PEOPLE_PATH = os.environ.get(
    "WATCHDOG_PEOPLE", wdhome.path("people.json"))
# 본인은 항상 cc — 보낸 내용이 내 편지함에도 남아 수신자 관점 확인이 된다.
# 주소는 site.toml `[me] email`(이슈 #1051). 비면 참조를 안 넣는다.
CC_SELF = config.ME_EMAIL
SEND_TIMEOUT = 60

_EMAIL_RE = re.compile(r"^[^@\s,]+@[^@\s,]+\.[^@\s,]+\Z")


def _one_line(s):
    """첫 줄만 — 남의 텍스트(화자명·폼 입력)의 개행이 헤더·화면 행으로 새는
    행 주입을 막는다(캘린더 초대 개행 사고와 같은 계열)."""
    return str(s or "").splitlines()[0].strip() if str(s or "").strip() else ""


# ── people.json ───────────────────────────────────────────────────────────

def people_load():
    try:
        with open(PEOPLE_PATH, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def people_update(learned):
    """merge 저장 — 화면에 안 뜬 기존 매핑을 지우지 않는다. 원자 교체."""
    if not learned:
        return
    d = people_load()
    d.update(learned)
    tmp = PEOPLE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PEOPLE_PATH)


# ── 수신자 파싱 ───────────────────────────────────────────────────────────

_KEY_RE = re.compile(r"[0-9a-f]{12}\Z")


def person_key(name):
    """참석자 한 명의 칸 이름 꼬리(`pick:<꼬리>`·`name:`·`addr:`) — 이름에서 온다. 목록의 차례로 이름을 붙이면 정리가 다시 돌아 목록이 밀린 뒤
    기기에 남은 고름과 주소(web/keep.js)가 다른 사람 칸에 되살아난다(이슈 #20683)."""
    return hashlib.sha256(name.encode("utf-8", "surrogatepass")).hexdigest()[:12]


def parse_recipients(form):
    """체크된 참석자 + 추가 입력 → (수신자 목록, 학습할 매핑, 오류 목록).

    오류가 하나라도 있으면 보내지 않는다(부분 발송은 '누구에게 갔나'를
    불투명하게 만든다) — 호출자는 bad 를 화면으로 되돌린다."""
    recipients, learned, bad = [], {}, []
    for field in form:
        kind, _, k = str(field).partition(":")
        if kind != "pick" or not _KEY_RE.match(k):
            continue
        name = _one_line((form.get(f"name:{k}") or [""])[0])
        addr = _one_line((form.get(f"addr:{k}") or [""])[0])
        if not _EMAIL_RE.match(addr):
            bad.append(f'{name or "참석자"}: {addr or "이메일 빈칸"}')
            continue
        recipients.append(addr)
        if name:
            learned[name] = addr
    extra = (form.get("extra") or [""])[0]
    for tok in extra.replace("\n", ",").split(","):
        tok = tok.strip()
        if not tok:
            continue
        if not _EMAIL_RE.match(tok):
            bad.append(f"추가 수신자: {tok}")
            continue
        recipients.append(tok)
    seen, uniq = set(), []
    for r in recipients:
        if r.lower() not in seen:
            seen.add(r.lower())
            uniq.append(r)
    return uniq, learned, bad


# ── 본문·발송 ─────────────────────────────────────────────────────────────

def strip_internal_sections(notes_md):
    """메일용 본문 정돈 — 헤딩에 '오인식'이 든 섹션(STT 교정 부기: 현행
    '### 새 오인식 후보', 구판 '### 부기 — STT 오인식 보정 내역')은 내 용어집
    관리용 작업물이라 팀에게 보내지 않는다. 같은 급 이상 다음 헤딩 전까지 제거.
    관제소 화면은 원본 그대로 — 메일에서만 뺀다."""
    out, skip_level = [], None
    for line in str(notes_md or "").split("\n"):
        m = re.match(r"^(#{1,6})\s", line)
        if m:
            if skip_level is not None and len(m.group(1)) <= skip_level:
                skip_level = None
            if skip_level is None and "오인식" in line:
                skip_level = len(m.group(1))
                continue
        if skip_level is None:
            out.append(line)
    return "\n".join(out)


def build_mail_html(meta, notes_md):
    """notes.md → 메일 HTML. 콘솔 CSS 는 메일에 없으므로 bare 태그 위주
    (md_html 산출 h3·ul·p·pre 는 Gmail 에서 그대로 읽힌다). **표는 `email=True`
    로 받아야 한다** — 콘솔 표는 테두리가 `var(--border)` 라 메일에선 선이
    통째로 사라진다. 개인 도구 이름
    ('관제소')은 외부 수신자에게 무의미해 머리글에 싣지 않는다."""
    from mdrender import md_html
    # 시각은 **절대 표기만** — 메일은 발송 순간 글자가 동결되는 산출물이라
    # "2시간 전"이 내일 열면 거짓이 되고, 메일 클라이언트엔 콘솔 CSS 도
    # hover 도 없어 title 속성의 절대 시각에 닿을 길이 없다(위 docstring 의
    # "콘솔 CSS 는 메일에 없다"와 같은 제약, 독립 리뷰 I-1).
    head = ('<p style="color:#555;margin:0 0 4px">'
            f'{ui.esc(meta.get("title", ""))} · '
            f'{ui.esc(ui.fmt_dt(meta.get("created", "")))}'
            ' · 회의록</p>')
    return ('<div style="font-family:sans-serif;font-size:14px;'
            f'line-height:1.6;max-width:720px">{head}<hr>{md_html(notes_md, email=True)}'
            '</div>')


def send_mail(recipients, subject, txt_path, html_path):
    """gmail CLI 발송. 반환 (rc, tail). Timeout 은 그대로 올린다 — 죽인 자식이
    이미 SMTP 를 마쳤을 수 있어 호출자가 '불명'으로 다뤄야 한다. 본인이 이미 받는
    사람이면 참조에 또 넣지 않는다(이슈 #20802)."""
    cc = CC_SELF if CC_SELF.lower() not in {r.lower() for r in recipients} else ""
    # `--opt=값` 한 토큰으로 — 제목·주소가 `-` 로 시작해도 argparse 가 옵션으로
    # 오인하지 않는다(리뷰 Minor, `-` 접두 계열을 통째로 닫는다)
    argv = ["python3", "gmail.py", "send", "--to=" + ",".join(recipients),
            *(["--cc=" + cc] if cc else []), "--subject=" + subject,
            "--file=" + txt_path, "--html=" + html_path]
    p = subprocess.run(argv, capture_output=True, text=True,
                       timeout=SEND_TIMEOUT, cwd=GMAIL_DIR)
    tail = ((p.stderr or "").strip() + "\n" + (p.stdout or "").strip()).strip()
    return p.returncode, tail.splitlines()[-1] if tail else ""


# ── 화면 ──────────────────────────────────────────────────────────────────

def render_card(mid, meta, names, token):
    import photo_page   # 순환 회피 — photo_page 가 meetings 를 싣는다
    pics = photo_page.mail_line(mid)        # 보내기 전에 읽는 말이라 단추 앞이다
    people = people_load()
    rows = []
    for name in dict.fromkeys(_one_line(n) for n in names):
        k = person_key(name)
        addr = people.get(name, "")
        checked = " checked" if addr else ""
        rows.append(
            '<div style="display:flex;gap:6px;align-items:center;margin:6px 0">'
            f'<label style="display:flex;gap:6px;align-items:center;flex:1">'
            f'<input type="checkbox" name="pick:{k}" value="1"{checked}>'
            f'<span>{ui.esc(name)}</span></label>'
            f'<input type="text" name="addr:{k}" value="{ui.esc(addr)}" '
            'placeholder="이메일" style="flex:2">'
            f'{ui.hidden(f"name:{k}", name)}</div>')
    if not rows:
        rows.append('<p class="meta">식별된 참석자가 없다 — 추가 수신자로 입력</p>')
    subject = f'[회의록] {meta.get("title", "")} ({meta.get("created", "")})'
    shared = meta.get("shared") or []
    # 시각은 콘솔 표기(ui.ts)로 — 목록은 「2일 전 공유」인데 여기만 원문이었다
    # (#760 G6-25). ui.ts 가 이스케이프까지 한다.
    last = (f' — 최근 발송 {ui.ts(str(shared[-1].get("at", "")))}'
            if shared else "")
    # 아무도 안 고르면 본인에게만 간다(`handle_share`) — 확인 물음이 그렇게 묻는다. 비었는지는 `parse_recipients` 와 같게 본다(고른 칸이
    # 없고, 추가 칸에 쉼표·빈칸 말고는 없다). 식을 폼 안에 두는 까닭: 바깥 스크립트가 없으면 onsubmit 이 터져 묻지 않고 나간다.
    ask = "'선택한 수신자에게 발송할까요?'"
    if CC_SELF:
        ask = ("this.querySelector('[name^=\"pick:\"]:checked')||/[^,\\s]/.test(this.elements.extra.value)?" + ask + ":"
               + json.dumps(f"받는 사람을 고르지 않았습니다. 나({CC_SELF})에게만 보낼까요?", ensure_ascii=False))
    # 「회의록 손질」의 한 줄이다(이슈 #2310) — 꼴은 `meetings._tool` 과 같다. 글을 한 칸(span)에 담는 이유:
    # 관용구의 summary 는 flex 라 글 조각·시각이 따로 떨어져 사이가 벌어진다.
    return (
        '<details class="fold-inline mt-tool" id="share">'
        f'<summary>{ui.icon("mail")} <span>메일 공유{last}</span></summary><div class="mt-in">'
        f'<form action="{ui.base()}/meetings/{mid}/share" method="post" data-draft="share:{mid}" '
        f'onsubmit="return confirm({ui.esc(ask)})">'
        f'{ui.hidden("token", token)}'
        + "".join(rows) +
        '<input type="text" name="extra" placeholder="추가 수신자 (콤마 구분)" '
        'style="width:100%;margin:6px 0">'
        f'<input type="text" name="subject" value="{ui.esc(subject)}" '
        'style="width:100%;margin:0 0 6px">'
        + (f'<p class="meta">{ui.esc(pics)}</p>' if pics else "") +
        f'<button type="submit" class="btn wide">{ui.icon("send")} 발송</button>'
        '<p class="meta">'
        + (f'본인({ui.esc(CC_SELF)})은 항상 참조로 들어간다. '
           '아무도 고르지 않고 추가 수신자도 비우면 본인에게만 간다. ' if CC_SELF else '')
        + '이메일 빈칸을 채워 보내면 다음부터 자동 제안된다.</p>'
        '</form></div></details>')


def _back_btn(mid):
    # 이동은 단추가 아니라 글 링크다(docs/console-screens.md 「단추 꼴」 3).
    return f'<p class="meta"><a href="{ui.base()}/meetings/{ui.esc(str(mid))}">← 회의록으로</a></p>'


def handle_share(mid, form):
    import meetings  # 순환 회피 — meetings 가 카드 렌더를 위해 share 를 쓴다
    meta = meetings.load_meta(mid)
    if meta is None:
        return 404, ui.page("회의록", ui.empty("없는 회의록이다"),
                            active="/meetings"), None
    notes = meetings.read_text(mid, "notes.md") or ""
    if not notes.strip():
        return 200, ui.page("회의록", ui.alert(
            "보낼 정리본이 없다", "notes.md 가 아직 비어 있다",
            "정리가 끝난 뒤 다시 시도해라.") + _back_btn(mid),
            active="/meetings"), None
    recipients, learned, bad = parse_recipients(form)
    if bad:
        return 200, ui.page("회의록", ui.alert(
            "발송하지 않았다", " / ".join(bad),
            "이메일을 고쳐 다시 보내라 — 아무에게도 가지 않았다.")
            + _back_btn(mid), active="/meetings"), None
    if not recipients and CC_SELF:
        recipients = [CC_SELF]      # 비우고 보내면 나에게(이슈 #20802). 고른 사람의 이메일이 틀린 것은 위에서 이미 거절했다
    if not recipients:
        return 200, ui.page("회의록", ui.alert(
            "발송하지 않았다", "선택된 수신자가 없다", "") + _back_btn(mid),
            active="/meetings"), None
    subject = (_one_line((form.get("subject") or [""])[0])
               or f'[회의록] {meta.get("title", "")} ({meta.get("created", "")})')
    mdir = os.path.join(meetings.MEETINGS_DIR, mid)
    html_path = os.path.join(mdir, "mail.html")
    txt_path = os.path.join(mdir, "mail.txt")
    body_md = strip_internal_sections(notes)
    try:
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(build_mail_html(meta, body_md))
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write(body_md)
        rc, tail = send_mail(recipients, subject, txt_path, html_path)
    except subprocess.TimeoutExpired:
        # 죽인 자식이 SMTP 를 이미 마쳤을 수 있다 — 결과를 단언하지 말고
        # 확인을 지시한다(gcal delete timeout 사고와 같은 계열).
        return 200, ui.page("회의록", ui.alert(
            "발송 여부 불명", f"{SEND_TIMEOUT}초 안에 끝나지 않았다",
            "Gmail 보낸편지함을 먼저 확인해라 — 이미 나갔을 수 있고, "
            "그 상태에서 다시 보내면 중복 발송이 된다.") + _back_btn(mid),
            active="/meetings"), None
    except OSError as e:
        return 200, ui.page("회의록", ui.alert(
            "발송 실패", str(e) or e.__class__.__name__,
            "아무에게도 가지 않았다.") + _back_btn(mid),
            active="/meetings"), None
    if rc != 0:
        return 200, ui.page("회의록", ui.alert(
            "발송 실패", tail or f"종료코드 {rc}",
            "아무에게도 가지 않았다 — 고치고 다시 시도해라.") + _back_btn(mid),
            active="/meetings"), None
    # 발송은 이미 나갔다 — 이후 로컬 기록 실패가 blanket 500 으로 접히면
    # "발송됐는데 실패로 보이는" 괴리가 생겨 재발송(=중복)을 부른다(리뷰 I1).
    try:
        people_update(learned)
        meta.setdefault("shared", []).append(
            {"at": time.strftime("%Y-%m-%d %H:%M"), "to": recipients})
        meetings._write_meta(mid, meta)
    except OSError as e:
        return 200, ui.page("회의록", ui.alert(
            "발송은 됐다 — 기록만 실패했다", str(e) or e.__class__.__name__,
            "메일은 이미 나갔다. 다시 보내면 중복 발송이 된다 — "
            "공유 이력 표시만 빠졌을 뿐이다.") + ui.draft_taken(f"share:{mid}") + _back_btn(mid),
            active="/meetings"), None
    return 200, "", f"/meetings/{mid}"
