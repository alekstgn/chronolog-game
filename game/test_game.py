# -*- coding: utf-8 -*-
"""Полный игровой тест «Хронолог»: событийные раунды + раунды «Персона»,
режимы «Случайный набор» и «Тест по параграфу», онлайн-карта (тайлы Яндекса)
+ офлайн-фолбэк (встроенная карта).

Запуск: py game/test_game.py [путь к собранному файлу]
(по умолчанию — game/Хронолог_прототип.html). Падает с ненулевым кодом при первом
несовпадении (assert) или JS-ошибке; скриншоты — в game/shots/."""
import logging
import os
import re
import sys

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'shots')
DEFAULT_HTML = os.path.join(HERE, 'Хронолог_прототип.html')
LOG = logging.getLogger('test_game')

EVENT_MAX, PERSON_MAX = 2000, 1000      # максимумы раунда: событие / персона
PERSON_PER_GAME = 2                     # не более стольких раундов «Персона» за игру
PERSON_PER_PARA = 1                     # раундов «Персона» в тесте по параграфу
ROUNDS = 5                              # раундов за игру
USAGE_KEY = 'chronolog_qusage_v1'       # счётчики показов (ротация вопросов и персон)
ENCYCLOPEDIA_URL = re.compile(r'^https://history\.ru/encyclopedia/[a-z0-9-]+/?$')   # статья энциклопедии
SHOTS = {'intro': 'r0_intro.png', 'start': 'r1_start.png', 'map': 'r2_map_russia.png',
         'zoom': 'r3_map_zoom.png', 'year': 'r4_year_keyboard.png', 'reveal': 'r5_reveal.png',
         'final': 'r6_final.png', 'lb': 'r7_lb.png', 'offline': 'r9_offline_raster.png',
         'person': 'p1_person_card.png', 'person_ok': 'p2_person_reveal_ok.png',
         'person_wrong': 'p3_person_reveal_wrong.png', 'person_mobile': 'p4_person_mobile.png',
         'person_mobile_reveal': 'p5_person_mobile_reveal.png',
         'para_list': 't1_para_list.png', 'para_round': 't2_para_round.png',
         'para_final': 't3_para_final.png', 'para_mobile': 't4_para_mobile.png'}
PARA_ROW = re.compile(r'§ (\S+) «(.*)» · (.+)$')   # строка списка параграфов


def form(n):
    """Форма слова по числу: 0 — один (вопрос), 1 — два-четыре (вопроса), 2 — остальные (вопросов)."""
    if n % 10 == 1 and n % 100 != 11:
        return 0
    return 1 if 2 <= n % 10 <= 4 and (n % 100 < 10 or n % 100 >= 20) else 2


def count_word(n):
    """«вопрос», «вопроса», «вопросов»."""
    return ['вопрос', 'вопроса', 'вопросов'][form(n)]


def person_word(n):
    """«персона», «персоны», «персон»."""
    return ['персона', 'персоны', 'персон'][form(n)]


def label_of_grade(grade):
    """Класс → подпись чипа: '8' → «8 класс», 'СПО' → «СПО»."""
    return grade if grade == 'СПО' else f'{grade} класс'


def para_key(num):
    """Первое число номера параграфа: «5-6» → 5 — так список сортирует параграфы."""
    return int(re.search(r'\d+', num).group())


def grade_of_label(label):
    """Подпись чипа → класс: «10 класс» → '10', «СПО» → 'СПО', «Все классы» → None."""
    if label == 'Все классы':
        return None
    return 'СПО' if label == 'СПО' else label.split()[0]


def person_source_note(encyclopedia):
    """Ожидаемое пояснение после ответа «Персона»: годы жизни — из параграфа; места, которых
    в параграфе нет (позиции словаря encyclopedia вопроса), — из энциклопедии."""
    born, died = 'born_place' in encyclopedia, 'died_place' in encyclopedia
    if not born and not died:
        return 'Годы жизни, места рождения и смерти — из текста параграфа учебника.'
    what = 'места рождения и смерти' if born and died else ('место рождения' if born else 'место смерти')
    return f'Годы жизни — из текста параграфа учебника; {what} — из энциклопедии history.ru.'


class GamePage:
    """Страница игры: загрузка, ходы раундов, проверки. JS-ошибки собираются в js_errors."""

    def __init__(self, page, url):
        self.page = page
        self.url = url
        self.js_errors = []
        page.on('pageerror', lambda e: self.js_errors.append(str(e)[:300]))

    def shot(self, name):
        """Скриншот этапа в папку shots (папка создаётся при необходимости)."""
        os.makedirs(OUT, exist_ok=True)
        self.page.screenshot(path=os.path.join(OUT, SHOTS[name]))

    def open(self, mode):
        """Открывает игру и ждёт режима карты: 'tiles' — онлайн, 'raster' — офлайн-фолбэк."""
        self.page.goto(self.url)
        self.page.wait_for_function(f"MODE === '{mode}'", timeout=25000)
        return self.page.evaluate('MODE')

    def to_start(self):
        """Интро → экран выбора режима и класса («Случайный набор» выбран по умолчанию)."""
        self.page.click('text=Перейти к игре')
        self.page.wait_for_timeout(400)

    def begin(self):
        """«Начать игру» → состав сессии."""
        self.page.click('text=Начать игру')
        self.page.wait_for_timeout(800)
        return self.rounds()

    def start_random(self):
        """Интро → старт → «Начать игру»."""
        self.to_start()
        return self.begin()

    def rounds(self):
        """Состав сессии: тип, класс, книга, название (у персоны title = имя), картина."""
        return self.page.evaluate("""game.rounds.map(r => ({type: r.type === 'person' ? 'person' : 'event', grade: String(r.grade),
            book: r.book, title: r.title, painting: !!r.painting}))""")

    def force_person_round(self, person_id):
        """Детерминированный раунд: сессия из одного вопроса «Персона», счёт с нуля."""
        self.page.evaluate("""id => {
          startGame();
          game.rounds = [PERSONQ.find(q => q.id === id)];
          game.idx = 0; game.total = 0; game.results = [];
          document.getElementById('r-of').textContent = ' / 1';
          showRound();
        }""", person_id)

    def pick_answer(self, correct):
        """Выбирает вариант «кто»: верный (data-ok=1) или неверный (data-ok=0)."""
        self.page.evaluate(f"document.querySelector('.opt[data-ok=\"{1 if correct else 0}\"]').click()")

    def next(self):
        """«Следующий раунд» / «Итог игры»."""
        self.page.click('#b-next')
        self.page.wait_for_timeout(400)

    def set_mode(self, label):
        """Чип режима игры: «Случайный набор» или «Тест по параграфу»."""
        self.page.locator('#modes .gchip', has_text=label).first.click()
        self.page.wait_for_timeout(200)

    def set_grade(self, label):
        """Чип класса («8 класс», «СПО») или «Все классы»."""
        self.page.locator('#grades .gchip', has_text=label).first.click()
        self.page.wait_for_timeout(200)

    def to_start_screen(self):
        """С экрана раунда, итога или рейтинга — назад к старту без перезагрузки страницы."""
        self.page.evaluate("""() => {
          ['scr-round', 'scr-final', 'scr-lb'].forEach(id => document.getElementById(id).classList.add('hidden'));
          document.getElementById('scr-start').classList.remove('hidden');
        }""")

    def max_score(self):
        """Максимальный счёт за игру на стартовом экране, без пробелов ('9000')."""
        return self.page.evaluate("document.getElementById('max-score').textContent.replace(/\\s/g, '')")

    def para_expect(self, grade):
        """Ожидаемый список параграфов класса по сырым данным страницы — счёт ведёт сам тест,
        а не код игры. Возвращает список для сравнения с para_list() и словарь банка
        {(книга, номер): (вопросов, персон, название)}; подпись учебника ставится, когда под
        классом лежат несколько книг."""
        raw = self.page.evaluate("""g => BOOKS.flatMap(b => [...QUESTIONS, ...PERSONQ]
            .filter(q => String(q.grade) === g && q.book === b.id)
            .map(q => [b.title, b.id, q.paragraph.num, q.paragraph.title, q.type === 'person']))""", grade)
        titles, rows = {}, {}
        for title, book, num, name, is_person in raw:
            row = rows.setdefault((book, num), {'title': name, 'events': 0, 'persons': 0})
            row['persons' if is_person else 'events'] += 1
            titles.setdefault(book, title)
        books = list(dict.fromkeys(book for _, book, _, _, _ in raw))
        expected, bank, shown = [], {}, None
        for (book, num), row in sorted(rows.items(), key=lambda item: (books.index(item[0][0]), para_key(item[0][1]))):
            if len(books) > 1 and book != shown:
                shown = book
                expected.append(('book', re.sub(r'\s*СПО$', '', titles[book])))
            expected.append(('para', num, row['title'], para_stock(row['events'], row['persons'])))
            bank[book, num] = (row['events'], row['persons'], row['title'])
        return expected, bank

    def para_list(self):
        """Список параграфов со стартового экрана сверху вниз: ('book', учебник) или
        ('para', номер, название, запас)."""
        out = []
        for kind, text in self.page.eval_on_selector_all('#para-list > *', """els => els.map(e =>
            e.classList.contains('pbook') ? ['book', e.textContent] : ['para', e.textContent])"""):
            if kind == 'book':
                out.append(('book', text))
                continue
            match = PARA_ROW.match(text)
            assert match, f'строка списка параграфов не разбирается: {text!r}'
            out.append(('para', match.group(1), match.group(2), match.group(3)))
        return out

    def pick_para(self, num, title):
        """Клик по параграфу «§ num «title»» в списке."""
        self.page.locator('#para-list .pitem', has_text=f'§ {num} «{title}').first.click()
        self.page.wait_for_timeout(200)

    def start(self):
        """«Начать игру» в тесте по параграфу — кнопка должна быть активна."""
        assert not self.page.evaluate("document.getElementById('b-start').disabled"), '«Начать игру» заблокирована'
        return self.begin()

    def para_rounds(self):
        """Состав теста по параграфу: тип, учебник, номер параграфа, класс, id."""
        return self.page.evaluate("""game.rounds.map(r => ({type: r.type === 'person' ? 'person' : 'event',
            book: r.book, num: r.paragraph.num, grade: String(r.grade), id: r.id}))""")

    def show_person_round(self):
        """Доигрывает текущую сессию до раунда «Персона» без ответа: показанный раунд
        увеличивает счётчик ротации — так происходит и у игрока."""
        self.page.evaluate("""() => { while (game.rounds[game.idx].type !== 'person') showRound(game.idx++); }""")

    def para_with_persons(self, woman=False):
        """Режим «Тест по параграфу» и параграф с персонами: там, где их больше всего; при woman —
        параграф с единственной персоной-женщиной, если он есть. Возвращает словарь
        {label, grade, book, num, title, ids}."""
        found = self.page.evaluate("""woman => {
          const key = q => q.book + '|' + q.paragraph.num;
          const bank = {};
          for (const p of PERSONQ) (bank[key(p)] = bank[key(p)] || []).push(p.id);
          const keys = Object.keys(bank).sort((a, b) => bank[b].length - bank[a].length || a.localeCompare(b));
          const alone = woman && keys.find(k => bank[k].length === 1
            && PERSONQ.find(p => p.id === bank[k][0]).sex === 'f');
          const [book, num] = (alone || keys[0]).split('|');
          const one = PERSONQ.find(p => p.id === bank[alone || keys[0]][0]);
          return {grade: String(one.grade), book, num, title: one.paragraph.title, ids: bank[alone || keys[0]]};
        }""", woman)
        found['label'] = label_of_grade(found['grade'])
        self.set_mode('Тест по параграфу')
        self.set_grade(found['label'])
        self.pick_para(found['num'], found['title'])
        return found

    def play_event_round_mouse(self):
        """Событийный раунд «мышью» (регресс исходного теста): зум колесом, булавка кликом,
        год с клавиатуры, верный вариант, разбор с расстоянием. Возвращает строку очков за место."""
        page = self.page
        # крупная картина-вопрос уводит карту за первый экран — центрируем карту во вьюпорте
        # (координаты мыши — от вьюпорта)
        page.evaluate("document.getElementById('lmap').scrollIntoView({block:'center'})")
        page.wait_for_timeout(400)
        box = page.locator('#lmap').bounding_box()
        cx, cy = box['x'] + box['width'] * 0.55, box['y'] + box['height'] * 0.55
        page.mouse.move(cx, cy)
        for _ in range(3):
            page.mouse.wheel(0, -240)
            page.wait_for_timeout(250)
        page.wait_for_timeout(700)
        self.shot('zoom')
        # подводим карту к месту события и ставим булавку кликом чуть в стороне
        page.evaluate('LM.setView([game.rounds[game.idx].lat, game.rounds[game.idx].lng], 8)')
        page.wait_for_timeout(1200)
        x, y = page.evaluate("""(() => {
          const ev = game.rounds[game.idx];
          const pt = LM.latLngToContainerPoint([ev.lat + 0.06, ev.lng + 0.09]);
          const r = document.getElementById('lmap').getBoundingClientRect();
          return [r.left + pt.x, r.top + pt.y];
        })()""")
        page.mouse.click(x, y)
        page.wait_for_timeout(300)
        page.click('#b-map')
        year = page.evaluate('game.rounds[game.idx].year')
        page.fill('#yr-num', str(year))
        page.dispatch_event('#yr-num', 'change')
        page.wait_for_timeout(200)
        self.shot('year')
        page.click('text=Дальше: кто? →')
        self.pick_answer(True)
        page.click('#b-answer')
        page.wait_for_timeout(1200)
        self.shot('reveal')
        return page.evaluate("document.getElementById('rv-p-map').textContent")

    def play_event_round(self, correct=True):
        """Событийный раунд программно: булавка (тайлы — setGuessLL, офлайн — setPinPx),
        точный год, верный или неверный вариант, «Ответить», проверка повтора ответа."""
        page = self.page
        assert page.evaluate('game.stage') == 'map', 'событийный раунд должен начинаться с карты'
        assert page.is_visible('#st-map') and not page.is_visible('#st-who')
        page.evaluate("""(() => {
          const ev = game.rounds[game.idx];
          if (MODE === 'tiles') setGuessLL(ev.lat - 0.5, ev.lng - 0.7);
          else setPinPx(ev.px != null ? ev.px : VB.x + VB.w / 2, ev.py != null ? ev.py : VB.y + VB.h / 2);
        })()""")
        page.click('#b-map')
        year = page.evaluate('game.rounds[game.idx].year')
        page.fill('#yr-num', str(year))
        page.click('text=Дальше: кто? →')
        self.pick_answer(correct)
        page.click('#b-answer')
        page.wait_for_timeout(900)
        assert page.is_visible('#reveal') and page.is_visible('#st-map'), 'в разборе события показана карта'
        assert page.get_attribute('#rv-ref a', 'href') == page.evaluate('game.rounds[game.idx].paragraph.url')
        total = page.evaluate('game.total')
        page.evaluate('answer()')                     # повторный ответ в раунде заблокирован
        assert page.evaluate('game.total') == total, 'повторный ответ изменил счёт'

    def play_person_round(self, correct=True):
        """Раунд «Персона»: карточка ровно из 4 позиций (без имени; подписи — по полу персоны),
        4 имени-варианта той же книги, клик по верному/неверному, «Ответить», разбор (имя, recap,
        пояснение об источниках, ссылки — параграф и статьи энциклопедии)."""
        page = self.page
        ev = page.evaluate("""(() => {
          const r = game.rounds[game.idx];
          return {name: r.name, born_year: r.born_year, died_year: r.died_year, born_place: r.born_place,
                  died_place: r.died_place, book: r.book, opts: r.opts, url: r.paragraph.url,
                  num: r.paragraph.num, sex: r.sex, encyclopedia: r.encyclopedia || {}};
        })()""")
        born_label, died_label = ('Родилась', 'Умерла') if ev['sex'] == 'f' else ('Родился', 'Умер')
        assert page.evaluate('game.stage') == 'who', 'раунд «Персона» начинается сразу с выбора имени'
        assert not page.is_visible('#st-map') and not page.is_visible('#st-year'), 'в раунде «Персона» нет карты и года'
        assert page.is_visible('#st-who') and page.is_disabled('#b-answer'), '«Ответить» заблокирована до выбора'
        assert page.evaluate("document.getElementById('r-max').textContent.replace(/\\s/g, '')") == str(PERSON_MAX)
        # ровно 4 позиции в трёх строках: годы жизни, место рождения, место смерти — и никакого имени
        hints = page.inner_text('#ev-hints')
        for piece in ('Годы жизни', f"{ev['born_year']} — {ev['died_year']}",
                      f"{born_label}: {ev['born_place']}", f"{died_label}: {ev['died_place']}"):
            assert piece in hints, f'в карточке нет «{piece}»: {hints!r}'
        assert len(page.query_selector_all('#ev-hints li')) == 3, 'в карточке должно быть 3 строки (4 позиции)'
        visible = page.inner_text('#ev-text') + page.inner_text('#who-q')
        words = set(re.findall(r'\w+', visible.lower()))
        for part in [p for p in ev['name'].split() if len(p) >= 3]:
            assert part.lower() not in words, f'имя раскрыто в карточке или вопросе: «{part}» — {ev["name"]!r}: {visible!r}'
        # ровно 4 кнопки-имени, все — персоны той же книги (одно имя бывает в двух книгах:
        # Циолковский — и в 9, и в 10 классе — поэтому книга учитывается в поиске)
        labels = [t.strip() for t in page.eval_on_selector_all('.opt', 'els => els.map(e => e.textContent)')]
        assert len(labels) == 4 and sorted(labels) == sorted(ev['opts']), labels
        books = page.evaluate("""names => names.map(n => PERSONQ
            .filter(p => p.name === n && p.book === game.rounds[game.idx].book).map(p => p.book))""", labels)
        assert all(b == [ev['book']] for b in books), f'варианты не из одной книги: {books}'
        before = page.evaluate('game.total')
        self.pick_answer(correct)
        page.click('#b-answer')
        page.wait_for_timeout(500)
        assert page.is_visible('#reveal') and not page.is_visible('#st-who')
        assert not page.is_visible('#st-map'), 'после ответа карта не появляется'
        assert page.evaluate("document.getElementById('rv-who-p').textContent") == ev['name']
        assert page.evaluate("document.getElementById('rv-p-who-p').textContent") == f"+{PERSON_MAX if correct else 0}"
        assert page.evaluate('game.total') == before + (PERSON_MAX if correct else 0)
        recap = page.inner_text('#rv-row-person')
        for piece in (f"{ev['born_year']} — {ev['died_year']}", f"{ev['born_year']}, {ev['born_place']}",
                      f"{ev['died_year']}, {ev['died_place']}"):
            assert piece in recap, f'в разборе нет «{piece}»: {recap!r}'
        # подписи разбора показываются заглавными буквами (стиль .reveal .box .l)
        labels_shown = (page.inner_text('#rv-p-born-l').lower(), page.inner_text('#rv-p-died-l').lower())
        assert labels_shown == (born_label.lower(), died_label.lower()), 'подписи разбора не согласованы с полом персоны'
        # пояснение об источниках: годы — из параграфа, места — из параграфа или энциклопедии
        assert page.inner_text('#rv-expl') == person_source_note(ev['encyclopedia']), page.inner_text('#rv-expl')
        # ссылки: первой — параграф учебника, далее по одной на каждую статью энциклопедии
        links = page.eval_on_selector_all('#rv-ref a',
                                          'els => els.map(e => [e.getAttribute("href"), e.textContent, e.target, e.rel])')
        assert links and links[0][0] == ev['url'], 'первая ссылка ведёт не на параграф'
        assert f"§ {ev['num']}" in links[0][1], links[0][1]
        articles = list(dict.fromkeys(ev['encyclopedia'].values()))
        assert [href for href, _, _, _ in links[1:]] == articles, f'ссылки на статьи: {links}'
        for href, text, target, rel in links:
            assert target == '_blank' and rel == 'noopener', (href, target, rel)
            if href != ev['url']:
                assert text.startswith('Места — статья в энциклопедии') and ENCYCLOPEDIA_URL.match(href), (href, text)
        assert page.evaluate("document.getElementById('rv-ref').classList.contains('many')") == bool(articles), \
            'вид блока ссылок (одна таблетка / несколько) не соответствует числу ссылок'
        page.evaluate('answer()')                     # повторный ответ в раунде заблокирован
        assert page.evaluate('game.total') == before + (PERSON_MAX if correct else 0)
        return ev

    def final_state(self):
        """Итоговый экран: счёт = сумма раундов, звание — от процента суммы максимумов,
        строк таблицы по числу раундов, «Что повторить» — раунды меньше половины максимума."""
        state = self.page.evaluate("""(() => ({
          total: game.total,
          sum: game.results.reduce((s, r) => s + r.sum, 0),
          max: game.results.reduce((s, r) => s + r.max, 0),
          n: game.results.length,
          weakExpected: game.results.filter(r => r.sum < r.max / 2).length,
          shown: +document.getElementById('f-score').textContent.replace(/\\s/g, ''),
          rank: document.getElementById('f-rank').textContent,
          rows: document.querySelectorAll('#f-rows tr').length,
          weak: document.querySelectorAll('#f-weak .wrow').length}))""")
        assert state['total'] == state['sum'] == state['shown'], state
        assert state['rows'] == state['n'] and state['weak'] == state['weakExpected'], state
        pct = state['total'] / state['max'] * 100
        want = ('Академик наук' if pct >= 85 else 'Гвардеец' if pct >= 70 else 'Стрелец'
                if pct >= 55 else 'Летописец' if pct >= 40 else 'Юный архивариус')
        assert state['rank'] == 'Звание: ' + want, (state, want)
        return state

    def play_all(self, rounds, mouse_first):
        """Проигрывает сессию до итога: раунды — по их типу; возвращает состояние итога."""
        for i, r in enumerate(rounds):
            if r['type'] == 'person':
                self.play_person_round(correct=(i % 2 == 1))
            elif i == 0 and mouse_first:
                self.play_event_round_mouse()
            else:
                self.play_event_round(correct=(i % 2 == 0))
            self.next()
        return self.final_state()


def check_mix(rounds):
    """Инварианты сессии: ≤ PERSON_PER_GAME персон и не подряд, первый раунд — событийный
    (картина-вопрос), названия и имена не повторяются (дедупликация по title), всего ≤ 5."""
    types = [r['type'] for r in rounds]
    persons = [i for i, t in enumerate(types) if t == 'person']
    assert len(persons) <= PERSON_PER_GAME, f'персон больше {PERSON_PER_GAME}: {types}'
    assert 0 not in persons, f'первый раунд не должен быть «Персоной»: {types}'
    assert all(b - a > 1 for a, b in zip(persons, persons[1:])), f'два раунда «Персона» подряд: {types}'
    titles = [r['title'].casefold() for r in rounds]
    assert len(set(titles)) == len(titles), f'раунды дублируются: {titles}'
    assert 1 <= len(rounds) <= 5, types


def check_grade_sessions(label, sessions, grades_with):
    """Сессии под чипом класса: персоны приходят только из книг выбранного класса и ровно
    PERSON_PER_GAME за игру, если они там есть."""
    grade = grade_of_label(label)
    for rounds in sessions:
        check_mix(rounds)
        if grade:
            # первый раунд — картина-вопрос; если в пуле класса картин нет, демо-механика
            # берёт любую (существующее поведение) — его класс не проверяем
            others = rounds[1:] + (rounds[:1] if rounds[0]['grade'] == grade else [])
            assert all(r['grade'] == grade for r in others), f'под чипом «{label}» чужой класс: {rounds}'
        persons = sum(r['type'] == 'person' for r in rounds)
        want = PERSON_PER_GAME if (grade is None and grades_with) or (grade in grades_with) else 0
        assert persons == want, f'под чипом «{label}» персон {persons}, ожидалось {want}'


def check_para_rounds(rounds, para, grade, events, persons):
    """Инварианты теста по параграфу: все раунды — из выбранного параграфа (учебник и номер)
    того же класса, раундов ровно min(5, вопросы + персон), раундов «Персона» — сколько задано,
    и не первым."""
    book, num = para
    assert rounds and all((r['book'], r['num']) == para and r['grade'] == grade for r in rounds), \
        f'в тесте по параграфу {para} ({grade}) чужой раунд: {rounds}'
    ids = [r['id'] for r in rounds]
    assert len(set(ids)) == len(ids), f'в тесте по § {num} раунды повторяются: {rounds}'
    where = [i for i, r in enumerate(rounds) if r['type'] == 'person']
    assert len(where) == persons, f'в тесте по § {num} раундов «Персона» {len(where)}, ожидалось {persons}: {rounds}'
    assert 0 not in where, f'в тесте по § {num} первый раунд — «Персона»: {rounds}'
    assert len(rounds) == min(ROUNDS, events + persons), f'в тесте по § {num} {len(rounds)} раундов: {rounds}'


def para_stock(events, persons):
    """Ожидаемая строка запаса в списке параграфов: «5 вопросов + 1 персона»."""
    return f'{events} {count_word(events)}' + (f' + {persons} {person_word(persons)}' if persons else '')


def para_scenario(g, labels):
    """Режим «Тест по параграфу»: без класса параграфы не выбираются; список класса совпадает
    с базой (параграф — учебник и номер: под «СПО» два учебника с одинаковыми номерами; строка
    показывает запас вопросов и персон); тест — раунды только из выбранного параграфа, в параграфах
    с персонами один из раундов — «Персона» (наименее показанная персона, не первым), параграф
    без персон — только вопросы; тест с персоной проигрывается до итога."""
    g.to_start_screen()
    g.set_mode('Тест по параграфу')
    g.set_grade('Все классы')
    assert g.page.is_visible('#para-notice') and g.page.is_disabled('#b-start'), \
        'под «Все классы» тест по параграфу не должен запускаться'
    assert not g.page.query_selector_all('#para-list .pitem'), 'под «Все классы» список параграфов должен быть пуст'
    assert g.max_score() == '10000', 'до выбора параграфа максимальный счёт — без раундов «Персона»'
    # ротацию персон проверяем с чистыми счётчиками показов
    g.page.evaluate('localStorage.removeItem(USAGE_KEY)')

    richest = None          # (число персон, подпись чипа, (книга, номер)) — самый населённый параграф
    tested = with_persons = 0
    for label in (text for text in labels if text != 'Все классы'):
        grade = grade_of_label(label)
        g.set_grade(label)
        expected, bank = g.para_expect(grade)
        actual = g.para_list()
        if actual != expected:
            pos, got, want = next(((i, a, b) for i, (a, b) in enumerate(zip(actual, expected)) if a != b),
                                  (min(len(actual), len(expected)), None, None))
            raise AssertionError(f'список параграфов под «{label}» отличается (позиция {pos}): '
                                 f'в игре {got!r}, ожидалось {want!r}; строк {len(actual)} и {len(expected)}')
        # запуски в каждом классе: параграф без персон, параграф с персонами и первый
        # параграф-тёзка каждого учебника (один номер в двух учебниках класса) — тест каждого
        # берёт только его вопросы
        crowded = sorted((para for para, n in bank.items() if n[1]), key=lambda para: -bank[para][1])
        runs, done, twins = [], set(), {}
        for para in (next((p for p, n in bank.items() if not n[1]), None), crowded[0] if crowded else None):
            if para is not None:
                done.add(para)
                runs.append((para, PERSON_PER_PARA if bank[para][1] else 0))
        for para in bank:
            if para not in done and sum(other[1] == para[1] for other in bank) > 1:
                twins.setdefault(para[0], para)
        runs += [(para, PERSON_PER_PARA if bank[para][1] else 0) for para in twins.values()]
        for para, persons in runs:
            events = bank[para][0]
            total = min(ROUNDS, events + persons)
            # чистые счётчики показов: раунды сессии выбираются случайно из всего банка параграфа
            g.page.evaluate('localStorage.removeItem(USAGE_KEY)')
            g.pick_para(para[1], bank[para][2])
            assert g.max_score() == str((total - persons) * EVENT_MAX + persons * PERSON_MAX), \
                f'параграф {para} под «{label}»: максимальный счёт {g.max_score()}'
            g.start()
            check_para_rounds(g.para_rounds(), para, grade, events, persons)
            g.to_start_screen()
            tested += 1
            with_persons += bool(persons)
        if crowded and (richest is None or bank[crowded[0]][1] > richest[0]):
            richest = (bank[crowded[0]][1], label, crowded[0])
    LOG.info('тест по параграфу: списки параграфов по классам — OK; запусков %d (с персонами %d)',
             tested, with_persons)

    if richest:
        n, label, para = richest
        grade = grade_of_label(label)
        g.set_grade(label)
        events, _, title = g.para_expect(grade)[1][para]
        g.pick_para(para[1], title)
        shown = []
        for _ in range(n):
            g.start()
            rounds = g.para_rounds()
            check_para_rounds(rounds, para, grade, events, PERSON_PER_PARA)
            shown += [r['id'] for r in rounds if r['type'] == 'person']
            g.show_person_round()
            g.to_start_screen()
        assert len(set(shown)) == n, f'ротация: за {n} игр по параграфу {para} показаны {len(set(shown))} персон из {n}'
        LOG.info('ротация: в параграфе с %d персонами за %d игр показаны все — OK', n, n)

    if g.page.evaluate('PERSONQ.length'):
        found = g.para_with_persons(woman=True)
        grade, para = found['grade'], (found['book'], found['num'])
        events = g.para_expect(grade)[1][para][0]
        total = min(ROUNDS, events + PERSON_PER_PARA)
        assert g.max_score() == str((total - 1) * EVENT_MAX + PERSON_MAX), g.max_score()
        g.shot('para_list')
        g.start()                   # отдельная сессия — кадр раунда «Персона» внутри теста по параграфу
        g.show_person_round()
        g.shot('para_round')
        g.to_start_screen()
        rounds = g.start()
        detail = g.para_rounds()
        check_para_rounds(detail, para, grade, events, PERSON_PER_PARA)
        assert [r['id'] for r in detail if r['type'] == 'person'] == found['ids'], (detail, found)
        state = g.play_all(rounds, mouse_first=False)
        name = g.page.evaluate("id => PERSONQ.find(p => p.id === id).name", found['ids'][0])
        assert f'Персона · {name}' in g.page.inner_text('#f-rows'), g.page.inner_text('#f-rows')
        g.shot('para_final')
        LOG.info('тест по параграфу (%s, § %s «%s»): %s → счёт %s из %s, раунд «Персона» — %s',
                 found['label'], para[1], found['title'], [r['type'] for r in rounds], state['total'],
                 state['max'], name)
        g.to_start_screen()

    # как к началу сценария: «Случайный набор» под «Все классы»
    g.set_mode('Случайный набор')
    g.set_grade('Все классы')


def online_scenario(browser, url):
    """Онлайн (тайлы): смешанная сессия «Все классы» до итога, рейтинг, фильтрация по чипам
    классов, тест по параграфу, детерминированные раунды «Персона» (верный и неверный ответ),
    мобильная ширина."""
    g = GamePage(browser.new_context(viewport={'width': 1440, 'height': 900}).new_page(), url)
    mode = g.open('tiles')
    LOG.info('MAP MODE: %s | PROVIDER: %s', mode, g.page.evaluate('PROVIDER'))
    g.page.wait_for_timeout(800)
    g.shot('intro')
    g.to_start()
    g.shot('start')
    counts = g.page.evaluate("""({questions: QUESTIONS.length, persons: PERSONQ.length,
        shown: +document.getElementById('q-count').textContent.replace(/\\s/g, ''),
        max: document.getElementById('max-score').textContent.replace(/\\s/g, '')})""")
    assert counts['shown'] == counts['questions'] + counts['persons'], counts
    has_persons = counts['persons'] > 0
    assert counts['max'] == ('8000' if has_persons else '10000'), counts
    LOG.info('вопросов: %d, персон: %d, максимальный счёт за игру: %s',
             counts['questions'], counts['persons'], counts['max'])

    # 1. смешанная сессия «Все классы» — от карты до итога и рейтинга
    rounds = g.begin()
    g.shot('map')
    check_mix(rounds)
    assert rounds[0]['painting'], 'первый раунд — картина-вопрос (демо-механика)'
    state = g.play_all(rounds, mouse_first=True)
    LOG.info('сессия «Все классы»: %s → счёт %s из %s, %s',
             [r['type'] for r in rounds], state['total'], state['max'], state['rank'])
    g.shot('final')
    g.page.fill('#lb-name', 'Демо-игрок')
    g.page.click('text=В рейтинг →')
    g.page.wait_for_timeout(400)
    g.shot('lb')
    g.page.click('text=🏆 Рейтинг')
    g.page.wait_for_timeout(300)
    assert g.page.evaluate('game.total') == state['total']
    LOG.info('SCORE: %s', state['total'])

    # 2. чипы классов: числа на чипах — по всей базе (события + персоны); персона приходит
    # только из книг выбранного класса
    chips = g.page.eval_on_selector_all('#grades .gchip', 'els => els.map(e => e.textContent)')
    wanted = g.page.evaluate("""() => {
      const all = QUESTIONS.concat(PERSONQ), out = {};
      for (const g of ['all', ...new Set(all.map(q => String(q.grade)))])
        out[g] = all.filter(q => g === 'all' || String(q.grade) === g).length;
      return out; }""")
    shown = {}
    for text in chips:
        label, _, count = text.rpartition('·')
        shown[label.strip()] = int(count.strip())
    assert shown == {('Все классы' if g == 'all' else ('СПО' if g == 'СПО' else f'{g} класс')): n
                     for g, n in wanted.items()}, (shown, wanted)
    grades_with = sorted(set(g.page.evaluate('PERSONQ.map(q => String(q.grade))')))
    labels = [label.strip() for label in shown]
    for label in labels:
        g.page.evaluate("""() => {
          ['scr-round', 'scr-final', 'scr-lb'].forEach(id => document.getElementById(id).classList.add('hidden'));
          document.getElementById('scr-start').classList.remove('hidden');
        }""")
        g.page.locator('#grades .gchip', has_text=label).first.click()
        sessions = []
        for _ in range(25):
            g.page.evaluate('startGame()')
            sessions.append(g.rounds())
        check_grade_sessions(label, sessions, grades_with)
    LOG.info('чипы классов %s (классы с персонами: %s): фильтрация и микс — OK', labels, grades_with)

    # 2а. «Тест по параграфу»: список параграфов, состав теста, раунд «Персона» из параграфа
    para_scenario(g, labels)
    if not has_persons:
        LOG.warning('в сборке нет вопросов «Персона» — сценарий раунда «Персона» пропущен')
        assert not g.js_errors, g.js_errors
        g.page.close()
        return

    # 3. раунд «Персона» детерминированно: верный и неверный ответ, итог, «Что повторить»
    first = g.page.evaluate('PERSONQ[0]')
    for correct, shots in ((True, ('person', 'person_ok')), (False, ('person_wrong',))):
        g.force_person_round(first['id'])
        g.shot(shots[0])
        ev = g.play_person_round(correct)
        g.shot(shots[-1])
        g.next()
        state = g.final_state()
        assert state['total'] == (PERSON_MAX if correct else 0), state
        assert state['rank'] == 'Звание: ' + ('Академик наук' if correct else 'Юный архивариус'), state
        assert state['weak'] == (0 if correct else 1), state
        row = g.page.inner_text('#f-rows tr')
        assert 'Персона · ' + ev['name'] in row and '—' in row, row
        if not correct:
            assert g.page.get_attribute('#f-weak .wrow a', 'href') == ev['url'], '«Что повторить»: ссылка не на параграф'
            assert re.search(r'из 1\s000', g.page.inner_text('#f-weak .wrow span')), g.page.inner_text('#f-weak')
    LOG.info('раунд «Персона»: верный → +1000, неверный → +0, разбор и ссылка «Об этом» — OK')

    # 3а. подписи по полу и пояснение об источниках: женщина, персоны с двумя местами из
    # энциклопедии, с одним и без энциклопедии (отсутствающие в сборке случаи пропускаются)
    cases = [('женщина', "PERSONQ.find(q => q.sex === 'f')"),
             ('оба места из энциклопедии', "PERSONQ.find(q => Object.keys(q.encyclopedia || {}).length === 2)"),
             ('одно место из энциклопедии', "PERSONQ.find(q => Object.keys(q.encyclopedia || {}).length === 1)"),
             ('места из параграфа', "PERSONQ.find(q => Object.keys(q.encyclopedia || {}).length === 0)")]
    for what, script in cases:
        question = g.page.evaluate(script)
        if not question:
            LOG.warning('в сборке нет персоны (%s) — случай пропущен', what)
            continue
        g.force_person_round(question['id'])
        ev = g.play_person_round(True)
        LOG.info('раунд «Персона» (%s): %s — OK', what, ev['name'])

    # 4. мобильная ширина: карточка «Персона» без горизонтальной прокрутки — в разборе
    # с двумя ссылками (параграф и статья энциклопедии), если такая персона есть в сборке
    two = g.page.evaluate("PERSONQ.find(q => Object.keys(q.encyclopedia || {}).length === 2)") or first
    mobile = GamePage(browser.new_context(viewport={'width': 390, 'height': 844}).new_page(), url)
    mobile.open('tiles')
    mobile.force_person_round(two['id'])
    mobile.shot('person_mobile')
    assert mobile.page.evaluate('document.documentElement.scrollWidth') <= 390, 'горизонтальная прокрутка на мобильной ширине'
    mobile.play_person_round(True)
    mobile.shot('person_mobile_reveal')
    assert mobile.page.evaluate('document.documentElement.scrollWidth') <= 390, 'горизонтальная прокрутка в разборе'

    # 4а. мобильная ширина: список параграфов и выбранный параграф с персонами — без прокрутки вбок
    mobile.to_start_screen()
    mobile.set_mode('Тест по параграфу')
    mobile.set_grade(label_of_grade(str(two['grade'])))
    mobile.pick_para(two['paragraph']['num'], two['paragraph']['title'])
    mobile.shot('para_mobile')
    assert mobile.page.evaluate('document.documentElement.scrollWidth') <= 390, \
        'горизонтальная прокрутка в списке параграфов'
    assert not mobile.js_errors, mobile.js_errors
    mobile.page.close()
    assert not g.js_errors, g.js_errors
    g.page.close()


def offline_scenario(browser, url):
    """Офлайн-фолбэк (встроенная карта): смешанная сессия до итога, раунд «Персона» офлайн,
    тест по параграфу с раундом «Персона» — от выбора параграфа до итога."""
    g = GamePage(browser.new_context(viewport={'width': 1440, 'height': 900}, offline=True).new_page(), url)
    mode = g.open('raster')
    LOG.info('OFFLINE MODE: %s', mode)
    rounds = g.start_random()
    g.shot('offline')
    check_mix(rounds)
    state = g.play_all(rounds, mouse_first=False)
    LOG.info('офлайн-сессия: %s → счёт %s из %s', [r['type'] for r in rounds], state['total'], state['max'])
    if g.page.evaluate('PERSONQ.length'):
        g.force_person_round(g.page.evaluate('PERSONQ[0].id'))
        g.play_person_round(True)
        g.next()
        assert g.final_state()['total'] == PERSON_MAX
        LOG.info('раунд «Персона» офлайн — OK')
        g.to_start_screen()
        found = g.para_with_persons()
        para = (found['book'], found['num'])
        events = g.para_expect(found['grade'])[1][para][0]
        rounds = g.start()
        check_para_rounds(g.para_rounds(), para, found['grade'], events, PERSON_PER_PARA)
        state = g.play_all(rounds, mouse_first=False)
        LOG.info('тест по параграфу офлайн (%s, § %s «%s»): %s → счёт %s из %s',
                 found['label'], para[1], found['title'], [r['type'] for r in rounds], state['total'], state['max'])
    assert not g.js_errors, g.js_errors
    LOG.info('offline JS errors: нет')
    g.page.close()


def main():
    """Запуск: онлайн-сценарий, затем офлайн-фолбэк; код возврата 1 при ошибке."""
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    html = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_HTML
    url = 'file:///' + os.path.abspath(html).replace(os.sep, '/')
    os.makedirs(OUT, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            online_scenario(browser, url)
            offline_scenario(browser, url)
        finally:
            browser.close()
    LOG.info('OK: сценарии пройдены, JS-ошибок нет')


if __name__ == '__main__':
    main()
