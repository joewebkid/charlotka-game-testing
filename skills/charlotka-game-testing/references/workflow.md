# Режимы и границы проверки

## Окружение

Запускайте команды из каталога скилла, либо используйте абсолютный путь к
скрипту. `--project-root` у главного launcher идёт **перед** названием команды.
Внешний checkout должен содержать ресурсы и совместимый диагностический exe.
Проверка исходного файла в doctor не доказывает, что именно этот код собран.
Записывайте SHA-256 реально запущенного exe/APK/IPA и хэши включённых патчей.

`python scripts/testing.py selftest --out NEW_DIR` проверяет инструменты
на синтетической игре. Ни телефона, ни IPA, ни сборки ядра не запускает.
`selftest --desktop-exe EXE` дополнительно требует `--project-root PROJECT`
и существующий `PROJECT/tests/TestApp.app`; TestApp не входит в пакет.

## Выбор сценария

| Задача | Инструмент | Что подтверждается |
|---|---|---|
| Есть frozen-маршрут | `clickmap --map ROUTE --app IPA --exe EXE --out NEW_DIR` | Только шаги с проверенными checkpoints |
| Показать прохождение | `record --map UI_MAP ...` | События панели, затем независимый повтор |
| Найти путь по готовой карте | `explore --map UI_MAP ...` | Выбранный путь; не всё покрытие |
| Найти текстовые пункты Windows-меню | `discover --max-states N --max-actions N ...` | Найденные/повторённые OCR-переходы |
| Поворот/тач/белый текст | Парный guest/host capture | Какой этап рисования расходится |
| FPS/хрипы | Release и конкретный телефон | Замеры сцены плюс отдельное прослушивание |

CLI каждого инструмента доступен через `python scripts/testing.py COMMAND --help`.
`record`/`explore`/`replay` имеют `--timeout`, `--max-actions`, `--sandbox`,
`--background` (для панели интерактивная запись остаётся в foreground).
`clickmap` — старый формат маршрутного файла; `UI_MAP` — карта состояний.
Не смешивайте их: `validate` проверяет UI_MAP, `clickmap --validate` маршрут.

Подробности JSON/events/OCR: [руководство](../scripts/harness/dev-docs/testing/README.md).
Искусственное приложение `scripts/harness/dev-scripts/tests/fixtures/offline_game.py`
создаёт собственные эталоны и события. Только два опубликованных TestApp-кадра
включены как дополнительные примеры; скриншотов коммерческих игр в пакете нет.

## Проверки ядра

```
python scripts/core-gates.py --project-root PROJECT --target-dir CACHE --out NEW_DIR --gate lib --gate arm32 --gate testapp --gate arm64
```

По умолчанию это **план команд**, ничего не компилируется. Добавьте `--execute`
после проверки toolchain/ресурсов. Windows требует настроенного MSVC, clang,
Boost/SDL-зависимостей; гостевые тесты — проекта LLVM/common SDK. Android check
требует cargo-ndk, NDK и Rust target. Версию Rust берите из проекта/окружения;
`--toolchain` задаёт её явно, `--features` по умолчанию `arm-interpreter`.
На Linux при необходимости выставьте `RUSTFLAGS=-C link-arg=-latomic`.
У Android-gate исключаются Windows-only ARM_INTERPRETER_INCLUDE/CC, чтобы
заголовки MSVC случайно не попали в Android-сборку. Посторонние процессы не закрываются.
Исполнитель пишет команды/статусы/логи и прекращает серию при первой ошибке.
Отмена тяжёлой сборки не означает её безопасное завершение: проверьте процессы
используемого toolchain, прежде чем начинать следующую.

API/ABI-тесты и движок остаются в подключаемом checkout. Иначе копия тестов
в отдельном скилле быстро перестала бы соответствовать проверяемому ядру.
Этот репозиторий не заменяет исходники тестов или SDK под свои версии.

## Телефон

Не подключайтесь по старым IP из отчётов. `adb devices -l`, затем явный serial.
Не использовать чужой занятый экран, не очищать app data и не удалять пакет.
Guard `scripts/harness/dev-scripts/with-phone-game-test.ps1` принимает
`-Serial`, `-AdbExe`, `-Package org.superduper.debug`, `-Test { ... }`.
Он требует unlocked/awake/home, в `finally` останавливает выбранный пакет.
Внутри `-Test` перед каждым кадром вызовите `Assert-PhoneGameForeground`.
Это PowerShell-обёртка сценария, не автоматическая установка APK.

```
& scripts/harness/dev-scripts/with-phone-game-test.ps1 -Serial SERIAL -AdbExe ADB -Package org.superduper.debug -Test {
    # Здесь разрешённый запуск конкретной игры.
    Assert-PhoneGameForeground
    # Снимок выбранного экрана и ограниченный журнал.
}
```

Mock-проверка guard не обращается к устройству:
`powershell -NoProfile -File scripts/harness/dev-scripts/tests/test-with-phone-game-test.ps1`.
APK installation, backup/restore и действия с библиотекой не делаются скиллом
автоматически. Измеряйте в отдельном оптимизированном тестовом пакете, когда
проект его поддерживает. Не принимайте debug FPS за release FPS.

## Отчёт и передача

Сохраняйте статусы `not_run`, `blocked`, `observed`, `verified`, `failed`
раздельно. Инфраструктурная ошибка не понижает совместимость игры автоматически.
Для игры перечислите меню, уровень/сцену, действия, save/restart, звук,
картинку, FPS и устройство. Не ставьте автоматическую оценку всему приложению.

`scripts/evidence.py --root RESULTS --out NEW_BUNDLE --file report.json
--file scene.png --file stderr.log --build EXE --app IPA --note "проверенная сцена"`
копирует **только явно выбранные файлы** и связывает их хэшами. EXE/IPA
не копируются, только хэшируются. Manifest не заменяет прочитанный лог и
проверку кадра. Логи могут содержать персональные данные: пакет private до
ручной проверки, публикация в GitHub/Telegram не выполняется.

Performance A/B: `testing.py performance --help`. Требуются совпадающие
условия из metadata и один epoch, статистика p50/p95/p99 не равна guest FPS.
`testing.py compare-logs OLD NEW --out NEW_DIR` сравнивает диагностические
группы, но не устанавливает причину регрессии.

Legacy `clickmap.ps1` использует реальный desktop input с foreground-check.
Предпочитайте Python `run-clickmap.py`, который не перемещает системный курсор.
GOF1 `capture-gof1-pair.py` оставлен как точный специализированный инструмент
под GOF 3D 1.1.5, **не** универсальный сборщик любой игры. Его нельзя запускать
на чужой игре заменой названия в одном поле.

## Коллекция и save states

`testing.py audit --help` читает локальные IPA/Mach-O, идентифицирует версии,
архитектуры, cryptid и дубли. Ничего не извлекает и не расшифровывает.
Аудит не устанавливает runtime-совместимость.

Windows `testing.py --project-root PROJECT sweep -AppsDir COLLECTION -Exe EXE
-WorkDir NEW_WORK -ArtifactsDir NEW_RESULTS` выполняет старый массовый smoke.
В упакованной версии WorkDir и ArtifactsDir обязательны и должны быть новыми.
Не используйте движение картинки как доказательство рабочего управления.
Оценки whole-game из этого sweep не следуют.

`testing.py --project-root PROJECT save-state -Ipa IPA -Exe EXE -Label test`
использует новый sandbox и OpenAL null sink, проверяет capture/restore/roundtrip.
`testing.py validate-save RUN_DIR` разбирает уже снятый пакет. Блокер графических
ресурсов или неготовая поддержка снимка остаются blocked, не обходятся скиллом.
Это не проверка слышимого звука и не эквивалент обычному игровому сохранению.
