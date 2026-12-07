# Статус RTL (указатель)

Канонический статус находится в [`verification.md`](verification.md),
[`performance.md`](performance.md) и
[`release-checklist.md`](release-checklist.md). Этот файл хранит
машиночитаемые консервативные маркеры, которые проверяет набор тестов.

verified=false
hardwareOsBootProven=false
timingStatus=unknown

Полностью маршрутизированный **measurement-top** битстрим полной машины
существует (SoC 8,33 МГц / попытка pixel 25 МГц). Маршрутизированный timing
по доменам **не закрыт**: `clk_soc` 8,603 МГц проходит 8,333, `clk_pix`
19,206 МГц не проходит 25 МГц в pre-E1 netlist; интегрированная пересборка
(E1 + page RAM + reset replication) показала 29,18 МГц pixel pre-route и
находится в маршрутизации. Битстрима платы, прогона на плате и аппаратных
заявлений нет.
