# Ограничения цели

`besm6_soc_complete.sdc.in` — токенизированный шаблон SDC.  Он не читается
OpenSTA напрямую.  `../New-TargetSdc.ps1` заполняет токены из манифеста цели,
а `../run_sta.ps1` отвергает сгенерированный файл, если в нём остался какой-либо токен или
текст-заглушка.

## Почему не использовать старый SDC напрямую?

`../besm6_complete.sdc` содержит явные значения `PLACEHOLDER` (100 MHz,
0.25 ns неопределённости, 2 ns задержек I/O).  Он документирует форму
ограничений, а не бюджет тайминга платы или библиотеки.  Запуск STA с ним
дал бы числа, которые выглядят реальными, но не имеют смысла для цели.  Поэтому строгий этап
отвергает его, пока не предоставлены реальные значения.

## Генерация

```powershell
# 1. Copy and fill the manifest (never commit a target with guessed values).
Copy-Item synth/complete/targets/target.example.json `
  synth/complete/targets/my-target.json

# 2. Generate the SDC.  Relative paths are resolved from the repo root.
pwsh -NoProfile -File synth/complete/New-TargetSdc.ps1 `
  -TargetSpec synth/complete/targets/my-target.json

# 3. Set constraints.sdc in the manifest to the generated file, e.g.
#    synth/complete/constraints/generated/my-target.sdc

# 4. Validate the whole gate without running STA.
pwsh -NoProfile -File synth/complete/run_sta.ps1 `
  -TargetSpec synth/complete/targets/my-target.json -PreflightOnly
```

Сгенерированные файлы по умолчанию попадают в `constraints/generated/`.  Этот каталог
игнорируется git, потому что сгенерированный SDC — это зависящий от цели продукт сборки.

## Используемые здесь обязательные поля манифеста

| Поле | Смысл |
| --- | --- |
| `targetName` | Короткий id цели, используемый в именах/комментариях сгенерированных файлов. |
| `constraints.clockName` | Порт такта верхнего уровня.  В текущем RTL он один: `clk`. |
| `constraints.clockPeriodNs` | Целевой период такта в ns (> 0). |
| `constraints.clockUncertaintyNs` | Бюджет джиттера + перекоса в ns (>= 0). |
| `constraints.clockTransitionNs` | Переход такта в ns (> 0). |
| `constraints.inputDelayNs` | Единая задержка входа первого этапа в ns (>= 0). |
| `constraints.outputDelayNs` | Единая задержка выхода первого этапа в ns (>= 0). |
| `constraints.inputTransitionNs` | Переход входа в ns (> 0). |
| `constraints.outputLoadPf` | Нагрузка выхода в pF (> 0). |
| `constraints.resetPort` | Имя порта сброса.  Текущий RTL: `rst`. |
| `constraints.resetStyle` | `async` или `sync`; записывается в заголовок. |
| `constraints.resetFalsePath` | Булево значение.  Устанавливайте `true` только для документированного асинхронного сброса без синхронизатора, и фиксируйте этот факт в `resetSynchronizer`. |
| `constraints.resetSynchronizer` | Путь/описание синхронизатора сброса или ясное утверждение, что его нет. |

Единый бюджет I/O подходит только для первого этапа отображённого netlist.  У
верхнего уровня много классов интерфейсов (SRAM, внешний DMA/service, образ media,
UART, IRQ, debug).  Signoff требует задержек, переходов, нагрузок и стандартов I/O
по каждому интерфейсу из данных платы и библиотеки.

## Не-утверждения

Сгенерированный SDC — вход для STA, а не свидетельство timing closure.  Ни одно
утверждение о площади, fmax, slack или аппаратном signoff не имеет силы, пока не связаны отображённый netlist
и соответствующая liberty-библиотека и не проверен полученный отчёт.
