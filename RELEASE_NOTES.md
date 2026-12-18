# v0.1.0

Первый самостоятельный пакет системы тестирования «Шарлотки».

- Устанавливаемый скилл Codex со всеми собственными скриптами внутри каталога.
- Запись, исследование, OCR-discovery, frozen replay, JSON/HTML/JUnit.
- Аудит IPA-коллекции, массовый smoke, изолированный save-state roundtrip.
- Защищённый телефонный сценарий, парный guest/host capture и evidence manifest.
- План/запуск lib, ARM32, TestApp и ARM64 gates в указанном checkout.
- Проверка целостности установленного пакета, source provenance, Windows/Linux CI.

ZIP содержит готовый каталог скилла. Установите Pillow из requirements.txt.
Эмулятор, IPA, SDK/LLVM, личные данные и токены не включены.

Локальные tooling-тесты и Windows TestApp прошли; ограничения и пересекающиеся
счётчики указаны в references/validation.md. Это не полная игровая приёмка.
