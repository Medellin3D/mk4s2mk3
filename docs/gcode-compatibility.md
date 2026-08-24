# G-code MK4/MK4S → MK3S: matriz, fuentes y verificación

Sesión 2026-08-21. Archivo de origen: OrcaSlicer 2.4.0, perfil
`Prusa MK4S HF` + `0.28mm DRAFT @MK4S HF0.4` + `Prusa Generic PLA @MK4S HF0.4`,
impreso en una **MK3S real** (fw Prusa-Firmware 3.14.1+8237, Einsy/Marlin,
MACHINE_TYPE "Prusa i3 MK3S" confirmado vía M115 en `podman logs mk3`).

## Matriz de compatibilidad Buddy (MK4/MK4S) → Einsy (MK3S)

| Comando Buddy | Semántica | En MK3S | Acción |
|---|---|---|---|
| `M862.1 P0.4` | check diámetro boquilla | VÁLIDO | conservar |
| `M862.3 P "MK4S"` | check modelo | **ABORTA** ("not sliced for this printer") | reescribir a `M862.3 P "MK3S"` |
| `M862.5 P2` | check g-code level (Buddy) | desconocido | eliminar |
| `M862.6 P"Input shaper"` | check feature fw | desconocido | eliminar |
| `M115 U6.1.3+7898` | offer fw update | ruido | eliminar (start MK3S lleva `M115 U3.14.1`) |
| `M555 X.. Y.. W.. H..` | print area (Buddy) | n/a | eliminar |
| `M572 S0.036` | Pressure Advance | NO soportado por Einsy (usa M900 LA) | eliminar (y `M572 S0` del end) |
| `M569 S0 E` | stealthchop/spreadcycle (Buddy) | semántica distinta en Einsy | eliminar |
| `M593 X T2 F0` | input shaper on/off | n/a | eliminar |
| `M142 S36` | heatbreak fan target | n/a | eliminar |
| `M74` (160×) | progress percent (Buddy) | n/a | eliminar |
| `M486` / `@Object...` | object cancel markers | parcial en OctoPrint; Einsy no | eliminar |
| `G29 P9/P1/P3.2/P3.13/A` | MBL Buddy (pre-purge parcial) | NO existe | reemplazar por `G80` (MBL completa) en el start |
| `M302 S160` | cold extrusion limit | permitido pero innecesario | eliminar |
| `M205 J0.01` | junction deviation | Einsy usa jerk clásico | eliminar del M205 |
| `M900 K…` / `M900 K0` | Linear Advance | VÁLIDO (end MK3S lo resetea) | conservar |
| `G28` (a secas vs `G28 W`) | home | MK3S usa `G28 W` (sin MBL) | en start MK3S |
| purge line `Y-4` | MK4S baja a Y-4 | MK3 tolera hasta **Y-3** | start MK3S usa Y-3 |
| `M201/M203/M204/M205` machine limits | OK sintaxis | valores MK4S exceden Einsy | capear (ver abajo) |

## Bloques inicio/fin MK3S correctos

Los dio el usuario (plantilla PrusaSlicer MK3S). Claves de derivación desde el
CONFIG_BLOCK del archivo origen (líneas `; clave = valor` al final):

- temps: `first_layer_temperature` (230) y `first_layer_bed_temperature` (60)
- `M221 S{100 si layer_height<0.075, si no 95}`
- `M907 E{538 si print_settings_id =~ SPEED|DRAFT, si no 430}`
- intro lines: rama `Prusament PA11` (E9/E9, Z0.3) vs normal (E9/E12.5, Z0.2)
- end: Z de parqueo = `min(max_z+1, 210)` y luego `min(max_z+49, 210)`;
  `max_z` de `; max_z_height:` del HEADER (fallback: máx `;Z:` de capa).
- start MK3S reemplaza el MBL Buddy por `G80` completo y purga en Y-3.

## Anclas del formato OrcaSlicer (para split de bloques)

Archivo típico: `; HEADER` → thumbnails QOI → (hasta ~980) machine limits
(`M201/M203/M204/M205`, `;TYPE:Custom`, checks M862, start gcode) → cuerpo
(`;LAYER_CHANGE`… capas, `;Z:`, `;HEIGHT:`, `;WIDTH:`) → `;TYPE:Custom` (end
gcode) → `; CONFIG_BLOCK_START` … `; CONFIG_BLOCK_END` (pares clave=valor).

- s0 = primera línea `M201|M203|M204|;TYPE:Custom` (inicio machine limits)
- s1 = primer `;LAYER_CHANGE` (fin del start)
- e0 = ÚLTIMO `;TYPE:Custom` (inicio del end gcode)
- e1 = `; CONFIG_BLOCK_START` o primer `; clave =` tras e0 (fin del end)
- config keys: parsear `^;\s*([a-z_0-9]+)\s*=\s*(.*)$` del bloque final
  (primer valor gana; las repeated como `wipe_tower_x` molestan)
- `\r\n` → normalizar a `\n` antes de procesar (el archivo traía `\r` suelto).
- `M117 DASHBOARD_LAYER_INDICATOR N` → `M117 Layer N/<total layer number>`.

## Límites MK3S (verificados contra perfiles oficiales)

Fuentes verificadas 2026-08-24: OrcaSlicer `Prusa MK3S 0.4 nozzle.json` +
`fdm_machine_common.json` + PrusaSlicer `PrusaResearch.ini`
(`[printer:Original Prusa i3 MK3]`, base de MK3S):

- M201: X/Y=1000 (960 stealth), Z=200, E=5000; extruding/retracting=1250.
  (Orca common trae X/Y=2000 — demasiado genérico; Einsy real manda.)
- M203: X/Y=200, Z=12, E=25 (PrusaResearch; Orca trae E=120 — usar 25).
- M204: P/R/T ≤ 1000 por eje-planner, PERO el remap es por feature (ver
  "Aceleración quality-preserving" abajo) — no cap plano.
- EEPROM Einsy stock (variants/MK3S.h, fw 3.14.1): DEFAULT_MAX_ACCELERATION
  {1000,1000,200,5000}, DEFAULT/RETRACT/TRAVEL_ACCELERATION 1250,
  silent 960, tope normal-mode 2500. Perfiles PrusaSlicer MK3 no fijan
  accel (flat) salvo 0.10mm DETAIL (infill 1000, bridge 800) y
  0.25nozzle (perimeter 500) — origen de los valores "delicados".
- M205 jerk: X/Y=8, Z=0.4, E=4.5; sin J (junction deviation).
- Volumétrico STOCK: filament_max_volumetric_speed PLA Prusa = 15 mm³/s;
  hotend MK3S ≈ 13.5 mm³/s sostenidos.
- Volumétrico CHT (2026-08-24): la MK3S de la farm lleva boquilla CHT de
  alto flujo → límite acordado 26 mm³/s (Prusa KB: CHT 20–35 mm³/s).
  El conversor calcula el cap por archivo: F = min(26/(w×h), 200 mm/s
  M203 Einsy) y lo registra en "; mk4s2mk3: print_F_cap=..." del header;
  verify() lo reutiliza. A 0.55×0.28 → 168.8 mm/s (F10128); a 0.45×0.20
  el cap lo pone el firmware (200 mm/s), no el flujo.
  Con PLA a 26 mm³/s conviene ~235–240 °C (el archivo trae 230).
- Límites firmware confirmados en foros Prusa (2026-08-24): M203 X/Y 200
  (170 stealth); M201 X/Y 1000 stock — más solo con mods y ringing severo
  (Einsy no tiene Input Shaper).

Demanda del archivo problema (MK4S HF0.4 a 230 mm/s): 0.55×0.28×230 ≈ 35
mm³/s → ~2.6x sobre el hotend MK3S. Travel 200 mm/s (F12000). Primera capa
30 mm/s (F1800). Duración tras el cap: ~2x la estimada.

## Start/End MK3S oficiales (Orca `Prusa MK3S 0.4 nozzle` vs PrusaResearch)

- Start oficial NO lleva M907; `M115 U3.13.0` en Orca, `U3.14.1` en
  PrusaResearch (usar 3.14.1 = fw real de la máquina).
- `M907 E538` va SOLO en el end, condicional
  `{if DETAIL @MK3S|QUALITY @MK3S|@0.25 nozzle MK3}M907 E538{endif}`.
- start_filament_gcode PLA MK3S: `M900 K0.05` (LA 1.5, boquilla 0.4).
- MK4S `fdm_machine_common_mk4s` before_layer_change emite
  `M201 X{interpolate_table(...)} Y{...}` (1400–2500) EN CADA CAPA —
  un guardián OctoPrint debe capear M201 en vivo, no solo feedrates.
- MK4S layer_change: `M74 W[extruded_weight_total]` (progreso Buddy) por capa.

## Fuentes de perfiles autoritativas

- OrcaSlicer (machine/print/filament por modelo y boquilla):
  `https://api.github.com/repos/SoftFever/OrcaSlicer/contents/resources/profiles/Prusa`
  (machine/*.json tienen machine_start/end_gcode, machine_max_*, nozzle).
- PrusaSlicer bundled: `https://raw.githubusercontent.com/prusa3d/PrusaSlicer/master/resources/profiles/PrusaResearch.ini`
  (secciones `[printer:…]`, `[print:…]`, `[filament:…]`; filament_max_volumetric_speed).
- Firmware real del equipo: `M115` vía API o `podman logs <c> | grep FIRMWARE_NAME`.

## Aceleración quality-preserving (2026-08-24, fuente Einsy 3.14.1)

Verificado contra el código fuente del firmware
(`Prusa-Firmware-3.14.1/Firmware/`, tag v3.14.1 de GitHub):

- Einsy SÍ parsea `M204 P/R/T` (Marlin_main.cpp:6147 case 204): el
  `M204 P4000` del MK4S se aplica de verdad.
- El planner recorta cada bloque al `M201` por-eje (planner.cpp:1301:
  `max_acceleration_steps_per_s2[i] = max_acceleration_mm_per_s2[i] * …`).
- Consecuencia: sin remap, TODO corre plano a 1000 (comportamiento stock
  de un perfil MK3S flat), y solo la 1ª capa respeta su P500 del slicer.

Remap implementado en mk4s2mk3.py (remap_m204 + type_after):

- En Orca el `M204` va SIEMPRE justo ANTES de su `;TYPE:` (verificado
  394/398 en archivo real; los 4 restantes son límites de máquina y el
  P500 de 1ª capa). El binding usa lookahead (type_after), NO el TYPE
  previo — el orden inverso produce off-by-one (bug corregido el mismo
  día en que se implementó).
- outer wall / bridge / overhang / gap infill → P800 (rango "delicado"
  Prusa: 0.10mm DETAIL bridge=800, 0.25nozzle perimeter=500).
- inner wall / infill / top / travel → P1000 (= stock MK3S).
- 1ª capa: P500 del propio slicer pasa intacta (min() la conserva).
- R (retract) y T (travel) → 1000.
- verify() ahora también rechaza cualquier M204 con P/R/T > 1000.

Histograma resultante en el archivo guía (PLA 0.2 SPEED):
222×P800 (quality), 173×P1000 (bulk), 1×P500 (1ª capa), 1×T1000.

BUG histórico dobles (corregidos 2026-08-24, mismo origen):

- Conversor: `clamp_axes` usaba RE_AXISVAL `[XYZE]` → el eje `P` de
  M204 NUNCA se capeó; el M201 X1000 era el único freno real.
- Plugin OctoPrint: `_cap_accel` token regex `^([XYZE])…$` idéntico bug
  → corregido a `[XYZEPRST]` (el settings M204 P1000 R1000 T1000 ahora
  sí aplica en vivo).
- Lección: al capear un G-code, enumerar TODAS las letras-parámetro que
  el firmware parsea para ese comando (P/R/T de M204 no son ejes pero
  son tokens de valor) — una regex de ejes no sirve para comandos con
  parámetros alfabéticos.

## Verificación post-conversión (checklist)

1. Sin `M862.3 P "MK4S"` (grep M862 → solo M862.1 y M862.3 "MK3S").
2. Sin M115 U / M555 / M572 / M569 / M593 / M142 / M74 / M950 / M302 / M862.5 / M862.6 / M17.
   (M486 SE CONSERVA: lo intercepta el plugin cancelobject de OctoPrint mk3.)
3. Todo `G0/G1` con F explícito: impresión ≤ print_F_cap del header
   (dinámico: 26 mm³/s CHT ÷ (line_width×layer_height), máx 200 mm/s),
   viaje ≤ F12000 (G0 o sin E = viaje). Primera capa ≤ F1800.
4. M201 X/Y ≤ 1000; M203 X/Y ≤ 200; M204 P/R/T ≤ 1000 y remapeado por
   feature (P800 en outer/bridge/overhang/gap; P1000 resto; P500 1ª capa).
   Histograma útil: `grep -oE "^M204 [^;]*" FILE | sort | uniq -c`.
5. Inicio: G28 W + G80; purga Y-3; fin: M900 K0, M107, M84, park X0 Y200.
6. Dry-run del conversor primero (sin -o imprime reporte y no escribe).
7. Deploy = escribir en volumen del contenedor + reiniciar → pedir OK al usuario.
