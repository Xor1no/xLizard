# xLizard 2.4

Локальный статический анализатор метрик для C и C++ без runtime-зависимостей.
Считает сложность, размер и показатели качества, проверяет пороги и строит
автономный HTML-отчёт, SARIF для code scanning и baseline для поэтапного внедрения
контроля качества в CI.

Ветка 2.x — полная переработка ядра. Старые регулярные «метрики SourceMonitor»,
Jinja2-шаблон, Chart.js с CDN, Google Fonts и динамическая загрузка расширений
удалены. Пакет использует только стандартную библиотеку Python 3.10+.

## Quick start for GitHub Actions

```yaml
- uses: actions/checkout@v4
- uses: Xor1no/xLizard@v2.4.0
  with:
    paths: src include
    ccn: 15
    arguments: 4
    format: sarif
    output: xlizard.sarif
```

Upload `xlizard.sarif` with `github/codeql-action/upload-sarif` to show findings
in a pull request. Add `baseline: .xlizard-baseline.json` only after creating that
file with `xlizard --write-baseline`. The action runs directly from its checkout;
no `pip install` is needed.

![xLizard HTML report preview](https://raw.githubusercontent.com/Xor1no/xLizard/main/docs/report-preview.png)

## Установка

Из PyPI:

```bash
pip install --upgrade xlizard
```

Из исходников:

```bash
git clone https://github.com/Xor1no/xLizard.git
cd xLizard
git switch v2
pip install .
```

## Быстрый старт

```bash
# Текстовая таблица функций и предупреждения
xlizard .

# Автономный HTML-отчёт
xlizard --html -o report.html .

# Можно передавать как каталоги, так и отдельные файлы
xlizard --html -o report.html src include util.c

# XML, CSV, Checkstyle и SARIF для CI
xlizard --xml -o report.xml .
xlizard --csv -o report.csv .
xlizard --checkstyle -o report.checkstyle.xml .
xlizard --sarif -o report.sarif .

# Свои пороги
xlizard -C 15 -a 4 -L 80 -T nloc=60 -T pointer_operations=50 .

# Все ядра; исключения по маскам
xlizard -t 0 -x "*/tests/*" -x "*.generated.c" .

# Только предупреждения в формате GCC/Clang или Visual Studio
xlizard -w .
xlizard --warning-msvs .
```

Формат вывода определяется флагом `--html/--xml/--csv/--checkstyle/--sarif` либо
расширением `-o` (`.html`, `.xml`, `.csv`, `.checkstyle.xml`, `.sarif`, `.sarif.json`). Без `-o`
результат пишется в stdout. Файл создаётся атомарно; при ошибке записи
временный файл удаляется.

Коды возврата: `0` — успех; `1` — число нарушений порогов больше
`-i/--ignore_warnings`; `2` — ошибка аргументов, пути или ввода-вывода.
Отрицательное `-i` отключает ненулевой код из-за предупреждений.

## CI/CD

### Коды возврата и диагностики парсера

По умолчанию нарушения порогов завершают процесс с кодом `1`; `-i N` разрешает
N предупреждений, отрицательное значение отключает падение из-за них.
Диагностики парсера (незакрытая строка, комментарий или скобка, неожиданный
символ) всегда печатаются в stderr:

```text
xlizard: diagnostic: src/broken.c:1: unbalanced '{' near line 1
```

Они также попадают в SARIF (`xlizard.parser_diagnostic`, уровень `error`),
Checkstyle (`severity="error"`) и XML (`diagnostics/diagnostic`). Флаг `--strict`
делает любую диагностику фатальной для пайплайна: итоговый код возврата `2`.
Флаг действует и при `--write-baseline`. В обычном режиме диагностика не меняет
код возврата, но её нельзя потерять: stderr и машинные отчёты содержат её всегда.

### SARIF 2.1.0

```bash
xlizard --sarif -o xlizard.sarif -C 15 -a 4 src include
```

SARIF содержит драйвер `xLizard` с версией, правила `xlizard.<metric>` с описанием
и порогом по умолчанию, результаты с `level`, `ruleId`, файлом, строкой и
свойствами `metric/value/threshold/scope`. Пути к файлам внутри текущего рабочего
каталога записываются относительными с `/`. Формат не содержит временных меток и
детерминирован. Для GitHub Code Scanning загрузите файл через
`github/codeql-action/upload-sarif`; пример — в
[examples/ci/github-actions.yml](https://github.com/Xor1no/xLizard/blob/main/examples/ci/github-actions.yml).

### Baseline / ratchet для legacy-проектов

```bash
# Один раз зафиксировать текущий долг (отчёт не строится, код возврата 0)
xlizard --write-baseline .xlizard-baseline.json -C 15 -a 4 src

# В CI: падать только на новых или ухудшившихся нарушениях
xlizard --baseline .xlizard-baseline.json --sarif -o xlizard.sarif -C 15 -a 4 src
```

Baseline — детерминированный JSON со схемой `xlizard-baseline/1`. Ключ нарушения:
`file + scope + name + metric`; номер строки не входит в ключ, поэтому сдвиг кода
не создаёт ложных «новых» нарушений. Дополнительно хранится `value`: известным
считается нарушение, текущее значение которого не больше зафиксированного.
Ухудшение значения или появление дополнительного нарушения с тем же ключом
(например, перегрузки) считается новым. Whitelist применяется до baseline.
В stderr выводится `N known warning(s) suppressed, M new warning(s)`; HTML,
SARIF, Checkstyle и код возврата используют только оставшиеся новые нарушения.
Файл baseline следует коммитить в репозиторий. `--baseline` и `--write-baseline`
взаимоисключающие; `--write-baseline` нельзя сочетать с `-o` или флагами отчёта.

### GitHub Action

В корне репозитория есть composite action [action.yml](https://github.com/Xor1no/xLizard/blob/main/action.yml). Пример
использования:

```yaml
- uses: actions/checkout@v4
- uses: Xor1no/xLizard@v2.2.0
  with:
    paths: src include
    format: sarif
    output: xlizard.sarif
    ccn: 15
    arguments: 4
    strict: true
- uses: actions/upload-artifact@v4
  if: always()
  with:
    name: xlizard-sarif
    path: xlizard.sarif
```

Action запускает xLizard из собственного checkout по закреплённому тегу — без
`pip install` и сетевых запросов.
Основные входы: `paths` (через пробел), `format` (`sarif`, `checkstyle`, `html`,
`xml`, `csv`, `text`), `output`, `ccn`, `arguments`, `length`,
`ignore_warnings`, `whitelist`, `baseline`, `strict`, `report_title`,
`extra_args`, `python`. Если `output` пуст, имя отчёта выбирается по формату
(`xlizard.sarif`, `xlizard-checkstyle.xml`, `xlizard-report.html` и т.д.).
Отчёт создаётся до возврата кода `1`; загружайте его с `if: always()`.
`continue-on-error: true` позволяет отдельно загрузить SARIF в Code Scanning.

Готовые примеры для других систем:

- [GitLab CI](https://github.com/Xor1no/xLizard/blob/main/examples/ci/gitlab-ci.yml) — `python:3.12-slim`, SARIF в artifacts;
- [Azure Pipelines](https://github.com/Xor1no/xLizard/blob/main/examples/ci/azure-pipelines.yml) — UsePythonVersion и artifact;
- [Jenkinsfile](https://github.com/Xor1no/xLizard/blob/main/examples/ci/Jenkinsfile) — Checkstyle XML и `recordIssues`
  (плагин Warnings NG).

### pre-commit и только изменённые файлы

В репозитории есть [.pre-commit-hooks.yaml](https://github.com/Xor1no/xLizard/blob/main/.pre-commit-hooks.yaml). Подключение:

```yaml
repos:
  - repo: https://github.com/Xor1no/xLizard
    rev: v2.2.0
    hooks:
      - id: xlizard
        args: [-C, "15", -a, "4", --strict]
```

Hook запускается для изменённых C/C++ файлов. Для произвольного CI можно
передать список изменённых путей через готовый файл:

```bash
# changed.txt: один путь на строку
xlizard -f changed.txt --baseline .xlizard-baseline.json --sarif -o xlizard.sarif
```

Пустой `changed.txt` даёт пустой анализ без возврата к анализу текущего каталога.
В примере GitHub Actions показаны оба режима: quality gate с
baseline и отдельная загрузка SARIF в Code Scanning.

## Поддерживаемые файлы

Расширения: `.c`, `.h`, `.cpp`, `.cc`, `.cxx`, `.c++`, `.hpp`, `.hh`, `.hxx`,
`.h++`, `.inl`, `.ipp`, `.tpp`. Язык можно ограничить через `-l c` или `-l cpp`.

По умолчанию не обходятся каталоги `.git`, `.hg`, `.svn`, `__pycache__`,
`.venv`, `venv`, `node_modules`, `.tox`, `.mypy_cache`, `.pytest_cache`.
Каталог `include` и `build` анализируются; исключайте их явно через `-x`.
Символические ссылки-каталоги не обходятся. Одинаковые пути из перекрывающихся
аргументов анализируются один раз. Автоматическое чтение `.gitignore` в 2.x
не поддерживается.

Файлы больше 10 МиБ по умолчанию пропускаются с предупреждением; порог
меняется через `--max-file-size BYTES`, `0` снимает ограничение.

## HTML-отчёт

Отчёт состоит из одного самодостаточного HTML-файла. Внутри: системные шрифты,
CSS, vanilla-JS графики на Canvas 2D. Внешних запросов нет. Игра-пасхалка
временно убрана начиная с 2.0.1 и будет возвращена отдельно.

В шапке указаны дата и время генерации с часовым поясом и длительность анализа.
Под графиками сохраняется снимок порогов, число диагностик парсера, а также
сколько нарушений подавили whitelist и baseline. Это позволяет отличить чистый
код от отчёта, где старые нарушения скрыты настройками.

Возможности:

- карточки: средняя сложность, комментарии, глубина, активные/отключённые
  функции, файлы с нарушениями;
- пять графиков: распределение сложности, средние метрики, распределение
  комментариев, глубина против указательных операций, состав кода;
- вкладки Dashboard / Files / Advanced;
- поиск по файлам и функциям: безопасная подсветка `<mark>` в именах файлов и
  функциях, счётчик найденных файлов/функций, подсветка строк, прокрутка к первому
  совпадению, приглушение остальных функций и восстановление раскрытия после очистки;
  панель поиска показывается только на вкладках Files и Advanced, на Dashboard её нет;
- раскрывающиеся карточки файлов и таблицы функций;
- подсказки порогов, тёмная и светлая темы, кнопка возврата наверх;
- топ сложных функций, метрики по каталогам, самые и наименее комментированные файлы.

Масштабирование: строки функций не встраиваются в начальный DOM. Они строятся
из компактного JSON-индекса при раскрытии файла или поиске, порциями по 200 строк
с кнопкой «Show more». Поэтому отчёт с сотнями файлов и тысячами функций остаётся
отзывчивым; поиск работает по данным, а не по заранее созданным узлам.

Безопасность отчёта:

- все имена, пути и подписи экранируются как HTML (`html.escape(..., quote=True)`);
- JSON в `<script>` сериализуется с экранированием `<`, `>`, `&`, U+2028/U+2029;
- в браузерном коде данные выводятся через `textContent`, без `innerHTML`/`eval`;
- у каждого отчёта свой CSP nonce; CSP запрещает внешние источники,
  `connect-src`, фреймы и объекты, разрешая только собственные скрипты с nonce;
- управляющие и ANSI-символы в именах обезвреживаются в HTML, терминале и XML;
- исходный код анализируется только как текст и никогда не исполняется.

Пример регрессии: имя функции
`foo<svg/onload=document.body.dataset.xss=1>` попадает в отчёт только как
`foo&lt;svg/onload=...&gt;`; тест проверяет это и в реальном headless-браузере.

## Метрики

Все метрики считаются по одному лексеру C/C++. Комментарии, строки, символьные
и raw-строки, директивы препроцессора и операторы различаются.

| Поле | Смысл |
| --- | --- |
| `total_lines` | физические строки; завершающий `\n` не создаёт лишнюю строку |
| `lines_of_code` | строки с код-токеном или директивой препроцессора |
| `comment_lines` | строки с комментарием (включая смешанные строки с кодом) |
| `comment_percentage` | `comment_lines / (lines_of_code + comment_lines) * 100`, 2 знака |
| `nloc` функции | строки с кодом от объявления до закрывающей `}` |
| `length` | `end_line - start_line + 1` |
| `cyclomatic_complexity` | 1 + `if/for/while/case/catch/&&/\|\|/?` в теле; для C++ также `and/or`; `#if/#ifdef/#ifndef/#elif` внутри тела |
| `cognitive_complexity` | **эвристика:** управляющие конструкции получают 1 + текущую глубину `{}` внутри функции; `else`, `goto`, `?` дают +1; серия одинаковых `&&`/`||` считается один раз, смена оператора добавляет ещё 1; `T&&` не считается |
| `parameter_count` | параметры объявления; `()` и `(void)` — 0, `...` не считается |
| `max_block_depth` | максимальная вложенность `{}` внутри тела, без внешней пары |
| `token_count` | нетривиальные токены функции/файла, директива — один токен |
| `preprocessor_directives` | логические директивы; продолжения через `\` объединяются |
| `logical_operators` | **эвристика:** `&&`, `||`, `!`; для C++ также `and/or/not`; имена `operator&&` и rvalue-ссылки `T&&` исключаются по контексту |
| `conditional_statements` | ключевые слова `if/else/switch/for/while/do/catch` |
| `pointer_operations` | **эвристика:** `->`, `->*`, `.*`, унарные `*`/`&` и указательные деклараторы `*`; умножение, побитовое И и ссылки не считаются по контексту |
| `function_count` | число найденных определений функций; как порог и в среднем учитываются только активные функции |

Подробные определения и правила поддержки C/C++ собраны ниже и закреплены тестами.

### Что означают средние в HTML

* **Average Complexity** — среднее CCN по всем активным функциям всех файлов
  (взвешено по функциям), а не среднее файловых средних.
* **Average Comment %** — невзвешенное среднее `comment_percentage` по файлам.
  Это процент покрытия строками с комментариями, а не количество строк.
* **Average Max Depth**, **Pointers**, **Directives**, **Logical**, **Conditional** —
  невзвешенные средние соответствующих файловых метрик по файлам.
* В таблице Directory Metrics `Avg CCN` — среднее по активным функциям каталога;
  остальные `Avg *` — невзвешенные средние по файлам каталога.
* `Code Composition` использует взаимоисключающие группы: `lines_of_code`
  (включая смешанные строки), `pure_comment_lines`, `blank_lines`. Их сумма равна
  `total_lines`.
* `problem_files` — число различных файлов, у которых есть хотя бы одно нарушение
  порога функции или файла. Отключённые функции не учитываются.
* `pointer_operations`, `logical_operators` и `cognitive_complexity` помечены
  звёздочкой в отчёте как эвристики; для `logical_operators` и cognitive
  эвристически исключаются rvalue-ссылки `T&&`.

### Пороги по умолчанию

| Метрика | Порог | Уровень |
| --- | ---: | --- |
| `cyclomatic_complexity` | 20 | функция |
| `cognitive_complexity` | 15 | функция |
| `nloc` | 100 | функция |
| `token_count` | 500 | функция |
| `parameter_count` | 3 | функция |
| `length` | 1000 | функция |
| `max_block_depth` | 3 | функция |
| `pointer_operations` | 70 | файл |
| `preprocessor_directives` | 30 | файл |
| `logical_operators` | 10 | файл |
| `conditional_statements` | 8 | файл |
| `function_count` | 20 | файл |

Нарушение — строгое превышение (`value > threshold`). `-C`, `-a`, `-L`
меняют соответствующие пороги; `-T metric=N` переопределяет любой из таблицы.
Несколько `-T` применяются слева направо. Проверяются только активные функции
и файловые метрики. Строки `// XLIZARD_DISABLE` и `// XLIZARD_ENABLE`
в комментариях отключают функции, начинающиеся внутри диапазона: они видны
в отчёте, но не влияют на средние и нарушения.

Whitelist (`-W FILE`): строки `путь/к/файлу.c:func1,func2` или просто
`func1,func2`; `#` начинает комментарий; `*` игнорирует все нарушения файла.

## C и C++

Анализатор находит определения функций в глобальной области, `namespace`,
`class`/`struct`/`union`, `extern "C"`. Поддерживаются квалифицированные имена,
конструкторы, деструкторы, `operator()`, `operator<`, conversion-операторы,
шаблоны функций и параметров с запятыми внутри `<>`, атрибуты `[[...]]`,
`noexcept`, `override/final`, trailing return type, списки инициализации
конструкторов, лямбды внутри функций, `try/catch`, function-try-block,
возвращаемые типы вида `std::function<void()>`.
Прототипы без тела, глобальные переменные и макросы функциями не считаются.

Это tolerant declaration scanner для метрик, а не компилятор C++. Он не
выполняет препроцессинг, не разрешает макросы и не проверяет типы. Если макрос
генерирует заголовок функции, границы могут отличаться от результата компилятора.
Указательные операции и `&&` в типах используют контекстные правила; для
неоднозначных пользовательских typedef без объявления в файле возможна
эвристическая оценка. Неподдерживаемые краевые случаи должны оформляться
тестом и исправляться, а не маскироваться. Определения функций, возвращающих
указатель на функцию (`int (*factory(int))(int)`), распознаются как обычные
функции: параметры берутся из их списка аргументов, тело учитывается в метриках.
Эвристики `pointer_operations` и `logical_operators` помечены звёздочкой в HTML.
`cognitive_complexity` тоже эвристика: она учитывает вложенность блоков и серии
логических операторов, но не строит управляющий граф программы.
Тип, объявленный только во внешнем заголовке, в direct-init условии
`if (Widget&& x(1); x)` неотличим без препроцессинга от выражения
`Foo && bar(1)`; такой случай остаётся эвристическим. Известные краевые случаи
закреплены регрессионными тестами, а компилируемые воспроизведения проверяются
`gcc`/`g++` там, где компилятор доступен.

## Библиотечный API

```python
from xlizard import analyze_source, build_thresholds, render_html

source = "int add(int a, int b) { return a + b; }\\n"
info = analyze_source(source, "add.c")
print(info.functions[0].name, info.functions[0].ccn)
report = render_html([info], build_thresholds(ccn=15))
open("report.html", "w", encoding="utf-8", newline="\\n").write(report)
```

`analyze_paths(...)` возвращает `AnalysisRun(files, warnings)`;
`analyze_file(path)` читает UTF-8/UTF-16 с BOM, cp1251 или latin-1.

## Разработка

```bash
python -m unittest discover -s tests -v
python -m xlizard --version
```

Штатные Python-тесты используют только `unittest` и стандартную библиотеку.
Сборка пакета:

```bash
python -m pip install --upgrade build
python -m build
```

В репозитории нет runtime-зависимостей: `[project].dependencies` пуст.

Необязательная differential-проверка CCN и числа параметров против независимого
upstream Lizard:

```bash
python -m pip install lizard==1.26.2
python -m unittest tests.test_differential -v
```

В CI она вынесена в отдельную задачу; локально без установленного `lizard`
тест пропускается.

Браузерный E2E (нужны Node 22+ и Chrome/Chromium/Edge):

```bash
XLIZARD_BROWSER_TESTS=1 python -m unittest tests.test_browser_e2e -v
```

В PowerShell переменная задаётся как `$env:XLIZARD_BROWSER_TESTS='1'`.
Проверяются графики, вкладки, темы, ленивая отрисовка, поиск с подсветкой
и hostile-имена `<svg onload>`/`<img onerror>`.

## Лицензия

MIT. См. [LICENSE](https://github.com/Xor1no/xLizard/blob/main/LICENSE). Прежние версии развивались как расширение идей
проекта Lizard; код ветки 2.x написан заново.
