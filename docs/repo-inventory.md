# Инвентаризация репозитория (снимок)

**Дата: 2026-12-07.** Это снимок состояния, а не канонический статус проекта.
Статус гейтов — [`release-checklist.md`](release-checklist.md), измерения —
[`performance.md`](performance.md). Ничего здесь не удаляется автоматически.

## Активные процессы

- `nextpnr-himbaechel` — seed-screen интегрированной 64K-сборки
  (`fix/138k-pnr`, tail policy); тяжёлый lock занят.
- Остальные агенты работают только с Icarus/кодом; рефакторинг-ветки
  **приостановлены** до R0.

## Рабочие деревья (worktree)

| Каталог | Ветка | HEAD | Dirty | master..HEAD | Примечание |
|---|---|---|---:|---:|---|
| `b6-rtl-ee` | `master` | `9397947` | 1 | 0 | незакоммиченный `AGENTS.md` — не трогать |
| `-138k-pnr` | `fix/138k-pnr` | `d11e8e5` | 0 | 7 | активный P&R; артефакты, не в Git |
| `-integ` | `integ/138k` | `bb4075e` | 0 | 0 | **отстаёт от master на 6**; синхронизировать после мержей |
| `-r0verif` | `verif/r0-evidence` | `8dd6c46` | 4 | 0 | soak/SD-writeback агент ещё пишет |
| `-138k-clock` | `feat/138k-32k` | `d847f05` | 0 | 0 | 32K-профиль влит |
| `-138k-timing` | `opt/138k-timing` | `2b3a585` | 0 | 0 | formatter split + VGA recipe влиты |
| `-138k-lut` | `opt/138k-lut` | `4cfa1c9` | 0 | 0 | E1/E2 влиты |
| `-corepipe` | `perf/core-fetch` | `a3993ec` | 0 | 4 | **held**: retime +0.213 CPI, не влит |
| `-printfmt` | `perf/video-page-ram` | `6adfea2` | 0 | 0 | page-RAM влит |
| `-fanout` | `perf/fanout-reset` | `f4b7363` | 0 | 0 | reset-репликация влита |
| `-ecp5` | `eval/ecp5-fit` | `69a0d9e` | 0 | 0 | fit-оценка влита |
| `-simfast` | `perf/sim-fast` | `48b86ff` | 0 | 0 | hybrid cache/watchdog влиты |
| `-vidfast` | `perf/video-verilator` | `a905766` | 0 | 0 | video harness влит |
| `-math` | `feat/hosted-math-synth` | `beccb36` | 0 | 0 | RTL-сувжение влито; synth ждёт lock |
| `-refvideo` | `refactor/video-split` | `9397947` | 0 | 0 | **paused**, пустая |
| `-refmedia` | `refactor/media-split` | `9397947` | 0 | 0 | **paused**, пустая |
| `-refcore` | `refactor/core-split` | `9397947` | 0 | 0 | **paused**, пустая |
| `-138k-area` | `opt/138k-area` | `a6167fd` | 0 | 2 | исторический area-эксперимент |
| `-138k-full-meas` | `meas/138k-full` | `1ba7647` | 0 | 1 | исторические измерения |
| `-60k-min` | `meas/60k-min` | `dcaeef9` | 0 | 1 | 60K NO-FIT измерен |
| `-arrow-menu` | `feat/arrow-menu` | `baf006d` | 0 | 0 | влит |
| `-debug-mem` | `feat/debug-mem` | `4123366` | 0 | 0 | влит |
| `-native-monsys` | `feat/native-monsys` | `ca1ced5` | 0 | 0 | влит |
| `-sd-loader-stream` | `feat/sd-loader-stream` | `12b5110` | 0 | 2 | эксперимент, не удалять без владельца |
| `-sim-screens` | `feat/sim-screens` | `7896446` | 0 | 0 | исторический |
| `%TEMP%/opencode/b6-base-wt` | detached | `3e2cd4c` | 0 | — | временный, не трогать |

## Ветки вне worktree, но с уникальными коммитами

- `opt/138k-area` (+2), `meas/138k-full` (+1), `meas/60k-min` (+1),
  `feat/sd-loader-stream` (+2), `fetch-control` (+1), `docs/edu-manual` (+1).
- Не удалять: коммиты могут содержать незаменимые измерения/эксперименты.

## Артефакты вне Git

- `b6-rtl-ee-138k-pnr/fpga/tang138k/logs/138k-8m33*/` — routed JSON (~372 МБ),
  `.fs` 41 746 156 B, SHA `F37118BF…67FC88`, summary/report/logs.
- `b6-rtl-ee-138k-full-meas/fpga/tang138k/logs/` — исторические прогоны.
- Verilator/hybrid сборки — в `%TEMP%/opencode/...`.
- Большие артефакты не коммитить; фиксировать путь, SHA-256 и scope в
  evidence manifest (см. [`build-profiles.md`](build-profiles.md)).

## Снимок 2026-12-09: worktree/branches (report-only)

Проверка выполнена фоновым агентом; **ничего не удалялось**. Действие по всем
строкам — «оставить».

- `git worktree prune --dry-run -v` — **пусто** (нет prunable-деревьев), exit 0.
  Все каталоги из `git worktree list` существуют.
- Активные/грязные (не удалять): `-agent-filelists` (3), `-agent-profile-tests`
  (1), `-agent-service-tests` (1), `-layers` (241), `-opt-l1long` (4),
  `-ref-core-reset` (1), `-ref-docs` (1), `-ref-layering` (187). У всех — свои
  незакоммиченные изменения; подтверждения владельца нет.
- Чистые, но нужные: `-opt-job2048` (-90), `-opt-monitor` (0/0), `-opt-ossoc`
  (-31), `-refmedia`/`-refvideo` (-160), `%TEMP%/opencode/b6-base-wt`
  (detached, база сравнения) — оставить.
- Текущее дерево `b6-rtl-ee`: ветка `opt/bg-backlog` (фоновые подзадачи),
  dirty 1 (untracked `verilator/hybrid/dist/dist.7z`, не коммитить).
- Локальные ветки: 10 не влиты в `master`; влитых много, но по правилу 4 они
  не удаляются автоматически. Веток с `gone` upstream нет.
- **Замечание по здоровью репозитория (не чинилось):** `git count-objects -v`
  сообщает `warning: no corresponding .pack` для ряда `pack-*.idx` в
  `.git/objects/pack`. Это потенциально неполное состояние pack-файлов; `gc`,
  repack и удаление `.idx` в фоне **не выполнялись** (риск для активного
  агента). Передать владельцу для проверки `git fsck` в спокойном окне.

## Правила

1. Не запускать `git clean`, `reset --hard` и принудительное удаление worktree.
2. Worktree удалять только после подтверждения владельца и проверки, что
   артефакты сохранены.
3. `master` — проверенное интеграционное дерево; `integ/138k` — следующий
   кандидат; `fix/**`, `feat/**`, `perf/**` — короткие тематические ветки;
   `meas/**` — воспроизводимые эксперименты.
4. Ветка с незавершённым экспериментом не считается ненужной только потому,
   что её старые коммиты уже в `master`.
5. Push — только по явной просьбе.
