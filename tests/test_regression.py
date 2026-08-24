#!/usr/bin/env python3
"""Regresión del conversor mk4s2mk3.py (multi-material + remap M204).

Uso:  python3 scripts/test-mk4s2mk3-regression.py [ruta/a/mk4s2mk3.py]

Cubre los bugs históricos (cada assert = un bug real de 2026-08-24):
  1. Arrays de temp multi-filamento ('230,240') → M104 S230 inválido.
  2. filament_settings_id con ';' separador ('PLA;PETG') → la K de LA
     salía del material equivocado (PETG 0.08 en trabajo PLA).
  3. Remap M204 por feature: P800 outer/bridge, P1000 bulk, P500 1ª capa.
  4. M204 combinado P/R/T remapeado completo.
Exit 0 = OK; cualquier AssertionError = regresión.
"""
import importlib.util
import sys
from pathlib import Path

CONVERTER = sys.argv[1] if len(sys.argv) > 1 else str(
    Path(__file__).resolve().parents[1] / "mk4s2mk3.py")

spec = importlib.util.spec_from_file_location("mk4s2mk3", CONVERTER)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

FX = [
    "; HEADER_BLOCK_START", "; total layer number: 2",
    "; max_z_height: 0.4", "; HEADER_BLOCK_END",
    "; CONFIG_BLOCK_START", "; printer_model = Prusa MK4S HF",
    "; first_layer_temperature = 230,240",
    "; filament_settings_id = PLA;PETG",
    "; line_width = 0.42", "; layer_height = 0.2",
    "; CONFIG_BLOCK_END",
]
BODY = [
    "M486 A", "M201 X4000 Y4000 Z200 E2500", "M203 X300 Y300 Z40 E100",
    ";LAYER_CHANGE", ";Z:0.2",
    # M204 combinado del start Orca (P/R/T juntos) — ya en el body:
    # lo que va ANTES del primer ;LAYER_CHANGE es el bloque start que el
    # conversor REEMPLAZA entero, así que un M204 ahí no puede probarse.
    "M204 P4000 R1200 T4000", ";TYPE:Outer wall", "G1 X1 Y1 E.5 F1200",
    "M204 P4000", ";TYPE:Inner wall", "G1 X2 Y2 E.5 F1200",
    "M204 P1500", ";TYPE:Bridge", "G1 X3 Y3 E.5 F1200",
    "M204 P500", ";TYPE:Custom", "G1 X4 Y4 E.5 F1200", "M104 S215",
]

res, stats, cfg, mz, nl, anc = m.transform(FX + BODY)
t = "\n".join(res)
m204s = [l.strip() for l in res if l.strip().startswith("M204")]

assert "M104 S230,240" not in t, "bug 1: array de temp sin first_val"
assert "M104 S230" in t, "bug 1: temp primera capa ausente"
assert "M900 K0.05" in t, "bug 2: K de LA debe ser PLA (0.05), no PETG (0.08)"
assert "M204 P800" in m204s, f"bug 3: outer wall debe remapear a P800: {m204s}"
assert "M204 P1000" in m204s, f"bug 3: inner/top debe remapear a P1000: {m204s}"
assert "M204 P500" in m204s, "bug 3: P500 de 1ª capa no debe tocarse"
assert any("R1000" in l for l in m204s), "bug 4: R del M204 combinado sin remap"
assert any("T1000" in l for l in m204s), "bug 4: T del M204 combinado sin remap"

# material PETG puro → K0.08
fx2 = [x.replace("PLA;PETG", "Prusament PETG") for x in FX]
res2, *_ = m.transform(fx2 + BODY)
assert "M900 K0.08" in "\n".join(res2), "PETG puro debe dar K0.08"

# verify() interno debe pasar sobre el gcode generado
Path("/tmp/_reg_mk3s_out.gcode").write_text(t + "\n")
bad, n = m.verify("/tmp/_reg_mk3s_out.gcode")
assert not bad, f"verify() reportó fallos: {bad[:5]}"

print("REGRESSION OK:", m204s)
print("PETG K0.08 OK | verify() OK")
