# 🏠 아파트 실거래가 자동 모니터링

국토교통부 **아파트 매매 실거래가 상세 자료** API(`RTMSDataSvcAptTradeDev`)로
관심 단지의 신규 거래를 매일 감지해 **Discord 알림**을 보내고,
`state.json`에 누적 기록하며 **대시보드**(`docs/index.html`)를 자동 갱신합니다.

## 동작 방식

1. 매일 **08:00 / 14:00 / 18:00 KST** 로컬 Mac(launchd)이 `update.py`로 실거래+호가를 함께 갱신
   (GitHub Actions는 Mac이 꺼졌을 때를 대비한 실거래 클라우드 백업, 신고 지연 대비 **이번 달 + 지난달** 조회)
2. `config.yaml`의 관심 단지와 매칭 후 `state.json`/`quotes_state.json`과 비교해 **변동만** 감지
3. 변동 발견 시 Discord 알림 — 실거래 신규/해제, 호가 신규/인하/인상/내려감을 **한 건으로 요약**
4. 갱신된 `state.json`과 공개 실거래 대시보드만 자동 커밋

> **최초 실행** 시에는 기존 데이터 전체를 기준선으로 저장만 하고 알림은 보내지 않습니다
> (알림 폭탄 방지). 이후 실행부터 새로 등록된 변동만 알립니다.

## 1. 설치 및 로컬 실행

```bash
pip install -r requirements.txt
cp .env.example .env   # .env에 인증키 입력
python update.py               # 실거래+호가 갱신 → 변동 요약 Discord 전송
python monitor.py              # 실거래만 실행
python monitor.py --dry-run    # 저장 없이 감지 결과만 확인
```

`.env` 파일:

```
MOLIT_API_KEY=공공데이터포털_일반인증키(Decoding)
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...
GITHUB_TOKEN=ghp_...           # 로컬 스크립트가 git push 인증에 사용
```

## 2. 관심 단지 설정 (config.yaml)

```yaml
complexes:
  - name: 송도더샵 (전용 84)
    region: 인천 연수구      # 시군구명 → 법정동코드 5자리 자동 변환
    match: ["송도더샵"]      # 단지명 부분일치 키워드 (생략 시 name 사용)
    areas: [84]              # 전용면적 ㎡ 정수 대역. 생략하면 전체 면적
    pyeong: {84: 34}         # (선택) 평형 표기 → 알림·대시보드에 '34평(84㎡)'
```

- `pyeong`을 넣으면 같은 단지의 여러 평형이 알림·대시보드에서 `24평(59㎡)` / `32평(84㎡)`처럼 구분됩니다.
  평형은 네이버 단지정보의 **공급면적** 기준으로 적고, **단지명(`name`)에는 평형을 넣지 마세요**(어긋나기 쉬움).

- `region`은 `인천 연수구`, `인천광역시 연수구`, `성남시 분당구` 등 자연스러운 표기 모두 인식합니다.
  전국 시군구 매핑은 [sgg_codes.json](sgg_codes.json)에 내장되어 있습니다(행정표준코드관리시스템 기준).
- 같은 이름의 시군구가 여러 곳이면(예: 고성군) 시도명을 포함해 쓰거나 `lawd_cd`를 직접 지정하세요.
- ⚠ **`match`는 실제 등록 단지명과 정확히 일치**해야 합니다. 예: `이매삼성`(❌) → 실제 등록명은
  `이매촌(삼성)`(✅). 괄호·'촌' 같은 글자까지 포함해야 매칭됩니다.
- ⚠ **`areas`는 실제 존재하는 전용면적**이어야 합니다. 같은 평형이라도 전용면적은 단지마다 다릅니다.

### 단지명·전용면적 확인 (search.py)

`match`/`areas`를 정확히 적기 어려우면, 실제 API에 등록된 단지명·전용면적을 조회하세요:

```bash
python search.py "경기도 용인시 수지구"            # 그 지역 전체 단지(최근 6개월)
python search.py "경기도 용인시 수지구" 수지삼성     # 키워드 포함 단지만
python search.py 41135 이매촌 --months 12          # 코드 직접 지정 + 기간 지정
```

출력된 단지명을 `match`에, 원하는 전용면적 정수를 `areas`에 그대로 적으면 됩니다.

> **대시보드는 항상 현재 config의 단지만 보여줍니다.** 관심단지에서 뺀 단지의 기록은
> 다음 실행 때 자동으로 정리되어 현황판에서 사라집니다. 매칭이 0건인 단지는 대시보드 상단에
> 노란 경고 배너로 표시되니, 그때 `match`/`areas`를 점검하세요.

## 3. (선택) Discord 웹훅 발급법

> Discord 알림이 필요 없으면 이 섹션은 건너뛰어도 됩니다.
> `DISCORD_WEBHOOK_URL`을 설정하지 않으면 알림 없이 기록·대시보드 갱신만 수행합니다.

1. Discord에서 알림을 받을 **채널** 선택 → **채널 설정(톱니) → 연동(Integrations) → 웹후크**
2. **새 웹후크** 생성 → 이름 지정 → **웹후크 URL 복사**
3. 복사한 URL을 `.env`의 `DISCORD_WEBHOOK_URL`에 넣습니다
   ```
   DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/<id>/<token>
   ```

> 알림은 로컬 Mac이 `update.py`를 실행할 때 전송되므로, `.env`(로컬)에만 넣으면 됩니다.

## 4. GitHub Actions 자동 실행 설정

1. 이 폴더를 GitHub 저장소로 푸시
2. 저장소 **Settings → Secrets and variables → Actions → New repository secret**에서 등록:

   | Secret 이름 | 값 | 필수 |
   |---|---|---|
   | `MOLIT_API_KEY` | 공공데이터포털 일반 인증키(Decoding) | ✅ |

   > GitHub Actions는 **실거래 데이터의 클라우드 백업**(Mac이 꺼졌을 때 대비)이라 Discord 알림은 보내지 않습니다.
   > 알림은 로컬 Mac의 `update.py`가 담당합니다.

3. **Actions 탭**에서 워크플로를 한 번 수동 실행(`Run workflow`)해 기준선을 만들어 두면 좋습니다
4. 이후 매일 **08:00 / 14:00 / 18:00 KST** 자동 실행됩니다
   - 시간 변경: [.github/workflows/monitor.yml](.github/workflows/monitor.yml)의 `cron` 수정 (UTC 기준, KST−9시간)
   - GitHub Actions 무료 플랜 특성상 수분~수십분 지연될 수 있습니다

## 5. 대시보드

실행할 때마다 [docs/index.html](docs/index.html)이 갱신됩니다.

- **로컬**: 파일을 브라우저로 열면 끝 (외부 라이브러리/CDN 불필요)
- **웹에서 보기**: 저장소 **Settings → Pages → Branch: `main`, 폴더 `/docs`** 로 설정하면
  `https://<아이디>.github.io/<저장소>/` 에서 항상 최신 대시보드를 볼 수 있습니다

### 📊 대시보드 탭

- 단지별 요약 카드 1장(호가 카드와 같은 방식) — 평소엔 **핵심만**(대표 실거래가·등락, 평형별 최근 실거래,
  최저호가, 🎯 저점 상태) 보이고 **▾ 자세히 보기**로 평단가·시세·수급·변동범위를 펼칩니다(**모두 펼치기** 버튼도 있음).
  카드를 누르면 단지 전체, 카드 안 평형 이름을 누르면 그 평형만 차트·거래 내역으로(다시 누르면 해제)
- 💡 **매수 기준가** — 3층 이상 실거래 시세(최근 90일 중앙값) 기준 🎯 **저점 매수가(시세 −5%)**·🔥 **급매선**과
  현재 3층 이상 최저호가를 비교. 저점 이하 매물이 새로 나오거나 값을 내리면 Discord로 알림(1~2층 제외).
  **예측이 아니라 기준선**입니다 — 과거 검증상 3개월 안에 저점 이하 체결이 나온 비율은 22%
  (내린 장 65% / 오른 장 9%). `python3 backtest_buy.py --save`로 다시 검증하면 대시보드 문구가 갱신됩니다.
- 가격 추이 차트 (단지·평형 선택)
- 거래 내역 — **단지 · 평형** 필터와 **정렬(최신순 / 평형별 묶음 / 단지별 묶음 / 금액순)**을 고를 수 있고
  (정렬 선택은 브라우저에 기억), 해제 거래는 취소선으로 표시됩니다

### ⚙️ 단지 관리 탭

대시보드에서 직접 관심 단지를 추가·수정·삭제하고 GitHub에 저장할 수 있습니다.

1. 표에서 단지를 편집 (지역명 입력 시 법정동코드가 즉시 변환되어 표시됨)
2. 저장소 소유자/이름(github.io 주소로 열면 자동 입력)과 **GitHub 토큰**(repo·workflow 권한)을 입력
3. **"💾 저장하고 지금 실행 ▶"** 클릭 → config.yaml 커밋 + 모니터링 실행이 한 번에 됩니다
4. **2~3분 후 페이지를 새로고침**(Shift+새로고침)하면 현황판에 반영됩니다

> ⚠ **"저장만"으로는 현황판이 바뀌지 않습니다.** config 저장은 설정만 바꿀 뿐이고,
> 실제 데이터 조회·집계(모니터링 실행)가 돌아야 대시보드가 갱신됩니다. 그래서
> **"저장하고 지금 실행"** 버튼 하나로 둘 다 처리하도록 만들었습니다.

토큰 없이 쓰려면 **"📋 YAML 복사"** 후 **"✏️ GitHub에서 직접 편집"**으로 붙여넣고,
Actions 탭에서 워크플로를 수동 실행하세요.
⚠ 토큰은 브라우저(localStorage)에만 저장됩니다. 공용 PC에서는 입력하지 마세요.

## 6. 과거 데이터 백필 (한 번에 채워넣기)

기준선 이전의 과거 거래를 차트에 채우고 싶을 때:

- **GitHub에서**: Actions 탭 → **"과거 데이터 백필"** → Run workflow → 개월 수 입력(예: 24) → Run
- **로컬에서**: `python monitor.py --backfill 24`
- **새 단지 하나만 추가했을 때**: `python monitor.py --backfill 60 --no-notify --lawd 11710`
  (`--lawd`로 그 지역 법정동코드만 조회 — 전체 백필 ~25분 → 수 분. 다른 지역 기록은 그대로 유지)

백필은 알림 없이 기록만 추가하며, 여러 번 실행해도 중복 저장되지 않습니다.

## 7. 공개 실거래와 로컬 호가

GitHub Pages에는 실거래만 표시한다. 로컬에서는 `python3 order_server.py`로 서버를 시작하고
http://localhost:8787/ 의 호가 탭을 연다. 네이버 자동 수집은 꺼 두며 아래 개별 매물은 마지막 수집일 기준이다.
개별 매물번호를 공개 config.yaml의 watch에 넣지 않는다.

### 최초 이전 및 복구

1. 이전 버전에서 업데이트하기 전 예약 실행과 겹치지 않게 한다. 기존 quotes_state.json을 저장소 밖에 복사하고 SHA-256을 대조한다.
   기존 추적 파일은 새 버전으로 전환할 때 작업 폴더에서도 사라질 수 있다.
2. 새 버전에서 원본을 같은 위치에 복원하고 `git check-ignore quotes_state.json`과
   `git ls-files quotes_state.json`(출력 없음)을 확인한다. 과거 Git 이력은 유지된다.
3. 이후 `python3 quote_backup.py`로 저장소 밖 ~/apt-monitor-backups에 개별 호가와 수동 집계 DB를 백업한다.
   다른 Mac으로 옮길 때는 checks.json을 포함한 백업 폴더 전체를 사용한다.
4. `python3 quote_backup.py --restore 백업폴더 --target 빈폴더`로 시험 복원한다.
   실제 복구 전 로컬 서버를 종료하고 기존 파일을 별도 보관한다. --target을 생략하면 프로젝트에 복원하며 기존 파일은 덮어쓰지 않는다.
   복구 후 서버를 다시 시작해 마지막 수집 시각과 수동 집계 내역을 확인한다.

### 수동 호가 누적 및 가격 비교

한 단지에서 중개사 묶음을 접고 광고를 제외한 매물 카드만 복사한다. 로컬 호가 탭에서 단지를 선택하고 붙여넣은 뒤
**관심 평형 집계**를 누른다. 화면의 카드 수와 인식 건수, 단지명을 대조한 뒤 **확인한 집계 저장**을 누른다.
단지명은 선택값을 사용하며 원문과 자동 대조하지 않는다. 일부만 복사하면 통계가 달라진다.

- 단지 번호·거래 유형·전용면적 정수 구간별로 카드 수, 최저·중앙·평균·최고, 저층 제외 최저를 저장한다.
- 같은 날 직전 집계와 같은 값은 생략한다. 다음 날에는 같은 값도 기록한다. 누락 평형을 0건으로 처리하지 않는다.
- 증감액과 증감률은 동일 구간의 직전 저장과 비교한다. 매물 구성 변화도 반영되므로 특정 세대의 인하를 뜻하지 않는다.
- 원문은 저장하지 않는다. 이력은 .local-dashboard/history.sqlite3에만 저장하며, 자동 수집 시절의 이력과 합치지 않는다.

### 과거 호가 탭 구성

- **요약 카드**: 단지·평형별 현재 최저호가 + 활성 매물 수 + **최근 실거래가 대비 갭**
- **호가 추이 차트**: 일별 최저/평균 호가 추이 + 실거래(체결) 오버레이
- **현재 호가**: 동일 세대를 묶어 대표(최저가) 1행 + 중개사별 펼침, 신규/인하/재등록 배지.
  **단지 · 평형** 필터와 **정렬(최신순 / 평형별 묶음(묶음 안은 저가순) / 단지별 묶음 / 호가순)** — 매매 호가만 표시
- **📦 수급(재고개월)**: 같은 집을 여러 중개사가 올린 매물은 **한 집으로 한 번만** 세어 '매물 세대 ÷ 월평균 거래'로 계산
- **변동·소멸 이력**: 같은 매물의 가격 인하/인상, 내려간 매물

## 파일 구조

```
update.py          # 정기 업데이트: 실거래+호가 갱신 후 변동 요약 Discord 전송 (launchd가 호출)
monitor.py         # 매매: 조회 → 신규 감지 → state/대시보드 갱신
quotes_monitor.py  # 호가: 네이버 매물 수집 → 중복제거/변동감지 → quotes_state/대시보드
quotes.py          # 호가 순수 도메인 로직 (식별·중복제거·변동/신규/소멸 감지)
naver_playwright.py # 호가 수집 방식 A: Playwright 자동 로그인(토큰 입력 0회, 권장)
naver_adapter.py   # 호가 수집 방식 B: cURL 토큰 세션(curl_cffi)
dashboard.py       # state+quotes → docs/index.html (현재 config 단지만 표시)
matching.py        # 관심단지 매칭 로직 (매매·호가·dashboard 공유)
lawd.py            # 시군구명 → 법정동코드 변환
search.py          # 실제 단지명·전용면적 조회 헬퍼 (config 작성용)
naver_lookup.py    # 네이버 단지번호(naver_id) 찾기
sgg_codes.json     # 전국 시군구 법정동코드 매핑 (code.go.kr 기준)
config.yaml        # 관심 단지 설정 (naver_id로 호가 대상 지정)
state.json         # 매매 거래 기록 (자동 생성·커밋)
quotes_state.json  # 과거 호가 기록 (로컬 전용)
docs/index.html    # 대시보드 (자동 생성·커밋)
```

## 참고: API 명세 (기술문서 기준)

- 엔드포인트: `https://apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev`
- 요청: `serviceKey`, `LAWD_CD`(법정동코드 5자리), `DEAL_YMD`(YYYYMM), `pageNo`, `numOfRows`
- 응답(XML): `aptNm` 단지명, `excluUseAr` 전용면적, `floor` 층, `dealAmount` 거래금액(만원),
  `dealYear/Month/Day` 계약일, `cdealType` 해제여부(`O`=해제), `dealingGbn` 거래유형 등
- 데이터 갱신주기: 일 1회 / ⚠ data.go.kr는 기본 curl/스크립트 User-Agent를 차단하므로 브라우저 UA로 호출
