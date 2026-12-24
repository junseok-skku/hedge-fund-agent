// Short 탭 — 한국 공매도 (app.js 의 공용 함수 $, api, esc, pct, num, md, drawLines, drawSeries 사용)
const QUAD = { fresh: ["신규 숏", "var(--down)"], cover: ["숏커버", "var(--up)"], against: ["상승에 맞선 숏", "var(--inv-f)"], profit: ["숏 차익실현", "var(--inv-i)"], flat: ["중립", "var(--mute)"] };
const pp = (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)}%p`);
const quadBadge = (q) => `<span class="badge" style="border-color:${QUAD[q][1]}">${QUAD[q][0]}</span>`;

// 주가 변화(x) × 잔고 변화(y) 산점도. 원 크기 = 잔고 비율
function drawQuad(el, pts, onPick) {
  if (!pts.length) { el.innerHTML = '<p class="mute" style="padding:12px">데이터 없음</p>'; return; }
  const W = el.clientWidth || 900, H = el.clientHeight || 380, m = { l: 48, r: 12, t: 12, b: 34 };
  const lim = (i, floor) => { const a = pts.map((p) => Math.abs(p[i])).sort((x, y) => x - y); return Math.max(floor, a[Math.floor(a.length * 0.98)] * 1.15); };
  const lx = lim(2, 5), ly = lim(3, 0.3), cl = (v, l) => Math.max(-l, Math.min(l, v));
  const X = (v) => m.l + ((cl(v, lx) + lx) / (2 * lx)) * (W - m.l - m.r), Y = (v) => m.t + (1 - (cl(v, ly) + ly) / (2 * ly)) * (H - m.t - m.b);
  const R = (b) => Math.max(3, Math.min(11, 2 + Math.sqrt(b) * 2.8));
  const sorted = [...pts].sort((a, b) => b[4] - a[4]);
  // 이름표: 중심에서 먼 종목부터, 서로 겹치지 않는 것만
  const boxes = [[m.l, m.t + 14, 70], [W - m.r - 96, m.t + 14, 96], [m.l, H - m.b - 6, 80], [W - m.r - 60, H - m.b - 6, 60]], labels = [];
  for (const p of [...pts].filter((p) => p[5] !== "flat").sort((a, b) => Math.hypot(b[2] / lx, b[3] / ly) - Math.hypot(a[2] / lx, a[3] / ly))) {
    if (labels.length >= (W < 600 ? 10 : 22)) break;
    const w = p[1].length * 10.5, left = X(p[2]) + R(p[4]) + 3 + w > W - m.r, x = left ? X(p[2]) - R(p[4]) - 3 - w : X(p[2]) + R(p[4]) + 3, y = Y(p[3]) + 4;
    if (boxes.some((b) => x < b[0] + b[2] && x + w > b[0] && Math.abs(y - b[1]) < 13)) continue;
    boxes.push([x, y, w]); labels.push(`<text x="${x}" y="${y}">${esc(p[1])}</text>`);
  }
  const corner = (x, y, a, q) => `<text x="${x}" y="${y}" text-anchor="${a}" style="fill:${QUAD[q][1]};font-size:12px;font-weight:700">${QUAD[q][0]}</text>`;
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="주가와 공매도 잔고 변화">
    <g stroke="var(--line)"><line x1="${m.l}" x2="${W - m.r}" y1="${Y(0)}" y2="${Y(0)}"/><line x1="${X(0)}" x2="${X(0)}" y1="${m.t}" y2="${H - m.b}"/></g>
    <g class="axis">${[-1, -0.5, 0, 0.5, 1].map((f) => `<text x="${X(f * lx * 0.96)}" y="${H - m.b + 14}" text-anchor="middle">${(f * lx * 0.96).toFixed(0)}%</text><text x="${m.l - 6}" y="${Y(f * ly * 0.96) + 3}" text-anchor="end">${(f * ly * 0.96).toFixed(1)}</text>`).join("")}
      <text x="${(W + m.l) / 2}" y="${H - 4}" text-anchor="middle">5거래일 주가 변화</text><text x="${m.l}" y="${m.t - 2}">잔고 변화(%p)</text></g>
    ${sorted.map((p) => `<circle data-c="${p[0]}" cx="${X(p[2]).toFixed(1)}" cy="${Y(p[3]).toFixed(1)}" r="${R(p[4]).toFixed(1)}" fill="${QUAD[p[5]][1]}" fill-opacity="${p[5] === "flat" ? 0.25 : 0.7}" stroke="var(--panel)"/>`).join("")}
    <g class="axis qlab">${labels.join("")}</g>
    ${corner(m.l + 6, m.t + 14, "start", "fresh")}${corner(W - m.r - 4, m.t + 14, "end", "against")}${corner(m.l + 6, H - m.b - 6, "start", "profit")}${corner(W - m.r - 4, H - m.b - 6, "end", "cover")}
  </svg><div class="tip"></div>`;
  const tip = el.querySelector(".tip"), by = Object.fromEntries(pts.map((p) => [p[0], p])), svg = el.querySelector("svg");
  svg.addEventListener("pointermove", (ev) => {
    const p = by[ev.target.dataset?.c]; if (!p) { tip.style.display = "none"; return; }
    const r = el.getBoundingClientRect();
    tip.innerHTML = `<b>${esc(p[1])}</b> ${QUAD[p[5]][0]}<br>주가 ${pct(p[2], 1)} · 잔고 ${pp(p[3])}<br>잔고 비율 ${num(p[4])}%`;
    tip.style.display = "block"; tip.style.left = `${Math.max(0, Math.min(ev.clientX - r.left + 12, r.width - 190))}px`; tip.style.top = `${Math.max(0, ev.clientY - r.top - 60)}px`;
  });
  svg.addEventListener("pointerleave", () => (tip.style.display = "none"));
  svg.addEventListener("click", (ev) => ev.target.dataset?.c && onPick(ev.target.dataset.c));
}

async function loadShort() {
  let s;
  try { s = await api("/api/kr/short"); } catch (e) { $("#sh-read").innerHTML = `<p class="warn">${esc(e.message)}</p>`; return; }
  if (!s.asof) { $("#sh-read").innerHTML = '<p class="mute">공매도 데이터가 아직 없습니다. 다음 아침 갱신 때 채워집니다.</p>'; return; }
  const md5 = (d) => d.slice(5).replace("-", "/");
  $("#sh-asof").textContent = `거래 ${md5(s.asof)} · 잔고 ${md5(s.bal_asof)} 기준`;
  $("#sh-read").classList.remove("loading");
  $("#sh-read").innerHTML = md(s.read.map((x) => `- ${x}`).join("\n"));

  // ---- 시장 추세
  const E = 1e8, st = { mkt: "KOSPI", met: "share", range: "3M", tab: "fresh" };
  const RANGES = { "1M": 21, "3M": 63, "1Y": 250 };
  const MET = {
    share: { name: "공매도 비중", hint: "거래대금 중 공매도의 비율. 그날 새로 나온 숏의 강도이며, 당일 되갚은 물량도 들어 있어 이것만으로 방향을 말할 수는 없다." },
    bal: { name: "잔고 / 시총", hint: "아직 갚지 않은 숏의 비율. 오르면 숏이 쌓이는 중, 내리면 환매수가 나오는 중이다. 공시가 2거래일 늦다." },
    who: { name: "주체별 비중", hint: "공매도 거래대금 중 외국인·기관·개인 비율. 기관에는 시장조성과 ETF 헤지가 섞여 있다." },
    ex: { name: "헤지·차익 비중", hint: "업틱룰 예외로 나온 공매도의 비율. 시장조성·차익거래 같은 헤지 성격이라, 높을수록 방향성 베팅이 아닌 물량이 많다." },
    idx: { name: "지수", hint: "같은 기간 지수. 잔고 추세와 겹쳐 보면 숏커버 랠리인지, 상승에 맞선 숏인지 구분할 수 있다." },
  };
  const seg = (id, items, key, fn) => {
    const paint = () => $(id).querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.k === st[key]));
    $(id).innerHTML = items.map(([k, n]) => `<button data-k="${k}">${n}</button>`).join("");
    $(id).onclick = (e) => { if (e.target.dataset.k) { st[key] = e.target.dataset.k; paint(); fn(); } };
    paint();
  };
  const renderMkt = () => {
    const rows = (s.history[st.mkt] || []).slice(-RANGES[st.range]), el = $("#sh-chart"), p1 = (v) => `${num(v, 1)}%`;
    const line = (f, fmt) => drawSeries(el, rows.map((r) => ({ d: r.d, v: f(r) })).filter((p) => p.v != null && isFinite(p.v)), { fmt, label: MET[st.met].name, color: "var(--accent)" });
    if (st.met === "share") line((r) => (r.sv / r.tv) * 100, p1);
    if (st.met === "bal") line((r) => (r.ba ? (r.ba / r.mc) * 100 : null), (v) => `${num(v, 3)}%`);
    if (st.met === "ex") line((r) => (r.ex / r.sv) * 100, p1);
    if (st.met === "idx") line((r) => r.idx, (v) => num(v, 0));
    if (st.met === "who") {
      const ok = rows.filter((r) => r.f != null), key = { foreign: "f", inst: "i", retail: "r" };
      drawLines(el, ok.map((r) => r.d), INV.map(([k, name, color]) => ({ name, color, v: ok.map((r) => (r[key[k]] / r.sv) * 100) })), { fmt: p1, label: "주체별 공매도 비중" });
    }
    $("#sh-hint").textContent = MET[st.met].hint;
  };
  const tiles = () => {
    $("#sh-tiles").innerHTML = Object.entries(s.history).flatMap(([m, h]) => {
      const a = h[h.length - 1], b = h.filter((r) => r.ba), x = b[b.length - 1], y = b[b.length - 6];
      const sh = h.slice(-21, -1).map((r) => (r.sv / r.tv) * 100), avg = sh.reduce((p, c) => p + c, 0) / sh.length;
      const t = (n, v, c) => `<div class="tile" style="cursor:default"><div class="n">${n}</div><div class="v">${v}</div><div class="c mute">${c}</div></div>`;
      return [t(`${m} 공매도 비중`, `${num((a.sv / a.tv) * 100, 1)}%`, `${Math.round(a.sv / E).toLocaleString()}억 · 20일 평균 ${num(avg, 1)}%`),
        x && y ? t(`${m} 잔고 / 시총`, `${num((x.ba / x.mc) * 100)}%`, `${num(x.ba / 1e12, 1)}조 · 5일 ${pp((x.ba / x.mc - y.ba / y.mc) * 100)}`) : ""];
    }).join("");
  };

  // ---- 종목
  const pick = (code) => { $("#sh-name").value = s.detail[code] ? code : $("#sh-name").value; if (s.detail[code]) { renderName(); $("#sh-detail").scrollIntoView({ behavior: "smooth", block: "nearest" }); } else window.open(naver(code), "_blank"); };
  const all = Object.fromEntries([...Object.values(s.tables).flat(), ...s.watch].map((r) => [r.code, r]));
  const renderName = () => {
    const c = $("#sh-name").value, d = s.detail[c], r = all[c];
    if (!d) return;
    const mk = (id, k, o) => drawSeries($(id), d.d.map((x, i) => ({ d: x, v: d[k][i] })).filter((p) => p.v != null), { color: "var(--accent)", ...o });
    mk("#sh-c1", "px", { fmt: (v) => num(v, 0), label: "평균 체결가" });
    mk("#sh-c2", "bal", { fmt: (v) => `${num(v)}%`, label: "공매도 잔고 비율" });
    mk("#sh-c3", "share", { type: "bar", fmt: (v) => `${num(v, 1)}%`, label: "공매도 거래 비중" });
    $("#sh-nread").innerHTML = r ? `${quadBadge(r.quad)} 잔고 ${num(r.bal)}% (5일 ${pp(r.dbal)}), 주가 5일 ${pct(r.px5, 1)}. ${esc(r.read)}` : "";
  };
  const NOTE = {
    watch: "대시보드 워치리스트 종목.",
    fresh: "주가가 빠지는데 잔고가 늘어난 종목. 새 숏이 들어온 자리다.",
    cover: "주가가 오르는데 잔고가 줄어든 종목. 상승 일부가 환매수였다면 숏이 다 줄어든 뒤 매수세가 약해질 수 있다.",
    squeeze: "잔고 2% 이상, 갚는 데 3일 이상, 최근 20일 숏이 평균 3% 이상 손실인 종목. 악재 없이 더 오르면 환매수가 붙기 쉽다.",
    top: "상장주식 대비 잔고가 큰 순서. 메자닌(CB·BW) 헤지로 늘 높은 종목도 있어, 수준보다 변화를 같이 봐야 한다.",
    hot: "공매도 급증과 주가 하락이 겹쳐 하루 동안 공매도가 금지되는 종목. 금지일에 5% 이상 빠지면 하루 더 연장된다. 금지일 반등은 새 숏이 막힌 영향일 수 있다.",
  };
  const renderTab = () => {
    $("#sh-tnote").textContent = NOTE[st.tab];
    if (st.tab === "hot") {
      const h = s.overheated;
      $("#sh-table").innerHTML = h == null ? '<tr><td class="warn">과열종목 내역을 받지 못했습니다.</td></tr>' :
        `<tr><th>금지일</th><th>종목</th><th>시장</th><th>유형</th><th class="num">공매도 비중</th><th class="num">당일 주가</th><th class="num">대금 증가배율</th></tr>` +
        (h.map((r) => `<tr data-c="${r.code}"><td>${md5(r.ban)}${r.ban === s.today ? ' <span class="badge up">오늘</span>' : ""}</td><td><b>${esc(r.name)}</b> <span class="mute">${r.code}</span></td><td>${r.market}</td><td>${esc(r.type)}</td>
          <td class="num">${num(r.share, 1)}%</td><td class="num">${pct(r.chg, 1)}</td><td class="num">${num(r.mult, 1)}x</td></tr>`).join("") || '<tr><td colspan="7" class="mute">최근 지정 종목 없음</td></tr>');
    } else {
      const rows = st.tab === "watch" ? s.watch : s.tables[st.tab];
      $("#sh-table").innerHTML = `<tr><th>종목</th><th class="num">잔고%</th><th class="num">Δ5일</th><th class="num">주가 5일</th><th class="num" title="잔고를 20일 평균 거래량으로 나눈 일수">갚는 데(일)</th><th class="num">공매도 비중</th><th class="num">20일 평균</th><th class="num" title="최근 20일 공매도 평균가 대비 최근 종가. 숏 입장의 손익">숏 손익</th><th>해석</th></tr>` +
        (rows.map((r) => `<tr data-c="${r.code}"><td><b>${esc(r.name)}</b><div class="mute" style="font-size:10px">${r.code} · ${r.market}</div></td>
          <td class="num">${num(r.bal)}</td><td class="num">${pp(r.dbal)}</td><td class="num">${pct(r.px5, 1)}</td><td class="num">${num(r.dtc, 1)}</td>
          <td class="num">${num(r.share, 1)}%</td><td class="num">${num(r.share20, 1)}%</td><td class="num">${pct(r.short_pl, 1)}</td>
          <td class="label">${quadBadge(r.quad)}<div class="ev">${esc(r.read)}</div></td></tr>`).join("") || '<tr><td colspan="9" class="mute">조건에 맞는 종목 없음</td></tr>');
    }
    $("#sh-table").querySelectorAll("tr[data-c]").forEach((tr) => (tr.onclick = () => pick(tr.dataset.c)));
  };

  tiles();
  seg("#sh-mkt", Object.keys(s.history).map((k) => [k, k]), "mkt", renderMkt);
  seg("#sh-met", Object.entries(MET).map(([k, v]) => [k, v.name]), "met", renderMkt);
  seg("#sh-range", Object.keys(RANGES).map((k) => [k, k]), "range", renderMkt);
  seg("#sh-tabs", [["fresh", "신규 숏"], ["cover", "숏커버"], ["squeeze", "스퀴즈 압력"], ["top", "잔고 상위"], ["watch", "워치리스트"], ["hot", "과열·금지"]], "tab", renderTab);
  $("#sh-name").innerHTML = Object.keys(s.detail).map((c) => `<option value="${c}">${esc(s.names[c])} (${c})</option>`).join("");
  const first = s.tables.fresh.find((r) => s.detail[r.code]); if (first) $("#sh-name").value = first.code;
  $("#sh-name").onchange = renderName;
  renderMkt(); renderTab(); renderName();
  $("#sh-qnote").textContent = `${md5(s.base)} → ${md5(s.bal_asof)}, 잔고 0.5% 이상 종목. 원이 클수록 잔고 비율이 높다. 축 범위를 벗어난 종목은 가장자리에 표시. 클릭하면 종목 차트로 이동.`;
  drawQuad($("#sh-quad"), s.scatter, pick);
}
