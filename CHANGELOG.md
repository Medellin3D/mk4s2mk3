# Changelog

Formato basado en Keep a Changelog; versionado semántico.

## [1.0.1] — 2026-08-24

### Conversor (mk4s2mk3.py)

- **Remap de aceleración por feature** (`remap_m204` + `type_after`):
  outer wall/bridge/overhang/gap infill → P800; inner wall/infill/top →
  P1000; primera capa P500 intacta; R/T → 1000. Antes todo corría plano
  al M201 1000 del planner. Verificado contra el fuente del Einsy 3.14.1
  (parsea M204 P/R/T; planner recorta por eje).
- **Fix regex de ejes** (`clamp_axes` / `RE_AXISVAL`): era `[XYZE]` y el
  eje `P` de M204 nunca se capeaba. Ahora `[XYZEPRST]`.
- **Fix multi-material** (`filament_settings_id`): el separador es `;`
  ('PLA;PETG'), no ','. Antes matcheaba PETG y emitía la K de Linear
  Advance equivocada (0.08 en un trabajo PLA).
- **Fix temps multi-filamento**: arrays Orca ('230,240') → primer valor;
  antes generaba `M104 S230,240` inválido.
- Cap volumétrico dinámico por archivo: 26 mm³/s (boquilla CHT alto
  flujo) ÷ (line_width × layer_height), tope 200 mm/s.
- `verify()` rechaza M204 con P/R/T > 1000.

### Plugin OctoPrint (v1.0.1)

- Mismo fix de regex `[XYZEPRST]` en `_cap_accel` (el settings
  `M204 P1000 R1000 T1000` ahora aplica de verdad en vivo).
- Deploy verificado en OctoPrint 1.11.6 / Python 3.10: cap del eje P
  confirmado en vivo (`M204 P4000 → P1000`).

### Tests

- `tests/test_regression.py`: regresión re-ejecutable; cada assert
  guarda un bug histórico (temps arrays, ';' multi-material, remap M204,
  M204 combinado P/R/T, verify interno).

## [1.0.0] — 2026-08-24

- Versión inicial: conversor offline (reemplazo start/end MK3S, drop de
  comandos Buddy, cap de feedrates volumétrico) y plugin guardián
  OctoPrint (hook queuing, settings UI).
- Matriz de compatibilidad y checklist verificados contra perfiles
  oficiales OrcaSlicer/PrusaSlicer y firmware real (M115).
