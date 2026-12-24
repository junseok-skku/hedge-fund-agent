"""FICC 노트 요약 카드 (텔레그램 사진). 휴대폰에서 확대 없이 읽히는 것이 기준이라 숫자 4개와 그림 2개만 담는다.

HTML → 헤드리스 크롬 스크린샷. GitHub 러너에는 크롬이 있고 한글 글꼴만 워크플로에서 설치한다.
실패하면 None → 글만 발송.
"""
from __future__ import annotations

import html
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)
W, SCALE = 400, 3
UP, DOWN, MUTE = "#d92d3a", "#2563eb", "#6b7280"  # 한국식: 오르면 빨강, 내리면 파랑

CSS = """
*{box-sizing:border-box;margin:0}
html{background:#fff}
body{width:400px;padding:18px 16px 14px;background:#fff;color:#111827;font:14px/1.4 "Noto Sans CJK KR","Noto Sans KR","Apple SD Gothic Neo",sans-serif}
.top{display:flex;justify-content:space-between;color:#6b7280;font-size:13px;font-weight:600}
h1{font-size:23px;line-height:1.32;font-weight:800;letter-spacing:-.02em;margin:8px 0 14px;word-break:keep-all;text-wrap:balance}
.tiles{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.t{background:#f3f4f6;border-radius:12px;padding:10px 12px}
.t .n{font-size:13px;color:#4b5563;font-weight:600}
.t .v{font-size:23px;font-weight:800;letter-spacing:-.02em;line-height:1.3}
.t .c{font-size:14px;font-weight:700}
h2{font-size:15px;font-weight:800;margin:18px 0 2px}
.s{font-size:12.5px;color:#6b7280}
svg{display:block;width:368px}
svg text{font-family:inherit}
"""


WJ = "\u2060"  # '원·달러' 가 줄 끝에서 갈라지지 않게 붙임


def _color(v: float) -> str:
    return UP if v > 0 else DOWN if v < 0 else MUTE


def bars(items: list[tuple[str, float]], fmt, h: int = 104, every: int = 1, hot_last: bool = False, floor: float = 0) -> str:
    """0 기준 위아래 막대. items: (라벨, 값). hot_last: 마지막 막대만 진하게 + 값 표시.
    floor: 세로축 최소 범위. 1bp 같은 작은 변화가 꽉 찬 막대로 보이지 않게 한다."""
    n, w = len(items), 368
    hi, lo = max([v for _, v in items] + [0]), min([v for _, v in items] + [0])
    if (short := floor - (hi - lo)) > 0:  # 움직임이 있는 쪽으로 축을 늘림
        hi, lo = (hi + short, lo) if hi >= -lo else (hi, lo - short)
    span = (hi - lo) or 1
    top, bot = 18 if hi > 0 else 4, 18 if lo < 0 else 4
    y = lambda v: top + (hi - v) / span * (h - top - bot)  # noqa: E731
    slot = w / n
    bw = min(slot * .6, 46)
    out = [f'<line x1="0" x2="{w}" y1="{y(0):.1f}" y2="{y(0):.1f}" stroke="#9ca3af"/>']
    for i, (lab, v) in enumerate(items):
        cx, last = slot * (i + .5), i == n - 1
        a, b = sorted((y(0), y(v)))
        op = 1 if not hot_last or last else .35
        out.append(f'<rect x="{cx - bw / 2:.1f}" y="{a:.1f}" width="{bw:.1f}" height="{max(b - a, 1.5):.1f}" rx="3" fill="{_color(v)}" opacity="{op}"/>')
        if not hot_last or last:
            tx = min(cx, w - 26) if hot_last else cx
            out.append(f'<text x="{tx:.1f}" y="{(a - 5) if v >= 0 else (b + 14):.1f}" text-anchor="middle" font-size="13" font-weight="700" fill="{_color(v)}">{fmt(v)}</text>')
        if (n - 1 - i) % every == 0:
            out.append(f'<text x="{cx:.1f}" y="{h + 14}" text-anchor="middle" font-size="12.5" fill="#4b5563">{html.escape(lab)}</text>')
    return f'<svg viewBox="0 0 {w} {h + 20}" height="{h + 20}">{"".join(out)}</svg>'


def card_html(c: dict) -> str:
    """c: {label, date, headline, tiles:[{name, value, chg, dir}], moves:{title, sub, items}, flow:{title, sub, items}}"""
    e = html.escape
    t = "".join(f'<div class="t"><div class="n">{e(x["name"])}</div><div class="v">{e(x["value"])}</div>'
                f'<div class="c" style="color:{_color(x["dir"])}">{"▲ " if x["dir"] > 0 else "▼ " if x["dir"] < 0 else ""}{e(x["chg"])}</div></div>' for x in c["tiles"])
    b = ""
    if c.get("moves"):
        m = c["moves"]
        b += f'<h2>{e(m["title"])}</h2><div class="s">{e(m["sub"])}</div>' + bars(m["items"], lambda v: f"{v:+.1f}" if round(v, 1) else "0", floor=5)
    if c.get("flow"):
        f = c["flow"]
        b += f'<h2>{e(f["title"])}</h2><div class="s">{e(f["sub"])}</div>' + bars(f["items"], lambda v: f"{v:+.1f}만", every=3, hot_last=True, floor=1)
    return (f'<!DOCTYPE html><html lang="ko"><meta charset="utf-8"><style>{CSS}</style><body><div class="top"><span>{e(c["label"])}</span><span>{e(c["date"])}</span></div>'
            f'<h1>{e(c["headline"]).replace("·", WJ + "·" + WJ)}</h1><div class="tiles">{t}</div>{b}</body></html>')


def _chrome() -> str | None:
    for x in (os.getenv("CHROME_BIN"), "google-chrome", "chromium", "chromium-browser", "chrome"):
        if x and (p := shutil.which(x)):
            return p
    return None


def render(c: dict) -> bytes | None:
    """PNG (아래 빈 여백 제거). 크롬이 없거나 실패하면 None."""
    exe = _chrome()
    if not exe:
        log.warning("chrome 없음 → 카드 생략")
        return None
    try:
        from io import BytesIO

        from PIL import Image, ImageChops
        with tempfile.TemporaryDirectory() as td:
            src, out = Path(td) / "c.html", Path(td) / "c.png"
            src.write_text(card_html(c), encoding="utf-8")
            subprocess.run([exe, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", f"--force-device-scale-factor={SCALE}",
                            f"--window-size={W + 200},1100", f"--screenshot={out}", src.as_uri()], check=True, timeout=60, capture_output=True)
            im = Image.open(out).convert("RGB").crop((0, 0, W * SCALE, 1000 * SCALE))
            box = ImageChops.difference(im, Image.new("RGB", im.size, "#fff")).getbbox()
            im = im.crop((0, 0, W * SCALE, min(box[3] + 14 * SCALE, im.height)))
            buf = BytesIO()
            im.save(buf, "PNG")
            return buf.getvalue()
    except Exception as e:  # noqa: BLE001
        log.warning("카드 생성 실패: %s", e)
        return None
