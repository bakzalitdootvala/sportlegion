# Гайд по контрибьютингу

**Язык:** [English](CONTRIBUTING.md) · Русский

Спасибо, что нашли время прочитать. SportLegion спроектирован с дисциплиной общей кодбазы; workflow ниже — часть этой дисциплины.

## Философия проекта

- Мелкие, просматриваемые изменения. Несколько сфокусированных PR лучше одного огромного.
- Архитектурные решения документируются. Нетривиальные выборы живут в `docs/adr/`, а не в глубине commit-message.
- Тесты — часть изменения, а не follow-up.
- Ветка `master` всегда деплоится.

## Окружение разработки

### Предварительные требования

- Python 3.12
- [uv](https://docs.astral.sh/uv/) — менеджмент зависимостей проекта (lockfile, virtualenv, `uv run`)
- [pipx](https://pipx.pypa.io/) — установка глобальных CLI-инструментов Python в изолированных окружениях
- Docker и Docker Compose

### Политика инструментов

Проект фиксирует за собой только **uv** и **pipx** как инструменты менеджмента Python-зависимостей.

- Зависимости проекта ставятся через `uv sync --all-extras --dev`. Никогда `pip install -r requirements.txt`, никогда `poetry`, никогда `conda`.
- Команды проекта вызываются через `uv run` (например, `uv run pytest`, `uv run ruff check`). Это гарантирует, что все контрибьюторы работают на одинаковых запинованных версиях.
- Добавление зависимости: `uv add --optional <сервис> <pkg>` для runtime-зависимостей сервиса или `uv add --optional dev <pkg>` для тулинга. Голый `uv add` пишет в `[project.dependencies]`, а он намеренно пуст — у базового пакета своих runtime-зависимостей нет.
- Инструменты, которые нужны глобально на вашей машине, но не относятся к конкретному проекту (например, ad-hoc `httpie` или общий `commitizen`), ставятся через `pipx install <tool>`.

Смешивание инструментов (pip, poetry, rye, conda) внутри репозитория явно вне scope; CI предполагает uv-based workflow.

### Первоначальная настройка

```bash
make install     # uv sync --all-extras --dev, затем ставит pre-commit хуки
make check       # lint + typecheck + unit-тесты — гоняй перед каждым PR
```

`make help` перечисляет все цели. Система сборки готова, но многие цели **привязаны к фазе**: пока реализация, которую они запускают, не приехала, они печатают `TODO (ROADMAP Phase N)` и выходят с ненулевым кодом, а не притворяются успешными. `make up` (Docker-стек) сейчас из таких. Цели, работающие уже сейчас: `install`, `lint`, `format`, `typecheck`, `test`, `test-unit`, `check`, `coverage`.

У покрытия есть гейт 80% branch coverage, его применяют `make coverage` и CI — намеренно **не** `make test`, чтобы голый прогон тестов оставался зелёным, пока фазы реализации ещё приезжают.

## Конвенции коммитов

Все коммиты следуют [Conventional Commits](https://www.conventionalcommits.org/):

```text
<type>(<scope>): <subject>

[optional body]

[optional footer]
```

Разрешённые типы: `feat`, `fix`, `chore`, `docs`, `test`, `refactor`, `perf`, `ci`, `build`, `revert`.

Типичные scope: `booking`, `bot`, `ai`, `domain`, `auth`, `availability`, `infra`, `adr`, `deps`.

Примеры:

- `feat(domain): add Location model with country, locale, and currency`
- `fix(availability): correct tstzrange boundary handling at DST transition`
- `docs(adr): record pluggable payment provider decision`
- `chore(deps): bump sqlalchemy to 2.0.36`

Commit-messages валидируются `commitizen` через pre-commit хук (появится в последующем PR).

## Ветки

- `master` — всегда зелёная, всегда деплоится в production.
- `dev` — интеграционная ветка; непрерывный деплой в staging.
- Feature-ветки: `feat/<short-name>`, `fix/<short-name>`, `refactor/<short-name>` и т. п. Ответвляются от `dev`, мержатся в `dev` через pull request.

## Pull requests

- PR сфокусированные: в идеале меньше 400 изменённых строк (исключая сгенерированные файлы).
- Описывайте *почему* нужно изменение. Ссылайтесь на соответствующий ADR, если в PR есть архитектурное решение.
- CI должен быть зелёным до запроса review.
- Делайте self-review своего PR перед тем, как просить кого-то. Оставлять комментарии к собственному коду там, где логика не очевидна, — приветствуется.

## Architecture Decision Records

Когда принимаете дизайн-решение, которое будущий-вы захочет понять, пишите ADR. Формат и обоснование — в `docs/adr/0001-record-architecture-decisions.md`.

## Языки документации

В репозитории поддерживается **двуязычная** user-facing документация: английский (основной) и русский. Engineering-артефакты остаются на одном языке (английский).

### Двуязычные файлы

| Файл | English | Russian |
| --- | --- | --- |
| README | `README.md` | `README.ru.md` |
| CONTRIBUTING | `CONTRIBUTING.md` | `CONTRIBUTING.ru.md` |
| SECURITY | `SECURITY.md` | `SECURITY.ru.md` |
| Architecture | `docs/ARCHITECTURE.md` | `docs/ARCHITECTURE.ru.md` |
| Design | `docs/DESIGN.md` | `docs/DESIGN.ru.md` |
| Roadmap | `docs/ROADMAP.md` | `docs/ROADMAP.ru.md` |
| Technology stack | `docs/stack.md` | `docs/stack.ru.md` |
| Per-host inventory | `docs/per-host-inventory.md` | `docs/per-host-inventory.ru.md` |
| Quality targets | `docs/quality-targets.md` | `docs/quality-targets.ru.md` |
| i18n reference | `docs/i18n.md` | `docs/i18n.ru.md` |
| Cost model | `docs/cost-model.md` | `docs/cost-model.ru.md` |
| Incident response | `docs/incident-response.md` | `docs/incident-response.ru.md` |

**Паритет структурный, а не только языковой.** Русский файл — полноценный аналог, а не пересказ: те же заголовки в том же порядке, те же таблицы с теми же строками, та же глубина изложения. Правка в одной стороне не считается законченной, пока её не несёт вторая.

Таблица выше — это и есть поверхность контроля, поэтому она обязана перечислять каждую пару. У необъявленной пары нет контракта, а значит некому и поймать её расхождение. Добавляешь двуязычный документ — добавляй его строку сюда в том же изменении.

Быстрая проверка перед PR, затронувшим документацию:

```bash
# Сравнивает УРОВНИ заголовков по порядку — ловит и перестановку, и пропущенную
# секцию. Fenced-блоки сначала вырезаются: `# комментарий` внутри python-примера
# заголовком не является, и его подсчёт даёт ложные падения на каждом документе,
# где такой пример есть.
headings() { awk '/^```/{f=!f; next} !f && /^#{1,6} /{sub(/ .*/,""); print}' "$1"; }
for ru in $(git ls-files '*.ru.md'); do
  en="${ru%.ru.md}.md"
  diff <(headings "$en") <(headings "$ru") >/dev/null \
    || echo "heading structure differs: $en vs $ru"
done
```

### Только на английском

- Код, docstrings, inline-комментарии.
- Commit-messages (Conventional Commits).
- ADR в `docs/adr/`.
- CHANGELOG (автогенерация из commit-messages).
- Спецификация OpenAPI и сообщения об ошибках API.
- `.env.example` и комментарии в конфигурации.

### Правила синхронизации

1. **Любое изменение двуязычного файла должно обновлять обе языковых версии в одном PR.** CI-проверка верифицирует, что количество markdown-заголовков совпадает между парными файлами.
2. Иерархия заголовков (H1 → H3) идентична в обеих версиях.
3. Новые двуязычные документы создаются на обоих языках в одном коммите.
4. Если секция не может быть осмысленно переведена (например, пример грамматики), отметьте её `<!-- i18n-skip: reason -->` на строке перед секцией.

### Переключатель языка

Каждый двуязычный файл начинается с переключателя на второй строке:

- Английская версия: `**Language:** English · [Русский](FILE.ru.md)`
- Русская версия: `**Язык:** [English](FILE.md) · Русский`

## Стандарты тестирования

- Unit-тесты для каждой функции сервис-слоя и каждого pure helper'a.
- Integration-тесты для DB-constraints, транзиций state machine и внешних интеграций. Используйте `testcontainers` для реальных Postgres/Redis, а не моки.
- E2E-тесты для критичных флоу (регистрация → бронь → подтверждение → отмена).
- Contract-тесты (Schemathesis) по OpenAPI-спеке — чтобы реализация не расходилась с опубликованным контрактом.
- Property-based тесты (Hypothesis) для расчёта слотов доступности и преобразований таймзон.
- Маркеры `pytest`: `@pytest.mark.unit`, `@pytest.mark.integration`, `@pytest.mark.e2e`, `@pytest.mark.slow`.
- Целевое покрытие: 80% branch coverage, enforced в CI.

## Инженерный чеклист для нетривиального PR

Перед запросом review на PR, который трогает больше одного файла или одного юнит-теста, пройдите следующий список. Пункты, помеченные †, — load-bearing для дизайн-философии проекта; PR, который их пропускает, напрашивается на reviewer push-back.

### Код

- [ ] Типы строгие. Нет `# type: ignore` без объясняющего комментария; `Any` избегается в публичных сигнатурах.
- [ ] У публичных функций лаконичные docstrings — что и зачем, а не как.
- [ ] Нет закомментированного кода; TODO без номера issue недопустим.
- [ ] Импорты отсортированы `ruff`.

### Observability †

- [ ] Каждый новый внешний вызов (HTTP, DB, cache, queue) эмитит log entry с `event="..."` и `trace_id` (structured logging настроен автоматически — проверьте, что лог появляется).
- [ ] Бизнес-значимые операции (booking created, payment succeeded, AI query answered) обёрнуты в manual OpenTelemetry span с domain-атрибутами.
- [ ] Для метрик, которые захочет показать Grafana-панель, добавлены Prometheus counters и histograms.
- [ ] Под новую метрику добавлена панель на соответствующий dashboard в `ops/grafana/`.

### Надёжность †

- [ ] У внешних вызовов явный `timeout`. Дефолты библиотек не используются.
- [ ] Вызовы к auxiliary-системам (Redis, OpenAI, Qdrant) имеют явную fallback-ветку согласно [ADR-0006](docs/adr/0006-fail-open-for-auxiliary-systems.md).
- [ ] Вызовы к payment providers, OpenAI или Qdrant идут внутри `pybreaker` circuit breaker.
- [ ] Retry'и на transient failures — через `tenacity` с exponential backoff; retry'и на non-transient failures явно *не* добавляются.
- [ ] POST-endpoint'ы с платёжными side-effects принимают заголовок `Idempotency-Key` согласно [ADR-0005](docs/adr/0005-idempotency-via-sha256-keys.md).

### Безопасность †

- [ ] В исходниках нет секретных значений. В `.env.example` плейсхолдеры (`change-me`); реальные значения — только в GitHub Secrets или локальном `.env` (который gitignored).
- [ ] Новый ввод валидируется Pydantic-моделью.
- [ ] Аутентифицированные endpoint'ы проверяют роли через зависимость `require_role`, не читая `request.state.user` напрямую.
- [ ] Каждое новое логируемое поле сверяется с [ADR-0012](docs/adr/0012-log-payload-sanitisation.md); чувствительные ключи попадают в redaction-список санитайзера.

### Данные

- [ ] Alembic-миграции идемпотентны и обратимы согласно [ADR-0007](docs/adr/0007-migration-safety-policy.md). PR-описание называет класс блокировки для каждой DDL-операции.
- [ ] У новых колонок есть documented purpose и retention-соображение.
- [ ] Breaking schema changes идут по expand-contract минимум в двух релизах.

### Тестирование †

- [ ] Unit-тесты на каждую новую pure function.
- [ ] Integration-тесты на каждый новый exclusion constraint, uniqueness constraint или multi-row invariant.
- [ ] PR не роняет общее покрытие ниже 80% branch threshold.

### Документация

- [ ] Нетривиальное архитектурное решение получает собственный ADR. ADR-индекс в `docs/adr/README.md` обновляется в том же PR.
- [ ] Любое изменение, затрагивающее DESIGN.md или ARCHITECTURE.md, обновляет обе языковые версии.
- [ ] Любое изменение публичного API endpoint'а обновляет OpenAPI-спецификацию (автоматически через FastAPI при корректных Pydantic-моделях — проверьте diff).
- [ ] CHANGELOG обновляется, если изменение пользователь-видимое. Conventional Commit-сообщения производят запись автоматически; footer `BREAKING CHANGE:` — место для привлечения внимания человека.

### Операции

- [ ] У каждого нового алерта есть runbook в `docs/runbooks/`.
- [ ] У каждого нового config-ключа есть запись в `.env.example` и default в `Settings` сервиса.
- [ ] Тайминговые константы, добавляемые в сервис, записываются в каноническую таблицу [ADR-0008](docs/adr/0008-timing-and-ttl-constants.md).

## Дополнительное чтение

- [Roadmap](docs/ROADMAP.ru.md) — forward-looking план проекта.
- [Architecture](docs/ARCHITECTURE.ru.md) — runtime-компоненты и коммуникации.
- [Design](docs/DESIGN.ru.md) — доменная модель, инварианты, потоки данных.
- [ADR index](docs/adr/) — каждое архитектурное решение с контекстом и последствиями.
