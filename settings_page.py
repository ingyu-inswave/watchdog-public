"""설정 화면(/settings, 이슈 #189 3항 → #240 C3) — 흩어진 설정을 한 자리에.

**무엇을 그릴지·어떻게 판정할지는 `defaults.SPECS` 가 정한다** — 이 화면은
레지스트리를 그룹 순서로 순회해 렌더하고, 저장도 같은 표를 순회한다. 키를
새로 열려면 여기가 아니라 `defaults.SPECS` 에 한 줄이다(그 키의 독자가
있어야 한다 — `tests/test_defaults.py` 의 grep 그물).

기존 키의 **판정은 원래 주인이 한다** — `merge.auto` 는 merge_queue, 달력 칸
(`cal.overlay_personal`·`cal.work_id`)은 google 플러그인(판 G 의 설정 자리, `cal.view` 는 판 3 에서 걷혔다).
`defaults.coerce` 는 그 판정과 동치일 뿐 대신하지 않는다(overlay 의 '명시 "0"
이어야 꺼짐' 이 그 예 — tracker.setting_get 주석이 SOT). 알림 게이트(notify.*)
는 /notifications 폼이 정본이라 링크 카드만 둔다.

**폼은 하나다.** 카드별로 쪼개면 체크박스 "항상 쓴다" 규칙(풀린 박스는 폼에
안 실리므로 "0" 으로 쓴다 — 안 쓰면 영영 못 끈다)이 다른 카드의 체크박스를
전부 "0" 으로 덮는다.

**저장은 칸의 `scope` 가 가른다**(이슈 #1157 P3). 사람 설정(`scope="person"`)은 `people.pref_set` 으로,
나머지는 `setting` 표에 쓴다 — 개인 콘솔에서는 둘 다 같은 `setting` 표다.

**전체 폼과 부분 POST 를 표식으로 가른다.** 화면 폼은 `_form=settings`
(`FORM_MARKER`)를 싣고, 그 표식이 있을 때만 "안 실린 bool = 0" 규칙이 돈다.
표식 없는 POST(`bin/console post /settings/save launch_model=sonnet`, 이슈
#240 E3-23)는 **보낸 키만** 쓴다 — 안 가르면 키 하나를 바꾸는 CLI 한 줄이
merge.auto·cal.overlay_personal 을 "0" 으로, cal.work_id 를 "" 로 조용히
덮는다(독립 리뷰 Important 2 실측). 부분 POST 의 bool 은 "1"/"0" 명시값만
받는다. 빈 값(`issue_tags=`)은 콘솔 `parse_qs` 가 버리므로 부분 POST 로는
text 를 비울 수 없다 — 비우기는 화면 폼(전체)으로.

**화면 폼도 바뀐 칸만 쓴다**(이슈 #2310 판 2). `web/settings.js` 가 제출 직전에 바뀐 칸 이름을 `_changed`
(`CHANGED`)에 쉼표로 실으면 그 이름의 칸만 쓴다 — 폼에 실린 나머지 값은 화면을 열 때의 것이라, 그대로 쓰면
다른 탭이나 CLI 가 그새 바꾼 값을 옛 값으로 되돌린다. 스크립트가 없으면 `_changed` 도 없고 전체 폼 뜻 그대로다.

**수 칸은 직접 적는다**(이슈 #20252). 폭(`defaults.bounds`)이 있는 int 칸은 고르기 칸이 아니라 숫자 칸이고, 옛 보기는
`<datalist>` 제안으로 남는다. 판정은 서버가 한다 — 폼은 `novalidate` 라 브라우저가 폭 밖 제출을 막지 않고, 저장이 거절한 칸은
`/settings?bad=<칸>&v_<칸>=<적은 글>#set-<칸>` 으로 돌려보내 그 칸 옆에 까닭(`defaults.reject`)을 보이고 적은 글을 칸에 둔다.
같은 제출의 나머지 칸은 저장된다(거절한 칸만 옛 값).

**「데스크톱 창」·「보기」 카드는 저장 폼 밖이다**(`LIVE_GROUPS`). 아래는 「보기」 글이고 「데스크톱 창」(이슈 #20433, `web/deskset.js`)도 남기는
계약이 같다. **「보기」 카드**(이슈 #20317 판단 14·27, 저장 계약 18절). 고르면 기기 스크립트(`wdView.setKey`)가 그 키 하나를
부분 POST 로 바로 남기고, 저장 단추가 없다. 전체 폼(`_form=settings`)은 이 그룹들(`LIVE_GROUPS`)을 칸이 실려 와도 쓰지 않는다 —
쓰면 다른 기기에서 바뀐 보기 값을 이 화면을 열 때의 값으로 덮고, 행이 없는 키에 공장값 행을 만들어 옛 값 옮기기(판단 25)를 막는다.
스크립트가 없으면 이 카드의 칸은 저장되지 않는다. 기기 스크립트의 부분 POST 는 표식(`LIVE_MARKER`)을 실어 화면 이동(302) 대신
결과(204·400·503)를 받는다 — 표식 없는 부분 POST 와 전체 폼은 옛 계약 그대로다.
"""
import re
import sqlite3
import sys
import time
import urllib.parse

import auth
import autorepair   # 머지 큐 카드 잡 줄의 띠 꼴(이슈 #20277)
import claude_run
import config
import connect_view
import defaults
import devdoor
import driver
import factory_basket
import factory_view
import findlist
import mylinks_view
import pace   # 처리량 단계 — 두 상한 밑 지금 값과 손 줄(이슈 #20511)
import people
import plugin_registry
import settle
import teamset
import teamset_view
import tracker
import ui

# 화면 폼의 표식(name=value). 있으면 전체 폼 의미(안 실린 bool → "0"), 없으면
# 부분 POST(보낸 키만) — 모듈 머리말.
FORM_MARKER = ("_form", "settings")
# 바뀐 칸 이름(쉼표로 나눈 `defaults.form_name`) — 스크립트가 싣는다. 바뀐 것이 없으면 「,」 하나(빈 값은 폼에서 사라진다).
CHANGED = "_changed"
# 저장이 거절한 칸(이슈 #20252) — 되돌려 보내는 주소의 쿼리. `BAD` 는 칸 이름(되풀이), `BAD_VAL + 칸 이름` 은 적은 글이다
# (빈 글이면 쿼리에서 빠진다 — 칸 이름만 있으면 빈 글로 읽는다).
BAD = "bad"
BAD_VAL = "v_"
# 찾기 상태를 저장 뒤에도 잇는 폼 숨은 칸(이슈 #20485 6-1, 판단 42) — `web/settingsfind.js` 가 제출 때 채운다. 저장하면 같은 `q`·`c` 로 돌아온다.
FIND_Q = "_fq"
FIND_C = "_fc"
FIND_T = "_ft"                                 # 「팀이 정한 칸」 보기 켬(이슈 #20575) — 팀에 이어진 콘솔만 싣는다
# 바로 걸리는 카드의 꼬리표(판단 29) — 거를 때도 늘 선다
LIVE_TAG = '<span class="set-tag">바로 걸림</span>'
# 카드 머리의 맞은 칸 수 자리(스크립트가 거르는 동안 채운다)
HEAD_N = '<span class="set-hn" hidden></span>'
# 폰 ＋ 「이 화면」 칸의 「절로 가기」(판단 44) — `(열쇠, 이름, 아이콘, 대상)`. 대상은 찾기 줄의 숨은 단추(`data-pact="toc"`)다. 필터 메뉴 항목도 같은 아이콘이다
ACT_TOC = ("toc", "절로 가기", "toc", "toc")

# 고르면 바로 거는 그룹(이슈 #20317) — 저장 폼 밖 카드에 서고, 전체 폼 저장이 쓰지 않는다(모듈 머리말).
LIVE_GROUP = "view"
DESK_GROUP = "desk"                             # 「데스크톱 창」 카드(이슈 #20433)
TERM_GROUP = "term"                             # 「PC 에 붙기」 카드(이슈 #20898, `termset_view`) — 칸 넷을 그 카드가 제 꼴로 그린다
LIVE_GROUPS = (DESK_GROUP, LIVE_GROUP, TERM_GROUP)
# 폼 밖 카드 `(id, 제목, 찾기용 머리 글)` — 검색 창 원천(`findlist`)과 설정 화면 필터가 읽는다(이슈 #20485 6-1, 판단 9). 머리 글이 늘 같은
# 카드는 화면도 이 글을 그린다(`card_lead` — 다른 모듈의 카드는 함수 안에서 늦게 import 한다, 순환). 머리 글이 때마다 바뀌는 넷
# (`sec-skipped`·`sec-menu`·`sec-links`·`relay-card`)과 상태 글이 머리인 `sec-door` 는 여기 글을 찾기에만 쓰고 화면은 제 글을 그린다.
CARDS = (
    ("sec-skipped", "켤 때 빠진 것", "관제소를 켤 때 멈추거나 실패해 빠진 플러그인과 사이트 설정의 틀린 링크 줄"),
    ("sec-menu", "내 메뉴", "메뉴 맨 위에 설 화면과 그 차례·이름을 고친다"),
    ("sec-factory", "공장값 바꾸기", "올리면 이슈가 생긴다. 고쳐서 발행한 뒤 업데이트한 관제소부터 처음 값이 된다. 직접 고른 값은 안 바뀐다."),
    ("sec-links", "내 링크", "이미 쓰는 도구의 이름과 주소를 적으면 바로가기에 선다. 새 탭으로 열린다."),
    ("sec-connect", "내 도구 잇기", "이미 쓰는 도구 폴더를 주면 Claude 세션이 읽고, 관제소와 겹치는 것과 잇는 길을 결정 카드로 묻는다. "
                                "폴더는 읽기만 하고, 승인한 것만 잇는다."),
    ("sec-merge", "머지 큐", "게이트와 내보내기는 저장소 선언이 정한다 — 바꾸려면 선언을 고쳐 머지한다. 시점과 켜고 끄기는 여기서 바꾼다."),
    ("relay-card", "도메인으로 열기", "이 관제소를 도메인으로 열 수 있게 켜고 끈다. 팀 서버와 이어진 상태와 도메인 주소를 보인다"),
    ("sec-pc", "PC", "무거운 실행과 세션을 나눠 받을 PC. 저장하면 바로 쓴다(위 저장 줄과 따로)."),
    ("sec-term", "PC 에 붙기", "PC 의 터미널이나 원격 데스크톱을 관제소에서 바로 연다."),
    ("sec-app", "폰 앱", "관제소 앱을 이은 폰과 알림 상태. 폰에서 앱으로 로그인하거나 여기 QR 을 찍으면 이어지고, 여기서 끊는다."),
    ("sec-door", "등록한 기기", "직접 주소를 여는 기기를 등록하고 끊는다. 문을 켜면 등록한 기기에서만 열린다."),
    ("sec-stage", "폰", "이 기기에서 폰 단계 이동"),
    ("sec-notify", "알림 게이트", "조용시간·최소 중요도·종류별 받는 방식은 알림 화면의 폼이 정본이다."),
    ("sec-keys", "단축키", "화면 이동 글자와 사용 여부는 단축키 화면이 정본이다."),
)
_CARD = {cid: (title, lead) for cid, title, lead in CARDS}


def card_lead(cid):
    """폼 밖 카드의 머리 글(`CARDS`) — HTML 로 escape 한 글. Claude 를 끈 관제소에서는 「Claude 세션」 이 「세션」 이다."""
    lead = _CARD[cid][1]
    return ui.esc(lead if driver.uses_claude() else lead.replace("Claude 세션", "세션"))


def _jumps(*cids):
    """폼 밖 카드의 절 목록 줄 `(id, 이름)`."""
    return [(cid, _CARD[cid][0]) for cid in cids]


_GT = [None, {}]


def _group_titles():
    """`{그룹 id: 카드 제목}` — 칸마다 새로 짓지 않는다. 플러그인이 그룹을 더하면 `defaults.GROUPS` 가 새 튜플이라 그때만 다시 짓는다."""
    if _GT[0] is not defaults.GROUPS:
        _GT[:] = [defaults.GROUPS, dict(defaults.GROUPS)]
    return _GT[1]


def _nf(text):
    """찾기 속성(`data-f*`)의 글 — 화면의 낱말 맞춤과 검색 창의 표가 같은 `findlist.norm` 규칙을 쓴다(한 규칙)."""
    return ui.esc(findlist.norm(text))


def _mark_card(html, cid, tag=""):
    """밖에서 그린 폼 밖 카드(`CARDS`)에 찾기 속성을 단다 — 카드 자체가 한 항목이다(`data-item`, 이슈 #20485 6-1). 머리에 맞은 수 자리
    (`HEAD_N`)가 아직 없으면 머리 끝에 `tag` 와 함께 더한다. 카드가 안 그려졌으면(빈 글) 그대로 돌려준다."""
    key = f'id="{cid}"'
    if key not in html:
        return html
    title, lead = _CARD[cid]
    i = html.index(key) + len(key)
    html = (html[:i] + f' data-card="{_nf(title)}" data-item data-fn="{_nf(title)}" data-fh="{_nf(lead)}" data-at="{cid}"' + html[i:])
    if HEAD_N not in html:
        for head in ('class="card-head">', 'class="mset-head">'):
            if head in html:
                j = html.index("</div>", html.index(head))
                html = html[:j] + tag + HEAD_N + html[j:]
                break
    return html
# 기기 스크립트의 바로 남기기 표식(`web/view.js`, 이슈 #20317 리뷰) — 있으면 답이 화면 이동이 아니라 결과다: 남으면 빈 204,
# 받지 못한 값은 400, DB 오류는 503. 스크립트는 204 만 성공으로 읽는다 — 로그인 만료(도메인 길의 302 → `opaqueredirect`)와
# DB 오류(옛 200 「저장 실패」 화면)를 성공으로 읽지 않게. 표식이 없으면(전체 폼·`repo.pick_advance` 끄개) 옛 302·200 그대로다.
LIVE_MARKER = ("_live", "1")
# 「보기」 카드의 칸 ↔ 보기 값 저장소(`web/view.js` `wdView`). 셸 번들은 본문 뒤에 실리므로 문서가 다 실린 뒤에 잇는다(그새 이미
# 있으면 바로). 고르면 그 키 하나를 건다. 다른 입구·창에서 바뀌면(`on`) 칸을 맞춘다 — 기기에만 남은 값(남기기 실패)도 칸에 보인다.
# 카드가 문서에서 빠지면(조각 갈아 끼움) 듣개를 뗀다.
VIEW_CARD_JS = """(function(){
  var card=document.getElementById('sec-g-view');
  if(!card)return;
  /* 칸 줄은 팀 값을 걸고 풀 때 통째로 갈린다(`web/setrow.js`) — select 를 쥐지 않고 그때그때 찾고, 고르기는 카드가 받는다 */
  var off=null;
  function sels(){return [].slice.call(card.querySelectorAll('select[data-view-key]'));}
  function pick(g,k){return String(g[k.slice(5)]);}   /* `view.` 을 뗀 이름이 `wdView.get()` 의 칸 이름이다 */
  function sync(g){
    if(!card.isConnected){if(off)off();return;}
    sels().forEach(function(s){var v=pick(g,s.getAttribute('data-view-key'));if(s.value!==v)s.value=v;});
    tell(g);
  }
  /* 칸 아래 「걸었다 — 전 값 X」(이슈 #20485 6-1 판단 29) — 보내기가 끝나고 못 남긴 것이 없을 때만 쓴다. 다 돌아오기 전에 또 고르면 처음 값이 전 값이다.
     남긴 칸은 `wd:kept` 로 알린다 — 팀 줄이 「내 값」으로 바뀐다(`web/teamset.js`). 다른 자리(보기 설정 판)에서 고른 것도 센다(`told`) */
  var had={},wait={},told={};
  function name(s,v){var t='';[].forEach.call(s.options||[],function(o){if(o.value===v)t=o.textContent;});return t;}
  function tell(g){
    sels().forEach(function(s){
      var k=s.getAttribute('data-view-key'),kept=!g.busy&&!g.pending&&(k in wait||told[k]!==s.value),r=s.closest&&s.closest('.set-row'),p=r&&r.querySelector('.set-was');
      if(k in wait&&!g.busy&&p){
        var t=!g.pending&&wait[k]!==s.value?name(s,wait[k]):'';
        p.textContent=t?'걸었다 — 전 값 '+t:'';p.hidden=!t;delete wait[k];
      }
      had[k]=s.value;
      if(kept){told[k]=s.value;delete wait[k];if(s.dispatchEvent&&window.CustomEvent)s.dispatchEvent(new CustomEvent('wd:kept',{bubbles:true}));}
    });
  }
  sels().forEach(function(s){var k=s.getAttribute('data-view-key');had[k]=told[k]=s.value;});
  card.addEventListener('change',function(e){
    var s=e.target,w=window.wdView,k=s.getAttribute&&s.getAttribute('data-view-key');
    if(!k)return;
    if(!(k in wait))wait[k]=had[k];if(k==='view.theme'&&w&&w.pickTheme)w.pickTheme(s.value);else if(w&&w.setKey)w.setKey(k,s.value);
  });
  function hook(){
    var w=window.wdView;
    if(off||!w||!w.on)return !!off;
    off=w.on(sync);sync(w.get());return true;
  }
  if(!hook())document.addEventListener('DOMContentLoaded',hook);
})();"""

# 도움말 안의 `코드` 조각(#760 SYS-F). 줄바꿈은 안 건넌다 — 한 조각이 한 줄이다.
_HELP_CODE_RE = re.compile(r"`([^`\n]+)`")


def _unit(s):
    """숫자 칸 뒤에 붙는 단위 — 마지막 보기 라벨에서 수를 뗀 꼬리(「건」·「개」·「%」). 수로 시작하지 않으면 없다."""
    v, label = s.options[-1]
    return label[len(str(v)):].strip() if label.startswith(str(v)) else ""


def _number(s, attrs, fid, val, bad):
    """폭이 있는 int 칸(이슈 #20252) — 숫자 칸 + 옛 보기 제안(`<datalist>`) + 단위. `bad` 는 저장이 거절한 `(적은 글, 까닭)`.
    거절한 칸은 적은 글을 값에 두고 저장값은 `data-base` 로 넘긴다 — `web/settings.js` 가 그 값을 「전 값」으로 삼아 칸을 바뀐 칸으로
    센다(안 하면 다시 저장해도 `_changed` 에 안 실린다)."""
    lo, hi, step = defaults.spec_bounds(s)
    lid = f"{fid}-list"
    sug = "".join(f'<option value="{ui.esc(str(v))}" label="{ui.esc(label)}"></option>' for v, label in s.options)
    unit = _unit(s)
    if bad:
        typed, why = bad
        eid = f"{fid}-err"
        attrs = attrs.replace(' name=', f' aria-invalid="true" aria-errormessage="{eid}" name=', 1)
        value = f' value="{ui.esc(typed)}" data-base="{ui.esc(str(val))}"'
        err = f'<p class="set-err" id="{eid}" role="alert">{ui.icon("report_problem")}<span>{ui.esc(why)}</span></p>'
    else:
        value, err = f' value="{ui.esc(str(val))}"', ""
    return (f'<span class="set-num"><input type="number" {attrs}{value} inputmode="numeric" min="{lo}" max="{hi}" step="{step}"'
            f' list="{lid}" autocomplete="off">'
            + (f'<span class="set-unit" aria-hidden="true">{ui.esc(unit)}</span>' if unit else "")
            + f'</span><datalist id="{lid}">{sug}</datalist>'
            f'<p class="set-span meta">{lo}~{hi}{ui.esc(unit)}</p>{err}')


def _drives(s):
    """켠 구동기의 목록을 보이는 칸인가 — 세션을 띄우는 칸과 답 초안의 칸."""
    return s.pick in defaults.SESSION_PICKS or s.key in defaults.DRAFT_KEYS


def _pick_attrs(s, api=False):
    """모델·effort 칸의 짝 표지 — 둘 다 모델 칸의 키를 적는다. `api` 는 API 만 켠 관제소인가다. 그때는 답 초안도 새 세션처럼 API 의 기본 모델로
    바꿔 도니 `web/modelpick.js` 가 그렇게 말하게 한다."""
    if s.pick not in defaults.PICKS:
        return ""
    use, what = s.pick.split(".")
    if api and s.key in defaults.DRAFT_KEYS:
        use = "session"
    key = s.key if what == "model" else defaults.effort_model(s.key)
    return f' data-mp-{what}="{ui.esc(key)}" data-mp-use="{use}"'


def _field(s, val, bad=None, live=False, *, note=None, extra="", hidden=False, count=None, tm=None, fc=None, off=False, options=None, whose=None, api=False):
    """스펙 하나 → 한 줄(이름·값·설명 세 칸, 이슈 #2310 판단 14). 입력 이름은 `defaults.form_name`.

    네 종류가 같은 뼈대다. 720px 이상은 나란히, 그 아래는 쌓는다(`web/settings.css`). 이름은 모든 종류에서
    `label for`/`id` 로 잇는다 — 안 이으면 이름을 눌러도 칸으로 안 가고 스크린리더가 이름을 잃는다(그물:
    `tests/test_settings_page.py::test_field_labels_are_wired_to_their_controls`). 설명은 `aria-describedby` 로
    **따로** 잇는다 — 라벨 안에 두면 접근명에 통째로 빨려 들어간다(이슈 #395 I1 실측).

    `.set-was` 는 「저장 전 — 전 값 …」 자리다(`web/settings.js` 가 채운다). `bad` 는 저장이 거절한 `(적은 글, 까닭)` 이다(숫자 칸만).
    `live` 는 고르면 바로 거는 칸(「보기」 카드)이다 — 컨트롤에 `data-view-key`·`data-fresh-ignore` 를 달고, 저장 줄이 세는 `data-set` 을 두지 않는다. 그 칸의
    `.set-was[data-live]` 는 「걸었다 — 전 값 …」 자리다(`VIEW_CARD_JS`·`web/deskset.js`).
    `note` 는 스펙 도움말 대신 쓰는 글(「화면 마킹」 카드가 담당자 이름을 넣는다), `extra` 는 값 칸 밑에 붙는 조각(이미 이스케이프한 것), `hidden` 은 감춘 줄이다.

    찾기(이슈 #20485 6-1): 줄에 낱말 맞춤 칸 다섯(`data-fn` 이름·`data-fk` 키·`data-fc` 카드·`data-fo` 보기·`data-fh` 도움말, 모두 `findlist.norm`)과
    `data-at`(스펙 키 — 착지 열쇠)을 단다. 공장값과 다르면 `data-fd` 와 설명 밑 「공장값 X」 줄을 둔다(비밀값은 안 둔다, 판단 13·52).
    `count` 는 「검색 창에 싣기」 칸의 이름 옆 수(`set-cnt`)다.
    `off` 는 Claude 를 안 쓰는 관제소의 Claude 전용 칸(이슈 #20632) — 줄은 감춰 그려 폼에 남기고(저장해도 값이 그대로다), 찾기 속성
    (`data-fn`…·`data-at`·`data-fd`)은 안 달아 화면 안 찾기와 항목 수에서 빠진다.

    `options` 는 그 칸의 보기(`defaults.options_of`)다 — 화면은 칸마다 구동기에 묻지 않게 한 번 읽은 것을 넘긴다(`_state`). 지금 값이 거기
    없으면 끝에 더한다. 모델·effort 칸(`Spec.pick`)의 고르기에는 짝을 맞추는 스크립트가 읽는 `data-mp-*` 를 단다. `whose`(`driver.group_owners`)가
    있으면 모델 칸이 구동기마다 묶인다 — `options` 처럼 한 번 읽은 것을 넘긴다.

    팀에 이어진 콘솔은 `tm`(`teamset_view.Row`)을 받는다(이슈 #20575). 팀이 잠근 칸은 컨트롤 대신 온 글(`.lockv`)이 서고, 이름은 `label for` 가 아니라
    `span` 이며 저장 줄이 세는 `data-set` 도 없다. 값 칸 차례는 컨트롤 → 저장이 거절한 글 → 팀 줄 → 곁글이다. 팀 관리자는 이름 옆에 ⋯ 메뉴가 선다.
    `tm` 이 None 이면 글자가 종전과 같다.

    `fc`(`factory_view.Cell`, 이슈 #20509)를 주면 공장값 줄에 단추(「공장값 따르기」 등)가 붙고, ⋯ 메뉴에 공장값 구획이 선다. None 이면 글자가
    종전과 같다."""
    name = defaults.form_name(s.key)
    fid = f"set-{name}"
    hid = f"{fid}-help"
    # 도움말의 `x` 는 코드 조각이다(#760 SYS-F) — 백틱째 보이던 자리. **이스케이프
    # 뒤에** 바꾼다: 앞에서 바꾸면 우리가 넣은 <code> 까지 글자로 이스케이프되고,
    # 도움말 원문의 꺾쇠가 태그로 살아난다.
    help_text = defaults.help_of(s, claude=not api)
    text = help_text if note is None else note
    help_html = _HELP_CODE_RE.sub(r"<code>\1</code>", ui.esc(text or ""))
    help_ = (f'<div class="meta" id="{hid}">{help_html}</div>'
             if text else "")
    described = ([hid] if text else []) + ([_mode_why_id(s.key)] if extra and s.key == "launch.mode" else [])
    desc = f' aria-describedby="{" ".join(described)}"' if described else ""
    attrs = f'id="{fid}"{desc} name="{name}"' + (f' data-view-key="{ui.esc(s.key)}" data-fresh-ignore' if live else "")

    if options is None:
        options = defaults.options_of(s)
    lock = teamset_view.locked(tm)
    if lock:
        # 잠긴 모델 칸엔 select 가 없다 — 짝 맞추기(`web/modelpick.js`)가 effort 칸을 잴 열쇠와 값을 칸에 싣는다
        pair = f'{_pick_attrs(s, api)} data-mp-value="{ui.esc(str(val))}"' if s.pick.endswith(".model") else ""
        ctl = f'<div class="lockv"{pair}>{teamset_view.value_text(s, tm)}{ui.esc(_off_note(s, val, options))}</div>'
    elif s.kind == "secret":
        # 비밀값은 값을 되돌려 싣지 않는다 — 끝 4자만 보이고, 빈 제출은 「그대로」다(`handle_save`).
        cur_txt = f"저장됨 …{ui.esc(val[-4:])}" if val else "아직 없다"
        ctl = (f'<input type="password" {attrs} value="" placeholder="새 주소(비우면 그대로)" autocomplete="off">'
               f'<div class="meta">현재: {cur_txt}</div>')
    elif s.kind == "bool":
        # 상자를 감싼 빈 라벨은 누르는 자리(폰 44px)다 — 이름은 첫 칸의 `label for` 가 준다.
        ctl = (f'<label class="set-cb"><input type="checkbox" {attrs} value="1"' + (" checked" if val else "") + '></label>')
    elif defaults.spec_bounds(s):
        ctl = _number(s, attrs, fid, val, bad)
    elif s.kind in ("select", "int"):
        cur = str(val)
        shown = defaults.with_value(s, options, val) if s.pick else options
        off_note = _off_note(s, val, options)
        shown = [(str(v), label + (off_note if str(v) == cur else "")) for v, label in shown]
        owns = whose or {}
        if owns and s.key in defaults.DRAFT_KEYS:          # 짧은 부름의 haiku 는 발사 목록에 없어도 Claude 의 것이다
            owns = {**dict.fromkeys(claude_run.SHORT_MODELS, driver.CLAUDE), **owns}
        opts = ui.option_tags(driver.option_groups(shown, owns) if _drives(s) and s.pick.endswith(".model") else [("", shown)], cur)
        ctl = f'<select {attrs}{_pick_attrs(s, api)}>{opts}</select>'
    else:
        ctl = f'<input type="text" {attrs} value="{ui.esc(val)}" autocomplete="off">'
    refused = tm.refused if tm is not None else None
    row = "field set-row" + (" set-bad" if (bad and s.kind == "int") or refused is not None else "")
    mark = "" if live or lock else f' data-set="{name}"'
    was = '<p class="set-was" data-live hidden></p>' if live else '<p class="set-was" hidden></p>'
    cnt = "" if count is None else f' <span class="set-cnt">{count:,}건</span>'
    fac = _factory_line(s, val)
    card = _group_titles().get(s.group, "")
    find = (f' data-fn="{_nf(s.label)}" data-fk="{_nf(s.key)}" data-fc="{_nf(card)}"'
            f' data-fo="{_nf(" ".join(lb for _v, lb in options))}" data-fh="{_nf(help_text)}" data-at="{ui.esc(s.key)}"'
            + (" data-fd" if fac else ""))
    lab = (f'<span class="flabel">{ui.esc(s.label)}{cnt}</span>' if lock
           else f'<label class="flabel" for="{fid}">{ui.esc(s.label)}{cnt}</label>')
    menu = teamset_view.menu(s, tm, fc.menu if fc else "")
    if menu:
        lab = f'<div class="set-lb" data-tlp>{lab}{menu}</div>'
    fline = (factory_view.line(fc.ctx, s, fac, followed=fc.followed) if fc
             else f'<p class="meta set-fac">공장값 {ui.esc(fac)}</p>' if fac else "")
    team = teamset_view.refused_line(s, tm) + teamset_view.line(s, tm)
    if off:
        hidden, find = True, ""
    anchor = f' id="{fid}"' if lock else ""           # 잠긴 칸엔 컨트롤이 없다 — `#set-<칸>` 착지가 이름과 거절 줄까지 보이게 줄이 받는다
    return (f'<div class="{row}"{anchor}{mark}{" hidden" if hidden else ""}{find}{teamset_view.attrs(s, tm, hidden)}>{lab}'
            f'<div class="set-v">{ctl}{team}{extra}</div><div class="set-h">{was}{help_}'
            f'{fline}</div></div>')


def _off_note(s, val, options):
    """모델·effort 칸의 지금 값이 켠 구동기의 목록(`options`)에도 Claude 의 목록(`s.options`)에도 없으면 「 (지금 못 쓰는 …)」 —
    발사는 그 값을 안 싣는다. 보기는 끄지 않는다(끄면 폼이 그 값을 안 싣는다)."""
    if not _drives(s) or str(val) in {str(v) for v, _label in (*options, *s.options)}:
        return ""
    return f" (지금 못 쓰는 {'모델' if s.pick.endswith('.model') else 'effort'})"


def _factory_line(s, val):
    """칸의 값이 공장값과 다르면 「공장값 X」의 X, 같거나 비밀값이면 빈 글(이슈 #20485 6-1, 판단 13·52)."""
    if s.kind == "secret":
        return ""
    fac = _factory(s)
    same = bool(val) == bool(fac) if s.kind == "bool" else str(val) == str(fac)
    return "" if same else _factory_text(s)


def _factory(s):
    return s.default if s.kind == "text" else defaults.coerce_spec(s, s.default)


def _factory_text(s):
    """공장값을 사람이 읽는 꼴로 — bool 은 「켬」·「끔」, 고르기·옛 보기가 있는 수는 그 보기 라벨, 폭이 있는 수는 수+단위, 글은 그 글 또는
    「빈 값」."""
    fac = _factory(s)
    if s.kind == "bool":
        return "켬" if fac else "끔"
    if s.kind == "text":
        return str(fac) or "빈 값"
    if s.kind == "int" and defaults.spec_bounds(s):
        return f"{fac}{_unit(s)}"
    return dict((str(v), lb) for v, lb in s.options).get(str(fac), str(fac))


MARK_GROUP = "mark"                              # 「화면 마킹」 카드(이슈 #20442) — 팀에 든 콘솔에만 선다


def _pick_note(cur, kind, lv):
    """단계마다의 동시 수 칸 밑 한 줄(이슈 #20610) — 그 단계에서 실제로 도는 수, 고른 수와 다르면 그 까닭."""
    n = cur.caps(lv)[0 if kind == "queue" else 1]
    base = cur.queue_base if kind == "queue" else cur.spawn_base
    picked = (cur.queue_picks if kind == "queue" else cur.spawn_picks).get(lv)
    why = ""
    if base <= 0:
        why = " — 동시 상한이 0(끔)이다"
    elif n >= pace.UNLIMITED:
        why = " — 아래 「높음일 때 수 제한」에서 풀었다"
    elif picked is not None and picked != n:
        why = f" — 고른 {picked}개가 보통({base}개)보다 {'커서' if lv == 'low' else '작아서'} 보통 값으로 돈다"
    elif picked is None:
        why = " — 안 정해서 동시 상한의 " + ("절반(올림)이다" if lv == "low" else "두 배(6까지)다" if n > base else "값 그대로다")
    return f'<div class="meta">{pace.NAMES[lv]}이면 {pace.count(n, "개")}{why}</div>'


def _pace_note(key, cur):
    """처리량 단계가 지금 건 수(판단 26) — 두 상한과 단계 칸, 단계마다의 수 칸 값 밑 한 줄. 다른 칸·못 읽었으면 빈 글."""
    if cur is None:
        return ""
    if key in ("launch.queue_cap", "launch.spawn_cap"):
        n = cur.queue if key == "launch.queue_cap" else cur.spawn
        return f'<div class="meta">처리량 단계로 지금 {pace.count(n, "개")}</div>'
    for kind, by in pace.PICK_KEYS.items():
        for lv, k in by.items():
            if k == key:
                return _pick_note(cur, kind, lv)
    if key == "launch.high_open" and cur.open_held:
        return '<div class="meta">무제한을 골랐지만 지금은 이 PC 의 메모리가 모자라 높음이어도 정한 수로 돈다</div>'
    if key == "launch.pace":
        who = "자동" if cur.setting == "auto" else "손"
        return (f'<div class="meta">지금 {pace.NAMES[cur.level]}({who}) · '
                f'<a href="{ui.base()}/usage#pace">사용량 화면에서 보기</a></div>')
    return ""


ASK_GROUP = "ask"                                # 「팀원 요청」 카드(이슈 #20494 판 3) — 합류 안 한 콘솔엔 한 줄이 붙는다
API_CTX_NOTE = ". API 세션은 100만 토큰이 아니라 그 세션이 쓰는 모델의 맥락 크기의 %로 센다"      # API 를 쓰는 관제소에서만 붙는다(이슈 #20643)
DRIVER_GROUP = "driver"                          # 「구동기」 카드(이슈 #20632) — `driver.visible` 일 때만 선다
DRIVER_LEAD = ("Claude 를 끄면 Claude 에만 있는 설정 칸과 메뉴 「Claude 계정」을 감춘다. 메뉴는 콘솔을 다시 띄워야 감춰지고 "
               "돌아온다")
ASK_NOT_JOINED = "팀 서버에 합류하면 쓴다"


def _mode_why_id(key):
    """「방향」 칸 밑 두 줄의 id — 칸의 `aria-describedby` 가 가리킨다."""
    return f"set-{defaults.form_name(key)}-why"


VOICE_NO_ENGINE = "이 관제소에는 받아쓰기 엔진이 없어 음성 메시지를 받지 않는다. 회의록 플러그인과 받아쓰기 도구가 있어야 한다"


def _mode_note(key, cur):
    """「방향」 칸 밑의 두 줄 설명(이슈 #20611) — 다른 칸이면 빈 글."""
    if key != "launch.mode":
        return ""
    return ui.mode_why(defaults.SESSION_MODE_HELP, cur, defaults.form_name(key), _mode_why_id(key))


def _voice_note(key):
    """「음성」 칸 밑 한 줄(이슈 #20346 설계 3.1) — 받아쓰기 엔진이 없는 관제소면 그렇게 말한다. 다른 칸·엔진이 있으면 빈 글."""
    import voicefile                                        # 함수 안 — `_pc_card` 와 같다
    if key != voicefile.KEEP_KEY:
        return ""
    import chatstt
    return "" if chatstt.ready() else f'<div class="meta">{VOICE_NO_ENGINE}</div>'


def _mark_state(conn):
    """「화면 마킹」 카드가 읽는 이 콘솔의 자리 → None(팀에 안 들었다 — 카드가 없다) 또는 {"me": 내가 담당자인가, "keeper": 담당자 로그인
    (내가 아니고 정해졌을 때만, 아니면 빈 글), "auto": `teammarks.auto_state`}. 함수 안 import — 이 모듈이 팀 모듈 사슬에 얹히지 않게."""
    import screensend
    import teamrange
    import teammarks
    if not teamrange.joined(conn):
        return None
    return {"me": teammarks._is_keeper(conn), "keeper": screensend.keeper(conn), "auto": teammarks.auto_state(conn)}


def _rejected(bad, k):
    """저장이 거절한 칸 `k` 의 `(적은 글, 까닭)` — 거절이 없으면 None(`render_page` 의 카드들과 같은 셈)."""
    typed = (bad or {}).get(defaults.form_name(k))
    why = defaults.reject(k, typed) if typed is not None else ""
    return (typed, why) if why else None


def _refusal(bad, k, tctx=None):
    """저장이 거절한 칸 `k` 의 `(숫자 칸 오류, 거절한 적은 글)` — 둘 중 하나만 차거나 둘 다 None. 팀에 안 이어진 콘솔(`tctx` None)은 폭이 있는
    숫자 칸만 말한다. 이어진 콘솔은 팀이 잠근 칸이거나 폭·꼴 까닭이 없는 칸이면 적은 글을 돌려 「저장하지 않았다 — 「값」」 로 말한다(이슈 #20575)."""
    typed = (bad or {}).get(defaults.form_name(k))
    if typed is None:
        return None, None
    if tctx is None:
        return _rejected(bad, k) if defaults.spec_bounds(defaults.spec(k)) else None, None
    if tctx["res"][k].src == "lock":
        return None, typed
    why = defaults.reject(k, typed)
    return ((typed, why), None) if why else (None, typed)


def _mark_fields(vals, mark, fld):
    """카드의 칸들 — 담당자가 나이면 「팀 포털 마크 가져오기」만, 아니면 「찍은 마크가 가는 곳」과 「저절로 보내기까지」다(판단 33).
    안 보이는 칸은 폼에 안 실려 저장이 그 값을 안 바꾼다(`handle_save` 는 안 온 칸을 건너뛴다). 「내 인박스에 담는다」면 뒤 칸은 감춘다 —
    고르면 `web/settings.js` 가 같이 감추고 보인다. `fld(칸 키, **곁글)` 는 그 칸의 줄을 그리는 함수다(`_fielder`)."""
    if mark["me"]:
        state, extra = mark["auto"], ""
        if vals["mark.portal"] != "0":
            if state["why"]:
                import teammarks
                at = state["fail_at"][5:16].replace("T", " ")
                extra = (f'<p class="set-err" role="alert">{ui.icon("report_problem")}<span>{ui.esc(at)} 에 못 가져왔다. '
                         f'{ui.esc(teammarks.REASONS.get(state["why"], teammarks.REASONS["http"]))}. '
                         '마크는 팀 포털에 남아 있고, 고치면 밀린 것까지 온다</span></p>')
            elif state["ok_at"]:
                extra = f'<div class="meta">마지막으로 가져온 때 {ui.esc(state["ok_at"][5:16].replace("T", " "))}</div>'
        return fld("mark.portal", extra=extra)
    note = (f'담당자는 {mark["keeper"]} 이다. 보내면 그림을 팀원 모두가 본다. 바꾸면 다음 마크부터다' if mark["keeper"]
            else "지금은 담당자가 없다. 정해질 때까지 내 인박스에 담긴다")
    return fld("mark.to", note=note) + fld("mark.quiet", hidden=vals["mark.to"] != "keeper")


def _desk_card(fld):
    """「데스크톱 창」 카드(이슈 #20433) — 저장 폼 밖, 저장 단추 없음. 고르면 `web/deskset.js` 가 바로 남기고 이 창을 그 꼴로 바꾼다.
    「지금 이 창」 줄도 그 스크립트가 쓴다 — 창의 꼴(앱 창·탭·폭·터치)은 서버가 모른다. 스크립트가 없으면 그 줄은 숨은 채다."""
    title = dict(defaults.GROUPS)[DESK_GROUP]
    return (f'<div class="card set-sec" id="sec-desk" data-card="{_nf(title)}"><div class="card-head">'
            f'<span class="card-title">{ui.esc(title)}</span>{LIVE_TAG}{HEAD_N}</div>'
            '<p class="meta set-lead">고르면 바로 걸린다 — 저장 단추가 없다. 어느 PC 에서 이 관제소를 열든 같은 값이다</p>'
            + "".join(fld(k) for k in defaults.keys(DESK_GROUP))
            + '<div class="field set-row" id="desk-now" hidden><span class="flabel">지금 이 창</span>'
            '<div class="set-v"><b></b></div><div class="set-h"><div class="meta" role="status"></div></div></div>'
            f'</div><script>{ui.DESKSET_JS}</script>')


def _view_card(fld):
    """「보기」 카드(이슈 #20317 판단 14·27·37) — 저장 폼 밖, 저장 단추 없음. 고르면 `VIEW_CARD_JS` 가 그 키를 바로 건다.
    칸의 `data-fresh-ignore` — 고른 칸이 서버가 그린 값과 달라져도 화면을 「쓰는 중」으로 굳히지 않는다(`stage_card` 와 같다)."""
    fields = "".join(fld(k) for k in defaults.keys(LIVE_GROUP))
    if not fields:
        return ""
    title = dict(defaults.GROUPS).get(LIVE_GROUP, "")
    return (f'<div class="card set-sec" id="sec-g-{LIVE_GROUP}" data-card="{_nf(title)}"><div class="card-head">'
            f'<span class="card-title">{ui.icon("tune")} {ui.esc(title)}</span>{LIVE_TAG}{HEAD_N}</div>'
            '<p class="meta set-lead">고르면 바로 걸린다 — 저장 단추가 없다</p>'
            f'{fields}</div><script>{VIEW_CARD_JS}</script>')


def _toc(cards):
    """절 목록(이슈 #2310 판단 14 → #20485 6-1 판단 11·44·52) — `cards` 는 화면에 선 카드의 `(id, 이름)`, 화면 차례 그대로다. `(id, 이름, 수)` 면
    줄 끝에 그 수(`.set-tb`)가 선다 — 필터가 쓰는 `.set-tn` 과 따로이고 0이면 숨는다(이슈 #20509 의 올릴 수). 이름은 카드
    이름 그대로다(「세션 발사 기본값」). 1180px 이상은 왼쪽 붙박이 목록, 그 밑은 필터 메뉴 「절로 가기」의 판이 이 목록을 복제해 쓴다
    (`web/settingsfind.js`). `.set-tn` 은 필터가 걸린 동안 그 절의 맞은 칸 수 자리다.
    `<nav>` 요소가 아닌 까닭은 셸이 맨 `nav` 를 화면 바닥에 붙는 하단 탭으로 칠해서다(`web/shell.css` `nav{position:fixed}`)."""
    return ('<div class="set-toc" role="navigation" aria-label="절" data-set-toc>'
            + "".join(f'<a href="#{cid}" data-toc="{cid}"><span>{ui.esc(name)}</span><span class="set-tn" hidden></span>'
                      + "".join(f'<span class="set-tb num"{"" if n else " hidden"}>{n}</span>' for n in more) + '</a>'
                      for cid, name, *more in cards) + '</div>')


def _save_bar(done=None):
    """저장 줄 — 폼 끝의 제출 단추 자리다. 바뀐 것이 있으면 `web/settings.js` 가 `.on` 을 달아 바닥에 붙인다(CSS).
    셈 글과 되돌리기는 스크립트가 켠다 — 없으면 저장 단추만 선다. `done` 은 팀이 잠근 칸을 거절하고도 쓴 다른 칸 수다(이슈 #20575 판단 34) —
    바뀐 칸이 없는 동안 저장 줄 글이 「저장했다 n건」이 되게 `.set-bar` 의 `data-done` 에 싣는다(`web/settings.js` 가 읽는다)."""
    mark = "" if done is None else f' data-done="{int(done)}"'
    return (f'<div class="set-bar" tabindex="-1"{mark}><div class="set-msg" hidden>'
            '<div class="set-chg"><span class="set-n" role="status"></span><ul class="set-list" hidden></ul>'
            '<button type="button" class="set-more" aria-expanded="false" hidden></button></div>'
            '<p class="set-note" hidden>저장하면 이 값만 바뀐다. 다른 절은 지금 값 그대로.</p></div>'
            '<div class="set-acts"><button type="button" class="btn ghost set-undo" hidden>바꾼 것 되돌리기</button>'
            f'<button type="submit" class="btn">{ui.icon("save")} 저장</button></div></div>')


def _my_menu_card():
    """「내 메뉴」 입구 카드(이슈 #1647 판단 9 ①, 설계 6.8) — 꼴은 끝의 「단축키」 카드에 머리 아이콘 하나를 더한 것이다.
    설명은 서는 고른 칸(`ui.fold_layout()[0]`)의 이름이고 0칸이면 기본 모양 안내다."""
    standing = ui.fold_layout()[0]
    if standing:
        desc = f'고른 화면 {len(standing)}칸 — {" · ".join(ui.esc(lb) for _p, lb, _i in standing)}'
    else:
        desc = "고른 화면이 없다 — 메뉴는 기본 모양이다"
    return ('<div class="card" id="sec-menu"><div class="card-head">'
            f'<span class="card-title">{ui.icon("edit")} 내 메뉴</span></div>'
            f'<p class="meta">{desc}</p>'
            f'<p class="meta"><a href="{ui.base()}/settings/menu">내 메뉴 고치기</a></p></div>')


# 이 기기에서 폰 단계 이동(이슈 #20200 판 2) — 서버 설정이 아니라 쿠키 `wd_stage` 다(기본 켬 — `0` 만 끔, 쿠키가 없으면
# Navigation API 가 있고 애플이 아닌 브라우저만 켬. `web/stageboot.js` 와 같은 판정). 처음 그림은 켜짐이고 스크립트가
# 쿠키로 고친다(사외 길 서버는 쿠키를 못 본다). 쿠키가 막혔으면 되돌린다. 켜면 이 화면을 껍데기 주소(`stage=1`)로 갈아타고, 껍데기 칸
# 안이면 껍데기(`wdStageShell.power`)에 맡긴다 — 끄면 껍데기가 지금 칸 주소로 떠난다.
STAGE_COOKIE = "wd_stage"
STAGE_COOKIE_TAIL = "path=/; max-age=315360000; SameSite=Strict; Secure"
_STAGE_JS = """(function(){
  var b=document.getElementById('set-stage'), S=null;
  try{ if(window.top!==window)S=window.top.wdStageShell; }catch(e){}
  var m=/(?:^|; *)%s=([^;]*)/.exec(document.cookie||''), c=m?m[1]:'';
  b.checked=c!=='0'&&(c==='1'||(!!window.navigation&&!/^Apple/.test((window.navigator||{}).vendor||'')));
  b.addEventListener('change', function(){
    var on=b.checked, v=on?'1':'0';
    document.cookie='%s='+v+'; %s';
    if(!new RegExp('(^|; )%s='+v+'(;|$)').test(document.cookie)){ b.checked=!on; return; }   /* 쿠키를 막은 브라우저 */
    if(S&&S.power){ S.power(on); return; }
    if(on){ var q=location.search; location.replace(location.pathname+(q.length>1?q+'&':'?')+'stage=1'+location.hash); }
  });
})();""" % (STAGE_COOKIE, STAGE_COOKIE, STAGE_COOKIE_TAIL, STAGE_COOKIE)
# 보임은 폰 판정뿐이다 — 설정 화면은 `stage.css` 를 싣지 않는다(끈 화면의 공유 자산 바이트가 그대로여야 한다).
_STAGE_CSS = ('#sec-stage{display:none}'
              '@media (max-width:1179px) and (pointer:coarse){#sec-stage{display:block}}'
              # 절 목록의 「폰」 줄은 폰에서만 선다 — 폰이 아닌 쪽만 감춘다(목록 줄의 `display` 는 `web/settings.css` 몫이라 건드리지 않는다)
              '@media not all and (max-width:1179px) and (pointer:coarse){a[href="#sec-stage"][data-toc]{display:none}}')


def stage_card():
    """「폰」 묶음 — 늘 그리고 CSS 폰 판정으로만 보인다(서버는 폰을 모른다 — 폭 768 태블릿은 `Sec-CH-UA-Mobile: ?0`). 저장 폼 밖이고
    `data-fresh-ignore` 다(없으면 누른 것만으로 설정 칸이 「쓰는 중」이 된다)."""
    return (f'<style>{_STAGE_CSS}</style>'
            '<div class="card" id="sec-stage"><div class="card-head"><span class="card-title">폰</span></div>'
            '<div class="field"><label class="cbline"><input type="checkbox" id="set-stage" checked data-fresh-ignore autocomplete="off">'
            f' {card_lead("sec-stage")}</label></div></div><script>{_STAGE_JS}</script>')


# 이 기기에서 사내 망 링크를 바로 열기(이슈 #20149) — 중계가 쿠키를 떼므로 켬끔은 도메인 origin 의 `localStorage` 에 둔다("1" 이면 켬,
# 없으면 끔). 설정과 안내 화면(`console._offsite_original`)이 같은 칸을 쓰고, 읽어서 튀는 것은 `console.OFFSITE_JUMP_JS` 다.
DIRECT_OPEN_KEY = "wd:direct-open"
_DIRECT_OPEN_JS = """(function(){
  var b=document.getElementById('direct-open'),K='%s';
  function read(){try{b.checked=localStorage.getItem(K)==='1'}catch(e){b.checked=false}}
  b.addEventListener('change',function(){
    try{if(b.checked)localStorage.setItem(K,'1');else localStorage.removeItem(K)}catch(e){}
    read();                                                   /* 저장소를 막은 브라우저면 도로 풀린다 */
  });
  read();window.addEventListener('pageshow',read);window.addEventListener('storage',read);
})();""" % DIRECT_OPEN_KEY


def direct_open_box(label):
    """바로 열기 켬끔 한 줄 — 누르는 즉시 적용되고 저장 폼에 실리지 않는다."""
    return ('<div class="field"><label class="cbline" style="min-height:44px;cursor:pointer">'
            '<input type="checkbox" id="direct-open" data-fresh-ignore autocomplete="off"'
            ' style="flex:none;width:20px;height:20px;margin:0;accent-color:var(--accent)">'
            f'{ui.esc(label)}</label></div><script>{_DIRECT_OPEN_JS}</script>')


# 「도메인으로 열기」 칸(이슈 #2294 판 F 작업 8) — 상태마다 한 줄. 이 글이 화면의 정본이고 `tests/test_relay_switch.py` 가 아홉 줄을 골든으로 잰다.
RELAY_RISK = "팀 서버를 운영하는 사람은 도메인으로 오간 화면 내용을 볼 수 있다."
RELAY_STATE_WORDS = {
    "off": "꺼져 있다 — 이 관제소를 도메인으로 열 수 없다.",
    "connecting": "서버에 잇는 중이다.",
    "up": "켜져 있다 — 이 관제소를 도메인으로 열 수 있다.",
    "down": "끊겼다 — 곧 다시 잇는다.",
    "taken": "다른 콘솔이 이 아이디의 도메인 주소를 쓰고 있다.",
    "waiting_grant": "포털 허용을 기다린다 — 포털 「내 연결 토큰」에서 이 토큰에 도메인으로 열기를 허용해야 열린다.",
    "token_refused": "서버가 이 연결 토큰을 받지 않는다 — 포털에서 새 토큰을 받아 토큰 파일을 바꿔라.",
    "upgrade": "이 콘솔의 버전이 서버가 받는 폭 밖이다 — 콘솔을 올리고 다시 띄워라.",
    "unsupported": "서버가 도메인으로 열기를 모른다(옛 버전) — 서버를 올려야 한다.",
}


def relay_state():
    """「도메인으로 열기」 칸이 그릴 사실 넷 — `(상태 사전, 켜짐, 주인 아이디, 서버 주소)`. 콘솔 설정은 읽기 전용으로 읽고, 상태는 중계 스레드의
    메모리다(스레드가 없으면 꺼짐)."""
    import relay_client
    import teamapi
    on, owner = relay_client._read_switch()
    cl = relay_client.CLIENT
    st = cl.status() if cl is not None else {"state": "off", "since": 0, "outside_url": "", "reason": "",
                                              "next_try": None, "holder": ""}
    return st, on, owner, teamapi.url()


def move_steps(domain, *, plugin="", own=""):
    """주소를 도메인 하나로 옮기는 차례(이슈 #20149 설계 3절) — `domain` 은 끝 `/` 없는 도메인 주소,
    `plugin` 은 조각 자리 `settings.domain` 이 낸 걸음(알림 구독 옮기기), `own` 은 직접 주소다. 직접 주소는 `<code>` 에 둔다 — 도메인으로
    연 화면에서도 응답 바꾸기가 그 글을 안 바꾼다."""
    dom_href = domain + "/"
    return ('<p class="rl-head">이 기기에서 도메인 하나만 쓰기</p><ol class="rl-steps">'
            f'<li><a href="{ui.esc(dom_href)}" target="_blank" rel="noopener">도메인으로 열어 앱을 깐다</a>'
            '<p class="meta">최근 목록과 글자 크기는 새로 시작한다.</p></li>'
            f'{plugin}</ol>'
            f'<p class="meta">직접 주소 <code>{ui.esc(own)}</code> 는 팀 서버가 꺼졌을 때 쓰는 예비 길이다. 사내 망이나 VPN 에서 열린다. '
            f'직접 주소로 깐 앱(「{ui.DIRECT_NAME}」)은 그때 쓰게 남겨 둔다.</p>')


def relay_card(token, st, *, enabled, owner, team_url, now=None, direct=False, steps=""):
    """「도메인으로 열기」 카드 — 상태 글, 서버 주소, 위험 한 줄, 옮기는 차례(`steps`, `move_steps`), 켜기(꺼짐일 때) 또는 끄기 단추.
    `direct` 면 끝에 이 기기의 바로 열기 켬끔을 둔다. 순수 함수(시계는 `now`)."""
    state = st.get("state") or "off"
    word = RELAY_STATE_WORDS.get(state, state)
    lines = [f'<p class="meta" data-relay-state="{ui.esc(state)}">{ui.esc(word)}</p>']
    reason = st.get("reason") or ""
    if reason and state not in ("off", "up"):
        lines.append(f'<p class="meta">까닭: {ui.esc(reason)}</p>')
    holder = st.get("holder") or ""
    if state == "taken" and holder:
        lines.append(f'<p class="meta">쥔 콘솔: {ui.esc(holder)}</p>')
    nt = st.get("next_try")
    if nt and state in ("down", "taken", "waiting_grant", "unsupported"):
        left = max(0, int(nt - (time.time() if now is None else now)))
        lines.append(f'<p class="meta">다음 시도: 약 {left}초 뒤</p>')
    if team_url:
        lines.append(f'<p class="meta">서버: {ui.esc(team_url)}</p>')
    else:
        lines.append('<p class="meta">팀 서버 주소가 없다 — 사이트 설정의 <code>[team] url</code> 을 적어야 쓸 수 있다.</p>')
    if state == "up" and st.get("outside_url"):
        lines.append(f'<p class="meta">도메인 주소: {ui.esc(st["outside_url"])}/</p>')
    if state == "waiting_grant" and team_url:
        portal = team_url.rstrip("/") + "/token"
        lines.append(f'<p class="meta"><a href="{ui.addr(ui.esc(portal))}">포털 「내 연결 토큰」 열기</a></p>')
    if enabled:
        if owner:
            lines.append(f'<p class="meta">주인: {ui.esc(owner)}</p>')
        lines.append(steps)
        lines.append(f'<p class="meta">끄면 데스크톱에서 누른 링크는 직접 주소 앱으로 열린다. 직접 주소가 닿는 기기에서 그래도 도메인 앱으로 가면 '
                     f'그 기기의 링크 처리기가 옛 판이다 — <code>{ui.esc(config.CLI_BIN)}/install-console-app</code> 을 다시 돌린다.</p>')
        lines.append(f'<form method="post" action="{ui.base()}/relay/off">{ui.hidden("token", token)}'
                     '<div class="btns end"><button type="submit" class="btn sm">도메인으로 열기 끄기</button></div></form>')
    elif team_url:
        lines.append(f'<p class="meta">{ui.esc(RELAY_RISK)}</p>')
        lines.append(f'<form method="post" action="{ui.base()}/relay/on">{ui.hidden("token", token)}'
                     '<div class="btns end"><button type="submit" class="btn sm">도메인으로 열기 켜기</button></div></form>')
    return _relay_box("".join(lines), direct)


def direct_row():
    """설정의 바로 열기 켬끔과 한 줄 설명 — 도메인으로 연 설정에만 선다."""
    return (direct_open_box("이 기기에서는 사내 망 링크를 바로 열기")
            + '<p class="meta">편집기나 관제소 PC 에 띄운 서버 링크를 안내 화면 없이 원래 주소로 연다. '
              '사내 망이나 VPN 밖이라 안 열리면 여기서 끈다.</p>')


def _relay_box(body, direct):
    return ('<div class="card" id="relay-card"><div class="card-head"><span class="card-title">도메인으로 열기</span></div>'
            + body + (direct_row() if direct else "") + '</div>')


def _relay_card_live(token):
    """옮기는 차례는 도메인이 지금 열릴 때만 선다 — 안 열리는 주소로 옮기라고 하지 않는다. 「열린다」는 물러서기 판정
    (`relayreach.rung_now`, 이슈 #20219 판 3)이 `domain` 일 때다 — 중계가 이어져도 도메인 재기가 실패했으면 서지 않는다."""
    import relay_client
    import relayreach
    direct = config.request_is_relay()                        # 도메인으로 연 화면에만 뜻이 있다
    try:
        st, on, owner, team_url = relay_state()
        domain = relay_client.outside_base(owner=owner) if relayreach.rung_now(on, st.get("state", "")) == "domain" else ""
        steps = move_steps(domain, own=config.OPS_SVC_BASE.rstrip("/"),
                           plugin=plugin_registry.render_fragments("settings.domain", domain=domain, direct=not direct)) if domain else ""
        return _mark_card(relay_card(token, st, enabled=on, owner=owner, team_url=team_url, direct=direct, steps=steps), "relay-card")
    except Exception as e:  # noqa: BLE001 — 이 칸이 설정 화면 전체를 죽이지 않는다
        return _relay_box(f'<p class="meta">상태를 못 읽었다: {ui.esc(e.__class__.__name__)}</p>', direct)


def _pc_card(token, pcck="", copy_pc=""):
    """「PC」 카드(이슈 #20228 판 2) — 저장 폼 밖이다. 동작마다 제 폼으로 `/settings/pc/*` 를 바로 쏘고 `back` 으로 이 카드에 돌아온다.
    못 읽으면 이 카드만 한 줄로 바뀐다(`_relay_card_live`·`_merge_section` 과 같은 규칙 — 설정 화면 전체를 죽이지 않는다)."""
    try:
        import pc_view                                          # 함수 안 — PC 화면 모듈은 설정 화면을 열 때만 싣는다
        import pccheck
        import pcs
        board, now = pcs.current_board(), time.time()
        return _mark_card(pc_view.settings_card(token, board, now, head_tail=LIVE_TAG + HEAD_N, goes=pc_view.goes_of(board, now),
                                                checks=pccheck.KEEPER.view(), pcck=pcck, far=pc_view.far_of(board),
                                                copy_pc=copy_pc), "sec-pc")
    except Exception as e:  # noqa: BLE001
        return ('<div class="card" id="sec-pc"><div class="card-head"><span class="card-title">PC</span></div>'
                f'<p class="meta">못 읽었다: {ui.esc(e.__class__.__name__)}</p></div>')


def term_card(token, me, label, ask=""):
    """「PC 에 붙기」 카드(이슈 #20898) — 저장 폼 밖이다. `POST /settings/term/<일>` 의 답도 이것으로 다시 그린다. `ask` 는 펴서 그릴 물음이다
    (`termset_view.card`). 못 읽으면 이 카드만 한 줄로 바뀐다(「PC」 카드와 같은 규칙)."""
    try:
        import termset_view                                     # 함수 안 — 설정 화면을 열 때만 싣는다
        html = termset_view.card(token, relay=config.request_is_relay(), me=me, label=label or devdoor.LABEL_DEFAULT, now=time.time(), ask=ask,
                                 head_tail=LIVE_TAG + HEAD_N)
        words = f'id="{termset_view.CARD}" data-fo="{_nf(termset_view.words())}"'
        return _mark_card(html, termset_view.CARD).replace(f'id="{termset_view.CARD}"', words, 1)
    except Exception as e:  # noqa: BLE001
        print(f"설정 「PC 에 붙기」 카드 실패: {e.__class__.__name__}", file=sys.stderr)
        return _mark_card('<div class="card" id="sec-term"><div class="card-head"><span class="card-title">PC 에 붙기</span></div>'
                          f'<p class="meta">못 읽었다: {ui.esc(e.__class__.__name__)}</p></div>', "sec-term")


def _app_card(token):
    """「폰 앱」 카드(이슈 #20594) — 저장 폼 밖이다. 못 읽으면 이 카드만 한 줄로 바뀐다(「PC」 카드와 같은 규칙). 예외 글은 싣지 않고 이름만 적는다
    (예외 글에 폰 행의 값이 섞여 화면에 갈 길을 막는다)."""
    try:
        import app_view                                         # 함수 안 — 설정 화면을 열 때만 싣는다
        import appdirect
        import applink
        import phonefiles
        import teamapi
        import tracker
        conn = tracker.connect()
        try:
            phones = applink.phones(conn)
            on = applink.direct_on(conn)                        # 꺼진 관제소는 키 파일을 만지지 않는다
            wp = {"on": on, "key": on and applink.WP_SENDER.fault() in ("", "push"), "fallback": applink.fallback_on(conn), "copy": appdirect.is_copy(), "fail": appdirect.fail(conn)}
            only_test = defaults.get(conn, "app.files_scope") == "test"
            for p in phones:
                try:
                    p["files"] = phonefiles.summary(conn, p["id"], only_test=only_test)
                except Exception as e:  # noqa: BLE001 — 한 폰의 줄만 잃는다(끊기·폰 잇기는 남는다). 예외 글엔 파일 이름이 섞일 수 있어 종류만 적는다
                    print(f"설정 폰 파일 줄 실패: {e.__class__.__name__}", file=sys.stderr)
                    p["files"] = app_view.UNREAD
        finally:
            conn.close()
        return _mark_card(app_view.settings_card(token, phones, head_tail=LIVE_TAG + HEAD_N,
                                                 join=applink.join_info(), own=applink.own_push(), team=teamapi.url(),
                                                 direct=not config.request_is_relay(), wp=wp), "sec-app")
    except Exception as e:  # noqa: BLE001
        return ('<div class="card" id="sec-app"><div class="card-head"><span class="card-title">폰 앱</span></div>'
                f'<p class="meta">못 읽었다: {ui.esc(e.__class__.__name__)}</p></div>')


def _door_card(token, me, label):
    """「등록한 기기」 카드(이슈 #20757) — 저장 폼 밖, 문이 설 수 있는 관제소에만 선다(아니면 빈 글이라 화면이 그대로다). `me` 는 이 요청의
    쿠키가 가리키는 통과, `label` 은 이 브라우저의 기본 이름이다. 못 읽으면 이 카드만 한 줄로 바뀐다(「PC」 카드와 같은 규칙)."""
    if not devdoor.can_stand():
        return ""
    try:
        import door_view                                        # 함수 안 — 설정 화면을 열 때만 싣는다
        conn = tracker.connect()
        try:
            on, devs, why, unturned = devdoor.active(), devdoor.devices(conn), devdoor.ready(conn), devdoor.unturned(conn)
        finally:
            conn.close()
        return _mark_card(door_view.settings_card(token, on=on, devs=devs, why=why, me=me, relay=config.request_is_relay(),
                                                  base=config.OPS_SVC_BASE.rstrip("/"), label=label or devdoor.LABEL_DEFAULT, unturned=unturned,
                                                  head_tail=LIVE_TAG + HEAD_N), "sec-door")
    except Exception as e:  # noqa: BLE001
        return ('<div class="card" id="sec-door"><div class="card-head"><span class="card-title">등록한 기기</span></div>'
                f'<p class="meta">못 읽었다: {ui.esc(e.__class__.__name__)}</p></div>')


def _merge_section(token, vals, saved, raced, gated, job=None):
    """「머지 큐」 절(이슈 #20168) — 저장 폼 밖이다. 카드의 스위치·시각 저장은 배치 처리기로 바로 가고 저장 줄에 안 실린다.
    못 읽으면 이 절만 한 줄로 바뀐다(`_relay_card_live` 와 같은 규칙 — 설정 화면 전체를 죽이지 않는다)."""
    try:
        import merge_settings                                   # 함수 안 — 배치 모듈을 설정 화면을 열 때만 싣는다
        return _mark_card(merge_settings.section_html(token, auto_on=bool(vals["merge.auto"]),
                                           auto_href=f'#set-{defaults.form_name("merge.auto")}',
                                           saved=saved, raced=raced, gated=gated, job=job, head_tail=LIVE_TAG + HEAD_N), "sec-merge")
    except Exception as e:  # noqa: BLE001
        return (f'<section class="mset" id="sec-merge"><h2>머지 큐</h2>'
                f'<p class="meta">못 읽었다: {ui.esc(e.__class__.__name__)}</p></section>')


def bad_from_query(q):
    """`/settings` 쿼리(`parse_qs` 꼴) → `{칸 이름: 적은 글}` — 저장이 거절해 돌려보낸 칸(`handle_save`). 모든 칸의 이름을 받는다 — 팀이 잠근 칸도
    거절하기 때문이다. 팀에 안 이어진 콘솔은 그 가운데 폭이 있는 int 칸만 말한다(`_refusal`)."""
    names = {defaults.form_name(s.key) for s in defaults.SPECS}
    return {n: (q.get(BAD_VAL + n) or [""])[0] for n in (q.get(BAD) or []) if n in names}


def _search_lead():
    """「검색 창에 싣기」 카드 머리 글(이슈 #20485 6-1, 판단 20·39) — 이미 검색 창에 있는 갈래는 칸을 주지 않고 글로 알린다. 갈래 이름은
    검색 창 쪽 표(`search.KINDS`·`plugin_registry.SEARCH_SOURCES`)에서 짓는다 — 갈래가 늘거나 줄어도 글이 어긋나지 않는다."""
    import search                                               # 함수 안 — 검색 모듈 사슬을 설정 화면을 그릴 때만 싣는다
    kinds = search.KINDS[:-1] + ("문서", search.KINDS[-1], "대화") + tuple(plugin_registry.SEARCH_SOURCES)
    return ("검색 창(통합검색)이 이 화면들의 목록도 함께 찾는다. 저장하면 색인을 다시 지어 싣는다(1초 남짓). "
            f'{" · ".join(kinds)} 갈래는 이미 검색 창에 있다')


def _find_counts(conn):
    """「검색 창에 싣기」 칸 옆 수 `{원천: 건수}` — 못 센 원천(아직 안 등록·읽기 실패)은 빠진다. 그 칸만 수 없이 선다."""
    out = {}
    for k in findlist.SOURCES:
        try:
            out[k] = findlist.count(conn, k)
        except Exception:  # noqa: BLE001 — 수 하나가 설정 화면 전체를 죽이지 않는다
            pass
    return out


_FD_RE = re.compile(r"\sdata-fd[\s>]")
_FT_RE = re.compile(r"\sdata-ft[\s>]")                    # 「팀이 정한 칸」 표지(이슈 #20575)


def _find_bar(q, c, done, *, total, n_fd, team=None, factory=False):
    """찾기 줄(이슈 #20485 6-1, 판단 5·42·67) — 저장 폼 밖, `.set-main` 맨 앞. 칸 왼쪽 필터 단추의 메뉴가 「공장값과 다름」과 「절로 가기」를 든다
    (판단 76·88). `done` 이 있으면 저장 뒤 「저장했다 n건」(판단 42). 0건 줄은 스크립트가 거르는 동안 켠다 — 서버는 안 거르니 글을 안 준다.
    `team` 은 팀에 이어진 콘솔의 `(팀 사정, 팀이 정한 칸 수, 그 보기 켬)`(이슈 #20575) — 필터 메뉴 「팀이 정한 칸」과 폰 「이 화면」 칸이 누를 숨은 단추,
    「팀이 정한 칸」이 비었을 때의 「전체 보기」 단추가 선다. 안 이어졌으면 None 이고 글자가 종전과 같다. `factory` 면 폰 「이 화면」의 「담은
    공장값」 칸이 누를 숨은 단추가 선다(발행하는 관제소, 이슈 #20509)."""
    items = (ui.FMenuItem("c", "공장값과 다름", "", n_fd, c),)
    if team is not None:
        items += (ui.FMenuItem("t", teamset_view.VIEW_LABEL, "", team[1], team[2], False),)
    menu = (("필터", items),
            ("이동", (ui.FMenuItem("toc", "절로 가기", ACT_TOC[2], None, None),)))
    zero = ui.filter_zero("설정 항목이")                # 「전체 보기」는 그 0건 상자 안에 선다 — 글과 단추가 한 카드다(web/settings.css)
    return ('<div class="set-find" data-wd-fbar>'
            + ui.filter_box("설정", "항목", q=q, keys=("f",), url=True, attrs='data-set-find aria-label="설정 이름·설명·키 필터"',
                            menu=menu, total=total, pact=True)
            + (f'<p class="set-done" role="status">저장했다 {int(done):,}건</p>' if done else "")
            + '<button type="button" data-pact="toc" hidden></button>'
            + ('<button type="button" data-pact="fac" hidden></button>' if factory else "")
            + ('<button type="button" data-pact="team" hidden></button>' if team is not None and (team[1] or team[2]) else "")
            + (zero[:-len("</div>")] + '<button type="button" class="btn ghost" data-tall hidden>전체 보기</button></div>' if team is not None else zero)
            + '</div>')


PC_ORDER = "launch.pc_order"
PC_KEYS = frozenset({PC_ORDER, "link.alert_min", "link.move"})          # 세션을 받는 다른 PC 가 있을 때만 듣는 칸


def off_keys(conn):
    """지금 이 관제소에 안 서는 칸 — Claude 를 안 쓰면 Claude 전용 칸(이슈 #20632), 세션을 받는 다른 PC 가 없으면 `PC_KEYS`(이슈 #20676).
    화면과 찾기(`findlist`)가 함께 읽는다. 뒤의 것은 그런 PC 를 적어 둔 파일이 없으면 SQL 없이 정한다. 저장만 하고 아직 안 이어진 PC 도 든다."""
    import pclink                                           # 함수 안 — `_pc_card` 와 같다
    off = frozenset() if driver.uses_claude(conn) else defaults.CLAUDE_KEYS
    if off and driver.workers(conn):
        off -= frozenset(defaults.DRAFT_KEYS)               # 답 초안은 API 의 일꾼도 쓴다
    takes = pclink.wants_any() and conn.execute("SELECT 1 FROM pc WHERE jobs='session' AND ssh<>'local' LIMIT 1").fetchone()
    return off if takes else off | PC_KEYS


def _state(conn, bad=None, only=None):
    """화면이 칸을 그리는 데 읽는 것 한 벌 — `render_page` 와 `row_html` 이 같은 줄을 그리게 한 곳에서 읽는다. 팀 사정(`teamset_view.context`)은
    팀에 안 이어졌으면 None 이다. 공장값 사정은 `fctx`, ⋯ 의 공장값 구획은 `fmenu`(`{열쇠: 글}`)다(이슈 #20509) — 줄은 연결을 닫은 뒤에
    그려서 여기서 미리 짓는다. 팀 관리자의 ⋯ 는 모든 칸에 서니 구획도 모든 칸에 선다. `only` 를 주면 그 칸의 구획만 짓는다."""
    tctx = teamset_view.context(conn)
    fctx = factory_view.context(conn, tctx and tctx["res"])
    keys = [] if not fctx.pub else [s.key for s in defaults.SPECS] if only is None else [only]
    st = {"vals": defaults.load(conn, user=auth.acting_user()), "drivers": driver.visible(conn), "mark": _mark_state(conn), "counts": _find_counts(conn),
            "api": driver.API in driver.enabled(conn), "api_only": driver.enabled(conn) == (driver.API,),
            "options": defaults.session_options(conn), "whose": driver.group_owners(conn),
            "off": off_keys(conn),
            "cur": pace.current(conn, time.time()), "tctx": tctx, "bad": bad, "fctx": fctx,
            "fmenu": {k: factory_view.section(fctx, conn, "spec", k, force=bool(tctx and tctx["admin"])) for k in keys}}
    st["copy"] = _copy_note(st)
    st["settle"] = _settle_facts(conn)
    st["glance"] = _glance_shown(conn)
    return st


def _copy_note(st):
    """「사본을 둘 PC」 칸 밑 한 줄(이슈 #20676) — 안 골랐으면 빈 글."""
    pc = st["vals"].get("copy.pc")
    if not pc:
        return ""
    import pc_view                                          # 함수 안 — `_pc_card` 와 같다
    return pc_view.copy_note(pc, {v for v, _label in st["options"]["copy.pc"] if v}, time.time())


# 「묻지 않고 정하기」 카드(이슈 #20794) — 종류 줄은 보통 칸 줄에 두 비율을 얹고, 넓은 화면에서는 표처럼 선다(`web/settings.css`).
# 칸 줄 하나만 다시 그리는 길(`row_html`)도 같은 글을 내야 해서 비율은 `_state` 가 읽어 `_fielder` 가 싣는다
SETTLE_GROUP = "settle"
SETTLE_LEAD = f"켠 종류는 세션이 권하는 보기로 바로 정하고 저녁에 모아 보인다. 두 비율은 최근 {settle.RATE_DAYS}일 것이다."
SETTLE_NOTES = {"fork": "승인 카드 속 갈림길과 설계 물음", "outside": "이 판 밖에서 찾은 것의 처분",
                "launch": "후속 이슈를 만들까, 띄울까", "screen": "자리, 이름, 글자, 보일지", "method": "어떻게 돌게 할까"}
SETTLE_BRAKE_NOTE = (f"본 것이 {settle.BRAKE_MIN}건을 넘고 뒤집힌 비율이 이 값을 넘으면 그 종류를 끄고 다시 묻는다. "
                     f"최근 {settle.BRAKE_LAST}건만 센다.")
# 열 머리 — 눈으로 보는 것뿐이다. 화면 낭독기는 줄마다 붙은 「권한 대로」·「뒤집힘」(`.set-rl`)을 읽는다
SETTLE_HEAD = ('<div class="set-th" aria-hidden="true"><span>묻지 않고 정할 종류</span><span>권한 대로 고름</span>'
               '<span>뒤집힘</span></div>')


def _settle_facts(conn):
    """`{종류: (두 비율, 브레이크가 끈 때와 까닭)}`."""
    rates, why = settle.rates_all(conn), settle.off_whys(conn)
    return {kind: (rates[kind], why.get(kind)) for kind in settle.KINDS}


def _ratio(hit, total):
    return f"{hit} / {total}건 ({int(100 * hit / total + 0.5)}%)" if total else "아직 0건"


def _settle_extra(kind, on, facts):
    """종류 줄에 얹는 두 비율과, 저절로 꺼진 종류의 때와 까닭. 끈 종류는 뒤집을 것이 없어 0% 대신 「켜면 센다」 다 —
    저절로 꺼진 것은 끈 까닭인 비율을 그대로 보인다."""
    rates, why = facts
    why = None if on else why
    flipped = _ratio(*rates["flipped"]) if on or why else "켜면 센다"
    out = ('<span class="set-r">'
           f'<span class="set-ra"><span class="set-rl">권한 대로 </span>{_ratio(*rates["asked"])}</span>'
           f'<span class="set-rf"><span class="set-rl">뒤집힘 </span>{flipped}</span></span>')
    if why:
        at, got = why["at"], settle.off_counts(why["text"])
        text = f"본 것 {got[0]}건 가운데 {got[1]}건을 뒤집었다." if got else why["text"]
        out += (f'<p class="set-why">{ui.icon("pause_circle")}<span>'
                f'{ui.esc(f"{at[5:10]} {at[11:16]} 에 저절로 꺼짐 — {text} 켜면 새로 센다.")}</span></p>')
    return out


def _settle_evening(conn):
    """저녁 알림 줄 — 시각의 정본은 배치 화면의 그 작업이라 지금 스케줄을 읽어 적고 그 작업으로 잇는다."""
    import batch                                             # 함수 안 — `_merge_section` 과 같다
    import settled_page
    job, scheds = batch.catalog_rows(conn, settled_page.JOB)
    at_job = f'?job={job["id"]}#job-{job["id"]}' if job else ""
    if not job:
        when = "저녁 알림 작업이 없어 오지 않는다."
    elif not job["enabled"] or not scheds:
        when = "꺼져 있어 오지 않는다."
    elif [(s["dow"] or "").strip() for s in scheds] == ["*"]:
        when = f'{scheds[0]["at"]} 에 한 번 온다.'
    else:
        when = f"{batch._sched_summary(scheds)} 에 온다."
    return ('<div class="set-eve"><span class="flabel">저녁 알림</span>'
            f'<a class="set-lnk" href="{ui.base()}/batch{at_job}">배치 화면에서 시각 정하기</a>'
            f'<p class="meta">{ui.esc(when)}</p></div>')


def _groups(st):
    """칸 줄로 그리는 카드 `(id, 제목)` — 「구동기」는 `driver.visible` 일 때만(이슈 #20632). 「PC 에 붙기」는 제 카드가 그려서 빠진다."""
    return tuple((gid, title) for gid, title in defaults.GROUPS if gid != TERM_GROUP and (st["drivers"] or gid != DRIVER_GROUP))


def _more(st, group, key=""):
    """플러그인이 카드 `group` 의 머리(`key` 가 빈 글)나 칸 `key` 의 값 밑에 붙이는 글(조각 자리 `settings.card`, 이슈 #20731)."""
    return plugin_registry.render_fragments("settings.card", group=group, key=key, vals=st["vals"])


# PC 과부하 알림(이슈 #20886) — 「오래갈 때만」은 한눈 알림에 PC 를 보이는 폰이 있을 때만 듣는다
OVER_RING = "pc.overload_ring"
OVER_NO_PHONE = "한눈 알림에 PC 를 보이는 폰이 없어 지금은 넘을 때마다 울린다"


def _glance_shown(conn):
    """한눈 알림에 PC 를 보이는 폰이 있나. 못 읽으면 없는 것이다 — 울리는 쪽(`selfcheck._busy_rule`)과 같다."""
    try:
        import glance
        return glance.shown(conn)
    except Exception:  # noqa: BLE001 — 설정 화면이 이 한 줄 때문에 안 열리지 않게
        return False


def _fielder(st, only=None, undo=None, followed=False):
    """`fld(칸 키, **곁글)` — 칸 하나의 줄(`_field`)을 칸이 속한 카드의 꼴로 그린다(바로 거는 카드·검색 창에 싣기 수·처리량 곁글·팀 줄).
    `only` 를 주면 그 칸만 그리고 다른 칸은 빈 글이다(`row_html` 이 마킹 카드의 한 칸을 가릴 때). `undo` 와 `followed`(방금 공장값을
    따랐다)는 그 칸에만 붙는 방금 한 일이다."""
    def fld(k, **kw):
        if (only is not None and k != only) or (k in PC_KEYS and k in st["off"]):      # 폼에 없는 칸은 저장이 안 건드려 고른 값이 남는다
            return ""
        s = defaults.spec(k)
        num, refused = _refusal(st["bad"], k, st["tctx"])
        tm = teamset_view.row(st["tctx"], k, undo=undo, refused=refused)
        fc = factory_view.Cell(st["fctx"], st["fmenu"].get(k, ""), followed)
        if k in st["off"]:
            kw["off"] = True
        kw["options"] = st["options"].get(k)
        if s.group == SETTLE_GROUP:
            kind = settle.kind_of(k)
            kw["note"] = SETTLE_NOTES[kind] if kind else SETTLE_BRAKE_NOTE
            if kind:
                kw["extra"] = _settle_extra(kind, st["vals"][k], st["settle"][kind])
        if s.group in LIVE_GROUPS:
            return _field(s, st["vals"][k], live=True, tm=tm, fc=fc, api=st["api_only"], **kw)
        if s.group != SETTLE_GROUP and not set(kw) - {"off", "options"}:
            src = k.removeprefix("search.find.") if s.group == "search" else ""
            kw = dict(kw, count=st["counts"].get(src), extra=_pace_note(k, st["cur"]) + _mode_note(k, st["vals"][k]) + _voice_note(k) + (st["copy"] if k == "copy.pc" else ""))
        if k == OVER_RING and st["vals"][k] == "long" and not st["glance"]:
            kw["note"] = f"{s.help}. {OVER_NO_PHONE}"
        if k == "pc.overload_hours":                 # 고르면 `web/settings.js` 가 같이 감추고 보인다
            kw["hidden"] = st["vals"][OVER_RING] != "long"
        if k == "launch.ctx_max" and st["api"]:
            kw["note"] = s.help + API_CTX_NOTE
        if more := _more(st, s.group, k):
            kw["extra"] = kw.get("extra", "") + more
        return _field(s, st["vals"][k], num, tm=tm, fc=fc, whose=st["whose"], api=st["api_only"], **kw)
    return fld


def _cell(st, k, undo=None, followed=False):
    """칸 `k` 가 화면에서 그려지는 줄 — 마킹 카드는 담당자에 따라 칸이 서고 안 서고(`_mark_fields`), 나머지는 칸 하나다."""
    fld = _fielder(st, only=k, undo=undo, followed=followed)
    if defaults.spec(k).group == MARK_GROUP:
        return _mark_fields(st["vals"], st["mark"], fld) if st["mark"] else ""
    return fld(k)


def row_html(conn, key, undo=None, followed=False):
    """칸 `key` 의 줄 하나 — 화면이 그리는 줄과 글자까지 같다(`POST /settings/team`·`/settings/factory` 가 갈아 끼울 줄). 화면에 안 서는 칸(팀 밖
    콘솔의 마킹 칸)은 빈 글이다. `undo` 는 방금 팀에 걸거나 푼 앞 행(`teamset_view.Row`)이고, `followed` 는 방금 공장값을 따랐나다."""
    return _cell(_state(conn, only=key), key, undo=undo, followed=followed)


def factory_card(conn, st=None):
    """「공장값 바꾸기」 카드(이슈 #20509) — 화면과 `POST /settings/factory` 의 답이 같은 글을 쓴다. 발행하지 않는 관제소면 빈 글이다. 비었을 때
    말하는 「공장값과 다른 칸」 수는 화면이 그리는 칸 줄에서 `data-fd` 를 센 것이라 필터 메뉴의 수와 같다 — 그때만 줄을 다시 그린다."""
    if not factory_basket.publisher():
        return ""
    st = _state(conn) if st is None else st
    n = 0 if st["fctx"].basket else sum(len(_FD_RE.findall(_cell(st, k))) for gid, _t in _groups(st) for k in defaults.keys(gid))
    return _mark_card(factory_view.card(st["fctx"], conn, n), factory_view.CARD)


def render_page(token, *, saved=None, raced=None, gated=None, bad=None, job=None, q="", c=False, at="", done=None, t=False, pcck="",
                door_me=None, door_label=""):
    """`saved`·`raced`·`gated` 는 머지 큐 카드의 배너다(배치 처리기가 `/settings?saved=<잡>#merge-<키>` 로 돌려보낸다).
    `bad` 는 저장이 거절한 칸 `{칸 이름: 적은 글}`(`bad_from_query`) — 까닭은 여기서 `defaults.reject` 로 다시 잰다.
    `job` 은 착지할 카드 행이다(배치 화면 머지 큐 줄이 `/settings?job=<잡>#merge-<키>` 로 온다, 이슈 #20223 판 1).
    `q`·`c`·`at` 은 찾기다(이슈 #20485 6-1, 판단 31·42) — 친 글·「공장값과 다름」 켬·착지할 칸 열쇠(스펙 키나 카드 id). 서버는 거르지 않고
    글·켬을 찾기 줄에 되돌려 싣기만 한다(거르기는 `web/settingsfind.js`). `done` 은 저장 뒤 「저장했다 n건」의 n 이다.
    `door_me`·`door_label` 은 「등록한 기기」 카드의 것이다(`_door_card`).
    `pcck` 는 방금 저장해 점검을 볼 PC 이름이다(`/settings?pcck=<이름>#sec-pc`, 이슈 #20730).
    `t` 는 「팀이 정한 칸」 보기 켬이다(이슈 #20575, 팀에 이어진 콘솔만 — 아니면 안 싣는다). 팀 줄·⋯ 메뉴·보기 단추는 `teamset_view` 가 그린다."""
    try:
        conn = tracker.connect()
        try:
            st = _state(conn, bad)
            st["settle_evening"] = _settle_evening(conn)
            pub = st["fctx"].pub
            fac_card, n_up = factory_card(conn, st), factory_view.count(conn) if pub else 0
            picks = driver.pick_data(conn)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return ui.page("설정", ui.alert("조회 실패", str(e), ""),
                       active="/settings")
    q = (q or "").strip()
    skipped = mylinks_view.settings_skipped(token)        # 할 말이 없으면 빈 글 — 카드도 칩도 없다(이슈 #20434)
    cards, jump = "", _jumps("sec-skipped") if skipped else []
    jump += _jumps("sec-menu") + ([(*_jumps("sec-factory")[0], n_up)] if pub else [])
    jump += _jumps("sec-links", "sec-connect") + [("sec-desk", dict(defaults.GROUPS)[DESK_GROUP])]
    vals, mark, tctx = st["vals"], st["mark"], st["tctx"]
    fld = _fielder(st)
    view_card = _view_card(fld)
    if view_card:
        jump.append((f"sec-g-{LIVE_GROUP}", dict(defaults.GROUPS)[LIVE_GROUP]))
    for gid, title in _groups(st):
        if gid in LIVE_GROUPS:
            continue               # 폼 밖 카드(`_desk_card`·`_view_card`)
        fields = ""
        for k in ([] if gid == MARK_GROUP else defaults.keys(gid)):
            fields += fld(k)
        if gid == MARK_GROUP and mark:
            fields = _mark_fields(vals, mark, fld)
        if gid == SETTLE_GROUP:
            fields = SETTLE_HEAD + fields + st["settle_evening"]
        if gid == ASK_GROUP and fields and mark is None:     # 합류 안 한 콘솔에도 카드는 서되 한 줄을 붙인다(이슈 #20494 판 3)
            fields = f'<p class="meta">{ui.esc(ASK_NOT_JOINED)}</p>' + fields
        if not fields:
            continue               # 칸이 없는 그룹은 카드째 없다(「화면 마킹」은 팀 밖 콘솔에서 없다)
        tail = plugin_registry.render_fragments("settings.tail", gid=gid)
        fields += f'<div class="set-tail">{tail}</div>' if tail else ""
        gone = all(k in st["off"] for k in defaults.keys(gid))     # 감춘 줄만 남은 카드는 통째로 감춘다(칸은 폼에 남는다)
        if not gone:
            jump.append((f"sec-g-{gid}", title))
        text = (_search_lead() if gid == "search" else DRIVER_LEAD if gid == DRIVER_GROUP
                else SETTLE_LEAD if gid == SETTLE_GROUP else "")
        lead = f'<p class="meta set-lead">{ui.esc(text)}</p>' if text else ""
        cards += (f'<div class="card set-sec" id="sec-g-{gid}" data-card="{_nf(title)}"{" hidden" if gone else ""}><div class="card-head">'
                  f'<span class="card-title">{ui.esc(title)}</span>{HEAD_N}</div>'
                  f'{lead}{_more(st, gid)}{fields}</div>')
    # 「폰」(이슈 #20200 판 2)은 늘 선다, 보임은 폰 판정(`_STAGE_CSS`)
    door = _door_card(token, door_me, door_label)
    jump += _jumps("sec-merge", "relay-card", "sec-pc", "sec-term", "sec-app", *(("sec-door",) if door else ()), "sec-stage", "sec-notify", "sec-keys")
    notify = ('<div class="card" id="sec-notify"><div class="card-head">'
              '<span class="card-title">알림 게이트</span></div>'
              f'<p class="meta">{card_lead("sec-notify")}</p>'
              # 이동은 단추가 아니라 글 링크다(단추 꼴 규칙 3, #1180) — 옛 `.btns` 줄의 `a.btn ghost`
              # 는 #760 G6-10 의 인라인 `a.btn` 겹침을 피하려던 자리였다. 글 링크엔 그 겹침이 없다.
              f'<p class="meta"><a href="{ui.base()}/notifications">알림 설정으로</a></p></div>')
    # 단축키(이슈 #349) — g 코드 글자·사용 여부는 /keys 가 정본이다.
    # 21칸 교차 검증이 SPECS 모양에 안 맞아 여기 폼엔 안 싣는다(스펙 D4).
    keys = ('<div class="card" id="sec-keys"><div class="card-head">'
            '<span class="card-title">단축키</span></div>'
            f'<p class="meta">{card_lead("sec-keys")}</p>'
            f'<p class="meta"><a href="{ui.base()}/keys">단축키 설정으로</a></p></div>')
    main = (
        # 켤 때 빠진 것(이슈 #20434) — 있을 때만 맨 위. 플러그인 꺼짐·틀린 링크 줄 알림이 `#sec-skipped` 로 온다
        _mark_card(skipped, "sec-skipped")
        # 내 메뉴(이슈 #1647 판단 9 ①) — 고른 것이 없어도 늘 선다. 꼴은 끝의 「단축키」 카드에 머리 아이콘 하나를 더한 것이다(설계 6.8).
        # 폼 밖이다 — 「폼은 하나다」 규칙과 안 부딪힌다.
        + _mark_card(_my_menu_card(), "sec-menu")
        # 공장값 바꾸기(이슈 #20509) — 폼 밖, 발행하는 관제소만. 담은 것이 없어도 늘 선다
        + fac_card
        # 내 링크(이슈 #20434) — 폼 밖. 동작마다 제 길로 바로 저장하고 카드만 갈아 끼운다(설정 폼에 적던 값이 남는다)
        + _mark_card(mylinks_view.settings_card(token), "sec-links")
        # 내 도구 잇기(이슈 #20434 판 4) — 폼 밖. 도구 폴더를 적고 누르면 이어 붙이기 세션을 띄운다(`POST /settings/connect`)
        + _mark_card(connect_view.settings_card(token), "sec-connect")
        + _desk_card(fld)
        # 보기(이슈 #20317 판단 14) — 폼 밖, 「화면·동작」 위. 고르면 바로 걸린다
        + view_card
        # novalidate — 폭 밖 수도 서버까지 가서 그 칸 옆에 까닭이 선다(브라우저 말풍선이 아니라, 이슈 #20252)
        + f'<form class="set-form" method="post" action="{ui.base()}/settings/save" novalidate>'
        f'{ui.hidden("token", token)}{ui.hidden(*FORM_MARKER)}{ui.hidden(FIND_Q, "")}{ui.hidden(FIND_C, "")}'
        + ("" if tctx is None else ui.hidden(FIND_T, ""))
        + cards
        + _save_bar(done if tctx is not None else None) + '</form>'
        # 머지 큐(이슈 #20168 판단 1·14) — 폼 밖, 도메인으로 열기 앞. 쓰기는 배치 처리기가 하고 `back` 으로 이 카드로 돌아온다.
        + teamset_view.tail(tctx)
        + _merge_section(token, vals, saved, raced, gated, job)
        # 도메인으로 열기(이슈 #2294 판 F) — 저장 폼 밖이다(폼 안에 폼을 못 둔다). 켜기·끄기는 제 폼으로 `/relay/on`·`/relay/off`.
        + _relay_card_live(token)
        # PC(이슈 #20228 판 2) — 저장 폼 밖, 알림 게이트 앞. 폼은 동작마다 따로고(즉시 저장) 성공하면 이 카드로 돌아온다.
        + _pc_card(token, pcck, vals.get("copy.pc") or "")
        # PC 에 붙기(이슈 #20898) — 저장 폼 밖. 동작마다 제 길로 바로 보내고 카드만 갈아 끼운다
        + term_card(token, door_me, door_label)
        # 폰 앱(이슈 #20594) — 저장 폼 밖. 끊기는 제 폼으로 `/settings/app/off` 를 쏘고 이 카드로 돌아온다
        + _app_card(token)
        # 등록한 기기(이슈 #20757) — 저장 폼 밖, 문이 설 수 있는 관제소에만. 폼은 제 길로 쏘고 이 카드로 돌아온다
        + door
        + _mark_card(stage_card(), "sec-stage")
        + _mark_card(notify, "sec-notify")
        + _mark_card(keys, "sec-keys"))
    # 항목 수(판단 47) — 칸 + 폼 밖 카드, 기기와 상관없다(폰에만 서는 「폰」 카드는 뺀다, 판단 71). 공장값과 다른 칸 수는 메뉴 항목 옆에 선다
    total = (main.count(' data-fk="') + main.count(" data-item ")) - (1 if 'id="sec-stage" data-card' in main else 0)
    n_fd = len(_FD_RE.findall(main))
    on_t = bool(t) and tctx is not None
    n_ft = len(_FT_RE.findall(main))                 # 「팀이 정한 칸」 수 — 감춘 칸은 안 센다(`teamset_view.attrs`)
    team = None if tctx is None else (tctx, n_ft, on_t)
    acts, pressed = teamset_view.acts(tctx, n_ft, on_t)
    dt = "" if tctx is None else f' data-t="{1 if on_t else 0}"'
    # 거는 판(이슈 #20622 에서 갈랐다)은 여는 단추가 있는 팀 관리자 화면에만 싣는다
    pcss, pjs = (ui.TEAMPANEL_CSS, f"<script>{ui.TEAMPANEL_JS}</script>") if tctx is not None and tctx["admin"] else ("", "")
    body = (
        f'<style>{autorepair.CSS}{ui.SETTINGS_CSS}{pcss}{ui.PCS_CSS}{ui.PCSET_CSS}{ui.MYLINKS_CSS}{ui.FACTORY_CSS}{ui.TERMSET_CSS}{ui.DOORCARD_CSS if door else ""}</style>'
        f'<div class="set" data-set-root data-at="{ui.esc(at)}" data-c="{1 if c else 0}"{dt}>{_toc(jump)}'
        f'<div class="set-main">{_find_bar(q, c, done, total=total, n_fd=n_fd, team=team, factory=pub)}'
        f'{teamset_view.head(tctx, total=total, n=n_ft, on=on_t)}{main}'
        # 카드의 스위치 유예·폰 시트는 배치 화면과 같은 스크립트다 — 엔진, 배치, 카드 차례(`web/mergeset.js` 머리말)
        f'</div></div><script>{ui.FILTERBOX_JS}</script><script>{ui.FBOXMENU_JS}</script><script>{ui.LANDING_JS}</script>'
        # 필터 엔진(이슈 #20485 6-1)은 저장 줄 앞 — 저장 줄의 첫 셈이 가린 칸을 안다
        f'<script>{ui.SETTINGSFIND_JS}</script><script>{ui.SETTINGS_JS}</script><script>{ui.MODEWHY_JS}</script><script>{ui.SWIPE_JS}</script><script>{ui.BATCH_JS}</script>'
        f'<script>{ui.MERGESET_JS}</script><script>{ui.ROWMENU_JS}</script><script>{ui.PCS_JS}</script>'
        f'<script>{ui.MYLINKS_JS}</script><script>{ui.APPQR_JS}</script><script>{ui.APPTEST_JS}</script><script>{ui.SETROW_JS}</script>'
        + f'<script src="{ui.addr(ui.TERMWIRE_JS_URL)}"></script><script>{ui.TERMSET_JS}</script>'
        + (f'<script>{ui.DOORCARD_JS}</script>' if door else "")
        + ("" if tctx is None else f'{teamset_view.specs_json(tctx, skip=(() if st["drivers"] else defaults.keys(DRIVER_GROUP)) + tuple(st["off"]), options=st["options"])}{pjs}<script>{ui.TEAMSET_JS}</script>')
        + f'<script>{ui.FACTORY_JS}</script>'
        + ui.modelpick_tags(picks))
    return ui.page("설정", body, active="/settings",
                   subtitle="판정은 각 화면, 저장은 여기서도",
                   acts=(ui.FIND_ACT, ACT_TOC) + ((factory_view.act(n_up),) if pub else ()) + acts, act_pressed=pressed)


def handle_save(form):
    """레지스트리 순회 저장. 두 의미다(모듈 머리말) —

    - **전체 폼**(`_form=settings` 표식 있음): bool 은 **항상 쓴다**("1"/"0" —
      풀린 박스는 폼에 안 실린다), 나머지는 보낸 값. `_changed` 가 함께 오면 같은
      규칙을 거기 적힌 이름의 칸에만 쓴다(모르는 이름은 버린다).
    - **부분 POST**(표식 없음): **보낸 키만** 쓴다. bool 은 "1"/"0" 명시값만.

    둘 다 select 밖·int 밖·text 부적합은 **버리고 옛 값을 유지**한다 — 저장
    실패로 화면을 막지 않는다(발사 폼의 값 폴백과 같은 계약). 비밀값(secret)은
    빈 제출이면 그대로 둔다. 폭이 있는 int 칸을 거절하면 나머지는 저장하고 `/settings` 로 그 칸과 적은 글을 실어
    돌려보낸다(이슈 #20252 — 화면이 칸 옆에 까닭을 보인다). 전체 폼은 찾기 상태(`FIND_Q`·`FIND_C`)를 같은 주소에 이어 돌려보내고
    (`?q=…&c=1`), 거절이 없으면 쓴 칸 수를 `done` 으로 싣는다(「저장했다 n건」, 이슈 #20485 6-1 판단 42).

    바로 남기기 표식(`LIVE_MARKER`, 부분 POST 만)이 있으면 답은 결과다 — 다 받아 쓰면 빈 204, 하나라도 못 받으면 아무것도 안 쓰고
    400, DB 오류는 503(`web/view.js` 가 204 만 성공으로 읽는다)."""
    def _f(key):
        return (form.get(key) or [""])[0].strip()

    full = _f(FORM_MARKER[0]) == FORM_MARKER[1]
    live = not full and _f(LIVE_MARKER[0]) == LIVE_MARKER[1]
    sent = 0                                       # 바로 남기기(`live`)로 실려 온 칸 수 — 다 받았나 견준다
    only = set(_f(CHANGED).split(",")) if full and _f(CHANGED) else None
    fq, fc, ft = _f(FIND_Q)[:200], _f(FIND_C) == "1", _f(FIND_T) == "1"      # 찾기 상태와 「팀이 정한 칸」 보기 — 돌려보낼 주소에 잇는다
    viewer = auth.acting_user()
    refused = []                                   # 거절한 칸 [(칸 이름, 적은 글)](폭 밖 숫자·팀이 잠근 칸) — 돌려보낼 주소에 싣는다
    locked = []                                    # 그 가운데 팀이 잠근 칸 [(Spec, 값)] — 부분 POST 는 이것만 409 로 거절한다
    try:
        conn = tracker.connect()
        try:
            plan = []
            for s in defaults.SPECS:
                name = defaults.form_name(s.key)
                if (not full and not form.get(name)) or (only is not None and name not in only):
                    continue
                if full and s.group in LIVE_GROUPS:
                    continue                       # 바로 거는 칸은 키 하나씩 부분 POST 로만(모듈 머리말)
                if s.key in defaults.OWN_DOOR and _f(name) != "0":
                    continue                       # 이 길로는 못 켠다(끄기는 어디서나 된다) — 바로 남기기로 오면 아래에서 400 이다
                sent += 1
                raw = _f(name)
                if s.kind == "bool":
                    if full or raw in ("0", "1"):
                        plan.append((s, "1" if raw == "1" else "0"))
                elif s.kind == "secret":
                    if raw and defaults.accepts(s.key, raw):
                        plan.append((s, raw))
                elif defaults.accepts(s.key, raw):
                    plan.append((s, str(int(raw))) if s.kind == "int" else (s, raw))   # 「007」은 「7」로 쓴다
                elif defaults.spec_bounds(s) and (form.get(name) is not None or only is not None):
                    # 실려 온 칸이거나 스크립트가 바뀐 칸으로 적은 칸만 — 스크립트 없는 전체 폼에서 비운 칸(빈 값은 폼에서
                    # 사라진다)은 종전대로 옛 값을 둔다
                    refused.append((name, raw))
            if live and (not sent or len(plan) != sent):
                return 400, "받지 못한 값", ""     # 하나라도 못 받았으면 아무것도 안 쓴다 — 기기에 실패로 남는다
            # 팀이 잠근 칸(이슈 #20575): 보낸 값이 지금 듣는 값과 같으면 거절로 치지 않고(쓸 것도 없다), 다르면 그 칸만 거절한다
            cur = {s.key: defaults.resolve(conn, s.key, viewer) for s, _v in plan}
            if full and only is None:              # 스크립트 없는 전체 폼 — 잠긴 칸은 글로만 보여 안 실린다. 「켬」으로 잠긴 칸을 「끔」으로 읽지 않는다
                plan = [(s, v) for s, v in plan if cur[s.key].src != "lock" or form.get(defaults.form_name(s.key)) is not None]
            locked += [(s, v) for s, v in plan
                       if cur[s.key].src == "lock" and defaults.coerce_spec(s, v) != cur[s.key].value]
            if live and locked:
                return 409, "팀이 잠갔다", ""       # 바로 남기기는 하나라도 잠겼으면 아무것도 안 쓴다 — 기기에 실패로 남는다
            old_pace = defaults.get(conn, "launch.pace")
            wrote = []
            for s, v in plan:
                c = cur[s.key]
                if c.src == "lock":
                    continue
                if full and only is None and defaults.coerce_spec(s, v) == c.value:
                    continue                       # 스크립트 없는 전체 폼은 지금 듣는 값과 다른 칸만 쓴다(시안 12절) — 안 바꾼 칸에 내 값 표지를 남기지 않는다
                try:
                    defaults.put(conn, s.key, v, viewer)
                except defaults.Locked:            # 읽은 뒤 쓰기 전에 콘솔 스레드가 사본을 잠갔다 — 그 칸만 거절한다
                    locked.append((s, v))
                    continue
                wrote.append((s, v))
            plan = wrote                           # 아래(찾기 색인)는 쓴 칸만 본다
            refused += [(defaults.form_name(s.key), v) for s, v in locked]
            # 처리량 단계를 바꿨으면 손 줄(이슈 #20511 D6) — 행은 위에서 늘 쓰고, 줄은 값이 바뀔 때만이다
            pace.note_hand(conn, old_pace, defaults.get(conn, "launch.pace"), now=time.time(), why=pace.SETTINGS_WHY)
        finally:
            conn.close()
    except sqlite3.Error as e:
        if live:
            return 503, "저장 실패", ""
        return 200, ui.page("설정", ui.alert("저장 실패", str(e), ""),
                            active="/settings"), ""
    # 설정 값에 기댄 캐시 데우기 — 데스크톱 창 꼴·따로 창·폰 하단 끝 단추·subagent 맥락 파일, 검색 창에 싣기를 바꿨으면 색인 낡음 표지
    teamset.warm(find=any(s.key.startswith("search.find.") for s, _v in plan))
    if live:
        return 204, "", ""
    if locked and not full:
        # 표식 없는 부분 POST(CLI·옛 길) — 잠긴 칸은 글로 거절하고 나머지는 위에서 저장했다
        names = ", ".join(defaults.form_name(s.key) for s, _v in locked)
        return 409, ui.page("설정", ui.alert("저장하지 못한 칸이 있다", f"팀이 잠갔다 — {names}", ""),
                            active="/settings"), ""
    # 찾기 상태를 잇는다(이슈 #20485 6-1, 판단 42) — 저장이 되든 거절되든 같은 `q`·`c` 로 돌아온다. 부분 POST 는 `FIND_*` 가 없어 빈 채다
    find = [("q", fq)] if fq else []
    find += [("c", "1")] if fc else []
    find += [("t", "1")] if ft else []
    if refused:
        q = find + [(BAD, n) for n, _raw in refused] + [(BAD_VAL + n, raw) for n, raw in refused if raw]
        if locked and plan:                         # 잠긴 칸을 거절하고도 다른 칸은 썼다 — 몇 칸인지 말한다(이슈 #20575 판단 34)
            q.append(("done", len(plan)))
        return 200, "", f"/settings?{urllib.parse.urlencode(q)}#set-{refused[0][0]}"
    if not full:
        return 200, "", "/settings"                # 부분 POST(CLI·옛 길) — 찾기 상태도 쓴 칸 수도 없다
    return 200, "", f"/settings?{urllib.parse.urlencode(find + [('done', len(plan))])}"
