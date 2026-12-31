"""Розпізнавання картинки-таблиці «Графік відключень» (12 черг × 24 години) за кольорами клітинок.

Геометрія виміряна на зображенні шириною 2560 px і масштабується пропорційно.
Результат — періоди БЕЗ світла для кожної черги: {"1.1": ["03:00-10:30", ...], ...}.
"""
import io

from PIL import Image

GROUPS = [f"{a}.{b}" for a in range(1, 7) for b in (1, 2)]
REF_W = 2560
X0, X1 = 202.0, 2154.0          # початок і кінець сітки годин
Y_FIRST, Y_STEP = 290.0, 88.9   # центр першого рядка і крок
ROW_COUNT = 12


def _is_off(px) -> bool:
    r, g, b = px[:3]
    if r > 170 and g < 120 and b < 120:      # червона рамка «додано відключення»
        return True
    bright = (r + g + b) / 3
    spread = max(r, g, b) - min(r, g, b)
    if bright >= 232:
        return False                                 # білий / світла заливка — «світло є»
    if spread < 24:
        return True                                  # сірий
    # сірий із рожевим відтінком (заливка клітинки «додано»): без жовтого (низький b) і без зеленого (g > r)
    return b > 140 and (g - r) < 8 and (r - b) < 45


def _patch(img, x, y, k=3):
    vals = [img.getpixel((min(img.width - 1, max(0, int(x) + dx)), min(img.height - 1, max(0, int(y) + dy))))
            for dx in range(-k, k + 1) for dy in range(-k, k + 1)]
    # медіана по каналах: тонка рамка (червона/зелена) не псує колір клітинки
    return tuple(sorted(v[i] for v in vals)[len(vals) // 2] for i in range(3))


def parse_grid(data: bytes, x1: float = X1) -> dict:
    img = Image.open(io.BytesIO(data)).convert("RGB")
    s = img.width / REF_W
    cw = (x1 - X0) / 24
    slots = {}
    for ri, g in enumerate(GROUPS):
        yc = (Y_FIRST + Y_STEP * ri) * s
        row = []
        for h in range(24):
            for half in (0, 1):
                x = (X0 + cw * (h + (0.18 if half == 0 else 0.82))) * s
                votes = [_is_off(_patch(img, x, yc + dy * s, 2)) for dy in (-30, -26, 26, 30)]
                row.append(sum(votes) >= 3)
        slots[g] = row
    return {g: _to_intervals(r) for g, r in slots.items()}


def _fmt(i: int) -> str:
    return "24:00" if i == 48 else f"{i // 2:02d}:{'30' if i % 2 else '00'}"


def _to_intervals(row: list) -> list:
    out, start = [], None
    for i, v in enumerate(row + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append(f"{_fmt(start)}-{_fmt(i)}")
            start = None
    return out


def total_hours(groups_off: dict) -> float:
    def m(t):
        return int(t[:2]) * 60 + int(t[3:])
    return sum(m(b) - m(a) for ivs in groups_off.values() for a, b in (x.split("-") for x in ivs)) / 60


# Два макети картинки каналу: з колонкою «±» справа (пост-оновлення) і без неї (перша публікація дня) —
# у другому сітка ширша. Беремо той, для якого сума годин збігається з текстом поста.
X1_LAYOUTS = (2154.0, 2278.0)


def parse_grid_matching(data: bytes, want_total: float | None):
    """Повертає (періоди_без_світла, сума_годин). Якщо want_total не збігся в жодному макеті — перший результат."""
    first = None
    for x1 in X1_LAYOUTS:
        off = parse_grid(data, x1)
        got = total_hours(off)
        if first is None:
            first = (off, got)
        if want_total is not None and abs(got - want_total) < 0.01:
            return off, got
    return first
