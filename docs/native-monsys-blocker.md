# Native MONSYS blocker

Дата: 01.12.2026. Базовая точка: `9cf0ca1`. Это **точный внешний blocker**
native MONSYS, а не недоказанный RTL-баг.

## Что уже сделано в RTL

- Native dispatch: `*63` уходит на guest vector `0x140+opcode`, hosted service
  не выбирается.
- Guest supervisor return ABI:
  - `IJ reg=2` → M26, `IJ reg=3` → M27;
  - saved H/C-active (историческое ApplyC; `c_active`)/mode/privilege;
  - C не восстанавливается, как в C#.
- Directed tests: native handler, IRQ, MMU-translated case.
- Hosted MONSYS cold-boot/job path не изменён и остаётся proven path.

## Что сделано в C# bridge

`tools/CSharpBridge` получил `--native-hardware` /
`BESM6_EXECUTION_MODEL=hardware`:

- native `word50` memory (`raw50`);
- typed native retire trace;
- final memory/IO;
- raw native program доходит до STOP;
- hosted default не изменён.

## Точный native MONSYS blocker

Native bridge run для `examples/assem.dub`:

```text
seq=0 Vtm at 0o77773 K=0o2010 H=0 -> K=0o2010 H=1
seq=1 *70 at 0o3002  K=0o2010 H=1 -> K=0o570  H=0
```

На `0o570` память содержит default raw word; левое control-поле
`0x2000000000000` невалидно. Дальше выполнение не продвигается:
`instructions=2`, final `K=0o500`, `nativeMonsysCompleted=false`.

Причина в C# reference:

1. `MonsysBootstrapper.Boot()` монтирует MONSYS tape 24 и вызывает
   `MapDrumToDisk(17, 24, monsysDisk)`.
2. `MapDrumToDisk` реализован в `HostedStorageService` /
   `ExtracodeHandler`, то есть в hosted path.
3. Native `SupervisorIoController` поддерживает только:
   - disk units `0..15`;
   - drum controllers `0..1`.
   Нет disk 24, drum 17 physIo mapping и job-drum media path.
4. `MachineDeviceConfiguration` не имеет полей для disk 24, drum 17,
   raw drum image или MONSYS `TapeImage`.
5. Native E70 уходит на guest vector `0o570`, который не заполнен.

Проверено: machine JSON с реальной hosted-memory snapshot тоже не решает
проблему — схема не содержит supervisor state, page protection, device state,
disk 24/drum 17 и job-drum.

## Что нужно для настоящего native MONSYS

Это изменения **C# reference**, не RTL:

1. Native hardware E70 service или hardware-mode host-service hook, чтобы E70
   disk/drum не уходил безусловно на `0o570`.
2. Расширить native media config:
   - disk 24 / MONSYS image;
   - drum 17 physIo mapping;
   - job drum 1 и дополнительные диски.
3. Native bootstrap hook для `MonsysBootstrapper` перед hardware execution,
   либо готовый native MONSYS machine image со всеми media.

Без этого native MONSYS 100% недоказуем; bridge и RTL не должны изобретать
media mapping или фальшивый native trace.

## Scope decision (01.12.2026)

Full native MONSYS OS boot **не требуется** для текущей приёмки. C# reference
не изменяется. Acceptance native-направления ограничен RTL dispatch/ABI и
directed tests; functional acceptance идёт через hosted MONSYS/примеры:
загрузка, печать и правильный счёт.

## Текущий статус

- Native RTL ABI: **done, directed tests**.
- Native C# raw hardware: **works**.
- Native MONSYS job: **blocked at reference media/bootstrap path**.
- Native OS boot: **not proven**.
- Hosted MONSYS `*assem` job: proven exact, 880 206 retire boundaries.
- `hardwareOsBootProven=false`, `timingStatus=unknown`.
