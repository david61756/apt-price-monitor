"""state.json → 정적 대시보드(docs/index.html) 생성.

외부 라이브러리·CDN 없이 단일 HTML로 렌더링하므로 GitHub Pages나
로컬 파일 열기 모두에서 동작한다.

탭 구성:
  - 대시보드: 단지·평형별 요약 카드 / 가격 추이 차트 / 거래 내역(단지별 필터)
  - 단지 관리: config.yaml의 관심 단지를 폼으로 편집해 GitHub API로 직접 커밋
"""
import json
from pathlib import Path

from analytics import compute_analytics, jeonse_stats
from matching import matching_complex_name
from quotes import quote_in_config

_SGG_PATH = Path(__file__).resolve().parent / "sgg_codes.json"

_TEMPLATE = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>아파트 실거래가 모니터</title>
<style>
  :root {
    --bg: #f6f7f9; --card: #fff; --ink: #1c2230; --sub: #6b7280;
    --line: #e5e7eb; --up: #dc2626; --down: #2563eb; --accent: #0f766e;
  }
  * { box-sizing: border-box; }
  body { margin: 0; padding: 24px; background: var(--bg); color: var(--ink);
         font-family: "Apple SD Gothic Neo", "Pretendard", "Malgun Gothic", sans-serif; }
  h1 { font-size: 22px; margin: 0 0 4px; }
  .sub { color: var(--sub); font-size: 13px; margin-bottom: 16px; }
  .tabs { display: flex; gap: 8px; margin-bottom: 18px; flex-wrap: wrap; }
  .tabs button { padding: 9px 18px; border: 1px solid var(--line); border-radius: 99px;
                 background: var(--card); font-size: 14px; cursor: pointer; color: var(--sub);
                 white-space: nowrap; }
  .tabs button.active { background: var(--accent); border-color: var(--accent);
                        color: #fff; font-weight: 600; }
  .cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
           gap: 14px; margin-bottom: 24px; }
  .region-head { grid-column: 1 / -1; display: flex; align-items: center; gap: 8px;
                 font-size: 14px; font-weight: 700; color: var(--accent);
                 margin: 10px 0 -2px; padding-bottom: 6px; border-bottom: 2px solid var(--line); }
  .region-head:first-child { margin-top: 0; }
  /* 카드 순서 편집 UI */
  .ord-bar { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 12px; }
  .ord-bar .ord-hint { font-size: 11px; color: var(--sub); }
  .ord-status { font-size: 12px; color: var(--accent); font-weight: 600; }
  .region-head .reg-move { display: none; }
  .region-head .reg-move button { border: 1px solid var(--line); background: #fff; border-radius: 6px;
                 cursor: pointer; font-size: 11px; line-height: 1; padding: 2px 7px; }
  body.editorder .region-head .reg-move { display: inline-flex; gap: 4px; }
  body.editorder #cards .card, body.editorder #qCards .card { cursor: grab; }
  .card.dragover { outline: 2px dashed var(--accent); outline-offset: 2px; }
  .card { background: var(--card); border: 1px solid var(--line); border-radius: 12px;
          padding: 16px 18px; }
  .card h3 { margin: 0 0 2px; font-size: 15px; }
  .card .band { color: var(--sub); font-size: 12px; margin-bottom: 10px; }
  .card .price { font-size: 22px; font-weight: 700; }
  .card .meta { font-size: 12px; color: var(--sub); margin-top: 6px; }
  .card .pyeong { font-size: 12px; color: var(--accent); font-weight: 600; margin-top: 4px; }
  /* 밴드(3개월 예상 범위): 막대 위 현재가 위치 표시. 예측이 아니라 과거 변동폭임을 문구로 고지 */
  .bandbox { margin-top: 10px; padding-top: 9px; border-top: 1px dashed var(--line); }
  .bandhead { font-size: 11px; color: var(--sub); display: flex; justify-content: space-between; gap: 6px; }
  .bandnote { color: #b45309; }
  .bandbar { position: relative; height: 6px; border-radius: 99px; margin: 6px 0 3px;
             background: linear-gradient(90deg, #dbeafe, #e5e7eb 50%, #fee2e2); }
  .bandbar i { position: absolute; top: -3px; width: 2px; height: 12px; background: var(--ink);
               border-radius: 1px; transform: translateX(-1px); }
  .bandends { display: flex; justify-content: space-between; font-size: 11px; color: var(--sub); }
  /* 요약 카드: 클릭 시 가격추이·거래내역을 해당 단지로 필터(다시 클릭 시 해제). 매매·호가 공통 */
  #cards .card, #qCards .card { cursor: pointer; transition: box-shadow .12s, border-color .12s; }
  #cards .card:hover, #qCards .card:hover { border-color: #94a3b8; }
  #cards .card.sel, #qCards .card.sel { border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent) inset; background: #f0fdfa; }
  #cards .card .selhint, #qCards .card .selhint { font-size: 11px; color: #94a3b8; margin-top: 8px; }
  #cards .card.sel .selhint, #qCards .card.sel .selhint { color: var(--accent); }
  /* 매매 카드 = 호가 카드처럼 단지 1장. 평형별 값은 줄 안에 나열, 평형 이름(.uchip) 클릭 → 그 평형만 */
  #cards.cards { align-items: start; }   /* 짧은 카드가 옆 카드 높이로 늘어나 빈칸이 생기지 않게 */
  #cards .card .more { display: none; }          /* 매매 카드는 핵심만 보이고 '자세히'로 펼침 */
  #cards .card.open .more { display: block; }
  .more-toggle { margin-top: 8px; font-size: 12px; font-weight: 600; color: var(--accent);
                 cursor: pointer; user-select: none; }
  .more-toggle:hover { text-decoration: underline; }
  .uchip { border-bottom: 1px dotted #94a3b8; cursor: pointer; }
  .uchip:hover { color: var(--accent); border-bottom-color: var(--accent); }
  #cards .uchip.sel { background: #ccfbf1; color: var(--accent); font-weight: 700; border-radius: 4px;
                      padding: 0 3px; border-bottom: none; }
  .diff-up { color: var(--up); font-weight: 600; }
  .diff-down { color: var(--down); font-weight: 600; }
  .section { background: var(--card); border: 1px solid var(--line);
             border-radius: 12px; padding: 18px; margin-bottom: 24px; }
  .section h2 { font-size: 16px; margin: 0 0 12px; }
  svg text { font-family: inherit; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  /* 모바일: 표를 가로 스크롤(컬럼 글자단위 줄바꿈 방지), 탭/여백 축소 */
  @media (max-width: 640px) {
    body { padding: 14px; }
    .tabs button { padding: 8px 13px; font-size: 13px; }
    table { display: block; overflow-x: auto; white-space: nowrap; }
    .cfg-row { grid-template-columns: 1fr; gap: 6px; }
  }
  th, td { padding: 8px 10px; text-align: right; border-bottom: 1px solid var(--line); }
  th:first-child, td:first-child, th:nth-child(2), td:nth-child(2) { text-align: left; }
  th { color: var(--sub); font-weight: 600; font-size: 12px; }
  tr.cancelled td { color: #9ca3af; text-decoration: line-through; }
  tr.grp td { background: #f0fdfa; color: var(--accent); font-weight: 700;
              text-align: left; text-decoration: none; font-size: 13px; }
  .badge { display: inline-block; padding: 1px 7px; border-radius: 99px;
           font-size: 11px; background: #fee2e2; color: #b91c1c; text-decoration: none; }
  .badge.reg-late { background: #fef3c7; color: #92400e; }
  .reg-note { font-size: 11px; color: var(--sub); white-space: nowrap; }
  select, input[type=text], input[type=password] {
    padding: 7px 10px; border: 1px solid var(--line); border-radius: 8px;
    font-size: 13px; background: #fff; }
  .legend { font-size: 12px; color: var(--sub); margin-top: 8px; }
  .toolbar { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-bottom: 12px; }
  .toolbar .cnt { font-size: 12px; color: var(--sub); }
  /* 단지 관리 */
  .cfg-row { display: grid; grid-template-columns: 1.1fr 0.9fr 1fr 0.6fr 0.95fr auto;
             gap: 8px; align-items: start; padding: 10px 0; border-bottom: 1px dashed var(--line); }
  .cfg-row input { width: 100%; }
  .naver-cell { display: flex; gap: 4px; }
  .naver-cell input { min-width: 0; }
  .naver-cell .btn { padding: 9px 10px; white-space: nowrap; }
  .cfg-head { font-size: 12px; color: var(--sub); font-weight: 600; padding-bottom: 4px; }
  .hint { font-size: 11px; margin-top: 3px; min-height: 14px; }
  .hint.ok { color: var(--accent); } .hint.err { color: var(--up); }
  button.btn { padding: 9px 16px; border-radius: 8px; border: 1px solid var(--line);
               background: #fff; font-size: 13px; cursor: pointer; }
  button.btn.primary { background: var(--accent); border-color: var(--accent);
                       color: #fff; font-weight: 600; }
  button.btn.danger { color: var(--up); }
  .save-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
               gap: 10px; margin: 12px 0; }
  .save-grid label { font-size: 12px; color: var(--sub); display: block; margin-bottom: 4px; }
  .save-grid input { width: 100%; }
  #saveStatus { margin-top: 12px; font-size: 13px; white-space: pre-wrap; }
  .note { font-size: 12px; color: var(--sub); background: #f9fafb; border: 1px solid var(--line);
          border-radius: 8px; padding: 10px 12px; margin-top: 14px; line-height: 1.7; }
  .warn { background: #fffbeb; border: 1px solid #fcd34d; border-radius: 12px;
          padding: 14px 16px; margin-bottom: 20px; font-size: 13px; color: #92400e; line-height: 1.7; }
  .warn b { color: #b45309; }
  .warn code { background: #fef3c7; padding: 1px 5px; border-radius: 4px; }
  .warn a { color: #b45309; }
</style>
</head>
<body>
<h1>🏠 아파트 실거래가 모니터</h1>
<div class="sub">매매 갱신: __LAST_RUN__ · 관심단지 __WATCHED__곳 · 표시 거래 __TOTAL__건<span id="quotesRunHdr"></span></div>

<div id="staleBanner"></div>
<div id="warnBanner"></div>

<div class="tabs">
  <button id="tabBtnDash" class="active" onclick="showTab('dash')">📊 매매 실거래</button>
  <button __QUOTE_VISIBILITY__ id="tabBtnQuotes" onclick="showTab('quotes')">🏷️ 호가</button>
  <button id="tabBtnManage" onclick="showTab('manage')">⚙️ 단지 관리</button>
</div>

<div id="tab-dash">
  <div class="ord-bar">
    <button class="btn" type="button" id="dealExpandAll" onclick="toggleAllDeals()">▾ 모두 펼치기</button>
    <button class="btn ord-edit-btn" type="button" onclick="toggleOrderEdit()">🔀 순서 편집</button>
    <button class="btn primary" type="button" onclick="saveCardOrder()">💾 순서 저장(로컬 공유)</button>
    <button class="btn" type="button" onclick="resetCardOrder()">🔄 공유순서 불러오기</button>
    <span class="ord-status"></span>
    <span class="ord-hint">편집 켜고 카드 드래그(같은 지역 내)·지역 ▲▼로 변경 후 저장. 자동저장: <code>python3 order_server.py</code> 실행 후 <code>localhost:8787</code> 접속(저장 시 자동 커밋·공유). Pages접속 시엔 클립보드→<code>bash save_order.sh</code></span>
  </div>
  <div class="cards" id="cards"></div>
  <div class="note" id="bandCaveat" style="display:none;margin:-8px 0 20px"></div>

  <div class="section">
    <h2>가격 추이</h2>
    <select id="groupSel"></select>
    <div id="chart"></div>
  </div>

  <div class="section">
    <h2>거래 내역</h2>
    <div class="toolbar">
      <select id="aptSel" title="단지"></select>
      <select id="areaSel" title="평형"></select>
      <select id="sortSel" title="정렬">
        <option value="date">최신순</option>
        <option value="pyeong">평형별 (작은 평형부터)</option>
        <option value="complex">단지별 묶음</option>
        <option value="amt_desc">금액 높은순</option>
        <option value="amt_asc">금액 낮은순</option>
      </select>
      <span class="cnt" id="rowCnt"></span>
    </div>
    <table>
      <thead><tr><th>계약일</th><th>단지</th><th>평형·전용(㎡)</th><th>동·층</th>
                 <th>거래금액</th><th>직전대비</th><th>비고</th></tr></thead>
      <tbody id="rows"></tbody>
    </table>
    <div class="legend">비고의 <b>등기</b>는 국토부 등기일입니다(동은 등기된 거래만 공개). '등기 전'은 마지막 확인일 기준이고,
      <span class="badge reg-late">미등기 N일</span>은 계약 후 120일이 넘도록 등기가 없는 거래입니다 —
      등기된 거래의 98%는 120일 안에 등기됐습니다(2026-12 실측, 중앙 82일). 잔금이 늦은 거래일 수 있으니 의심 신호로만 보세요.
      <span id="regRange"></span></div>
  </div>
</div>

<div id="tab-quotes" style="display:none">
__MANUAL_PANEL__
  <div id="quotesEmpty" class="section" style="display:none">
    <h2>🏷️ 호가 데이터가 아직 없습니다</h2>
    <div class="legend" style="line-height:1.8">
      네이버페이 부동산 호가는 로그인된 브라우저 세션으로 수집합니다.
      <code>python quotes_monitor.py</code> 를 한 번 실행하면 이 탭에 매물 호가가 채워집니다.
      (단지별 <code>naver_id</code> 설정과 <code>.env</code>의 네이버 세션이 필요 — README 참고)<br>
      ⚠ 호가는 <b>과거 조회(백필)가 불가능</b>합니다. 수집을 시작한 날부터의 스냅샷만 쌓입니다.
    </div>
  </div>
  <div id="quotesBody">
    <div id="qWarnBanner"></div>
    <div class="section" id="watchSec" style="display:none">
      <h2>📌 관심 매물 <span class="legend">(config의 watch 매물번호 — 가격변동·소멸 개별 알림)</span></h2>
      <table>
        <thead><tr><th>상태</th><th>단지</th><th>평형·전용(㎡)</th><th>동·층</th>
                   <th>현재호가</th><th>변동이력</th><th>매물번호</th></tr></thead>
        <tbody id="watchRows"></tbody>
      </table>
    </div>
    <div class="ord-bar">
      <button class="btn ord-edit-btn" type="button" onclick="toggleOrderEdit()">🔀 순서 편집</button>
      <button class="btn primary" type="button" onclick="saveCardOrder()">💾 순서 저장(로컬 공유)</button>
      <button class="btn" type="button" onclick="resetCardOrder()">🔄 공유순서 불러오기</button>
      <span class="ord-status"></span>
      <span class="ord-hint">지역/단지 순서는 매매·호가 탭 공통입니다.</span>
    </div>
    <div class="cards" id="qCards"></div>
    <div class="section">
      <h2>호가 추이 <span class="legend" id="qTrackSince"></span></h2>
      <select id="qGroupSel"></select>
      <div id="qChart"></div>
    </div>
    <div class="section">
      <h2>현재 호가 <span class="legend">(동일세대 묶음 — 클릭하면 중개사별 펼침)</span></h2>
      <div class="toolbar">
        <select id="qAptSel" title="단지"></select>
        <select id="qAreaSel" title="평형"></select>
        <select id="qSortSel" title="정렬">
          <option value="date">최신순 (확인일)</option>
          <option value="pyeong">평형별 (작은 평형부터 · 묶음 안은 저가순)</option>
          <option value="complex">단지별 묶음</option>
          <option value="price_asc">호가 낮은순</option>
          <option value="price_desc">호가 높은순</option>
        </select>
        <label style="font-size:12px;color:var(--sub)">
          <input type="checkbox" id="qShowGone"> 내려간 매물 포함</label>
        <span class="cnt" id="qRowCnt"></span>
      </div>
      <table>
        <thead><tr><th>확인일</th><th>단지</th><th>평형·전용(㎡)</th><th>동·층</th>
                   <th>호가</th><th>직전대비</th><th>비고</th></tr></thead>
        <tbody id="qRows"></tbody>
      </table>
    </div>
    <div class="section">
      <h2>호가 변동·소멸 이력 <span class="legend">(최신순)</span></h2>
      <table>
        <thead><tr><th>날짜</th><th>단지</th><th>동·층</th><th>전용</th>
                   <th>변동</th><th>비고</th></tr></thead>
        <tbody id="qHistory"></tbody>
      </table>
    </div>
  </div>
</div>

<div id="tab-manage" style="display:none">
  <div class="section">
    <h2>관심 단지 편집</h2>
    <div class="cfg-row cfg-head" style="border-bottom:1px solid var(--line)">
      <div>표시 이름</div><div>지역 (시군구명 또는 코드 5자리)</div>
      <div>단지명 키워드 (쉼표 구분)</div><div>전용면적 ㎡ (쉼표) · 평형 표기</div>
      <div>네이버 단지번호 (호가)</div><div></div>
    </div>
    <div id="cfgRows"></div>
    <div style="margin-top:12px">
      <button class="btn" onclick="addCfgRow()">＋ 단지 추가</button>
    </div>
  </div>

  <div class="section">
    <h2>GitHub에 저장</h2>
    <div class="save-grid">
      <div><label>저장소 소유자(아이디)</label><input type="text" id="ghOwner"></div>
      <div><label>저장소 이름</label><input type="text" id="ghRepo"></div>
    </div>
    <button class="btn primary" onclick="copyYaml()">📋 YAML 복사</button>
    <a class="btn" id="editLink" style="text-decoration:none;display:inline-block" target="_blank">✏️ GitHub에서 직접 편집</a>
    <div id="saveStatus"></div>
    <div class="note">
      · 단지를 편집한 뒤 <b>"✏️ GitHub에서 직접 편집"</b>으로 config.yaml을 저장하면(또는 <b>"📋 YAML 복사"</b> 후 붙여넣기),
        내 Mac이 변경을 감지해 <b>자동으로 데이터를 갱신</b>합니다(최대 15분, Mac이 켜져 있어야 함).<br>
      · 갱신 후 <b>2~3분 뒤</b> 이 페이지를 <b>새로고침</b>하면 결과가 보입니다
        (GitHub Pages 갱신에 약간 시간이 걸리며, 안 보이면 Shift+새로고침으로 캐시를 비우세요).
        바로 받으려면 터미널에서 <code>bash run_quotes.sh</code> 실행.<br>
      · 단지명(match)은 <b>실제 등록명과 정확히 일치</b>해야 합니다(괄호·'촌' 등 포함).
        헷갈리면 로컬에서 <code>python search.py "지역명" 키워드</code> 로 실제 단지명·전용면적을 확인하세요.<br>
      · <b>네이버 단지번호(호가)</b>가 비어 있으면 그 단지는 <b>호가가 수집되지 않습니다</b>.
        직접 입력하거나 <b>🔍 찾기</b>를 눌러 자동 조회하세요(실패 시 새 탭이 열리니 주소의 번호를 복사).<br>
    </div>
  </div>
</div>

<script>
const DEALS = __DEALS__;
const CONFIG = __CONFIG__;
const REGION_MAP = __REGION_MAP__;
const SGG = __SGG__;
const WARNINGS = __WARNINGS__;
const QUOTES = __QUOTES__;
const ANALYTICS = __ANALYTICS__;
// 실거래 전세 {"단지|면적": {med, n, days, last, renew_med, renew_n}} — 국토부 전월세 '신규' 전세(3층↑) 보증금 중앙값
const RENT_STATS = __RENT_STATS__;
// 등기 재확인 범위 {on: 확인일, since: 이 날짜 이후 계약분을 확인}. monitor.py가 하루 한 번 최근 9개월을 다시 조회한다.
const REG_CHECKED = __REG_CHECKED__;
// 밴드 성능은 숨기지 않는다: 워크포워드 백테스트로 잰 실측 적중률을 제목에 표기.
// 이 단지×평형의 자체 표본(평가 30건+)이 있으면 그 값을, 없으면 전역값을 '전체' 라벨로 구분해 보여준다
// (예전엔 전역 72%를 모든 카드에 똑같이 붙여 '이 단지의 적중률'로 오독됐다).
function btLabel(unitKey) {
  const bt = ANALYTICS.backtest;
  if (!bt) return "";
  const u = (bt.units || {})[unitKey];
  if (u) return `<span style="color:#b45309;font-weight:600">이 평형 과거검증 ${Math.round(u.coverage)}%</span>`
    + `<span style="color:#9ca3af;font-weight:400"> (${u.n}건)</span>`;
  return `<span style="color:#9ca3af;font-weight:600">전체평균 과거검증 ${Math.round(bt.coverage)}%</span>`;
}
const QUOTES_META = __QUOTES_META__;
// 카드 지역별 그룹핑: config 단지명 → 지역 라벨
const regionOf = c => REGION_MAP[c] || "기타 지역";

// 거래유형 분리 — 전세(B1) 수집 도입 후 매매 최저호가·차트에 전세가 섞이지 않도록 전 구간에서 구분해 쓴다
const SALE_Q = QUOTES.filter(q => (q.trade_code || "A1") === "A1");
const JEONSE_Q = QUOTES.filter(q => q.trade_code === "B1");
// 목표가("단지명|면적대"→만원)·관심 매물번호(📌)·평형 표기("단지명|면적대"→평) 룩업
const TARGETS = {}, WATCH = new Set(), PYEONG = {};
(CONFIG.complexes || []).forEach(c => {
  Object.entries(c.targets || {}).forEach(([a, p]) => { TARGETS[c.name + "|" + a] = p; });
  (c.watch || []).forEach(w => WATCH.add(String(w)));
  Object.entries(c.pyeong || {}).forEach(([a, p]) => { PYEONG[c.name + "|" + a] = p; });
});
// 평형 표기 — config pyeong이 있으면 '32평(84㎡)', 없으면 '84㎡' (같은 단지 평형 혼동 방지)
const pyOf = (complex, area) => PYEONG[complex + "|" + Math.floor(area)];
const areaLabel = (complex, area) => {
  const a = Math.floor(area), p = pyOf(complex, a);
  return p ? `${p}평(${a}㎡)` : `${a}㎡`;
};

// ============================== 공통 유틸 ==============================
function fmtMoney(man) {
  const sign = man < 0 ? "-" : ""; man = Math.abs(man);
  const eok = Math.floor(man / 10000), rest = man % 10000;
  if (eok && rest) return sign + eok + "억 " + rest.toLocaleString() + "만";
  if (eok) return sign + eok + "억";
  return sign + rest.toLocaleString() + "만";
}
const groupKey = d => d.apt_nm + " " + Math.floor(d.area) + "㎡";
// 전용면적 표시: 소수 2자리까지, 불필요한 0 제거 (74.1285 → 74.13, 73 → 73)
const fmtArea = a => (+a || 0).toFixed(2).replace(/\\.?0+$/, "");
// 💡 매수 기준가 — analytics.buy(3층 이상 실거래 시세 기준). 1~2층은 원래 싸서 기준·비교에서 뺀다.
const isUpperFloor = f => {
  const s = String(f || "").trim();
  return /^-?\\d+$/.test(s) ? +s >= 3 : (s === "중" || s === "고");
};
// 3층 이상 활성 매매호가 중 최저가(없으면 null)
function upperAskMin(complex, area) {
  const asks = SALE_Q.filter(q => q.status === "active" && q.complex === complex
                              && Math.floor(q.area) === +area && isUpperFloor(q.floor_self))
                     .map(q => q.price);
  return asks.length ? Math.min(...asks) : null;
}
// 접힌 매매 카드용 한 줄: 🎯 저점과 3층↑ 최저호가 상태만 (시세·급매·과거검증은 '자세히'의 buyBlock에)
function buyBrief(complex, area, b, prefix) {
  const lo = upperAskMin(complex, area);
  const st = lo === null ? `<span style="color:#9ca3af">3층↑ 매물 없음</span>`
    : lo <= b.urgent ? `<span class="badge" style="background:#fee2e2;color:#b91c1c">🔥 급매선 이하 매물 ${fmtMoney(lo)}</span>`
    : lo <= b.target ? `<span class="badge" style="background:#dcfce7;color:#15803d">🎯 저점 이하 매물 ${fmtMoney(lo)}</span>`
    : `3층↑ 최저 ${fmtMoney(lo)} · 저점까지 <b>${((lo / b.target - 1) * 100).toFixed(1)}%</b>`;
  return `<div class="meta">🎯 ${prefix}저점 <b>${fmtMoney(b.target)}</b> · ${st}</div>`;
}
function buyBlock(complex, area, b) {
  const lo = upperAskMin(complex, area);
  let state = `<span style="color:#9ca3af">3층 이상 매매 매물 없음</span>`;
  if (lo !== null) {
    const d = (lo / b.target - 1) * 100;
    state = lo <= b.urgent ? `<span class="badge" style="background:#fee2e2;color:#b91c1c">🔥 급매선 이하 매물 ${fmtMoney(lo)}</span>`
          : lo <= b.target ? `<span class="badge" style="background:#dcfce7;color:#15803d">🎯 저점 이하 매물 ${fmtMoney(lo)}</span>`
          : `최저호가(3층↑) ${fmtMoney(lo)} · 저점까지 <b>${d.toFixed(1)}%</b>`;
  }
  const stale = b.basis === "last3" ? ` <span style="color:#b45309">(최근 90일 거래 부족 · ${b.last_date} 기준)</span>` : "";
  const bt = ANALYTICS.buy_backtest;
  const proof = bt ? `<div class="meta" style="color:#9ca3af">과거 검증: 3개월 안에 저점 이하 체결 ${Math.round(bt.fill)}%`
    + ` (내린 장 ${Math.round(bt.fill_down)}% · 오른 장 ${Math.round(bt.fill_up)}%) — 예측 아님, 기준선</div>` : "";
  return `<div class="meta">💡 ${areaLabel(complex, area)} 시세(3층↑) ${fmtMoney(b.fair)}${stale}`
    + ` → 🎯 저점 <b>${fmtMoney(b.target)}</b> · 🔥 급매 ${fmtMoney(b.urgent)}</div>`
    + `<div class="meta">${state}</div>` + proof;
}
// 같은 집(세대) 판정 — 수급(재고개월)에서 같은 집을 여러 중개사가 올린 매물을 한 번만 센다.
// 동·층·향·면적(unit_key)이 같으면 같은 집. 단, 층이 '저/중/고'처럼 모호하면 다른 집이 섞이므로
// 가격까지 같아야 같은 집으로 본다(실측 2026-12-09: 같은 묶음 안 가격이 다른 비율 — 숫자층 9%, 모호층 48%).
// 동·층·향 중 하나라도 없으면 매물 하나를 한 집으로 센다(과소집계 방지).
const homeKey = q => !q.unit_key_confident ? "solo:" + q.article_no
  : /^-?[0-9]+$/.test(String(q.floor_self || "").trim()) ? q.unit_key : q.unit_key + "|" + q.price;
const homeCount = list => new Set(list.map(homeKey)).size;
// 표 셀용: '32평 · 84.85' (매핑 없으면 '84.85')
const areaCell = (complex, area) => { const p = pyOf(complex, area); return p ? `${p}평 · ${fmtArea(area)}` : fmtArea(area); };

// HTML 이스케이프 — 외부 문자열(네이버 단지명·중개사명 등)을 innerHTML에 넣기 전 적용(XSS 방지)
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g,
    c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
}

// 데이터 신선도 경고 — 수집이 24시간 넘게 멈추면 화면이 스스로 알린다.
// (예전엔 launchd가 멈춰도 오래된 값이 정상처럼 보여 알아채기 어려웠다)
(function staleCheck() {
  const qm = QUOTES_META || {};
  const pairs = [["매매", "__LAST_RUN__"]].concat(!qm.local || qm.disabled ? [] : [["호가", qm.last_run || ""]]);
  const now = Date.now(), bad = [];
  pairs.forEach(([label, iso]) => {
    if (!iso || iso === "-") { bad.push(`${label}: 기록 없음`); return; }
    const t = Date.parse(iso);
    if (isNaN(t)) return;
    const hrs = (now - t) / 3600000;
    if (hrs >= 24) bad.push(`${label} ${Math.floor(hrs / 24)}일 ${Math.floor(hrs % 24)}시간 전`);
  });
  // 호가 수집을 일부러 꺼 둔 경우 — 오래된 호가가 현재 값처럼 보이지 않게 기준 시각을 알린다
  const qOff = qm.local && qm.disabled
    ? `<div class="warn">ℹ <b>호가 수집 꺼짐</b> — 네이버 부동산 개편(2026-12-23) 뒤 자동 수집이 막혀 중지했습니다.
        호가 수치는 마지막 수집 <b>${esc(String(qm.last_run || "-").slice(0, 16).replace("T", " "))}</b> 기준입니다.
        실거래는 계속 갱신됩니다.</div>`
    : "";
  // 스케줄러는 돌았는데 호가 수집 자체가 실패한 경우 — '멈춤'과 구분해 원인을 보여 준다
  const qFail = !qm.disabled && qm.last_error
    ? `호가 수집은 ${String(qm.last_attempt || "").slice(0, 16).replace("T", " ")}에도 시도됐지만 실패했습니다(${qm.last_error}).`
    : "";
  if (!bad.length && !qFail) { document.getElementById("staleBanner").innerHTML = qOff; return; }
  const cause = qFail
    ? `${esc(qFail)} 스케줄러는 정상이며, 원인은 <code>logs/quotes.log</code>의 '도착 페이지'에서 확인하세요.`
    : `자동 수집(launchd)이 멈췄거나 Mac이 꺼져 있었을 수 있습니다.
      터미널에서 <code>bash run_quotes.sh</code> 를 실행하거나
      <code>launchctl list | grep aptmonitor</code> 로 스케줄러를 확인하세요.`;
  document.getElementById("staleBanner").innerHTML = `
    <div class="warn">⚠ <b>데이터가 최신이 아닙니다</b> — ${bad.length ? bad.map(esc).join(" · ") : "호가 최근 수집 실패"}.
      ${cause}
      <b>아래 수치는 위 시점 기준</b>이며 현재 시세와 다를 수 있습니다.</div>` + qOff;
})();

function showTab(name) {
  for (const t of ["dash", "quotes", "manage"]) {
    document.getElementById("tab-" + t).style.display = name === t ? "" : "none";
  }
  document.getElementById("tabBtnDash").classList.toggle("active", name === "dash");
  document.getElementById("tabBtnQuotes").classList.toggle("active", name === "quotes");
  document.getElementById("tabBtnManage").classList.toggle("active", name === "manage");
}

// 매칭 0건 단지 경고 배너
(function renderWarnings() {
  if (!WARNINGS.length) return;
  const items = WARNINGS.map(w =>
    `<li><b>${esc(w.name)}</b> — 지역 <code>${esc(w.region)}</code>, ` +
    `단지명 <code>${esc((w.match||[]).join(", ")) || "(없음)"}</code>` +
    (w.areas && w.areas.length ? `, 전용 <code>${esc(w.areas.join(", "))}㎡</code>` : "") +
    `</li>`).join("");
  document.getElementById("warnBanner").innerHTML = `
    <div class="warn">
      ⚠ <b>아래 ${WARNINGS.length}개 단지는 매칭된 거래가 0건</b>입니다.
      단지명(match)이 실제 등록명과 다르거나, 전용면적(areas)이 실제와 다를 수 있습니다.
      <ul style="margin:8px 0 4px">${items}</ul>
      해결: <b>⚙️ 단지 관리</b> 탭에서 값을 수정하거나, 로컬에서
      <code>python search.py "지역명" 키워드</code> 로 실제 단지명·전용면적을 확인하세요.
      (실거래 신고가 없으면 일시적으로 0건일 수도 있습니다.)
    </div>`;
})();

// 그룹별(단지+면적대) 정렬된 거래
const groups = {};
DEALS.slice().sort((a,b) => a.date.localeCompare(b.date)).forEach(d => {
  (groups[groupKey(d)] = groups[groupKey(d)] || []).push(d);
});
const activeOf = g => g.filter(d => !d.cancelled);

// ============================== 요약 카드 ==============================
// 단지(config)별 현재 최저호가 — 매매 카드에 함께 구분 표시
// 단지×면적대별 최저호가 — 매매만(SALE_Q). (기존엔 단지 전체 min이라 다른 평형 호가가 섞였다)
const askMinByUnit = {};
SALE_Q.filter(q => q.status === "active").forEach(q => {
  const k = q.complex + "|" + Math.floor(q.area);
  if (askMinByUnit[k] == null || q.price < askMinByUnit[k]) askMinByUnit[k] = q.price;
});

const cardsEl = document.getElementById("cards");
// 평형 키 — config pyeong이 있으면 '32평', 없으면 '84㎡'. 정렬값은 평(없으면 전용→공급 근사 환산)
const pyKeyOf = d => { const p = pyOf(d.complex, d.area); return p ? p + "평" : Math.floor(d.area) + "㎡"; };
const pyNumOf = d => pyOf(d.complex, d.area) || Math.floor(d.area) / 3.3058 * 1.33;
const GRAY = s => `<span style="color:#9ca3af">${s}</span>`;
// 🔑 실거래 전세가율 = 신규 전세 보증금 중앙값 ÷ 매매 시세(둘 다 3층↑ 실거래). 갱신 계약은 5% 상한이라 제외.
// 신규가 최근 6개월 3건 미만이면 1년으로 넓히고, 그래도 없으면 표시하지 않는다(갱신 기준으로 대체하지 않음).
function jeonseRealHtml(complex, area, fair, label) {
  const j = RENT_STATS[complex + "|" + area];
  if (!j || !j.med || !fair) return "";
  const renew = j.renew_n ? ` · 갱신 ${j.renew_n}건 중앙 ${fmtMoney(j.renew_med)}은 제외` : "";
  return `<div class="meta">🔑 ${label || ""}실거래 전세가율 <b>${Math.round(j.med / fair * 100)}%</b> `
    + GRAY(`(신규 전세 중앙 ${fmtMoney(j.med)} · ${j.n}건 · 최근 ${j.days === 180 ? "6개월" : "1년"} ÷ 매매 시세 ${fmtMoney(fair)}`
      + ` · 갭 ${fmtMoney(fair - j.med)}${renew})`) + `</div>`;
}
const pctSpan = (v, digits = 1) => {           // v: 비율(%) 숫자 → 색·부호 붙인 span
  const cls = v > 0 ? "diff-up" : v < 0 ? "diff-down" : "";
  return `<span class="${cls}">${v > 0 ? "+" : ""}${v.toFixed(digits)}%</span>`;
};
const supplyBadge = inv => inv < 1 ? `<span class="badge" style="background:#fee2e2;color:#b91c1c">🔥 품귀</span>`
  : inv > 4 ? `<span class="badge" style="background:#fdf4e3;color:#9a6b1f">⚠ 적체</span>`
  : `<span class="badge" style="background:#f1f5f9;color:#475569">보통</span>`;

// 단지×면적대 1개의 지표. 계산은 모두 이 단위로 한다(평형이 섞이면 갭·최저호가·밴드가 왜곡됨).
// 카드는 호가 카드처럼 '단지 1장'으로 묶어 보여주기만 한다.
function unitStats(key, g) {
  const act = activeOf(g);
  const last = act[act.length - 1], prev = act[act.length - 2];
  const area = Math.floor(last.area), uk = last.complex + "|" + area;
  const an = (ANALYTICS.units || {})[uk];
  // 최근 거래가 robust 중심(최근 90일/최근3건 중앙값)에서 15% 넘게 벗어나면 특수거래(증여·가족간 등) 의심
  const susp = !!(an && an.center && Math.abs(last.amount - an.center) / an.center > 0.15);
  const amts = act.map(d => d.amount);
  // 신고가/신저가 — 표본 5건 이상, 특수거래 의심 건 제외(오도 방지)
  const isHigh = !susp && act.length >= 5 && last.amount === Math.max(...amts);
  const isLow = !susp && act.length >= 5 && last.amount === Math.min(...amts);
  // 수급(재고개월) — 활성 매매 '세대' ÷ 최근 6개월 월평균 실거래 (같은 집 중복 매물은 한 번만: homeKey)
  const live = SALE_Q.filter(q => q.status === "active" && q.complex === last.complex
    && Math.floor(q.area) === area);
  const listings = homeCount(live), rawListings = live.length;
  const cut = new Date(new Date(last.date) - 183 * 86400000).toISOString().slice(0, 10);
  const monthly = act.filter(d => d.date >= cut).length / 6;
  return { key, act, last, prev, area, uk, an, susp, isHigh, isLow, listings, rawListings, monthly,
           label: areaLabel(last.complex, area), ask: askMinByUnit[uk], target: TARGETS[uk],
           chg: prev ? (last.amount - prev.amount) / prev.amount * 100 : null };
}
const recBadgeOf = u => u.isHigh ? `<span class="badge" style="background:#fee2e2;color:#b91c1c">🔺 신고가</span>`
  : u.isLow ? `<span class="badge" style="background:#dbeafe;color:#1d4ed8">🔻 신저가</span>` : "";

function dealCardHtml(complex, region, units) {
  const multi = units.length > 1;
  const L = u => multi ? u.label + " " : "";          // 평형이 여러 개면 줄마다 평형 라벨
  // 대표가 = 이 단지에서 가장 최근 계약된 평형의 최신 실거래 (호가 카드의 '최저호가 (24평 기준)'에 해당)
  const hl = units.reduce((a, b) => b.last.date > a.last.date ? b : a);
  const apts = [...new Set(units.flatMap(u => u.act.map(d => d.apt_nm)))];
  const total = units.reduce((n, u) => n + u.act.length, 0);
  const umds = [...new Set(units.flatMap(u => u.act.map(d => d.umd_nm)).filter(Boolean))].join("·");
  const aptNote = apts.length > 1 || apts[0] !== complex ? " · " + GRAY("등록명 " + apts.map(esc).join("·")) : "";

  let diffHtml = "<span class='meta'>직전 거래 없음</span>";
  if (hl.prev) {
    const diff = hl.last.amount - hl.prev.amount, pct = hl.chg.toFixed(1);
    diffHtml = diff > 0 ? `<span class="diff-up">▲ ${fmtMoney(diff)} (+${pct}%)</span>`
             : diff < 0 ? `<span class="diff-down">▼ ${fmtMoney(-diff)} (${pct}%)</span>`
             : "<span>― 보합</span>";
  }
  // 평형별 최근 실거래 — 평형 이름을 누르면 그 평형만 차트·내역으로 (호가 카드의 '면적대별 최저'에 해당)
  const areaBreak = multi ? `<div class="meta">평형별 최근 실거래: ` + units.map(u =>
      `<span class="uchip" data-key="${esc(u.key)}" data-py="${esc(pyKeyOf(u.last))}">${u.label}</span> `
      + `<b>${fmtMoney(u.last.amount)}</b>${u.chg != null ? " " + pctSpan(u.chg) : ""}`
      + (u.isHigh ? ` <span style="color:#b91c1c;font-size:11px;font-weight:600">신고가</span>`
         : u.isLow ? ` <span style="color:#1d4ed8;font-size:11px;font-weight:600">신저가</span>` : "")
      + " " + GRAY(`(${u.last.date.slice(2)})`)).join(" · ")
    + `</div>` : "";
  const ppy = hl.last.area ? Math.round(hl.last.amount * 3.3058 / hl.last.area) : 0;
  const pyeongHtml = ppy ? `<div class="pyeong">평단가 ${ppy.toLocaleString()}만/평${multi ? ` (${hl.label})` : ""}</div>` : "";
  // 상대가치: '저평가/고평가' 라벨은 붙이지 않는다(평단가 격차가 이후 좁혀지지 않음 — 적중률 29.9%). 위치만 진술.
  const rel = units.filter(u => u.an && u.an.rel).map(u => `${L(u)}${pctSpan(u.an.rel.gap_pct)} `
    + GRAY(`(${u.an.rel.peers}곳 중앙 ${u.an.rel.peer_median.toLocaleString()}만/평)`));
  const relHtml = rel.length ? `<div class="meta">⚖️ 동지역·동평형 평단가 ${rel.join(" · ")}</div>` : "";
  // 현재 최저호가(매매만) — 같은 평형의 최신 실거래 대비
  const ask = units.filter(u => u.ask != null).map(u =>
    `${L(u)}<b>${fmtMoney(u.ask)}</b> (${pctSpan((u.ask - u.last.amount) / u.last.amount * 100)})`);
  const askHtml = ask.length ? `<div class="meta">🏷️ ${QUOTES_META.disabled ? "마지막 수집 당시" : "현재"} 최저호가 ${ask.join(" · ")}</div>` : "";
  // 🎯 목표가(config targets) — 있으면 상태를 항상 표시, 도달 시 강조
  const targetHtml = units.filter(u => u.target).map(u => (u.ask != null && u.ask <= u.target)
    ? `<div class="meta" style="color:#15803d;font-weight:700">🎯 ${L(u)}목표가 도달! 최저호가 ${fmtMoney(u.ask)} ≤ 목표 ${fmtMoney(u.target)}</div>`
    : `<div class="meta">🎯 ${L(u)}목표 ${fmtMoney(u.target)} — ${u.ask != null ? "최저호가" : "최근실거래"}와 `
      + `<b>${fmtMoney((u.ask != null ? u.ask : u.last.amount) - u.target)}</b> 차이</div>`).join("");
  const buyHtml = units.map(u => u.an && u.an.buy ? buyBlock(complex, u.area, u.an.buy) : "").join("");
  const sup = units.filter(u => u.listings > 0 || u.monthly > 0).map(u => {
    const inv = u.monthly > 0 ? u.listings / u.monthly : null;
    const badge = inv != null ? supplyBadge(inv) + " " : "";
    return multi
      ? `${u.label} ${badge}` + (inv != null && u.listings > 0 ? `재고 <b>${inv.toFixed(1)}개월</b>` : `매물 ${u.listings}세대`)
        + GRAY(` (${u.listings}세대·매물 ${u.rawListings}건)`)
      : `${badge}매물 ${u.listings}세대` + GRAY(`(중개 매물 ${u.rawListings}건)`) + ` · 월평균 거래 ${u.monthly.toFixed(1)}건`
        + (inv != null && u.listings > 0 ? ` → 재고 ${inv.toFixed(1)}개월` : "");
  });
  const supplyHtml = sup.length ? `<div class="meta">📦 수급 ${sup.join(" · ")}</div>` : "";
  const warnHtml = units.map(u =>
      (u.susp ? `<div class="meta" style="color:#b45309">⚠ ${L(u)}최근 1건이 시세중앙(${fmtMoney(u.an.center)})보다 `
        + `크게 ${u.last.amount < u.an.center ? "낮" : "높"}습니다 — 특수거래 가능성, 시세로 단정 금지</div>` : "")
    + (u.act.length < 5 ? `<div class="meta" style="color:#b45309">⚠ ${L(u)}실거래 표본 ${u.act.length}건 · 추세·갭은 참고용</div>` : "")
  ).join("");
  // 밴드(3개월 변동 참고범위) — 평형별 한 줄씩, 상자는 하나. 예측이 아니라 과거 변동폭(과거검증 적중률 병기)
  const bandRows = units.filter(u => u.an && u.an.band).map(u => {
    const b = u.an.band, w = b.hi - b.lo;
    const pos = w > 0 ? Math.max(2, Math.min(98, (b.center - b.lo) / w * 100)) : 50;
    const note = (b.source === "pooled" ? " · 표본부족(지역분포 대체)" : "") + (b.clamped ? " · 상승편향 보정" : "");
    return `<div class="bandhead"><span>${multi ? `<b>${u.label}</b> ` : "3개월 변동 참고범위 "}${btLabel(u.uk)}</span>`
      + `<span class="bandnote">${b.p10}%~${b.p90}%${note}</span></div>`
      + `<div class="bandbar"><i style="left:${pos}%"></i></div>`
      + `<div class="bandends"><span>${fmtMoney(b.lo)}</span><span>${fmtMoney(b.hi)}</span></div>`;
  });
  const bandHtml = bandRows.length ? `<div class="bandbox">`
    + (multi ? `<div class="bandhead" style="margin-bottom:2px">3개월 변동 참고범위</div>` : "")
    + bandRows.join("") + `</div>` : "";

  const buyBriefHtml = units.map(u => u.an && u.an.buy ? buyBrief(complex, u.area, u.an.buy, L(u)) : "").join("");
  // 핵심(항상 보임): 대표가·등락·평형별 최근가·최저호가·🎯저점 상태·목표가·경고
  // 자세히(접힘): 평단가·상대가치·시세/급매/과거검증·수급·변동 참고범위
  return `
    <div class="card" data-key="${esc(hl.key)}" data-complex="${esc(complex)}" data-region="${esc(region)}">
      <h3>${esc(complex)} ${recBadgeOf(hl)}</h3>
      <div class="band">${esc(umds)} · 실거래 ${total}건${multi ? ` · 평형 ${units.length}개` : ` · ${hl.label}`}${aptNote}</div>
      <div class="price">${fmtMoney(hl.last.amount)}원 <span class="meta">실거래</span>`
      + (multi ? ` <span style="color:#9ca3af;font-size:12px">(${hl.label} 기준)</span>` : "") + `</div>
      <div>${diffHtml} <span class="meta">· ${hl.last.date.slice(2)} · ${hl.last.floor || "?"}층</span></div>
      ${areaBreak}
      ${askHtml}
      ${buyBriefHtml}
      ${targetHtml}
      ${warnHtml}
      <div class="more">
        ${pyeongHtml}
        ${relHtml}
        ${buyHtml}
        ${units.map(u => u.an && u.an.buy ? jeonseRealHtml(complex, u.area, u.an.buy.fair, L(u)) : "").join("")}
        ${supplyHtml}
        ${bandHtml}
      </div>
      <div class="more-toggle">${MORE_OPEN}</div>
      <div class="selhint">▸ ${multi ? "클릭하면 단지 전체 내역 + 대표 평형 차트 · 평형 이름을 누르면 그 평형만" : "클릭하면 이 단지로 차트·내역 보기"}</div>
    </div>`;
}

// 단지(config)별 카드 1장 — 호가 카드와 같은 단위
const MORE_OPEN = "▾ 자세히 보기 (평단가·시세·수급·변동범위)", MORE_CLOSE = "▴ 접기";
function setDealOpen(card, open) {
  card.classList.toggle("open", open);
  const t = card.querySelector(".more-toggle");
  if (t) t.textContent = open ? MORE_CLOSE : MORE_OPEN;
}
function toggleAllDeals() {
  const cards = [...cardsEl.querySelectorAll(".card")];
  const open = !cards.every(c => c.classList.contains("open"));
  cards.forEach(c => setDealOpen(c, open));
  document.getElementById("dealExpandAll").textContent = open ? "▴ 모두 접기" : "▾ 모두 펼치기";
}
// 카드 단위는 '단지×면적대'(analytics·호가·목표가와 같은 키). groups는 등록명(apt_nm)×면적이라,
// 한 단지가 등록명 2개로 갈리면 같은 평형이 두 줄로 중복되므로 여기서 합친다(차트는 최근 거래 쪽 그룹).
const dealsByUnit = {};
Object.values(groups).forEach(g => {
  const a = activeOf(g);
  if (!a.length) return;
  const uk = a[0].complex + "|" + Math.floor(a[0].area);
  (dealsByUnit[uk] = dealsByUnit[uk] || []).push(...g);
});
const unitsByComplex = {};
Object.values(dealsByUnit).forEach(list => {
  const g = list.slice().sort((a, b) => a.date.localeCompare(b.date));   // 안정 정렬(같은 날은 원래 순서)
  const u = unitStats(groupKey(activeOf(g).slice(-1)[0]), g);
  (unitsByComplex[u.last.complex] = unitsByComplex[u.last.complex] || []).push(u);
});
let __cardRegion = null;
Object.keys(unitsByComplex)
  .sort((a, b) => regionOf(a).localeCompare(regionOf(b)) || a.localeCompare(b))
  .forEach(complex => {
  const units = unitsByComplex[complex].sort((a, b) => a.area - b.area
    || String(a.last.apt_nm).localeCompare(String(b.last.apt_nm)));
  const __region = regionOf(complex);
  if (__region !== __cardRegion) {
    __cardRegion = __region;
    cardsEl.insertAdjacentHTML("beforeend", `<div class="region-head" data-region="${esc(__region)}"><span>📍 ${esc(__region)}</span>` +
      `<span class="reg-move"><button type="button" data-regmove="-1">▲</button>` +
      `<button type="button" data-regmove="1">▼</button></span></div>`);
  }
  cardsEl.insertAdjacentHTML("beforeend", dealCardHtml(complex, __region, units));
});

// 밴드 한계 고지 — 예측으로 오독하지 않도록 카드 아래에 항상 노출
(function bandCaveat() {
  const c = (ANALYTICS.caveats || []);
  if (!c.length || !Object.keys(ANALYTICS.units || {}).length) return;
  const el = document.getElementById("bandCaveat");
  el.innerHTML = "<b>📐 지표를 읽는 법</b><ul style='margin:6px 0 0;padding-left:18px'>"
    + c.map(x => `<li>${esc(x)}</li>`).join("") + "</ul>";
  el.style.display = "";
})();

// 카드 클릭 → 가격추이(차트)·거래내역(표)을 그 단지로 필터. 카드 안 '평형 이름'을 누르면 그 평형만.
// 같은 대상을 다시 누르면 해제(토글).
let selCardKey = null;
function clearCardSel() {
  selCardKey = null;
  cardsEl.querySelectorAll(".card.sel, .uchip.sel").forEach(c => c.classList.remove("sel"));
}
cardsEl.addEventListener("click", e => {
  const card = e.target.closest(".card");
  if (!card) return;
  if (e.target.closest(".more-toggle")) {           // 펼치기/접기만 — 선택·스크롤은 하지 않음
    setDealOpen(card, !card.classList.contains("open"));
    return;
  }
  const ub = e.target.closest(".uchip");            // 평형 이름(칩) → 그 평형만
  const selKey = ub ? "U:" + ub.dataset.key : "C:" + card.dataset.complex;
  if (selCardKey === selKey) {                      // 토글 해제 → 기본(전체)로 복귀
    clearCardSel();
    if (sel.options.length) { sel.value = sel.options[0].value; drawChart(sel.value); }
    aptSel.value = "__all__"; fillAreaSel("__all__"); renderTable();
    return;
  }
  clearCardSel();
  selCardKey = selKey;
  card.classList.add("sel");
  const key = ub ? ub.dataset.key : card.dataset.key;
  // 차트는 평형 1개만 그린다 — 카드 클릭이면 대표 평형(가장 최근 계약)을 그리므로 그 칩을 표시해 알 수 있게
  const chip = ub || [...card.querySelectorAll(".uchip")].find(c => c.dataset.key === key);
  if (chip) chip.classList.add("sel");
  if ([...sel.options].some(o => o.value === key)) { sel.value = key; drawChart(key); }
  aptSel.value = card.dataset.complex; fillAreaSel(ub ? ub.dataset.py : "__all__"); renderTable();
  document.getElementById("chart").scrollIntoView({ behavior: "smooth", block: "center" });
});

// ============================== 가격 추이 차트 ==============================
const sel = document.getElementById("groupSel");
Object.keys(groups).sort().filter(k => activeOf(groups[k]).length >= 1)
  .forEach(k => sel.insertAdjacentHTML("beforeend",
    `<option value="${k}">${k} (${activeOf(groups[k]).length}건)</option>`));

function drawChart(key) {
  const data = activeOf(groups[key] || []);
  const el = document.getElementById("chart");
  if (!data.length) { el.innerHTML = "<div class='legend'>데이터 없음</div>"; return; }
  const W = 880, H = 330, P = {l: 78, r: 58, t: 26, b: 42};
  const xs = data.map(d => new Date(d.date).getTime());
  const ys = data.map(d => d.amount);
  const x0 = Math.min(...xs), x1 = Math.max(...xs) || x0 + 1;
  const yMin = Math.min(...ys), yMax = Math.max(...ys);
  const pad = Math.max((yMax - yMin) * 0.18, yMax * 0.03, 500);
  const y0 = yMin - pad, y1 = yMax + pad;
  const X = t => xs.length > 1 && x1 > x0
    ? P.l + (t - x0) / (x1 - x0) * (W - P.l - P.r) : (P.l + W - P.r) / 2;
  const Y = v => H - P.b - (v - y0) / (y1 - y0) * (H - P.t - P.b);
  const pts = data.map(d => [X(new Date(d.date).getTime()), Y(d.amount)]);
  let s = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;max-width:${W}px">`;
  s += `<defs><linearGradient id="gradDeal" x1="0" y1="0" x2="0" y2="1">`
     + `<stop offset="0" stop-color="#0f766e" stop-opacity="0.20"/>`
     + `<stop offset="1" stop-color="#0f766e" stop-opacity="0"/></linearGradient></defs>`;
  for (let i = 0; i <= 4; i++) {
    const v = y0 + (y1 - y0) * i / 4, y = Y(v);
    s += `<line x1="${P.l}" y1="${y}" x2="${W - P.r}" y2="${y}" stroke="#eef2f7"/>`
       + `<text x="${P.l - 8}" y="${y + 4}" text-anchor="end" font-size="11" fill="#9ca3af">${fmtMoney(Math.round(v))}</text>`;
  }
  if (pts.length > 1) {
    const poly = pts.map(p => p.join(",")).join(" ");
    s += `<polygon points="${pts[0][0]},${H - P.b} ${poly} ${pts[pts.length - 1][0]},${H - P.b}" fill="url(#gradDeal)"/>`;
    s += `<polyline points="${poly}" fill="none" stroke="#0f766e" stroke-width="2.5" stroke-linejoin="round"/>`;
  }
  data.forEach((d, i) => {
    s += `<circle cx="${pts[i][0]}" cy="${pts[i][1]}" r="3.5" fill="#0f766e">`
       + `<title>${d.date} · ${d.floor || "?"}층 · ${fmtMoney(d.amount)}원</title></circle>`;
  });
  // 최고·최저 지점 라벨 (표본 3건 이상)
  if (data.length >= 3 && yMax !== yMin) {
    const mi = ys.indexOf(yMax), ni = ys.indexOf(yMin);
    s += `<text x="${pts[mi][0]}" y="${pts[mi][1] - 9}" text-anchor="middle" font-size="10" fill="#dc2626">최고 ${fmtMoney(yMax)}</text>`;
    s += `<text x="${pts[ni][0]}" y="${pts[ni][1] + 16}" text-anchor="middle" font-size="10" fill="#2563eb">최저 ${fmtMoney(yMin)}</text>`;
  }
  // 최신 거래 강조 + 값 배지
  const last = data[data.length - 1], lx = pts[pts.length - 1][0], ly = pts[pts.length - 1][1];
  s += `<circle cx="${lx}" cy="${ly}" r="5.5" fill="#0f766e" stroke="#fff" stroke-width="2"/>`;
  const lbl = fmtMoney(last.amount) + "원", bw = lbl.length * 7 + 16;
  let bx = lx + 10; if (bx + bw > W - 2) bx = lx - 10 - bw;
  const by = Math.min(Math.max(ly - 11, P.t), H - P.b - 22);
  s += `<rect x="${bx}" y="${by}" width="${bw}" height="22" rx="6" fill="#0f766e"/>`
     + `<text x="${bx + bw / 2}" y="${by + 15}" text-anchor="middle" font-size="12" fill="#fff" font-weight="700">${lbl}</text>`;
  let lastLx = -999;
  data.forEach((d, i) => {
    if (i !== data.length - 1 && pts[i][0] - lastLx < 60) return;
    lastLx = pts[i][0];
    s += `<text x="${pts[i][0]}" y="${H - P.b + 18}" text-anchor="middle" font-size="11" fill="#9ca3af">${d.date.slice(2)}</text>`;
  });
  s += "</svg>";
  el.innerHTML = s + `<div class="legend"><span style="color:#0f766e">●</span> 실거래 추이 · 최신가 강조 · 점에 마우스를 올리면 층·금액. 해제 거래 제외.</div>`;
}
sel.addEventListener("change", () => { clearCardSel(); drawChart(sel.value); });
if (sel.options.length) { sel.value = sel.options[0].value; drawChart(sel.value); }

// ============================== 거래 내역 (단지·평형 필터 + 정렬) ==============================
const aptSel = document.getElementById("aptSel");
const areaSel = document.getElementById("areaSel");
const sortSel = document.getElementById("sortSel");
const dealComplexes = [...new Set(DEALS.map(d => d.complex || d.apt_nm))].sort();
aptSel.insertAdjacentHTML("beforeend", `<option value="__all__">전체 단지</option>`);
dealComplexes.forEach(n => {
  const cnt = DEALS.filter(d => (d.complex || d.apt_nm) === n).length;
  aptSel.insertAdjacentHTML("beforeend", `<option value="${esc(n)}">${esc(n)} (${cnt}건)</option>`);
});
const inApt = d => aptSel.value === "__all__" || (d.complex || d.apt_nm) === aptSel.value;
// 평형 선택 상자 채우기(매매·호가 공통) — list에 있는 평형만, 작은 평형부터. keep이 없으면 '전체 평형'
function fillPyeongSelect(selEl, list, keep) {
  const m = {};
  list.forEach(x => {
    const k = pyKeyOf(x);
    const o = m[k] = m[k] || { n: pyNumOf(x), areas: new Set(), cnt: 0 };
    o.areas.add(Math.floor(x.area)); o.cnt++;
  });
  selEl.innerHTML = `<option value="__all__">전체 평형</option>` + Object.entries(m)
    .sort((a, b) => a[1].n - b[1].n || a[0].localeCompare(b[0]))
    .map(([k, o]) => `<option value="${esc(k)}">${esc(k)}`
      + (k.endsWith("평") ? ` · ${[...o.areas].sort((x, y) => x - y).join("/")}㎡` : "")
      + ` (${o.cnt}건)</option>`).join("");
  selEl.value = m[keep] ? keep : "__all__";
}
// 매매 평형 목록 = 선택한 단지에 있는 평형만. want를 주면 그 값, 없으면 현재 선택을 유지
function fillAreaSel(want) {
  fillPyeongSelect(areaSel, DEALS.filter(inApt), want !== undefined ? want : areaSel.value);
}

function rowHtml(d) {
  const g = activeOf(groups[groupKey(d)]);
  const idx = g.indexOf(d);     // 객체 참조로 조회(동일 값 중복 행에서도 정확)
  let diff = "—";
  if (!d.cancelled && idx > 0) {
    const dv = d.amount - g[idx - 1].amount;
    const pct = (dv / g[idx - 1].amount * 100).toFixed(1);
    diff = dv > 0 ? `<span class="diff-up">+${fmtMoney(dv)} (+${pct}%)</span>`
         : dv < 0 ? `<span class="diff-down">${fmtMoney(dv)} (${pct}%)</span>` : "보합";
  }
  const note = d.cancelled ? '<span class="badge">해제</span>'
    : [esc(d.dealing_gbn || ""), regHtml(d), partyHtml(d)].filter(Boolean).join(" ");
  return `
    <tr class="${d.cancelled ? "cancelled" : ""}">
      <td>${d.date}</td><td>${esc(d.complex || d.apt_nm)}</td><td>${areaCell(d.complex, d.area)}</td>
      <td>${d.apt_dong ? esc(d.apt_dong) + "동 " : ""}${esc(d.floor || "?")}층</td><td><b>${fmtMoney(d.amount)}</b></td>
      <td>${diff}</td>
      <td>${note}</td>
    </tr>`;
}

// 등기 상태(국토부 등기일). 재확인 범위 밖이거나 아직 한 번도 확인 안 된 거래의 미등기는 '모름'이라 표시하지 않는다.
const REG_LATE_DAYS = 120;   // 2026-12 실측: 등기된 129건 중 계약 후 120일 넘긴 건 2.3%(중앙 82일, 최장 140일)
function regHtml(d) {
  if (d.rgst_date) return `<span class="reg-note" title="등기일 ${d.rgst_date}">등기 ${d.rgst_date.slice(5).replace("-", ".")}</span>`;
  if (d.rgst_date !== "" || !REG_CHECKED.since || d.date < REG_CHECKED.since) return "";
  const n = Math.round((new Date(REG_CHECKED.on) - new Date(d.date)) / 86400000);
  return n > REG_LATE_DAYS
    ? `<span class="badge reg-late" title="${REG_CHECKED.on} 확인 기준. 잔금이 늦은 거래일 수도 있음">미등기 ${n}일</span>`
    : `<span class="reg-note" title="${REG_CHECKED.on} 확인 기준">등기 전</span>`;
}
// 매수·매도자가 개인이 아니면(법인·공공기관 등) 표시 — 시세와 다른 조건의 거래일 수 있음
function partyHtml(d) {
  const t = [];
  if (d.sler_gbn && d.sler_gbn !== "개인") t.push(`매도 ${esc(d.sler_gbn)}`);
  if (d.buyer_gbn && d.buyer_gbn !== "개인") t.push(`매수 ${esc(d.buyer_gbn)}`);
  return t.length ? `<span class="reg-note">${t.join(" · ")}</span>` : "";
}
document.getElementById("regRange").textContent = REG_CHECKED.since
  ? `확인 범위: ${REG_CHECKED.since} 이후 계약분(${REG_CHECKED.on} 확인). 그보다 오래된 거래의 미등기는 표시하지 않습니다.`
  : "등기 확인 기록이 아직 없습니다.";

function renderTable() {
  const area = areaSel.value, sort = sortSel.value;
  // reverse 후 안정 정렬 → 같은 날 거래는 원본 뒤쪽이 먼저. 카드의 '최신 거래'(마지막 원소)와 같은 건을 가리키게 함
  const list = DEALS.slice().reverse().filter(d => inApt(d) && (area === "__all__" || pyKeyOf(d) === area));
  const byDate = (a, b) => b.date.localeCompare(a.date);
  let html = "";
  if (sort === "pyeong" || sort === "complex") {
    // 묶음 보기: 평형별(작은 평형부터) 또는 단지별. 묶음 안은 최신순.
    const gk = sort === "pyeong" ? pyKeyOf : (d => d.complex || d.apt_nm);
    const gs = {};
    list.forEach(d => (gs[gk(d)] = gs[gk(d)] || []).push(d));
    Object.keys(gs).sort(sort === "pyeong"
        ? (a, b) => pyNumOf(gs[a][0]) - pyNumOf(gs[b][0]) || a.localeCompare(b)
        : (a, b) => a.localeCompare(b))
      .forEach(k => {
        const rows = gs[k].sort(byDate);
        const act = rows.filter(d => !d.cancelled);
        const cs = new Set(rows.map(d => d.complex || d.apt_nm));
        // 여러 단지가 섞인 평형 묶음엔 '최신가'를 붙이지 않는다(다른 단지 가격을 대표값처럼 보이게 함)
        const info = cs.size > 1 ? ` · 단지 ${cs.size}곳`
                   : act.length ? ` · 최신 ${fmtMoney(act[0].amount)}원 (${act[0].date})` : "";
        html += `<tr class="grp"><td colspan="7">${sort === "pyeong" ? "📐" : "📍"} ${esc(k)} — ${rows.length}건${info}</td></tr>`
              + rows.map(rowHtml).join("");
      });
  } else {
    const cmp = sort === "amt_desc" ? (a, b) => b.amount - a.amount || byDate(a, b)
              : sort === "amt_asc"  ? (a, b) => a.amount - b.amount || byDate(a, b) : byDate;
    html = list.slice().sort(cmp).map(rowHtml).join("");
  }
  document.getElementById("rows").innerHTML = html;
  document.getElementById("rowCnt").textContent = `${list.length}건 표시`;
}
aptSel.addEventListener("change", () => { clearCardSel(); fillAreaSel(); renderTable(); });
areaSel.addEventListener("change", () => { clearCardSel(); renderTable(); });
// 정렬 방식은 이 브라우저에 기억(새로고침해도 유지)
// localStorage가 막힌 브라우저(사이트 데이터 저장 차단 등)에선 접근 자체가 예외 → try로 감싼다(안 감싸면 이후 스크립트 전체 중단)
try { sortSel.value = localStorage.getItem("deal_sort") || "date"; } catch (e) {}
if (!sortSel.value) sortSel.value = "date";
sortSel.addEventListener("change", () => {
  renderTable();
  try { localStorage.setItem("deal_sort", sortSel.value); } catch (e) {}
});
fillAreaSel("__all__");
renderTable();

// ============================== 호가 탭 ==============================
(function quotesTab() {
  const hasQuotes = QUOTES.length > 0;
  document.getElementById("quotesEmpty").style.display = hasQuotes ? "none" : "";
  document.getElementById("quotesBody").style.display = hasQuotes ? "" : "none";
  // 헤더에 호가 마지막 수집 시각 표시 (가격 변동이 없어도 '언제 수집했는지' 보이도록)
  if (QUOTES_META.last_run) {
    document.getElementById("quotesRunHdr").textContent =
      " · 호가 수집: " + QUOTES_META.last_run.slice(0, 16).replace("T", " ");
  }
  if (QUOTES_META.tracking_since) {
    document.getElementById("qTrackSince").textContent =
      "· 호가 추적 시작 " + QUOTES_META.tracking_since;
  }
  if (!hasQuotes) return;

  const runDate = (QUOTES_META.last_run || "").slice(0, 10);
  const dayMs = 86400000;
  const isRecent = iso => runDate && iso &&
    (new Date(runDate) - new Date(iso.slice(0, 10))) <= 7 * dayMs;
  // 호가 탭 전체는 '매매(A1)'만 다룬다. 전세(B1)는 아래 별도 집계로 분리(가격 척도가 달라 섞으면 안 됨).
  const byComplex = {};
  SALE_Q.forEach(q => (byComplex[q.complex] = byComplex[q.complex] || []).push(q));
  const jeonseBy = {};
  JEONSE_Q.filter(q => q.status === "active")
    .forEach(q => (jeonseBy[q.complex] = jeonseBy[q.complex] || []).push(q));
  const complexNames = [...new Set(Object.keys(byComplex).concat(Object.keys(jeonseBy)))].sort();
  complexNames.forEach(n => { byComplex[n] = byComplex[n] || []; });
  const activeIn = list => list.filter(q => q.status === "active");
  // 매매 최신가 — '단지|면적대' 단위로 잡는다(단지 단위로 잡으면 다른 평형 거래와 비교돼 갭이 왜곡된다)
  const dealLatestUnit = {};
  DEALS.filter(d => !d.cancelled).forEach(d => {
    const k = d.complex + "|" + Math.floor(d.area);
    const c = dealLatestUnit[k];
    if (!c || d.date > c.date) dealLatestUnit[k] = d;
  });

  // ---- ① 요약 카드 (config 단지별)
  const qCardsEl = document.getElementById("qCards");
  let __qRegion = null;
  complexNames
    .filter(name => activeIn(byComplex[name]).length)
    .sort((a, b) => regionOf(a).localeCompare(regionOf(b)) || a.localeCompare(b))
    .forEach(name => {
    const act = activeIn(byComplex[name]);
    const __region = regionOf(name);
    if (__region !== __qRegion) {
      __qRegion = __region;
      qCardsEl.insertAdjacentHTML("beforeend", `<div class="region-head" data-region="${esc(__region)}"><span>📍 ${esc(__region)}</span>` +
      `<span class="reg-move"><button type="button" data-regmove="-1">▲</button>` +
      `<button type="button" data-regmove="1">▼</button></span></div>`);
    }
    const prices = act.map(q => q.price);
    const minP = Math.min(...prices);
    const maxP = Math.max(...prices);
    // #4 호가 범위(최저~최고) — 매도자 기대 분포
    const rangeHtml = maxP > minP
      ? `<div class="meta">호가 범위 ${fmtMoney(minP)} ~ ${fmtMoney(maxP)}</div>` : "";
    // #3 평단가(최저호가 기준) — 매매 카드와 동일 지표
    const cheap = act.reduce((a, b) => b.price < a.price ? b : a);
    const pyq = cheap.area ? Math.round(minP * 3.3058 / cheap.area) : 0;
    const pyeongQHtml = pyq ? `<div class="pyeong">최저호가 평단가 ${pyq.toLocaleString()}만/평</div>` : "";
    const newCnt = act.filter(q => isRecent(q.first_seen)).length;
    const cutCnt = act.filter(q => q.price_history && q.price_history.length >= 2 &&
      q.price_history[q.price_history.length - 1].price < q.price_history[q.price_history.length - 2].price).length;
    // 갭 비교는 '최저호가와 같은 면적대'의 최신 실거래와만 한다
    let gapHtml = "";
    const dl = dealLatestUnit[name + "|" + Math.floor(cheap.area)];
    if (dl) {
      const gap = minP - dl.amount, pct = (gap / dl.amount * 100).toFixed(1);
      const cls = gap > 0 ? "diff-up" : gap < 0 ? "diff-down" : "";
      gapHtml = `<div class="meta">${areaLabel(cheap.complex, cheap.area)} 최근 실거래 ${fmtMoney(dl.amount)} (${dl.date})` +
        ` → 최저호가 <span class="${cls}">${gap >= 0 ? "+" : ""}${fmtMoney(gap)} (${pct > 0 ? "+" : ""}${pct}%)</span></div>`;
    } else {
      gapHtml = `<div class="meta">해당 면적대 실거래 기록 없음</div>`;
    }
    const badge = (newCnt ? `🆕${newCnt} ` : "") + (cutCnt ? `🔻${cutCnt}` : "");

    // 🎯 목표가 — 이 단지에 설정된 면적대 중 하나라도 있으면 상태 표시
    let qTargetHtml = "";
    Object.keys(TARGETS).filter(k => k.startsWith(name + "|")).forEach(k => {
      const area = k.split("|")[1], tgt = TARGETS[k];
      const cand = act.filter(q => Math.floor(q.area) === +area).map(q => q.price);
      if (!cand.length) return;
      const lo = Math.min(...cand);
      qTargetHtml += lo <= tgt
        ? `<div class="meta" style="color:#15803d;font-weight:700">🎯 ${areaLabel(name, area)} 목표가 도달! ${fmtMoney(lo)} ≤ ${fmtMoney(tgt)}</div>`
        : `<div class="meta">🎯 ${areaLabel(name, area)} 목표 ${fmtMoney(tgt)} — 최저호가와 <b>${fmtMoney(lo - tgt)}</b> 차이</div>`;
    });

    // 📦 수급(재고개월) — 매물 ÷ 최근 6개월 월평균 실거래. 협상력 판단 지표
    let qSupplyHtml = "";
    {
      const cut = new Date(Date.now() - 183 * 86400000).toISOString().slice(0, 10);
      const monthly = DEALS.filter(d => !d.cancelled && d.complex === name && d.date >= cut).length / 6;
      if (monthly > 0) {
        const homes = homeCount(act);                 // 같은 집 중복 매물은 한 번만
        const inv = homes / monthly;
        const b = inv < 1 ? `<span class="badge" style="background:#fee2e2;color:#b91c1c">🔥 품귀</span>`
                : inv > 4 ? `<span class="badge" style="background:#fdf4e3;color:#9a6b1f">⚠ 적체</span>`
                : `<span class="badge" style="background:#f1f5f9;color:#475569">보통</span>`;
        qSupplyHtml = `<div class="meta">📦 수급 ${b} 재고 <b>${inv.toFixed(1)}개월</b>`
          + ` <span style="color:#9ca3af">(매물 ${homes}세대·중개 ${act.length}건 ÷ 월평균 거래 ${monthly.toFixed(1)}건)</span></div>`;
      }
    }

    // 🔑 전세가율 — 같은 면적대끼리만(전세/매매 모두 최저호가 기준). 면적대가 섞이면 무의미하다.
    let jeonseHtml = "";
    {
      const ca = Math.floor(cheap.area);
      const js = (jeonseBy[name] || []).filter(q => Math.floor(q.area) === ca);
      const sameAreaSale = act.filter(q => Math.floor(q.area) === ca).map(q => q.price);
      if (js.length && sameAreaSale.length) {
        const jlo = Math.min(...js.map(q => q.price)), slo = Math.min(...sameAreaSale);
        jeonseHtml = `<div class="meta">🔑 ${areaLabel(name, ca)} 전세 최저호가 ${fmtMoney(jlo)} · 호가 전세가율 `
          + `<b>${(jlo / slo * 100).toFixed(0)}%</b> <span style="color:#9ca3af">(갭 ${fmtMoney(slo - jlo)})</span></div>`;
      }
    }
    // 면적대가 2개 이상이면 '최저호가'가 어느 평형인지 밝혀 오독을 막는다
    const areasIn = [...new Set(act.map(q => Math.floor(q.area)))].sort((a, b) => a - b);
    const minAreaLabel = areasIn.length > 1
      ? ` <span style="color:#9ca3af;font-size:12px">(${areaLabel(cheap.complex, cheap.area)} 기준)</span>` : "";
    const areaBreak = areasIn.length > 1
      ? `<div class="meta">면적대별 최저: ` + areasIn.map(a => {
          const lo = Math.min(...act.filter(q => Math.floor(q.area) === a).map(q => q.price));
          return `${areaLabel(name, a)} <b>${fmtMoney(lo)}</b>`;
        }).join(" · ") + `</div>` : "";

    const qBuyHtml = areasIn.map(a => {
      const u = (ANALYTICS.units || {})[name + "|" + a];
      return u && u.buy ? buyBlock(name, a, u.buy) : "";
    }).join("");

    qCardsEl.insertAdjacentHTML("beforeend", `
      <div class="card" data-name="${esc(name)}" data-complex="${esc(name)}" data-region="${esc(__region)}">
        <h3>${esc(name)}</h3>
        <div class="band">활성 매물 ${act.length}건 ${badge ? "· " + badge : ""}</div>
        <div class="price">${fmtMoney(minP)}원 <span class="meta">최저호가</span>${minAreaLabel}</div>
        ${areaBreak}
        ${rangeHtml}
        ${pyeongQHtml}
        ${gapHtml}
        ${qTargetHtml}
        ${qBuyHtml}
        ${qSupplyHtml}
        ${jeonseHtml}
        ${areasIn.map(a => {
          const u = (ANALYTICS.units || {})[name + "|" + a];
          return u && u.buy ? jeonseRealHtml(name, a, u.buy.fair, areaLabel(name, a) + " ") : "";
        }).join("")}
        <div class="selhint">▸ 클릭하면 이 단지로 호가추이·목록 보기</div>
      </div>`);
  });

  // ---- ② 호가 추이 차트 (config 단지별: 일별 최저/평균 호가 + 실거래 오버레이)
  const qSel = document.getElementById("qGroupSel");
  complexNames.forEach(n => {
    if (activeIn(byComplex[n]).length || byComplex[n].length)
      qSel.insertAdjacentHTML("beforeend", `<option value="${esc(n)}">${esc(n)}</option>`);
  });
  function priceAsOf(q, d) {
    let p = null;
    for (const h of (q.price_history || [])) { if (h.date <= d) p = h.price; else break; }
    return p;
  }
  function drawQChart(name) {
    const list = byComplex[name] || [];
    const el = document.getElementById("qChart");
    const dates = new Set();
    list.forEach(q => (q.price_history || []).forEach(h => dates.add(h.date)));
    if (runDate) dates.add(runDate);
    const xdates = [...dates].sort();
    // 일별 최저/평균 호가
    const series = xdates.map(d => {
      const ps = [];
      list.forEach(q => {
        const born = (q.first_seen || "").slice(0, 10);
        const gone = q.gone_date;
        if (born && born > d) return;
        if (gone && gone <= d) return;
        const p = priceAsOf(q, d);
        if (p != null) ps.push(p);
      });
      return ps.length ? { d, min: Math.min(...ps), avg: ps.reduce((a, b) => a + b, 0) / ps.length } : null;
    }).filter(Boolean);
    const deals = DEALS.filter(d => d.complex === name && !d.cancelled);
    if (!series.length && !deals.length) { el.innerHTML = "<div class='legend'>데이터 없음</div>"; return; }
    const W = 880, H = 330, P = { l: 78, r: 58, t: 26, b: 42 };
    const allT = series.map(s => new Date(s.d).getTime())
      .concat(deals.map(d => new Date(d.date).getTime()));
    const allV = series.flatMap(s => [s.min, s.avg]).concat(deals.map(d => d.amount));
    const x0 = Math.min(...allT), x1 = Math.max(...allT) || x0 + 1;
    const vMin = Math.min(...allV), vMax = Math.max(...allV);
    const pad = Math.max((vMax - vMin) * 0.18, vMax * 0.03, 500);
    const y0 = vMin - pad, y1 = vMax + pad;
    const X = t => x1 > x0 ? P.l + (t - x0) / (x1 - x0) * (W - P.l - P.r) : (P.l + W - P.r) / 2;
    const Y = v => H - P.b - (v - y0) / (y1 - y0) * (H - P.t - P.b);
    let s = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;max-width:${W}px">`;
    s += `<defs><linearGradient id="gradQ" x1="0" y1="0" x2="0" y2="1">`
       + `<stop offset="0" stop-color="#0f766e" stop-opacity="0.18"/>`
       + `<stop offset="1" stop-color="#0f766e" stop-opacity="0"/></linearGradient></defs>`;
    for (let i = 0; i <= 4; i++) {
      const v = y0 + (y1 - y0) * i / 4, y = Y(v);
      s += `<line x1="${P.l}" y1="${y}" x2="${W - P.r}" y2="${y}" stroke="#eef2f7"/>`
        + `<text x="${P.l - 8}" y="${y + 4}" text-anchor="end" font-size="11" fill="#9ca3af">${fmtMoney(Math.round(v))}</text>`;
    }
    const mpts = series.map(s2 => [X(new Date(s2.d).getTime()), Y(s2.min)]);
    if (mpts.length > 1) {
      const poly = mpts.map(p => p.join(",")).join(" ");
      s += `<polygon points="${mpts[0][0]},${H - P.b} ${poly} ${mpts[mpts.length - 1][0]},${H - P.b}" fill="url(#gradQ)"/>`;
      s += `<polyline points="${poly}" fill="none" stroke="#0f766e" stroke-width="2.5" stroke-linejoin="round"/>`;
      const apoly = series.map(s2 => `${X(new Date(s2.d).getTime())},${Y(s2.avg)}`).join(" ");
      s += `<polyline points="${apoly}" fill="none" stroke="#94a3b8" stroke-width="1.8" stroke-dasharray="4 3"/>`;
    }
    series.forEach((s2, i) => {
      s += `<circle cx="${mpts[i][0]}" cy="${mpts[i][1]}" r="3.5" fill="#0f766e">`
        + `<title>${s2.d} · 최저호가 ${fmtMoney(s2.min)}원</title></circle>`;
    });
    deals.forEach(d => {
      const cx = X(new Date(d.date).getTime()), cy = Y(d.amount);
      s += `<circle cx="${cx}" cy="${cy}" r="4.5" fill="none" stroke="#dc2626" stroke-width="2">`
        + `<title>실거래 ${d.date} · ${fmtMoney(d.amount)}원</title></circle>`;
    });
    if (mpts.length) {     // 최신 최저호가 강조 + 값 배지
      const last = series[series.length - 1], lx = mpts[mpts.length - 1][0], ly = mpts[mpts.length - 1][1];
      s += `<circle cx="${lx}" cy="${ly}" r="5.5" fill="#0f766e" stroke="#fff" stroke-width="2"/>`;
      const lbl = fmtMoney(last.min) + "원", bw = lbl.length * 7 + 16;
      let bx = lx + 10; if (bx + bw > W - 2) bx = lx - 10 - bw;
      const by = Math.min(Math.max(ly - 11, P.t), H - P.b - 22);
      s += `<rect x="${bx}" y="${by}" width="${bw}" height="22" rx="6" fill="#0f766e"/>`
        + `<text x="${bx + bw / 2}" y="${by + 15}" text-anchor="middle" font-size="12" fill="#fff" font-weight="700">${lbl}</text>`;
    }
    let lastLabelX = -999;
    series.forEach((s2, i) => {
      const lx = X(new Date(s2.d).getTime());
      if (i !== series.length - 1 && lx - lastLabelX < 60) return;
      lastLabelX = lx;
      s += `<text x="${lx}" y="${H - P.b + 18}" text-anchor="middle" font-size="11" fill="#9ca3af">${s2.d.slice(2)}</text>`;
    });
    s += "</svg>";
    el.innerHTML = s + `<div class="legend"><b style="color:#0f766e">▬</b> 최저호가 · <span style="color:#94a3b8">┄</span> 평균호가 · <span style="color:#dc2626">○</span> 실거래(체결) · 최신 최저호가 강조. 점에 마우스를 올리면 상세.</div>`;
  }
  qSel.addEventListener("change", () => { clearQCardSel(); drawQChart(qSel.value); });
  if (qSel.options.length) { qSel.value = qSel.options[0].value; drawQChart(qSel.value); }

  // ---- ③ 현재 호가 목록 (unit_key 묶음)
  const qAptSel = document.getElementById("qAptSel");
  qAptSel.insertAdjacentHTML("beforeend", `<option value="__all__">전체 단지</option>`);
  complexNames.forEach(n => {
    const cnt = activeIn(byComplex[n]).length;
    qAptSel.insertAdjacentHTML("beforeend", `<option value="${esc(n)}">${esc(n)} (활성 ${cnt})</option>`);
  });
  function qChangeBadge(q) {
    const h = q.price_history || [];
    if (h.length < 2) return "";
    const dv = h[h.length - 1].price - h[h.length - 2].price;
    const pct = (dv / h[h.length - 2].price * 100).toFixed(1);
    return dv < 0 ? `<span class="diff-down">${fmtMoney(dv)} (${pct}%)</span>`
         : dv > 0 ? `<span class="diff-up">+${fmtMoney(dv)} (+${pct}%)</span>` : "보합";
  }
  function statusNote(q) {   // 비고용: 상태 배지(없으면 빈 문자열)
    if (q.status === "gone") return `<span class="badge">내려감</span>`;
    const b = [];
    if (isRecent(q.first_seen)) b.push(`<span class="badge" style="background:#dcfce7;color:#15803d">신규</span>`);
    if (q.relisted_count || q.relist_of) b.push(`<span class="badge" style="background:#e0e7ff;color:#4338ca">재등록</span>`);
    return b.join(" ");
  }
  function qReps(list) {
    // unit_key로 묶고 대표(최저가→확인일 최신→article_no) 선택
    const groups = {};
    list.forEach(q => {
      const k = q.unit_key_confident ? q.unit_key : "solo:" + q.article_no;
      (groups[k] = groups[k] || []).push(q);
    });
    return Object.values(groups).map(g => {
      g.sort((a, b) => a.price - b.price ||
        (b.confirm_ymd || "").localeCompare(a.confirm_ymd || "") ||
        a.article_no.localeCompare(b.article_no));
      return g;
    }).sort((a, b) => a[0].price - b[0].price);
  }
  // 매매 거래내역과 동일한 형식: 확인일 | 단지 | 전용 | 동·층 | 호가 | 직전대비 | 비고
  const qAreaSel = document.getElementById("qAreaSel");
  const qSortSel = document.getElementById("qSortSel");
  const qShowGoneEl = document.getElementById("qShowGone");
  const qInApt = q => qAptSel.value === "__all__" || q.complex === qAptSel.value;
  const qVisible = q => qInApt(q) && (qShowGoneEl.checked || q.status === "active");
  function fillQAreaSel(want) {
    fillPyeongSelect(qAreaSel, SALE_Q.filter(qVisible), want !== undefined ? want : qAreaSel.value);
  }
  function renderQTable() {
    const area = qAreaSel.value, sort = qSortSel.value;
    const tbody = document.getElementById("qRows");
    tbody.innerHTML = "";
    let shown = 0;
    // 매매 호가만 — 예전엔 '전체 단지'에서 QUOTES(전세 포함)를 써서 전세 호가가 매매처럼 섞였다
    const reps = qReps(SALE_Q.filter(q => qVisible(q) && (area === "__all__" || pyKeyOf(q) === area)));
    const byDate = groups => groups.slice().sort((a, b) =>     // 최신순(확인일 desc), 동률 시 저가순
      (b[0].confirm_ymd || "").localeCompare(a[0].confirm_ymd || "") || a[0].price - b[0].price);
    const byPrice = groups => groups.slice().sort((a, b) =>    // 저가순, 동률 시 최신 확인일
      a[0].price - b[0].price || (b[0].confirm_ymd || "").localeCompare(a[0].confirm_ymd || ""));

    function emitReps(groups) {
      groups.forEach(group => {
        const rep = group[0], n = group.length;
        const dongFloor = `${rep.building_name !== "?" ? esc(rep.building_name) + "동 " : ""}${esc(rep.floor_self) || "?"}층`;
        const dupBadge = n > 1 ? ` <span class="badge" style="background:#f1f5f9;color:#475569;cursor:pointer">+${n - 1}곳</span>` : "";
        // 📌 관심매물 / 🎯 목표가 도달 배지 — 협상 대상을 목록에서 바로 식별
        const pin = group.some(q => WATCH.has(String(q.article_no)))
          ? `<span class="badge" style="background:#e0e7ff;color:#4338ca">📌 관심</span> ` : "";
        const tg = TARGETS[rep.complex + "|" + Math.floor(rep.area)];
        const tgBadge = (tg != null && rep.price <= tg)
          ? `<span class="badge" style="background:#dcfce7;color:#15803d">🎯 목표가</span> ` : "";
        const note = [pin + tgBadge + statusNote(rep), rep.direction ? esc(rep.direction) + "향" : "", esc(rep.realtor)]
          .filter(Boolean).join(" · ") + dupBadge;
        tbody.insertAdjacentHTML("beforeend", `
          <tr class="${rep.status === "gone" ? "cancelled" : ""}" ${n > 1 ? `style="cursor:pointer" onclick="this.nextElementSibling.style.display=this.nextElementSibling.style.display==='none'?'':'none'"` : ""}>
            <td>${fmtYmd(rep.confirm_ymd)}</td><td>${esc(rep.complex)}</td>
            <td>${areaCell(rep.complex, rep.area)}</td><td>${dongFloor}</td>
            <td><b>${fmtMoney(rep.price)}</b></td><td>${qChangeBadge(rep) || "—"}</td>
            <td>${note}</td>
          </tr>`);
        if (n > 1) {
          // 펼침 행에 매물번호를 노출 — config의 watch에 넣을 값을 여기서 복사한다
          const inner = group.map(q =>
            `<div style="padding:2px 0">· ${fmtMoney(q.price)}원 — ${esc(q.realtor) || "?"} (${fmtYmd(q.confirm_ymd)}) ${qChangeBadge(q)}`
            + ` <code style="font-size:11px;color:#9ca3af">#${esc(q.article_no)}</code></div>`).join("");
          tbody.insertAdjacentHTML("beforeend",
            `<tr style="display:none"><td></td><td colspan="6" style="color:var(--sub);font-size:12px">${inner}</td></tr>`);
        }
        shown += n;
      });
    }

    if (sort === "pyeong" || sort === "complex") {     // 묶음 보기(헤더 + 행)
      const keyOf = sort === "pyeong" ? (g => pyKeyOf(g[0])) : (g => g[0].complex);
      const bucket = {};
      reps.forEach(g => (bucket[keyOf(g)] = bucket[keyOf(g)] || []).push(g));
      Object.keys(bucket).sort(sort === "pyeong"
          ? (x, y) => pyNumOf(bucket[x][0][0]) - pyNumOf(bucket[y][0][0]) || x.localeCompare(y)
          : (x, y) => x.localeCompare(y))
        .forEach(k => {
          const gs = bucket[k];
          const act = gs.reduce((n, g) => n + g.filter(q => q.status === "active").length, 0);
          const live = gs.filter(g => g[0].status === "active").map(g => g[0].price);
          const cs = new Set(gs.map(g => g[0].complex));
          // 여러 단지가 섞인 평형 묶음엔 '최저'를 붙이지 않는다(다른 단지 가격이 대표값처럼 보임)
          const info = cs.size > 1 ? ` · 단지 ${cs.size}곳` : live.length ? ` · 최저 ${fmtMoney(Math.min(...live))}원` : "";
          tbody.insertAdjacentHTML("beforeend",
            `<tr class="grp"><td colspan="7">${sort === "pyeong" ? "📐" : "📍"} ${esc(k)} — 활성 ${act}건${info}</td></tr>`);
          emitReps(sort === "pyeong" ? byPrice(gs) : byDate(gs));
        });
    } else {
      emitReps(sort === "price_asc" ? byPrice(reps) : sort === "price_desc" ? byPrice(reps).reverse() : byDate(reps));
    }
    document.getElementById("qRowCnt").textContent = `${shown}건`;
  }
  function fmtYmd(s) { return s && s.length === 8 ? `${s.slice(2, 4)}.${s.slice(4, 6)}.${s.slice(6)}` : "-"; }
  qAptSel.addEventListener("change", () => { clearQCardSel(); fillQAreaSel(); renderQTable(); });
  qAreaSel.addEventListener("change", () => { clearQCardSel(); renderQTable(); });
  qShowGoneEl.addEventListener("change", () => { fillQAreaSel(); renderQTable(); });
  // 정렬 방식은 이 브라우저에 기억(새로고침해도 유지)
  try { qSortSel.value = localStorage.getItem("quote_sort") || "date"; } catch (e) {}
  if (!qSortSel.value) qSortSel.value = "date";
  qSortSel.addEventListener("change", () => {
    renderQTable();
    try { localStorage.setItem("quote_sort", qSortSel.value); } catch (e) {}
  });
  fillQAreaSel("__all__");
  renderQTable();

  // 호가 카드 클릭 → 호가추이·목록을 해당 단지로 필터(재클릭 시 해제, 토글)
  let selQCard = null;
  function clearQCardSel() {
    selQCard = null;
    qCardsEl.querySelectorAll(".card.sel").forEach(c => c.classList.remove("sel"));
  }
  qCardsEl.addEventListener("click", e => {
    const card = e.target.closest(".card");
    if (!card) return;
    const name = card.dataset.name;
    if (selQCard === name) {                          // 토글 해제 → 전체로 복귀
      clearQCardSel();
      if (qSel.options.length) { qSel.value = qSel.options[0].value; drawQChart(qSel.value); }
      qAptSel.value = "__all__"; fillQAreaSel("__all__"); renderQTable();
      return;
    }
    selQCard = name;
    qCardsEl.querySelectorAll(".card").forEach(c => c.classList.toggle("sel", c === card));
    if ([...qSel.options].some(o => o.value === name)) { qSel.value = name; drawQChart(name); }
    qAptSel.value = name; fillQAreaSel("__all__"); renderQTable();
    document.getElementById("qChart").scrollIntoView({ behavior: "smooth", block: "center" });
  });

  // ---- ③-b 📌 관심 매물 — config watch에 지정한 매물번호만 별도 추적
  (function watchSection() {
    if (!WATCH.size) return;
    const rows = QUOTES.filter(q => WATCH.has(String(q.article_no)));
    const tb = document.getElementById("watchRows");
    if (!rows.length) {
      tb.innerHTML = `<tr><td colspan="7" style="color:var(--sub)">`
        + `지정한 매물번호(${[...WATCH].map(esc).join(", ")})가 현재 수집 목록에 없습니다 — 내려갔거나 번호가 잘못됐을 수 있습니다.</td></tr>`;
    } else {
      rows.sort((a, b) => a.price - b.price).forEach(q => {
        const h = q.price_history || [];
        const trail = h.length >= 2
          ? h.map(x => fmtMoney(x.price)).join(" → ")
          : `<span style="color:var(--sub)">변동 없음</span>`;
        const st = q.status === "gone"
          ? `<span class="badge">내려감</span>`
          : `<span class="badge" style="background:#dcfce7;color:#15803d">추적중</span>`;
        const dongFloor = `${q.building_name !== "?" ? esc(q.building_name) + "동 " : ""}${esc(q.floor_self) || "?"}층`;
        tb.insertAdjacentHTML("beforeend", `
          <tr class="${q.status === "gone" ? "cancelled" : ""}">
            <td>${st}</td><td>${esc(q.complex)}</td><td>${areaCell(q.complex, q.area)}</td><td>${dongFloor}</td>
            <td><b>${fmtMoney(q.price)}</b></td><td>${trail}</td>
            <td><code style="font-size:11px">#${esc(q.article_no)}</code></td>
          </tr>`);
      });
    }
    document.getElementById("watchSec").style.display = "";
  })();

  // ---- ④ 호가 변동·소멸 이력
  const hist = [];
  QUOTES.forEach(q => {
    const h = q.price_history || [];
    for (let i = 1; i < h.length; i++) {
      hist.push({ date: h[i].date, q, kind: "change", from: h[i - 1].price, to: h[i].price });
    }
    if (q.status === "gone" && q.gone_date) hist.push({ date: q.gone_date, q, kind: "gone" });
  });
  hist.sort((a, b) => b.date.localeCompare(a.date));
  const hb = document.getElementById("qHistory");
  hist.slice(0, 200).forEach(e => {
    const q = e.q;
    const dongFloor = `${q.building_name !== "?" ? esc(q.building_name) + "동 " : ""}${esc(q.floor_self) || "?"}층`;
    let change, note;
    if (e.kind === "gone") {
      change = `<span style="color:#9ca3af">${fmtMoney(q.price)} → 내려감</span>`;
      note = `<span class="badge">소멸</span>`;
    } else {
      const dv = e.to - e.from, pct = (dv / e.from * 100).toFixed(1);
      const cls = dv < 0 ? "diff-down" : "diff-up";
      change = `${fmtMoney(e.from)} → <b>${fmtMoney(e.to)}</b> <span class="${cls}">(${dv > 0 ? "+" : ""}${fmtMoney(dv)}, ${pct > 0 ? "+" : ""}${pct}%)</span>`;
      note = dv < 0 ? "🔻 인하" : "🔺 인상";
    }
    hb.insertAdjacentHTML("beforeend", `
      <tr><td>${e.date}</td><td>${esc(q.apt_nm)}</td><td>${dongFloor}</td>
          <td>${areaCell(q.complex, q.area)}</td><td>${change}</td><td>${note}</td></tr>`);
  });
  if (!hist.length) hb.insertAdjacentHTML("beforeend",
    `<tr><td colspan="6" class="legend">아직 변동·소멸 이력이 없습니다 (스냅샷이 2회 이상 쌓이면 표시).</td></tr>`);

  // ---- ⑤ 경고 배너 (조회 실패/0건 의심 단지)
  const stale = complexNames.filter(n => activeIn(byComplex[n]).length === 0);
  if (stale.length) {
    document.getElementById("qWarnBanner").innerHTML =
      `<div class="warn">⚠ 활성 호가 0건인 단지: <b>${stale.map(esc).join(", ")}</b>. ` +
      `세션 만료·매물 소진·naver_id 오류일 수 있습니다. <code>python quotes_monitor.py</code> 재실행 또는 네이버 재로그인 후 세션 갱신을 확인하세요.</div>`;
  }
})();

// ============================== 카드 순서(지역·단지) 편집·저장 ==============================
// 순서는 order.json으로 공유(모든 기기). 저장(커밋)은 로컬에서만: '순서 저장' → 클립보드 → `bash save_order.sh`.
const CARD_ORDER = { regions: [], complexes: [] };
let __editOrder = false;

function __seedRegions() {
  return [...document.querySelectorAll("#cards .region-head, #qCards .region-head")]
    .map(h => h.dataset.region).filter((v, i, a) => v && a.indexOf(v) === i);
}
function __seedComplexes() {
  const out = [];
  document.querySelectorAll("#cards .card, #qCards .card").forEach(c => {
    const k = c.dataset.complex;
    if (k && !out.includes(k)) out.push(k);
  });
  return out;
}
const __rankR = r => { const i = CARD_ORDER.regions.indexOf(r); return i < 0 ? 9999 : i; };
const __rankC = c => { const i = CARD_ORDER.complexes.indexOf(c); return i < 0 ? 9999 : i; };

// 저장된 순서를 '현재 카드 목록'과 동기화한다: 사라진 단지는 빼고, 새 단지는 뒤에 덧붙인다.
// (기존에는 배열이 비었을 때만 seed해서, config에 단지를 추가하면 순서 목록에 없는 상태가 되고
//  drop 핸들러의 indexOf가 -1을 반환해 드래그가 조용히 무시되는 버그가 있었다.)
function __syncOrder() {
  const curR = __seedRegions(), curC = __seedComplexes();
  CARD_ORDER.regions = CARD_ORDER.regions.filter(r => curR.includes(r))
    .concat(curR.filter(r => !CARD_ORDER.regions.includes(r)));
  CARD_ORDER.complexes = CARD_ORDER.complexes.filter(c => curC.includes(c))
    .concat(curC.filter(c => !CARD_ORDER.complexes.includes(c)));
}

function applyOrder(id) {
  const el = document.getElementById(id);
  if (!el) return;
  const heads = {}, cards = {};
  [...el.children].forEach(n => {
    if (n.classList && n.classList.contains("region-head")) heads[n.dataset.region] = n;
    else if (n.dataset && n.dataset.region) (cards[n.dataset.region] = cards[n.dataset.region] || []).push(n);
  });
  Object.keys(heads).sort((a, b) => __rankR(a) - __rankR(b) || a.localeCompare(b)).forEach(r => {
    el.appendChild(heads[r]);
    (cards[r] || []).sort((a, b) => __rankC(a.dataset.complex) - __rankC(b.dataset.complex)
        || String(a.dataset.complex).localeCompare(String(b.dataset.complex)))
      .forEach(c => el.appendChild(c));
  });
}
function applyOrderAll() { applyOrder("cards"); applyOrder("qCards"); }

function __setOrderStatus(msg) { document.querySelectorAll(".ord-status").forEach(e => e.textContent = msg); }
function markOrderDirty() {
  localStorage.setItem("card_order", JSON.stringify(CARD_ORDER));
  __setOrderStatus("● 변경됨 — 저장 필요");
}

async function loadCardOrder() {
  const cached = localStorage.getItem("card_order");
  if (cached) {
    try { const o = JSON.parse(cached); CARD_ORDER.regions = o.regions || []; CARD_ORDER.complexes = o.complexes || []; } catch (e) {}
  } else {
    try {
      const r = await fetch("order.json?_=" + Date.now());
      if (r.ok) { const o = await r.json(); CARD_ORDER.regions = o.regions || []; CARD_ORDER.complexes = o.complexes || []; }
    } catch (e) {}
  }
  __syncOrder();          // 저장본에 없는 새 단지도 목록에 편입(드래그 가능해짐)
  applyOrderAll();
}

function toggleOrderEdit() {
  __editOrder = !__editOrder;
  document.body.classList.toggle("editorder", __editOrder);
  document.querySelectorAll(".ord-edit-btn").forEach(b => b.textContent = __editOrder ? "✅ 편집 끝" : "🔀 순서 편집");
  document.querySelectorAll("#cards .card, #qCards .card").forEach(c => c.draggable = __editOrder);
  if (__editOrder) {
    __syncOrder();
    __setOrderStatus("편집 중 — 드래그/▲▼로 변경 후 '순서 저장'");
  }
}

function moveRegion(region, dir) {
  __syncOrder();
  const arr = CARD_ORDER.regions, i = arr.indexOf(region), j = i + dir;
  if (i < 0 || j < 0 || j >= arr.length) return;
  [arr[i], arr[j]] = [arr[j], arr[i]];
  applyOrderAll(); markOrderDirty();
}

let __dragEl = null;
document.addEventListener("dragstart", e => {
  const c = e.target.closest && e.target.closest(".card");
  if (!c || !__editOrder) return;
  __dragEl = c; e.dataTransfer.effectAllowed = "move";
});
document.addEventListener("dragover", e => {
  if (!__editOrder || !__dragEl) return;
  const over = e.target.closest && e.target.closest(".card");
  if (!over || over === __dragEl || over.dataset.region !== __dragEl.dataset.region) return;
  e.preventDefault(); over.classList.add("dragover");
});
document.addEventListener("dragleave", e => {
  const over = e.target.closest && e.target.closest(".card");
  if (over) over.classList.remove("dragover");
});
document.addEventListener("drop", e => {
  if (!__editOrder || !__dragEl) return;
  const over = e.target.closest && e.target.closest(".card");
  document.querySelectorAll(".card.dragover").forEach(c => c.classList.remove("dragover"));
  if (!over || over === __dragEl || over.dataset.region !== __dragEl.dataset.region) { __dragEl = null; return; }
  e.preventDefault();
  __syncOrder();
  const arr = CARD_ORDER.complexes;
  const from = arr.indexOf(__dragEl.dataset.complex), to = arr.indexOf(over.dataset.complex);
  if (from >= 0 && to >= 0) { arr.splice(to, 0, arr.splice(from, 1)[0]); applyOrderAll(); markOrderDirty(); }
  __dragEl = null;
});
document.addEventListener("dragend", () => {
  document.querySelectorAll(".card.dragover").forEach(c => c.classList.remove("dragover"));
  __dragEl = null;
});
document.addEventListener("click", e => {
  const b = e.target.closest && e.target.closest("[data-regmove]");
  if (!b) return;
  const head = b.closest(".region-head");
  if (head) moveRegion(head.dataset.region, parseInt(b.dataset.regmove, 10));
});

function saveCardOrder() {
  __syncOrder();
  const json = JSON.stringify({ regions: CARD_ORDER.regions, complexes: CARD_ORDER.complexes }, null, 1);
  localStorage.setItem("card_order", JSON.stringify(CARD_ORDER));
  // 로컬 서버(order_server.py)로 접속했으면 자동 저장(커밋·푸시)
  const isLocal = ["localhost", "127.0.0.1"].includes(location.hostname);
  if (isLocal) {
    __setOrderStatus("저장 중…");
    fetch("/save-order", { method: "POST", headers: { "Content-Type": "application/json" }, body: json })
      .then(r => r.json())
      .then(o => __setOrderStatus((o.ok ? "✅ " : "❌ ") + o.msg + (o.ok ? " — 다른 기기는 '🔄 공유순서 불러오기'" : "")))
      .catch(() => __setOrderStatus("❌ 로컬 서버 응답 없음 — `python3 order_server.py` 실행 확인"));
    return;
  }
  // GitHub Pages 등: 클립보드 폴백 → 로컬에서 bash save_order.sh
  const done = () => __setOrderStatus("📋 복사됨 — 로컬 터미널에서 `bash save_order.sh` 실행 → 모든 기기 공유");
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(json).then(done).catch(() => __showOrderJson(json));
  } else { __showOrderJson(json); }
}
function __showOrderJson(json) {
  __setOrderStatus("아래 JSON을 docs/order.json 에 저장(복사)하세요");
  let ta = document.getElementById("ordJsonBox");
  if (!ta) {
    ta = document.createElement("textarea");
    ta.id = "ordJsonBox";
    ta.style.cssText = "width:100%;height:120px;margin-top:8px;font-size:11px";
    const c = document.getElementById("cards");
    c.parentNode.insertBefore(ta, c.nextSibling);
  }
  ta.value = json; ta.focus(); ta.select();
}
function resetCardOrder() {
  localStorage.removeItem("card_order");
  __setOrderStatus("공유 순서를 불러옵니다…");
  location.reload();
}

loadCardOrder();

// ============================== 단지 관리 탭 ==============================
// 시군구명 → 법정동코드 (lawd.py와 동일 로직)
function resolveLawd(region) {
  region = region.trim().split(/\\s+/).join(" ");
  if (!region) return {err: "지역을 입력하세요"};
  if (/^\\d{5}$/.test(region)) return {code: region, name: "코드 직접 지정"};
  if (SGG[region]) return {code: SGG[region], name: region};
  const q = region.split(" ");
  const cands = [];
  for (const [name, code] of Object.entries(SGG)) {
    const nt = name.split(" ");
    let i = 0, ok = true;
    for (const qt of q) {
      while (i < nt.length && !nt[i].includes(qt)) i++;
      if (i === nt.length) { ok = false; break; }
      i++;
    }
    if (ok) cands.push({name, code});
  }
  if (cands.length === 1) return cands[0];
  if (!cands.length) return {err: "일치하는 시군구 없음"};
  return {err: "여러 곳 일치: " + cands.slice(0, 4).map(c => c.name).join(", ")};
}

function addCfgRow(c) {
  c = c || {name: "", region: "", match: [], areas: []};
  const region = c.region || c.lawd_cd || "";
  const div = document.createElement("div");
  div.className = "cfg-row";
  div.dataset.extra = JSON.stringify({targets: c.targets || {}, watch: c.watch || []});  // 편집 UI에 없는 설정 보존
  div.innerHTML = `
    <div><input type="text" class="f-name" value="${(c.name||"").replace(/"/g,'&quot;')}" placeholder="예: 송도더샵 (전용 84)"></div>
    <div><input type="text" class="f-region" value="${String(region).replace(/"/g,'&quot;')}" placeholder="예: 인천 연수구">
         <div class="hint f-hint"></div></div>
    <div><input type="text" class="f-match" value="${(c.match||[]).join(", ").replace(/"/g,'&quot;')}" placeholder="예: 송도더샵 (비우면 표시이름으로 매칭)"></div>
    <div><input type="text" class="f-areas" value="${(c.areas||[]).join(", ")}" placeholder="예: 84 (비우면 전체)">
         <input type="text" class="f-pyeong" value="${Object.entries(c.pyeong||{}).map(([a, p]) => a + "=" + p).join(", ")}" placeholder="평형 표기 예: 84=32, 59=24" style="margin-top:4px"></div>
    <div><div class="naver-cell">
           <input type="text" class="f-naver" value="${(c.naver_id||"").replace(/"/g,'&quot;')}" placeholder="예: 166117 (호가 수집용)">
           <button class="btn" type="button" onclick="lookupNaverId(this)" title="네이버에서 단지번호 찾기">🔍 찾기</button>
         </div><div class="hint f-naver-hint"></div></div>
    <div><button class="btn danger" onclick="this.closest('.cfg-row').remove()">삭제</button></div>`;
  const regionInput = div.querySelector(".f-region");
  const hint = div.querySelector(".f-hint");
  const update = () => {
    if (!regionInput.value.trim()) { hint.textContent = ""; return; }
    const r = resolveLawd(regionInput.value);
    hint.className = "hint f-hint " + (r.err ? "err" : "ok");
    hint.textContent = r.err ? "⚠ " + r.err : `✓ ${r.name} (${r.code})`;
  };
  regionInput.addEventListener("input", update);
  update();
  document.getElementById("cfgRows").appendChild(div);
}
(CONFIG.complexes || []).forEach(addCfgRow);

// 단지번호 조회용 검색어: 단지명 키워드(첫 항목) 우선, 없으면 표시이름에서 '전용…'·괄호 제거
function naverQuery(row) {
  const match = (row.querySelector(".f-match").value || "").split(",")[0].trim();
  if (match) return match;
  return (row.querySelector(".f-name").value || "")
           .replace(/\\s*전용.*$/, "").replace(/\\s*\\(.*$/, "").trim();
}

// 정적 페이지에서 네이버는 CORS로 직접 호출 불가 → 공개 프록시 경유(best-effort).
// m.land 검색은 단지 상세(/complex/info/{번호})로 리다이렉트되므로 최종 URL/본문에서 번호를 추출.
async function fetchNaverId(targetUrl) {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), 12000);
  try {
    const r = await fetch("https://api.allorigins.win/get?url=" + encodeURIComponent(targetUrl),
                          {signal: ctrl.signal});
    if (!r.ok) return null;
    const d = await r.json();
    const hay = ((d && d.status && d.status.url) ? d.status.url + " " : "") +
                ((d && d.contents) ? d.contents : "");
    const m = hay.match(/complex(?:es)?\\/(?:info\\/)?(\\d{3,})/);
    return m ? m[1] : null;
  } finally {
    clearTimeout(t);
  }
}

// 🔍 찾기: naver_lookup.py와 동일한 m.land 리다이렉트 방식으로 단지번호 자동 조회.
// 프록시 실패 시 브라우저가 직접 리다이렉트를 따라가도록 새 탭으로 폴백.
async function lookupNaverId(btn) {
  const row = btn.closest(".cfg-row");
  const input = row.querySelector(".f-naver");
  const hint = row.querySelector(".f-naver-hint");
  const q = naverQuery(row);
  if (!q) {
    hint.className = "hint f-naver-hint err";
    hint.textContent = "⚠ 표시 이름이나 단지명 키워드를 먼저 입력하세요";
    return;
  }
  const searchUrl = "https://m.land.naver.com/search/result/" + encodeURIComponent(q);
  hint.className = "hint f-naver-hint";
  hint.textContent = "조회 중… (" + q + ")";
  btn.disabled = true;
  try {
    const id = await fetchNaverId(searchUrl);
    if (id) {
      input.value = id;
      hint.className = "hint f-naver-hint ok";
      hint.textContent = "✓ 단지번호 " + id + " (네이버에서 한 번 더 확인 권장)";
      return;
    }
    throw new Error("not found");
  } catch (e) {
    window.open(searchUrl, "_blank", "noopener");
    hint.className = "hint f-naver-hint err";
    hint.innerHTML = "자동 조회 실패 — 새 탭 주소의 <code>…/complex/info/<b>번호</b></code> 에서 번호를 복사해 입력하세요";
  } finally {
    btn.disabled = false;
  }
}

function gatherCfg() {
  const complexes = [], errors = [];
  document.querySelectorAll("#cfgRows .cfg-row").forEach((row, i) => {
    const name = row.querySelector(".f-name").value.trim();
    const region = row.querySelector(".f-region").value.trim();
    const match = row.querySelector(".f-match").value.split(",").map(s => s.trim()).filter(Boolean);
    const areas = row.querySelector(".f-areas").value.split(",").map(s => s.trim()).filter(Boolean);
    if (!name && !region) return; // 빈 행 무시
    if (!name) errors.push(`${i + 1}번째 행: 표시 이름이 비어 있습니다`);
    const r = resolveLawd(region);
    if (r.err) errors.push(`${i + 1}번째 행(${name || "?"}): ${r.err}`);
    if (areas.some(a => !/^\\d+$/.test(a)))
      errors.push(`${i + 1}번째 행(${name || "?"}): 전용면적은 숫자만 입력하세요`);
    const entry = {name, match, areas: areas.map(Number)};
    if (/^\\d{5}$/.test(region)) entry.lawd_cd = region; else entry.region = region;
    const naverEl = row.querySelector(".f-naver");      // 호가 단지번호 보존(편집 UI엔 없지만 유지)
    if (naverEl && naverEl.value.trim()) entry.naver_id = naverEl.value.trim();
    const pyeong = {};
    row.querySelector(".f-pyeong").value.split(",").map(s => s.trim()).filter(Boolean).forEach(t => {
      const [a, p] = t.split("=").map(s => Number(s.trim()));
      if (!Number.isInteger(a) || !Number.isInteger(p) || a <= 0 || p <= 0)
        errors.push(`${i + 1}번째 행(${name || "?"}): 평형 표기는 '84=32'처럼 입력하세요`);
      else pyeong[a] = p;
    });
    if (Object.keys(pyeong).length) entry.pyeong = pyeong;
    const extra = JSON.parse(row.dataset.extra || "{}");   // 목표가·관심매물 — 편집 UI엔 없지만 보존
    if (Object.keys(extra.targets || {}).length) entry.targets = extra.targets;
    if ((extra.watch || []).length) entry.watch = extra.watch;
    complexes.push(entry);
  });
  if (!complexes.length) errors.push("단지가 하나도 없습니다");
  return {complexes, errors};
}

function yamlStr(s) { return '"' + String(s).replace(/\\\\/g, "\\\\\\\\").replace(/"/g, '\\\\"') + '"'; }
function buildYaml(complexes) {
  const opt = CONFIG.options || {};
  let out = "# 관심 단지 설정 — 대시보드 '단지 관리' 탭에서 생성됨\\n";
  out += "# region: 시군구명(자동 변환) / lawd_cd: 법정동코드 5자리 직접 지정\\n";
  out += "# match: 단지명 부분일치 키워드 / areas: 전용면적 ㎡ 정수 대역(생략 시 전체)\\n\\n";
  out += "complexes:\\n";
  for (const c of complexes) {
    out += `  - name: ${yamlStr(c.name)}\\n`;
    if (c.lawd_cd) out += `    lawd_cd: ${yamlStr(c.lawd_cd)}\\n`;
    else out += `    region: ${yamlStr(c.region)}\\n`;
    if (c.match.length) out += `    match: [${c.match.map(yamlStr).join(", ")}]\\n`;
    if (c.areas.length) out += `    areas: [${c.areas.join(", ")}]\\n`;
    if (c.naver_id) out += `    naver_id: ${yamlStr(c.naver_id)}\\n`;
    const kv = o => Object.entries(o).map(([k, v]) => `${k}: ${v}`).join(", ");
    if (c.pyeong) out += `    pyeong: {${kv(c.pyeong)}}\\n`;
    if (c.targets) out += `    targets: {${kv(c.targets)}}\\n`;
    if (c.watch) out += `    watch: [${c.watch.map(yamlStr).join(", ")}]\\n`;
  }
  out += `\\noptions:\\n  months_back: ${opt.months_back ?? 1}\\n`;
  out += `  notify_cancellations: ${opt.notify_cancellations ?? true}\\n`;
  // 호가 수집 옵션(naver:) 보존
  const nv = CONFIG.naver || {};
  const tt = (nv.trade_types && nv.trade_types.length) ? nv.trade_types : ["A1"];
  out += `\\nnaver:\\n`;
  if (nv.enabled === false) out += `  enabled: false\\n`;
  out += `  trade_types: [${tt.map(yamlStr).join(", ")}]\\n`;
  out += `  notify: ${nv.notify ?? true}\\n`;
  return out;
}

// GitHub 연동
const ownerEl = document.getElementById("ghOwner");
const repoEl = document.getElementById("ghRepo");
(function initRepoFields() {
  let owner = localStorage.getItem("gh_owner") || "";
  let repo = localStorage.getItem("gh_repo") || "";
  if (location.hostname.endsWith(".github.io")) {
    owner = location.hostname.split(".")[0];
    repo = location.pathname.split("/").filter(Boolean)[0] || repo;
  }
  ownerEl.value = owner; repoEl.value = repo;
  localStorage.setItem("gh_owner", owner); localStorage.setItem("gh_repo", repo);
  updateEditLink();
})();
function updateEditLink() {
  document.getElementById("editLink").href =
    `https://github.com/${ownerEl.value}/${repoEl.value}/edit/main/config.yaml`;
}
ownerEl.addEventListener("input", updateEditLink);
repoEl.addEventListener("input", updateEditLink);

function setStatus(msg, ok) {
  const el = document.getElementById("saveStatus");
  el.textContent = msg;
  el.style.color = ok ? "var(--accent)" : "var(--up)";
}

function copyYaml() {
  const {complexes, errors} = gatherCfg();
  if (errors.length) { setStatus("입력 오류:\\n· " + errors.join("\\n· "), false); return; }
  navigator.clipboard.writeText(buildYaml(complexes))
    .then(() => setStatus("📋 YAML이 복사되었습니다. config.yaml에 붙여넣으세요.", true))
    .catch(() => setStatus("복사 실패 — 'GitHub에서 직접 편집'을 이용하세요.", false));
}
__MANUAL_SCRIPT__
</script>
</body>
</html>
"""


def _today_kst():
    from datetime import datetime, timedelta, timezone
    return datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")


def _visible_rents(state, complexes):
    """state['rents'](지역|월 → 목록)를 현재 config 단지로 재매칭해 평탄화."""
    out = []
    for recs in (state.get("rents") or {}).values():
        for r in recs:
            name = matching_complex_name(r, complexes)
            if name:
                out.append({**r, "complex": name})
    return out


def render_dashboard(state, cfg, out_path, quotes_state=None, *, local=False):
    # 공개가 기본값. 로컬 출력은 docs 트리 외부에서만 허용한다.
    if local and (Path(__file__).resolve().parent / "docs") in out_path.resolve().parents:
        raise ValueError("로컬 호가를 docs에 저장할 수 없습니다")
    if not local:
        quotes_state = None
    complexes = cfg.get("complexes", [])
    all_deals = sorted(state.get("deals", {}).values(), key=lambda d: d["date"])

    # 현재 config에 매칭되는 거래만 표시 (관심단지에서 빠진 옛 단지 데이터는 숨김).
    # 거래의 complex 이름도 현재 config 기준으로 다시 태깅(단지명 변경 대응).
    visible, counts = [], {c["name"]: 0 for c in complexes}
    for d in all_deals:
        name = matching_complex_name(d, complexes)
        if name is not None:
            visible.append({**d, "complex": name})
            counts[name] += 1

    # 매칭 0건 단지 → 경고 배너
    warnings = []
    for c in complexes:
        if counts.get(c["name"], 0) == 0:
            ref = c.get("region") or c.get("lawd_cd")
            warnings.append({
                "name": c["name"], "region": ref,
                "match": c.get("match") or [], "areas": c.get("areas") or [],
            })

    # 호가: 현재 config에 매칭되는 매물만 표시 (관심단지에서 빠진 매물 숨김)
    qs = quotes_state or {}
    visible_quotes = [q for q in qs.get("quotes", {}).values()
                      if quote_in_config(q, complexes) is not None]
    quotes_meta = {
        "local": local,
        "tracking_since": qs.get("tracking_since", ""),
        "last_run": qs.get("last_run", ""),
        "last_attempt": qs.get("last_attempt", ""),
        "last_error": qs.get("last_error", ""),
        "disabled": (cfg.get("naver") or {}).get("enabled", True) is False,
    }

    config_pub = {
        "complexes": [
            {"name": c["name"],
             **({"region": c["region"]} if c.get("region") else {"lawd_cd": c["lawd_cd"]}),
             "match": c.get("match") or [],
             "areas": c.get("areas") or [],
             "targets": {str(k): v for k, v in (c.get("targets") or {}).items()},
             "watch": (c.get("watch") or []) if local else [],
             "pyeong": {str(k): v for k, v in (c.get("pyeong") or {}).items()},
             **({"naver_id": c["naver_id"]} if c.get("naver_id") else {})}
            for c in complexes
        ],
        "options": cfg.get("options") or {},
        "naver": cfg.get("naver") or {},
    }
    sgg = json.loads(_SGG_PATH.read_text(encoding="utf-8"))

    # 데이터를 JS로 주입할 때 '<'를 \\u003c로 이스케이프 → </script> breakout(XSS) 차단
    def _js(obj):
        return json.dumps(obj, ensure_ascii=False).replace("<", "\\u003c")

    # 카드 지역별 그룹핑용: config 단지명 → 지역 라벨(시군구)
    region_map = {c["name"]: (c.get("region") or c.get("lawd_cd") or "기타 지역")
                  for c in complexes}
    import html as html_lib
    panel = script = ""
    if local:
        root = Path(__file__).resolve().parent
        date = str(qs.get("last_run") or "기록 없음")[:16].replace("T", " ")
        panel = (root / "manual_quotes.html").read_text().replace("__DATE__", html_lib.escape(date))
        script = (root / "manual_quotes.js").read_text()
    subs = {
        "MANUAL_PANEL": panel,
        "MANUAL_SCRIPT": script,
        "LAST_RUN": state.get("last_run", "-"),
        "QUOTE_VISIBILITY": "" if local else 'hidden style="display:none"',
        "TOTAL": str(len(visible)),
        "WATCHED": str(len(complexes)),
        "DEALS": _js(visible),
        "WARNINGS": _js(warnings),
        "CONFIG": _js(config_pub),
        "REGION_MAP": _js(region_map),
        "SGG": _js(sgg),
        "QUOTES": _js(visible_quotes),
        "QUOTES_META": _js(quotes_meta),
        "ANALYTICS": _js(compute_analytics(visible)),
        "REG_CHECKED": _js(state.get("reg_checked") or {}),
        "RENT_STATS": _js(jeonse_stats(_visible_rents(state, complexes), _today_kst())),
    }
    # 단일 패스 치환: 데이터 안에 우연히 __TOKEN__ 문자열이 있어도 재치환되지 않음.
    # 대문자/언더스코어 placeholder만 매칭 → JS의 __all__/__grouped__ 같은 소문자 센티넬은 안전.
    import re
    html = re.sub(r"__([A-Z_]+)__",
                  lambda m: subs.get(m.group(1), m.group(0)), _TEMPLATE)
    out_path.write_text(html, encoding="utf-8")
