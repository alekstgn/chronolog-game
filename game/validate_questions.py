# -*- coding: utf-8 -*-
# Валидатор базы вопросов: схема, нормализация параграфов по слагу, спойлеры, координаты, дубли.
# Запуск: python validate_questions.py  — падает с ненулевым кодом при ошибке.
#   --check            — только проверка: файлы базы не перезаписываются
#   --self-test        — негативный сценарий «Персона»: битые записи обязаны ронять валидатор
#   --persons <папка>  — реестр персон из другой папки (по умолчанию data/persons)
# Запись «Персоны»: годы жизни — из параграфа учебника; место рождения или смерти, которого
# в параграфе нет, — из статьи энциклопедии history.ru (поле encyclopedia записи).
import copy
import json
import logging
import os
import re
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
QDIR = os.path.join(HERE, 'data', 'questions')
PDIR = os.path.join(HERE, 'data', 'paragraphs')
TEXTDIR = os.path.join(HERE, 'data', 'book_texts')   # тексты параграфов из PDF учебников
errors, warns = [], []

sys.path.insert(0, HERE)   # соседний модуль доступен и при запуске с py -I
from build_person_questions import (BOOK_PERIODS, ENCYCLOPEDIA_FIELDS, ENCYCLOPEDIA_URL_RE, ID_RE,
                                    OPTIONS, PERSON_FIELDS, PERSONS_DIR, QUOTE_KEYS, SEX_VALUES,
                                    STATUS_VERIFIED, PersonQuestionBuilder, PersonRegistry,
                                    positions)

textbooks = {b['id']: b for b in json.load(open(os.path.join(HERE, 'data', 'textbooks.json'), encoding='utf-8'))}
tocs = {bid: json.load(open(os.path.join(PDIR, f'{bid}.json'), encoding='utf-8')) for bid in textbooks}

# слова-«скелеты» названий, которые сами по себе не спойлер
GENERIC = {'сражение','битва','поход','восстание','оборона','бунт','война','войны','реформа','реформы',
           'кризис','общество','правление','развитие','основание','штурм','взятие','вторжение',
           'освобождение','строительство','конференция','открытие','кампания','гибель','крепость',
           'возвращение','образование','начало','завершение','город','города','князь','царь','император',
           'дорога','полёт','войск','магистраль','острог','космос','контрудар','симфония','челнок','встреча','съезд','первые','президента','полуостров',
           # служебные и количественные слова — не несут спойлерной информации
           'против','после','около','начале','конце','середине','года','годы','году','века','веков',
           'тысяч','миллиона','миллионов','первый','первая','второй','первых','народов','места','страны','между'}

def err(qid, msg): errors.append(f'{qid}: {msg}')
def warn(qid, msg): warns.append(f'{qid}: {msg}')

def normalize_paragraph(q):
    """Заполняет num/title/url вопроса из оглавления. Сначала по слагу; для вопросов
    ранних волн без слага — по URL параграфа (слаг дозаполняется). True — найден."""
    para = q.get('paragraph') or {}
    slug = para.get('slug')
    url = para.get('url')
    for p in tocs.get(q['book'], []):
        if slug and p['slug'] == slug:
            para['num'], para['title'], para['url'] = p['num'], p['title'], p['url']
            return True
        if not slug and url and p['url'] == url:
            para['num'], para['title'], para['url'] = p['num'], p['title'], p['url']
            para['slug'] = p['slug']   # дозаполненный слаг: вопрос дальше живёт по слагу
            return True
    return False

def check_no_spoilers(q):
    """Подсказки не должны содержать год ответа, слова из названия события и правильный ответ."""
    joined = ' '.join(q['hints']).lower()
    year = str(abs(q['year']))
    if year in joined:
        err(q['id'], f'спойлер: в подсказках есть год {year}')
    for w in re.findall(r'[а-яё]{5,}', q['title'].lower()):
        if w in GENERIC or w in ('россия',):
            continue
        if w in joined:
            err(q['id'], f'спойлер: в подсказках есть слово из названия «{w}»')
    ans = q['opts'][q['ok']].lower()
    for w in re.findall(r'[а-яё]{5,}', ans):
        if w in GENERIC:
            continue
        for h in q['hints']:
            if w in h.lower():
                err(q['id'], f'спойлер: правильный ответ «{ans}» угадывается из подсказки («{w}»)')

def check_paragraph(q):
    para = q.get('paragraph') or {}
    if not para.get('url'):
        err(q['id'], 'нет ссылки на параграф')
        return
    toc = tocs.get(q['book'], [])
    match = [p for p in toc if p['url'] == para['url']]
    if not match:
        err(q['id'], 'параграф не найден в оглавлении книги: ' + para['url'])
        return
    p = match[0]
    if p['num'] != para['num']:
        err(q['id'], 'номер § не совпадает: вопрос «' + para['num'] + '», на сайте «' + p['num'] + '»')
    if not para.get('slug'):
        err(q['id'], 'нет слага параграфа')

def check_painting(q):
    """У вопросов с картиной: обязателен painting.file (и файл в game/paintings/),
    а также ХОТЯ БЫ ОДНО из source (строка-источник учебника) или page (URL)."""
    pt = q.get('painting')
    if not isinstance(pt, dict):
        return
    f = pt.get('file')
    if not f:
        err(q['id'], 'у painting нет подполя file')
    elif not os.path.exists(os.path.join(HERE, 'paintings', f)):
        err(q['id'], 'файл картины не найден: paintings/' + f)
    if not pt.get('source') and not pt.get('page'):
        err(q['id'], 'у painting нет ни source, ни page')
    if pt.get('source') and not isinstance(pt['source'], str):
        err(q['id'], 'painting.source должен быть строкой')
    if pt.get('caption') is not None and not isinstance(pt['caption'], str):
        err(q['id'], 'painting.caption должен быть строкой')
    # Замечание руководства (2026-11-27): третий вопрос картины — «кто/чья … изображён(а)»
    # с выбором ровно из 4 вариантов.
    if len(q.get('opts', [])) != 4:
        err(q['id'], f'у вопроса с картиной должно быть ровно 4 варианта, а не {len(q.get("opts", []))}')
    whoq = str(q.get('whoQ', '')).lower()
    if not re.search(r'изображ|картин|фото|портрет|икон|карикатур', whoq):
        err(q['id'], 'whoQ картина-вопроса должен отсылать к изображению («кто изображён …»): ' + whoq)

def check_type_status(q):
    """type: 'text' | 'image' (у painting-вопросов image); status: 'verified' у прошедших пайплайн."""
    t = q.get('type')
    if t not in ('text', 'image'):
        err(q['id'], f'type должен быть text|image, а не {t!r}')
    want = 'image' if q.get('painting') else 'text'
    if t == 'text' and q.get('painting'):
        err(q['id'], 'у вопроса с painting тип должен быть image')
    if t == 'image' and not q.get('painting'):
        err(q['id'], 'type=image требует painting')
    if q.get('status') != 'verified':
        err(q['id'], f'status должен быть verified, а не {q.get("status")!r}')

def check_quote_page(q):
    """Правило волн наполнения: вопросы с id-суффиксом '-t1'/'-t2' (новые волны)
    обязаны иметь source.quote (дословный фрагмент) и source.page (страница/источник).
    Прочим вопросам quote желателен — отсутствие даёт предупреждение."""
    src = q.get('source')
    quote = (src or {}).get('quote') if isinstance(src, dict) else None
    page = (src or {}).get('page') if isinstance(src, dict) else None
    if quote and not str(quote).strip():
        quote = None
    if page and not str(page).strip():
        page = None
    qid = str(q.get('id', ''))
    if '-t1' in qid or '-t2' in qid:
        if not quote:
            err(q['id'], 'новый вопрос (-t1/-t2) без source.quote')
        if not page:
            err(q['id'], 'новый вопрос (-t1/-t2) без source.page')
    elif not quote:
        warn(q['id'], 'нет source.quote (желательно — дословное основание)')


# ---------- «Персона»: реестр персон и сгенерированные вопросы ----------

# маркеры рождения и смерти в цитате-основании (цитата должна говорить о своём событии)
BIRTH_MARK = re.compile(r'родил|рожден|рождён', re.I)
DEATH_MARK = re.compile(r'умер|умёр|умерл|умр|скончал|погиб|убит|казн|расстрел|смерт|лишен жизни|лишён жизни'
                        r'|отравлен|зарублен|обезглавлен|утонул|утопл|сгорел|умерщвл', re.I)
# интервал лет «1883—1946»; в выгрузке из PDF вместо тире бывает служебный глиф (U+E000—U+F8FF)
YEAR_RANGE = re.compile(r'(\d{4})\s*[—–−\-\uE000-\uF8FF]\s*(\d{4})')
# родовые слова в формулировке места — сами по себе место не называют
PLACE_GENERIC = ('сел', 'дерев', 'город', 'станиц', 'посел', 'област', 'губерн', 'уезд', 'район',
                 'слобод', 'хутор', 'имени')
STATUS_REJECTED = 'rejected'


def norm_quote(s):
    """Нормализация для дословной сверки цитаты с текстом параграфа из PDF: переносы,
    пробелы, дефисы и служебные глифы в сравнении не участвуют; ё = е; регистр неважен."""
    s = s.replace('ё', 'е').replace('Ё', 'Е').lower()
    return ''.join(ch for ch in s if not ch.isspace() and ch not in '-‐‑‒–—―−'
                   and unicodedata.category(ch)[0] != 'C')


def word_stem(word, keep=5):
    """Основа слова для сравнения без падежных окончаний: короткое слово целиком,
    длинное — первые keep букв (в PDF-тексте тоже могут стоять переносы)."""
    return word if len(word) <= 4 else word[:keep]


def name_key(name):
    """Основа ключевой части имени (фамилия или последнее длинное слово) — привязка цитаты к лицу."""
    words = [norm_quote(w) for w in re.findall(r'[а-яёa-z0-9]+', name.lower()) if len(norm_quote(w)) >= 4]
    return word_stem(words[-1]) if words else ''


def levenshtein(a, b):
    """Расстояние Левенштейна — для сравнения слова места с цитатой в другом падеже."""
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, cb in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (ca != cb))
    return row[-1]

def place_in_quote(place, quote):
    """True, если в цитате есть слово места (то же слово в любом падеже — расстояние
    Левенштейна ≤ 2 при той же первой букве). Родовые слова «село», «губерния» не считаются.
    Название через дефис ищется и по частям: «Санкт-Петербург» есть и в «С.-Петербург»
    (однобуквенный токен — сокращение с той же первой буквой), и в «в Санкт-Петербурге»."""
    raw = [w for w in re.findall(r'[а-яёa-z0-9\-]+', place.lower())
           if len(norm_quote(w)) >= 3 and not norm_quote(w).startswith(PLACE_GENERIC)]
    tokens = [norm_quote(w) for w in re.findall(r'[а-яёa-z0-9]+', quote.lower())]
    if not raw:
        return norm_quote(place)[:2] in norm_quote(quote)

    def same(stem, token, abbreviated=False):
        """Токен цитаты — то же слово в любом падеже; abbreviated — однобуквенный токен
        засчитывается как сокращение («С.» = «Санкт»)."""
        return bool(token) and token[0] == stem[0] and (
            (abbreviated and len(token) == 1) or levenshtein(stem, token) <= 2)

    def found(word):
        """Слово места целиком либо (для названия через дефис) каждая значимая часть."""
        if any(same(norm_quote(word), t) for t in tokens):
            return True
        parts = [norm_quote(p) for p in word.split('-') if len(norm_quote(p)) >= 3]
        return len(parts) > 1 and all(any(same(p, t, abbreviated=True) for t in tokens) for p in parts)

    return any(found(word) for word in raw)


class PersonValidator:
    """Ветка схемы person: записи реестра (4 позиции с цитатами) и сгенерированные вопросы."""

    def __init__(self, registry, tocs, textbooks, known_ids=(), texts_dir=TEXTDIR, texts=None):
        self._registry = registry
        self._tocs = tocs
        self._textbooks = textbooks
        self._known_ids = set(known_ids)
        self._texts_dir = texts_dir
        self._texts = dict(texts) if texts else {}   # книга → {№ §: текст параграфа}
        self.errors, self.warnings = [], []
        self.log = logging.getLogger('validate_questions.persons')

    def err(self, rid, msg): self.errors.append(f'{rid}: {msg}')
    def warn(self, rid, msg): self.warnings.append(f'{rid}: {msg}')

    def _text(self, book, num):
        """Текст параграфа из PDF-выгрузки учебника (None — выгрузки нет). Сдвоенный параграф
        без общего текста («49-50») собирается из отдельных параграфов — той же строкой."""
        if book not in self._texts:
            path = os.path.join(self._texts_dir, book + '.json')
            self._texts[book] = (json.load(open(path, encoding='utf-8'))
                                 if os.path.exists(path) else {})
        texts = self._texts[book]
        key = str(num)
        if key not in texts and '-' in key:
            parts = [t for t in (texts.get(part, {}).get('text') for part in key.split('-')) if t]
            if len(parts) > 1:
                return '\n'.join(parts)
        return texts.get(key, {}).get('text')

    def run(self):
        """Проверяет реестр и вопросы «Персона»; возвращает список вопросов к сборке."""
        books = self._registry.textbooks
        for fname in self._registry.extra_files:
            self.err('persons', f'лишний файл в data/persons: {fname} (имя файла должно быть id учебника)')
        seen_ids = set(self._known_ids)
        valid = {}                     # книга → записи, прошедшие схему (из них строятся вопросы)
        for book in books:
            names, tuples, valid[book] = {}, {}, []
            for rec in self._registry.raw(book):
                if not isinstance(rec, dict):
                    self.err(book, 'запись реестра не является объектом')
                    continue
                rid = str(rec.get('id', '?'))
                if rid in seen_ids:
                    self.err(rid, 'дубль id (реестр персон или база вопросов)')
                seen_ids.add(rid)
                if rec.get('status') != STATUS_VERIFIED:
                    if rec.get('status') != STATUS_REJECTED:
                        self.err(rid, f'status должен быть {STATUS_VERIFIED}|{STATUS_REJECTED}, '
                                      f'а не {rec.get("status")!r}')
                    elif not str(rec.get('review_note', '')).strip():
                        self.warn(rid, 'отклонённая запись без review_note (нужна причина)')
                    continue
                if not self.check_record(book, rec):
                    continue
                valid[book].append(rec)
                key = rec['name'].casefold()
                if key in names:
                    self.err(rid, f'дубль имени с записью {names[key]}')
                names[key] = rid
                pos = positions(rec)
                if pos in tuples:
                    self.err(rid, f'4 позиции полностью совпадают с записью {tuples[pos]} — варианты неразличимы')
                tuples[pos] = rid
            if 0 < len(valid[book]) < OPTIONS:
                self.warn(book, f'допущено {len(valid[book])} персон — для вопроса нужно не менее {OPTIONS}; '
                                f'вопросы не генерируются')
        builder = PersonQuestionBuilder(PersonRegistry.from_dict(valid, textbooks=self._textbooks))
        questions = builder.build()
        by_name = {(book, p['name'].casefold()): p for book in books for p in valid[book]}
        for q in questions:
            self.check_question(q, by_name)
        for pid, far in builder.relaxed:
            self.warn(pid, f'дистракторы вне окна эпохи: {", ".join(far)}')
        self.log.info('персоны: допущено %d, вопросов «Персона»: %d',
                      sum(len(v) for v in valid.values()), len(questions))
        return questions

    def check_record(self, book, rec):
        """Схема записи-«персоны»: 4 позиции с источниками, параграф, период книги. True — годна."""
        rid = rec.get('id', '?')
        missing = [key for key in PERSON_FIELDS if key not in rec]
        if missing:
            self.err(rid, 'нет полей: ' + ', '.join(missing))
            return False
        ok = True
        if not isinstance(rec['id'], str) or not ID_RE.match(rec['id']) or not rec['id'].startswith(book + '-'):
            self.err(rid, f'id должен начинаться с «{book}-» и содержать латиницу, цифры и дефисы')
        if not (isinstance(rec['name'], str) and rec['name'].strip()):
            self.err(rid, 'пустое имя')
            ok = False
        for key in ('born_year', 'died_year'):
            if isinstance(rec[key], bool) or not isinstance(rec[key], int):
                self.err(rid, f'{key} должен быть целым числом, а не {rec[key]!r}')
                return False
        born, died = rec['born_year'], rec['died_year']
        if not born < died:
            self.err(rid, f'год рождения ({born}) должен быть меньше года смерти ({died})')
            ok = False
        lo, hi = BOOK_PERIODS[book]
        # период жизни пересекается с периодом книги: рождение не позже конца периода,
        # смерть не раньше его начала — деятель, переживший изучаемый период, остаётся в книге
        if not (born <= hi and died >= lo):
            self.err(rid, f'период жизни {born}—{died} не пересекается с периодом книги '
                          f'{book} ({lo}—{hi})')
            ok = False
        if rec.get('sex', 'm') not in SEX_VALUES:
            self.err(rid, f'sex должен быть одним из {SEX_VALUES}, а не {rec.get("sex")!r}')
            ok = False
        for key in ('born_place', 'died_place'):
            if not (isinstance(rec[key], str) and rec[key].strip()):
                self.err(rid, f'пустое поле {key}')
                ok = False
        ok = self.check_paragraph(book, rec) and ok
        ok = self.check_quotes(book, rec) and ok
        return ok

    def check_paragraph(self, book, rec):
        """Параграф записи существует в оглавлении книги, title/url совпадают с ним."""
        rid, para = rec.get('id', '?'), rec.get('paragraph')
        if not isinstance(para, dict):
            self.err(rid, 'paragraph должен быть объектом {num, title, url}')
            return False
        match = [p for p in self._tocs.get(book, []) if p['num'] == str(para.get('num'))]
        if not match:
            self.err(rid, f'параграф не найден в оглавлении книги {book}: {para.get("num")!r}')
            return False
        ok = True
        for key in ('title', 'url'):
            if para.get(key) != match[0][key]:
                self.err(rid, f'paragraph.{key} не совпадает с оглавлением: {para.get(key)!r}')
                ok = False
        return ok

    def check_quotes(self, book, rec):
        """У каждой позиции ровно один источник: дословная цитата параграфа, содержащая
        год/место и говорящая о рождении либо смерти (интервал лет — только вместе с именем
        лица), либо статья энциклопедии — только для места, с цитатой и абзацем статьи."""
        rid, quotes, enc = rec.get('id', '?'), rec.get('quotes'), rec.get('encyclopedia', {})
        if not isinstance(quotes, dict):
            self.err(rid, 'quotes должен быть объектом {born_year, died_year, born_place, died_place}')
            return False
        if not isinstance(enc, dict):
            self.err(rid, 'encyclopedia должен быть объектом {позиция: {url, quote, context}}')
            return False
        ok = True
        for key in enc:
            if key not in QUOTE_KEYS:
                self.err(rid, f'encyclopedia: неизвестная позиция {key!r}')
                ok = False
            elif key.endswith('_year'):
                self.err(rid, f'год жизни — только из учебника: позиция {key} не может идти '
                              f'из энциклопедии')
                ok = False
            elif isinstance(quotes.get(key), str) and quotes[key].strip():
                self.err(rid, f'два источника у позиции {key}: цитата параграфа и статья '
                              f'энциклопедии')
                ok = False
        from_text, missing = [], []
        for key in QUOTE_KEYS:
            if key in enc:
                continue
            if isinstance(quotes.get(key), str) and quotes[key].strip():
                from_text.append(key)
            else:
                missing.append(key)
        if missing:
            self.err(rid, 'нет цитат: ' + ', '.join(missing))
            ok = False
        if from_text:
            ok = self.check_text_quotes(book, rec, from_text) and ok
        ok = self.check_encyclopedia(rec) and ok
        return ok

    def check_text_quotes(self, book, rec, keys):
        """Цитаты параграфа учебника: дословны в его тексте, содержат год/место записи
        и говорят о своём событии; ключ имени лица есть в тексте параграфа."""
        rid = rec.get('id', '?')
        num = rec.get('paragraph', {}).get('num')
        text = self._text(book, num)
        if not text:
            self.err(rid, f'нет текста параграфа § {num} книги {book} (data/book_texts) — цитаты не проверить')
            return False
        ntext, nname, ok = norm_quote(text), name_key(rec['name']), True
        if nname and nname not in ntext:
            self.err(rid, f'имя лица не найдено в тексте параграфа § {num}')
            ok = False
        for key in keys:
            quote = rec['quotes'][key]
            if norm_quote(quote) not in ntext:
                self.err(rid, f'цитата {key} не найдена дословно в тексте параграфа: «{quote[:80]}»')
                ok = False
                continue
            if key.endswith('_year') and str(rec[key]) not in quote:
                self.err(rid, f'цитата {key} не содержит год {rec[key]}')
                ok = False
            if key.endswith('_place') and not place_in_quote(rec[key], quote):
                self.err(rid, f'цитата {key} не содержит место «{rec[key]}»')
                ok = False
            ok = self.check_marker(rid, rec, key, quote, nname) and ok
        return ok

    def check_encyclopedia(self, rec):
        """Позиции из статьи энциклопедии (только места): ссылка на history.ru, непустые цитата
        и абзац статьи, в котором цитата стоит дословно, и место записи в самой цитате."""
        rid, ok = rec.get('id', '?'), True
        for key, item in rec.get('encyclopedia', {}).items():
            if key not in QUOTE_KEYS or key.endswith('_year'):
                continue   # уже отмечено в check_quotes
            if not isinstance(item, dict):
                self.err(rid, f'encyclopedia.{key} должен быть объектом '
                              f'{{{", ".join(ENCYCLOPEDIA_FIELDS)}}}')
                ok = False
                continue
            item_ok = True
            if not (isinstance(item.get('url'), str) and ENCYCLOPEDIA_URL_RE.match(item['url'])):
                self.err(rid, f'encyclopedia.{key}: ссылка должна вести на статью '
                              f'https://history.ru/encyclopedia/<слаг>')
                item_ok = False
            if not all(isinstance(item.get(f), str) and item[f].strip() for f in ENCYCLOPEDIA_FIELDS):
                self.err(rid, f'encyclopedia.{key}: нужны непустые поля '
                              f'{", ".join(ENCYCLOPEDIA_FIELDS)}')
                item_ok = False
            if not item_ok:
                ok = False
                continue
            if norm_quote(item['quote']) not in norm_quote(item['context']):
                self.err(rid, f'encyclopedia.{key}: цитата не найдена дословно в абзаце статьи: '
                              f'«{item["quote"][:80]}»')
                item_ok = False
            if not place_in_quote(rec[key], item['quote']):
                self.err(rid, f'encyclopedia.{key}: цитата не содержит место «{rec[key]}»')
                item_ok = False
            ok = item_ok and ok
        return ok

    def check_marker(self, rid, rec, key, quote, nname):
        """Цитата рождения говорит о рождении, цитата смерти — о смерти. Если в цитате есть
        интервал лет, он принимается только с именем лица (иначе это могут быть годы правления)
        и только когда в точности равен годам записи — тогда это годы жизни."""
        about_birth = key.startswith('born')
        has_birth, has_death = bool(BIRTH_MARK.search(quote)), bool(DEATH_MARK.search(quote))
        year_range = YEAR_RANGE.search(quote)
        if year_range:
            if not nname or nname not in norm_quote(quote):
                self.err(rid, f'цитата {key}: интервал лет без имени лица — не доказательство '
                              f'(могут быть годы правления)')
                return False
            if (int(year_range.group(1)), int(year_range.group(2))) != (rec['born_year'], rec['died_year']):
                self.err(rid, f'цитата {key}: интервал лет {year_range.group(0)} не совпадает '
                              f'с годами записи {rec["born_year"]}—{rec["died_year"]}')
                return False
            return True
        if (has_birth and about_birth) or (has_death and not about_birth):
            return True
        self.err(rid, f'цитата {key} не говорит о {"рождении" if about_birth else "смерти"}: «{quote[:80]}»')
        return False

    def check_question(self, q, by_name):
        """Сгенерированный вопрос: ровно 4 разных имени-варианта, все — допущенные персоны
        той же книги, с различимыми 4 позициями; ok = 0; параграф совпадает с записью."""
        qid, opts = q.get('id', '?'), q.get('opts', [])
        if q.get('type') != 'person':
            self.err(qid, f'type должен быть person, а не {q.get("type")!r}')
        if q.get('grade') != self._textbooks[q['book']]['grade']:
            self.err(qid, f'grade {q.get("grade")} не совпадает с книгой')
        if len(opts) != OPTIONS:
            self.err(qid, f'у вопроса «Персона» должно быть ровно {OPTIONS} варианта, а не {len(opts)}')
        keys = [str(o).casefold() for o in opts]
        if len(set(keys)) != len(keys):
            self.err(qid, 'варианты-имена повторяются')
        if q.get('ok') != 0:
            self.err(qid, f'ok должен быть 0 (верный ответ — первый), а не {q.get("ok")!r}')
        if opts and opts[0] != q.get('name'):
            self.err(qid, 'opts[0] должен быть именем правильного лица')
        seen = set()
        for o in opts:
            person = by_name.get((q['book'], str(o).casefold()))
            if person is None:
                self.err(qid, f'вариант «{o}» — не допущенная персона книги {q["book"]}')
                continue
            if positions(person) in seen:
                self.err(qid, f'два варианта с одинаковыми 4 позициями («{o}») — вопрос двусмысленный')
            seen.add(positions(person))
        person = by_name.get((q['book'], str(q.get('name')).casefold()))
        if person and q.get('paragraph') != {k: person['paragraph'][k] for k in ('num', 'title', 'url')}:
            self.err(qid, 'paragraph вопроса не совпадает с параграфом записи реестра')
        # позиции из энциклопедии и пол — как в записи реестра; цитата каждой позиции — в вопросе
        if person:
            enc = {k: item['url'] for k, item in person.get('encyclopedia', {}).items()}
            if q.get('encyclopedia', {}) != enc:
                self.err(qid, 'ссылки энциклопедии вопроса не совпадают с записью реестра')
            sex = q.get('sex', 'm')
            if sex not in SEX_VALUES or sex != person.get('sex', 'm'):
                self.err(qid, f'sex вопроса должен совпадать с записью и быть одним из {SEX_VALUES}')
        source = q.get('source') if isinstance(q.get('source'), dict) else {}
        quotes = source.get('quotes') if isinstance(source.get('quotes'), dict) else {}
        if [k for k in QUOTE_KEYS if not (isinstance(quotes.get(k), str) and quotes[k].strip())]:
            self.err(qid, 'в source.quotes нет цитаты хотя бы одной позиции')


def self_test():
    """Негативный сценарий «Персона» на синтетическом реестре (в настоящем реестре его нет):
    годная запись проходит, каждая «битая» копия роняет проверку. True — все битые отклонены."""
    book = 'ir10'
    toc_para = next(p for p in tocs[book] if p['num'] == '1')
    para = {k: toc_para[k] for k in ('num', 'title', 'url')}
    text = ('Тест Тестович Тестов (1850—1912) родился в Твери. Умер в 1912 г. в Казани. '
            'В примечании сказано иначе: Тестов (1849—1911). '
            'Проба Пробович Пробов родился в 1860 г. в Уфе, умер в 1930 г. в Орле. '
            'Опыт Опытович Опытов родился в 1861 г. в Курске, погиб в 1931 г. в Туле. '
            'Образец Образцович Образцов (1862—1933) родился в Рязани, умер в 1933 г. в Брянске. '
            'Двойник Двойникович Двойников (1850—1912) родился в Твери, умер в 1912 г. в Казани. '
            'Справка Справочникович Справочников (1855—1915) умер в 1915 г. в Казани. '
            'Долгожитель Долгожирович Долгожилов родился в 1860 г. в Уфе, умер в 1970 г. в Орле. '
            # годы жизни названы верно, но после другого интервала лет (врезка «Портрет на фоне эпохи»)
            'Реформа 1905—1907 гг. коснулась Тестова. Позже сказано: Тестов (1850—1912).')
    texts = {book: {'1': {'text': text}}}

    def rec(rid, name, born, died, born_place, died_place, quotes):
        return {'id': rid, 'name': name, 'born_year': born, 'died_year': died,
                'born_place': born_place, 'died_place': died_place,
                'paragraph': dict(para), 'quotes': dict(quotes), 'status': STATUS_VERIFIED}

    def variant(record, **changes):
        """Копия записи с заменой полей (вложенные словари задаются целиком)."""
        out = copy.deepcopy(record)
        out.update(changes)
        return out

    test = rec('ir10-p01-pers-01', 'Тест Тестович Тестов', 1850, 1912, 'Тверь', 'Казань',
               {'born_year': 'Тестов (1850—1912)', 'died_year': 'Умер в 1912 г. в Казани.',
                'born_place': 'Тестов (1850—1912) родился в Твери.', 'died_place': 'Умер в 1912 г. в Казани.'})
    # сама по себе годная запись — но 4 позиции те же, что у Тестова: вопрос стал бы двусмысленным
    twin = rec('ir10-p01-pers-05', 'Двойник Двойникович Двойников', 1850, 1912, 'Тверь', 'Казань',
               {'born_year': 'Двойников (1850—1912)', 'died_year': 'умер в 1912 г. в Казани.',
                'born_place': 'Двойников (1850—1912) родился в Твери', 'died_place': 'умер в 1912 г. в Казани.'})
    proba = rec('ir10-p01-pers-02', 'Проба Пробович Пробов', 1860, 1930, 'Уфа', 'Орёл',
                {'born_year': 'Пробов родился в 1860 г.', 'died_year': 'умер в 1930 г. в Орле.',
                 'born_place': 'родился в 1860 г. в Уфе', 'died_place': 'умер в 1930 г. в Орле.'})
    opyt = rec('ir10-p01-pers-03', 'Опыт Опытович Опытов', 1861, 1931, 'Курск', 'Тула',
               {'born_year': 'Опытов родился в 1861 г.', 'died_year': 'погиб в 1931 г. в Туле.',
                'born_place': 'родился в 1861 г. в Курске', 'died_place': 'погиб в 1931 г. в Туле.'})
    obrazets = rec('ir10-p01-pers-04', 'Образец Образцович Образцов', 1862, 1933, 'Рязань', 'Брянск',
                   {'born_year': 'Образцов (1862—1933)', 'died_year': 'умер в 1933 г. в Брянске.',
                    'born_place': 'Образцов (1862—1933) родился в Рязани',
                    'died_place': 'умер в 1933 г. в Брянске.'})
    others = [proba, opyt, obrazets]
    # место рождения — из статьи энциклопедии: в параграфе учебника его нет
    article = {'url': 'https://history.ru/encyclopedia/spravochnik',
               'quote': 'Справочников родился в Твери.',
               'context': 'Биографическая справка. Справочников родился в Твери.'}
    enc = rec('ir10-p01-pers-06', 'Справка Справочникович Справочников', 1855, 1915, 'Тверь', 'Казань',
              {'born_year': 'Справочников (1855—1915)', 'died_year': 'Справочников (1855—1915)',
               'died_place': 'умер в 1915 г. в Казани.'})
    enc['encyclopedia'] = {'born_place': dict(article)}
    # деятель пережил период книги (умер после 1945 г.) — остаётся в книге
    veteran = rec('ir10-p01-pers-07', 'Долгожитель Долгожирович Долгожилов', 1860, 1970, 'Уфа', 'Орёл',
                  {'born_year': 'Долгожилов родился в 1860 г. в Уфе', 'died_year': 'умер в 1970 г. в Орле.',
                   'born_place': 'Долгожилов родился в 1860 г. в Уфе', 'died_place': 'умер в 1970 г. в Орле.'})
    base = [test] + others + [enc, veteran]

    def run(records, questions=None, known=(), toc=tocs, box=texts):
        """Ошибки валидатора на синтетическом реестре и синтетическом тексте параграфа."""
        validator = PersonValidator(PersonRegistry.from_dict({book: records}), toc, textbooks,
                                    known_ids=known, texts=box)
        built = validator.run()
        if questions is not None:
            by_name = {(book, p['name'].casefold()): p for p in records}
            for question in questions:
                validator.check_question(question, by_name)
        return validator.errors, built

    def drop(key):
        record = copy.deepcopy(test)
        del record[key]
        return record

    def put(**changes):
        record = copy.deepcopy(test)
        record.update(changes)
        return record

    def mutate(**changes):
        """Вопрос из годной четвёрки записей с подменой полей."""
        question = copy.deepcopy(run([test] + others)[1][0])
        question.update(changes)
        return question

    no_death_place = {k: v for k, v in enc['quotes'].items() if k != 'died_place'}
    broken_records = [
        ('нет полей', drop('died_place')),
        ('целым числом', put(born_year='1850')),
        ('меньше года смерти', put(died_year=1800)),
        ('не пересекается с периодом книги', put(born_year=1950, died_year=1999)),
        ('не пересекается с периодом книги', put(born_year=1800, died_year=1899)),
        ('не найден в оглавлении', put(paragraph=dict(para, num='999'))),
        ('не совпадает с оглавлением', put(paragraph=dict(para, url='https://example.invalid/x'))),
        ('не найдена дословно', put(quotes=dict(test['quotes'], died_place='Умер в 1912 г. в Саратове.'))),
        ('не содержит год', put(quotes=dict(test['quotes'], born_year='родился в Твери.'))),
        ('не содержит место', put(quotes=dict(test['quotes'], born_place='Тестов (1850—1912)'))),
        ('интервал лет без имени', put(quotes=dict(test['quotes'], born_year='(1850—1912)'))),
        ('интервал лет', put(quotes=dict(test['quotes'], born_year='иначе: Тестов (1849—1911).'))),
        # интервал жизни в цитате верный, но стоит не первым — доказательством не считается
        ('интервал лет 1905—1907 не совпадает',
         put(quotes=dict(test['quotes'], born_year='Реформа 1905—1907 гг. коснулась Тестова. '
                                                 'Позже сказано: Тестов (1850—1912).'))),
        ('не говорит о рождении', put(quotes=dict(test['quotes'], born_year='Умер в 1912 г. в Казани.'))),
        ('status должен быть', put(status='draft')),
        ('должен начинаться с «ir10-»', put(id='xx-01')),
        ('sex должен быть одним из', put(sex='x')),
        # место из энциклопедии: допустим только с исправными ссылкой, цитатой и абзацем статьи
        ('только из учебника', variant(enc, encyclopedia=dict(enc['encyclopedia'], born_year=article))),
        ('два источника у позиции', variant(enc, quotes=dict(enc['quotes'], born_place='умер в 1915 г. в Казани.'))),
        ('нет цитат: died_place', variant(enc, quotes=no_death_place)),
        ('неизвестная позиция', variant(enc, encyclopedia=dict(enc['encyclopedia'], height=article))),
        ('должен быть объектом', variant(enc, encyclopedia={'born_place': article['quote']})),
        ('ссылка должна вести на статью', variant(enc, encyclopedia={'born_place': dict(article, url='https://example.invalid/x')})),
        ('нужны непустые поля', variant(enc, encyclopedia={'born_place': dict(article, context=' ')})),
        ('не найдена дословно в абзаце статьи', variant(enc, encyclopedia={'born_place': dict(article, context='Другой абзац статьи.')})),
        ('не содержит место', variant(enc, encyclopedia={'born_place': dict(article, quote='Справочников родился в Казани.', context='Справочников родился в Казани.')})),
    ]
    broken_registries = [
        ('дубль id', [test, dict(copy.deepcopy(proba), id=test['id'])]),
        ('дубль имени', [test, dict(copy.deepcopy(proba), name=test['name'])]),
        ('совпадают с записью', [test, twin]),
    ]
    broken_questions = [
        ('варианты-имена повторяются', mutate(opts=[test['name'], proba['name'], proba['name'], opyt['name']])),
        ('не допущенная персона', mutate(opts=[test['name'], proba['name'], opyt['name'], 'Нет Такой Персоны'])),
        ('ok должен быть 0', mutate(ok=1)),
        ('должно быть ровно', mutate(opts=[test['name'], proba['name'], opyt['name']])),
        ('не совпадает с параграфом записи', mutate(paragraph=dict(para, num='999'))),
        ('в source.quotes нет цитаты', mutate(source={'fact': 'род. 1850', 'quotes': {}})),
    ]
    failures = []
    base_errors, base_built = run(base)
    if base_errors:
        failures.append('годная запись отклонена: ' + '; '.join(base_errors))
    if len(base_built) != len(base):
        failures.append(f'вопросы построены не для всех годных записей: {len(base_built)} из {len(base)}')
    # вопрос по записи с местом из энциклопедии: ссылки и пол вопроса — как в записи
    enc_question = next(q for q in base_built if q['id'] == enc['id'])
    if enc_question['encyclopedia'] != {'born_place': article['url']} or \
            enc_question['source']['quotes']['born_place'] != article['quote']:
        failures.append('в вопрос не перенесены ссылка и цитата статьи энциклопедии')
    for expect, question in (('ссылки энциклопедии вопроса не совпадают', dict(enc_question, encyclopedia={})),
                             ('sex вопроса должен совпадать', dict(enc_question, sex='f'))):
        broken_questions.append((expect, question))
    for expect, record in broken_records:
        got, _ = run([record] + others)
        if not any(expect in e for e in got):
            failures.append(f'битая запись принята (ожидалось «{expect}»)')
    for expect, records in broken_registries:
        got, _ = run(records)
        if not any(expect in e for e in got):
            failures.append(f'битый реестр принят (ожидалось «{expect}»)')
    for expect, question in broken_questions:
        got, _ = run(base, questions=[question])
        if not any(expect in e for e in got):
            failures.append(f'битый вопрос принят (ожидалось «{expect}»)')
    got, _ = run(base, known=['ir10-p01-pers-01'])
    if not any('дубль id' in e for e in got):
        failures.append('дубль id с базой вопросов не замечен')
    # сдвоенный параграф без общего текста: цитаты ищутся в двух отдельных параграфах
    cut = text.index('Проба')
    split_toc = {book: tocs[book] + [dict(toc_para, num='1-2', url=toc_para['url'] + '-2')]}
    split_texts = {book: {'1': {'text': text[:cut]}, '2': {'text': text[cut:]}}}
    doubled = [variant(r, paragraph=dict(r['paragraph'], num='1-2', url=toc_para['url'] + '-2')) for r in base]
    got, built = run(doubled, toc=split_toc, box=split_texts)
    if got or len(built) != len(base):
        failures.append('сдвоенный параграф без общего текста не собран из частей: ' + '; '.join(got))
    got, _ = run(doubled, toc=split_toc, box={book: {'1': split_texts[book]['1']}})
    if not any('нет текста параграфа' in e for e in got):
        failures.append('параграф без второй части принят: цитаты не с чем сверить')
    # название через дефис: узнавание места по частям и по сокращению
    hyphen_cases = (('Санкт-Петербург', 'умер в С.-Петербурге', True),
                    ('Санкт-Петербург', 'родился в Санкт-Петербурге', True),
                    ('Санкт-Петербург', 'умер в Москве', False),
                    ('Курск', 'приехал к 1861 г.', False))
    failures += [f'place_in_quote({place!r}, {quote!r}) != {want}'
                 for place, quote, want in hyphen_cases if place_in_quote(place, quote) != want]
    total = len(broken_records) + len(broken_registries) + len(broken_questions) + 3 + len(hyphen_cases)
    print(f'Самопроверка «Персона»: проверено битых случаев — {total}')
    for failure in failures:
        print('  ✗', failure)
    if not failures:
        print('OK: все битые случаи отклонены, годная запись проходит')
    return not failures


def person_args(argv):
    """--persons <папка реестра>: рядом можно положить data/book_texts/<книга>.json — тогда
    цитаты сверяются с текстом из неё; иначе берутся штатные data/book_texts."""
    persons_dir = PERSONS_DIR
    if '--persons' in argv:
        persons_dir = argv[argv.index('--persons') + 1]
    texts_dir = os.path.join(os.path.dirname(os.path.abspath(persons_dir)), 'book_texts')
    return persons_dir, texts_dir if os.path.isdir(texts_dir) else TEXTDIR


def main():
    all_ids = set()
    files = sorted(f for f in os.listdir(QDIR) if f.endswith('.json'))
    if not files:
        err('base', 'нет файлов вопросов в data/questions/')
    n = 0
    for fname in files:
        path = os.path.join(QDIR, fname)
        qs = json.load(open(path, encoding='utf-8'))
        book_id = fname[:-5]
        dirty = False
        for q in qs:
            n += 1
            qid = q.get('id', fname + f'[{n}]')
            for key in ('id','book','grade','paragraph','title','icon','lat','lng','year',
                        'hints','whoQ','opts','ok','expl','source','type','status'):
                if key not in q:
                    err(qid, 'нет поля ' + key)
            if q.get('book') != book_id:
                err(qid, f'book={q.get("book")} не совпадает с файлом ({book_id})')
            if qid in all_ids:
                err(qid, 'дубль id')
            all_ids.add(qid)
            if q.get('book') in textbooks and q.get('grade') != textbooks[q['book']]['grade']:
                err(qid, f'grade {q.get("grade")} не совпадает с книгой ({textbooks[q["book"]]["grade"]})')
            if not isinstance(q.get('hints'), list) or len(q.get('hints', [])) < 3:
                err(qid, 'подсказок меньше трёх')
            if not isinstance(q.get('opts'), list) or len(q.get('opts', [])) < 3:
                err(qid, 'вариантов меньше трёх')
            if not 0 <= q.get('ok', -1) < len(q.get('opts', [])):
                err(qid, 'ok вне диапазона вариантов')
            if not (20 <= q.get('lat', 0) <= 72 and -90 <= q.get('lng', 0) <= 190):
                warn(qid, f'координаты вне привычного диапазона: {q.get("lat")},{q.get("lng")}')
            if not (800 <= q.get('year', 0) <= 2025):
                err(qid, f'странный год {q.get("year")}')
            if normalize_paragraph(q):
                dirty = True
            check_no_spoilers(q)
            check_paragraph(q)
            check_painting(q)
            check_type_status(q)
            check_quote_page(q)
        if dirty and '--check' not in sys.argv:
            json.dump(qs, open(path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            print('нормализовано:', fname)
    print(f'Проверено вопросов: {n}')

    # «Персона»: реестр персон + вопросы, сгенерированные той же функцией, что и для сборки
    try:
        registry = PersonRegistry(persons_dir=persons_dir).load()
    except (ValueError, OSError) as e:
        err('persons', f'реестр персон не читается: {e}')
    else:
        persons = PersonValidator(registry, tocs, textbooks, known_ids=all_ids, texts_dir=texts_dir)
        person_questions = persons.run()
        errors.extend(persons.errors)
        warns.extend(persons.warnings)
        print(f'Проверено персон: {sum(len(registry.raw(b)) for b in registry.textbooks)} '
              f'(допущено {sum(len(registry.verified(b)) for b in registry.textbooks)}), '
              f'вопросов «Персона»: {len(person_questions)}')

    if warns:
        print('Предупреждения:')
        for w in warns: print('  ~', w)
    if errors:
        print('ОШИБКИ:')
        for e in errors: print('  ✗', e)
        sys.exit(1)
    print('OK: ошибок нет')

if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
    persons_dir, texts_dir = person_args(sys.argv[1:])
    if '--self-test' in sys.argv:
        logging.getLogger("build_person_questions").setLevel(logging.ERROR)
        logging.getLogger("validate_questions.persons").setLevel(logging.ERROR)
        sys.exit(0 if self_test() else 1)
    main()
