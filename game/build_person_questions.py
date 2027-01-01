# -*- coding: utf-8 -*-
"""Генератор вопросов категории «Персона» (type: "person").

Источник — реестр персон game/data/persons/<book>.json: исторические лица, у которых
в тексте одного параграфа учебника прямо указаны год рождения и год смерти, а места
рождения и смерти названы либо тем же параграфом, либо статьёй энциклопедии history.ru
о том же человеке (каждая позиция — с дословной цитатой своего источника).

Вопрос = правильное лицо + 3 дистрактора той же книги, ближайшие по эпохе
(окно ±EPOCH_WINDOW лет к годам жизни правильного лица). Вопросы генерируются
в памяти: build.py встраивает результат в сборку, validate_questions.py
приёмает его же — в игру попадает ровно то, что проверено.

Запуск: py game/build_person_questions.py  — сводка по книгам (без записи файлов).
"""
import glob
import json
import logging
import os
import re

LOG = logging.getLogger('build_person_questions')

HERE = os.path.dirname(os.path.abspath(__file__))
PERSONS_DIR = os.path.join(HERE, 'data', 'persons')
TEXTBOOKS_PATH = os.path.join(HERE, 'data', 'textbooks.json')

# Механика вопроса (спецификация заказчика): ровно 4 варианта-имени — 1 верный и 3 дистрактора
OPTIONS = 4
DISTRACTORS = OPTIONS - 1
# Окно эпохи дистракторов: ± лет к годам жизни правильного лица (требование методиста)
EPOCH_WINDOW = 50
# Максимум очков за раунд «персона»: верный ответ — 1000, неверный — 0
PERSON_MAX_POINTS = 1000
# Статус записи реестра, допущенной методистом к публикации
STATUS_VERIFIED = 'verified'
# Поля записи реестра (формат заказчика) и ключи цитат
PERSON_FIELDS = ('id', 'name', 'born_year', 'died_year', 'born_place', 'died_place',
                 'paragraph', 'quotes')
QUOTE_KEYS = ('born_year', 'died_year', 'born_place', 'died_place')
# Позиция, которой нет в параграфе, — из статьи энциклопедии (только место, не год):
# в записи поле encyclopedia = {позиция: {url, quote, context}}, где context — абзац
# сохранённой статьи, в котором цитата стоит дословно
ENCYCLOPEDIA_FIELDS = ('url', 'quote', 'context')
ENCYCLOPEDIA_URL_RE = re.compile(r'^https://history\.ru/encyclopedia/[a-z0-9-]+/?$')
# Пол персоны: подписи карточки «Родился / Родилась»; в записи поле необязательно
SEX_VALUES = ('m', 'f')
# Идентификатор записи: имя файла реестра + хвост из цифр и дефисов (ir10-p07-pers-01)
ID_RE = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')

# Периоды учебников — период жизни персоны должен пересекаться с периодом книги
# (год рождения не позже конца периода, год смерти не раньше его начала).
# Границы — по названиям и оглавлениям учебников (history.ru/teacher).
BOOK_PERIODS = {
    'ir6': (800, 1533),     # IX — первая треть XVI в.
    'ir7': (1533, 1700),    # 1533 — конец XVII в.
    'ir8': (1676, 1825),    # конец XVII — первая четверть XIX в.
    'ir9': (1800, 1917),    # XIX — начало XX в.
    'ir10': (1900, 1945),   # начало XX в. — 1945 г. (§ 1—40)
    'ir11': (1945, 2026),   # 1945 г. — начало XXI в.
    'spo1': (1914, 1945),   # 1914 — 1945 гг.
    'spo2': (1945, 2026),   # 1945 г. — начало XXI в.
}


def load_textbooks(textbooks_path=TEXTBOOKS_PATH):
    """Реестр учебников: id книги → запись (id, grade, title, slug, paragraph_count)."""
    with open(textbooks_path, encoding='utf-8') as f:
        return {b['id']: b for b in json.load(f)}


def positions(person):
    """Кортеж 4 позиций персоны — признак различимости двух лиц одной книги."""
    return person['born_year'], person['died_year'], person['born_place'], person['died_place']


class PersonRegistry:
    """Реестр персон: чтение data/persons/<book>.json и доступ к записям по книгам."""

    def __init__(self, persons_dir=PERSONS_DIR, textbooks_path=TEXTBOOKS_PATH):
        self._dir = persons_dir
        self._textbooks = load_textbooks(textbooks_path)
        self._books = {}                 # id книги → список записей
        self._extra_files = []           # JSON-файлы папки, не соответствующие учебникам

    @property
    def dir(self):
        """Папка реестра."""
        return self._dir

    @property
    def textbooks(self):
        """Реестр учебников: id книги → запись."""
        return dict(self._textbooks)

    @property
    def books(self):
        """Копия словаря «id книги → записи» (включая отклонённые)."""
        return {book: list(recs) for book, recs in self._books.items()}

    @property
    def extra_files(self):
        """JSON-файлы папки реестра, имя которых не совпадает с id учебника."""
        return list(self._extra_files)

    @classmethod
    def from_dict(cls, data, textbooks=None):
        """Реестр из готового словаря «id книги → записи» (самопроверка валидатора);
        textbooks — уже загруженный реестр учебников, иначе читается из TEXTBOOKS_PATH."""
        registry = cls(persons_dir=None, textbooks_path=TEXTBOOKS_PATH)
        if textbooks is not None:
            registry._textbooks = dict(textbooks)
        registry._books = {book: list(recs or []) for book, recs in data.items()}
        return registry

    def load(self):
        """Читает файлы реестра по реестру учебников; отсутствующий файл = пустая книга."""
        self._books, self._extra_files = {}, []
        for book in self._textbooks:
            path = os.path.join(self._dir, book + '.json')
            if os.path.exists(path):
                with open(path, encoding='utf-8') as f:
                    recs = json.load(f)
                if not isinstance(recs, list):
                    raise ValueError(f'реестр {book}.json: ожидался список записей')
            else:
                recs = []
                LOG.info('файл реестра отсутствует (персон нет): %s', path)
            self._books[book] = recs
            LOG.info('%s: записей в реестре — %d, допущено — %d',
                     book, len(recs), len(self.verified(book)))
        for path in sorted(glob.glob(os.path.join(self._dir, '*.json'))):
            if os.path.splitext(os.path.basename(path))[0] not in self._textbooks:
                self._extra_files.append(os.path.basename(path))
        return self

    def raw(self, book):
        """Все записи книги (включая отклонённые)."""
        return list(self._books.get(book, []))

    def verified(self, book):
        """Записи книги со статусом verified — только они попадают в игру."""
        return [r for r in self._books.get(book, [])
                if isinstance(r, dict) and r.get('status') == STATUS_VERIFIED]


class PersonQuestionBuilder:
    """Строит вопросы «Персона»: лицо + 4 позиции и 3 ближайших по эпохе дистрактора той же книги."""

    def __init__(self, registry):
        self._registry = registry
        self._textbooks = registry.textbooks
        self._relaxed = []               # (id персоны, [имена дистракторов вне окна эпохи])

    @property
    def registry(self):
        """Реестр, из которого строятся вопросы."""
        return self._registry

    @property
    def relaxed(self):
        """Вопросы, где дистракторов в окне эпохи не хватило и окно расширялось."""
        return list(self._relaxed)

    @staticmethod
    def epoch_distance(a, b):
        """Близость эпох: наибольшее из расхождений годов рождения и смерти."""
        return max(abs(a['born_year'] - b['born_year']), abs(a['died_year'] - b['died_year']))

    def _sort_key(self, person, base):
        """Сначала ближе по эпохе, затем ближе по году рождения, затем по имени."""
        return (self.epoch_distance(person, base),
                abs(person['born_year'] - base['born_year']), person['name'])

    def distractors(self, person, pool):
        """Три дистрактора той же книги: ближайшие в окне ±EPOCH_WINDOW; при нехватке —
        ближайшие за его пределами (такой вопрос попадает в self.relaxed)."""
        own = positions(person)
        # лицо с теми же 4 позициями не годится: вопрос стал бы двусмысленным
        candidates = [p for p in pool if p['id'] != person['id'] and positions(p) != own]
        candidates.sort(key=lambda p: self._sort_key(p, person))
        near = [p for p in candidates if self.epoch_distance(p, person) <= EPOCH_WINDOW]
        far = [p for p in candidates if self.epoch_distance(p, person) > EPOCH_WINDOW]
        picked = near[:DISTRACTORS]
        if len(picked) < DISTRACTORS:
            picked += far[:DISTRACTORS - len(picked)]
            self._relaxed.append((person['id'], [p['name'] for p in picked[len(near):]]))
        return picked

    @staticmethod
    def encyclopedia_links(person):
        """Позиции записи, взятые из энциклопедии: {позиция: ссылка на статью}."""
        return {k: item['url'] for k, item in person.get('encyclopedia', {}).items()}

    @classmethod
    def position_quote(cls, person, key):
        """Цитата позиции: из параграфа учебника либо из статьи энциклопедии."""
        article = person.get('encyclopedia', {})
        return article[key]['quote'] if key in article else person['quotes'][key]

    @classmethod
    def source_fact(cls, person):
        """Короткое основание вопроса: годы и места, параграф; отмечены позиции из энциклопедии."""
        para = person['paragraph']
        fact = (f"род. {person['born_year']} ({person['born_place']}) — "
                f"ум. {person['died_year']} ({person['died_place']}) (§ {para['num']})")
        from_article = [k for k in QUOTE_KEYS if k in person.get('encyclopedia', {})]
        if from_article:
            what = ', '.join('место рождения' if k == 'born_place' else 'место смерти'
                             for k in from_article)
            fact += f'; {what} — энциклопедия history.ru'
        return fact

    def build_question(self, book, person, pool):
        """Вопрос по одной персоне: opts[0] — верное имя (ok = 0), далее дистракторы."""
        para = person['paragraph']
        return {
            'id': person['id'],
            'type': 'person',
            'book': book,
            'grade': self._textbooks[book]['grade'],
            'title': person['name'],
            'name': person['name'],
            'born_year': person['born_year'],
            'died_year': person['died_year'],
            'born_place': person['born_place'],
            'died_place': person['died_place'],
            'opts': [person['name']] + [p['name'] for p in self.distractors(person, pool)],
            'ok': 0,
            'paragraph': {k: para[k] for k in ('num', 'title', 'url')},
            'source': {
                'fact': self.source_fact(person),
                'quotes': {k: self.position_quote(person, k) for k in QUOTE_KEYS},
            },
            'encyclopedia': self.encyclopedia_links(person),
            'sex': person.get('sex', 'm'),
            'status': STATUS_VERIFIED,
        }

    def build(self):
        """Вопросы по всем книгам (пустой список, если допущенных персон нет)."""
        questions = []
        self._relaxed = []
        for book in self._textbooks:
            pool = self._registry.verified(book)
            if len(pool) < OPTIONS:
                if pool:
                    LOG.warning('%s: допущено %d персон — для вопроса нужно не менее %d; '
                                'вопросы не генерируются', book, len(pool), OPTIONS)
                continue
            for person in sorted(pool, key=lambda p: p['name']):
                questions.append(self.build_question(book, person, pool))
            LOG.info('%s: вопросов «Персона» — %d', book, len(pool))
        return questions


def main():
    """Сводка по книгам: записи реестра, допущенные персоны, вопросы (без записи файлов)."""
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    registry = PersonRegistry().load()
    builder = PersonQuestionBuilder(registry)
    questions = builder.build()
    print(f'Вопросов «Персона»: {len(questions)}')
    for book in registry.textbooks:
        print(f"  {book}: записей {len(registry.raw(book))}, допущено {len(registry.verified(book))}, "
              f"вопросов {sum(1 for q in questions if q['book'] == book)}")
    for pid, names in builder.relaxed:
        print(f'  ~ {pid}: дистракторы вне окна ±{EPOCH_WINDOW} лет: {", ".join(names)}')
    if registry.extra_files:
        print('Лишние файлы в папке реестра: ' + ', '.join(registry.extra_files))


if __name__ == '__main__':
    main()
