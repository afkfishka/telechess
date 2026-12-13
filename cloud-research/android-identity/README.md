# БРИИИЛИАНТ: нативный Android ChatGPT-клиент для Samsung Galaxy A55

Статус 11.12.2026: Android-приложение включает отдельное офлайн-пространство для переписок. В нём можно вручную ввести диалог или явно выбрать Telegram Desktop JSON через системный файловый picker, назначить целевое сообщение, вручную выбрать шахматную категорию, написать объяснение, сохранить данные в приватном хранилище приложения и экспортировать JSON в выбранное пользователем место. Импорт ограничен 10 МБ и 10 000 сообщений. Импортируемый файл читается локально, сетевой код не вызывается. Категории: brilliant, great, best, excellent, good, book, inaccuracy, mistake, miss, blunder, none. Это ручная разметка, автоматическая ИИ-оценка не выполняется.
Official mobile flow requires a registered public OAuth client, exact HTTPS App Link, domain association and an OAuth/OIDC compliant SDK. The OSS dynamic client documentation explicitly uses desktop loopback; do not assume the same plan scopes are approved for mobile public clients.

Sources (checked 2026-12-11):
- https://developers.openai.com/siwc/native-mobile
- https://developers.openai.com/siwc/request-client-id
- https://developers.openai.com/siwc/token-sharing-open-source/sign-in
- https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference

APK: C:\Users\USER\Documents\Chat to Codex\БРИИИЛИАНТ\cloud-research\android-identity\dist\brilliant-identity-debug.apk
Размер 1 221 630 байт, SHA256 41FD1DB2D2CC0E88794C3224BDABB0243A491F80F4527D4E2EE7EC10EB462563.

Запуск сборки: build-android.cmd (8 JUnit + APK). Для установки и запуска на подключённом A55: build-android.cmd -InstallOnA55. Первичная установка уже выполнена успешно через ADB: adb install Success, am start org.brilliant.identity/.MainActivity, pidof подтвердил работающий процесс. Скрипт создаёт только отдельную копию исходников на E: из-за ограничения Android Gradle Plugin 8.7.3 на кириллицу в пути к домашней папке; основные файлы остаются в C:\Users\USER\Documents\Chat to Codex\БРИИИЛИАНТ. Проекты других приложений и данные других Android-задач не трогались.

Инструменты Android на диске E:\BrilliantAndroidTools: JDK17 (jdk\jdk-17.0.21.1+2), Gradle8.10.2 (gradle\gradle-8.10.2), Android SDK35 (sdk) и gradle-cache. Не засоряют C:/D:.

Для будущей законной авторизации требуется зарегистрированный именно мобильный public OAuth client, согласованный scope для ChatGPT plan usage, реальный HTTPS callback host и подтверждённый App Link: разместить /.well-known/assetlinks.json на собственном домене с package ID и SHA256 сертификата подписи APK, проверить App Link verification на A55, отдельно запросить разрешение пользователя на вход. Без этого CLIENT_REGISTERED_AND_REVIEWED, APP_LINK_DOMAIN_VERIFIED, MOBILE_PLAN_USAGE_APPROVED в MobileConfig.java остаются false; сетевой gate отклоняет все онлайн-запросы. Никогда не копировать desktop issued client ID/токены Windows в Android. Для включения требуется независимый security review собственного Java OAuth/OIDC кода и повторная сборка/проверка.

Офлайн-рабочее пространство доступно с главного экрана кнопкой «Открыть офлайн-анализ переписок». Telegram экспорт открывается только после нажатия «Импортировать Telegram JSON…» и выбора файла пользователем; приложение не получает доступ к Telegram БД и не читает папки автоматически. Локальный JSON хранится в app-private files, не содержит токенов. Экспорт запускает системный ACTION_CREATE_DOCUMENT. В OfflineWorkspaceActivity нет облачных/LLM вызовов.

Локальный GGUF inference не подключён: в доступном Android-модуле не обнаружен готовый совместимый llama.cpp runtime или модель GGUF. Встраивание нового native runtime/NDK и добавление модели требует отдельной проверки совместимости и ресурсов. Поэтому оценки всегда только ручные; автоматические результаты не имитируются.

Готовый код: MainActivity (нативный интерфейс входа, моделей, локального предпросмотра, анализа только фиксированного вымышленного эпизода, отмены, локального учёта и выхода), Chrome Custom Tabs (не WebView), PKCE-S256/state/nonce/одноразовый callback, exact HTTPS App Link, NetworkCore с pinned OpenAI endpoints, verified issuer/JWKS/JWT RS256/ES256, привязка subject/client, проверка фактически выданных scopes, обновление и crash-safe rotation refresh-токена; Vault на AES-GCM AndroidKeyStore, восстановление/очистка. Код готов для доработки после официального mobile approval; это ещё не независимо прошедший production security audit. Прошлые токены из ChatGPT Windows или Android ChatGPT-app не читаются.

Облачный анализ при допуске клиента требует на каждый запрос три действия: галочку разрешения Plus, отдельное подтверждение выключения дополнительных платных credits, затем кнопку подтверждения в диалоге. Только фиксированный вымышленный 3-message JSON без ввода реальных переписок. Responses store:false, stream:true и только model slug из полученного после авторизации списка; SSE требует response.completed; 5-польный JSON проверяется target/author/evidence, объём ограничен, отмена через AtomicBoolean. LocalUsage хранит только число попыток и количество токенов, если API их вернул, а не процент или остаток Plus. Не более 8 попыток в сутки, 30 секунд между запросами, 1 active inference. Отмена не гарантирует, что провайдер не израсходовал квоту. Нет платного fallback, API-ключа, Telegram доступа или офлайн-GPT.

Сборка проверена: build-android.cmd обрабатывает toolchain JDK17/SDK35/Gradle8.10.2 на E:, выполняет :app:testDebugUnitTest :app:assembleDebug и копирует APK обратно в dist. 8/8 JUnit PASS (RSA/JWT/ES256/nonce/issuer/audience/expiry/tamper/SSE/JSON/gate); устройство SM_A556E по ADB: установка и запуск подтверждены. При этом native OAuth-провайдер и реальная мобильная квота ещё не проверены и не могут быть включены без разрешений OpenAI.

Структурная проверка: powershell.exe -NoProfile -ExecutionPolicy Bypass -File tests\check.ps1. Она проверяет исходники и fail-closed флаги, но не заменяет JUnit и runtime security review.
