// 사용자가 직접 복사한 접힌 매물 카드만 처리한다. 원문은 저장하지 않는다.
function summarizeCards(text, areas) {
  const groups = new Map();
  const rows = text.replace(/\s+/g, " ");
  const pattern = /([가-힣A-Za-z0-9-]+동)\s*(매매|전세)\s*(?:(\d+)억\s*)?([\d,]*)\s*(?:만원?)?\s*아파트\s*[\d.]+[A-Za-z0-9]*㎡\s*\(전용\s*(\d+(?:\.\d+)?)[A-Za-z0-9]*\)\s*(저|중|고|\d+)\s*\/\s*\d+층/g;
  let count = 0;
  for (const [, , trade, eok, rest, size, floor] of rows.matchAll(pattern)) {
    const price = Number(eok || 0)*10000 + Number(rest.replaceAll(",", ""));
    if (!price || !Number.isSafeInteger(price) || (rest && !/^([0-9]+|[0-9]{1,3}(,\d{3})+)$/.test(rest))) continue;
    count++;
    const area = Math.floor(Number(size));
    if (areas.length && !areas.includes(area)) continue;
    const key = trade + " " + area + "㎡";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push({price, floor});
  }
  const summary = [];
  for (const [key, list] of groups) {
    const prices = list.map(x => x.price).sort((a,b) => a-b);
    const n = prices.length;
    const high = list.filter(x => ["중","고"].includes(x.floor) || Number(x.floor)>=3);
    summary.push({key, n, min:prices[0], max:prices[n-1],
      median:(prices[Math.floor((n-1)/2)] + prices[Math.floor(n/2)])/2,
      mean:Math.round(prices.reduce((a,b)=>a+b,0)/n),
      high:high.length ? Math.min(...high.map(x=>x.price)) : null});
  }
  return {count, summary};
}

function setupManual() {
  const select = document.getElementById("manualComplex");
  const input = document.getElementById("manualText");
  const output = document.getElementById("manualResult");
  CONFIG.complexes.forEach((c,i) => select.add(new Option(c.name,i)));
  select.onchange = () => { input.value = ""; output.textContent = ""; };
  input.oninput = () => { output.textContent = ""; };
  document.getElementById("manualCalc").onclick = () => {
    const c = CONFIG.complexes[select.value];
    const {count, summary} = summarizeCards(input.value, c.areas);
    const lines = [c.name + " · 인식 " + count + "개 · 화면의 매물 수와 대조하세요."];
    for (const x of summary) {
      lines.push(x.key + " · " + x.n + "개 | 최저 " + fmtMoney(x.min) +
        " · 중앙 " + fmtMoney(Math.round(x.median)) + " · 평균 " + fmtMoney(x.mean) +
        " · 최고 " + fmtMoney(x.max) + " · 저층 제외 최저 " + (x.high ? fmtMoney(x.high) : "—"));
    }
    if (!summary.length) lines.push("관심 평형에 맞는 카드를 찾지 못했습니다. 매물 0건으로 판단하지 마세요.");
    output.textContent = lines.join("\n");
  };
}
setupManual();
