"""Головний скрипт: забрати графік -> порівняти -> намалювати -> опублікувати новий пост у Telegram.

Запуск:  python -m bot.main            (бойовий режим, потрібні BOT_TOKEN і CHANNEL_ID)
         python -m bot.main --dry-run  (без Telegram, картинки в папку out/)
         python -m bot.main --fixture page.html   (брати дані з файлу, а не з сайту)

У state.json зберігаються інтервали «світло є» (так, як їх віддає ДТЕК); на картинці й у тексті
показуємо протилежне — періоди без світла.
"""
import argparse
import html as H
import json
import os
import re
import sys
from pathlib import Path

from . import telegram as tg
from .schedule import (GROUPS, ParseError, day_label_acc, delta_text, diff_groups, has_any_outage,
                       invert, parse_fact)

STATE_PATH = Path(os.environ.get("STATE_PATH", "state.json"))
KEEP_DAYS = 4
CAPTION_LIMIT = 1024
FAIL_ALERT_AFTER = 3


def load_state() -> dict:
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    return {"days": {}, "failures": 0}


def save_state(state: dict):
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


# ---------- текст під фото ----------

def _iv(iv: str) -> str:
    return iv.replace("-", " – ")


def _group_block(g: str, ivs: list, delta: str = None) -> str:
    title = f"Черга {g} ({delta})" if delta else f"Черга {g}"
    lines = [f"<b>{title}:</b>"]
    lines += [f"• {_iv(i)}" for i in ivs] if ivs else ["• відключень немає"]
    return "\n".join(lines)


def _groups_text(groups_off: dict, names: list, deltas: dict = None) -> str:
    """Черги однієї пари (1.1 і 1.2) йдуть підряд, між парами — порожній рядок."""
    deltas = deltas or {}
    pairs = {}
    for g in names:
        pairs.setdefault(g.split(".")[0], []).append(_group_block(g, groups_off[g], deltas.get(g)))
    return "\n\n".join("\n".join(blocks) for blocks in pairs.values())


def build_caption(date_iso: str, update: str, groups_off: dict, changes: dict) -> str:
    label = day_label_acc(date_iso)
    if changes:
        head = f"<b>💡 Оновлено графік відключень на {label}</b>\n\n<b>❌ Зміни у періодах вимкнень для наступних черг:</b>\n\n"
        deltas = {g: delta_text(c["prev"], c["new"]) for g, c in changes.items()}
        body = _groups_text(groups_off, [g for g in GROUPS if g in changes], deltas)
    else:
        head = f"<b>💡 Графік відключень на {label}</b>\n\n<b>❌ Періоди вимкнень:</b>\n\n"
        body = _groups_text(groups_off, GROUPS)
    return f"{head}{body}\n\n<b>🕒 Оновлено ДТЕК:</b> {H.escape(update)}"


def plain_len(text: str) -> int:
    return len(re.sub(r"<[^>]+>", "", H.unescape(text)))


def publish(token: str, chat: str, jpgs, caption: str) -> int:
    """Одне фото або альбом із підписом. Якщо підпис довший за ліміт Telegram —
    фото з заголовком + повний текст відповіддю."""
    if isinstance(jpgs, (bytes, bytearray)):
        jpgs = [jpgs]
    if plain_len(caption) <= CAPTION_LIMIT:
        return tg.send_album(token, chat, jpgs, caption)
    first_line = caption.split("\n", 1)[0]
    message_id = tg.send_album(token, chat, jpgs, first_line)
    tg.send_text(token, chat, caption, reply_to=message_id)
    return message_id


def check_access(token: str, chat: str) -> int:
    """Нічого не публікує: перевіряє, що бот бачить канал і має право писати."""
    ok = True
    try:
        me = tg.call(token, "getMe")
        print(f"Бот: @{me.get('username')} (id {me['id']})")
        info = tg.call(token, "getChat", {"chat_id": chat})
        print(f"Канал: «{info.get('title')}», @{info.get('username')}, тип: {info.get('type')}")
        m = tg.call(token, "getChatMember", {"chat_id": chat, "user_id": me["id"]})
        status = m.get("status")
        print(f"Статус бота в каналі: {status}")
        if status == "creator":
            print("Права: власник каналу — можна все")
        elif status == "administrator":
            can_post = bool(m.get("can_post_messages"))
            print(f"Право публікувати повідомлення: {'так' if can_post else 'НІ'}")
            print(f"Право редагувати повідомлення інших: {'так' if m.get('can_edit_messages') else 'ні (не потрібно)'}")
            ok = can_post
        else:
            print("Бот не є адміністратором каналу")
            ok = False
    except tg.TelegramError as e:
        print(f"ПОМИЛКА Telegram: {e}")
        ok = False
    print("ВЕРДИКТ:", "ДОСТУП Є, публікувати можна" if ok else "ПРОБЛЕМА — див. вище")
    return 0 if ok else 1


def load_data(fixture=None) -> dict:
    """Джерело даних за змінною SOURCE: dtek (за замовчуванням), telegram (канал) або auto (спершу ДТЕК, потім канал)."""
    if fixture:
        return parse_fact(Path(fixture).read_text(encoding="utf-8"))
    source = os.environ.get("SOURCE", "dtek").strip().lower()
    if source != "telegram":
        try:
            from .fetch import fetch_html
            return parse_fact(fetch_html())
        except Exception as e:  # noqa: BLE001
            if source != "auto":
                raise
            print(f"ДТЕК недоступний ({e}); беремо дані з Telegram-каналу")
    from .tgsource import fetch_data
    print("Джерело даних: Telegram-канал")
    return fetch_data()


def alert(token, admin_chat, text):
    print("ALERT:", text)
    if token and admin_chat:
        try:
            tg.send_text(token, admin_chat, text)
        except Exception as e:  # noqa: BLE001
            print("Не вдалося надіслати сповіщення адміну:", e)


def _slots_of(ivs):
    out = set()
    for iv in ivs:
        a, b = iv.split("-")
        out.update(range(_to_slot(a), _to_slot(b)))
    return out


def _to_slot(t: str) -> int:
    return (int(t[:2]) * 60 + int(t[3:])) // 30


def _slots_to_ivs(slots: set) -> list:
    out, start = [], None
    for i in range(49):
        if i in slots and start is None:
            start = i
        elif i not in slots and start is not None:
            f = lambda x: "24:00" if x == 48 else f"{x // 2:02d}:{'30' if x % 2 else '00'}"
            out.append(f"{f(start)}-{f(i)}")
            start = None
    return out


def run_test(token: str, chat: str, fixture=None) -> int:
    """Тест: публікує в ІНШИЙ чат (не в основний канал) два пости — звичайний і «оновлення» (змодельоване).
    Стан (state.json) не змінюється."""
    from .render import render_many
    from .overview import render_overviews
    data = load_data(fixture)
    days = [d for d in sorted(data["days"]) if has_any_outage(data["days"][d])]
    if not days:
        print("Немає відключень у графіку — нічого показувати.")
        return 0
    date_iso = days[-1]
    update = data["update"]
    cur_on = data["days"][date_iso]
    # «попередня версія»: у двох чергах перше відключення було на годину коротшим
    prev_on = {g: list(v) for g, v in cur_on.items()}
    for g in [g for g in GROUPS if invert(cur_on[g])][:2]:
        first = invert(cur_on[g])[0]
        a, b = first.split("-")
        extra = set(range(_to_slot(a), min(_to_slot(a) + 2, _to_slot(b))))
        prev_on[g] = _slots_to_ivs(_slots_of(cur_on[g]) | extra)
    changes = diff_groups(prev_on, cur_on)
    off = {g: invert(iv) for g, iv in cur_on.items()}
    jobs = [(date_iso, update, off, {}), (date_iso, update, off, changes)]
    cards = render_many(jobs)
    overs = render_overviews(jobs)
    for (d, u, o, ch), c, ov in zip(jobs, cards, overs):
        caption = "🧪 <i>ТЕСТ — не реальне оновлення</i>\n" + build_caption(d, u, o, ch)
        mid = publish(token, chat, [c, ov], caption)
        print(f"Тестовий пост {'(оновлення)' if ch else '(звичайний)'} надіслано, message {mid}")
    return 0


def run_test_real(token: str, chat: str) -> int:
    """Тест: публікує в ІНШИЙ чат останню РЕАЛЬНУ зміну графіка з каналу-джерела (стан не змінюється)."""
    from .render import render_many
    from .overview import render_overviews
    from .tgsource import fetch_last_change
    r = fetch_last_change()
    print(f"Остання зміна: пост {r['post']} (попередній {r['prev_post']}), день {r['date']}, оновлено {r['update']}")
    print(f"Змінені черги за картинками: {r['changed']}; названі в тексті поста: {r['listed']}; збігається: {r['match']}")
    changes = diff_groups(r["prev_on"], r["new_on"])
    off = {g: invert(iv) for g, iv in r["new_on"].items()}
    jobs = [(r["date"], r["update"], off, changes)]
    card, ov = render_many(jobs)[0], render_overviews(jobs)[0]
    note = "" if r["match"] else "\n⚠️ Змінені черги не збіглися з текстом поста-джерела!"
    caption = f"🧪 <i>ТЕСТ — реальна зміна з каналу, пост {r['post']}</i>{note}\n" + build_caption(r["date"], r["update"], off, changes)
    mid = publish(token, chat, [card, ov], caption)
    print(f"Тестовий пост із реальною зміною надіслано, message {mid}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--test-chat", help="надіслати 2 тестові пости в цей чат/канал (стан не змінюється)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--fixture")
    ap.add_argument("--check", action="store_true", help="лише перевірити доступ бота до каналу, нічого не публікувати")
    ap.add_argument("--force", action="store_true", help="опублікувати поточний графік, навіть якщо змін немає")
    args = ap.parse_args(argv)

    token = os.environ.get("BOT_TOKEN")
    chat = os.environ.get("CHANNEL_ID")
    test_chat = args.test_chat or os.environ.get("TEST_CHAT")
    if os.environ.get("TEST_ADMIN", "").lower() == "true":
        adm = os.environ.get("ADMIN_CHAT_ID")
        if not (token and adm):
            print("ADMIN_CHAT_ID або BOT_TOKEN не задано", file=sys.stderr)
            return 1
        try:
            tg.send_text(token, adm, "✅ Сповіщення від бота графіка працюють. Сюди приходитимуть повідомлення про збої.")
        except tg.TelegramError as e:
            print(f"Telegram відхилив: {e}. Натисніть Start у боті з цього акаунта і перевірте ID.", file=sys.stderr)
            return 1
        print("Тестове сповіщення надіслано адміну")
        return 0
    if test_chat:
        if not token:
            print("Не задано BOT_TOKEN", file=sys.stderr)
            return 1
        test_chat = test_chat.strip()
        m = re.match(r"(?:https?://)?t\.me/([A-Za-z0-9_]+)/?$", test_chat)
        if m:
            test_chat = "@" + m.group(1)
        elif re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,}", test_chat):
            test_chat = "@" + test_chat
        print(f"Тестовий чат: {test_chat}")
        try:
            if os.environ.get("TEST_REAL", "").lower() == "true":
                return run_test_real(token, test_chat)
            return run_test(token, test_chat, args.fixture)
        except tg.TelegramError as e:
            print(f"Telegram відхилив запит: {e}. Перевірте, що бот доданий адміном у {test_chat} "
                  f"і має право публікувати повідомлення.", file=sys.stderr)
            return 1
    admin = os.environ.get("ADMIN_CHAT_ID")
    dry = args.dry_run
    if args.check:
        if not (token and chat):
            print("Не задано BOT_TOKEN або CHANNEL_ID", file=sys.stderr)
            return 1
        return check_access(token, chat)

    from .render import render_many
    force = args.force or os.environ.get("FORCE", "").lower() == "true"
    if not dry and not (token and chat):
        print("Не задано BOT_TOKEN або CHANNEL_ID", file=sys.stderr)
        return 1

    state = load_state()

    # 1. Забираємо й розбираємо дані
    try:
        data = load_data(args.fixture)
    except Exception as e:  # noqa: BLE001
        state["failures"] = state.get("failures", 0) + 1
        print(f"Помилка отримання даних (поспіль: {state['failures']}): {e}")
        if state["failures"] == FAIL_ALERT_AFTER:
            alert(token, admin, f"⚠️ Бот графіка не може отримати дані ДТЕК вже {FAIL_ALERT_AFTER} запуски поспіль.\n"
                                f"Остання помилка: {e}")
        if not dry:
            save_state(state)
        return 0
    if state.get("failures", 0) >= FAIL_ALERT_AFTER:
        alert(token, admin, "✅ Бот графіка знову отримує дані ДТЕК.")
    state["failures"] = 0

    update = data["update"]
    days_state = state.setdefault("days", {})

    # 2. Вирішуємо, що публікувати
    plan = []   # (date_iso, groups_on, changes, message_id)
    for date_iso in sorted(data["days"]):
        groups_on = data["days"][date_iso]
        old = days_state.get(date_iso)
        if force:
            if has_any_outage(groups_on):
                plan.append((date_iso, groups_on, {}, None))
        elif old is None:
            if not has_any_outage(groups_on):
                continue                       # графік на цей день ще не опубліковано / відключень немає
            plan.append((date_iso, groups_on, {}, None))
        else:
            changes = diff_groups(old["groups"], groups_on)
            if changes:
                plan.append((date_iso, groups_on, changes, old.get("message_id")))
            else:
                old["update"] = update         # змінилась лише дата оновлення — нічого не публікуємо

    if not plan:
        print("Змін немає.")
        if not dry:
            save_state(state)
        return 0

    # 3. Малюємо (на картинці й у тексті — періоди БЕЗ світла)
    off = {d: {g: invert(iv) for g, iv in groups_on.items()} for d, groups_on, _, _ in plan}
    jobs = [(d, update, off[d], ch) for d, _, ch, _ in plan]
    images = [[j] for j in render_many(jobs)]                  # основна картинка (картки черг)
    try:                                                       # друга картинка — загальна ситуація
        from .overview import render_overviews
        for imgs, extra in zip(images, render_overviews(jobs)):
            imgs.append(extra)
    except Exception as e:  # noqa: BLE001  (якщо друга не намалювалась — публікуємо хоча б першу)
        print(f"Увага: другу картинку не створено ({e}); публікуємо лише першу.")

    # 4. Публікуємо: кожна зміна — окремий новий пост
    outdir = Path("out")
    if dry:
        outdir.mkdir(exist_ok=True)
    for (date_iso, groups_on, changes, _), jpgs in zip(plan, images):
        caption = build_caption(date_iso, update, off[date_iso], changes)
        kind = "update" if changes else "new"
        if dry:
            for n, jpg in enumerate(jpgs, 1):
                (outdir / f"{date_iso}_{kind}_{n}.jpg").write_bytes(jpg)
            print(f"[dry-run] {date_iso} {kind} (довжина підпису {plain_len(caption)})\n{caption}\n---")
            days_state[date_iso] = {"groups": groups_on, "message_id": 0, "update": update}
            continue
        message_id = publish(token, chat, jpgs, caption)
        print(f"Опубліковано {'оновлення' if changes else 'графік'} {date_iso} (message {message_id})")
        days_state[date_iso] = {"groups": groups_on, "message_id": message_id, "update": update}

    # 5. Прибираємо старі дні зі стану
    for old_date in sorted(days_state)[:-KEEP_DAYS]:
        days_state.pop(old_date, None)
    save_state(state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
