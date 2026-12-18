# Диагностический контракт runtime

Пакет подключается к совместимой сборке SuperDuper/touchHLE, а не добавляет
хуки в произвольный exe. В проекте ориентируйтесь на:

- `src/window/diagnostic_input.rs`: файловый указатель/виртуальный SDL-геймпад;
- `src/window.rs`: ввод через обычные UIKit события и обратную геометрию;
- `src/frameworks/opengles.rs`: запрос кадра;
- `src/frameworks/opengles/eagl/paired_capture.rs`: guest + host одного present;
- `src/frameworks/opengles/eagl.rs`: подключение к GLES и вывод кадра;
- `tests/integration.rs`, `tests/support/guest_runner.rs`: гостевые ABI-тесты.

Для desktop диагностический ввод включён в Debug либо через feature
`desktop-diagnostic-input`. Проверьте Cargo features своего checkout.
Не включайте подробный trace глобально для измерения производительности.

## Файловый ввод

Перед запуском **своего** процесса задаются пути в новой песочнице:

```
SUPERDUPER_DIAGNOSTIC_POINTER_REQUEST=<sandbox>/pointer.json
SUPERDUPER_DIAGNOSTIC_GAMEPAD_REQUEST=<sandbox>/gamepad.json
SUPERDUPER_FRAME_CAPTURE_REQUEST=<sandbox>/frame.request
SUPERDUPER_FRAME_CAPTURE_OUTPUT=<sandbox>/frame.ppm
```

Pointer request: `{"phase":"down","x":120,"y":200,"space":"host","finger":0}`.
Затем move/up; отпускайте все пальцы. `space=uikit` допустим только при
известной гостевой геометрии. Файл до 1024 байт, finger 0–9; text до 256 UTF-8
байт без NUL. Файл удаляется после потребления, в том числе при ошибке разбора:
это не положительный ACK. Эффект проверяется кадром/состоянием/журналом.
События геймпада и их timing описаны в упакованном руководстве JSONL.

Обычный marker `capture` возвращает PPM; capture source может быть EAGL или
composition. Автоматический поворот OCR не заменяет проверку изображения
после host presentation. Для UIKit-overlay иногда нужен composition capture.

## Парные кадры direct ES1

Marker: `paired-es1 ID`, ID содержит 1–64 ASCII буквы/цифры/дефис/underscore.
У текущего runtime файлы называются `frame.ID.guest.ppm`, `frame.ID.host.ppm`,
`frame.ID.json`, возможно `frame.ID.state.json` или `frame.ID.error.json`.
Повтор ID запрещён. Manifest опубликован после изображений, содержит
`captureProtocol=paired-es1-v1`, `route=direct-es1`, id/frameId, viewport,
orientation, SHA-256 и размеры обоих изображений, hostErrorsBeforeRead.

`scripts/paired-frame.py --request MARKER --output OUTPUT_PPM --id UNIQUE
--out NEW_DIR --timeout 15` запрашивает пару у уже запущенного собственного
диагностического процесса, проверяет ID/хэши/размеры и сохраняет PNG для просмотра.
Другие маршруты (ES2, compositor) могут вернуть error.json: это **blocked**,
не чёрный кадр и не успешная проверка. Непустые hostErrors требуют разбора.
Инструмент не запускает игру, не меняет её память и не включает обходы.

Логи/снимки ядра могут раскрывать адреса и пути. Не включайте реальные
дампы/IPA/учётные данные в публичный репозиторий скилла.
