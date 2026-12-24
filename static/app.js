// Hedge Fund Agent dashboard — vanilla JS, 빌드 불필요
const $ = (s) => document.querySelector(s);
const STATIC = !!window.STATIC_MODE; // GitHub Pages 스냅샷 모드
// 운영자 모드: 주소 뒤에 ?me=1 을 붙여 한 번 열면 그 기기에서 출처·엔진 등 내부 정보가 보임 (?me=0 으로 해제)
const OWNER = (() => {
  try {
    const q = new URLSearchParams(location.search).get("me");
    if (q === "1") localStorage.setItem("hf_owner", "1");
    if (q === "0") localStorage.removeItem("hf_owner");
    return localStorage.getItem("hf_owner") === "1";
  } catch (e) { return false; }
})();
document.documentElement.classList.toggle("owner", OWNER);
const staticKey = (p) => p.replace(/[^A-Za-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
const api = async (p, opt) => {
  if (STATIC) {
    if (opt && opt.method === "POST") return {};
    // 내보낼 때(Python)는 원래 경로 기준으로 파일명을 만들므로, URL 인코딩(^ → %5E 등)을 풀고 키를 계산
    const r = await fetch(`data/${staticKey(decodeURIComponent(p))}.json`, { cache: "no-store" });
    if (!r.ok) throw new Error("스냅샷에 없는 데이터 (PC 버전에서 확인)");
    return r.json();
  }
  const r = await fetch(p, opt);
  if (!r.ok) throw new Error(`${p} → ${r.status}`);
  return r.json();
};
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const cls = (v) => (v == null ? "mute" : v > 0 ? "up" : v < 0 ? "down" : "mute");
const pct = (v, d = 2) => (v == null ? "—" : `<span class="${cls(v)}">${v > 0 ? "+" : ""}${v.toFixed(d)}%</span>`);
const num = (v, d = 2) => (v == null ? "—" : v.toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d }));
const eok = (v) => (v == null ? "—" : `<span class="${cls(v)}">${v > 0 ? "+" : ""}${Math.round(v).toLocaleString()}</span>`);
const timeAgo = (iso) => {
  if (!iso) return "";
  const m = Math.round((Date.now() - new Date(iso)) / 60000);
  return m < 60 ? `${m}분 전` : `${Math.round(m / 60)}시간 전`;
};

function spark(arr, w = 80, h = 22) {
  const a = (arr || []).filter((x) => x != null);
  if (a.length < 2) return "";
  const mn = Math.min(...a), mx = Math.max(...a), rg = mx - mn || 1;
  const pts = a.map((v, i) => `${(i / (a.length - 1)) * w},${h - ((v - mn) / rg) * h}`).join(" ");
  const col = a[a.length - 1] >= a[0] ? "var(--up)" : "var(--down)";
  return `<svg class="spark" width="${w}" height="${h}"><polyline fill="none" stroke="${col}" stroke-width="1.3" points="${pts}"/></svg>`;
}

// 아주 작은 markdown 렌더러 (헤더/불릿/굵게/인용/코드)
function md(src) {
  const inline = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`(.+?)`/g, "<code>$1</code>").replace(/(^|\s)_(.+?)_(?=\s|$)/g, "$1<i>$2</i>")
    .replace(/\[(.+?)\]\((https?:[^)]+)\)/g, '<a href="$2" target="_blank">$1</a>');
  let out = "", inList = false;
  for (const raw of (src || "").split("\n")) {
    const l = raw.trimEnd();
    const li = l.match(/^\s*[-*]\s+(.*)/);
    if (li) { if (!inList) { out += "<ul>"; inList = true; } out += `<li>${inline(li[1])}</li>`; continue; }
    if (inList) { out += "</ul>"; inList = false; }
    if (/^###\s/.test(l)) out += `<h3>${inline(l.slice(4))}</h3>`;
    else if (/^##?\s/.test(l)) out += `<h2>${inline(l.replace(/^##?\s/, ""))}</h2>`;
    else if (/^>\s?/.test(l)) out += `<blockquote>${inline(l.replace(/^>\s?/, ""))}</blockquote>`;
    else if (l.trim()) out += `<p>${inline(l)}</p>`;
  }
  return out + (inList ? "</ul>" : "");
}

const newsList = (items) => (items || []).map((n) => `
  <li><a href="${esc(n.url)}" target="_blank">${esc(n.title)}</a>
  <div class="meta">${esc(n.source)} · ${timeAgo(n.published)}</div>
  ${n.summary ? `<div class="sum">${esc(n.summary)}</div>` : ""}</li>`).join("") || '<li class="mute">뉴스 없음</li>';

const tiles = (rows) => rows.filter((r) => r.last != null).map((r) => `
  <div class="tile" data-s="${esc(r.symbol)}"><div class="n">${esc(r.name)}</div>
  <div class="v">${num(r.last)}</div>
  <div class="c">${pct(r.chg_pct)} <span class="mute">5D</span> ${pct(r.chg_5d_pct, 1)}</div>${spark(r.spark, 140, 26)}</div>`).join("");

const mini = (rows) => `<tr><th>Name</th><th class="num">Last</th><th class="num">1D</th><th class="num">5D</th><th></th></tr>` +
  rows.map((r) => `<tr><td>${esc(r.name)}</td><td class="num">${num(r.last)}</td><td class="num">${pct(r.chg_pct)}</td><td class="num">${pct(r.chg_5d_pct, 1)}</td><td>${spark(r.spark, 60, 16)}</td></tr>`).join("");

const conf = (c) => c ? `<span class="conf ${c}">${c}</span>` : "";


// ---------------------------------------------------------------- Charts (single series line + crosshair tooltip)
async function drawChart(el, symbol, period, title) {
  el.innerHTML = '<p class="mute" style="padding:12px">차트 불러오는 중…</p>';
  let d;
  try { d = await api(`/api/us/chart/${encodeURIComponent(symbol)}?period=${period}`); }
  catch (e) { el.innerHTML = `<p class="warn">${e}</p>`; return; }
  const pts = (d.points || []).filter((p) => p.c != null);
  if (pts.length < 2) { el.innerHTML = '<p class="warn" style="padding:12px">차트 데이터 없음</p>'; return; }
  const W = el.clientWidth || 900, H = el.clientHeight || 300, m = { l: 8, r: 64, t: 10, b: 22 };
  const ys = pts.map((p) => p.c), mn = Math.min(...ys), mx = Math.max(...ys), pad = (mx - mn) * 0.08 || 1;
  const y0 = mn - pad, y1 = mx + pad;
  const X = (i) => m.l + (i / (pts.length - 1)) * (W - m.l - m.r);
  const Y = (v) => m.t + (1 - (v - y0) / (y1 - y0)) * (H - m.t - m.b);
  const chg = (ys[ys.length - 1] / ys[0] - 1) * 100;
  const col = chg >= 0 ? "var(--up)" : "var(--down)";
  const ticks = [...Array(5)].map((_, i) => y0 + ((y1 - y0) * i) / 4);
  const xt = [0, 0.25, 0.5, 0.75, 1].map((f) => Math.round(f * (pts.length - 1)));
  const line = pts.map((p, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(p.c).toFixed(1)}`).join("");
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)} ${period} chart">
    <g class="grid">${ticks.map((t) => `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(t)}" y2="${Y(t)}"/>`).join("")}</g>
    <g class="axis">${ticks.map((t) => `<text x="${W - m.r + 6}" y="${Y(t) + 3}">${num(t, t > 1000 ? 0 : 2)}</text>`).join("")}
      ${xt.map((i) => `<text x="${X(i)}" y="${H - 6}" text-anchor="${i === 0 ? "start" : i === pts.length - 1 ? "end" : "middle"}">${pts[i].d.slice(2)}</text>`).join("")}</g>
    <path d="${line}" fill="none" stroke="${col}" stroke-width="2" stroke-linejoin="round"/>
    <line class="xh" y1="${m.t}" y2="${H - m.b}" stroke="var(--mute)" stroke-dasharray="3 3" style="display:none"/>
    <circle class="dot" r="4" fill="${col}" stroke="var(--panel)" stroke-width="2" style="display:none"/>
    <rect x="${m.l}" y="0" width="${W - m.l - m.r}" height="${H}" fill="transparent"/>
  </svg><div class="tip"></div>`;
  const svg = el.querySelector("svg"), tip = el.querySelector(".tip"), xh = svg.querySelector(".xh"), dot = svg.querySelector(".dot");
  svg.addEventListener("mousemove", (ev) => {
    const r = svg.getBoundingClientRect(), x = ((ev.clientX - r.left) / r.width) * W;
    const i = Math.max(0, Math.min(pts.length - 1, Math.round(((x - m.l) / (W - m.l - m.r)) * (pts.length - 1))));
    const p = pts[i], px = X(i), py = Y(p.c);
    xh.setAttribute("x1", px); xh.setAttribute("x2", px); xh.style.display = "";
    dot.setAttribute("cx", px); dot.setAttribute("cy", py); dot.style.display = "";
    const fromStart = (p.c / ys[0] - 1) * 100;
    tip.innerHTML = `${p.d} · <b>${num(p.c)}</b> · ${pct(fromStart)}`;
    tip.style.display = "block";
    tip.style.left = `${Math.min((px / W) * r.width + 12, r.width - 190)}px`; tip.style.top = `${(py / H) * r.height - 30}px`;
  });
  svg.addEventListener("mouseleave", () => { tip.style.display = "none"; xh.style.display = "none"; dot.style.display = "none"; });
  return chg;
}

function chartWidget(prefix, symbols, def) {
  const state = { sym: def, per: "6mo" };
  const titleEl = $(`#${prefix}-chart-title`), el = $(`#${prefix}-chart`);
  const render = async () => {
    document.querySelectorAll(`#${prefix}-chart-sym button`).forEach((b) => b.classList.toggle("on", b.dataset.s === state.sym));
    document.querySelectorAll(`#${prefix}-chart-per button`).forEach((b) => b.classList.toggle("on", b.dataset.p === state.per));
    const name = symbols[state.sym] || state.sym;
    titleEl.textContent = name;
    const chg = await drawChart(el, state.sym, state.per, name);
    if (chg != null) titleEl.innerHTML = `${esc(name)} &nbsp;<span style="text-transform:none">${state.per} ${pct(chg)}</span>`;
  };
  $(`#${prefix}-chart-sym`).innerHTML = Object.entries(symbols).map(([s, n]) => `<button data-s="${esc(s)}">${esc(n)}</button>`).join("");
  $(`#${prefix}-chart-per`).innerHTML = ["1mo", "3mo", "6mo", "1y", "5y"].map((p) => `<button data-p="${p}">${p.toUpperCase()}</button>`).join("");
  $(`#${prefix}-chart-sym`).onclick = (e) => { if (e.target.dataset.s) { state.sym = e.target.dataset.s; render(); } };
  $(`#${prefix}-chart-per`).onclick = (e) => { if (e.target.dataset.p) { state.per = e.target.dataset.p; render(); } };
  render();
  return (sym) => { state.sym = sym; if (!symbols[sym]) symbols[sym] = sym; render(); };
}

const ACT = { up: "Upgrade", down: "Downgrade", init: "Initiate", main: "Maintain", reit: "Reiterate" };
function streetTable(rows) {
  if (!rows || !rows.length) return '<p class="mute">최근 메이저 하우스 투자의견 변경 없음 (또는 데이터 미수신)</p>';
  return `<table><tr><th>Date</th><th>House</th><th>Ticker</th><th>Action</th><th>Rating</th><th class="num">PT</th></tr>` +
    rows.map((s) => {
      const c = s.action === "up" ? "up" : s.action === "down" ? "down" : "";
      const rating = s.from_grade && s.from_grade !== s.to_grade ? `${esc(s.from_grade)} → ${esc(s.to_grade)}` : esc(s.to_grade || "");
      const pt = s.pt ? (s.prior_pt && s.prior_pt !== s.pt ? `${num(s.prior_pt, 0)} → <b>${num(s.pt, 0)}</b>` : num(s.pt, 0)) : "—";
      return `<tr><td>${s.date}</td><td><b>${esc(s.house)}</b></td><td>${esc(s.symbol)}</td><td><span class="badge ${c}">${ACT[s.action] || esc(s.action)}</span></td><td>${rating}</td><td class="num">${pt}</td></tr>`;
    }).join("") + "</table>";
}
const houseNews = (items) => (items || []).map((n) => `<li><span class="badge">${n.houses.map(esc).join("/")}</span><a href="${esc(n.url)}" target="_blank">${esc(n.title)}</a><div class="meta">${esc(n.source)} · ${timeAgo(n.published)}</div></li>`).join("") || '<li class="mute">최근 외국계 하우스 언급 기사 없음</li>';

// ---------------------------------------------------------------- Module 1
async function loadOvernight() {
  $("#on-news").innerHTML = '<li class="mute">불러오는 중…</li>';
  api("/api/news/us").then((n) => ($("#on-news").innerHTML = newsList(n))).catch((e) => ($("#on-news").innerHTML = `<li class="warn">${e}</li>`));
  try {
    const b = await api("/api/brief/overnight");
    $("#on-engine").textContent = b.engine;
    const i = b.korea_implied || {};
    $("#implied").innerHTML = i.kospi_implied_pct != null
      ? `KOSPI implied open: <b>${pct(i.kospi_implied_pct)}</b>${i.flat ? " (보합권)" : ""} &nbsp;|&nbsp; EWY ${pct(i.ewy_pct)} · USD/KRW ${pct(i.usdkrw_pct)} <div class="mute" style="font-size:11px">${esc(i.note)}</div>`
      : '<span class="mute">EWY/환율 데이터 없음</span>';
    $("#on-note").classList.remove("loading");
    $("#on-note").innerHTML = md(b.markdown);
  } catch (e) { $("#on-note").innerHTML = `<span class="warn">${e}</span>`; }
}

// ---------------------------------------------------------------- Module 2
let usChartGo = null;
async function loadUS(symbols) {
  if (!usChartGo) usChartGo = chartWidget("us", { "^GSPC": "S&P 500", "^NDX": "Nasdaq 100", "^IXIC": "Nasdaq", "^DJI": "Dow", "^RUT": "Russell 2000", "^SOX": "SOX", "^VIX": "VIX" }, "^GSPC");
  api("/api/street").then((st) => ($("#us-street").innerHTML = streetTable(st.us_actions)) && (window._street = st))
    .catch((e) => ($("#us-street").innerHTML = `<p class="warn">${e}</p>`));
  api("/api/us/overview").then((o) => {
    $("#us-indices").innerHTML = tiles(o.indices);
    document.querySelectorAll("#us-indices .tile").forEach((t) => (t.onclick = () => usChartGo(t.dataset.s)));
    $("#us-macro").innerHTML = mini(o.macro);
    $("#us-sectors").innerHTML = mini(o.sectors);
    $("#us-proxies").innerHTML = mini([...o.korea_proxies, ...o.futures]);
  }).catch((e) => ($("#us-indices").innerHTML = `<div class="warn">${e}</div>`));
  $("#us-wl").innerHTML = '<tr><td class="mute">워치리스트 분석 중…</td></tr>';
  const q = symbols ? `?symbols=${encodeURIComponent(symbols)}` : "";
  try {
    const rows = await api("/api/us/watchlist" + q);
    $("#us-wl").innerHTML = `<tr><th>Ticker</th><th class="num">Price</th><th class="num">1D</th><th class="num">5D</th><th class="num">Vol x</th><th class="num">RSI</th><th class="num">SI %Float</th><th class="num">SI Δm/m</th><th class="num">DTC</th><th>30D</th><th>Flow Read</th><th>KR Read-across</th></tr>` +
      rows.map((r) => `<tr data-sym="${esc(r.symbol)}">
        <td><b>${esc(r.symbol)}</b><div class="mute" style="font-size:10px">${esc(r.name)}</div></td>
        <td class="num">${num(r.price)}</td><td class="num">${pct(r.chg_pct)}</td><td class="num">${pct(r.chg_5d_pct, 1)}</td>
        <td class="num">${num(r.vol_ratio)}</td><td class="num">${num(r.rsi14, 0)}</td>
        <td class="num">${num(r.short_pct_float, 1)}</td><td class="num">${pct(r.short_chg_pct, 1)}</td><td class="num">${num(r.days_to_cover, 1)}</td>
        <td>${spark(r.spark)}</td>
        <td class="label">${esc(r.label)}${conf(r.confidence)}</td>
        <td class="ev">${(r.kr_read_across || []).map(esc).join("<br>")}</td></tr>`).join("");
    document.querySelectorAll("#us-wl tr[data-sym]").forEach((tr) => tr.addEventListener("click", () => openUS(tr.dataset.sym)));
  } catch (e) { $("#us-wl").innerHTML = `<tr><td class="warn">${e}</td></tr>`; }
}

async function openUS(sym) {
  $("#drawer").classList.remove("hidden");
  $("#drawer-body").innerHTML = `<p class="mute">${esc(sym)} 상세 분석 중… (옵션체인 포함)</p>`;
  const d = await api(`/api/us/ticker/${sym}`);
  const t = d.technicals || {}, b = d.beta || {}, f = d.fundamentals || {}, o = d.options || {}, a = d.attribution || {};
  const kv = (label, v) => `<div><b>${v}</b><span>${label}</span></div>`;
  $("#drawer-body").innerHTML = `
    <h2>${esc(sym)} <span class="mute" style="font-size:13px">${esc(d.name)}</span></h2>
    <div style="font-size:15px;margin:6px 0">${esc(a.label)} ${conf(a.confidence)}</div>
    <div class="kv">
      ${kv("1D", pct(t.chg_pct))}${kv("Gap / Intraday", `${pct(t.gap_pct)} / ${pct(t.intraday_pct)}`)}${kv("Vol / 20D avg", num(t.vol_ratio) + "x")}
      ${kv("CLV (종가위치)", num(t.clv))}${kv("Move in ATR", num(t.move_in_atr))}${kv("RSI14", num(t.rsi14, 0))}
      ${kv(`β vs ${esc(b.bench || "")}`, num(b.beta))}${kv("Residual", pct(b.residual_pct))}${kv("Residual z", num(b.residual_z, 1) + "σ")}
      ${kv("SI % float", num(f.short_pct_float, 1))}${kv("SI Δ m/m", pct(f.short_chg_pct, 1))}${kv("Days to cover", num(f.short_ratio_days, 1))}
      ${kv("Inst. own %", num(f.inst_own_pct, 1))}${kv("P/C vol (" + esc(o.expiry || "") + ")", num(o.pc_volume))}${kv("Call vol/OI", num(o.call_vol_to_oi))}
    </div>
    <h3>Evidence</h3><ul class="ev" style="font-size:12px">${(a.evidence || []).map((e) => `<li>${esc(e)}</li>`).join("")}</ul>
    <h3>Attribution scores</h3><div>${Object.entries(a.scores || {}).map(([k, v]) => bar(k, v, 5)).join("")}</div>
    <p class="hint">${esc(a.data_note || "")}</p>
    <h3>Technical tags</h3><p>${(t.tags || []).map(esc).join(" · ")}</p>
    <h3>Street (메이저 하우스, 최근 120일)</h3>${streetTable(d.street)}
    <h3>KR read-across</h3><p>${(d.kr_read_across || []).map(esc).join(", ") || "—"}</p>
    <h3>News</h3><ul class="news">${newsList(d.news)}</ul>`;
}

function bar(label, v, max, color = "var(--accent)", signed = false) {
  const w = Math.min(Math.abs(v) / max, 1) * (signed ? 50 : 100);
  const left = signed ? (v >= 0 ? 50 : 50 - w) : 0;
  const col = signed ? (v >= 0 ? "var(--up)" : "var(--down)") : color;
  return `<div class="bar"><span class="lbl">${esc(label)}</span><span class="track"><span class="fill" style="left:${left}%;width:${w}%;background:${col}"></span></span><span class="val">${signed ? eok(v) : v}</span></div>`;
}

// ---------------------------------------------------------------- Module 3
let krChartGo = null;
async function loadKR() {
  if (!krChartGo) krChartGo = chartWidget("kr", { "^KS11": "KOSPI", "^KQ11": "KOSDAQ", "^KS200": "KOSPI 200", "KRW=X": "USD/KRW", "EWY": "EWY" }, "^KS11");
  api("/api/street").then((st) => ($("#kr-street").innerHTML = houseNews([...(st.kr_news || []), ...(st.us_news || [])])));
  api("/api/kr/overview").then((o) => {
    const kt = [...o.indices, ...o.fx];
    $("#kr-indices").innerHTML = tiles(kt);
    document.querySelectorAll("#kr-indices .tile").forEach((t) => (t.onclick = () => krChartGo(t.dataset.s)));
    let h = "";
    for (const [mkt, rows] of Object.entries(o.market_flows || {})) {
      if (!rows.length) continue;
      const last = rows[rows.length - 1];
      const mx = Math.max(...["외국인합계", "기관합계", "개인"].map((k) => Math.abs(last[k] || 0)), 1);
      h += `<div style="margin-bottom:10px"><b>${mkt}</b> <span class="mute">${last.date}</span>` +
        ["외국인합계", "기관합계", "개인", "기타법인"].map((k) => bar(k.replace("합계", ""), last[k] || 0, mx, null, true)).join("") +
        `<div class="mute" style="font-size:11px">5일 누적(억): ${["외국인합계", "기관합계", "개인"].map((k) => `${k.replace("합계", "")} ${eok(rows.slice(-5).reduce((s, r) => s + (r[k] || 0), 0))}`).join(" · ")}</div></div>`;
    }
    $("#kr-flows").innerHTML = h || `<p class="warn">수급 데이터 없음${OWNER ? " — .env 에 KRX_ID / KRX_PW (data.krx.co.kr 계정) 설정 필요" : ""}</p>`;
    const tb = (d) => d && d.buy ? `<table><tr><th>순매수</th><th class="num">억</th><th>순매도</th><th class="num">억</th></tr>` +
      d.buy.map((b, i) => `<tr><td>${esc(b.name)}</td><td class="num">${eok(b.net_buy_eok)}</td><td>${esc(d.sell[i]?.name)}</td><td class="num">${eok(d.sell[i]?.net_buy_eok)}</td></tr>`).join("") + "</table>"
      : `<p class="warn">데이터 없음${OWNER ? " (KRX 로그인 필요)" : ""}</p>`;
    $("#kr-foreign").innerHTML = tb(o.foreign_top);
    $("#kr-inst").innerHTML = tb(o.inst_top);
  }).catch((e) => ($("#kr-indices").innerHTML = `<div class="warn">${e}</div>`));

  $("#kr-wl").innerHTML = '<tr><td class="mute">수급·공매도 분석 중… (30초 이상 걸릴 수 있음)</td></tr>';
  api("/api/kr/watchlist").then((rows) => {
    $("#kr-wl").innerHTML = `<tr><th>종목</th><th class="num">가격</th><th class="num">1D</th><th class="num">5D</th><th class="num">Vol x</th><th class="num">외국인 1D(억)</th><th class="num">외국인 5D</th><th class="num">연속</th><th class="num">기관 1D</th><th class="num">금투</th><th class="num">개인</th><th class="num">공매도잔고 Δ5D</th><th>30D</th><th>Flow Read</th></tr>` +
      rows.map((r) => { const f = r.flows || {}; return `<tr class="krrow">
        <td><b>${esc(r.name)}</b><div class="mute" style="font-size:10px">${r.code}</div></td>
        <td class="num">${num(r.price, 0)}</td><td class="num">${pct(r.chg_pct)}</td><td class="num">${pct(r.chg_5d_pct, 1)}</td><td class="num">${num(r.vol_ratio)}</td>
        <td class="num">${eok(f.foreign_1d_eok)}</td><td class="num">${eok(f.foreign_5d_eok)}</td><td class="num">${f.foreign_streak ?? "—"}</td>
        <td class="num">${eok(f.inst_1d_eok)}</td><td class="num">${eok(f.fin_invest_1d_eok)}</td><td class="num">${eok(f.retail_1d_eok)}</td>
        <td class="num">${pct(f.short_bal_chg_5d_pct, 1)}</td><td>${spark(r.spark)}</td>
        <td class="label">${esc(r.label)}${conf(r.confidence)}<ul class="ev" style="display:none">${r.evidence.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></td></tr>`; }).join("");
    document.querySelectorAll("#kr-wl tr.krrow").forEach((tr) => tr.addEventListener("click", () => {
      const ul = tr.querySelector("ul.ev"); ul.style.display = ul.style.display === "none" ? "block" : "none";
    }));
  }).catch((e) => ($("#kr-wl").innerHTML = `<tr><td class="warn">${e}</td></tr>`));

  api("/api/news/kr").then((n) => ($("#kr-news").innerHTML = newsList(n)));
  api("/api/kr/brief").then((b) => {
    $("#kr-engine").textContent = b.engine;
    $("#kr-note").classList.remove("loading");
    $("#kr-note").innerHTML = md(b.markdown);
  }).catch((e) => ($("#kr-note").innerHTML = `<span class="warn">${e}</span>`));
}

// ---------------------------------------------------------------- Market Color (today's session digests)
const SESS = { preopen: "🌅 08:00 Pre-Open", h10: "⏱ 10:00", h11: "⏱ 11:00", lunch: "🍱 12:00 Lunch", h13: "⏱ 13:00", h14: "⏱ 14:00", h15: "⏱ 15:00", close: "🔔 Close", weekly: "🗂 Weekly" };
const SESS_SHORT = { preopen: "Pre-Open", hourly: "Hourly", lunch: "Lunch", close: "Close", weekly: "Weekly" };
const isHourly = (s) => /^h\d+$/.test(s);
const sessShort = (s) => (isHourly(s) ? `${s.slice(1)}:00` : SESS_SHORT[s] || s);
let ARCHIVE = null;
let DAILY = null;
const getDaily = async () => (DAILY ??= await api("/api/daily").catch(() => []));
const getArchive = async () => (ARCHIVE ??= await api("/api/archive").catch(() => []));
const naver = (code) => `https://finance.naver.com/item/main.naver?code=${encodeURIComponent(code)}`;
const yahoo = (sym) => `https://finance.yahoo.com/quote/${encodeURIComponent(sym)}`;

async function openEntry(date, session) {
  $("#drawer-body").innerHTML = '<p class="mute">불러오는 중…</p>';
  $("#drawer").classList.remove("hidden");
  try {
    const e = await api(`/api/archive/${date}/${session}`);
    $("#drawer-body").innerHTML = `<div class="mute">${esc(e.generated)}${OWNER ? " · " + esc(e.engine) : ""}</div>` + md(e.markdown);
  } catch (err) { $("#drawer-body").innerHTML = `<p class="warn">${err}</p>`; }
}

async function loadColor() {
  const idx = await getArchive();
  if (!idx.length) {
    $("#dg-note").classList.remove("loading");
    $("#dg-note").innerHTML = '<p class="mute">아직 저장된 세션이 없습니다. 첫 텔레그램 발송(08:00 / 12:00 / 16:00 KST) 후 여기에 쌓입니다. 아래 Full Desk Note 를 펼쳐 지금 컬러를 볼 수 있어요.</p>';
  } else {
    const last = idx[idx.length - 1].date;
    const today = idx.filter((r) => r.date === last);
    const render = async (sess) => {
      document.querySelectorAll("#dg-sess button").forEach((b) => b.classList.toggle("on", b.dataset.s === sess));
      $("#dg-note").classList.add("loading");
      try {
        const e = await api(`/api/archive/${last}/${sess}`);
        $("#dg-engine").textContent = e.engine;
        $("#dg-note").classList.remove("loading");
        $("#dg-note").innerHTML = md(e.markdown);
        $("#dg-copy").onclick = () => navigator.clipboard.writeText(e.markdown).then(() => ($("#dg-copy").textContent = "Copied ✓"));
      } catch (err) { $("#dg-note").innerHTML = `<span class="warn">${err}</span>`; }
    };
    $("#dg-date").textContent = `Market Color · ${last}` + (today.some((r) => isHourly(r.session)) ? " · 오늘의 타임라인" : "");
    $("#dg-sess").innerHTML = today.map((r) => `<button data-s="${r.session}">${SESS[r.session] || r.session}</button>`).join("");
    $("#dg-sess").onclick = (ev) => { if (ev.target.dataset.s) render(ev.target.dataset.s); };
    render(today[today.length - 1].session);
  }
  $("#color-more").addEventListener("toggle", () => { if ($("#color-more").open && !loaded.colorMore) { loaded.colorMore = true; loadColorNote(); } });
}

async function loadColorNote() {
  $("#color-note").textContent = "마켓 컬러 작성 중… (미국·한국 데이터를 모두 모아서 30초~1분)";
  try {
    const c = await api("/api/color");
    $("#color-engine").textContent = c.engine;
    $("#color-note").classList.remove("loading");
    $("#color-note").innerHTML = md(c.markdown);
    $("#color-copy").onclick = (ev) => { ev.preventDefault(); navigator.clipboard.writeText(c.markdown).then(() => ($("#color-copy").textContent = "Copied ✓")); };
  } catch (e) { $("#color-note").innerHTML = `<span class="warn">${e}</span>`; }
}

// ---------------------------------------------------------------- Archive
// 단일 시리즈 line / bar (diverging: 0 기준 상승=빨강, 하락=파랑) + 호버 툴팁
function drawSeries(el, pts, { type = "line", fmt = (v) => num(v), label = "", color = null } = {}) {
  if (pts.length < 1) { el.innerHTML = '<p class="mute" style="padding:12px">데이터가 쌓이면 표시됩니다 (마감 세션 기준)</p>'; return; }
  const W = el.clientWidth || 900, H = el.clientHeight || 300, m = { l: 8, r: 70, t: 12, b: 22 };
  const vs = pts.map((p) => p.v);
  let y0 = Math.min(...vs), y1 = Math.max(...vs);
  if (type === "bar") { y0 = Math.min(0, y0); y1 = Math.max(0, y1); }
  const pad = (y1 - y0) * 0.08 || Math.abs(y1) * 0.05 || 1; y0 -= type === "bar" && y0 === 0 ? 0 : pad; y1 += pad;
  const n = pts.length, iw = (W - m.l - m.r);
  const X = (i) => type === "bar" ? m.l + (i + 0.5) * (iw / n) : m.l + (n === 1 ? iw / 2 : (i / (n - 1)) * iw);
  const Y = (v) => m.t + (1 - (v - y0) / (y1 - y0)) * (H - m.t - m.b);
  const ticks = [...Array(5)].map((_, i) => y0 + ((y1 - y0) * i) / 4);
  const xt = [...new Set([0, Math.round((n - 1) / 2), n - 1])];
  let marks = "";
  if (type === "line") {
    const col = color ? color : vs[n - 1] >= vs[0] ? "var(--up)" : "var(--down)";
    marks = `<path d="${pts.map((p, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(p.v).toFixed(1)}`).join("")}" fill="none" stroke="${col}" stroke-width="2" stroke-linejoin="round"/>` +
      (n <= 40 ? pts.map((p, i) => `<circle cx="${X(i)}" cy="${Y(p.v)}" r="3" fill="${col}" stroke="var(--panel)" stroke-width="2"/>`).join("") : "");
  } else {
    const bw = Math.max(2, Math.min(28, iw / n - 2));
    marks = pts.map((p, i) => { const y = Y(Math.max(0, p.v)), h = Math.max(1, Math.abs(Y(p.v) - Y(0)));
      return `<rect x="${X(i) - bw / 2}" y="${y}" width="${bw}" height="${h}" rx="${Math.min(4, bw / 2)}" fill="${color || (p.v >= 0 ? "var(--up)" : "var(--down)")}"/>`; }).join("") +
      `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--mute)" stroke-width="1"/>`;
  }
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}">
    <g class="grid">${ticks.map((t) => `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(t)}" y2="${Y(t)}"/>`).join("")}</g>
    <g class="axis">${ticks.map((t) => `<text x="${W - m.r + 6}" y="${Y(t) + 3}">${fmt(t)}</text>`).join("")}
      ${xt.map((i) => `<text x="${X(i)}" y="${H - 6}" text-anchor="${n === 1 ? "middle" : i === 0 ? "start" : i === n - 1 ? "end" : "middle"}">${pts[i].d.slice(5)}</text>`).join("")}</g>
    ${marks}<line class="xh" y1="${m.t}" y2="${H - m.b}" stroke="var(--mute)" stroke-dasharray="3 3" style="display:none"/>
    <rect x="${m.l}" y="0" width="${iw}" height="${H}" fill="transparent"/></svg><div class="tip"></div>`;
  const svg = el.querySelector("svg"), tip = el.querySelector(".tip"), xh = svg.querySelector(".xh");
  svg.addEventListener("mousemove", (ev) => {
    const r = svg.getBoundingClientRect(), x = ((ev.clientX - r.left) / r.width) * W;
    const i = type === "bar" ? Math.max(0, Math.min(n - 1, Math.floor((x - m.l) / (iw / n)))) : Math.max(0, Math.min(n - 1, Math.round(((x - m.l) / iw) * (n - 1))));
    const p = pts[i], px = X(i);
    xh.setAttribute("x1", px); xh.setAttribute("x2", px); xh.style.display = "";
    tip.innerHTML = `${p.d} · <b>${fmt(p.v)}</b>${p.note ? `<br><span class="mute">${esc(p.note)}</span>` : ""}`;
    tip.style.display = "block";
    tip.style.left = `${Math.min((px / W) * r.width + 12, r.width - 260)}px`; tip.style.top = "8px";
  });
  svg.addEventListener("mouseleave", () => { tip.style.display = "none"; xh.style.display = "none"; });
}

const REGIME_CLS = (r) => /risk-on/i.test(r || "") ? "on" : /risk-off/i.test(r || "") ? "off" : "mixed";
// 투자자 3주체 색: 상승 빨강·하락 파랑(방향)과 겹치지 않는 고정 색. 순서·색은 주체에 고정
const INV = [["foreign", "외국인", "var(--inv-f)"], ["inst", "기관", "var(--inv-i)"], ["retail", "개인", "var(--inv-r)"]];

// 다중 라인 (series: [{name, color, v: []}], 같은 날짜축) + 끝 라벨 + 범례 + 툴팁
function drawLines(el, dates, series, { fmt = (v) => num(v), label = "" } = {}) {
  if (!dates.length) { el.innerHTML = '<p class="mute" style="padding:12px">데이터가 쌓이면 표시됩니다</p>'; return; }
  const W = el.clientWidth || 900, H = (el.clientHeight || 300) - 24, m = { l: 8, r: 96, t: 10, b: 22 }, n = dates.length, iw = W - m.l - m.r;
  const all = series.flatMap((s) => s.v).concat(0);
  let y0 = Math.min(...all), y1 = Math.max(...all); const pad = (y1 - y0) * 0.08 || 1; y0 -= pad; y1 += pad;
  const X = (i) => m.l + (n === 1 ? iw / 2 : (i / (n - 1)) * iw), Y = (v) => m.t + (1 - (v - y0) / (y1 - y0)) * (H - m.t - m.b);
  // 끝 라벨: 서로 13px 이상 떨어뜨림
  const ends = series.map((s) => ({ s, y: Y(s.v[n - 1]) })).sort((a, b) => a.y - b.y);
  for (let i = 1; i < ends.length; i++) ends[i].y = Math.max(ends[i].y, ends[i - 1].y + 13);
  const over = ends[ends.length - 1].y - (H - m.b); if (over > 0) ends.forEach((e) => (e.y -= over));
  const xt = [...new Set([0, Math.round((n - 1) / 2), n - 1])];
  el.innerHTML = `<div class="lg">${series.map((s) => `<span><i style="background:${s.color}"></i>${s.name}</span>`).join("")}</div>
    <svg viewBox="0 0 ${W} ${H}" style="height:${H}px" role="img" aria-label="${esc(label)}">
    <line x1="${m.l}" x2="${W - m.r}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--mute)" stroke-width="1"/>
    ${series.map((s) => `<path d="${s.v.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("")}" fill="none" stroke="${s.color}" stroke-width="2" stroke-linejoin="round"/>
      <circle cx="${X(n - 1)}" cy="${Y(s.v[n - 1])}" r="4" fill="${s.color}" stroke="var(--panel)" stroke-width="2"/>`).join("")}
    <g class="axis">${ends.map((e) => `<text x="${W - m.r + 8}" y="${e.y + 4}">${e.s.name} ${fmt(e.s.v[n - 1])}</text>`).join("")}
      ${xt.map((i) => `<text x="${X(i)}" y="${H - 6}" text-anchor="${n === 1 ? "middle" : i === 0 ? "start" : i === n - 1 ? "end" : "middle"}">${dates[i].slice(5)}</text>`).join("")}</g>
    <line class="xh" y1="${m.t}" y2="${H - m.b}" stroke="var(--mute)" stroke-dasharray="3 3" style="display:none"/>
    <rect x="0" y="0" width="${W}" height="${H}" fill="transparent"/></svg><div class="tip"></div>`;
  const svg = el.querySelector("svg"), tip = el.querySelector(".tip"), xh = svg.querySelector(".xh");
  svg.addEventListener("pointermove", (ev) => {
    const r = svg.getBoundingClientRect(), x = ((ev.clientX - r.left) / r.width) * W;
    const i = Math.max(0, Math.min(n - 1, Math.round(((x - m.l) / iw) * (n - 1)))), px = X(i);
    xh.setAttribute("x1", px); xh.setAttribute("x2", px); xh.style.display = "";
    tip.innerHTML = `${dates[i]}<br>` + series.map((s) => `<i style="background:${s.color}"></i>${s.name} <b>${fmt(s.v[i])}</b>`).join("<br>");
    tip.style.display = "block";
    tip.style.left = `${Math.max(0, Math.min((px / W) * r.width + 12, r.width - 150))}px`; tip.style.top = "30px";
  });
  svg.addEventListener("pointerleave", () => { tip.style.display = "none"; xh.style.display = "none"; });
}

// 아침 시가 예상 채점 (app/analysis/open_model.py 의 score 와 같은 규칙)
const IMPLIED_MODEL = "fv10", FLAT = 0.5;
function scoreOpen(idx, daily) {
  const day = Object.fromEntries(daily.filter((d) => !d.prov && d.gap != null && d.chg != null).map((d) => [d.date, d]));
  const s = { calls: 0, open: 0, close: 0, flat: 0, oldN: 0, oldHit: 0 };
  for (const r of idx) {
    const v = r.m.kospi_implied, d = day[r.date];
    if (r.session !== "preopen" || v == null || !d) continue;
    if (r.m.implied_model !== IMPLIED_MODEL) { s.oldN++; s.oldHit += v * d.chg > 0; continue; }
    if (Math.abs(v) < FLAT) { s.flat++; continue; }
    s.calls++; s.open += v * d.gap > 0; s.close += v * d.chg > 0;
  }
  return s;
}

async function loadArchive() {
  const [idx, daily] = await Promise.all([getArchive(), getDaily()]);
  const callOf = Object.fromEntries(idx.filter((r) => r.session === "close").map((r) => [r.date, r.call]));
  const st = { sess: "all", metric: "kospi", range: "3M" };
  const METRICS = {
    kospi: { name: "KOSPI 종가", type: "line", day: "close", fmt: (v) => num(v, 0) },
    foreign: { name: "외국인(억)", type: "bar", day: "foreign", fmt: (v) => Math.round(v).toLocaleString() },
    inst: { name: "기관(억)", type: "bar", day: "inst", fmt: (v) => Math.round(v).toLocaleString() },
    retail: { name: "개인(억)", type: "bar", day: "retail", fmt: (v) => Math.round(v).toLocaleString() },
    cumf: { name: "수급 누적 비교", fmt: (v) => Math.round(v).toLocaleString() },
    usdkrw: { name: "USD/KRW", type: "line", get: (r) => r.m.usdkrw, fmt: (v) => num(v, 0) },
    vix: { name: "VIX", type: "line", get: (r) => r.m.vix, fmt: (v) => num(v, 1) },
  };
  const RANGES = { "1M": 31, "3M": 92, "1Y": 366, All: 1e5 };
  const since = () => new Date(Date.now() - RANGES[st.range] * 864e5).toISOString().slice(0, 10);
  const closes = () => idx.filter((r) => r.session === "close" && r.date >= since());
  const days = () => daily.filter((d) => d.date >= since());

  // stats
  const renderStats = () => {
    const ds = days(), sc = scoreOpen(idx, daily), sum = (k) => ds.reduce((a, d) => a + (d[k] || 0), 0);
    const kchg = ds.length > 1 ? (ds[ds.length - 1].close / ds[0].close - 1) * 100 : null;
    const old = sc.oldN ? ` · 이전 방식 ${sc.oldHit}/${sc.oldN}` : "", flat = sc.flat ? ` · 보합권 ${sc.flat}일 제외` : "";
    const flowDays = ds.filter((d) => d.foreign != null).length;
    $("#ar-stats").innerHTML = [
      ["기록된 세션", `${idx.length}`, `${new Set(idx.map((r) => r.date)).size}거래일`],
      ["아침 예상 적중 (시가 · 종가)", sc.calls ? `${sc.open}/${sc.calls} · ${sc.close}/${sc.calls}` : "집계 시작", (sc.calls ? "방향 콜 기준" : "새 계산식 적용 후 누적") + flat + old],
      ...INV.map(([k, n]) => [`${n} 누적 (${st.range})`, flowDays ? eok(sum(k)) + "억" : "—", `KOSPI · ${flowDays}거래일 합계`]),
      [`KOSPI (${st.range})`, kchg == null ? "—" : pct(kchg), ds.length ? `${ds[0].date.slice(5)} → ${ds[ds.length - 1].date.slice(5)}` : ""],
    ].map(([n, v, c]) => `<div class="tile" style="cursor:default"><div class="n">${n}</div><div class="v">${v}</div><div class="c mute">${c}</div></div>`).join("");
  };

  const renderChart = () => {
    document.querySelectorAll("#ar-metric button").forEach((b) => b.classList.toggle("on", b.dataset.m === st.metric));
    document.querySelectorAll("#ar-range button").forEach((b) => b.classList.toggle("on", b.dataset.r === st.range));
    const M = METRICS[st.metric], rows = closes();
    if (st.metric === "cumf") {
      const ds = days().filter((d) => INV.every(([k]) => d[k] != null));
      drawLines($("#ar-chart"), ds.map((d) => d.date), INV.map(([k, name, color]) => { let c = 0; return { name, color, v: ds.map((d) => (c += d[k])) }; }), { fmt: M.fmt, label: "투자자별 누적 순매수(억)" });
    } else {
      const pts = M.day ? days().filter((d) => d[M.day] != null).map((d) => ({ d: d.date, v: d[M.day], note: (d.prov ? "잠정 · " : "") + (callOf[d.date] || "") }))
        : rows.filter((r) => M.get(r) != null).map((r) => ({ d: r.date, v: M.get(r), note: r.call }));
      drawSeries($("#ar-chart"), pts, { type: M.type, fmt: M.fmt, label: M.name });
    }
    $("#ar-regime").innerHTML = rows.map((r) => `<span class="rg ${REGIME_CLS(r.regime)}" title="${esc(r.date + " · " + (r.regime || "") + " — " + (r.call || ""))}"></span>`).join("") +
      (rows.length ? `<div class="rg-legend"><span class="rg on"></span>Risk-on <span class="rg mixed"></span>Mixed <span class="rg off"></span>Risk-off</div>` : "");
  };
  $("#ar-metric").innerHTML = Object.entries(METRICS).map(([k, v]) => `<button data-m="${k}">${v.name}</button>`).join("");
  $("#ar-range").innerHTML = Object.keys(RANGES).map((k) => `<button data-r="${k}">${k}</button>`).join("");
  $("#ar-metric").onclick = (e) => { if (e.target.dataset.m) { st.metric = e.target.dataset.m; renderChart(); } };
  $("#ar-range").onclick = (e) => { if (e.target.dataset.r) { st.range = e.target.dataset.r; renderStats(); renderChart(); } };
  renderStats(); renderChart();

  // 그날 장중·마감에 기록된 수급. 마감 행은 확정치가 있으면 확정치로
  const dayOf = Object.fromEntries(daily.map((d) => [d.date, d]));
  const flowCells = (r) => INV.map(([k]) => {
    const d = dayOf[r.date], live = r.m.foreign_date === r.date;
    const v = r.session === "close" && d?.[k] != null ? d[k] : live && r.session !== "weekly" ? r.m[`${k}_kospi_eok`] : null;
    return `<td class="num">${v == null ? "" : eok(v)}</td>`;
  }).join("");

  const renderTable = () => {
    document.querySelectorAll("#ar-sess button").forEach((b) => b.classList.toggle("on", b.dataset.s === st.sess));
    const rows = idx.filter((r) => st.sess === "all" || r.session === st.sess || (st.sess === "hourly" && isHourly(r.session))).slice().reverse().slice(0, 150);
    $("#ar-table").innerHTML = `<tr><th>Date</th><th>Session</th><th>Regime</th><th>Call / Key Takeaways</th><th class="num">KOSPI</th><th class="num">외국인(억)</th><th class="num">기관</th><th class="num">개인</th></tr>` +
      (rows.map((r) => `<tr data-d="${r.date}" data-s="${r.session}">
        <td>${r.date.slice(5)} ${"일월화수목금토"[new Date(r.date + "T12:00:00Z").getUTCDay()]}</td><td>${sessShort(r.session)}</td>
        <td><span class="badge rgb ${REGIME_CLS(r.regime)}">${esc(r.regime || "—")}</span></td>
        <td class="label"><b>${esc(r.call)}</b>${(r.takeaways || []).length ? `<div class="ev">${r.takeaways.map(esc).join(" · ")}</div>` : ""}</td>
        <td class="num">${r.session === "preopen" ? `<span class="mute">예상</span> ${pct(r.m.kospi_implied, 1)}` : pct(r.session === "close" ? dayOf[r.date]?.chg ?? r.m.kospi_chg : r.m.kospi_chg)}</td>
        ${flowCells(r)}</tr>`).join("") ||
        '<tr><td colspan="8" class="mute">아직 기록 없음 — 첫 세션 발송 후 쌓입니다.</td></tr>');
    document.querySelectorAll("#ar-table tr[data-d]").forEach((tr) => tr.addEventListener("click", () => openEntry(tr.dataset.d, tr.dataset.s)));
  };
  $("#ar-sess").innerHTML = [["all", "All"], ...Object.entries(SESS_SHORT)].map(([k, v]) => `<button data-s="${k}">${v}</button>`).join("");
  $("#ar-sess").onclick = (e) => { if (e.target.dataset.s) { st.sess = e.target.dataset.s; renderTable(); } };
  renderTable();
}

// ---------------------------------------------------------------- Screener
async function loadScreener() {
  let sc;
  try { sc = await api("/api/screens"); }
  catch (e) { $("#sc-body").innerHTML = `<div class="card mute">스크리너 결과가 아직 없습니다 — 매일 아침 Pre-Open 세션에서 갱신됩니다. (${esc(e.message)})</div>`; return; }
  $("#sc-asof").textContent = `as of ${sc.asof || ""}`;
  let mkt = "US";
  const render = () => {
    document.querySelectorAll("#sc-mkt button").forEach((b) => b.classList.toggle("on", b.dataset.m === mkt));
    const S = sc[mkt] || {};
    if (S._note) { $("#sc-body").innerHTML = `<div class="card warn">${esc(S._note)}</div>`; return; }
    $("#sc-body").innerHTML = Object.entries(S).map(([style, v]) => `<div class="card">
      <div class="card-h">${esc(style)} <span class="pill">${(v.picks || []).length}</span></div>
      <p class="hint" style="margin:0 0 8px">${esc(v.desc)}</p>
      <table><tr><th>종목</th><th class="num">가격</th><th class="num">1D</th><th>근거</th></tr>
      ${(v.picks || []).map((p) => `<tr><td><a class="lnk" href="${mkt === "KR" ? naver(p.symbol) : yahoo(p.symbol)}" target="_blank">${esc(mkt === "KR" ? p.name : p.symbol)}</a>${mkt === "KR" ? ` <span class="mute">${esc(p.symbol)}</span>` : ""}</td>
        <td class="num">${num(p.price, mkt === "KR" ? 0 : 2)}</td><td class="num">${pct(p.chg_1d)}</td><td class="ev">${esc(p.why)}</td></tr>`).join("") || '<tr><td colspan="4" class="mute">조건 충족 종목 없음</td></tr>'}
      </table></div>`).join("") || '<div class="card mute">결과 없음</div>';
  };
  $("#sc-mkt").innerHTML = ["US", "KR"].map((m) => `<button data-m="${m}">${m === "US" ? "🇺🇸 US" : "🇰🇷 KR"}</button>`).join("");
  $("#sc-mkt").onclick = (e) => { if (e.target.dataset.m) { mkt = e.target.dataset.m; render(); } };
  render();
}

// ---------------------------------------------------------------- wiring
const loaded = {};
function show(tab) {
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("active", s.id === `tab-${tab}`));
  if (!loaded[tab]) { loaded[tab] = true; ({ overnight: loadOvernight, us: () => loadUS(), kr: loadKR, color: loadColor, archive: loadArchive, screener: loadScreener, short: loadShort, ficc: () => loadFicc() })[tab](); }
  if (location.hash.slice(1).split("/")[0] !== tab) history.replaceState(null, "", `#${tab}`); // #ficc/날짜/세션 링크는 유지
}
document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => show(b.dataset.tab)));
$("#drawer-x").onclick = () => $("#drawer").classList.add("hidden");
$("#drawer").onclick = (e) => { if (e.target.id === "drawer") $("#drawer").classList.add("hidden"); };
$("#us-form").onsubmit = (e) => { e.preventDefault(); loadUS($("#us-syms").value.trim()); };
$("#refresh").onclick = async () => {
  await api("/api/refresh", { method: "POST" });
  Object.keys(loaded).forEach((k) => delete loaded[k]);
  ARCHIVE = null;
  show((location.hash || "#color").slice(1).split("/")[0]);
};
if (STATIC) { $("#refresh").style.display = "none"; $("#us-form").style.display = "none"; }
api("/api/status").then((s) => {
  if (s.static) { $("#status").innerHTML = `📸 Snapshot ${esc(s.generated)}`; return; }
  $("#status").innerHTML = `LLM ${s.llm ? "✅ " + s.llm_provider + " " + (s.llm_model || "") : "❌ (rule-based)"} · KRX 로그인 ${s.krx_login ? "✅" : "❌"} · KRX OpenAPI ${s.krx_openapi ? "✅" : "❌"}`;
});
const TABS = ["color", "archive", "screener", "overnight", "us", "kr", "short", "ficc"];
const initTab = (location.hash || "").slice(1).split("/")[0];
show(TABS.includes(initTab) ? initTab : "color");
