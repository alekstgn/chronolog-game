# -*- coding: utf-8 -*-
# Этап 0: парсер оглавлений учебников «История России» с history.ru/teacher.
# Собирает data/textbooks.json и data/paragraphs/<book>.json (номер §, название, слаг).
# Класс определяется по заголовку страницы учебника; строка оглавления парсится
# атомарно (слаг + номер + название из одного <a class="scroll-margin-title">).
import json, os, re, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}

def fetch(slug):
    """Загрузка страницы с ретраями: history.ru рвёт соединения при частых запросах."""
    last = None
    for attempt in range(6):
        try:
            req = urllib.request.Request(f'https://history.ru/teacher/{slug}', headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode('utf-8', 'replace')
        except Exception as e:
            last = e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f'не удалось загрузить {slug}: {last}')

BOOK_SLUGS = [
    'istoriya-rossii-ix-pervoy-treti-xvi-v',
    'istoriya-rossii-v-1533-konce-xvii-v',
    'istoriya-rossii-konca-xvii-pervoy-chetverti-xix-v',
    'istoriya-rossii-xix-nachala-xx-vv',
    'istoriya-rossii-2',
    'istoriya-rossii',
    'istoriya-rossii-1914-1945-gody',
    'istoriya-rossii-1945-god-nachalo-xxi-veka',
]

ROW = re.compile(
    r'href="/teacher/(?P<book>[a-z0-9-]+)/(?P<slug>[a-z0-9-]+)" class="scroll-margin-title group">'
    r'.{0,600}?<span>§</span>\s*<span class="w-12">\s*(?P<num>[0-9\-–\. ]+?)\s*</span>'
    r'.{0,400}?text-\[#1F1F1F\]">(?P<title>[^<]+)</div>', re.S)


def detect_grade(page_title):
    if 'СПО' in page_title:
        return 'СПО'
    m = re.search(r'(\d+)\s*класс', page_title)
    return int(m.group(1)) if m else None

def main():
    books, seen_ids = [], {}
    os.makedirs(os.path.join(HERE, 'data', 'paragraphs'), exist_ok=True)
    for slug in BOOK_SLUGS:
        html = fetch(slug)
        page_title = re.search(r'<title>([^<]*)</title>', html).group(1)
        page_title = page_title.split('|')[0].replace('История РФ:', '').strip()
        grade = detect_grade(page_title)
        book_id = f'spo{sum(1 for b in books if b["grade"] == "СПО") + 1}' if grade == 'СПО' else f'ir{grade}'
        assert book_id not in seen_ids, f'дубль book_id {book_id}'
        seen_ids[book_id] = True

        paras = []
        for m in ROW.finditer(html):
            if m.group('book') != slug or 'dopolnitelnye-materialy' in m.group('slug'):
                continue
            paras.append({
                'num': m.group('num').strip().rstrip('.').strip(),
                'title': m.group('title').strip(),
                'slug': m.group('slug'),
                'url': f'https://history.ru/teacher/{slug}/{m.group("slug")}',
            })
        book = {'id': book_id, 'grade': grade, 'title': page_title, 'slug': slug,
                'paragraph_count': len(paras)}
        books.append(book)
        with open(os.path.join(HERE, 'data', 'paragraphs', f'{book_id}.json'), 'w', encoding='utf-8') as f:
            json.dump(paras, f, ensure_ascii=False, indent=1)
        print(f'{book_id} ({grade}): {len(paras)} параграфов | {page_title}')
    with open(os.path.join(HERE, 'data', 'textbooks.json'), 'w', encoding='utf-8') as f:
        json.dump(books, f, ensure_ascii=False, indent=1)
    print('OK: data/textbooks.json + data/paragraphs/*.json')

if __name__ == '__main__':
    main()
