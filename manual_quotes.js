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
  const save = document.getElementById("manualSave");
  const status = document.getElementById("manualStatus");
  const table = document.getElementById("manualHistory");
  const online = location.protocol === "http:" && ["localhost","127.0.0.1"].includes(location.hostname);
  let pending = [], request = 0;
  function draw(records) {
    table.replaceChildren();
    for (const r of records) {
      const tr = table.insertRow();
      tr.insertCell().textContent = r.stamp.slice(0,19).replace("T"," ");
      tr.insertCell().textContent = r.key;
      for (const k of ["n","min","median","mean","max","high"]) {
        const td = tr.insertCell();
        const fmt = x => k === "n" ? String(x) : fmtMoney(x);
        td.textContent = r[k] == null ? "—" : fmt(r[k]);
        const d = r.delta[k];
        if (d != null) {
          const span = document.createElement("small");
          span.style.color = d > 0 ? "#b91c1c" : d < 0 ? "#1d4ed8" : "#64748b";
          span.textContent = d === 0 ? " (동일)" : " (" + (d > 0 ? "+" : "") + fmt(d) + ")";
          if (d && k !== "n") {
            const pct = 100 * d / (r[k] - d);
            span.textContent += " " + (pct > 0 ? "+" : "") + pct.toFixed(1) + "%";
          }
          td.append(span);
        }
      }
    }
  }
  async function sync(write) {
    const seq = ++request;
    const c = CONFIG.complexes[select.value];
    if (!online) {
      status.textContent = "저장과 이력 조회는 로컬 서버에서 가능합니다.";
      return;
    }
    const rows = pending;
    if (write) save.disabled = true;
    try {
      const response = await fetch(write ? "/history/save" : "/history", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({id:c.naver_id, rows:write ? rows : []})
      });
      const result = await response.json();
      if (seq !== request) return;
      if (!response.ok) throw Error(result.msg);
      draw(result.records);
      status.textContent = write ? (result.saved ? result.saved + "개 집계 저장 완료" : "오늘 같은 집계가 이미 저장됐습니다.")
        : result.records.length ? "" : "아직 저장한 집계가 없습니다.";
    } catch (err) {
      if (seq !== request) return;
      status.textContent = "이력 처리 실패 · 로컬 서버와 집계값을 확인하세요.";
      if (write && rows === pending) save.disabled = false;
    }
  }
  save.onclick = () => {
    if (pending.length && confirm(output.textContent + "\n단지와 카드 수를 확인했나요? 이 Mac에 저장합니다.")) sync(true);
  };
  input.oninput = () => { pending = []; save.disabled = true; output.textContent = ""; };
  select.onchange = () => { input.value = ""; input.oninput(); table.replaceChildren(); sync(false); };
  sync(false);
  document.getElementById("manualCalc").onclick = () => {
    const c = CONFIG.complexes[select.value];
    const {count, summary} = summarizeCards(input.value, c.areas);
    pending = summary;
    save.disabled = !online || !summary.length;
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
