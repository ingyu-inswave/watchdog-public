# 회의록·화자 식별 트랙 (`/meetings`)

> watchdog 안의 별 도메인(감시·복구와 무관). 폰에서 **녹음만 하면** 화자 실명이 붙은
> 회의록이 관제소에 생기는 파이프라인. 본체 인덱스는 [`CLAUDE.md`](../../CLAUDE.md) 구성요소 표.
> 이 트랙은 meetings 플러그인(`plugins/meetings/`)에 산다 — 아래 표의 경로는 이 디렉터리 기준이고,
> 유닛 템플릿(`systemd/*.in`)도 이 디렉터리 안이다. 배포 스크립트(`bin/deploy-console`)와 유닛 도구(`bin/units`)만 관제소 루트 기준이다.

## 흐름

```
[폰 녹음]  ──5분 timer(stt-audio-ingest)──▶ 새 m4a 발견(✅ 없음·mtime 3분~2일
                                            ·**이름 붙인 파일만**)
              ssh ls → scp pull(+폰 파일명 ✅ 마킹) → turbo 전사
              → 파일명 분기: 사용자 접미사 끝 단어 '메모' → /memos/upload (음성
                메모 트랙 — spec 2026-08-14-voice-memo-track-design.md)
                / 그 외(기본) → /meetings/upload
[폰 STT txt 공유(백업 경로)] ──Syncthing──▶ ~/stt-inbox ──stt-ingest──▶ /meetings/upload
                                                                    │
   upload → 회의 디렉터리 생성 → 정리 세션 발사(claude -p --model opus, cwd=~/git/EdgeSquare)
                                                                    │
   step 0  bin/spk-identify <mid>   → speakers.json (화자별 name·turns·clips·emb)
   step 1  meeting-notes 정리 규칙 + 용어집 적용 → notes.md (참석자·발언 귀속)
   step 2  meta.json status=완료 + subject(한 줄 주제)
   step 3  알림 줄(프롬프트 조각 — 기본 bin/notify, home 은 phone-say · 익명 화자 있으면 "N명 — 듣고 이름 등록")
```

## 구성요소

| 파일 | 책임 |
|---|---|
| `meetings.py` | 저장·업로드·정리 세션 발사·화자 카드·명명/정정·용어 교정·목록 마킹 |
| `spk/diarize.py` | 로컬 diarization: silero VAD + ECAPA 3s/1.5s 윈도 + 응집 클러스터링(거리 0.7) |
| `spk/identify.py` | 음성 resolver·폰 pull(+✅)·병합 감지·갤러리 매칭(0.80)·speakers.json·매칭 로그. 원본을 못 찾으면 기존 `speakers.json` 이 `ok` 일 때 그대로 둔다(아래 「보존 기간」) |
| `spk/transcribe.py` | faster-whisper `large-v3-turbo` 전사 → 삼성 STT 형식(`MM:SS` 블록) |
| `spk/audio_ingest.py` | 녹음 자동 수거(후보 판정 4중 가드 → pull → 전사 → upload) + 보존 기간 정리(`prune_local`·`prune_phone`) |
| `bin/spk-identify` | 화자 식별 진입점 — **어떤 실패에도 exit 0**(회의록 정리를 막지 않는다) |
| `bin/stt-audio-ingest`·`systemd/stt-audio-ingest.*.in` | 음성 자동 인제스트(5분 timer) |
| `bin/stt-ingest`·`systemd/stt-ingest.*.in` | txt 백업 경로(Syncthing 수신분) |

상태 파일(전부 타워 로컬, git 밖): `~/.watchdog/speaker-gallery.json`(음성지문) ·
`~/.watchdog/stt-glossary.tsv`(사용자 확정 교정 쌍) · `~/.watchdog/speaker-match-log.jsonl`
(갭 재측정 원자료) · `~/.watchdog/spk-{cache,audio-inbox}/`(변환 wav·수거 음성) ·
`~/.watchdog/stt-audio-{seen,skipped}`(처리 완료 stem · 제외하고 넘긴 stem) ·
`~/.watchdog/stt-audio-attempts.json`(stem → 전사 시도 횟수 — 순서·알림 전용).

## 보존 기간 — 원본은 7일 뒤 지운다

원본 음성은 생체정보라(「함정」) 오래 들고 있지 않는다(이슈 #1946). 수거기(`stt-audio-ingest`)가 주기마다
보존 기간 `RETENTION_DAYS`(기본 7일)가 지난 것을 지우고 `stt-audio-ingest.log` 에 `보존 정리(<사유>)` 로
한 줄씩 남긴다. 기준 시각은 **회의 업로드 시각(mid 앞부분 `YYYYMMDD-HHMMSS`)** 이다 — 폰 파일 mtime 은
녹음 시각이고, inbox 파일 mtime 은 pull 시각이다.

| 지우는 것 | 조건 |
|---|---|
| inbox 음성·전사 txt | 짝 회의(meta `orig_name`·`title` stem)가 모두 완료이고 가장 늦은 업로드가 기간을 넘겼다 |
| `spk-cache/<mid>.wav` | 그 회의가 완료+기간 경과, 또는 회의가 지워졌다 |
| 짝 없는 inbox 파일(음성 메모·지운 회의) | `stt-audio-seen` 에 있고 pull 시각이 기간을 넘겼다. **seen 에 없으면 미처리 녹음이라 남긴다** |
| 폰의 ✅ 원본 | 짝 회의 기준은 inbox 와 같다. 짝이 없으면 seen 에 있고 녹음 시각이 기간+소급 상한(2일)을 넘겼다. ✅ 없는 폰 녹음은 손대지 않는다 |

정리 중인 회의(완료 전), 메타가 깨진 회의의 캐시, 업로드 시각을 못 읽는 회의는 남긴다 — 모르면 안 지운다.
짝 판정을 믿을 수 없으면 짝 없는 파일(타워·폰) 정리를 통째로 끈다. 메타를 못 읽는 회의가 하나라도 있거나(그
회의의 음성이 짝 없음으로 보여 완료 여부와 무관하게 지워진다) 회의가 0건인데 처리 완료 기록이 있을 때(회의 폴더
경로가 어긋났다)다. 막히고 풀릴 때 로그에 한 줄씩 남는다 — `짝 없는 파일은 남긴다` 줄이 보이면 메타가 깨진
회의를 고치거나 치워야 메모 음성 정리가 다시 돈다. 폰은 지운 파일 이름을 되받아 그 이름만 기록한다.
회의 디렉터리 안의 임베딩(`speakers.json` 의 `emb`)과 청취 클립(`spkclip*.wav`)은 지우지 않는다. 회의록 화면,
화자 이름 등록·정정, 용어 교정은 그것만 쓴다. 원본이 필요한 것은 🔁 재정리(0단계 `spk-identify`)뿐이고,
재정리 39회는 모두 업로드 뒤 하루 안이었다(2026-11-19 `ops.log` 실측, 가장 늦은 것 22.7시간).

**원본이 지워진 뒤 재정리가 오면** `spk-identify` 는 기존 `speakers.json` 이 `ok` 이면 덮지 않고
`spk-identify.log` 에 `원본 없음 — 기존 speakers.json(ok) 유지` 한 줄만 남긴다. 정리 세션은 그 화자 정보로
notes.md 를 다시 쓴다. 기존 것이 없거나 `ok` 가 아닐 때만 종전처럼 `no-audio` 를 쓴다. 이 순서가 거꾸로면
손으로 붙인 실명이 재정리 한 번에 사라진다(11-19 기준 85건 중 81건이 실명 있음).

기간은 env `SPK_AUDIO_RETENTION_DAYS` > site.toml `[plugins.meetings] audio_retention_days` > 7 순으로 정하고,
0 이하면 정리를 끈다. 폰 정리는 폰에 닿은 주기에만 돌고, 타워 쪽 정리는 폰 접속과 무관하게 돈다.

## 파일명 규칙 — 이름을 붙여야 올라간다

폰 녹음기·통화 녹음이 자동으로 붙이는 이름(`음성 260814_101239` ·
`통화 최전근 수석_260727_144820`)은 **동기화 대상이 아니다**(2026-08-15 사용자
결정, 관제소 이슈 #40). 자동 생성부는 `[통화|음성] … YYMMDD_HHMMSS` 이고, **그
뒤에 사용자가 붙인 접미사**가 있어야 수거·전사·업로드가 돈다. 날짜는 **6자리와
8자리(`20260916_160338`) 둘 다** 자동 생성부로 읽는다 — 앱에 따라 형식이 다르고
한 폰에 섞여 있다(2026-09-17 실측). 8자리를 모르면 그 파일명이 '자동 패턴 아님'
이 되어 **이름을 안 붙인 녹음까지 통과**한다(이슈 #644).

| 폰 파일명 | 판정 |
|---|---|
| `음성 260814_101239.m4a` | 제외 — 접미사 없음(실측: 31분 전사 → 제목이 `260814_101239` 인 회의록) |
| `음성 260814_081918.m4a` | 제외 — 실수로 켠 무음 8초. 5분마다 알림만 반복했다 |
| `통화 녹음 김도현 프로_250709_105434.m4a` | 제외 — 상대 이름은 자동 생성부다 |
| `음성 260605_103150_본부장님논의.m4a` | 회의록 |
| `음성 260814_201819_메모.m4a` | 메모(`_`·공백·`-` 어느 구분자든 접미사로 읽는다) |
| `음성 260814_101239 (1).m4a` | 제외 — 복사본 꼬리는 사람이 지은 이름이 아니다 |
| `본부장님논의 음성 260605_103150.m4a` | 제외 — **이름은 시각 뒤에** 붙여야 한다 |
| `팀회의.m4a` | 회의록 — 자동 패턴이 아니면 통째로 사용자 이름이다 |
| `음성 20260916_160338_IM뱅크구성도.m4a` | 회의록 — 8자리 날짜도 자동 생성부다 |
| `음성 20260917_150355.m4a` | 제외 — 8자리여도 접미사가 없으면 실수 녹음 |
| `팀회의_20260917_150000.m4a` | 제외 — 시각 **앞**의 이름은 안 센다. 8자리는 손으로 짓기 쉬워 특히 걸린다 |

제외는 **조용하다**(폰 알림 없음 — 실수 녹음까지 울리는 게 없애려던 소음이다).
대신 `~/.watchdog/stt-audio-ingest.log` 에 사유와 함께 stem 당 한 줄이 남는다.

**이름은 이틀 안에 붙여야 한다.** 폰에서 이름을 고쳐 붙이면 stem 이 달라져 다음
주기(5분)에 수거되지만, `mv` 는 mtime 을 보존하므로 소급 상한(`MAX_AGE`, 2일)을
넘긴 녹음은 되살아나지 않는다. 상한을 이름 있는 파일에만 푸는 안은 접었다 —
폰에 이름 붙은 과거 녹음이 28건(몇 시간짜리 포함) 쌓여 있어 한 주기에 쏟아진다.
대신 그 경우도 로그에 `소급 상한(2일) 초과` 로 남으므로 "왜 안 올라왔지"에 답이
된다. 정말 필요하면 폰에서 그 파일만 복사해 mtime 을 새로 만들면 된다.

판정 함수는 `spk/audio_ingest.py` 의 `user_suffix`·`is_named` 한 벌이다.

설계·측정 근거: `specs/2026-08-10-{meetings-track,speaker-id-integration}-design.md` ·
`evidence/2026-08-10-speaker-id-pilot/REPORT.md` · `evidence/2026-08-11-whisper-ab/`.

## 일련번호

화면에는 회의록 번호를 `M<no>` 로 적는다. 정본은 각 회의록 `meta.json` 의 정수 `no` 이다.
번호는 `meetings._next_no()` 가 `MEETINGS_DIR/.seq` 파일을 잠가 가며 내주고, 지운 회의록의
번호는 다시 쓰지 않는다. 어딘가 적어 둔 `M48` 이 나중에 다른 회의를 가리키면 안 되기 때문이다.
번호가 없던 시절의 회의록에 번호를 매기던 기동 소급은 지웠다(결정 947.30 — 라이브 회의록이 모두 번호를 가졌다).
업로드 때 `.seq` 를 열거나 잠그지 못해 발번이 실패하면(권한, 디스크) 녹취를 잃지 않도록 번호 없이 저장한다. 그 한 건은 화면에 번호 없이 뜨고 번호로 찾아갈 수 없다. 내용이 깨진 `.seq` 는 실패가 아니다. 0 으로 읽고 메타의 최대값에서 잇는다.
번호로 회의록을 여는 길은 `/go?q=m<no>` 이다(이슈 #835).

## 목록 거르기 칸

목록 맨 위에 공용 거르기 칸이 선다(이슈 #20007 판 4, `ui.filter_box("회의 제목·날짜", "회의록")`). 보이는 이름, 파일명 제목,
회의 번호(`M98`), 날짜로 걸린다. 날짜는 `2026-12-03` 말고도 「12월 3일」·「12/3」·「12-3」 꼴을 받는다. 참석자와 본문은 보지 않는다.
칸이 STT 업로드 카드 위인 까닭은 그 카드가 거르는 동안 접히기 때문이다 — 아래에 두면 첫 글자에 칸이 위로 튄다.
회의록이 하나도 없으면 칸을 그리지 않는다.

## 함정

- **`spk/*` 는 venv 전용**(`~/.watchdog/spk-venv` — numpy·torch). 상주 콘솔은 stdlib 전용이라
  import 금지 — 별 프로세스로 호출한다. 그래서 `meetings._gallery_add/_remove` 가
  `spk.identify.register` 의 가중평균 로직을 numpy 없이 복제한다(의미 SOT 는 identify).
- **자동 발사 세션은 `claude -p`(mode=once)** — 인터랙티브는 작업을 끝내도 입력 대기로
  영원히 남아 tmux 세션이 누적된다(실측 7개). 모델은 `--model opus` 지정.
- **원본 음성·voiceprint 는 생체정보** — 외부 API·업로드 금지, 타워 로컬에만.
- **오디오 로드는 soundfile**(`torchaudio.load` 는 torchcodec 요구). **scp 원격 경로는
  쿼팅 금지**(OpenSSH 9+ SFTP 모드가 따옴표를 경로 문자로 취급) — 반대로 `ssh` 원격
  명령은 `shlex.quote` 필수.
- **임계는 두 종류**: 세그먼트 단위 0.705(파일럿 EER) ≠ 클러스터 평균 0.80(운영 매칭).
  혼용 금지. 병합 의심 클러스터는 갤러리 등록 거부(오염 방지).
- **txt 백업 경로와 음성 경로는 중복을 모른다** — 같은 회의를 양쪽으로 넣으면 회의록이
  두 건 생긴다(✅ 붙은 녹음은 txt 공유 불필요).
- **폰 Termux sshd 가 죽으면** 인제스트·pull 이 조용히 건너뛴다(다음 주기 재시도).
- **긴 녹음은 전사 타임아웃을 넘길 수 있고, 넘기면 진도가 하나도 안 남는다.**
  `.txt` 캐시는 전사가 끝나야 생기므로 SIGTERM 은 처음부터 다시 돌게 만든다
  (2026-09-17: 2시간 33분 녹음이 45min 상한에 걸려 21시간을 돌았다 — 그 녹음의
  실제 전사 시간은 **73분**이었다. 이슈 #644). 상한은 3h 로 올렸다. **RTF 는
  상수가 아니다** — 같은 모델로 0.324(4620초 음원)와 0.479(9176초, 부하 경합)가
  나왔고, 유닛이 오래 달고 있던 벤치값 0.26 으로 상한을 잡은 게 사고의 시작이다.
  더 중요한 건 `run()` 이 목록을 순서대로 돈다는 점이다 — 앞 건이 죽으면 뒤 파일은
  후보 판정조차 못 받는다. 그래서 되풀이 실패는 `candidates(attempts=…)` 로 뒤로
  밀고, `ATTEMPT_ALERT_AT` 회째에 폰으로 한 번 알린다(시도 기록은 게이트가 아니다 —
  게이트로 쓰면 되살릴 수 없는 회의가 조용히 버려진다).

## 운영

```bash
systemctl --user status stt-audio-ingest.timer      # 자동 수거 가동 확인
tail -f ~/.watchdog/stt-audio-ingest.log            # 수거·전사·업로드·보존 정리 로그
grep '보존 정리' ~/.watchdog/stt-audio-ingest.log    # 보존 기간으로 지운 파일(타워·폰)
tail -f ~/.watchdog/spk-identify.log                # 화자 식별 로그
plugins/meetings/bin/spk-identify <meeting-id>   # 수동 재식별(관제소 디렉터리에서)
```

반영은 **`bin/deploy-console`** 로(손 cp 금지 — 상주 사본은 배포 자리, `docs/deploy.md` 「관제소 디렉터리와 배포 자리」).

**단 이 트랙의 파이썬 코드는 상주 사본을 안 쓴다** — `bin/stt-audio-ingest` 가
저장소의 관제소 디렉터리 아래 `plugins/meetings` 에서 직접 돌므로 머지하면 바로 효력이다. 반대로
`systemd/*.in` 의 유닛 템플릿은 **사람이 `bin/units install --yes` 로 깔아야** 한다(설치 위치가
`~/.config/systemd/user/` 소유다, 결정 1049.7). 유닛을 고쳤으면:

```bash
WATCHDOG_PLUGIN_PATH=../watchdog-personal python3 bin/units install --yes   # 관제소 디렉터리에서(계획은 --yes 없이)
systemctl --user show stt-audio-ingest.service \
  -p TimeoutStartUSec -p MemoryMax -p MemorySwapMax      # 실효값 확인
```

빠뜨리면 저장소만 고쳐 놓고 운영은 옛 값으로 도는데, `bin/deploy-console` 이
렌더 결과와 설치본을 대조해(`bin/units check`) **실패**로 세우므로 거기서 걸린다.
