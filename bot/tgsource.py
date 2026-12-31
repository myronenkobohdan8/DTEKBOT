"""Запасне джерело даних: публічний Telegram-канал з графіками ДТЕК (t.me/s/<канал>).

Беремо найновіший пост на кожен день, дістаємо з картинки періоди без світла (bot/tgimage.py),
звіряємо суму годин із рядком «Загальний обсяг» у тексті поста — і лише тоді віддаємо дані
у тому ж форматі, що й parse_fact().
"""
import html as H
import re
import urllib.request
from datetime import datetime, timezone

from .schedule import GROUPS, ParseError, invert
from .tgimage import parse_grid, total_hours

try:
    from zoneinfo import ZoneInfo
    KYIV = ZoneInfo("Europe/Kyiv")
except Exception:  # noqa: BLE001
    from zoneinfo import ZoneInfo
    KYIV = ZoneInfo("Europe/Kiev")

CHANNEL = "dtek_krem_alerts"
UA = {"User-Agent": "Mozilla/5.0"}
MONTHS = {"січня": 1, "лютого": 2, "березня": 3, "квітня": 4, "травня": 5, "червня": 6, "липня": 7,
          "серпня": 8, "вересня": 9, "жовтня": 10, "листопада": 11, "грудня": 12}


def _get(url: str) -> bytes:
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read()


def parse_posts(page: str) -> list:
    posts = []
    for b in page.split("tgme_widget_message_wrap")[1:]:
        pid = re.search(r'data-post="[^"/]+/(\d+)"', b)
        txt = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', b, re.S)
        photo = re.search(r"tgme_widget_message_photo_wrap[^>]*background-image:url\('([^']+)'\)", b)
        when = re.search(r'<time[^>]*datetime="([^"]+)"', b)
        if not (pid and when):
            continue
        text = ""
        if txt:
            text = H.unescape(re.sub(r"<br\s*/?>", "\n", re.sub(r"</?(?!br)[^>]+>", "", txt.group(1))))
        posts.append({"id": int(pid.group(1)), "time": datetime.fromisoformat(when.group(1)),
                      "photo": photo.group(1) if photo else None, "text": text})
    return posts


def _day_of(post) -> str | None:
    m = re.search(r"графік\w*\s+(?:відключень\s+)?на\s+[^,\n]+,\s*(\d{1,2})\s+([а-яі]+)", post["text"], re.I)
    if not m or m.group(2).lower() not in MONTHS:
        return None
    month, day = MONTHS[m.group(2).lower()], int(m.group(1))
    posted = post["time"].astimezone(KYIV)
    year = posted.year + (1 if month < posted.month - 6 else 0)
    return f"{year}-{month:02d}-{day:02d}"


def _total_of(post) -> float | None:
    m = re.search(r"Загальний обсяг:\s*([\d.,]+)\s*год", post["text"])
    return float(m.group(1).replace(",", ".")) if m else None


def build_data(posts: list, get_photo, today_iso: str) -> dict:
    """Повертає {'update': 'ДД.ММ.РРРР ГГ:ХХ', 'days': {date_iso: {група: [інтервали «світло є»]}}}.
    Дні раніше за today_iso ігноруються."""
    latest = {}
    for p in posts:
        d = _day_of(p)
        if d and p["photo"] and d >= today_iso and (d not in latest or p["id"] > latest[d]["id"]):
            latest[d] = p
    if not latest:
        raise ParseError("У каналі немає постів із графіком на сьогодні чи пізніші дні")
    days, newest = {}, None
    for d, p in sorted(latest.items()):
        off = parse_grid(get_photo(p["photo"]))
        want = _total_of(p)
        got = total_hours(off)
        if want is None or abs(want - got) > 0.01:
            raise ParseError(f"Картинка за {d} (пост {p['id']}): сума з картинки {got} год ≠ у тексті {want} год — не публікуємо")
        days[d] = {g: invert(off[g]) for g in GROUPS}        # у стані зберігаємо «світло є»
        if newest is None or p["time"] > newest:
            newest = p["time"]
    return {"update": newest.astimezone(KYIV).strftime("%d.%m.%Y %H:%M"), "days": days}


def fetch_data() -> dict:
    page = _get(f"https://t.me/s/{CHANNEL}").decode("utf-8", "replace")
    posts = parse_posts(page)
    if not posts:
        raise ParseError("Не вдалося прочитати пости каналу")
    today = datetime.now(timezone.utc).astimezone(KYIV).date().isoformat()
    return build_data(posts, _get, today)


def _queues_in_text(text: str) -> dict:
    """{черга: год} з рядків «Черга 5.1 · 19.5 год (-0.5 год)»."""
    return {m.group(1): float(m.group(2)) for m in re.finditer(r"Черга\s+(\d\.\d)\s*·\s*([\d.]+)\s*год", text)}


def last_change(posts: list, get_photo) -> dict:
    """Остання реальна зміна: найновіший пост-«Оновлено» і попередній пост на той самий день.
    Повертає {'date','update','prev_on','new_on','post','text_ok','listed'}; зміни з картинок звіряються з текстом поста."""
    cand = [p for p in posts if p["photo"] and _day_of(p)]
    upd = [p for p in cand if p["text"].lstrip().lower().startswith("оновлено")]
    if not upd:
        raise ParseError("У каналі немає постів-оновлень")
    new_p = max(upd, key=lambda p: p["id"])
    day = _day_of(new_p)
    older = [p for p in cand if _day_of(p) == day and p["id"] < new_p["id"]]
    if not older:
        raise ParseError("Немає попереднього поста на цей день для порівняння")
    prev_p = max(older, key=lambda p: p["id"])
    on = {}
    for key, p in (("prev", prev_p), ("new", new_p)):
        off = parse_grid(get_photo(p["photo"]))
        want, got = _total_of(p), total_hours(off)
        if want is None or abs(want - got) > 0.01:
            raise ParseError(f"Пост {p['id']}: сума з картинки {got} год ≠ у тексті {want} год")
        on[key] = {g: invert(off[g]) for g in GROUPS}
    # звірка: які черги змінились за картинками і які названо в тексті нового поста
    changed = {g for g in GROUPS if on["prev"][g] != on["new"][g]}
    listed = set(_queues_in_text(new_p["text"]))
    return {"date": day, "update": new_p["time"].astimezone(KYIV).strftime("%d.%m.%Y %H:%M"),
            "prev_on": on["prev"], "new_on": on["new"], "post": new_p["id"], "prev_post": prev_p["id"],
            "changed": sorted(changed), "listed": sorted(listed), "match": changed == listed}


def fetch_last_change() -> dict:
    page = _get(f"https://t.me/s/{CHANNEL}").decode("utf-8", "replace")
    return last_change(parse_posts(page), _get)
