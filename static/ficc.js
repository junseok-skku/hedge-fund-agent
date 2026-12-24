// FICC 탭 — 커브·스프레드·외국인 국채선물 + 하루 2회 데스크 노트. 공용 함수(api, esc, num, OWNER)는 app.js
const FC = { kr: "var(--inv-f)", us: "var(--inv-r)", c3: "var(--inv-i)" };
const FICC_SESS = { morning: "08:30 Morning", close: "18:15 Close" };

// 여러 선 그래프. xs: x축 라벨, series: [{name, color, v: [숫자|null], dash}]. 축은 데이터 범위에 맞춤(zero: 0 기준선 포함)
function ficcLines(el, xs, series, { fmt = (v) => num(v), zero = false, dots = false, label = "" } = {}) {
  series = series.filter((s) => s.v.some((v) => v != null));
  if (xs.length < 2 || !series.length) { el.innerHTML = '<p class="mute" style="padding:12px">데이터가 쌓이면 표시됩니다</p>'; return; }
  const W = el.clientWidth || 900, H = (el.clientHeight || 300) - 24, m = { l: 8, r: 58, t: 10, b: 22 }, n = xs.length;
  const all = series.flatMap((s) => s.v).filter((v) => v != null).concat(zero ? 0 : []);
  let y0 = Math.min(...all), y1 = Math.max(...all); const pad = (y1 - y0) * 0.08 || 1; y0 -= pad; y1 += pad;
  const X = (i) => m.l + (i / (n - 1)) * (W - m.l - m.r), Y = (v) => m.t + (1 - (v - y0) / (y1 - y0)) * (H - m.t - m.b);
  const ticks = [0, 1, 2, 3].map((i) => y0 + ((y1 - y0) * (i + 0.5)) / 4);
  const xt = n <= 10 ? xs.map((_, i) => i) : [0, Math.round((n - 1) / 3), Math.round((2 * (n - 1)) / 3), n - 1];
  const path = (v) => { let pen = false; return v.map((y, i) => { if (y == null) return ""; const c = `${pen ? "L" : "M"}${X(i).toFixed(1)},${Y(y).toFixed(1)}`; pen = true; return c; }).join(""); };
  el.innerHTML = `<div class="lg">${series.map((s) => `<span><i style="background:${s.color};${s.dash ? "opacity:.45" : ""}"></i>${esc(s.name)}</span>`).join("")}</div>
    <svg viewBox="0 0 ${W} ${H}" style="height:${H}px" role="img" aria-label="${esc(label)}">
    <g class="grid">${ticks.map((t) => `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(t)}" y2="${Y(t)}"/>`).join("")}</g>
    ${zero ? `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--mute)"/>` : ""}
    ${series.map((s) => `<path d="${path(s.v)}" fill="none" stroke="${s.color}" stroke-width="2" stroke-linejoin="round" ${s.dash ? 'stroke-dasharray="4 4" opacity=".6"' : ""}/>` +
      (dots && !s.dash ? s.v.map((v, i) => (v == null ? "" : `<circle cx="${X(i)}" cy="${Y(v)}" r="4" fill="${s.color}" stroke="var(--panel)" stroke-width="2"/>`)).join("") : "")).join("")}
    <g class="axis">${ticks.map((t) => `<text x="${W - m.r + 6}" y="${Y(t) + 3}">${fmt(t)}</text>`).join("")}
      ${xt.map((i) => `<text x="${X(i)}" y="${H - 6}" text-anchor="${i === 0 ? "start" : i === n - 1 ? "end" : "middle"}">${esc(xs[i])}</text>`).join("")}</g>
    <line class="xh" y1="${m.t}" y2="${H - m.b}" stroke="var(--mute)" stroke-dasharray="3 3" style="display:none"/>
    <rect x="0" y="0" width="${W}" height="${H}" fill="transparent"/></svg><div class="tip"></div>`;
  const svg = el.querySelector("svg"), tip = el.querySelector(".tip"), xh = svg.querySelector(".xh");
  svg.addEventListener("pointermove", (ev) => {
    const r = svg.getBoundingClientRect(), x = ((ev.clientX - r.left) / r.width) * W;
    const i = Math.max(0, Math.min(n - 1, Math.round(((x - m.l) / (W - m.l - m.r)) * (n - 1)))), px = X(i);
    xh.setAttribute("x1", px); xh.setAttribute("x2", px); xh.style.display = "";
    tip.innerHTML = `${esc(xs[i])}<br>` + series.map((s) => `<i style="background:${s.color}"></i>${esc(s.name)} <b>${s.v[i] == null ? "—" : fmt(s.v[i])}</b>`).join("<br>");
    tip.style.display = "block"; tip.style.left = `${Math.max(0, Math.min((px / W) * r.width + 12, r.width - 170))}px`; tip.style.top = "30px";
  });
  svg.addEventListener("pointerleave", () => { tip.style.display = "none"; xh.style.display = "none"; });
}

const ficcHtml = (e) => (e.telegram_html || "").replace(OWNER ? /$^/ : /\n?<i>engine: [^<]*<\/i>/, "").replace(/\n?👉 <a [^>]*>[^<]*<\/a>/, "");

async function openFicc(date, session) {
  $("#drawer").classList.remove("hidden");
  $("#drawer-body").innerHTML = '<p class="mute">불러오는 중…</p>';
  try { $("#drawer-body").innerHTML = `<div class="tgnote">${ficcHtml(await api(`/api/ficc/${date}/${session}`))}</div>`; }
  catch (e) { $("#drawer-body").innerHTML = `<p class="warn">${esc(e.message)}</p>`; }
}

async function loadFicc() {
  const [idx, rows] = await Promise.all([api("/api/ficc").catch(() => []), api("/api/ficc/series").catch(() => [])]);
  const recent = idx.slice().reverse();

  // 노트: 가장 최근 Morning / Close
  const last = Object.fromEntries(Object.keys(FICC_SESS).map((s) => [s, recent.find((r) => r.session === s)]).filter(([, r]) => r));
  const showNote = async (s) => {
    document.querySelectorAll("#fi-sess button").forEach((b) => b.classList.toggle("on", b.dataset.s === s));
    $("#fi-date").textContent = `FICC Desk Note · ${last[s].date}`;
    try { const e = await api(`/api/ficc/${last[s].date}/${s}`); $("#fi-note").classList.remove("loading"); $("#fi-note").innerHTML = ficcHtml(e); }
    catch (err) { $("#fi-note").textContent = err.message; }
  };
  $("#fi-sess").innerHTML = Object.keys(last).map((s) => `<button data-s="${s}">${FICC_SESS[s]}</button>`).join("");
  $("#fi-sess").onclick = (e) => { if (e.target.dataset.s) showNote(e.target.dataset.s); };
  if (recent.length) showNote(recent[0].session); else $("#fi-note").textContent = "첫 노트가 나오면 여기에 표시됩니다.";

  // 상단 타일
  const at = (k, t, i = 0) => { const v = rows.filter((r) => r[k]?.[t] != null); return v.length > i ? v[v.length - 1 - i][k][t] : null; };
  const spread = (k, a, b) => rows.filter((r) => r[k]?.[a] != null && r[k]?.[b] != null).map((r) => (r[k][a] - r[k][b]) * 100);
  const bpTxt = (v) => (v == null ? "—" : `<span class="${cls(Math.abs(v) < 0.05 ? 0 : v)}">${v > 0 ? "+" : ""}${v.toFixed(1)}bp</span>`);
  const lvl = (name, k, t, d) => [name, at(k, t) == null ? "—" : `${at(k, t).toFixed(d)}%`, at(k, t, 1) == null ? "" : bpTxt((at(k, t) - at(k, t, 1)) * 100)];
  const sp = (name, k, a, b) => { const v = spread(k, a, b); return [name, v.length ? `${v[v.length - 1].toFixed(1)}bp` : "—", v.length > 1 ? bpTxt(v[v.length - 1] - v[v.length - 2]) : ""]; };
  $("#fi-tiles").innerHTML = rows.length ? [lvl("국고 3년", "kr", "3", 3), lvl("국고 10년", "kr", "10", 3), lvl("국고 30년", "kr", "30", 3), sp("국고 3s10s", "kr", "10", "3"),
    lvl("미 2년", "us", "2", 2), lvl("미 10년", "us", "10", 2), sp("미 2s10s", "us", "10", "2"), sp("AA- 3년 스프레드", "kr", "AA", "3")]
    .map(([n, v, c]) => `<div class="tile" style="cursor:default"><div class="n">${n}</div><div class="v">${v}</div><div class="c">${c}</div></div>`).join("") : "";

  // 커브: 최근 vs 약 한 달 전(20거래일)
  const curve = (k, ts, back) => { const v = rows.filter((r) => r[k]?.["10"] != null); const r = v[Math.max(0, v.length - 1 - back)]; return ts.map((t) => r?.[k]?.[t] ?? null); };
  const T0 = ["1", "2", "3", "5", "10", "30"], lab = T0.map((t) => `${t}Y`);
  const drawCurve = () => ficcLines($("#fi-curve"), lab, [
    { name: "국고채", color: FC.kr, v: curve("kr", T0, 0) }, { name: "국고채 한 달 전", color: FC.kr, v: curve("kr", T0, 20), dash: true },
    { name: "미 국채", color: FC.us, v: curve("us", T0, 0) }, { name: "미 국채 한 달 전", color: FC.us, v: curve("us", T0, 20), dash: true }], { dots: true, label: "국고채·미 국채 수익률곡선" });

  // 추이
  const V = {
    lvl: { name: "국고 금리", s: (R) => [["3년", "3", FC.kr], ["10년", "10", FC.us], ["30년", "30", FC.c3]].map(([n, t, c]) => ({ name: n, color: c, v: R.map((r) => r.kr?.[t] ?? null) })), fmt: (v) => v.toFixed(2) + "%" },
    slope: { name: "커브 (3s10s · 10s30s)", zero: true, s: (R) => [["3s10s", "10", "3", FC.kr], ["10s30s", "30", "10", FC.us]].map(([n, a, b, c]) => ({ name: n, color: c, v: R.map((r) => (r.kr?.[a] != null && r.kr?.[b] != null ? (r.kr[a] - r.kr[b]) * 100 : null)) })), fmt: (v) => v.toFixed(0) + "bp" },
    diff: { name: "미-한 금리차", s: (R) => [["3년", "3", FC.kr], ["10년", "10", FC.us]].map(([n, t, c]) => ({ name: n, color: c, v: R.map((r) => (r.us?.[t] != null && r.kr?.[t] != null ? (r.us[t] - r.kr[t]) * 100 : null)) })), fmt: (v) => v.toFixed(0) + "bp" },
    aa: { name: "AA- 스프레드", s: (R) => [{ name: "AA- 3년 − 국고 3년", color: FC.kr, v: R.map((r) => (r.kr?.AA != null && r.kr?.["3"] != null ? (r.kr.AA - r.kr["3"]) * 100 : null)) }], fmt: (v) => v.toFixed(0) + "bp" },
    flow: { name: "외국인 선물 누적", zero: true, only: (r) => r.f?.["3"] != null && r.f?.["10"] != null, s: (R) => [["3년 선물", "3", FC.kr], ["10년 선물", "10", FC.us]].map(([n, t, c]) => { let a = 0; return { name: n, color: c, v: R.map((r) => (a += r.f[t])) }; }), fmt: (v) => Math.round(v).toLocaleString() },
  };
  const st = { v: "lvl", n: 60 };
  const drawTrend = () => {
    document.querySelectorAll("#fi-view button").forEach((b) => b.classList.toggle("on", b.dataset.v === st.v));
    document.querySelectorAll("#fi-range button").forEach((b) => b.classList.toggle("on", +b.dataset.n === st.n));
    const o = V[st.v], R = (o.only ? rows.filter(o.only) : rows).slice(-st.n);
    ficcLines($("#fi-trend"), R.map((r) => r.date.slice(2)), o.s(R), { fmt: o.fmt, zero: o.zero, label: o.name });
  };
  $("#fi-view").innerHTML = Object.entries(V).map(([k, o]) => `<button data-v="${k}">${o.name}</button>`).join("");
  $("#fi-range").innerHTML = [[20, "1M"], [60, "3M"], [260, "1Y"]].map(([n, l]) => `<button data-n="${n}">${l}</button>`).join("");
  $("#fi-view").onclick = (e) => { if (e.target.dataset.v) { st.v = e.target.dataset.v; drawTrend(); } };
  $("#fi-range").onclick = (e) => { if (e.target.dataset.n) { st.n = +e.target.dataset.n; drawTrend(); } };
  drawCurve(); drawTrend();

  $("#fi-table").innerHTML = "<tr><th>Date</th><th>Session</th><th>Call</th></tr>" + (recent.slice(0, 80).map((r) => `<tr data-d="${r.date}" data-s="${r.session}">
    <td>${r.date.slice(5)}</td><td>${FICC_SESS[r.session].slice(6)}</td><td class="label"><b>${esc(r.call)}</b><div class="ev">${(r.takeaways || []).map(esc).join(" · ")}</div></td></tr>`).join("") || '<tr><td colspan="3" class="mute">아직 기록 없음</td></tr>');
  document.querySelectorAll("#fi-table tr[data-d]").forEach((tr) => tr.addEventListener("click", () => openFicc(tr.dataset.d, tr.dataset.s)));
}
