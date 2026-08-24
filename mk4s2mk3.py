#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mk4s2mk3.py — Convierte G-code generado por OrcaSlicer para Prusa MK4S/MK4 (firmware Buddy)
a G-code compatible con Original Prusa i3 MK3S/MK3S+ (Einsy, firmware 3.x).

Ver matriz y checklist en references/gcode-mk4s-to-mk3s.md del skill m3d-prusa-farm.

Uso:
  mk4s2mk3.py ENTRADA.gcode [-o SALIDA.gcode] [--verify SALIDA.gcode]
Sin -o: solo análisis (dry run) e imprime reporte.
"""
import argparse
import re
import sys

# ---------------- límites MK3S (Einsy, fw 3.x) ----------------
# Boquilla CHT alto flujo (2026-08-24): límite volumétrico 26 mm3/s
# (Prusa KB: CHT típico 20-35 mm3/s). El cap de impresión se calcula POR
# ARCHIVO: F_print = min(26/(line_width*layer_height), 200 mm/s M203 Einsy)
# y se registra en el header para que verify() lo reutilice.
FLOW_LIMIT_MM3S = 26.0
FIRMWARE_XY_MAX_MMS = 200.0   # Einsy M203 (170 en modo stealth)
DEFAULT_LINE_WIDTH = 0.45
TRAVEL_F_CAP = 12000   # 200 mm/s
FIRST_LAYER_F_CAP = 1800  # 30 mm/s
PRINT_F_CAP = 12000    # fallback 200 mm/s si el archivo no trae header propio
M201_CAPS = {"X": 1000, "Y": 1000, "Z": 200, "E": 5000}
M203_CAPS = {"X": 200, "Y": 200, "Z": 12, "E": 120}
# M204 se remapea por feature (remap_m204), no clamp plano: ver ACC_* arriba

DROP_PATTERNS = [
    ("M115 U", re.compile(r"^M115\s+U")),
    ("M555", re.compile(r"^M555\b")),
    ("M572", re.compile(r"^M572\b")),
    ("M569", re.compile(r"^M569\b")),
    ("M593", re.compile(r"^M593\b")),
    ("M142", re.compile(r"^M142\b")),
    ("M74", re.compile(r"^M74\b")),
    # M486 NO se dropea: OctoPrint con plugin cancelobject lo intercepta
    # y habilita cancelar por objeto (gcode_label_objects=1 en Orca).
    ("M302", re.compile(r"^M302\b")),
    ("G29", re.compile(r"^G29\b")),
    ("M950", re.compile(r"^M950\b")),
    ("M9", re.compile(r"^M9\b")),
    ("M862.3", re.compile(r'^M862\.3\b')),
    ("@cmd", re.compile(r"^@")),
]
RE_M862_1 = re.compile(r"^M862\.1\b")          # check de boquilla: válido en MK3S, se conserva
RE_MOVE = re.compile(r"^(G[0123])\b\s*(.*)$")  # G2/G3 arcos Orca también capeados
RE_FVAL = re.compile(r"\bF(\d+(?:\.\d+)?)")
RE_EAXIS = re.compile(r"\bE-?\.?\d")  # matchea E5, E-2, E.5, E-.5 (Orca omite el 0)
RE_AXISVAL = re.compile(r"\b([XYZE])(\d+(?:\.\d+)?)\b")
RE_TYPE = re.compile(r"^;TYPE:\s*(.+?)\s*$")

# --- Aceleración quality-preserving (2026-08-24) ---
# El Einsy 3.14.1 SÍ parsea M204 P/R/T (Marlin_main.cpp case 204) y el
# planner recorta al M201 por-eje (planner.cpp:1301). Sin remap, TODO corre
# plano a 1000 aunque el slicer pida P4000 (walls MK4S). Remapeamos por
# feature: en Orca el M204 va SIEMPRE justo ANTES de su ;TYPE: (verificado
# 394/398 en archivo real; los 4 restantes son límites de máquina/1ª capa).
#   outer wall / bridge / overhang -> 800  (rango 'delicado' Prusa:
#     PrusaSlicer 0.10mm DETAIL bridge=800, 0.25nozzle perimeter=500)
#   inner wall / infill / top / travel -> 1000 (comportamiento stock MK3S)
#   primera capa: la P500 del propio slicer pasa intacta (min() la conserva)
ACC_MAX = 1000
ACC_QUALITY = 800
QUALITY_FEATURES = ("outer wall", "bridge", "overhang", "gap infill")
RE_M204_LETTER = re.compile(r"\b([PRT])(\d+(?:\.\d+)?)")


def remap_m204(line, feature):
    """Remapea P/R/T de un M204 según el feature que le sigue (;TYPE:)."""
    def rep(m):
        letter, val = m.group(1), float(m.group(2))
        cap = ACC_MAX
        if letter == "P" and feature and any(q in feature.lower() for q in QUALITY_FEATURES):
            cap = ACC_QUALITY
        return f"{letter}{min(val, cap):g}"
    return RE_M204_LETTER.sub(rep, line)


def type_after(lines, i, ahead=2):
    """;TYPE: del feature al que aplica el M204 de la línea i (lookahead:
    en Orca el M204 precede a su ;TYPE:). None si no hay TYPE cercano."""
    for j in range(i + 1, min(i + 1 + ahead, len(lines))):
        tm = RE_TYPE.match(lines[j].strip())
        if tm:
            return tm.group(1)
    return None
RE_M117_DASH = re.compile(r"^M117\s+DASHBOARD_LAYER_INDICATOR\s+(\d+)")
RE_START_ANCHOR = re.compile(r"^(M201\b|M203\b|M204\b|;TYPE:Custom)")
RE_LAYER_CHANGE = re.compile(r"^;LAYER_CHANGE")
RE_TYPE_CUSTOM = re.compile(r"^;TYPE:Custom")
RE_CONFIG_KV = re.compile(r"^;\s*[A-Za-z_][A-Za-z0-9_ .]*=\s*")
RE_CONFIG_BLOCK = re.compile(r"^;\s*CONFIG_BLOCK_START")


def clamp_axes(line, caps):
    changed = [False]

    def rep(m):
        axis, val = m.group(1), float(m.group(2))
        cap = caps.get(axis)
        if cap is not None and val > cap:
            changed[0] = True
            return f"{axis}{int(cap)}"
        return m.group(0)

    return RE_AXISVAL.sub(rep, line), changed[0]


def cap_feedrate(line, first_layer, print_cap=None):
    m = RE_MOVE.match(line)
    if not m:
        return line, False
    fm = RE_FVAL.search(line)
    if not fm:
        return line, False
    f = float(fm.group(1))
    is_travel = m.group(1) == "G0" or not RE_EAXIS.search(m.group(2))
    cap = TRAVEL_F_CAP if is_travel else (FIRST_LAYER_F_CAP if first_layer else (print_cap or PRINT_F_CAP))
    if f > cap:
        new = line[: fm.start(1)] + str(int(cap)) + line[fm.end(1):]
        return new, True
    return line, False


def parse_config(lines):
    cfg = {}
    for ln in lines:
        m = re.match(r"^;\s*([a-z_0-9]+)\s*=\s*(.*?)\s*$", ln)
        if m and m.group(1) not in cfg:
            cfg[m.group(1)] = m.group(2)
    mz = None
    mmax = re.search(r"^;\s*max_z_height:\s*([\d.]+)", "\n".join(lines), re.M)
    if mmax:
        mz = float(mmax.group(1))
    return cfg, mz


def first_val(v, default):
    """Orca emite arrays multi-filamento ('230,240' en temps, 'PLA;PETG' en
    filament_settings_id); el conversor usa el primer valor (filamento activo)."""
    s = str(v).split(",")[0].split(";")[0].strip().strip('"').strip()
    return s if s else default


def la_k_for(fsid):
    """M900 K (Linear Advance 1.5, Einsy) por material — tabla oficial Prusa KB
    (0.4mm nozzle). El MK4S usa M572 (Pressure Advance, algoritmo distinto):
    no se transfiere el valor, se emite el K correcto para la MK3S."""
    f = fsid.lower()
    if "petg" in f or "pet" in f:
        return "0.08"
    if "abs" in f or "asa" in f:
        return "0.04"
    if "hips" in f:
        return "0.04"
    if "pc" in f or "polycarb" in f or "cpe" in f or "carbon" in f:
        return "0.07"
    if "nylon" in f or "pa11" in f or "pa12" in f or "fx256" in f:
        return "0.08"
    if "flex" in f or "tpu" in f or "tpe" in f:
        return "0"  # flexibles: LA off (salta pasos)
    return "0.05"  # PLA / default


def build_blocks(cfg, max_z, layers):
    t_ext = first_val(cfg.get("first_layer_temperature", "230"), "230")
    t_bed = first_val(cfg.get("first_layer_bed_temperature", "60"), "60")
    lh = float(cfg.get("layer_height", "0.2"))
    psid = cfg.get("print_settings_id", "")
    fsid = cfg.get("filament_settings_id", "")
    k_la = la_k_for(first_val(fsid, "PLA"))
    nozzle = cfg.get("nozzle_diameter", "0.4")
    m221 = "100" if lh < 0.075 else "95"
    m907 = "538" if re.search(r"SPEED|DRAFT", psid) else "430"
    pa11 = "Prusament PA11" in fsid
    z1 = round(min(max_z + 1, 210), 2)
    z2 = round(min(max_z + 49, 210), 2)

    start = [
        "; ==== INICIO MK3S (convertido de MK4S por mk4s2mk3.py) ====",
        f'M862.3 P "MK3S" ; printer model check',
        f"M862.1 P{nozzle} ; nozzle diameter check",
        "M115 U3.14.1 ; tell printer latest fw version",
        "G90 ; use absolute coordinates",
        "M83 ; extruder relative mode",
        f"M104 S{t_ext} ; set extruder temp",
        f"M140 S{t_bed} ; set bed temp",
        f"M190 S{t_bed} ; wait for bed temp",
        f"M109 S{t_ext} ; wait for extruder temp",
        "G28 W ; home all without mesh bed level",
        "G80 ; mesh bed levelling (cama completa)",
    ]
    if pa11:
        start += [
            "G1 Z0.3 F720",
            "G1 Y-3 F1000 ; go outside print area",
            "G92 E0",
            "G1 X60 E9 F1000 ; intro line",
            "G1 X100 E9 F1000 ; intro line",
        ]
    else:
        start += [
            "G1 Z0.2 F720",
            "G1 Y-3 F1000 ; go outside print area",
            "G92 E0",
            "G1 X60 E9 F1000 ; intro line",
            "G1 X100 E12.5 F1000 ; intro line",
        ]
    start += [
        "G92 E0",
        f"M900 K{k_la} ; set Linear Advance K ({'LA off: filament flexible' if k_la == '0' else 'material: ' + fsid.split(';')[0]})",
        f"M221 S{m221} ; set flow",
        f"M907 E{m907} ; set extruder motor current ({'SPEED/DRAFT' if m907=='538' else 'DETAIL/QUALITY'})",
        "; ==== FIN INICIO MK3S ====",
    ]

    end = [
        "; ==== FIN MK3S (convertido por mk4s2mk3.py) ====",
        f"G1 Z{z1} F720 ; Move print head up",
        "G1 X0 Y200 F3600 ; park",
        f"G1 Z{z2} F720 ; Move print head further up",
        "G4 ; wait",
        "M221 S100 ; reset flow",
        "M900 K0 ; reset LA",
        "M104 S0 ; turn off temperature",
        "M140 S0 ; turn off heatbed",
        "M107 ; turn off fan",
        "M84 ; disable motors",
    ]
    if layers:
        end.append("M73 P100 R0")
    return start, end


def compute_print_cap(cfg):
    """Cap de feedrate de impresión según flujo CHT (26 mm3/s) y geometría.

    line_width x layer_height del CONFIG_BLOCK del propio archivo; si el
    archivo trae el header '; mk4s2mk3: print_F_cap=N', verify() usa ese.
    Nunca supera el límite M203 del firmware (200 mm/s).
    """
    try:
        w = float(cfg.get("line_width", DEFAULT_LINE_WIDTH))
        h = float(cfg.get("layer_height", 0.2))
        area = w * h
        if area <= 0:
            return int(PRINT_F_CAP)
        cap_mms = min(FLOW_LIMIT_MM3S / area, FIRMWARE_XY_MAX_MMS)
        return int(round(cap_mms * 60))  # mm/s -> mm/min
    except (ValueError, TypeError):
        return int(PRINT_F_CAP)


def transform(lines):
    cfg, max_z = parse_config(lines)
    print_f_cap = compute_print_cap(cfg)
    mtotal = re.search(r"^;\s*total layer number:\s*(\d+)", "\n".join(lines), re.M)
    layers = int(mtotal.group(1)) if mtotal else None
    if max_z is None:
        zs = [float(m.group(1)) for ln in lines if (m := re.match(r"^;Z:([\d.]+)", ln))]
        max_z = max(zs) if zs else 100.0

    s0 = s1 = e0 = e1 = None
    for i, ln in enumerate(lines):
        if s0 is None and RE_START_ANCHOR.match(ln):
            s0 = i
        if s1 is None and RE_LAYER_CHANGE.match(ln):
            s1 = i
        if RE_TYPE_CUSTOM.match(ln):
            e0 = i
    if s0 is None or s1 is None or e0 is None or e0 <= s1:
        raise SystemExit(f"ERROR: anclas no encontradas (s0={s0} s1={s1} e0={e0}) — ¿es un archivo Orca válido?")
    for i in range(e0 + 1, len(lines)):
        if RE_CONFIG_BLOCK.match(lines[i]) or RE_CONFIG_KV.match(lines[i]):
            e1 = i
            break
    if e1 is None:
        e1 = len(lines)

    start, end = build_blocks(cfg, max_z, layers)
    stats = {"drop": {}, "f_print": 0, "f_travel": 0, "f_first": 0, "m201": 0, "m203": 0, "m204": 0, "m117": 0, "m862_3": 0}
    out_body = []
    layer_changes = 0
    for idx, ln in enumerate(lines[s1:e0]):
        stripped = ln.strip()
        if RE_LAYER_CHANGE.match(stripped):
            layer_changes += 1
            out_body.append(ln)
            continue
        m = RE_M117_DASH.match(stripped)
        if m:
            total = layers if layers else "?"
            out_body.append(f"M117 Layer {m.group(1)}/{total}")
            stats["m117"] += 1
            continue
        tm = RE_TYPE.match(stripped)
        if tm:
            out_body.append(ln)  # ;TYPE: se conserva como comentario
            continue
        dropped = False
        for name, pat in DROP_PATTERNS:
            if pat.match(stripped):
                if name == "M862.3":
                    stats["m862_3"] += 1
                else:
                    stats["drop"][name] = stats["drop"].get(name, 0) + 1
                dropped = True
                break
        if dropped:
            continue
        if RE_M862_1.match(stripped):
            out_body.append(ln)  # check de diámetro de boquilla: válido en MK3S
            continue
        new = ln
        ch = False
        if stripped.startswith("M201"):
            new, ch = clamp_axes(new, M201_CAPS)
            stats["m201"] += int(ch)
        elif stripped.startswith("M203"):
            new, ch = clamp_axes(new, M203_CAPS)
            stats["m203"] += int(ch)
        elif stripped.startswith("M204"):
            new = remap_m204(new, type_after(lines, s1 + idx))
            ch = new != ln
            stats["m204"] += int(ch)
        elif stripped.startswith("M205"):
            new2 = re.sub(r"\s+J\d+(\.\d+)?", "", new)
            if new2 != new:
                new = new2
        else:
            first_layer = layer_changes == 1
            mm = RE_MOVE.match(stripped)
            new, ch = cap_feedrate(new, first_layer, print_f_cap)
            if ch:
                if first_layer:
                    stats["f_first"] += 1
                elif mm and not (mm.group(1) == "G0" or not RE_EAXIS.search(mm.group(2))):
                    stats["f_print"] += 1
                else:
                    stats["f_travel"] += 1
        out_body.append(new)

    header = [
        f"; CONVERTIDO MK4S->MK3S por mk4s2mk3.py (origen: printer_model={cfg.get('printer_model','?')}, perfil={cfg.get('print_settings_id','?')})",
        f"; mk4s2mk3: print_F_cap={print_f_cap} (flujo {FLOW_LIMIT_MM3S} mm3/s, line={cfg.get('line_width','?')} x layer={cfg.get('layer_height','?')})",
    ]
    result = header + lines[:s0] + start + out_body + end + lines[e1:]
    return result, stats, cfg, max_z, layers, (s0, s1, e0, e1)


def verify(path):
    bad = []
    with open(path, "r", errors="replace") as f:
        lines = f.readlines()
    text = "\n".join(lines)

    # Cap de impresión registrado por transform() en el header del archivo;
    # si no existe (archivo convertido con versión vieja), usar el fallback.
    print_cap = PRINT_F_CAP
    mcap = re.search(r"^;\s*mk4s2mk3:\s*print_F_cap=(\d+)", text, re.M)
    if mcap:
        print_cap = int(mcap.group(1))

    # Excluir de los checks de drop el bloque de inicio MK3S generado por nosotros
    # (contiene M115 U3.14.1 y M862.3 P "MK3S" legítimos).
    in_ours = False
    body_lines = []
    for ln in lines:
        s = ln.strip()
        if s.startswith("; ==== INICIO MK3S"):
            in_ours = True
            continue
        if s.startswith("; ==== FIN INICIO MK3S"):
            in_ours = False
            continue
        if not in_ours:
            body_lines.append(ln)
    body_text = "\n".join(body_lines)

    # DROP_PATTERNS se compila sin re.M (para usarla con match() por línea),
    # así que aquí verificamos línea a línea — findall() sobre texto multilínea
    # daría 0 matches siempre (^ solo ancla al inicio del string) => OK trivial.
    for name, pat in DROP_PATTERNS:
        if name == "@cmd":
            continue
        n = sum(1 for bl in body_lines if pat.match(bl.strip()))
        if n:
            bad.append(f"quedan {n} x {name}")
    for m in re.finditer(r"^(G[01])\b\s*(.*)$", text, re.M):
        body = m.group(2)
        fm = RE_FVAL.search(m.group(0))
        if not fm:
            continue
        f = float(fm.group(1))
        has_e = RE_EAXIS.search(body)
        if m.group(1) == "G0" or not has_e:
            if f > TRAVEL_F_CAP:
                bad.append(f"F{int(f)} viaje > cap: {m.group(0).strip()[:60]}")
        elif f > print_cap:
            bad.append(f"F{int(f)} impresión > cap {print_cap}: {m.group(0).strip()[:60]}")
    for m in re.finditer(r"^M201.*$", text, re.M):
        for am in RE_AXISVAL.finditer(m.group(0)):
            if am.group(1) in M201_CAPS and float(am.group(2)) > M201_CAPS[am.group(1)]:
                bad.append(f"M201 sin cap: {m.group(0)[:60]}")
    for m in re.finditer(r"^M204.*$", text, re.M):
        for am in RE_M204_LETTER.finditer(m.group(0)):
            if float(am.group(2)) > ACC_MAX:
                bad.append(f"M204 sin remap: {m.group(0)[:60]}")
    return bad, len(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("-o", "--output")
    ap.add_argument("--verify", metavar="FILE", help="solo verificar un archivo ya convertido")
    args = ap.parse_args()

    if args.verify:
        bad, n = verify(args.verify)
        print(f"VERIFY {args.verify}: {n} lineas")
        if bad:
            print("FALLOS:")
            for b in bad[:30]:
                print("  -", b)
            sys.exit(1)
        print("OK: sin comandos incompatibles, feedrates y aceleraciones dentro de límites MK3S.")
        return

    with open(args.input, "r", errors="replace") as f:
        raw = f.read()
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    result, stats, cfg, max_z, layers, anchors = transform(lines)

    print(f"input : {args.input} ({len(lines)} lineas)")
    print(f"anchors: start[{anchors[0]}:{anchors[1]}] body[{anchors[1]}:{anchors[2]}] end[{anchors[2]}:{anchors[3]}] config[{anchors[3]}:]")
    print(f"cfg   : modelo={cfg.get('printer_model')} perfil={cfg.get('print_settings_id')} capa={cfg.get('layer_height')} temps={cfg.get('first_layer_temperature')}/{cfg.get('first_layer_bed_temperature')} max_z={max_z} capas={layers}")
    print(f"drop  : {stats['drop']} | M862.3 reescritas(incl.start): {stats['m862_3']}")
    print(f"cap F : impresion={stats['f_print']} primera capa={stats['f_first']} viaje={stats['f_travel']}")
    print(f"cap A : M201={stats['m201']} M203={stats['m203']} M204={stats['m204']} | M117 convertidas={stats['m117']}")
    if not args.output:
        print("(dry-run: sin -o no se escribe nada)")
        return
    with open(args.output, "w") as f:
        f.write("\n".join(result) + "\n")
    print(f"output: {args.output} ({len(result)} lineas)")
    bad, n = verify(args.output)
    if bad:
        print("VERIFY FALLOS:")
        for b in bad[:30]:
            print("  -", b)
        sys.exit(1)
    print("VERIFY OK")


if __name__ == "__main__":
    main()
