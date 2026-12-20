# Как внести изменение

Обсудите крупные изменения в issue. Для исправления ошибки создайте ветку от актуальной main в своём форке. Подготовьте Python 3.12 по [README](README.md#ручной-запуск). Включите локальную проверку до первого коммита.

```sh
git config core.hooksPath .githooks
.venv/bin/python -m pip install ruff==0.17.8 pip-audit==2.10.1
.venv/bin/python sync_skills.py
.venv/bin/python sync_skills.py --check
.venv/bin/ruff check --isolated --select E4,E7,E9,F,I *.py
.venv/bin/ruff format --isolated --check *.py
.venv/bin/python -m unittest -q
.venv/bin/pip-audit -r requirements.txt
```

Правьте навыки в .agents/skills. После синхронизации включите копии из .claude/skills в тот же PR. Устаревшие копии удалите вручную после проверки. Для нового публичного файла добавьте точный путь в .gitignore и guard.py. Добавляйте файлы в индекс по имени. Перед коммитом выполните `git diff --cached --check`, `python3 guard.py` и просмотрите `git diff --cached`. Используйте адрес GitHub noreply и только вымышленные примеры. Автоматическая проверка не распознаёт все ПД.

Для исправления расчёта приведите официальный источник, регион, период действия, пример до и после границы и тест на регрессию. Для XML укажите версию схемы. При изменениях федеральных правил проверьте совместимость с предыдущими периодами. Обновите CHANGELOG.md и описание ограничений. Дождитесь CI и ответьте на замечания. Вклад распространяется под MIT.
