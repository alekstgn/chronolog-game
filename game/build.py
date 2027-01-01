# -*- coding: utf-8 -*-
"""Сборка игры: Leaflet, реестр учебников, база вопросов (события + «Персона») и карта (base64)
в один файл. Перед сборкой запускать parse_books.py (оглавления) и validate_questions.py
(приёмка базы).
Ключ Яндекс Tiles API подставляется в плейсхолдер __YANDEX_KEY__ из game/yandex_key.txt
(в git не хранится) или переменной окружения YANDEX_KEY; без ключа игра работает на
встроенной офлайн-карте.
Аргументы (по умолчанию — штатные пути): --template <шаблон>  --out <собранный файл>
--persons <папка реестра персон>."""
import argparse, base64, glob, json, os, sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)   # соседний модуль доступен и при запуске с py -I
from build_person_questions import PERSONS_DIR, PersonQuestionBuilder, PersonRegistry


def parse_args():
    """Пути сборки; без аргументов — шаблон, собранный файл и реестр персон в game/.
    --questions <файл> — собрать игру на одном JSON-массиве вопросов (light-версия);
    без него берётся вся база data/questions/*.json."""
    ap = argparse.ArgumentParser(description='Сборка игры «Хронолог» в один самодостаточный файл')
    ap.add_argument('--template', default=os.path.join(here, '_template.html'), help='шаблон игры')
    ap.add_argument('--out', default=os.path.join(here, 'Хронолог_прототип.html'), help='собранный файл')
    ap.add_argument('--persons', default=PERSONS_DIR, help='папка реестра персон')
    ap.add_argument('--questions', default=None,
                    help='JSON-файл с массивом вопросов (light-версия); по умолчанию — вся база')
    ap.add_argument('--no-persons', action='store_true',
                    help='не включать вопросы «Персона» (для light-версии)')
    return ap.parse_args()


args = parse_args()
rus = json.load(open(os.path.join(here, "russia_map_data.json"), encoding="utf-8"))
books = json.load(open(os.path.join(here, "data", "textbooks.json"), encoding="utf-8"))

# база вопросов: все книги из data/questions/*.json (или один файл из --questions)
questions = []
if args.questions:
    questions = json.load(open(args.questions, encoding="utf-8"))
else:
    for qf in sorted(glob.glob(os.path.join(here, "data", "questions", "*.json"))):
        questions.extend(json.load(open(qf, encoding="utf-8")))

# вопросы «Персона»: генерируются из реестра персон (правильное лицо + 3 дистрактора той же книги);
# в light-версии (--no-persons) не включаются — там ровно заданный массив событий
person_questions = [] if args.no_persons \
    else PersonQuestionBuilder(PersonRegistry(persons_dir=args.persons).load()).build()

# карта встраивается как data URI (офлайн-фолбэк, когда тайлы недоступны)
img_path = os.path.join(here, rus["src"])
if os.path.exists(img_path):
    b64 = base64.b64encode(open(img_path, "rb").read()).decode()
    rus["src"] = "data:image/jpeg;base64," + b64

# обложки учебников «История России» (history.ru) — фон игры
cover_order = ["ir_ix_xvi", "ir_1533_xvii", "ir_xvii_xix", "ir_xix_xx",
               "ir_generic_1", "ir_generic_2", "ir_1914_1945", "ir_1945_xxi"]
covers = []
for name in cover_order:
    p = os.path.join(here, "covers", name + ".webp")
    b64 = base64.b64encode(open(p, "rb").read()).decode()
    covers.append("data:image/webp;base64," + b64)

# картины-вопросы (game/paintings) — встраиваются как data URI; ключ = имя файла без расширения
painting_mimes = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
paintings = {}
for p in sorted(glob.glob(os.path.join(here, "paintings", "*"))):
    ext = os.path.splitext(p)[1].lower()
    if ext not in painting_mimes:
        continue
    b64 = base64.b64encode(open(p, "rb").read()).decode()
    paintings[os.path.splitext(os.path.basename(p))[0]] = "data:" + painting_mimes[ext] + ";base64," + b64

s = open(args.template, encoding="utf-8").read()

ph_rus = "const RUS = /*__RUS__*/;"
assert ph_rus in s, "плейсхолдер RUS не найден"
s = s.replace(ph_rus, "const RUS = " + json.dumps(rus, ensure_ascii=False) + ";")
ph_books = "const BOOKS = /*__BOOKS__*/;"
assert ph_books in s, "плейсхолдер BOOKS не найден"
s = s.replace(ph_books, "const BOOKS = " + json.dumps(books, ensure_ascii=False) + ";")
ph_q = "const QUESTIONS = /*__QUESTIONS__*/;"
assert ph_q in s, "плейсхолдер QUESTIONS не найден"
s = s.replace(ph_q, "const QUESTIONS = " + json.dumps(questions, ensure_ascii=False) + ";")
ph_pq = "/*__PERSON_QUESTIONS__*/[]"
if ph_pq in s:
    s = s.replace(ph_pq, json.dumps(person_questions, ensure_ascii=False))
elif person_questions:
    # персон не во что встроить: молча терять их нельзя — шаблон без плейсхолдера PERSONQ
    raise SystemExit("в шаблоне нет плейсхолдера /*__PERSON_QUESTIONS__*/ — вопросы «Персона» не встроены")
ph_cov = "const COVERS = /*__COVERS__*/;"
assert ph_cov in s, "плейсхолдер COVERS не найден"
s = s.replace(ph_cov, "const COVERS = " + json.dumps(covers) + ";")
ph_pnt = "const PAINTINGS = /*__PAINTINGS__*/;"
assert ph_pnt in s, "плейсхолдер PAINTINGS не найден"
s = s.replace(ph_pnt, "const PAINTINGS = " + json.dumps(paintings, ensure_ascii=False) + ";")

# Leaflet встраивается целиком (движок карты работает офлайн; тайлы — при наличии сети)
css = open(os.path.join(here, "vendor", "leaflet.css"), encoding="utf-8").read()
js = open(os.path.join(here, "vendor", "leaflet.js"), encoding="utf-8").read()
assert "/*__LEAFLET_CSS__*/" in s and "/*__LEAFLET_JS__*/" in s, "плейсхолдеры Leaflet не найдены"
s = s.replace("/*__LEAFLET_CSS__*/", css)
s = s.replace("/*__LEAFLET_JS__*/", js)

# ключ Яндекс Tiles API: подставляется из game/yandex_key.txt (в git не хранится)
# или переменной окружения YANDEX_KEY; если ключа нет, плейсхолдер __YANDEX_KEY__
# остаётся в собранном файле — например, для подстановки секретом при деплое Pages
key = os.environ.get("YANDEX_KEY", "")
key_file = os.path.join(here, "yandex_key.txt")
if not key and os.path.exists(key_file):
    key = open(key_file, encoding="utf-8").read().strip()
assert "__YANDEX_KEY__" in s, "плейсхолдер YANDEX_KEY не найден"
if key:
    s = s.replace("__YANDEX_KEY__", key)

out = args.out
open(out, "w", encoding="utf-8").write(s)
key_state = "ключ подставлен" if key else "без ключа (офлайн-карта)"
print(f"built: {os.path.getsize(out) // 1024} KB | книг: {len(books)} | вопросов: {len(questions)} | персон: {len(person_questions)} | {key_state}")
