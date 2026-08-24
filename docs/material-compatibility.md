# Compatibilidad de materiales MK4S→MK3S (verificado 2026-08-24)

Qué cambia en el G-code al laminar otros materiales y cómo los maneja el
conversor mk4s2mk3. Fuente: análisis de archivos OrcaSlicer 2.4.2 reales
+ Prusa KB (Linear Advance) + PrusaSlicer PrusaResearch.ini.

## Dónde vive la temperatura

- `first_layer_temperature` / `first_layer_bed_temperature` del CONFIG_BLOCK
  → transferidas al start MK3S (M104/M140/M190/M109).
- Tras la capa 1, Orca emite `M104 S<nozzle_temperature>` en el body
  (p.ej. 230→215 PLA) — passthrough, intacto.
- Multi-material: Orca emite ARRAYS (`230,245` para PLA;PETG) en el config.
  El conversor toma el primer valor (filamento activo). Sin el fix generaba
  `M104 S230,240` inválido.
- OJO: `filament_settings_id` usa OTRO separador — ';' ('PLA;PETG'), no
  ','. first_val divide por ',' Y ';' (bug 2026-08-24: 'PLA;PETG'
  matcheaba PETG en la tabla K y emitía K0.08 en un trabajo PLA).

## Material por material

| Material | first_layer/nozzle (typ) | bed | LA K (MK3S 0.4mm) | Notas |
|---|---|---|---|---|
| PLA | 230→215 | 60 | 0.05 | OK; volumétrico perfil 22 mm³/s < cap CHT 26 |
| PETG | 240→230 | 90 | 0.08 | OK; volumétrico 24 < 26 → velocidad nativa |
| ABS/ASA | 260→255 | 100 | 0.04 | OK hotend; farm sin enclosure = warping |
| CPE/PC | 275→260 | 100 | 0.07 | Hotend MK3S llega (fw tope 305°C) |
| Nylon/PA11/PA12 | 250+ | 90-100 | 0.08 | OK; PA11 tiene intro lines propias (ya en conversor) |
| TPU/flexible | 230 | 60 | 0 (LA off) | NO recomendado: perfiles HF MK4S asumen Nextruder; extrusor MK3S salta pasos >30 mm/s |

M572 (Pressure Advance Buddy) del perfil MK4S se dropea: PA y LA 1.5 son
algoritmos distintos, los valores NO son transferibles. El conversor emite
el M900 K de la tabla oficial Prusa KB (0.4mm).

## Otros parámetros que varían por material (todos passthrough OK)

- `filament_max_volumetric_speed`: 22 (PLA) vs 24 (PETG) — el cap CHT 26
  del conversor domina en ambos.
- Cooling: PETG usa menos fan y `slow_down_min_speed` 15 vs 20 (PLA) —
  Orca lo emite como M106 S<pct> por capa, el Einsy lo interpreta igual.
- `pressure_advance` del perfil Orca (0.02-0.036): irrelevante para Einsy.

## Regla de oro

El conversor no decide temperaturas: transfiere las del perfil de
filamento Orca. Si un material necesita temps distintas, se corrige en
el perfil del slicer, no en el conversor.
