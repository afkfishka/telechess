# TeleChess — Windows / exDesktop

Экспериментальная сборка 0.3.2-poc. См. [корневой README](../../README.md) о подтверждённых и неподтверждённых функциях. Плагин несовместим с обычным Telegram Desktop без native patch.

## 1. Пакет и тесты

В корне репозитория выполните:

```powershell
python -B telegram-integration/windows/build_plugin.py
python -B telegram-integration/windows/build/launch_integrated_windows.py --synthetic
```

Пакет `dist/brilliant_telegram_windows.plugin` создаётся локально и не хранится в Git. Он self-contained и включает общий Python runtime. Для тестов не нужен аккаунт, GGUF или Telegram.exe.

## 2. Нативный клиент

Скрипты сборки сохранены из проверенного Windows-окружения. Они рассчитаны на E: для pristine/staging/библиотек и F: для тяжёлых промежуточных файлов; на другой машине проверьте пути и адаптируйте их перед запуском. Сборка ресурсоёмкая. Не используйте для staging рабочий каталог обычного Telegram.

```powershell
git clone https://github.com/metawka/exDesktop.git E:\BrilliantTelegramSrc
git -C E:\BrilliantTelegramSrc checkout --detach 448b689412e49a9d5eeec00c35c2723956aeb5db
git -C E:\BrilliantTelegramSrc submodule update --init --recursive
powershell -NoProfile -ExecutionPolicy Bypass -File telegram-integration\windows\apply_native_patch.ps1
```

Скрипт копирует header и применяет patch в отдельный staging, а исходный checkout остаётся чистым. Проверьте upstream docs/building-win.md и требования к Visual Studio/CMake/Rust/Qt до подготовки зависимостей. Проверенное окружение: Visual Studio 2026/MSVC v145, Qt 6.12.0, CMake 3.31.6, Python 3.11.9, Ninja Multi-Config; staging-only workaround для отсутствующего v143. Файлы out и Qt могут размещаться на F: с junction.

Подготовка зависимостей (не запускайте на существующем рабочем staging без проверки):

```bat
telegram-integration\windows\build\run_dependency_prep.cmd
```

После подготовки 39 зависимостей задайте собственные Telegram API credentials в окружении (не коммитьте их). Тестовые API credentials upstream предназначены только для сборочного smoke, не для распространения клиента.

```powershell
$env:TDESKTOP_API_ID = 'YOUR_API_ID'
$env:TDESKTOP_API_HASH = 'YOUR_API_HASH'
.\telegram-integration\windows\build\run_native_client_build.cmd
```

Ожидаемый путь: `E:\BrilliantTelegramNativeBuild\out\Release\Telegram.exe`. Сборочный cache и бинарники не включены в репозиторий. Прямой LLD-скрипт предназначен для уже подготовленной Release-сборки, не для чистого checkout. Не запускайте параллельную линковку.

## 3. Локальные модели

Загрузите Windows llama.cpp (проверенная конфигурация b13146) из [официальных релизов](https://github.com/ggml-org/llama.cpp/releases). Распакуйте CPU runtime в `pc-benchmark/engine/cpu` и при наличии совместимой NVIDIA GPU CUDA runtime в `pc-benchmark/engine/cuda`. Скачайте Qwen3.5 4B Q4_K_M GGUF в `android-benchmark/models/Qwen_Qwen3.5-4B-Q4_K_M.gguf` либо 2B Q4_K_M в `android-benchmark/models/Qwen3.5-2B-Q4_K_M.gguf`. Модели распространяются отдельно по их лицензиям. Launcher сам не скачивает модели. Вариант 2B выбирается `--variant 2B`. Модель слушает только loopback.

## 4. ChatGPT (необязательно)

```bat
cloud-research\windows-siwc\setup.cmd
telegram-integration\windows\start_brilliant.cmd --check
telegram-integration\windows\start_brilliant.cmd --chatgpt
```

В настройках плагина «Войти через ChatGPT» открывает официальный OAuth в браузере. Если авторизация уже сохранена в проекте, выберите «Мой ChatGPT: подключить аккаунт». Выберите доступную модель, подтвердите облачный режим и отдельно согласие выбранного диалога через действия плагинов. Убедитесь, что дополнительные credits отключены, если не желаете расходов. [Официальное подключение](https://developers.openai.com/siwc/token-sharing-open-source). Авторизация не гарантирует конкретные лимиты или доступность модели.

Обычный запуск без `--chatgpt` не поднимает broker. Облачный режим не восстанавливается автоматически после перезапуска, локальные разрешения не переносятся в облако. Для отмены истории повторно вызовите её действие; для прекращения обработки отключите анализ чата. Отключение аккаунта удаляет токены проекта после подтверждения. Уже отправленный сетевой запрос нельзя гарантированно отозвать; поздние результаты не должны применяться.

## 5. Изолированный профиль и обновление

Launcher проверяет отдельный `E:\BrilliantTelegramVisualSmoke` и ownership marker. Не направляйте его на обычный Telegram/tdata. Клиент запускается с `-noupdate`. Для нового профиля подтвердите доверие и messages.read через штатный SDK UI; обхода UNKNOWN_SOURCE нет. Обновление известного пакета:

```bat
telegram-integration\windows\start_brilliant.cmd --install-only --update-plugin-from PREVIOUS_SHA256
```

Только при остановленном изолированном клиенте и с точным SHA прежнего пакета. Launcher сохраняет резервную копию. После установки запустите обычным способом. Для визуальной проверки используйте собственный специально подготовленный диалог, не публикуйте содержимое личных переписок.

## 6. Реальная проверка

Исходный Release EXE нативного патча прошёл LLD exit 0, SHA256 `7FF609870407D94D7AF64DDA9F3CD81AC6509FB28CC51BEED3B5F2083612FF18` (289 509 888 байт; локальная сборка 13.12.2026). Плагин 0.3.1-poc ранее установлен и проверен в реальном Telegram: OAuth каталог, 4 успешных API-ответа; ещё одна задача остановилась до новой зарегистрированной попытки. Кандидат 0.3.2-poc прошёл 134 автоматических теста. Независимая визуальная проверка badge/tooltip, автоматических входящих/исходящих и полной истории на настоящих сообщениях остаётся открытой. Код не публикует тексты переписок в журнал.
