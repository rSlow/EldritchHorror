#!/usr/bin/env python3
"""
Парсер базы карт «Древнего ужаса» (Eldritch Horror) с arkham.town.

Обходит все наборы (дополнения), собирает ID карт, парсит каждую карту
в структурированный JSON и сохраняет снапшот в backend/data/cards/.

Запуск:
    python backend/scripts/parse_cards.py

Результат:
    backend/data/cards/expansions.json       — список дополнений
    backend/data/cards/<set>/<group>.json    — карты по набору и типу
        (напр. core/assets.json, fl/contacts.json; см. card_layout.py)

Скрипт не зависит от Django — это чистый Python + requests + BeautifulSoup.
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup

from card_layout import group_for, set_code_for

BASE_URL = "https://arkham.town"
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "data" / "cards"

# Коды наборов (дополнений) на сайте. Порядок важен для стабильности вывода.
EXPANSION_CODES = [
    "core",       # Базовая игра
    "fl",         # Забытые тайны
    "mom",        # Хребты безумия
    "sr",         # Таинственные руины
    "utp",        # Под пирамидами
    "soc",        # Знамения Каркозы
    "dl",         # Мир грёз
    "cir",        # Разрушенные города
    "mon",        # Маски Ньярлатхотепа
    "yuggoth",    # Дети Юггота (фанатское)
    "journey",    # Путешествие в неизведанное (фанатское)
    "outerworlds",  # Больше иных миров (фанатское)
]

# Иконки характеристик в тексте карт -> человекочитаемое имя
ICON_MAP = {
    "lore": "Знания",
    "obs": "Внимание",
    "str": "Сила",
    "will": "Воля",
    "infl": "Общение",
    "rec": "Расплата",
    "half": "число сыщиков",
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    )
}

# Блоки div.tc, которые НЕ являются контактами (свой формат, свои
# парсеры в _parse_sides): тайны, прелюдии, приключения, личные истории
# (задание/награда/последствие), бедствия.
NON_CONTACT_TC = (
    "tc--mystery", "tc--prelude", "tc--adventure", "tc--dossier",
    "tc--disaster",
)


def fetch(url: str, session: requests.Session, retries: int = 3) -> str:
    """GET с ретраями и вежливой паузой."""
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            resp = session.get(url, headers=HEADERS, timeout=30)
            resp.raise_for_status()
            return resp.text
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Не удалось загрузить {url}: {last_exc}")


def collect_card_ids(session: requests.Session) -> dict[str, list[int]]:
    """Собирает ID карт по каждому набору."""
    result: dict[str, list[int]] = {}
    for code in EXPANSION_CODES:
        html = fetch(f"{BASE_URL}/eh/set/{code}", session)
        ids = sorted({int(m) for m in re.findall(r"/eh/card/(\d+)", html)})
        result[code] = ids
        print(f"  {code}: {len(ids)} карт")
        time.sleep(0.3)
    return result


def parse_expansions(session: requests.Session) -> list[dict[str, Any]]:
    """Парсит страницу дополнений: код, название, тип, описание."""
    html = fetch(f"{BASE_URL}/eh/expansions", session)
    soup = BeautifulSoup(html, "html.parser")

    expansions: list[dict[str, Any]] = []
    for article in soup.select("article"):
        link = article.select_one('a[href^="/eh/set/"]')
        if not link:
            continue
        code = link["href"].rsplit("/", 1)[-1]
        header = article.select_one("header")
        if not header:
            continue
        title_el = header.select_one("h2")
        kind_el = header.select_one(".xl-n")
        desc_el = header.select_one("p")
        expansions.append(
            {
                "code": code,
                "name": title_el.get_text(strip=True) if title_el else code,
                "kind": kind_el.get_text(strip=True) if kind_el else "",
                "description": desc_el.get_text(strip=True) if desc_el else "",
            }
        )
    return expansions


def _text_with_icons(el) -> str:
    """Извлекает текст, заменяя иконки характеристик на [Знания] и т.п."""
    if el is None:
        return ""
    for ic in el.select("span.ic"):
        classes = ic.get("class", [])
        key = next((c[3:] for c in classes if c.startswith("ic-")), None)
        label = ICON_MAP.get(key, key or "")
        ic.replace_with(f"[{label}]")
    text = el.get_text(" ", strip=True)
    text = re.sub(r"\s+([.,;:!?)])", r"\1", text)
    text = re.sub(r"\(\s+", "(", text)
    return re.sub(r"\s+", " ", text).strip()


def _parse_meta(soup: BeautifulSoup) -> dict[str, str]:
    """Парсит блок <dl> с метаданными (Вид, Набор, Номер, ...)."""
    meta: dict[str, str] = {}
    for div in soup.select("dl > div"):
        dt = div.find("dt")
        dd = div.find("dd")
        if dt and dd:
            key = dt.get_text(strip=True)
            val = dd.get_text(" ", strip=True)
            meta[key] = re.sub(r"\s+", " ", val).strip()
    return meta


def _parse_flavor_and_text(
    container, side: dict[str, Any], *, text_selector: str = ".pt p"
) -> None:
    """Флавор (`.fl p`) и абзацы правил (`text_selector`) в сторону карты."""
    flavor_el = container.select_one(".fl")
    if flavor_el:
        flavor = " ".join(
            _text_with_icons(p) for p in flavor_el.find_all("p")
        ).strip()
        if flavor:
            side["flavor"] = flavor
    paragraphs = [
        _text_with_icons(p) for p in container.select(text_selector)
    ]
    paragraphs = [txt for txt in paragraphs if txt]
    if paragraphs:
        side["text"] = paragraphs


def _parse_outcomes(container) -> list[dict[str, Any]]:
    """Исходы личной истории (`a.oc` — Награда/Последствие, ссылки)."""
    outcomes: list[dict[str, Any]] = []
    for a in container.select(".outcomes a.oc"):
        classes = a.get("class") or []
        kind = "good" if "good" in classes else ("bad" if "bad" in classes else "")
        small = a.find("small")
        label = small.get_text(strip=True) if small else ""
        if small:
            small.extract()
        name = a.get_text(" ", strip=True)
        href = a.get("href", "")
        card_id = None
        match = re.search(r"/card/(\d+)", href or "")
        if match:
            card_id = int(match.group(1))
        outcomes.append({
            "kind": kind, "label": label, "name": name, "card_id": card_id,
        })
    return outcomes


def _parse_tc(section) -> dict[str, Any]:
    """Парсит блок div.tc (контакты: городские и составные).

    Три структуры:
    - tc--region: div.loc (h4 = город/локация + p) -> zones;
    - составные (tc--ow/tc--special/tc--exp): части с метками
      Вступление/Успех/Провал в div.pt / div.ok / div.bad или
      div.tag / div.tag.first / div.tag.bad -> parts;
    - заголовок в div.t (title).

    Возвращает {"title": str|None, "zones": [...], "parts": [...]}.
    """
    out: dict[str, Any] = {}
    tc = section.select_one(".tc")
    if tc is None:
        return out
    # Не-контактные блоки (тайны/прелюдии/приключения/личные истории/
    # бедствия) разбираются отдельно в _parse_sides.
    if any(c in (tc.get("class") or []) for c in NON_CONTACT_TC):
        return out

    title = tc.select_one(".t")
    if title:
        out["title"] = title.get_text(strip=True)

    # Городские контакты: div.loc (h4 + p)
    zones = []
    for loc in tc.select(".loc"):
        h4 = loc.find("h4")
        p = loc.find("p")
        zones.append(
            {
                "name": h4.get_text(strip=True) if h4 else "",
                "text": _text_with_icons(p),
            }
        )
    if zones:
        out["zones"] = zones

    # Составные контакты: части с метками (Вступление/Успех/Провал).
    # Классы частей: pt/ok/bad (иной мир, особый) или tag/tag.first/tag.bad
    # (экспедиция, руины). Берём все прямые дочерние div с <p> и меткой.
    parts = []
    for part in tc.find_all("div", recursive=False):
        classes = part.get("class") or []
        if not any(c in ("pt", "ok", "bad", "tag") for c in classes):
            continue
        p = part.find("p")
        if p is None:
            continue
        lbl = part.select_one(".lbl")
        label = lbl.get_text(strip=True) if lbl else ""
        # Часть без метки — это «Вступление» (исходная ситуация).
        if not label:
            label = "Вступление"
        parts.append({"label": label, "text": _text_with_icons(p)})
    if parts:
        out["parts"] = parts

    return out


def _parse_sides(soup: BeautifulSoup) -> list[dict[str, Any]]:
    """Парсит стороны карты (лицо/оборот) с текстом и зонами.

    Секция `.plainback` («Общая рубашка колоды …, текста на обороте нет»)
    — не сторона карты: у односторонних карт (карты Мифа, контакты,
    обычные активы) оборота нет. Такие секции пропускаем, иначе
    `is_two_sided_card` (`len(sides) > 1`) считал бы их двусторонними.
    """
    sides: list[dict[str, Any]] = []
    for section in soup.select("section.tside"):
        if section.select_one(".plainback"):
            continue
        side_index = section.get("data-side", "0")
        side: dict[str, Any] = {"side": int(side_index)}

        ttl = section.select_one(".ttl")
        if ttl:
            coin = ttl.select_one(".coin")
            title = ttl.select_one(".t")
            if coin:
                side["cost"] = coin.get_text(strip=True)
            if title:
                side["title"] = title.get_text(strip=True)

        tr = section.select_one(".tr")
        if tr:
            side["subtitle"] = tr.get_text(strip=True)

        zones = []
        for zone in section.select(".zone"):
            h4 = zone.find("h4")
            p = zone.find("p")
            zones.append(
                {
                    "name": h4.get_text(strip=True) if h4 else "",
                    "text": _text_with_icons(p),
                }
            )
        if zones:
            side["zones"] = zones

        # Контакты: городские (div.loc) и составные (Вступление/Успех/Провал)
        tc_data = _parse_tc(section)
        if tc_data.get("title") and "title" not in side:
            side["title"] = tc_data["title"]
        if tc_data.get("zones") and "zones" not in side:
            side["zones"] = tc_data["zones"]
        if tc_data.get("parts"):
            side["parts"] = tc_data["parts"]

        plaque = section.select_one(".plaque")
        if plaque:
            side["plaque"] = plaque.get_text(strip=True)

        body = section.select_one(".body")
        if body:
            kind = body.select_one(".kind")
            side["kind"] = kind.get_text(strip=True) if kind else ""
            # Все абзацы текста карты: раньше брался только первый `<p>`,
            # из-за чего терялись эффекты карт из нескольких абзацев
            # (3099/3103/3100 и др.).
            paragraphs = body.find_all("p")
            side["body_text"] = " ".join(
                _text_with_icons(p) for p in paragraphs if p is not None
            ).strip()

        # Слух: «Слух · жетонов Древних: N» (`.tier .rum`) — стартовые
        # жетоны Древних на карте слуха (`elder_tokens`; кладёт
        # `ongoing.register_ongoing`).
        rum = section.select_one(".tier .rum")
        if rum:
            found = re.search(
                r"жетонов\s+Древних:\s*(\d+)",
                rum.get_text(" ", strip=True),
            )
            if found:
                side["elder_tokens"] = int(found.group(1))

        # Тайны: div.tc.tc--mystery (название, метка «Тайна · Древний»,
        # флавор .fl и абзацы правил .pt p). Пример: /eh/card/3401
        mystery = section.select_one(".tc--mystery")
        if mystery:
            m_title = mystery.select_one(".t")
            if m_title and "title" not in side:
                side["title"] = m_title.get_text(strip=True)
            anc_tag = mystery.select_one(".anc-tag")
            if anc_tag and "subtitle" not in side:
                side["subtitle"] = anc_tag.get_text(strip=True)
            _parse_flavor_and_text(mystery, side)

        # Прелюдии: div.tc.tc--prelude (.kindtag, .t, .fl, .pt p)
        prelude = section.select_one(".tc--prelude")
        if prelude:
            kindtag = prelude.select_one(".kindtag")
            if kindtag and "subtitle" not in side:
                side["subtitle"] = kindtag.get_text(strip=True)
            p_title = prelude.select_one(".t")
            if p_title and "title" not in side:
                side["title"] = p_title.get_text(strip=True)
            _parse_flavor_and_text(prelude, side)

        # Приключения: div.tc.tc--adventure (.advh .t/.deck, .stamp,
        # .fl, абзацы в .cols p)
        adventure = section.select_one(".tc--adventure")
        if adventure:
            a_title = adventure.select_one(".advh .t")
            if a_title and "title" not in side:
                side["title"] = a_title.get_text(strip=True)
            deck_el = adventure.select_one(".advh .deck")
            if deck_el:
                side["deck"] = deck_el.get_text(strip=True)
            stamp = adventure.select_one(".stamp")
            if stamp:
                side["stage"] = stamp.get_text(strip=True)
            _parse_flavor_and_text(adventure, side, text_selector=".cols p")

        # Личные истории: div.tc.tc--dossier (задание/награда/последствие)
        dossier = section.select_one(".tc--dossier")
        if dossier:
            kindtag = dossier.select_one(".kindtag")
            if kindtag and "subtitle" not in side:
                side["subtitle"] = kindtag.get_text(strip=True)
            who_name = dossier.select_one(".who .t")
            if who_name:
                side["investigator"] = who_name.get_text(strip=True)
            who_role = dossier.select_one(".who .role")
            if who_role:
                side["role"] = who_role.get_text(strip=True)
            task_el = dossier.select_one(".task")
            if task_el:
                side["task"] = task_el.get_text(" ", strip=True)
                task_name = re.sub(
                    r"^Задание:\s*", "", side["task"]).strip()
                if task_name and "title" not in side:
                    side["title"] = task_name
            if not task_el and "title" not in side:
                d_title = dossier.select_one(".t")
                if d_title:
                    side["title"] = d_title.get_text(strip=True)
            _parse_flavor_and_text(dossier, side)
            outcomes = _parse_outcomes(dossier)
            if outcomes:
                side["outcomes"] = outcomes

        # Бедствия: div.tc.tc--disaster (.flash, .t, .fl, .pt p)
        disaster = section.select_one(".tc--disaster")
        if disaster:
            flash = disaster.select_one(".flash")
            if flash and "subtitle" not in side:
                side["subtitle"] = flash.get_text(strip=True)
            d_title = disaster.select_one(".t")
            if d_title and "title" not in side:
                side["title"] = d_title.get_text(strip=True)
            _parse_flavor_and_text(disaster, side)

        recl = section.select_one(".recl")
        if recl:
            side["recl"] = _text_with_icons(recl)

        paragraphs = []
        for pad in section.select(".pad"):
            for p in pad.find_all("p", recursive=False):
                txt = _text_with_icons(p)
                if txt:
                    paragraphs.append(txt)
        if paragraphs:
            side["text"] = paragraphs

        sides.append(side)
    return sides


def _find_label_block(soup: BeautifulSoup, label: str):
    """Находит блок, идущий сразу после метки <span class="lbl">Текст</span>.

    На странице сыщика блоки устроены однотипно: метка-заголовок
    (span.lbl), а за ней — содержимое (ul/p/div). Возвращает этот
    следующий элемент или None.
    """
    for el in soup.find_all(string=lambda t: t and label in t):
        parent = el.find_parent()
        if parent and "lbl" in (parent.get("class") or []):
            return parent.find_next_sibling()
    return None


def _parse_investigator(soup: BeautifulSoup) -> dict[str, Any]:
    """Парсит специфику листа сыщика.

    Извлекает:
    - health, sanity — здоровье и рассудок;
    - skills — 5 навыков (Знания, Общение, Внимание, Сила, Воля);
    - abilities — список текстов способностей (обычно 2: активное действие
      и пассивка, но структура гибкая — просто список текстов);
    - quote — цитата сыщика;
    - start_location — стартовая локация (пункт отправления);
    - starting_items — ручная кладь (список строк: активы, заклинания,
      улики, билеты, состояния, собранность, «улучшите навык» и т.п.);
    - biography — биография;
    - cases — тексты при смерти/расстройстве.
    """
    data: dict[str, Any] = {}

    vit = soup.select_one(".pp-vit")
    if vit:
        hp = vit.select_one(".seal.hp")
        san = vit.select_one(".seal.san")
        if hp:
            data["health"] = int(hp.get_text(strip=True))
        if san:
            data["sanity"] = int(san.get_text(strip=True))

    skills = {}
    for stamp in soup.select(".stamp"):
        small = stamp.find("small")
        b = stamp.find("b")
        if small and b:
            skills[small.get_text(strip=True)] = int(b.get_text(strip=True))
    if skills:
        data["skills"] = skills

    # Способности: список <li> после метки «Особые приметы и свойства».
    # Не закладываемся на «действие + пассивка»: просто сохраняем все
    # тексты по порядку (у кого-то может быть 2 действия или 2 пассивки).
    abilities_block = _find_label_block(soup, "Особые приметы")
    if abilities_block is not None:
        abilities = [
            _text_with_icons(li) for li in abilities_block.select("li")
        ]
        abilities = [a for a in abilities if a]
        if abilities:
            data["abilities"] = abilities

    # Цитата сыщика
    quote = soup.select_one("p.pp-q")
    if quote:
        data["quote"] = quote.get_text(strip=True)

    # Пункт отправления (стартовая локация)
    loc_block = _find_label_block(soup, "Пункт отправления")
    if loc_block is not None:
        loc = loc_block.get_text(" ", strip=True)
        if loc:
            data["start_location"] = loc

    # Ручная кладь (стартовые предметы) — свободный список строк
    items_block = _find_label_block(soup, "Ручная кладь")
    if items_block is not None:
        items = [
            _text_with_icons(li) for li in items_block.select("li")
        ]
        items = [i for i in items if i]
        if items:
            data["starting_items"] = items

    # Биография
    bio_block = _find_label_block(soup, "Биография")
    if bio_block is not None:
        bio = _text_with_icons(bio_block)
        if bio:
            data["biography"] = bio

    cases = {}
    for case in soup.select(".pp-case"):
        h5 = case.find("h5")
        p = case.find("p")
        if h5 and p:
            cases[h5.get_text(strip=True)] = _text_with_icons(p)
    if cases:
        data["cases"] = cases

    return data


def _parse_ancient(soup: BeautifulSoup) -> dict[str, Any]:
    """Парсит специфику листа Древнего: культисты, подготовка, колода мифов,
    способности, пробуждение."""
    data: dict[str, Any] = {}

    doom = soup.select_one(".ag-l .dn i")
    if doom:
        try:
            data["doom"] = int(doom.get_text(strip=True))
        except ValueError:
            pass

    panels: dict[str, Any] = {}
    for panel in soup.select(".ag-l .panel"):
        h5 = panel.find("h5")
        if not h5:
            continue
        title = h5.get_text(strip=True)

        if title == "Культисты":
            cultist: dict[str, Any] = {}
            tough = panel.select_one(".cultist .tough")
            if tough:
                cultist["toughness"] = tough.get_text(strip=True)
            rows = []
            for srow in panel.select(".cultist .srow"):
                cells = srow.find_all("div", recursive=False)
                if len(cells) >= 2:
                    rows.append(
                        {
                            "check": _text_with_icons(cells[0]),
                            "value": cells[1].get_text(strip=True),
                        }
                    )
            if rows:
                cultist["checks"] = rows
            p = panel.select_one(".cultist p")
            if p:
                cultist["text"] = _text_with_icons(p)
            panels["cultists"] = cultist

        elif title == "Подготовка":
            p = panel.find("p")
            if p:
                panels["setup"] = _text_with_icons(p)

        elif title == "Колода Мифов":
            deck = []
            for tr in panel.select("table.deckt tr"):
                tds = tr.find_all("td")
                if len(tds) >= 4:
                    deck.append(
                        {
                            "stage": tds[0].get_text(strip=True),
                            "green": tds[1].get_text(strip=True),
                            "yellow": tds[2].get_text(strip=True),
                            "blue": tds[3].get_text(strip=True),
                        }
                    )
            if deck:
                panels["mythos_deck"] = deck

    if panels:
        data["panels"] = panels

    ag_r = soup.select_one(".ag-r")
    if ag_r:
        ep = ag_r.select_one(".ep")
        if ep:
            data["epithet"] = ep.get_text(strip=True)
        abilities = [_text_with_icons(li) for li in ag_r.select("ul li")]
        if abilities:
            data["abilities"] = abilities
        lore = ag_r.select_one(".lore p")
        if lore:
            data["lore"] = _text_with_icons(lore)

    back = soup.select_one('.tside[data-side="1"] .last')
    if back:
        t = back.select_one(".t")
        fl = back.select_one(".fl p")
        defeat = back.find("p", string=re.compile("проиграли"))
        data["awakening"] = {
            "title": t.get_text(strip=True) if t else "",
            "text": _text_with_icons(fl),
            "defeat": _text_with_icons(defeat) if defeat else "",
        }

    return data


def parse_card(card_id: int, session: requests.Session) -> dict[str, Any] | None:
    """Парсит одну карту по ID."""
    url = f"{BASE_URL}/eh/card/{card_id}"
    try:
        html = fetch(url, session)
    except RuntimeError as exc:
        print(f"  ! карта {card_id}: {exc}", file=sys.stderr)
        return None

    soup = BeautifulSoup(html, "html.parser")

    h1 = soup.find("h1")
    name = h1.get_text(strip=True) if h1 else ""

    chip = soup.select_one(".sub .chip")
    card_type = ""
    if chip:
        swatch = chip.select_one(".swatch")
        if swatch:
            swatch.extract()
        card_type = chip.get_text(strip=True)

    meta = _parse_meta(soup)
    sides = _parse_sides(soup)

    card: dict[str, Any] = {
        "id": card_id,
        "name": name,
        "type": card_type,
        "meta": meta,
        "sides": sides,
        "url": url,
    }

    flipper = soup.select_one("#flipper")
    if flipper:
        imgs = flipper.find_all("img")
        images = []
        for img in imgs:
            src = img.get("src", "")
            if src:
                images.append(BASE_URL + src if src.startswith("/") else src)
        if images:
            card["images"] = images

    if card_type == "Лист сыщика":
        inv = _parse_investigator(soup)
        if inv:
            card["investigator"] = inv

    if card_type == "Лист Древнего":
        anc = _parse_ancient(soup)
        if anc:
            card["ancient"] = anc

    return card


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    session = requests.Session()

    print("Парсинг дополнений...")
    expansions = parse_expansions(session)
    print(f"  найдено дополнений: {len(expansions)}")

    print("Сбор ID карт по наборам...")
    ids_by_expansion = collect_card_ids(session)

    all_ids = sorted({cid for ids in ids_by_expansion.values() for cid in ids})
    print(f"Всего уникальных карт: {len(all_ids)}")

    cards: list[dict[str, Any]] = []
    for i, card_id in enumerate(all_ids, 1):
        card = parse_card(card_id, session)
        if card:
            cards.append(card)
        if i % 50 == 0:
            print(f"  обработано {i}/{len(all_ids)}")
        time.sleep(0.15)

    exp_path = OUTPUT_DIR / "expansions.json"
    exp_path.write_text(
        json.dumps(expansions, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Раскладываем карты по cards/<set>/<group>.json
    from collections import defaultdict

    buckets: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for card in cards:
        buckets[(set_code_for(card), group_for(card))].append(card)

    for (set_code, group), items in sorted(buckets.items()):
        set_dir = OUTPUT_DIR / set_code
        set_dir.mkdir(parents=True, exist_ok=True)
        items.sort(key=lambda c: c.get("id", 0))
        (set_dir / f"{group}.json").write_text(
            json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    print("\nГотово:")
    print(f"  {exp_path} ({len(expansions)} дополнений)")
    print(f"  {len(buckets)} файлов карт в {OUTPUT_DIR} ({len(cards)} карт)")


if __name__ == "__main__":
    main()
