전역 작업/행동 원칙은 ~/.claude/CLAUDE.md 참조 (중복 금지)

## 목적
국토부 실거래가 API + 네이버페이 부동산 호가를 매일 수집해 관심 단지 변동을 Discord 알림하고 `docs/index.html` 대시보드를 자동 갱신하는 파이프라인.

## 실행
venv 없음. 스크립트는 시스템 `python3`(= /opt/anaconda3/bin, 셸 스크립트가 PATH 선두로 설정) 사용.
- `python3 update.py` — 실거래+호가 통합 갱신 → 변동 요약 Discord (`--no-notify`). launchd가 호출하는 메인.
- `python3 monitor.py` — 매매만. `--dry-run`(감지만) / `--no-notify` / `--backfill N`(N개월 과거 채움, 알림 없음)
  / `--lawd 11710[,..]`(그 지역코드만 조회 — 새 단지 추가 후 지역 한정 백필, 저장은 추가만이라 타 지역 유지)
- `python3 quotes_monitor.py` — 호가만. `--dry-run` / `--no-notify` / `--curl`(방식B) / `--headful`(브라우저 창)
- `python3 search.py "경기도 용인시 수지구" [키워드]` — config용 실제 단지명·전용면적 조회
- `python3 naver_lookup.py 이매촌삼성` — 단지의 naver_id 조회
- `python3 order_server.py` — 로컬 대시보드 서버 :8787 + 카드 순서 자동 저장 (또는 `대시보드_열기.command` 더블클릭)
- 호가 방식A(권장) 최초 1회: `python3 -m playwright install chromium`, 필요 시 `python3 naver_playwright.py login`

## 구조
- `update.py` / `monitor.py` / `quotes_monitor.py` — 실거래+호가 통합 / 매매 / 호가 진입점
- `quotes.py` — 호가 순수 도메인 로직(식별·중복제거·NEW/PRICE_DOWN/GONE 감지). test 대상
- `naver_playwright.py`(방식A, Playwright 자동로그인) / `naver_adapter.py`(방식B, curl_cffi 토큰)
- `dashboard.py` — state+quotes → `docs/index.html` (현재 config 단지만 표시)
- `matching.py`(단지 매칭 공유) / `lawd.py`(시군구명→법정동코드) / `sgg_codes.json`(전국 매핑)
- `config.yaml` — 관심 단지(match/areas/naver_id) + `targets`(면적대별 목표가, 도달 시 🎯 알림·강조)
  · `watch`(관심 매물번호 목록, 📌 개별 추적). 매물번호는 대시보드 호가 목록의 펼침 행에 `#번호`로 표시된다.
  · `pyeong`({전용면적: 평}, 공급면적 기준) — 알림·대시보드 표기를 `32평(84㎡)`로. 단지명엔 평형을 넣지 않는다.
  `state.json`(매매)·`quotes_state.json`(호가) 자동 생성·커밋
- `run_quotes.sh`(수집→커밋→푸시) / `sync_quotes.sh`(원격 config 변경 시 호가 동기화) — launchd가 호출

## 테스트
`python3 test_quotes.py` — quotes.py 순수 로직을 네트워크 없이 검증(가격 파싱·재등록·차단 가드·리네임 재연결 등).
`python3 test_update.py` — Discord 요약 로직(세대 단위 diff·평형 라벨·직전 거래 대비·저점 매수가 알림) 검증.
`python3 test_analytics.py` — 밴드·상대가치·매수 기준가(3층 이상 시세·저점·급매선) 검증.
`python3 test_monitor.py` — 등기일·동·거래주체 파싱·병합·재확인 범위 검증.
`python3 backtest_estimate.py` — 자체 추정시세 시제품(지수·층 보정 비교사례) vs 현 시세를 사후 실거래로 검증(구 원자료는 real-estate-planning/research).
`python3 backtest_buy.py --save` — 저점 매수가 워크포워드 도달률 → `buy_backtest.json`(대시보드 '과거 검증' 문구).

## 스케줄러 / 주의·함정
- LaunchAgent 2개: `com.aptmonitor.quotes`(run_quotes.sh, **매일 08:00/14:00/18:00 KST**) / `com.aptmonitor.sync`(sync_quotes.sh, **900초=15분 주기**로 원격 config 변경 감지 시에만 호가 동기화). 확인: `launchctl list | grep aptmonitor`.
  ※ README 7-5의 "오전 9:10" 표기는 stale — 실제는 위 plist 기준.
- 매매(monitor)는 GitHub Actions(클라우드 백업, `.github/workflows/monitor.yml` cron 23/05/09 UTC = 08/14/18 KST)도 돌지만, **호가(quotes)는 로그인 세션이 필요해 로컬 Mac에서만** 수집.
- `naver.trade_types`에 `B1`(전세)을 넣으면 전세 호가도 수집된다. 대시보드는 `SALE_Q`/`JEONSE_Q`로
  **매매·전세를 분리**해 쓴다(최저호가·차트·수급은 매매만, 전세는 전세가율 계산에만 사용).
- 카드 지표는 모두 **단지×면적대** 단위로 계산한다(단지 단위로 묶으면 다른 평형 가격이 섞여 갭·최저호가가 왜곡됨).
  매매 카드는 **호가 카드처럼 단지당 1장**: 대표가(가장 최근 계약 평형) + '평형별 최근 실거래' 한 줄 + 평형별 💡저점 줄.
  계산은 `unitStats`(평형별), 조립은 `dealCardHtml`. 평형 이름(`.uchip`) 클릭 → 그 평형만 차트·내역.
  핵심 줄만 보이고 나머지는 `.more`(접힘) — `.more-toggle`/`toggleAllDeals`로 펼침(선택·스크롤과 분리).
  거래 내역·현재 호가 목록 모두 단지·평형(`pyKeyOf`: '32평', 매핑 없으면 '84㎡', `fillPyeongSelect`) 필터 + 정렬
  (`deal_sort`/`quote_sort` localStorage). 호가 목록은 **SALE_Q(매매)만** — 전세가 섞이지 않게.
- 호가는 **네이버 비공식 API**(ToS 회색지대) — 하루 1회 수준으로만. **과거 백필 불가**(수집 시작일부터 스냅샷만 축적). 로그인 세션은 `.naver_profile`에 저장. 방식B는 `naver_curl.txt` 토큰이 ~3시간 만료.
- 세션만료/차단 방어: 전체 0건이면 `BLOCKED_SUSPECT`로 저장 스킵(기존 보존), 부분 0건은 `EMPTY_SUSPECT`로 해당 단지 GONE 판정만 스킵. GONE은 연속 2회 미관측(2일 디바운스) 후 확정.
  차단 시 quotes_monitor는 **종료코드 2** + `quotes_state.last_attempt/last_error` 기록 → Discord 요약 상단 ⚠·대시보드 배너에 원인 표시('변동 없음'으로 묻히지 않게).
- ⛔ **2026-12-23 18시부터 호가 수집 중단**: `new.land.naver.com/complexes/{id}`가 `fin.land.naver.com`으로 리다이렉트된 뒤
  자동화 브라우저는 404로 끝남(페이지가 telemetry로 `NAVIGATOR_WEB_DRIVER` 신호 전송). 옛 `/api/articles/complex/` 요청이 안 생겨 토큰 캡처 실패.
  봇 탐지 우회(stealth 등)로 고치지 않는다. 마지막 정상 호가 = 2026-12-23 14:00(활성 609건).
  → 2026-12-28 `config.yaml naver.enabled: false`로 **호가 수집 꺼 둠**: update.py는 quotes_monitor를 아예 안 띄우고 Discord에 ℹ 안내,
  quotes_monitor 단독 실행(sync_quotes.sh 포함)은 네이버 호출 없이 기존 호가로 대시보드만 렌더, 대시보드는 'ℹ 호가 수집 꺼짐' 배너.
  대시보드 YAML 내보내기도 `enabled: false`를 보존한다. 다시 켜려면 `true`(또는 줄 삭제).
- `config.yaml`의 `match`는 **실제 등록 단지명과 정확 일치** 필요(예: `이매촌(삼성)` — 괄호까지). `areas`는 실제 존재하는 전용면적 정수.
- data.go.kr는 기본 curl/스크립트 User-Agent 차단 → 코드가 브라우저 UA로 호출.
- 등기일(`rgst_date`)·동(`apt_dong`)·매수/매도자(`buyer_gbn`/`sler_gbn`): 국토부는 **등기 뒤에야** 동·등기일을 공개(계약→등기 중앙 82일, 98%가 120일 안).
  그래서 monitor.py가 **하루 한 번 최근 9개월**(`options.reg_refresh_months`)을 다시 받아 기존 거래에 채우고 `state.reg_checked`에 확인 범위를 남긴다.
  대시보드는 확인 범위 밖·미확인 거래를 '미등기'로 표시하지 않는다. 해제 거래에는 등기일을 넣지 않는다(해제 후 같은 조건 재신고분의 등기일이 섞임).
- 국토부 **전월세** 실거래(RTMSDataSvcAptRent, 2026-12-16 활용 승인): 키 `APTRENT_API_KEY`(없으면 `MOLIT_API_KEY` — 현재 같은 키라 Actions도 동작).
  monitor.py가 `state.rents['지역|YYYYMM']`에 **달 단위 교체** 저장(동·해제 정보가 없어 ID 중복제거 불가). 보관 13개월(`options.rent_months`),
  최근 2개월만 매번 재조회, 옛 달은 한 번만, 매칭 규칙이 바뀌면(`rents_sig`) 전부 다시. 실패한 달은 기존 값 유지 — 매매 저장은 막지 않음.
  대시보드 🔑 **실거래 전세가율** = 신규 전세(월세 0·3층↑) 보증금 중앙값 ÷ 매매 시세(`analytics.jeonse_stats`). 갱신 계약은 5% 상한이라 제외,
  6개월 3건 미만이면 1년, 그래도 부족하면 표시 안 함. 기존 호가 기반 줄은 '호가 전세가율'로 이름을 바꿔 구분.
  (2026-12-16 안정성 점검: 5개 지역×4개월 페이지네이션 누락 0, 같은 달 재조회 동일, 응답 0.4~1.7초, 첫 동기화 65개월 53초·이후 10개월 7초)
- git push 인증은 `.env`의 `GITHUB_TOKEN`을 extraheader로 주입(리모트 URL/.git/config에 토큰 안 남김). 키: `.env`(MOLIT_API_KEY, DISCORD_WEBHOOK_URL, GITHUB_TOKEN, NAVER_AUTH/COOKIE).
- run_quotes ↔ sync_quotes 는 `logs/.run.lock` 으로 상호배제(동일 .naver_profile/Chromium·push 경쟁 방지).
- Discord 호가 알림은 **세대(unit_key=동·층·향·면적) 단위**: 같은 집을 여러 중개사가 올린 중복(활성의 ~59%)과
  광고 갱신 재등록(`relist_of`)은 신규/내려감으로 보지 않는다. 인하·인상은 실제 가격 수정으로 세대 최저가가 바뀔 때만.
  📌 watch만 매물번호 단위. (2026-11-11 실측: 기존 방식 94건 → 세대 기준 4건)
- 대시보드 📦 수급(재고개월)도 **세대 기준**(`homeKey`): 동·층·향·면적이 같으면 같은 집, 단 층이 '저/중/고'로
  모호하면 가격까지 같아야 같은 집(모호층 묶음은 48%가 가격이 달라 다른 집이 섞임 — 숫자층은 9%).
  네이버 `same_addr_cnt`는 전세·월세까지 세는 듯해 묶음 크기와 19/55만 일치 → 쓰지 않는다.
  (2026-12-09 실측: 활성 매매 478건 → 197세대, 파크리오 181건 → 87세대)
- 호가는 단지를 이름으로 구분하므로, 단지명 변경 시 `quotes.retag_quotes`가 레코드의 `naver_id`로 새 이름에
  재연결한다(수집 전 실행). 이게 없으면 내려간 매물 이력이 prune에서 삭제된다(당시 3,146건 중 2,953건).
- 매수 기준가(`analytics.buy_levels`): 시세 = **3층 이상** 최근 90일 실거래 중앙값(2건 미만이면 3층↑ 최근 3건,
  `basis=last3`로 표시), 🎯 저점 = 시세 −5%(사용자 지정), 🔥 급매선 = 밴드 하단 비율(최소 −7.2%).
  1~2층은 원래 5~10% 싸서 기준·비교·알림 모두 제외(호가 층 '저'도 제외, '중'·'고'는 포함). 수동 `targets`가 있으면 우선.
  실측(2026-12-08, 7단지 752건): 3개월 내 도달 22% — 내린 장 65% / 오른 장 9%. **예측 아님, 기준선.**
  📉 저점 이하 실거래(3층↑)는 직전 기준(이번 거래 반영 전)과 비교 — 시장 약세 신호 후보.
