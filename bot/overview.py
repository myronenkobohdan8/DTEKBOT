"""Друга картинка поста: «Загальна ситуація зі світлом» — таймлайн усіх черг + графік «скільки черг зі світлом».

Приймає ті самі дані, що й render.py: groups_off — періоди БЕЗ світла, changes — результат diff_groups.
"""
import html as H

from .render import (ASSETS, BLUE, CHANNEL_TEXT, CSS, INK, RED, SOURCE_TEXT, YELLOW, _b64)
from .schedule import GROUPS, day_label, delta_text

LIGHT = "#FFEB1F"             # світло є
DARK = "#2F6FD8"              # світла немає
GREEN = "#1B9E4B"


def _m(t: str) -> int:
    return int(t[:2]) * 60 + int(t[3:])


def _slots(intervals: list) -> set:
    out = set()
    for iv in intervals:
        a, b = iv.split("-")
        out.update(range(_m(a) // 30, _m(b) // 30))
    return out


def _runs(slots: set) -> list:
    """Множина півгодинних слотів -> суцільні відрізки (start_slot, end_slot)."""
    res, start, prev = [], None, None
    for s in sorted(slots):
        if start is None:
            start = prev = s
        elif s == prev + 1:
            prev = s
        else:
            res.append((start, prev + 1))
            start = prev = s
    if start is not None:
        res.append((start, prev + 1))
    return res


def _hours(intervals: list) -> str:
    m = sum(_m(i.split("-")[1]) - _m(i.split("-")[0]) for i in intervals)
    v = m / 60
    return (f"{int(v)}" if m % 60 == 0 else f"{v:.1f}".replace(".", ",")) + " год"



GREY = "#D9DCE1"
EXTRA_CSS = f"""
.title h1{{font-size:46px}}
.panel{{z-index:3;position:absolute;left:24px;right:24px;top:186px;bottom:70px;background:rgba(255,255,255,.93);
  border-radius:22px;padding:8px 12px 8px;box-shadow:0 5px 16px rgba(20,50,100,.14);display:flex;flex-direction:column}}
.hd{{display:grid;grid-template-columns:58px 816px 1fr;align-items:end;height:42px;font-size:11px;font-weight:700;color:#7b8794}}
.hd .q,.hd .r{{font-size:11px;letter-spacing:0;color:#5b6575}} .hd .r{{text-align:right;padding-right:4px}}
.hd .hrs{{position:relative;height:42px}}
.hd .hrs span{{position:absolute;bottom:2px;transform:translateX(-50%);font-size:18px;font-weight:800;color:{INK};white-space:nowrap}}
.hd .hrs i{{position:absolute;bottom:0;width:1px;height:6px;background:#aab3c0}}

.rows{{flex:1;display:flex;flex-direction:column}}
.rw{{flex:1;display:grid;grid-template-columns:58px 816px 1fr;align-items:stretch;border-top:1px solid #e3e6ea}}
.rw.sep{{border-top:2px solid #c5cbd4}}
.rw.chg .ql,.rw.chg .rt{{background:#FFF6C2}}
.rw.chg .rt{{font-size:16px;gap:4px}} .rw.chg .dl{{font-size:11px;padding:2px 5px}}
.ql{{display:flex;align-items:center;justify-content:center;font-size:22px;font-weight:800;color:#fff}}
.ql b{{background:{BLUE};padding:1px 9px;border-radius:9px;font-weight:800}}
.cells{{position:relative;display:grid;grid-template-columns:repeat(24,34px)}}
.c{{position:relative;border-left:1px solid #eceef1;display:flex;align-items:center;justify-content:center;background:#fff}}
.c.off{{background:{GREY}}} .c.h1{{background:linear-gradient(90deg,{GREY} 50%,#fff 50%)}} .c.h2{{background:linear-gradient(90deg,#fff 50%,{GREY} 50%)}}
.c svg{{width:23px;height:23px}}
.c.add::after{{content:"";position:absolute;inset:1px;border:3px solid {RED};z-index:2}}
.c.del::after{{content:"";position:absolute;inset:1px;border:3px dashed {GREEN};background:rgba(27,158,75,.16);z-index:2}}
.lk{{position:absolute;top:50%;transform:translateY(-50%);width:204px;text-align:center;z-index:3;background:rgba(255,255,255,.92);color:{BLUE};font-size:17px;font-weight:800;padding:5px 0;border-radius:12px}}
.rt{{display:flex;align-items:center;justify-content:flex-end;gap:5px;padding-right:2px;font-size:17px;font-weight:800;white-space:nowrap}}
.dl{{font-size:12px;font-weight:800;padding:2px 6px;border-radius:9px}}
.dl.up{{background:#fde1e1;color:{RED}}} .dl.down{{background:#dcf3e4;color:#14753a}} .dl.same{{background:#e6e9ee;color:#4a5568}}
.lg{{z-index:3;position:absolute;left:24px;right:24px;bottom:18px;display:flex;gap:9px;justify-content:center}}
.lg span{{display:inline-flex;align-items:center;gap:7px;background:rgba(255,255,255,.93);border-radius:14px;padding:5px 12px;font-size:15px;font-weight:700;color:{INK}}}
.lg i{{display:inline-block;width:20px;height:20px;border-radius:4px;border:1px solid #cfd4db;background:#fff}}
"""

BOLT_F = ('<svg viewBox="0 0 24 24"><path d="M13.5 1 4 13.5h6.2L9 23l10-13.2h-6.4z" fill="{c}"/>'
          '<path d="M3 3 21 22" stroke="{g}" stroke-width="3.6" stroke-linecap="round"/>'
          '<path d="M3 3 21 22" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/></svg>')


def _bolt(color, bg=GREY):
    return BOLT_F.format(c=color, g=bg)


def build_overview_html(date_iso: str, update: str, groups_off: dict, changes: dict = None) -> str:
    changes = changes or {}
    date_txt, weekday = day_label(date_iso)

    hrs = "".join(
        f'<span style="left:{h * 34}px">{h:02d}</span>' for h in range(25))
    hd = (f'<div class="hd"><div class="q">ЧЕРГА</div><div class="hrs">{hrs}</div>'
          f'<div class="r">БЕЗ СВІТЛА</div></div>')

    # де розмістити посилання: найдовший суцільний сірий відрізок без доданих/скасованих клітинок
    link_row, link_s0, link_n = -1, 0, 0
    for i, g in enumerate(GROUPS):
        ch = changes.get(g)
        offs = _slots(groups_off[g])
        if ch:
            offs = offs & _slots(ch["prev"])
        for s0, s1 in _runs(offs):
            if s1 - s0 > link_n:
                link_row, link_s0, link_n = i, s0, s1 - s0
    if link_n < 12:
        link_row = -1

    rows = []
    for i, g in enumerate(GROUPS):
        ch = changes.get(g)
        cur = _slots(groups_off[g])
        prev = _slots(ch["prev"]) if ch else cur
        added, cancelled = cur - prev, prev - cur
        cells = []
        for h in range(24):
            a, b = (2 * h in cur), (2 * h + 1 in cur)
            cls = "off" if a and b else ("h1" if a else ("h2" if b else ""))
            if {2 * h, 2 * h + 1} & added:
                cls += " add"
            elif {2 * h, 2 * h + 1} & cancelled:
                cls += " del"
            icon = ""
            if a and b:
                icon = _bolt(INK)
            elif a or b:
                icon = _bolt("#E7A400")
            cells.append(f'<div class="c {cls}">{icon}</div>')
        if i == link_row:
            lo, hi = -(-link_s0 // 2), (link_s0 + link_n) // 2 - 6
            lk_left = max(lo, min(hi, round(((link_s0 + link_n / 2) * 17 - 102) / 34))) * 34
            cells.append(f'<div class="lk" style="left:{lk_left}px">{H.escape(CHANNEL_TEXT)}</div>')
        dl = ""
        if ch:
            d = delta_text(ch["prev"], ch["new"])
            mins = sum(_m(i.split("-")[1]) - _m(i.split("-")[0]) for i in ch["new"]) - \
                sum(_m(i.split("-")[1]) - _m(i.split("-")[0]) for i in ch["prev"])
            if mins:   # компактно: «-2,5 год», «+1 год»
                v = abs(mins) / 60
                d = ("+" if mins > 0 else "-") + (f"{int(v)}" if mins % 60 == 0 else f"{v:.1f}".replace(".", ",")) + " год"
            c2 = "same" if d.startswith("±") else ("up" if d.startswith("+") else "down")
            dl = f'<span class="dl {c2}">{H.escape(d)}</span>'
        dot = f'<span style="color:{RED}">●</span>' if ch else ""
        rows.append(f'<div class="rw{" sep" if i % 2 == 0 and i else ""}{" chg" if ch else ""}">'
                    f'<div class="ql"><b>{g}</b></div><div class="cells">{"".join(cells)}</div>'
                    f'<div class="rt">{dl}<span>{H.escape(_hours(groups_off[g]))}</span></div></div>')

    badge = '<span class="badge">ОНОВЛЕННЯ</span>' if changes else ""
    lg = (f'<span><i></i>Світло є</span><span><i style="background:{GREY}"></i>Світла немає</span>'
          f'<span><i style="background:linear-gradient(90deg,{GREY} 50%,#fff 50%)"></i>Частину години</span>')
    if changes:
        lg += (f'<span><i style="border:3px solid {RED}"></i>Додано</span>'
               f'<span><i style="border:3px dashed {GREEN};background:rgba(27,158,75,.16)"></i>Скасовано</span>')
    css = (CSS + EXTRA_CSS).replace("__BG__", _b64(ASSETS / "background_hd.jpg", "image/jpeg"))
    return f"""<!doctype html><html lang="uk"><head><meta charset="utf-8">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Montserrat:wght@500;600;700;800&display=swap&subset=cyrillic" rel="stylesheet">
<style>{css}</style></head><body>
<div class="glow"></div>
<div class="header">
  <div class="title"><h1>Загальна ситуація зі світлом</h1>
    <div class="day"><span>{H.escape(date_txt)} · {H.escape(weekday)}</span>{badge}</div>
    <div class="upd">Оновлено ДТЕК: {H.escape(update)}</div></div>
  <img class="logo" src="{_b64(ASSETS / 'logo.png', 'image/png')}">
</div>
<div class="panel">{hd}<div class="rows">{''.join(rows)}</div></div>
<div class="lg">{lg}</div>

</body></html>"""


def render_overviews(jobs: list) -> list:
    """jobs: [(date_iso, update, groups_off, changes)] -> [jpeg bytes]."""
    from .render import render_pages
    return render_pages([build_overview_html(d, u, g, c) for d, u, g, c in jobs])
