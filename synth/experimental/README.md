# ЭКСПЕРИМЕНТАЛЬНЫЙ стенд оптимизации потока

Эти скрипты — **инструменты измерения**, а не продуктовый поток сборки.  Они были
добавлены, чтобы ответить на вопрос «может ли поток OSS Gowin вернуть LUT без изменений RTL?» только
на netlist уровня блоков.  Они никогда не синтезируют полный SoC или полный верхний уровень Tang,
и не редактируют RTL.

| Файл | Назначение |
|---|---|
| `flow_opt.ps1` | Запускает один вариант синтеза уровня блока: режим `share`, legacy `abc -lut 4` или официальный `abc9 -maxlut 8 -W 500`; записывает отображённые ячейки, wall time и пиковую RAM дерева процессов. |
| `pack_only.ps1` | Упаковывает один synth JSON с `nextpnr-himbaechel --pack-only` и сообщает упакованные LUT4/ALU/MUX2. Без размещения, без трассировки. |
| `core_ooc_experimental.cst` | Произвольные допустимые выводы `clk`/`rst` для проверки упаковки OOC. Не выводы платы Dock. |
| `besm6_print_wrapper_ooc.sv` | Маленькая обвязка print со стороны SoC (`-Block wrapper_print` / `wrapper_print_noreal`). |
| `besm6_media_wrapper_ooc.sv` | Маленькая обвязка media со стороны SoC (`-Block wrapper_media`). |

## Поведение безопасности

* один процесс Yosys/nextpnr за раз;
* приоритет ниже нормального;
* отказывается запускаться ниже `-MinFreeGB` (по умолчанию 6 GiB) и убивает дерево
  процессов, если свободная RAM хоста падает ниже `-SafetyFreeGB` (по умолчанию 1.5 GiB);
* жёсткий таймаут (`-TimeoutSec`, по умолчанию 1800 s);
* пиковая RAM сэмплируется для процесса Yosys и его дочернего `yosys-abc`.

## Примеры

```powershell
# Current board flow: no share, legacy abc -lut 4
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block core_ooc -Share none -Mapper abc

# Official-map mapper only: no share, abc9 -maxlut 8 -W 500
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block core_ooc -Share none -Mapper abc9

# Per-module share (FPU only, --keep-hierarchy), legacy abc
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block core_ooc -Share module -ShareModule 'besm6_fpu_unit*' -Mapper abc

# Pack one produced JSON (cheap LUT4/ALU/MUX2 check)
pwsh -NoProfile -File synth/experimental/pack_only.ps1 `
  -Json <out-dir>\besm6_core_pipe_ooc.json -Tag my-variant

# Hosted service blocks (print/media synthesis investigation)
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 -Block print -Mapper abc9
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 -Block media -Mapper abc
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 -Block print_noreal -Mapper abc9
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 -Block wrapper_print_noreal -Mapper abc9
```

`-Coarse official` дополнительно использует строгую легализацию DFF GW5A
(только `DFFCE/DFFPE/DFFRE/DFFSE`), что делает `synth_gowin -family gw5a`.
`-Coarse current` сохраняет обобщённый набор `dfflegalize` потокa платы.
Результаты и рекомендация — в
[`docs/flow-optimization.md`](../../docs/performance.md).

## Область охвата

* `fpu` = `besm6_fpu_unit` (маленький);
* `core_ooc` = `besm6_core_pipe_ooc` (базовая линия P&R 24,967 LUT4 после трассировки);
* без полного SoC / полного верхнего уровня Tang;
* отображённые счётчики — ячейки Yosys, а не утилизация после размещения/трассировки.  Счётчики
  только упаковки помечены отдельно, потому что упаковка отличается от трассировки.
