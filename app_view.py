"""설정 화면 「폰 앱」 카드(이슈 #20594 판 1) — 이은 폰의 이름·이은 때·마지막으로 쓴 때·알림 상태와 「끊기」.

- 폰 목록은 `applink.phones` 가 주는 꼴이다 — 토큰 해시·허가증·잠그는 열쇠는 거기서 이미 빠져 있어 이 모듈은 받은 칸만 그린다.
- 알림이 안 오는 폰은 까닭을 사람 말로 적는다(`push_err` 낱말 → `WHY`). 모르는 낱말은 낱말을 싣지 않고 한 줄로 갈음한다.
- 폰 줄 아래 「쓰면서 확인된 것」은 앱이 스스로 잰 것(`marks`)을 접어 보인다.
- 그 아래 「옮긴 파일 지우기」 한 줄(이슈 #20704, `files_line`)은 `phonefiles.summary` 를 접어 보인다. 누르는 것은 없다. 도메인으로 연 화면
  (`direct=False`)에는 수와 때만 싣는다 — 폴더, 파일, 도구 이름과 사본 자리는 여기서 빼야 팀 서버를 안 지난다.
- 끊기는 제 폼으로 `POST /settings/app/off` 를 쏜다(토큰은 본문 필드, 처리는 `console._post_app_off`) — 이미 끊긴 폰이어도 같은 데로 돌아온다.
- 「폰 잇기」(판 2, 장면 12): 단추 하나와 닫힌 칸을 그린다. QR·코드·남은 초는 `web/appqr.js` 가 펼칠 때 `POST /api/app/qr` 로 받아 채운다 —
  카드를 그릴 때는 그림도 코드도 싣지 않는다. 주소가 못 잇는 꼴이면(`applink.join_info` 의 `why`) 단추 대신 까닭과 고치는 길을 서버가 그린다.
- 「앱 받기」 줄(판 5)은 「폰 잇기」 앞에 선다 — 깔아야 잇는다. 팀 서버가 있으면 그 포털의 「모바일 앱」 화면으로 가고, 없으면 받는 링크를 부탁하라고 한다.
- 「폰 알림」 줄은 이 관제소의 길을 말한다(키가 있으면 직접, 없고 허가증 폰이 있으면 팀 서버, 둘 다 없으면 안 온다). 키의 내용·프로젝트·계정은 안 싣는다.
  바로 보내기(이슈 #20775)는 `wp` 값이 켜고, 켜고 끄는 폼은 `POST /settings/app/direct`(`appdirect`)를 쏜다. 끈 관제소의 글은 그대로고 단추만 더한다.
- 폰 줄은 그 폰의 길과 보낸 때·받은 때, 「시험 알림」 단추를 보인다(`web/apptest.js` 가 `POST /api/app/test`). 알림이 안 오는 까닭은 `why_text` 한 곳이
  길에 따라 가른다(`appdirect.test` 도 같은 것을 쓴다).
- 이 모듈은 `console` 을 import 하지 않는다(콘솔은 `__main__` 이라 두 벌이 실린다).
"""
import datetime

import phonefiles
import ui

OFF_PATH = "/settings/app/off"
DIRECT_PATH = "/settings/app/direct"
BACK = "/settings#sec-app"

# `push_err` 낱말(`applink.push_results` 가 적는다 — `apppush._word` 가 정한다) → 알림이 안 오는 까닭.
# 못 간 알림은 다시 보내지 않는다 — 다음 알림이 그 폰에 다시 해 볼 뿐이고, `gone` 은 그것도 안 한다. 글이 재전송을 약속하지 않게 한다
WHY = {
    "gone": "폰의 알림 주소가 없어졌다. 폰에서 앱을 열면 새 주소를 받아 다시 온다. 앱을 지웠거나 앱 데이터를 지운 때면 다시 잇는다",
    "permit": "폰의 알림 허가가 맞지 않는다. 앱을 열어 다시 로그인한다",
    "old_server": "팀 서버가 옛 판이라 앱 알림을 못 받는다. 팀 서버를 올린다",
    "no_key": "팀 서버에 알림 서비스 키가 없다. 서버 쪽에서 키를 둬야 한다",
    "key": "이 PC 의 Firebase 키를 쓸 수 없다. 키 파일이 깨졌거나 키가 폐기된 때다. 키를 만든 사람이 새 키 파일을 놓으면 다음 알림부터 온다",
    "push": "알림 서비스(Firebase)가 받지 않았다. 다음 알림 때 다시 해 본다",
    "limit": "짧은 시간에 너무 많이 보내 서버가 잠시 막았다. 다음 알림 때 다시 해 본다",
    "size": "알림 글이 너무 커서 서버가 받지 않았다",
    "net": "알림을 보낼 서버에 닿지 못했다. 다음 알림 때 다시 해 본다",
    "relink": "이 PC 에 이 관제소의 알림 표지가 없어 보내지 않는다. 관제소를 다른 자리로 옮겼거나 DB 만 복사한 때다. 폰에서 앱을 열면 돌아온다(로그인이 풀렸으면 로그인도 한다)",
    # 다른 폰을 이으며 붙든 폰(`applink.set_push`) — 표지는 있고 이 폰만 아직 앱을 안 열었다
    "held": "관제소를 다른 자리로 옮겼거나 DB 를 복사한 뒤로 이 폰이 앱을 연 적이 없어 보내지 않는다. 폰에서 앱을 열면 돌아온다(로그인이 풀렸으면 로그인도 한다)",
}
WHY_OTHER = "마지막 알림을 못 보냈다. 다음 알림 때 다시 해 본다"
# 직접 보내는 관제소의 `no_key` — `WHY["no_key"]` 는 팀 서버의 키가 없는 때다
WHY_OWN_KEY = "이 PC 의 Firebase 키가 없어졌다. 키를 만든 사람이 키 파일을 다시 놓으면 다음 알림부터 온다"
WHY_KEY_BACK = "마지막 알림 때 이 PC 에 Firebase 키가 없었다. 지금은 키가 있으니 다음 알림 때 다시 해 본다"
WHY_NONE = "이 폰은 알림을 받을 주소를 아직 안 알렸다. 폰에서 앱을 열면 알린다. 아래 「이 관제소가 폰으로 바로 보내기」를 켜거나 앱에서 팀 서버에 한 번 로그인해야 온다"
# 폰은 알림 주소를 알렸는데 이 PC 에 키가 없고 허가증도 없다 — 다음 알림 때 `key`·`no_key` 로 적히기 전에도 카드가 까닭과 할 일을 말한다
WHY_ADDR_ONLY = ("이 폰은 알림 주소를 알렸지만 이 PC 에 Firebase 키 파일이 없거나 쓸 수 없어 보낼 수 없다. 아래 「이 관제소가 폰으로 바로 보내기」를 켜거나, 폰의 앱에서 팀 서버에 로그인하면 온다. "
                 "키 파일은 앱의 Firebase 프로젝트를 만든 사람만 둔다")
# 이 문장들 뒤에는 「놓는 방법」 링크가 붙는다(키를 놓아야 풀리는 까닭 — 키를 만든 사람이 읽는 글이다. 다른 사람에게 키를 달라고 하지 않는다)
KEY_WHYS = (WHY["key"], WHY_OWN_KEY, WHY_ADDR_ONLY)

# 관제소가 자기 키로 바로 보내는 길(`wp:` 주소, 이슈 #20775)의 까닭 — 나머지 낱말은 `WHY` 그대로다
WHY_WP = {
    "key": "구글이 이 관제소의 알림 키를 거절했다. 키를 새로 만들고 폰에서 앱을 연다",
    "no_key": "이 관제소의 알림 키 파일이 없다. 키를 새로 만든다",
    "push": "구글 푸시 서버가 받지 않았다. 다음 알림 때 다시 해 본다",
    "limit": "짧은 시간에 너무 많이 보내 구글 푸시 서버가 잠시 막았다. 다음 알림 때 다시 해 본다",
    "net": "알림을 보낼 구글 푸시 서버에 닿지 못했다. 다음 알림 때 다시 해 본다",
    "size": "알림 글이 너무 커서 구글 푸시 서버가 받지 않았다",
}
NO_FALLBACK = "팀 서버로 돌리지 않았다"      # 물러서기가 꺼진 관제소에서 진 옮긴 폰의 까닭 뒤에 붙는다

WAYS = {"wp": "이 관제소가 바로", "own": "이 PC 의 Firebase 키로 바로", "server": "팀 서버를 거쳐"}
GOT_LATE = " (앱을 열면 새로 적힌다)"
HINT_MOVE = "폰에서 앱을 열면 바로 보내기로 바뀐다. 안 바뀌면 앱을 업데이트한다"

# 「폰 알림」 줄의 바로 보내기(이슈 #20775)
ON_WORDS = "이 관제소가 바로 보낸다"
TURN_ON = "이 관제소가 폰으로 바로 보내기"
TURN_ON_NOTE = "팀 서버를 거치지 않는다. 폰에서 앱을 한 번 열면 바뀐다"
COPY_NOTE = "사본 관제소에서는 켤 수 없다"
KEY_LOST = "알림 키 파일이 없다. 키를 새로 만들면 폰이 앱을 열 때 돌아온다"
FALLBACK_NAME = "바로 보내기가 지면 팀 서버로"
NEW_KEY = ("키 새로 만들기", "알림 키를 새로 만든다. 옛 주소는 못 쓰게 된다. 신호를 못 받은 폰은 앱을 열면 새 주소를 알린다.", "replay")
TURN_OFF = ("끄고 키 지우기", "바로 보내기를 끄고 알림 키를 지운다. 폰 알림은 전의 길로 가고, 폰에서 앱을 열면 새 길을 알린다.", "delete")

# 폰 잇기 — 못 잇는 까닭(`applink.join_info` 의 `why`)마다 (무엇이 안 되나, 할 일). 서버 답 409 의 `error` 와 같은 넷이다
JOIN_WHY = {
    "long": ("관제소 주소가 길어 그림에 다 안 들어간다", "더 짧은 https 주소를 관제소 주소로 정한다"),
    "loopback": ("이 관제소는 이 PC 안에서만 열린다", "폰이 닿는 https 주소를 관제소 주소로 정한다"),
    "http": ("https 가 아니라 폰이 이을 수 없다", "https 주소를 관제소 주소로 정한다"),
    "cert": ("인증서를 못 읽었다", "인증서를 싣고 관제소를 다시 띄운다"),
}
FIX_DOC, FIX_HEADING = "deploy.md", "폰 앱을 이을 수 없을 때(이슈 #20594)"      # 고치는 길 — `docs/deploy.md` 의 이 절(시험이 절이 있는지 잰다)
KEY_DOC = "phone-app-key.md"                                                     # 「놓는 방법」 — 키 파일을 이 PC 에 놓는 길


# 앱이 쓰이면서 스스로 확인하는 것(`applink.MARK_KINDS`) → 카드의 글. 사람에게 묻지 않고 되는지 안다
MARKS = (("open", "알림을 누르면 그 화면이 열린다"),
         ("drop", "답했거나 본 알림이 폰에서 저절로 사라진다"),
         ("stay", "하루 뒤에도 로그인이 남아 있다"),
         ("qr", "QR 로 잇는다"),
         ("names", "접힌 알림이 어느 관제소 것인지 말한다"),
         ("rec", "이름 붙인 녹음이 관제소에서 글이 된다"),
         ("night", "밤을 넘긴 뒤에도 통화녹음을 바로 알아챈다"),
         ("boot", "폰을 다시 켠 뒤에도 통화녹음을 바로 알아챈다"))
# `late` 는 확인 수에 안 드는 낱말이다 — 있었던 때만 목록 아래 한 줄로 말한다
LATE_TEXT = "늦게 알아챈 통화녹음이 있었다"
MARKS_NONE = "쓰면서 확인된 것 — 앱 0.3.1 부터 저절로 적힌다"


def _past(raw, now):
    """폰이 적은 때 → 「3시간 전」. 폰 시계가 몇 분 앞서면 앞날로 적혀 온다 — 지금으로 자른다."""
    now = now or datetime.datetime.now()
    return ui.ago(min(str(raw), now.isoformat(timespec="seconds")), now=now)


def _marks_html(phone, now):
    """폰 줄의 「쓰면서 확인된 것」 — 적은 것이 있으면 접은 줄 하나(펴면 여덟 줄, `late` 가 있으면 셈 밖의 한 줄 더), 하나도 없으면 한 줄."""
    got = phone.get("marks") or {}
    done = sum(1 for k, _ in MARKS if k in got)
    if not done and "late" not in got:
        return f'<span class="app-mk-none">{MARKS_NONE}</span>'
    lines = "".join(
        f'<li class="{"ok" if k in got else "no"}"><span>{ui.esc(text)}</span>'
        f'<span class="app-mk-at num">{ui.esc(_past(got[k]["last"], now)) if k in got else "아직"}</span></li>'
        for k, text in MARKS)
    late = (f'<p class="app-mk-late"><span>{ui.esc(LATE_TEXT)}</span><span class="app-mk-at num">{ui.esc(_past(got["late"]["last"], now))}</span></p>'
            if "late" in got else "")
    return (f'<details class="app-marks"><summary class="num">쓰면서 확인된 것 {done}/{len(MARKS)}</summary>'
            f'<ul>{lines}</ul>{late}</details>')


# ── 「옮긴 파일 지우기」 한 줄(이슈 #20704 판 1) ─────────────────────────────────────────────

FILES_NAME = "옮긴 파일 지우기"
FILES_LATE = datetime.timedelta(hours=72)         # 이보다 오래 안 보냈으면 때 조각이 경고다
FILES_NOACCESS = "폰의 파일 접근이 꺼져 멈춤"
FILES_OFF = "폰에서 껐거나 보낼 곳을 바꿨다"
FILES_UNREAD = "지금 못 읽었다"
# 그 폰의 `summary` 를 못 읽었을 때 `settings_page._app_card` 가 싣는 값
UNREAD = {"unread": True}
FILES_RELAYED = "폴더와 파일 이름은 관제소를 도메인이 아닌 직접 주소로 열어야 보인다"
# 못 읽는 폴더 — 개수 대신 까닭. 파일 접근이 꺼진 것은 접힌 줄이 말한다
FOLDER_BAD = {"missing": "폰에 이 폴더가 없다", "unreadable": "폰이 이 폴더를 못 읽었다"}


def _local(raw):
    """`phonefiles` 가 주는 오프셋 붙은 때 → 지역 시각(오프셋 없이). `now` 와 빼고 날짜를 견주려면 같은 꼴이어야 한다."""
    return datetime.datetime.fromisoformat(raw).astimezone().replace(tzinfo=None)


def _clock(raw, now):
    """오늘이면 시각만, 그 앞은 월일과 시각(해가 다르면 해까지)."""
    at = _local(raw)
    return at.strftime("%H:%M") if at.date() == now.date() else ui.fmt_dt(raw, now=now)


def _size(n):
    """파일 크기 — 폰 화면과 같은 셈(1MB = 1,000,000바이트, 10MB 아래는 소수 한 자리)."""
    mb = n / 1e6
    if mb >= 999.5:
        return f"{mb / 1000:.1f}GB"
    return f"{max(mb, 0.1):.1f}MB" if mb < 9.95 else f"{round(mb)}MB"


def _warn(text):
    return f'<span class="wn">{ui.esc(text)}</span>'


def _sent_piece(got, now):
    """「폰이 16:10 에 보냄」 — 72시간을 넘겼으면 며칠 전인지까지 경고로 말한다. 때를 못 읽는 값이면 빈 글."""
    if not got["beat_at"]:
        return ""
    at = _local(got["beat_at"])
    gap = now - at
    if gap > FILES_LATE:
        return _warn(f"폰이 마지막으로 보낸 때 {gap.days}일 전({ui.fmt_dt(got['beat_at'], now=now)})")
    day = (now.date() - at.date()).days
    when = _clock(got["beat_at"], now) if day != 1 else f"어제 {at:%H:%M}"
    return ui.esc(f"폰이 {when} 에 보냄")


def _head_pieces(got, now):
    """접힌 줄의 조각들(이미 이스케이프했다) — 수와 때만이라 도메인으로 연 화면에도 그대로 간다."""
    pieces = [FILES_NAME, _warn(FILES_NOACCESS) if got["noaccess"] else "", f"폴더 {got['n_folders']}개",
              "" if got["noaccess"] else f"파일 {got['n_files']}개", _sent_piece(got, now),
              f"부탁 {got['wait']}건 기다림" if got["wait"] else ""]
    return " · ".join(f'<span class="pt">{x}</span>' for x in pieces if x)


def _li(a, b, c="", d=""):
    """펼친 줄의 네 칸(이름, 말, 수나 크기, 때) — 넘기는 값은 이미 이스케이프했다."""
    return f'<li><span>{a}</span><span>{b}</span><span class="r num">{c}</span><span class="r num">{d}</span></li>'


def _folder_li(f, noaccess):
    path = ui.esc(f["path"])
    if f["state"] in FOLDER_BAD:
        return _li(path, _warn(FOLDER_BAD[f["state"]]))
    kind = f'{", ".join(f["types"])} · {"7일 보관" if f["keep"] else "바로 지움"}'
    return _li(path, ui.esc(kind), "" if noaccess else f'{int(f["n"])}개')


def _ask_word(a):
    """결과 한 낱말과 그림 — 남긴 것(「달라서 남김」·「못 지움」)은 경고색."""
    state = a["state"]
    text = ui.esc(phonefiles.RESULT_TEXT.get(state, state))
    if state == "differs":
        return f'<span class="wn">{ui.icon("info")}{text}</span>'
    if state == "failed":
        return f'<span class="wn">{ui.icon("warning")}{text}</span>'
    if state == "gone":
        return ui.icon("remove") + text
    return ui.icon("delete") + text + (" · 폰에서 되살림" if a["restored_at"] else "")


def _ask_li(a, now):
    name = ui.esc(a["name"])
    if a["place"]:
        name += f'<span class="pl">PC 사본 {ui.esc(a["place"])}</span>'      # 받은 글자 그대로 — 링크가 아니다
    why = f' · {ui.esc(phonefiles.WHY_TEXT.get(a["why"], a["why"]))}' if a["why"] else ""
    return _li(name, f'{_ask_word(a)}{why} · {ui.esc(a["tool"])}', _size(a["size"]),
               ui.esc(_clock(a["done_at"], now)) if a["done_at"] else "")


def files_line(got, direct, now):
    """폰 줄 아래의 「옮긴 파일 지우기」 — `got` 은 `phonefiles.summary` 의 값이고 None(한 번도 안 켰다)이면 빈 글이다. `direct` 가 거짓이면
    (도메인으로 연 화면) 수와 때만 든 펴지지 않는 줄이다. 끈 폰과 못 읽은 폰(`UNREAD`)도 펴지지 않는 한 줄이다."""
    if got is None:
        return ""
    if got.get("unread"):
        return f'<span class="app-fl-off num">{FILES_NAME} · {FILES_UNREAD}</span>'
    now = now or datetime.datetime.now()
    if not got["on"]:
        at = f'({ui.fmt_dt(got["off_at"], now=now)})' if got["off_at"] else ""
        return f'<span class="app-fl-off num">{FILES_NAME} · {FILES_OFF}{ui.esc(at)}</span>'
    head = _head_pieces(got, now)
    if not direct:
        return f'<span class="app-fl-off num">{head}<span class="nt2">{FILES_RELAYED}</span></span>'
    folders = "".join(_folder_li(f, got["noaccess"]) for f in got["folders"])
    body = f'<p class="hd2">폴더</p><ul>{folders}</ul>' if folders else ""
    if got["last"]:
        rows = "".join(_ask_li(a, now) for a in got["last"])
        body += f'<p class="hd2">최근 결과 {len(got["last"])}건</p><ul>{rows}</ul>'
    return f'<details class="app-marks app-files"><summary class="num">{head}</summary>{body}</details>'


def rec_page():
    """`/app/rec`(이슈 #20594 판 4) — 관제소 앱은 이 주소를 가로채 녹음 화면을 연다. 여기까지 온 것은 브라우저라 어디서 여는지만 말한다."""
    body = ('<div class="card apprec"><p class="empty">폰 녹음은 관제소 앱에서 연다</p>'
            f'{ui.empty_act(ui.next_link("build", "폰 앱 설정", BACK))}</div>')
    return ui.page("폰 녹음", body, active=ui.APP_REC)


def why_text(way, word, moved=False, fallback=False):
    """까닭 낱말 → 사람 말. 관제소가 자기 키로 보내는 길(`wp`, 옮긴 폰이고 팀 서버로 돌지 않은 때)은 `WHY_WP` 가 이긴다. 옮긴 폰이 물러서기 없이
    진 까닭에는 「팀 서버로 돌리지 않았다」를 붙인다."""
    wp = way == "wp" or (moved and way != "server")
    text = (WHY_WP.get(word) if wp else None) or WHY.get(word, WHY_OTHER)
    return f"{text}. {NO_FALLBACK}" if moved and not fallback else text


def push_text(phone, fallback=False):
    """`(이름, 까닭)` — 이름은 「알림이 온다」·「알림이 안 온다」, 까닭은 안 오는 때의 한 줄(오면 빈 글)."""
    state, err = phone.get("push"), phone.get("push_err") or ""
    if phone.get("moved"):
        word = "gone" if state == "dead" else err or ("" if state == "on" else "no_key")
        if not word:
            return "알림이 온다", ""
        return "알림이 안 온다", why_text(phone.get("way") or "", word, True, fallback)
    if state == "dead":
        return "알림이 안 온다", WHY["gone"]
    if state != "on":
        # 길을 새로 적으면 오류가 지워지므로, 오류가 남은 채 보낼 길이 없는 폰은 폰 주소만 있고 이 PC 의 키가 없는 폰이다
        if err in ("key", "relink", "held"):
            return "알림이 안 온다", WHY[err]
        return "알림이 안 온다", WHY_OWN_KEY if err else WHY_ADDR_ONLY if phone.get("has_addr") else WHY_NONE
    if err == "no_key" and phone.get("way") == "own":
        return "알림이 안 온다", WHY_KEY_BACK
    if err:
        return "알림이 안 온다", WHY.get(err, WHY_OTHER)
    return "알림이 온다", ""


def _doc(name, anchor=""):
    """관제소 문서(그 절) 주소, 접두 없는 꼴 — 칸에 넣는 쪽이 `ui.url` 을 건다. 문서 화면 모듈은 함수 안에서 싣는다(그 모듈이 `ui` 를 싣는다)."""
    import docs_page
    return docs_page.doc_href(name, anchor)


def _fix_href():
    import docsections
    return _doc(FIX_DOC, docsections.Slugger()(docsections.plain_heading(FIX_HEADING)))


def _key_link():
    return f'<a class="app-fix" href="{ui.esc(ui.url(_doc(KEY_DOC)))}">놓는 방법</a>'


def _behind(p):
    """보낸 때보다 받은 때가 1분 넘게 이른가 — 폰은 받은 때를 앱을 열 때 알리므로 못 받은 것처럼 읽히지 않게 한마디를 붙인다.
    한 번도 안 알린 폰(옛 앱일 수 있다)에는 안 붙인다."""
    sent, got = p.get("sent_at"), p.get("got_at")
    return bool(sent and got) and (datetime.datetime.fromisoformat(got) < datetime.datetime.fromisoformat(sent) - datetime.timedelta(minutes=1))


def _way_html(p, now, wp):
    """폰 줄의 길·보낸 때·받은 때와, 켠 관제소에서 아직 안 옮긴 폰의 할 일. 키가 없으면 앱을 열어도 안 바뀌어 할 일을 안 적는다."""
    way = p.get("way") or ""
    when = lambda raw: ui.esc(_past(raw, now)) if raw else "아직"      # noqa: E731
    head = f'{ui.esc(WAYS[way])} · ' if way in WAYS else ""
    line = (f'<span class="app-meta app-way">{head}보낸 때 <span class="num">{when(p.get("sent_at"))}</span> · '
            f'폰이 받은 때 <span class="num">{when(p.get("got_at"))}</span>{GOT_LATE if _behind(p) else ""}</span>')
    hint = wp and wp["on"] and wp["key"] and way != "wp"
    return line + (f'<span class="app-meta app-hint">{HINT_MOVE}</span>' if hint else "")


def _test_html(name):
    return (f'<div class="app-test"><button type="button" class="app-btn" data-app-test aria-label="{name} 시험 알림">'
            f'{ui.icon("send")}시험 알림</button><span class="app-test-out" role="status" data-app-test-out></span></div>')


def _row(token, p, now, direct, wp):
    name = ui.esc(p.get("label") or "폰")
    made = ui.esc(ui.fmt_dt(p.get("created"), now=now))
    last = ui.esc(ui.ago(p.get("last_at"), now=now) or "아직 안 썼다")
    status, why = push_text(p, bool(wp and wp["fallback"]))
    ok = status == "알림이 온다"
    icon = ui.icon("notifications") if ok else ui.icon("notifications_off")      # 스캔(`icon_scan`)은 첫 인자의 글자만 읽는다
    key_link = f" {_key_link()}" if why in KEY_WHYS else ""
    why_html = f'<span class="app-why">{ui.esc(why)}{key_link}</span>' if why else ""
    return (f'<li class="app-row" data-app-phone="{int(p["id"])}">'
            f'<b class="app-nm">{name}</b>'
            f'<span class="app-meta">이은 때 <span class="num">{made}</span> · 마지막으로 쓴 때 <span class="num">{last}</span></span>'
            f'<span class="app-st {"ok" if ok else "wr"}">{icon}{ui.esc(status)}</span>{why_html}'
            f'{_way_html(p, now, wp)}{_test_html(name)}'
            f'<details class="app-off"><summary class="app-btn"><span class="when-closed">{ui.icon("link_off")}끊기</span>'
            f'<span class="when-open">그만</span></summary>'
            f'<div class="app-cf" role="group" aria-label="{name} 끊기 확인"><p><b>{name}</b> — 이 폰을 끊는다. 이 관제소를 못 열고 '
            f'알림도 못 받는다. 다시 쓰려면 폰에서 앱으로 다시 잇는다.</p>'
            f'<form method="post" action="{ui.esc(ui.addr(OFF_PATH))}">'
            f'<input type="hidden" name="token" value="{ui.esc(token)}"><input type="hidden" name="id" value="{int(p["id"])}">'
            f'<button class="app-btn dg" type="submit" aria-label="{name} 끊기">{ui.icon("link_off")}끊기</button></form></div></details>'
            f'{_marks_html(p, now)}{files_line(p.get("files"), direct, now)}</li>')


def push_line(phones, own):
    """「폰 알림」 줄 → `(상태 글, 오나, 덧글, 놓는 방법 링크를 붙이나)` — 이 관제소가 폰에 알림을 어느 길로 보내나.
    키가 있으면 직접, 없고 허가증으로 갈 폰이 있으면 팀 서버, 둘 다 없으면 안 온다. 키의 내용·프로젝트·계정은 이 줄에 오지도 않는다."""
    team = any(p.get("push") == "on" and p.get("way") == "server" for p in phones)
    if own:
        note = "이 PC 의 Firebase 키로 폰에 바로 보낸다." + (" 허가증만 있는 폰은 팀 서버가 보낸다." if team else "")
        return "이 PC 가 직접 보낸다", True, note, False
    if team:
        return "팀 서버가 보낸다", True, "이은 폰이 팀 서버에 로그인해 받은 허가증으로 간다.", False
    return ("알림이 안 온다", False,
            "아래 단추로 바로 보내기를 켜거나, 이은 폰의 앱에서 팀 서버에 한 번 로그인하면 간다. "
            "키 파일은 앱의 Firebase 프로젝트를 만든 사람만 이 PC 에 둔다.", True)


def _direct_form(token, act, button):
    """`POST /settings/app/direct` 폼 하나 — `button` 은 이미 이스케이프한 `<button type="submit">`."""
    return (f'<form method="post" action="{ui.esc(ui.addr(DIRECT_PATH))}"><input type="hidden" name="token" value="{ui.esc(token)}">'
            f'<input type="hidden" name="act" value="{act}">{button}</form>')


def _confirm(token, act, words):
    """접은 확인 칸(끊기와 같은 꼴) — 펴면 글과 제출 단추."""
    label, text, icon = words
    button = f'<button class="app-btn dg" type="submit">{ui.icon(icon)}{label}</button>'
    return (f'<details class="app-off"><summary class="app-btn"><span class="when-closed">{ui.icon(icon)}{label}</span>'
            f'<span class="when-open">그만</span></summary>'
            f'<div class="app-cf" role="group" aria-label="{label} 확인"><p>{text}</p>{_direct_form(token, act, button)}</div></details>')


def _switch(token, on):
    act = "fallback-off" if on else "fallback-on"
    button = (f'<button class="app-btn app-sw" type="submit" role="switch" aria-checked="{"true" if on else "false"}">'
              f'{FALLBACK_NAME}<b>{"켜짐" if on else "꺼짐"}</b></button>')
    return _direct_form(token, act, button)


def _wp_html(token, wp):
    """켠 관제소의 「폰 알림」 줄 — 상태, 키 갈기·끄기 확인 칸, 물러서기 스위치. 키를 못 읽으면 경고와 키 갈기·끄기. 사본은 단추가 없다."""
    ready = wp["key"]
    status = (f'<span class="app-st ok">{ui.icon("notifications")}{ON_WORDS}</span>' if ready else
              f'<p class="app-bad">{ui.icon("notifications_off")}<span>{KEY_LOST}</span></p>')
    if wp["copy"]:
        return status + f'<p class="app-note">{COPY_NOTE}</p>'
    acts = _confirm(token, "new-key", NEW_KEY) + _confirm(token, "off", TURN_OFF)
    return status + f'<div class="app-wp">{acts}{_switch(token, wp["fallback"]) if ready else ""}</div>'


def _push_html(phones, own, token="", wp=None):
    head = '<div class="app-push" data-app-push><b class="app-k">폰 알림</b>'
    if wp and wp.get("fail"):
        head += f'<p class="app-bad" role="status">{ui.icon("warning")}<span>방금 누른 것이 안 됐다. {ui.esc(wp["fail"])}</span></p>'
    if wp and wp["on"]:
        return head + _wp_html(token, wp) + "</div>"
    status, ok, note, link = push_line(phones, own)
    icon = ui.icon("notifications") if ok else ui.icon("notifications_off")
    extra = ""
    if wp and wp["copy"]:
        extra = f'<p class="app-note">{COPY_NOTE}</p>'
    elif wp:
        button = f'<button class="app-btn" type="submit">{ui.icon("notifications")}{TURN_ON}</button>'
        extra = f'<div class="app-wp">{_direct_form(token, "on", button)}<p class="app-note">{TURN_ON_NOTE}</p></div>'
    return (head + f'<span class="app-st {"ok" if ok else "wr"}">{icon}{ui.esc(status)}</span>'
            f'<p class="app-note">{ui.esc(note)}{" " + _key_link() if link else ""}</p>{extra}</div>')


GET_PATH = "/app"                                                                # 팀 서버 포털의 「모바일 앱」 화면
GET_TEAM = "팀 서버의 「모바일 앱」 화면이다. PC 에서 열면 폰으로 찍을 그림이 나온다"
GET_NONE = "앱을 준 사람에게 받는 링크를 부탁한다. 링크는 만든 날부터 7일 동안 열린다"


def _get_html(team):
    """「앱 받기」 줄 — `team` 은 팀 서버 주소(`teamapi.url()`)다. 없거나 웹 주소가 아니면 단추 없이 부탁할 사람을 말한다."""
    if not team.startswith(("http://", "https://")):
        return f'<div class="app-get" data-app-get><b class="app-k">앱 받기</b><p class="app-note">{GET_NONE}</p></div>'
    get_href = team + GET_PATH
    return ('<div class="app-get" data-app-get><b class="app-k">앱 받기</b>'
            f'<a class="app-btn" href="{ui.esc(get_href)}" target="_blank" rel="noopener">{ui.icon("open_in_new")}받는 화면 열기</a>'
            f'<p class="app-note">{GET_TEAM}</p></div>')


def _join_html(token, join):
    """「폰 잇기」 줄 — 못 잇는 꼴이면 까닭과 고치는 길, 아니면 단추와 닫힌 칸(`web/appqr.js` 가 펼칠 때 채운다). `join` 은 `applink.join_info()` 의 값이고
    `None` 이면(부르는 쪽이 못 쟀다) 잇는 꼴로 그리고 서버의 답(409)이 가른다."""
    why = (join or {}).get("why")
    if why in JOIN_WHY:
        what, todo = JOIN_WHY[why]
        return ('<div class="app-join" data-app-join-bad><b class="app-k">폰 잇기</b>'
                f'<p class="app-bad">{ui.icon("link_off")}<span><b>QR 을 띄울 수 없다</b> — {ui.esc(what)}. {ui.esc(todo)}. '
                f'<a class="app-fix" href="{ui.esc(ui.url(_fix_href()))}">고치는 법</a></span></p></div>')
    reasons = "".join(f' data-why-{k}="{ui.esc(a)}. {ui.esc(b)}."' for k, (a, b) in JOIN_WHY.items())
    return (f'<div class="app-join" data-app-join data-token="{ui.esc(token)}" data-fix="{ui.esc(ui.url(_fix_href()))}"{reasons}>'
            '<div class="app-jrow"><b class="app-k">폰 잇기</b>'
            f'<button type="button" class="app-btn pri" data-app-open aria-expanded="false" aria-controls="app-panel" hidden>{ui.icon("qr_code_2")}QR 띄우기</button>'
            '<noscript><p class="app-note">QR 띄우기는 스크립트가 켜져 있어야 한다</p></noscript>'
            '<p class="app-note">팀에서 쓰는 관제소는 앱에서 로그인하면 이어진다. 「옮긴 파일 지우기」를 쓰려면 이 QR 도 한 번 찍는다</p></div>'
            '<div class="app-panel" id="app-panel" data-app-panel hidden>'
            '<div class="app-qrb" data-app-qr></div>'
            '<div class="app-jbody">'
            '<p>폰의 관제소 앱에서 <b>「PC 의 QR 찍기」</b>를 누르고 이 그림을 찍는다.</p>'
            '<p class="app-note num" role="timer" data-app-clock></p>'
            '<p class="app-note">카메라를 못 쓰면 앱에 이것을 적는다.</p>'
            '<dl class="app-dl num"><dt>주소</dt><dd data-app-url></dd><dt>코드</dt><dd data-app-code></dd>'
            '<dt>확인 글자</dt><dd data-app-print></dd></dl>'
            '<p class="app-msg" role="status" data-app-msg hidden></p>'
            f'<a class="app-fix" data-app-fix href="{ui.esc(ui.url(_fix_href()))}" hidden>고치는 법</a>'
            '<div class="app-acts"><button type="button" class="app-btn" data-app-again hidden>새 그림 띄우기</button>'
            '<button type="button" class="app-btn" data-app-close>그만</button></div>'
            '</div></div></div>')


def settings_card(token, phones, now=None, head_tail="", join=None, own=False, team="", direct=False, wp=None):
    """설정 화면 「폰 앱」 카드(`settings_page._app_card` 가 「PC」 카드 뒤에 싣는다) — `<div class="card" id="sec-app">` 로 시작한다
    (절 이동 칩 시험이 그 꼴만 센다). `head_tail` 은 머리 제목 뒤에 붙는 조각(이미 이스케이프한 것). `join` 은 `applink.join_info()` 의 값,
    `own` 은 이 관제소가 직접 보낼 키를 가졌나(`applink.own_push()`), `team` 은 팀 서버 주소(`teamapi.url()`). `direct` 는 도메인이 아닌
    직접 주소로 연 화면인가 — 참일 때만 폰의 줄(`p["files"]`)에 폴더와 파일 이름을 싣는다. 안 주면 안 싣는다. `wp` 는 바로 보내기의 상태
    `{"on","key","fallback","copy","fail"}`(비밀은 없다. `fail` 은 마지막에 누른 것이 안 된 까닭)이고 안 주면 그 조작을 안 그린다."""
    head = f'<div class="card" id="sec-app"><div class="card-head"><span class="card-title">폰 앱</span>{head_tail}</div>'
    import settings_page                                     # 함수 안 — 설정 화면이 이 모듈을 부른다
    lead = f'<p class="app-lead">{settings_page.card_lead("sec-app")}</p>'
    if not phones:
        body = ('<p class="app-empty"><b>아직 이은 폰이 없다.</b></p>'
                '<p class="app-lead">폰의 관제소 앱에서 GitHub 로 로그인하거나, 위 「폰 잇기」의 QR 을 앱으로 찍으면 이어진다.</p>')
    else:
        body = '<ul class="app-list">' + "".join(_row(token, p, now, direct, wp) for p in phones) + "</ul>"
    done = f'<p class="app-done" role="status" data-app-done hidden>{ui.icon("check_circle")}<span data-app-done-text></span></p>'
    return (head + lead + f'<div class="appset" data-app-tests data-token="{ui.esc(token)}">{done}{_get_html(team)}{_join_html(token, join)}'
            f'<div class="app-phones" data-app-phones>{body}</div>{_push_html(phones, own, token, wp)}</div></div>')
