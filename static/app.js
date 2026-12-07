// Hedge Fund Agent dashboard — vanilla JS, 빌드 불필요
const $ = (s) => document.querySelector(s);
const STATIC = !!window.STATIC_MODE; // GitHub Pages 스냅샷 모드
const staticKey = (p) => p.replace(/[^A-Za-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
const api = async (p, opt) => {
  if (STATIC) {
    if (opt && opt.method === "POST") return {};
    const r = await fetch(`data/${staticKey(p)}.json`, { cache: "no-store" });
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

const tiles = (rows) => rows.map((r) => `
  <div class="tile"><div class="n">${esc(r.name)}</div>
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
      ? `KOSPI implied open: <b>${pct(i.kospi_implied_pct)}</b> &nbsp;|&nbsp; EWY ${pct(i.ewy_pct)} · USD/KRW ${pct(i.usdkrw_pct)} <div class="mute" style="font-size:11px">${esc(i.note)}</div>`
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
    document.querySelectorAll("#us-indices .tile").forEach((t, i) => (t.onclick = () => usChartGo(o.indices[i].symbol)));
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
    document.querySelectorAll("#kr-indices .tile").forEach((t, i) => (t.onclick = () => krChartGo(kt[i].symbol)));
    let h = "";
    for (const [mkt, rows] of Object.entries(o.market_flows || {})) {
      if (!rows.length) continue;
      const last = rows[rows.length - 1];
      const mx = Math.max(...["외국인합계", "기관합계", "개인"].map((k) => Math.abs(last[k] || 0)), 1);
      h += `<div style="margin-bottom:10px"><b>${mkt}</b> <span class="mute">${last.date}</span>` +
        ["외국인합계", "기관합계", "개인", "기타법인"].map((k) => bar(k.replace("합계", ""), last[k] || 0, mx, null, true)).join("") +
        `<div class="mute" style="font-size:11px">외국인 5일 누적: ${eok(rows.slice(-5).reduce((s, r) => s + (r["외국인합계"] || 0), 0))}억</div></div>`;
    }
    $("#kr-flows").innerHTML = h || `<p class="warn">수급 데이터 없음 — .env 에 KRX_ID / KRX_PW (data.krx.co.kr 계정) 설정 필요</p>`;
    const tb = (d) => d && d.buy ? `<table><tr><th>순매수</th><th class="num">억</th><th>순매도</th><th class="num">억</th></tr>` +
      d.buy.map((b, i) => `<tr><td>${esc(b.name)}</td><td class="num">${eok(b.net_buy_eok)}</td><td>${esc(d.sell[i]?.name)}</td><td class="num">${eok(d.sell[i]?.net_buy_eok)}</td></tr>`).join("") + "</table>"
      : '<p class="warn">데이터 없음 (KRX 로그인 필요)</p>';
    $("#kr-foreign").innerHTML = tb(o.foreign_top);
    $("#kr-inst").innerHTML = tb(o.inst_top);
  }).catch((e) => ($("#kr-indices").innerHTML = `<div class="warn">${e}</div>`));

  $("#kr-wl").innerHTML = '<tr><td class="mute">수급·공매도 분석 중… (KRX 조회로 30초 이상 걸릴 수 있음)</td></tr>';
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

// ---------------------------------------------------------------- Module 4
async function loadColor() {
  $("#color-note").classList.add("loading");
  $("#color-note").textContent = "마켓 컬러 작성 중… (미국·한국 데이터를 모두 모아서 30초~1분)";
  try {
    const c = await api("/api/color");
    $("#color-engine").textContent = c.engine;
    $("#color-note").classList.remove("loading");
    $("#color-note").innerHTML = md(c.markdown);
    $("#color-copy").onclick = () => navigator.clipboard.writeText(c.markdown).then(() => ($("#color-copy").textContent = "Copied ✓"));
  } catch (e) { $("#color-note").innerHTML = `<span class="warn">${e}</span>`; }
}

// ---------------------------------------------------------------- wiring
const loaded = {};
function show(tab) {
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("active", s.id === `tab-${tab}`));
  if (!loaded[tab]) { loaded[tab] = true; ({ overnight: loadOvernight, us: () => loadUS(), kr: loadKR, color: loadColor })[tab](); }
  location.hash = tab;
}
document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => show(b.dataset.tab)));
$("#drawer-x").onclick = () => $("#drawer").classList.add("hidden");
$("#drawer").onclick = (e) => { if (e.target.id === "drawer") $("#drawer").classList.add("hidden"); };
$("#us-form").onsubmit = (e) => { e.preventDefault(); loadUS($("#us-syms").value.trim()); };
$("#refresh").onclick = async () => {
  await api("/api/refresh", { method: "POST" });
  Object.keys(loaded).forEach((k) => delete loaded[k]);
  show((location.hash || "#overnight").slice(1));
};
if (STATIC) { $("#refresh").style.display = "none"; $("#us-form").style.display = "none"; }
api("/api/status").then((s) => {
  if (s.static) { $("#status").innerHTML = `📸 Snapshot ${esc(s.generated)}`; return; }
  $("#status").innerHTML = `LLM ${s.llm ? "✅ " + s.llm_provider : "❌ (rule-based)"} · KRX 로그인 ${s.krx_login ? "✅" : "❌"} · KRX OpenAPI ${s.krx_openapi ? "✅" : "❌"}`;
});
show((location.hash || "#overnight").slice(1) || "overnight");
