# -*- coding: utf-8 -*-
# Отчёт по покрытию: «параграф → количество вопросов» по всем учебникам линейки.
# Учитываются и вопросы категории «Персона» (строятся из data/persons тем же генератором, что и для сборки).
# Запуск: python coverage_report.py [файл отчёта]  → печатает сводку и пишет Отчёт_покрытие.md
# (по умолчанию — game/Отчёт_покрытие.md; путь можно задать, чтобы не трогать штатный отчёт)
import json, os, sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)   # соседний модуль доступен и при запуске с py -I
from build_person_questions import PersonQuestionBuilder, PersonRegistry

books = json.load(open(os.path.join(HERE, 'data', 'textbooks.json'), encoding='utf-8'))

# реестр персон: сколько лиц с 4 позициями допущено по каждой книге (вопрос строится только
# при наличии не менее 4 допущенных персон в книге)
registry = PersonRegistry().load()
approved = {b['id']: len(registry.verified(b['id'])) for b in books}

# вопросы по (book, num §): события из data/questions, персоны — из реестра data/persons;
# у вопросов новых волн, ещё не нормализованных валидатором, № § берётся из оглавления по слагу
num_by_slug = {(b['id'], p['slug']): p['num'] for b in books
               for p in json.load(open(os.path.join(HERE, 'data', 'paragraphs', b['id'] + '.json'), encoding='utf-8'))}
qcount, pcount = Counter(), Counter()
qfiles = sorted(f for f in os.listdir(os.path.join(HERE, 'data', 'questions')) if f.endswith('.json'))
for f in qfiles:
    for q in json.load(open(os.path.join(HERE, 'data', 'questions', f), encoding='utf-8')):
        para = q['paragraph']
        qcount[(q['book'], para.get('num') or num_by_slug.get((q['book'], para.get('slug'))))] += 1
person_questions = PersonQuestionBuilder(PersonRegistry().load()).build()
for q in person_questions:
    pcount[(q['book'], q['paragraph']['num'])] += 1
total_q, total_p = sum(qcount.values()), len(person_questions)

lines = [
    '# Отчёт по покрытию базы вопросов',
    '',
    'Учебники «История России» (РВИО) на history.ru/teacher. '
    f'Всего параграфов: {sum(b["paragraph_count"] for b in books)}. Всего вопросов: {total_q + total_p} '
    f'(события: {total_q}, персон: {total_p}; в реестре персон с 4 позициями: {sum(approved.values())}).',
    '',
    '## Сводка по книгам',
    '',
    '| Класс | Учебник | Параграфов | Покрыто | Покрытие | Вопросов | Вопросов «Персона» | Персон в реестре |',
    '|---|---|---|---|---|---|---|---|',
]
grand = {'paras': 0, 'cov': 0}
for b in books:
    paras = json.load(open(os.path.join(HERE, 'data', 'paragraphs', b['id'] + '.json'), encoding='utf-8'))
    cov = sum(1 for p in paras if qcount[(b['id'], p['num'])] + pcount[(b['id'], p['num'])] > 0)
    grand['paras'] += len(paras); grand['cov'] += cov
    pct = round(cov / len(paras) * 100)
    np_ = sum(pcount[(b['id'], p['num'])] for p in paras)
    lines.append(f"| {b['grade']} | {b['title']} | {len(paras)} | {cov} | {pct}% | "
                 f"{sum(qcount[(b['id'], p['num'])] for p in paras)} | {np_ or '—'} | {approved[b['id']] or '—'} |")

lines += ['', 'Итого покрыто параграфов: '
          f"{grand['cov']} из {grand['paras']} ({round(grand['cov'] / grand['paras'] * 100)}%).", '']

for b in books:
    paras = json.load(open(os.path.join(HERE, 'data', 'paragraphs', b['id'] + '.json'), encoding='utf-8'))
    grade = b['grade']
    grade_lbl = f"«История России», {grade} класс" if grade != 'СПО' else f"«История России» (СПО), {b['title'].split('.')[-1].strip()}"
    lines += [f"## {grade_lbl}", '', f"Источник: https://history.ru/teacher/{b['slug']}", '',
              '| § | Параграф | Вопросов | Персон |',
              '|---|---|---|---|']
    for p in paras:
        n, k = qcount[(b['id'], p['num'])], pcount[(b['id'], p['num'])]
        mark = '✅' if n + k else '⬜'
        title = p['title'].replace('|', '/')
        lines.append(f"| § {p['num']} | {mark} [{title}]({p['url']}) | {n} | {k or '—'} |")
    uncovered = [p for p in paras if qcount[(b['id'], p['num'])] + pcount[(b['id'], p['num'])] == 0]
    if uncovered:
        lines += ['', f"**Белые пятна ({len(uncovered)}):** " +
                  ', '.join(f"§ {p['num']} «{p['title']}»" for p in uncovered) + '.', '']

out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'Отчёт_покрытие.md')
open(out, 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
print(f'Отчёт: {out}')
print(f'Параграфов: {grand["paras"]}, покрыто: {grand["cov"]} ({round(grand["cov"]/grand["paras"]*100)}%), '
      f'вопросов: {total_q + total_p} (события: {total_q}, персоны: {total_p})')
for b in books:
    paras = json.load(open(os.path.join(HERE, 'data', 'paragraphs', b['id'] + '.json'), encoding='utf-8'))
    cov = sum(1 for p in paras if qcount[(b['id'], p['num'])] + pcount[(b['id'], p['num'])] > 0)
    qs = sum(qcount[(b['id'], p['num'])] for p in paras)
    ps = sum(pcount[(b['id'], p['num'])] for p in paras)
    print(f"  {b['id']} ({b['grade']}): {cov}/{len(paras)} параграфов, {qs} вопросов, "
          f"вопросов «Персона»: {ps}, персон в реестре: {approved[b['id']]}")
