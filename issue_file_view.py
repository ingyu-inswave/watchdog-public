"""issue_file_view — 이슈 첨부의 화면 몫(이슈 #2294 판 B 3.1, 조정자 판단 F3).

`issue_file` 에서 옮겼다. 저장 몫(`save`·`read`·`delete`·`parse_multipart`·상수)은 그 모듈에 남고, 화면(`ui`)을
쓰는 것 — 카드·행·설명 폼, 업로드·설명 라우트, 결과 화면, 내려받기 헤더, 발사 프롬프트 조각 — 만 여기 둔다.
팀 서버(`server/`)는 저장 몫만 import 하고 이 모듈은 건너서도 싣지 않는다(`tests/test_server_boundary.py`).

옮긴 함수는 저장 몫을 `issue_file.<이름>` 으로 부른다 — 시험이 그 모듈의 함수를 갈아 끼우면 여기도 따라간다."""
import re
import sqlite3
import urllib.parse

import imgcap
import issue_file
import prompt_pieces
import tracker
import ui
from config import OPS_SVC_BASE  # noqa: F401 — `issue_file.far_prompt` 가 옛 꼴의 첨부 줄을 이 주소로 알아본다


IMG_WAIT = 10          # 그림이 팀 서버를 기다리는 상한(초) — 못 받으면 칸이 「다시 가져오기」라 요청 자리를 오래 쥐지 않는다


def body(conn, iid, fid, **wait):
    """화면이 연 첨부의 본문 바이트, 없으면 None. 팀원의 콘솔에서 온 첨부는 메타만 와 있다(`teamapply.apply_file_meta`) — 처음 열 때 팀
    서버에서 받는다(`teampull.fetch_now`, 끊김 동안은 기다리지 않는다). 못 받아도 줄은 남아 다시 열면 다시 받는다.
    `wait` 는 `fetch_now` 의 `timeout` 이다(그림은 `IMG_WAIT`)."""
    data = issue_file.read(conn, iid, fid)
    if data is not None or not ensure_local(conn, iid, fid, **wait):
        return data
    return issue_file.read(conn, iid, fid)      # 같은 첨부를 여는 다른 요청이 먼저 받았을 수도 있다


def ensure_local(conn, iid, fid, **wait):
    """그 이슈 소속 첨부의 본문 파일이 디스크에 없으면 팀 서버에서 받는다 → 받았나(`tracker.fetch_team_blob`). 본문을 읽지
    않는다 — 음성·영상(`/file/<f>/media`, 이슈 #20129)은 파일을 통째로 메모리에 올리지 않고 구간으로 낸다."""
    if tracker.get_file(conn, iid, fid) is None:
        return False
    return tracker.fetch_team_blob(conn, "file", iid, fid, issue_file.path_for(iid, fid), **wait)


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

    기술지원·조수 이슈(`sessionchat.forwards`, 이슈 #2022·#20111)에 사람이 화면에서 올린 것(출처 `web`)이면 이번 제출에 저장된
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
    `issue_file.store_files` 다(종전 HTML·302 길은 그대로).

    `once=1` 이면 이 이슈에 이미 있는 이름은 다시 붙이지 않고 올린 것으로 답한다 — 화면 보내기 창이 답을 못 받고 다시 올릴 때다(찍은 초가
    이름에 있어 다른 그림과 안 겹친다, 이슈 #20110)."""
    kind, got = _upload(iid, form_fields, form_files, once=(form_fields.get("once") or [""])[0] == "1")
    if kind == "none":
        return 400, {"ok": False, "uploaded": [], "failed": [], "why": "올릴 파일이 없다"}
    if kind == "db":
        return 500, {"ok": False, "uploaded": [], "failed": [], "why": f"저장하지 못했다 — {got}"}
    if kind == "missing":
        return 404, {"ok": False, "uploaded": [], "failed": [], "why": "없는 이슈다"}
    return 200, issue_file.upload_answer(got)


def _upload(iid, form_fields, form_files, once=False):
    """첨부 카드 제출 한 건의 알맹이 → (갈래, 값). 갈래 `none`(파일 없음)·`db`(연결 실패, 값은 사유)·`missing`(없는 이슈)·
    `ok`(값은 `store_files` 의 results). HTML 길(`handle_upload`)과 JSON 길(`handle_upload_json`)이 같이 부른다."""
    if not form_files:
        return "none", None
    evidence = (form_fields.get("evidence") or [""])[0] == "1"
    notes = issue_file.upload_notes(form_fields, len(form_files))
    try:
        conn = tracker.connect()
    except sqlite3.Error as e:
        return "db", str(e) or e.__class__.__name__
    try:
        if tracker.get(conn, iid) is None:
            return "missing", None
        have = {f["name"] for f in tracker.files_for(conn, iid)} if once else set()
        new = [(f, n) for f, n in zip(form_files, notes) if f["filename"] not in have]
        results, saved = issue_file.store_files(conn, iid, [f for f, _n in new], [n for _f, n in new], evidence=evidence)
        results += [(f["filename"], True, "") for f in form_files if f["filename"] in have]
        if saved and tracker.src_kind_now() == "web":
            # 기술지원·조수 이슈(이슈 #2022·#20111) — 사람이 첨부 카드로 올린 파일은 산 세션에 새 턴으로 넘긴다(경로를 본문에).
            # 늦은 import — sessionchat 이 이 모듈을 싣는다. 실패는 `forward` 가 로그 한 줄로 삼킨다.
            import sessionchat
            sessionchat.forward(conn, iid, files=saved)
    finally:
        conn.close()
    return "ok", results


def handle_note(iid, fid, form):
    """POST /issues/<id>/file/<fid>/note — 첨부 설명 고치기(이슈 #1288). 빈 값은
    설명 지우기다(이름만 보이던 예전 모양으로 돌아간다). 그새 지워진 첨부면
    적은 글을 보이며 거절한다 — 상세로 돌려보내면 받아진 것으로 읽혀 글이 말없이 사라진다(이슈 #20683)."""
    note = (form.get("note") or [""])[0]
    try:
        conn = tracker.connect()
        try:
            saved = tracker.set_file_note(conn, iid, fid, note)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 200, ui.page(
            "이슈", ui.alert("저장하지 못했다", str(e) or e.__class__.__name__,
                           "다시 시도해라 — 아무것도 바뀌지 않았다.")
            + _back(iid), active="/issues"), ""
    if not saved:
        return 404, ui.page("이슈", note_gone(note) + _back(iid), active="/issues"), ""
    return 200, "", f"/issues/{int(iid)}#file{int(fid)}"


def note_gone(note):
    """그새 지워진 첨부의 설명을 저장하려 했다 — 적은 글을 보여 베껴 갈 수 있게 한다. 프로젝트 첨부도 쓴다."""
    return ui.alert("그새 지워진 첨부다", "설명을 저장하지 않았다." + (f" 적은 글: {note.strip()}" if note.strip() else ""), "")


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
        '<div class="row"' + (f' data-up="{ui.esc(name)}"' if saved else "") + '><div class="row-main"><div class="row-name">'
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

def prompt_label(r):
    """발사 프롬프트 첨부 줄의 머리(이슈 #1288) — 설명이 있으면 `설명 — 이름`,
    없으면 이름만(종전 바이트 그대로). 설명과 이름은 사람 글이라 `protect` 로 감싼다 —
    그 속 `{wd_…}` 를 실행기가 채우면 안 된다(CLAUDE.md 「배포」)."""
    note = (r.get("note") or "").strip()
    name = prompt_pieces.protect(r["name"])
    if not note:
        return name
    return f"{prompt_pieces.protect(note)} — {name}"


def fetch_cmd(iid, r, small=False):
    """첨부 하나를 받는 명령 — `small` 이면 줄인 사본. `issue_file.far_prompt` 가 이 꼴로 알아본다."""
    return (f"{{wd_bin}}/watchdog fetch '/issues/{int(iid)}/file/{r['id']}{'/small' if small else ''}' "
            f"--out {prompt_pieces.protect(issue_file.fetch_out(r['name']))}")


def prompt_rules(iid, rows):
    """`prompt_block` 이 시키는 받기만 여는 허용 규칙(이슈 #20771). 다른 PC 에서는 첨부가 이미 놓여 있어 그 이슈의 첨부 폴더 읽기도 연다."""
    if not rows:
        return []
    return [prompt_pieces.rule(fetch_cmd(iid, r, small)) for r in rows if "\n" not in r["name"] for small in (False, True)] + [f"Read(/{{wd_home}}/files/{int(iid)}/**)"]


def prompt_block(iid, rows):
    """발사 프롬프트의 첨부 절('' 또는 '\\n첨부 파일…\\n'). 첨부 없는 이슈는
    빈 문자열 — 종전 프롬프트와 바이트 동일(전문 등가 테스트가 고정)."""
    if not rows:
        return ""
    pics = {r["id"] for r in rows if (r["name"] or "").rpartition(".")[2].lower() in imgcap.IMAGE_EXTS}
    if pics and imgcap.cap() <= 0:
        pics = set()
    lines = "\n".join(f"- {prompt_label(r)} ({issue_file._size_label(r['bytes'])}) → {fetch_cmd(iid, r, r['id'] in pics)}" for r in rows)
    note = (". 주소가 /small 로 끝나는 그림은 큰 것을 줄인 사본이 온다. 글자가 안 읽히면 /small 을 떼고 원본을 받아 그 부분만 잘라 봐라"
            if pics else "")
    return f'\n첨부 파일(참고자료 — 내려받아 확인하라{note}):\n{lines}\n'


def small_body(conn, iid, fid, **wait):
    """`/file/<fid>/small` 이 낼 바이트 — 줄인 사본, 없으면 원본(`body`). 경계도 `body` 와 같다(그 이슈의 첨부 행이 있을 때만)."""
    data = body(conn, iid, fid, **wait)
    p = imgcap.small(iid, fid) if data is not None else None
    if p:
        try:
            with open(p, "rb") as f:
                return f.read()
        except OSError:
            pass
    return data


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
    var noted=f._notes&&f._notes();                  /* 지금 보내는 파일과 그 설명 — 올라간 것만 지운다 */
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
      var S=window.wdSecret,gate=S&&S.answered(x.status,x.responseText);
      if(gate){                                      /* 비밀값으로 보여 막혔다(이슈 #20765) — 쪽을 갈지 않아 고른 파일과 설명이 칸에 남는다 */
        S.ask(gate,{verb:'붙인다',token:f.elements.token&&f.elements.token.value,n:fd.getAll('file').length}).then(function(how){
          if(how==='allow'){bar.value=0;note.textContent='올리는 중… 0%';x.open('POST',f.action);x.send(fd);return;}
          bar.hidden=true;if(btn)btn.disabled=false;note.textContent=gate.said;
        });
        return;
      }
      if(x.responseURL&&x.responseURL!==f.action){if(window.wdKeep&&!wdKeep.pure.away(x.responseURL)){noted&&noted();wdKeep.done(f);}if(window.wdShare&&new URL(x.responseURL).pathname===new URL(f.action).pathname.replace(/[/]file$/,''))wdShare.sent(f.getAttribute('data-share-at'));location.href=x.responseURL;return;}
      if(noted&&x.status===200)noted([].map.call(new DOMParser().parseFromString(x.responseText,'text/html').querySelectorAll('[data-up]'),function(r){return r.getAttribute('data-up');}));      /* 일부만 올랐다 */
      try{document.open();document.write(x.responseText);document.close();}
      catch(err){location.href=f.action;}
    };
    x.onerror=x.onabort=function(){
      bar.hidden=true;
      if(btn)btn.disabled=false;
      note.textContent='올리지 못했다 — 연결이 끊겼다. 다시 눌러라. 고른 뒤 파일을 고쳤으면 다시 골라라.';
    };
    x.open('POST',f.action);
    x.send(fd);
  });
})();
"""


# 여러 파일 설명 칸(이슈 #1288) — **점진적 향상**이다. 파일을 둘 이상 고르면 한 칸짜리
# 설명(`.fnote-one`)을 끄고 파일마다 칸을 세운다(`.fnote-each`). 끈 칸은 `disabled` 라
# 제출에 안 실리므로 서버(`upload_notes`)는 파일 수와 같은 개수의 값을 받는다. 파일마다의
# 칸은 이름이 없고 `formdata` 때 실린다 — 고른 파일은 화면을 떠나면 사라져, 그 칸의 글은 폼의
# 초안이 아니라 파일 이름마다 기기에 남겼다가 같은 이름의 파일을 다시 고르면 세운다(이슈 #20683). JS 가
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
    var n=i.files?i.files.length:0,K=window.wdKeep,key='file-notes:'+(i.form.getAttribute('data-draft')||'');
    function kept(){var e=K&&K.get(key),v={};if(e)Object.keys(e.v).forEach(function(f){v[f]=e.v[f];});return v;}
    /* 낼 때 부르면 그 순간의 파일과 설명을 쥔 함수를 준다. 그것을 부르면 올라간 파일(`up`, 없으면 모두)의 설명을 지운다 — 안 올린 파일의 것과
       보내는 사이 고친 것은 남는다 */
    i.form._notes=function(){
      var was=kept(),sent=[].map.call(i.files||[],function(f){return f.name;});
      return function(up){
        var v=kept();
        sent.forEach(function(f){if((!up||up.indexOf(f)>=0)&&v[f]===was[f])delete v[f];});
        if(K)K.set(key,v);
      };
    };
    one.hidden=one.disabled=n>1;
    if(n<2)return;
    var old=kept();
    for(var k=0;k<n;k++){
      var t=document.createElement('input');
      t.type='text';t.maxLength=one.maxLength;t.setAttribute('data-file',i.files[k].name);
      t.placeholder=i.files[k].name+' — 설명 (선택)';
      t.value=Object.prototype.hasOwnProperty.call(old,i.files[k].name)?old[i.files[k].name]:one.value;
      box.appendChild(t);
    }
    if(K)K.own(box,true);
    box.oninput=function(){
      if(!K)return;
      var v=kept();                                  /* 앞서 고른 파일의 설명도 남긴다 */
      box.querySelectorAll('input[data-file]').forEach(function(x){var f=x.getAttribute('data-file');if(x.value)v[f]=x.value;else delete v[f];});
      K.own(box,K.set(key,v));
    };
  });
  document.addEventListener('formdata',function(e){
    if(e.target.classList&&e.target.classList.contains('upload-form'))
      e.target.querySelectorAll('.fnote-each input[data-file]').forEach(function(x){e.formData.append('note',x.value);});
  });
  /* 설명 칸(`#fnote-<id>`, 이슈 #20621) — 펴지면 ⋯ 를 닫고 초점을 칸에 둔다. Esc 는 접고 그 행으로 돌아간다.
     펴고 접기 자체는 `:target` 이라 스크립트가 없어도 된다 */
  window.addEventListener('hashchange',function(){
    if(!/^#fnote-\\d+$/.test(location.hash))return;
    var f=document.getElementById(location.hash.slice(1));if(!f)return;
    var m=document.querySelector('details.rowmenu[open]');if(m)m.removeAttribute('open');
    var i=f.querySelector('input[type=text]');if(i)i.focus();
  });
  document.addEventListener('keydown',function(e){
    if(e.key!=='Escape'||e.isComposing||!e.target.closest)return;
    var f=e.target.closest('.att-note');if(!f)return;
    if(!(window._kb0?_kb0.takeEsc(e):!e.defaultPrevented&&(e.preventDefault(),true)))return;    /* 앞 층이 받은 Esc 는 비킨다 */
    location.hash='file'+f.id.slice(6);
    var a=document.querySelector('#file'+f.id.slice(6)+' .att-t');if(a)a.focus();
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
            f'<form action="{ui.url(action)}" method="post" data-draft="file-note:{ui.esc(action)}">' + ui.hidden("token", token)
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
              + f'{ui.ts(r["created"])} · {ui.esc(issue_file._size_label(r["bytes"]))} · '
              f'<a href="{ui.url(href)}" download>{ui.icon("download")} 내려받기</a>'
              + (" · " + note_form(note_action, token, note) if note_action else ""))
    return ('<div class="row-main"><div class="row-name">'
            f'{ui.icon("attach_file")} {ui.esc(note or r["name"])}'
            + (ui.pill("ok", "증적") if evidence else "") + '</div>'
            f'<div class="row-detail">{detail}</div></div>')


FILES_SHOWN = 3     # 새것부터 이만큼 펴고 나머지는 「이전 첨부 N」(이슈 #20621)


def _card_row(token, iid, r, locked):
    """이슈 상세 첨부 칸의 한 행(이슈 #20621 결정 11) — 이름이 곧 내려받기 링크이고 둘째 줄은 원본 파일명(설명이 있을 때), 때,
    크기, 증적 표지다. ⋯ 안은 「설명 고치기」와 「첨부 지우기」(잠긴 팀 첨부는 지우기가 없다). 설명 칸은 행 바로 아래의
    `#fnote-<fid>` 이고 `:target` 으로 펴져 스크립트가 없어도 된다. 회차 증적 상자와 프로젝트 첨부는 `row_main` 을 쓴다."""
    iid, fid = int(iid), int(r["id"])
    note = (r.get("note") or "").strip()
    meta = ((f'{ui.esc(r["name"])} · ' if note else "")
            + f'{ui.ts(r["created"])} · {ui.esc(issue_file._size_label(r["bytes"]))}'
            + (" " + ui.pill("ok", "증적") if r.get("evidence") else ""))
    delete = "" if locked else (
        f'<form action="{ui.base()}/issues/{iid}/file/{fid}/delete" method="post" '
        'onsubmit="return confirm(\'이 첨부를 지울까요? 되돌릴 수 없습니다\')">'
        f'{ui.hidden("token", token)}'
        f'<button type="submit" class="mi danger"{ui.tip("이 첨부 파일을 지운다")}>'
        f'{ui.icon("delete")} 첨부 지우기</button></form>')
    tip = "더 보기 — 설명 고치기" + ("" if locked else ", 첨부 지우기")
    menu = (f'<details class="rowmenu"><summary aria-label="더 보기"{ui.tip(tip)}>{ui.icon("more_horiz")}</summary>'
            f'<div class="rmenu"><a class="mi" href="#fnote-{fid}">{ui.icon("edit_note")} 설명 고치기</a>{delete}</div></details>')
    return (f'<div class="att" id="file{fid}">{ui.icon("attach_file")}'
            f'<a class="att-t" href="{ui.url(f"/issues/{iid}/file/{fid}")}" download>'
            f'<span class="att-n">{ui.esc(note or r["name"])}</span><span class="att-m">{meta}</span></a>{menu}</div>'
            f'<form class="att-note" id="fnote-{fid}" action="{ui.url(f"/issues/{iid}/file/{fid}/note")}" method="post"'
            f' data-draft="file-note:{iid}:{fid}">'
            + ui.hidden("token", token)
            + f'<input type="text" name="note" value="{ui.esc(note)}" maxlength="{tracker.FILE_NOTE_MAX}" '
            'aria-label="첨부 설명" placeholder="무슨 파일인지 한 줄 — 비우면 파일 이름만 보인다">'
            + '<button type="submit" class="btn sm"' + ui.tip("이 첨부의 설명을 저장한다") + '>저장</button>'
            f'<a class="btn sm ghost" href="#file{fid}">닫기</a></form>')


def render_card(token, iid, rows, *, lock=None, alert=""):
    """이슈 상세의 첨부 칸(`#files`, 이슈 #20621 결정 11). 리포트 칸과 달리 **폼이 있다** — 첨부는 사람이 폰·PC 브라우저에서
    올리는 것이라 화면이 입구다. 머리 오른쪽 「올리기」가 폼을 담은 접이이고, 첨부가 없으면 머리와 「올리기」만 선다. 넷째부터는
    「이전 첨부 N」. `alert` 는 칸 맨 위의 알림(`?upfail=1`)이다.

    **증적 표식**(이슈 #354) — `evidence=1` 인 행은 둘째 줄에 알약을 단다. 검증 산출물(테스트·빌드 출력·캡처)과 참고자료를
    가르는 유일한 시각 표식이라, 회차 상자가 이 알약이 없는 행은 아예 안 보여준다(verdict.round_parts).

    `lock` 은 `tracker.team_lock_check` 술어다 — 팀 이슈의 서버에 간 첨부는 지우기가 거절되므로(이슈 #2294 판 C 3.3)
    지우기를 그리지 않는다. None 이면 늘 그린다."""
    form = ('<details class="upw">'
            f'<summary class="btn sm ghost">{ui.icon("add")}올리기</summary>'
            f'<form class="upload-form" data-share-at="file:{int(iid)}" action="{ui.base()}/issues/{int(iid)}/file" '
            f'method="post" enctype="multipart/form-data" data-draft="file-up:{int(iid)}">'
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
            f'{issue_file._size_label(issue_file.MAX_FILE_BYTES)}, 한 번에 {issue_file.MAX_UPLOAD_FILES}개·총 '
            f'{issue_file._size_label(issue_file.MAX_UPLOAD_BYTES)}까지</div>'
            f'</details>')
    items = [_card_row(token, iid, r, bool(lock and lock("issue_file", r["id"]))) for r in rows]
    more = ""
    if items[FILES_SHOWN:]:
        # 안에 폼(지우기·설명)이 있어 `data-fresh-ok` 가 없으면 펴 둔 동안 화면이 스스로 바뀌지 않는다 — 치던 설명은 web/fresh.js 의
        # 고친 값 판정이 붙잡는다. `data-keep-tab` 은 다시 받아도 펴 둔 채이게 한다
        more = ('<details class="ifo" data-keep-tab="att-more" data-fresh-ok><summary><span class="msr x" aria-hidden="true">expand_more</span>'
                f'이전 첨부 {len(items) - FILES_SHOWN}</summary>' + "".join(items[FILES_SHOWN:]) + '</details>')
    return ('<section class="card isec" id="files" aria-labelledby="h-files">' + alert
            + '<div class="ish"><h2 class="card-title" id="h-files">첨부</h2>'
            + (f'<span class="c">{len(items)}</span>' if items else "") + '</div>'
            + form + "".join(items[:FILES_SHOWN]) + more
            + f'<script>{UPLOAD_JS}{NOTE_JS}</script></section>')
