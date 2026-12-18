# Шарлотка: система тестирования игр

Подключаемый скилл Codex и исполняемые инструменты проверки Super Duper / touchHLE.
Снимок действующей системы от 18 декабря 2026 года, а не новый эмулятор.

В комплекте: запись ввода через панель, визуальные контрольные точки, повтор
сценариев, исследование подготовленной карты, OCR-построение карты текстовых
меню Windows, JSON/HTML/JUnit, мультитач/виртуальный SDL-геймпад, защищённый
ADB-запуск, парные кадры до/после презентации, сравнение логов и performance A/B.
Есть запуск проверок ядра/ARM32/TestApp/ARM64 в отдельно установленном проекте.
Также включены read-only аудит IPA-коллекции, массовый smoke и изолированный
save-state roundtrip. В упакованном sweep запрещены прежние рабочие папки.

## Подключить к Codex

Попросите встроенный skill-installer:

> Установи скилл из joewebkid/charlotka-game-testing, путь skills/charlotka-game-testing.

Либо скопируйте **весь** каталог `skills/charlotka-game-testing` в каталог
пользовательских skills вашего Codex. Все зависимости скилла находятся внутри
этого каталога. Перезапустите Codex или обновите список навыков.

Пример запроса:

> Используй $charlotka-game-testing. Проект в /path/to/SuperDuper,
> приложение в /path/to/game.ipa. Сначала проверь окружение, затем запиши
> проверку первого уровня и повтори её из изолированной копии данных.
> Телефон пока не используй.

Скилл не разрешает себе установку APK, управление занятым телефоном,
публикацию пользовательских отчётов или удаление сохранений.

## Запустить без агента

Python 3.11+, Pillow. Для реального ПК-прогона нужна Windows с графической
сессией и диагностическая сборка эмулятора; для панели — Tkinter,
для OCR — установленный язык Windows OCR. Linux CI проверяет фикстуры,
а не графику игры.

```sh
python -m pip install -r skills/charlotka-game-testing/requirements.txt
python skills/charlotka-game-testing/scripts/testing.py doctor
python skills/charlotka-game-testing/scripts/testing.py selftest --out artifacts/selftest-01
python skills/charlotka-game-testing/scripts/testing.py --help
```

`selftest` не обращается к телефону и не требует IPA. Создаёт новую папку;
проверяет запись/исследование/повтор, отрицательный контроль, десять повторов
и фоновый процесс. В Windows также проверяется панель записи.

Для игры укажите checkout с ресурсами и путь к диагностическому exe:

```sh
python skills/charlotka-game-testing/scripts/testing.py --project-root /path/to/SuperDuper discover --app /path/to/game.ipa --exe /path/to/superduper.exe --out artifacts/discovery-01 --timeout 120 --max-states 5 --max-actions 12 --option=--preferred-languages=en
```

Discovery самостоятельно ищет **текстовые меню**, а не проходит произвольный
бой. Для динамической сцены подготовьте карту с проверками либо запишите ввод
через панель. [Рабочий процесс](skills/charlotka-game-testing/references/workflow.md).

## Что не входит

IPA/APK, чужие игровые ресурсы, личные сохранения, токены, SDK/LLVM, готовое
ядро и результаты с телефонов не распространяются. Ресурсы шрифтов/dylib
берутся из указанного checkout; ядро и его тесты не подменяются копией из скилла.
Доступный набор проверок сначала показывает `doctor --project-root ...`.

Фикстура PASS, сборка PASS, видимое меню и полная играбельность — разные результаты.
Производительность/звук/тач Android принимаются на физическом устройстве в
оптимизированной сборке. Удаление файла ввода не является ACK успешного действия.

## Происхождение и лицензия

Инструменты извлечены из [SuperDuper](https://github.com/joewebkid/SuperDuper),
производного от touchHLE. MPL-2.0; исходные notices сохранены. Файл
`skills/charlotka-game-testing/references/source-manifest.json` фиксирует хэши
включённых файлов и ревизию исходного checkout. Незафиксированные изменения
checkout обозначены отдельно: хэш снимка важнее одного имени коммита.

`selftest` проверяет переносимость пакета; это не сертификация совместимости игр.

[Проверенный объём](skills/charlotka-game-testing/references/validation.md) ·
[Скилл](skills/charlotka-game-testing/SKILL.md) ·
[Протокол runtime](skills/charlotka-game-testing/references/runtime-contract.md).
