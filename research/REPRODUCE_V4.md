# Как воспроизвести исследование v4 (Windows + Galaxy A55)

**Дата:** 11 декабря 2026 г. Здесь приведён **протокол испытаний**, а не инструкция по установке Telegram-расширения. Уже завершённые и проверенные серии повторять без новой причины не нужно. Данные и GGUF хранятся на Windows-ПК, а телефон использует временную копию веса в `/data/local/tmp/briilliant_v4/`.

## Источники и неизменяемость

- `android-benchmark/holdout_v4.json`: 100 выдуманных русскоязычных эпизодов, SHA256 `b5cc331c9030b9ba60dfd56353c58f393e80603a067f1726a2048a6f55e68cf6`. До обращения к моделям размечены категории, цели и подтверждения; сами `gold` и объяснения **никогда не включаются в запрос**.
- `android-benchmark/study_selection_v4.json`: 60 фиксированных ID для сравнения на физическом A55 и такого же поднабора PC, 32 длинных, 22 групповых, все десять классов и `none`. Часть набора была добавлена по известной разметке после начала первого инференса, но **не** по ответам модели; это важное ограничение holdout.
- `android-benchmark/holdout_v4_redteam.json`: исходные 100 + 14 новых adversarial/contrast сцен, для red-team оценивать только **14 дополнительных** ID, не смешивать метрики с основными 100.
- `android-benchmark/holdout_v4_long_overlay.json`: исходные 100 + 12 дополнительных искусственно длинных сцен (37 сообщений); не включать их в основной зачёт.
- `android-benchmark/holdout_eval.py`: неизменяемая рубрика/JSON Schema **v4**, SHA256 системной рубрики `33ca8028109fee07be960123c9437c493d7b3b9f14b78354aaeafd269d40f8b7`. Классы `brilliant, great, best, excellent, good, book, inaccuracy, mistake, miss, blunder, none`; ровно 5 полей `target_message_id`, `author`, `category`, `evidence_ids`, `explanation`. `temperature=0`, `max_tokens=192`, `--reasoning off` на сервере.

## Проверки файлов без запуска моделей

В корне `C:\Users\USER\Documents\Chat to Codex\БРИИИЛИАНТ` (PowerShell):

```powershell
python android-benchmark/holdout_eval.py --validate --self-test
python -m py_compile android-benchmark/holdout_eval.py android-benchmark/orchestrate_v4.py android-benchmark/telemetry_v4.py android-benchmark/analyze_resources_v4.py research/make_report_v4.py
Get-FileHash android-benchmark/holdout_v4.json -Algorithm SHA256
python android-benchmark/analyze_resources_v4.py
python research/make_report_v4.py
python android-benchmark/make_phone_report_v4.py
python research/segments_v4.py
python research/compare_devices_v4.py
python research/score_adjudication_v4.py
python research/uncertainty_v4.py
python research/rare_consensus_v4.py
python research/model_manifest_v4.py
python research/category_diagnostics_v4.py
python research/paired_phone_v4.py
python research/verify_v4.py
```

Файл `research/RESULTS_V4.md` **генерируется исключительно из сохранённых JSON**, а не пересчитывается во время инференса. Для каждого неполного испытания обязательно выводить количество реально законченных кейсов `n`; нельзя сравнивать 10/60 с 60/60 как равные выборки.

**Проверка 23 наборов RAW без инференса:** `python research/verify_v4.py`. Она проверяет неизменяемые SHA256 holdout и rubric, фиксированную JSON Schema 5 полей, исходную сотню внутри обоих overlays, уникальные ID выборки, повторно пересчитывает сохранённые precision/recall/F1/ID/evidence и фиксирует 4 HTTP таймаута Qwen3.5 4B A55 как ошибки. Подробный результат: [VERIFICATION_V4.md](VERIFICATION_V4.md).

Контрольные суммы **каждого конкретного файла GGUF и CPU/CUDA исполняемых файлов** зафиксированы в `research/MODEL_MANIFEST_V4.json` и человекочитаемом `research/MODEL_MANIFEST_V4.md` (SHA256 существующих файлов, без скачивания новых весов). Перед повторным сравнением проверяйте идентичность байтов: одинаковое название модели не гарантирует одинаковое содержимое конверсии.

## Windows: подтверждённый CUDA-путь

Аппаратура: i5-11400F 6C/12T, RTX 2060 6 ГБ, RAM 16 ГБ; `pc-benchmark/engine/cuda/llama-server.exe`, llama.cpp b13146, `-ngl 99`, 6 CPU потоков, 1 slot, `--reasoning off`, сервер на `127.0.0.1`. Исходные команды и замеры throughput/pre-fill хранятся в `pc-benchmark/REPORT.md` и `pc-benchmark/raw/perf_*.json`. Для **нового** (не существующего) label пример:

```powershell
python -u pc-benchmark/run_quality.py --server pc-benchmark/engine/cuda/llama-server.exe --model android-benchmark/models/Qwen_Qwen3.5-4B-Q4_K_M.gguf --cases android-benchmark/holdout_v4.json --backend gpu --label pc_new_experiment_v4 --context-tokens 4096 --max-tokens 192 --port 18082
```

Основная сравнимая серия на **2048** контекста выполнена отдельно для Qwen3.5 2B Q4, Qwen3.5 4B Q4, Qwen3 4B Instruct 2507 Q4, Gemma 4 E2B Q4. Для увеличенного контекста использовались строго те же 12 `v4-context-*` эпизодов, но отдельные файлы и 2048/4096/8192; их результат не переносить в 100-case accuracy. CUDA benchmark `/v1/chat/completions` сохраняет весь сырой JSON и `usage`, startup и лог сервера.

## Android: проверенный автономный CPU-путь

Фактический Galaxy A55 (SM-A556E), Android 16, ARM64, 8 ГБ RAM; USB-ADB доступен без root. Источник ARM64 движка: `android-benchmark/engine/runtime/`, b13146, CPU, а не Vulkan/NPU. Четыре потока, контекст 2048, 1 slot, reasoning off, temp0, max192, строгое JSON. Для серии `--models` всегда берёт только веса из Windows, помещает их на телефон последовательно, измеряет cold start, RSS/HWM, swap, MemAvailable, температуру батареи и задержку, удаляет веса и временный движок в `finally`:

```powershell
adb devices -l
python -u android-benchmark/orchestrate_v4.py --models gemma4
```

Для продолжения прерванной серии, **не повторяя уже готовые ID**, использовать `--resume` с тем же фиксированным корпусом, той же моделью и контекстом:

```powershell
python -u android-benchmark/orchestrate_v4.py --models qwen3_2507 --resume
```

**Предупреждение после завершения исследований 11.12.2026:** НЕ запускать снова полную Qwen3.5 4B Q4 на данном A55 CPU без новой доказуемо безопасной конфигурации. Предыдущий прогон закончил лишь 19 попыток/60, включая 4 таймаута по 240 секунд, с примерно 5 ГиБ swap, менее 0,6 ГиБ доступной системной RAM и многократным падением скорости. Это реальное ограничение устойчивости; попытка продолжить прежним `--resume` на том же профиле может вновь создать тяжёлую нагрузку. Ministral 3B была преднамеренно остановлена на 20/60 из-за плохой скорости и высокого RSS, Qwen3 2507 непредвиденно завершилась на 10/60. **Эти 3 серии остаются неполными**, не нужно повторять их ради заполнения сравнительной таблицы.

Если нужен короткий ограниченный этап, `--limit 20 --resume` приводит к выполнению **первых 20** ID выборки (уже готовые пропускаются); следующее увеличение лимита до 40 и 60 даёт полную выборку. Это **не независимые подвыборки**: результат сохраняется в один JSON, а журналы холодной загрузки создаются отдельно по частям. Автоматический предохранитель останавливает серию при доступной памяти ниже 650 000 KiB, температуре батареи выше 43 °C или уровне заряда ниже 20%. Не следует специально перегружать личный телефон сторонними процессами ради stress-test.

Для отдельно запланированного **малого парного теста влияния контекста на A55** предусмотрена подборка из четырёх фиксированных 37-репликовых сценариев (`stress_selection_v4_android.json`, исходные 12 независимых Windows stress кейсов). Она покрывает `brilliant`, `blunder`, `miss`, `none`; **не влияет на основной рейтинг 60**. Проводить только после основных CPU-серий и если батарея/RAM позволяют. У каждого контекста разный уникальный тег файлов/логов, Gold и RUBRIC не меняются:

```powershell
python -u android-benchmark/orchestrate_v4.py --models qwen35_4b --context 2048 --cases-file holdout_v4_long_overlay.json --ids-file stress_selection_v4_android.json --label-tag android_stress_2048_v4
python -u android-benchmark/orchestrate_v4.py --models qwen35_4b --context 4096 --cases-file holdout_v4_long_overlay.json --ids-file stress_selection_v4_android.json --label-tag android_stress_4096_v4
```

Ограничение: всего 4 эпизода и только один порядок; разница не доказывает общую пользу 4096 для всех русских переписок. Не запускать одновременно с другим большим Android inference и не выполнять при опасном memory pressure.

Режим без компьютера и интернета означает **локальное хранение GGUF и inference на самом телефоне в будущем клиенте**. Использование `adb` в нынешних исследованиях нужно для установки временного тестового движка и сбора телеметрии; это **не является зависимостью будущего офлайн-режима от ПК**. Испытана автономность CPU-инференса, но фактическое готовое APK/интеграция в Telegram не создавались.

## Очистка после Android-исследований

Оркестратор должен удалить только свою папку, свой `llama-server`, порт `tcp:18080`; никакие личные приложения, Telegram, сторонние тестовые бинарники и веса на Windows не трогать. Проверить после последнего шага:

```powershell
adb shell pidof llama-server
adb shell ls -ld /data/local/tmp/briilliant_v4
adb forward --list
```

`pidof` должен вернуть пусто для нашего двигателя; папка должна отсутствовать, forward `tcp:18080` — отсутствовать. Если сервер или папка всё ещё присутствуют, их безопасно очищать **только после проверки**, что процесс и путь относятся именно к данному тесту. На ПК сохранять все старые raw, журналы и GGUF. Никаких личных Telegram-чата, истории, именованных контактов или секретов в моделях этого эксперимента нет.

## Что нельзя выдавать за измеренное

Наличие Android Vulkan Compute не доказывает работающий llama.cpp GPU backend или NPU. Не выполнены контролируемые тесты работы на фоне тяжёлых пользовательских приложений, замеры нескольких дней и человеческая двойная разметка. Облачные API рассмотрены по официальным тарифам и приватности, но **без ключей не измерялись**; личные сообщения никогда не отправлять в облако без явного согласия.
