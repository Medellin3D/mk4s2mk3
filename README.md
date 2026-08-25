# mk4s2mk3 — Conversor y guardián G-code Prusa MK4S → MK3S

Convierte G-code laminado para **Prusa MK4/MK4S** (firmware Buddy) a G-code
seguro para **Prusa i3 MK3S/MK3S+** (Einsy, fw 3.x), y vigila en vivo desde
OctoPrint por si alguien manda un MK4S crudo a la máquina equivocada.

Nacido en la granja de impresión de [Medellín 3D](https://medellin3d.com):
dos flotas, archivos cruzados, y un firmware distinto en cada lado.

```
MK4S crudo ──▶ mk4s2mk3.py ──▶ archivo _MK3S.gcode ──▶ OctoPrint ──▶ MK3S
                     │                                    ▲
                     │                                    │
                     └── offline, verificado         plugin guardián (en vivo)
```

## Por qué existe

Imprimir G-code MK4S en una MK3S **no falla visiblemente al inicio** — falla
a media impresión o congela el puerto serie:

| Problema | Síntoma | Solución del conversor |
|---|---|---|
| `M862.3 P "MK4S"` | La MK3S **aborta** ("not sliced for this printer") | Reescribe a `M862.3 P "MK3S"` |
| `M109 T0 R170` (start MK4S) | **Deadlock serial**: Einsy deja de mandar `ok` → loop `Resend:` infinito, job congelado | Start MK3S nativo (G28 W + G80, purga Y-3) |
| `M204 P4000` (accel MK4S) | Einsy lo aplica de verdad; el planner lo recorta a 1000 → todo corre plano al límite, ringing | Remap por feature: 800 superficies visibles, 1000 relleno, 500 primera capa |
| Feedrates 230 mm/s (HF0.4) | ~35 mm³/s vs 13.5 mm³/s del hotend stock (26 con boquilla CHT) | Cap dinámico por archivo: `F = 26/(w×h)`, máx 200 mm/s |
| `M572` (Pressure Advance) | Einsy usa Linear Advance (M900), valores NO transferibles | Dropea y emite `M900 K` correcto por material |
| Temp arrays `230,240` | `M104 S230,240` inválido | Toma el primer valor del array |

Los límites no son inventados: están verificados contra el **código fuente
del firmware Einsy 3.14.1** (Marlin_main.cpp, planner.cpp), los perfiles
oficiales de OrcaSlicer/PrusaSlicer y la KB de Prusa. Detalle completo en
[docs/gcode-compatibility.md](docs/gcode-compatibility.md).

## Componentes

### 1. Conversor offline — `mk4s2mk3.py`

Sin dependencias (solo stdlib de Python 3). Convierte el archivo completo:

```bash
# Dry run: análisis sin escribir nada
python3 mk4s2mk3.py entrada.gcode

# Convertir
python3 mk4s2mk3.py entrada.gcode -o salida_MK3S.gcode

# El verify interno corre solo tras cada conversión; también:
python3 mk4s2mk3.py --verify salida_MK3S.gcode
```

Qué hace:

1. **Reemplaza** el bloque de inicio/fin por el MK3S nativo (G28 W, G80 MBL,
   purga Y-3, parqueo), derivando temperaturas y M221/M907 del CONFIG_BLOCK.
2. **Dropea** comandos Buddy sin equivalente: M555, M572, M569, M593, M142,
   M74, M862.5/6, M302, G29 P*, M17 (M486 se conserva — cancelobject).
3. **Remapea aceleración por feature**: usa el `;TYPE:` que Orca emite tras
   cada `M204` (lookahead; verificado 394/398 en archivos reales):
   outer wall / bridge / overhang / gap infill → **P800**; inner wall /
   infill / top → **P1000**; primera capa → **P500** intacto; R/T → 1000.
4. **Capea feedrates** con límite volumétrico dinámico por archivo
   (`; mk4s2mk3: print_F_cap=` en el header): 26 mm³/s (boquilla CHT
   alto flujo) ÷ (line_width × layer_height), tope 200 mm/s.
5. **Emite `M900 K`** (Linear Advance 1.5) por material según tabla
   oficial Prusa KB boquilla 0.4: PLA 0.05, PETG 0.08, ABS/ASA 0.04,
   CPE/PC 0.07, Nylon 0.08, TPU 0 (off).
6. **Verifica** el resultado (pass interno `verify()`): sin M862.3 MK4S,
   sin comandos Buddy, feedrates dentro de cap, M204 ≤ 1000.

Los valores por defecto asumen boquilla CHT alto flujo (26 mm³/s). Con
hotend stock, editar `FLOW_LIMIT_MM3S = 13.5` al inicio del script.

### 2. Plugin OctoPrint — `octoprint_mk4s2mk3/`

Red de seguridad **en vivo** (hook `gcode.queuing`): reescribe M862.3,
dropea la lista configurable de comandos, y capea feedrates/aceleraciones
M201/M203/M204/M205 por eje, incluyendo el eje `P` de M204 (bug histórico:
una regex `[XYZE]` lo dejaba escapar — hoy `[XYZEPRST]`).

Configurable desde Settings → MK4S→MK3S (todo con defaults sanos).

**El plugin NO sustituye al conversor.** Imprimir el MK4S crudo con solo el
guardián reproduce el deadlock serial del M109 R170. Flujo correcto:
convertir SIEMPRE, plugin como red de seguridad.

### 3. Tests — `tests/test_regression.py`

Cada assert es un bug real encontrado (2026-08-24) en archivos de
producción. Sin dependencias:

```bash
python3 tests/test_regression.py
# REGRESSION OK [...]
```

## Instalación

### Conversor

Solo copiar el script a la máquina que convierte (es standalone):

```bash
# Prueba rápida con el fixture incluido (2 capas, ~50 líneas):
python3 mk4s2mk3.py tests/fixtures/sample_mk4s.gcode -o /tmp/out.gcode
# → VERIFY OK; M204 P4000 → P800/P1000 por feature, M862.3 → "MK3S"

scp mk4s2mk3.py usuario@host:/usr/local/bin/   # o donde prefieras
python3 mk4s2mk3.py entrada.gcode -o salida_MK3S.gcode
```

En un host con contenedores OctoPrint en Podman (la receta original),
el conversor vive en la Pi como script standalone y NO toca contenedores:
deploy seguro incluso con impresiones en curso.

### Plugin OctoPrint

Opción A — pip (recomendada, así viven los plugins del contenedor):

```bash
tar czf pkg.tgz setup.py octoprint_mk4s2mk3
scp pkg.tgz usuario@pi:/tmp/
ssh usuario@pi
tar xzf /tmp/pkg.tgz -C /tmp/pkgX
podman cp /tmp/pkgX/. <contenedor>:/tmp/mk4s2mk3_pkg
podman exec <contenedor> /usr/local/bin/pip install --no-deps --no-build-isolation /tmp/mk4s2mk3_pkg
podman restart <contenedor>   # ⚠️ mata job en curso — esperar impresión
```

Opción B — desde este repo: `pip install .` en el venv de OctoPrint.

Verificación del deploy:

```bash
podman exec <c> pip show OctoPrint-Mk4s2mk3
podman logs --since 3m <c> | grep mk4s2mk3
# Cap del eje P verificado en vivo (estado Operational, sin job):
curl -s -H "X-Api-Key: $KEY" -H "Content-Type: application/json" \
     -d '{"commands":["M204 P4000 R4000 T4000"]}' \
     http://localhost:PORT/api/printer/command
grep "mk4s2mk3] " $VOL/octoprint/logs/octoprint.log | tail -1
# → capped-acc M204 P4000 R4000 T4000 -> M204 P1000.0 R1000.0 T1000.0
```

## Cómo contribuir / límites

- Solo cubre **OrcaSlicer** como slicer de origen (anclas HEADER/CONFIG_BLOCK
  del formato Orca; PrusaSlicer cambia esas anclas). El conversor detecta
  y rechaza archivos sin anclas.
- Solo probado en **MK3S/MK3S+ Einsy 3.14.1** real; los límites (M201 1000,
  M203 200, M204 ≤1000, jerk 8) son los del Einsy stock.
- Si tu MK3S tiene hotend stock (no CHT), baja `FLOW_LIMIT_MM3S` a 13.5.
- Tras editar `mk4s2mk3.py`, correr SIEMPRE `python3 tests/test_regression.py`.

## Estructura

```
mk4s2mk3.py                  # conversor offline (standalone, stdlib only)
octoprint_mk4s2mk3/          # plugin OctoPrint (guardián en vivo)
  __init__.py
  templates/mk4s2mk3_settings.jinja2
tests/test_regression.py     # regresión: cada assert = un bug histórico
tests/fixtures/sample_mk4s.gcode  # ejemplo Orca MK4S mínimo (verificable)
docs/gcode-compatibility.md  # matriz Buddy→Einsy, límites, checklist
docs/material-compatibility.md  # temps/LA K/volumétricos por material
setup.py                     # packaging del plugin
```

## Licencia

MIT — ver [LICENSE](LICENSE).
