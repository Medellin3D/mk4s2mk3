# -*- coding: utf-8 -*-

"""
mk4s2mk3 - Guardián G-code MK4S→MK3S para OctoPrint.

Filtra comandos incompatibles con Original Prusa i3 MK3S/MK3S+ (Einsy, fw 3.x)
en tiempo real (hook queuing), como red de seguridad cuando se imprime G-code
generado para MK4/MK4S (firmware Buddy). Granja M3D, contenedor mk3.

Límites Einsy verificados contra perfiles oficiales (2026-08-24):
  OrcaSlicer 'Prusa MK3S 0.4 nozzle.json' + PrusaSlicer PrusaResearch.ini
  M201 X/Y=1000 Z=200; M203 X/Y=200 Z=12; M204<=1000; jerk X/Y=8.
  Boquilla CHT alto flujo: 26 mm³/s (antes 13.5 stock).

Deploy verificado (2026-08-24, OctoPrint 1.11.6): empaquetar como pip
(setup.py con entry_points={'octoprint.plugin': ['mk4s2mk3 = octoprint_mk4s2mk3']}),
podman cp al contenedor + pip install --no-deps --no-build-isolation,
podman restart mk3. Los plugins de la farm viven en el venv del contenedor
(/usr/local/lib/python3.10/site-packages/), NO en el volumen.
Receta completa en references/octoprint-plugin-deploy.md del skill.

IMPORTANTE: este plugin NO sustituye al conversor offline. Imprimir el
gcode MK4S original (solo con este guardián) produce deadlock serial
(M109 R170 + line numbers → Resend loop). Convertir SIEMPRE con
mk4s2mk3.py e imprimir el archivo _MK3S.gcode.
"""

from __future__ import annotations

import re

import octoprint.plugin


class Mk4s2mk3Plugin(
    octoprint.plugin.AssetPlugin,
    octoprint.plugin.SettingsPlugin,
    octoprint.plugin.TemplatePlugin,
):
    # -------------------- configuración --------------------
    def get_settings_defaults(self):
        return {
            # M862.5/M862.6 (checks Buddy) y M17 (enable steppers, en el start
            # MK4S; Einsy los habilita con G28/M907) también caen aquí.
            # M486 NO se dropea: lo intercepta el plugin cancelobject de OctoPrint.
            "drop_commands": "M115 U, M555, M572, M569, M593, M142, M74, M950, M9, M302, G29, M862.5, M862.6, M17",
            "rewrite_m862_3": True,
            "cap_feedrates": True,
            # 168 mm/s ≈ 26 mm3/s con boquilla CHT a 0.55x0.28 (antes 85 con hotend stock)
            "print_mm_s": 168,
            "travel_mm_s": 200,
            "cap_accelerations": True,
            "acc_limits": "M201 X1000 Y1000 Z200 E5000; M203 X200 Y200 Z12 E25; M204 P1000 R1000 T1000; M205 X8 Y8 Z0.4 E4.5",
            "enable_logging": True,
        }

    def get_settings_version(self):
        return 2

    def get_template_configs(self):
        return [{"type": "settings", "name": "MK4S→MK3S", "custom_bindings": False}]

    # -------------------- hook principal --------------------
    # Contrato OctoPrint 1.10 (comm.py ~L4837): hook(comm, phase, command,
    # command_type, gcode, subcode=..., tags=...). Retornos:
    #   None        -> pasar sin cambios
    #   (None,)     -> suprimir el comando
    #   "cmd"       -> reemplazar
    def gcode_queuing_hook(
        self, comm_instance, phase, cmd, cmd_type, gcode, subcode=None, tags=None, *args, **kwargs
    ):
        if not cmd:
            return
        strip = cmd.strip()
        if not strip:
            return

        # 1) M862.3 con modelo no-MK3 -> reescribir
        if self._settings.get_boolean(["rewrite_m862_3"]):
            m = re.match(r'^M862\.3\s+P\s*"?([A-Za-z0-9. +\-]+?)"?\s*(?:;.*)?$', strip)
            if m and m.group(1).strip().upper() not in ("MK3", "MK3S", "MK3S+"):
                self._log("rewrite M862.3 model %r -> MK3S" % m.group(1), tags)
                return 'M862.3 P "MK3S" ; rewritten by mk4s2mk3'

        # 2) drop list (por palabra de comando, ej "M115 U" matchea solo con U)
        drop = [d.strip().upper() for d in (self._settings.get(["drop_commands"]) or "").split(",") if d.strip()]
        up = strip.upper()
        first = up.split(None, 1)
        word = first[0]
        rest = first[1] if len(first) > 1 else ""
        for d in drop:
            dw = d.split(None, 1)
            dw_word = dw[0]
            dw_arg = dw[1] if len(dw) > 1 else None
            if word != dw_word:
                continue
            if dw_arg is None or rest.startswith(dw_arg):
                self._log("dropped %s" % strip[:60], tags)
                return (None,)  # suprimir

        # 3) cap de feedrates
        if self._settings.get_boolean(["cap_feedrates"]):
            capped = self._cap_feedrate(strip)
            if capped:
                self._log("capped %s -> %s" % (strip[:50], capped[:50]), tags)
                return capped

        # 4) cap de aceleraciones (M201/M203/M204/M205) — el start MK4S trae
        #    X4000 y su before_layer_change re-emite M201 X1400-2500 por capa.
        if self._settings.get_boolean(["cap_accelerations"]):
            capped = self._cap_accel(strip)
            if capped:
                self._log("capped-acc %s -> %s" % (strip[:50], capped[:50]), tags)
                return capped

        return

    # -------------------- helpers --------------------
    def _cap_feedrate(self, cmd):
        # G2/G3 incluidos: Orca arc fitting emite miles de arcos por archivo
        # y sin esto escaparían al cap de flujo (fix 2026-08-24).
        m = re.match(r"^(G0|G1|G2|G3)\b(.*)$", cmd)
        if not m:
            return None
        fm = re.search(r"\bF(\d+(?:\.\d+)?)", cmd)
        if not fm:
            return None
        f = float(fm.group(1))
        has_e = re.search(r"\bE-?\.?\d", m.group(2))  # E.5 sin cero inicial (Orca)
        travel = (m.group(1) == "G0") or (has_e is None)
        cap = (self._settings.get_int(["travel_mm_s"]) if travel else self._settings.get_int(["print_mm_s"])) * 60
        if f <= cap:
            return None
        return cmd[: fm.start(1)] + str(int(cap)) + cmd[fm.end(1):] + " ; capped by mk4s2mk3"

    _ACC_RE = re.compile(r"^M(20[1345])\b\s*(.*)$")

    def _cap_accel(self, cmd):
        """Capea ejes de M201/M203/M204/M205 a los límites Einsy.

        acc_limits (settings, formato "M201 X1000 Y1000 Z200 E5000; ...") se
        parsea una vez y se cachea; ejes ausentes se dejan pasar.
        """
        m = self._ACC_RE.match(cmd.upper())
        if not m:
            return None
        code, rest = "M" + m.group(1), m.group(2).split(";", 1)[0]
        limits = self._acc_limits()
        if code not in limits:
            return None
        caps = limits[code]
        changed = False
        out = []
        for tok in rest.split():
            am = re.match(r"^([XYZEPRST])(\d+(?:\.\d+)?)$", tok)
            if am and am.group(1) in caps and float(am.group(2)) > caps[am.group(1)]:
                out.append("%s%s" % (am.group(1), caps[am.group(1)]))
                changed = True
            else:
                out.append(tok)
        if not changed:
            return None
        return code + " " + " ".join(out) + " ; capped by mk4s2mk3"

    _acc_cache = None

    def _acc_limits(self):
        if self._acc_cache is None:
            limits = {}
            raw = self._settings.get(["acc_limits"]) or ""
            for part in raw.split(";"):
                part = part.strip()
                if not part:
                    continue
                toks = part.split()
                if not toks or not toks[0].upper().startswith("M"):
                    continue
                d = {}
                for t in toks[1:]:
                    am = re.match(r"^([XYZEPRST])(\d+(?:\.\d+)?)$", t)
                    if am:
                        d[am.group(1)] = float(am.group(2))
                limits[toks[0].upper()] = d
            self._acc_cache = limits
        return self._acc_cache

    def _log(self, msg, tags=None):
        if self._settings.get_boolean(["enable_logging"]):
            self._logger.info("[mk4s2mk3] %s", msg)

    def get_assets(self):
        return {"js": [], "css": []}


__plugin_name__ = "mk4s2mk3"
__plugin_pythoncompat__ = ">=3.7,<4"
__plugin_implementation__ = Mk4s2mk3Plugin()
__plugin_hooks__ = {
    "octoprint.comm.protocol.gcode.queuing": __plugin_implementation__.gcode_queuing_hook
}
