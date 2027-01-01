# -*- coding: utf-8 -*-
"""Извлечение изображений из учебников PDF для вопросов-«картин» (вслепую, без просмотра).

Для каждой записи: извлекаем xref из PDF, конвертируем в RGB, ужимаем до 900 px
по ширине, сохраняем JPEG quality 82 в game/paintings/<qid>.jpg. Подпись и
страницу берём из проверенной вручную карты привязок (поиск по тексту PDF).

Запуск: python extract_paintings.py
"""
import json
import logging
import os
import sys

from PIL import Image
import pymupdf

HERE = os.path.dirname(os.path.abspath(__file__))
BOOKS = os.path.join(HERE, "books")
PAINT = os.path.join(HERE, "paintings")
QDIR = os.path.join(HERE, "data", "questions")

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
log = logging.getLogger("extract_paintings")

# (qid, pdf, page_index, xref, печатная страница, подпись)
# Привязки проверены по тексту подписи и геометрии страницы (скан scan_book.py),
# синхронизированы с состоянием data/questions/*.json после правок тестировщика
# (второй раунд): ir10-p33-01 — «Дом Павлова» (xref 3680, а не марка 3683),
# ir7-p25-01 — Минин (подпись справа от изображения), ir6-p42-01 — «Троица»
# без номера позиции коллажа, добавлен ir8-p39-01 (Кившенко, «Чёртов мост»).
MAPPING = [
    ("ir6-p07-01", "История России. 6 класс. Итог.pdf", 34, 1208, 35,
     "Крещение киевлян. Художник К. Лебедев. 1898 г."),
    ("ir6-p24-01", "История России. 6 класс. Итог.pdf", 129, 2284, 130,
     "Невская битва. Художник А. Кившенко. 1888 г."),
    ("ir6-p42-01", "История России. 6 класс. Итог.pdf", 220, 3230, 221,
     "Икона «Троица». Андрей Рублёв"),
    ("ir7-p10-01", "История России. 7 класс. Итог.pdf", 45, 1401, 46,
     "«Покорение Казани. Пленённого Едигера, царя Казанского, приводят "
     "к Ивану IV». Художник А. Кившенко. 1880 г."),
    ("ir7-p44-01", "История России. 7 класс. Итог.pdf", 70, 1693, 71,
     "«Покорение Сибири Ермаком». Художник В. Суриков. 1895 г."),
    ("ir7-p25-01", "История России. 7 класс. Итог.pdf", 129, 2406, 130,
     "«Минин на площади Нижнего Новгорода, призывающий к пожертвованиям». "
     "Художник К. Маковский. 1896 г. Нижегородский государственный "
     "художественный музей"),
    ("ir8-p07-01", "История России. 8 класс. Итог.pdf", 43, 1743, 44,
     "«Полтавский бой. Шведы преклоняют знамёна перед Петром I». "
     "1709 г. Художник А. Кившенко"),
    ("ir8-p15-01", "История России. 8 класс. Итог.pdf", 92, 2341, 93,
     "«Пётр Великий. Основание Санкт-Петербурга». Художник А. Венецианов"),
    ("ir8-p39-01", "История России. 8 класс. Итог.pdf", 236, 3648, 237,
     "«Переход Суворова через Чёртов мост». Художник А. Кившенко"),
    ("ir8-p51-01", "История России. 8 класс. Итог.pdf", 298, 4258, 299,
     "«Въезд императора Александра I в Париж». Гравюра первой четверти XIX в."),
    ("ir9-p06-01", "История России. 9 класс. Итог.pdf", 52, 1765, 53,
     "«Синопское сражение. 18 ноября 1853 г.». Художник А. Боголюбов"),
    ("ir9-p06-02", "История России. 9 класс. Итог.pdf", 49, 1733, 50,
     "«Оборона Севастополя». Фрагмент панорамы Ф. Рубо. Музей обороны Севастополя"),
    ("ir9-p14-01", "История России. 9 класс. Итог.pdf", 120, 2414, 121,
     "«Чтение Манифеста 1861 года Александром II на Сенатской площади "
     "в Санкт-Петербурге». Художник А. Кившенко"),
    ("ir10-p33-01", "История России_10 класс.pdf", 381, 3680, 381,
     "«Дом Павлова» после окончания Сталинградской битвы в 1943 г."),
    ("ir10-p37-01", "История России_10 класс.pdf", 433, 4122, 433,
     "«Победа». Художник П. Кривоногов. 1948 г."),
    ("ir11-p10-01", "История России_11 класс.pdf", 129, 1373, 129,
     "Кеннеди и Хрущёв во время Карибского кризиса. Карикатура "
     "из западной прессы. 1962 г."),
]

# Класс для строки источника: по имени файла книги
def grade_of(pdf_name):
    for g in ("6", "7", "8", "9"):
        if f". {g} класс" in pdf_name:
            return g
    for g in ("10", "11"):
        if f"_{g} класс" in pdf_name:
            return g
    raise ValueError("не определить класс из имени: " + pdf_name)


def save_jpeg(img, path):
    """Сохранение с контролем размера: цель до 120 КБ, максимум 150 КБ."""
    for width, quality in ((900, 82), (900, 70), (700, 70)):
        im = img
        if im.width > width:
            h = round(im.height * width / im.width)
            im = im.resize((width, h), Image.LANCZOS)
        buf = os.path.join(HERE, "paintings", ".tmp_paint.jpg")
        im.convert("RGB").save(buf, "JPEG", quality=quality)
        size = os.path.getsize(buf)
        os.replace(buf, path)
        if size <= 120 * 1024:
            return size, im.size, quality
    return size, im.size, quality


def main():
    os.makedirs(PAINT, exist_ok=True)
    # файлы книг открываем по одному
    docs = {}
    grade_map = {}
    for _, pdf, _, _, _, _ in MAPPING:
        if pdf not in docs:
            docs[pdf] = pymupdf.open(os.path.join(BOOKS, pdf))
            grade_map[pdf] = grade_of(pdf)

    results = {}
    for qid, pdf, pi, xref, printed, caption in MAPPING:
        doc = docs[pdf]
        page = doc[pi]
        # сверка печатного номера страницы с колонтитулом (ищем по всему тексту
        # страницы: в книгах 10–11 номер внизу, в 6–9 — вверху)
        printed_page = str(printed)
        if not any(t.strip() == printed_page for t in page.get_text().split("\n")):
            log.warning("%s: на странице idx=%d не найден печатный номер %s", qid, pi, printed)
        if not any(im[0] == xref for im in page.get_images(full=True)):
            log.error("%s: xref=%d нет на странице idx=%d — пропуск", qid, xref, pi)
            continue
        raw = doc.extract_image(xref)
        img = Image.open(__import__("io").BytesIO(raw["image"]))
        if img.width < 250 or img.height < 150:
            log.error("%s: изображение слишком мелкое %dx%d — пропуск", qid, img.width, img.height)
            continue
        out_path = os.path.join(PAINT, qid + ".jpg")
        size, dims, q = save_jpeg(img, out_path)
        if size == 0:
            os.remove(out_path)
            log.error("%s: пустой файл — удалён", qid)
            continue
        source = f"Учебник «История России. {grade_map[pdf]} класс», с. {printed_page}"
        results[qid] = {"file": qid + ".jpg", "source": source, "caption": caption}
        log.info("%s: %dx%d -> %d КБ (quality %d) | %s", qid, dims[0], dims[1],
                 size // 1024, q, source)

    # дописываем painting к вопросам (существующие поля не трогаем) и сверяем
    # подписи уже имеющихся painting с картой — расхождение означает, что карта
    # разошлась с базой (мина: следующий запуск обновит jpg по устаревшей записи)
    for fname in sorted(os.listdir(QDIR)):
        if not fname.endswith(".json"):
            continue
        path = os.path.join(QDIR, fname)
        qs = json.load(open(path, encoding="utf-8"))
        dirty = False
        for q in qs:
            if q["id"] in results and "painting" not in q:
                q["painting"] = results[q["id"]]
                dirty = True
                log.info("вопросу %s добавлено painting (%s)", q["id"], results[q["id"]]["file"])
            elif q["id"] in results and isinstance(q.get("painting"), dict):
                expected = results[q["id"]]
                if q["painting"].get("caption") != expected["caption"]:
                    log.warning("%s: caption в базе отличается от карты MAPPING — "
                                "синхронизируйте MAPPING (%r)", q["id"], q["painting"].get("caption"))
                if q["painting"].get("source") != expected["source"]:
                    log.warning("%s: source в базе отличается от карты MAPPING (%r)",
                                q["id"], q["painting"].get("source"))
        if dirty:
            json.dump(qs, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log.info("готово: %d изображений", len(results))


if __name__ == "__main__":
    main()
