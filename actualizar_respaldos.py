#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Actualiza los enlaces de Respaldos.m3u8 usando el index verificado de
Romaxa55/world_ip_tv (https://romaxa55.github.io/world_ip_tv/output/index.m3u).

Ese index solo publica canales cuyo enlace respondio bien en su ultima
comprobacion, pero NO trae tvg-id, asi que aqui los canales se buscan por NOMBRE
(sin importar mayusculas ni espacios repetidos).

Que hace:
  * Si el enlace que tienes sigue en el index para ese nombre: no toca nada.
  * Si ya no esta pero el index publica otro enlace para ese nombre: pone el
    primero que no hayas descartado.
  * Si el nombre ya no esta en el index: conserva tu ultimo enlace y lo anota
    en el informe. Se vuelve a intentar en cada ejecucion.
  * CANALES CAIDOS (tu decides): escribe el nombre en respaldos_no_funcionan.txt
    (uno por linea). En la siguiente ejecucion se descarta su enlace actual
    (queda en respaldos_descartados.csv y no se vuelve a poner) y se usa el
    siguiente publicado. El nombre se borra del txt al cambiarlo.
  * Solo se cambia la linea del enlace: nombre, logo, grupo y cualquier otra
    linea del archivo (incluida la cabecera con x-tvg-url) quedan intactos.
  * Seguridad: si el index descargado trae muy pocos canales, o si falta mas de
    la mitad de tu lista, se aborta sin escribir nada.

Solo usa la biblioteca estandar de Python 3.
"""
import argparse
import csv
import os
import sys
import urllib.request

INDEX_URL = "https://romaxa55.github.io/world_ip_tv/output/index.m3u"
LISTA = "Respaldos.m3u8"
FLAGGED_FILE = "respaldos_no_funcionan.txt"
DISCARDED_FILE = "respaldos_descartados.csv"
REPORT_FILE = "informe_respaldos.md"

MIN_INDEX = 5000   # un index con menos canales se considera descarga rota
MAX_MISSING = 0.5  # si falta mas de esta fraccion de tu lista, algo va mal

FLAGGED_TEMPLATE = (
    "# Canales de Respaldos.m3u8 que no te cargan. Uno por linea, con el nombre tal como\n"
    "# esta en tu lista (no importan mayusculas ni minusculas). Las lineas con # se ignoran.\n"
    "#\n"
    "# Al guardar este archivo se ejecuta el actualizador: descarta el enlace actual del canal\n"
    "# y pone el siguiente publicado en el index de Romaxa55. Despues borra el nombre de aqui.\n"
    "# Si el enlace nuevo tampoco carga, vuelve a escribir el nombre.\n"
    "#\n"
    "# Ejemplo:\n"
    "# TNT Sports (Argentina)\n"
)


# ----------------------------------------------------------------- utilidades
def fetch(src):
    """Lee un archivo local o descarga una URL. Devuelve texto."""
    if os.path.exists(src):
        with open(src, "rb") as fh:
            data = fh.read()
    else:
        req = urllib.request.Request(src, headers={"User-Agent": "respaldos-actualizador/1.0"})
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = resp.read()
    return data.decode("utf-8", "replace")


def norm(name):
    return " ".join(name.split()).casefold()


def chan_name(extinf):
    return extinf.rsplit(",", 1)[-1].strip()


def parse_index(text):
    """Devuelve ({nombre_normalizado: [urls sin repetir, en orden]}, total_entradas)."""
    by_name, total, cur = {}, 0, None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("#EXTINF"):
            cur = chan_name(s)
        elif s and not s.startswith("#") and cur is not None:
            total += 1
            urls = by_name.setdefault(norm(cur), [])
            if s not in urls:
                urls.append(s)
            cur = None
    return by_name, total


def read_entries(lines):
    """Entradas de la lista: (indice_de_la_linea_del_enlace, nombre, url)."""
    out, cur = [], None
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("#EXTINF"):
            cur = chan_name(s)
        elif s and not s.startswith("#") and cur is not None:
            out.append((i, cur, s))
            cur = None
    return out


def read_flagged(path):
    if not os.path.exists(path):
        return [], set()
    with open(path, encoding="utf-8-sig") as fh:
        lines = fh.read().splitlines()
    names = set()
    for l in lines:
        s = l.strip()
        if s and not s.startswith("#"):
            names.add(norm(s))
    return lines, names


def read_discarded(path):
    d = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                d.setdefault(r["canal"], set()).add(r["url"])
    return d


def discarded_text(d):
    rows = ["canal,url"]
    for c, urls in sorted(d.items()):
        for u in sorted(urls):
            rows.append(",".join('"%s"' % x.replace('"', '""') for x in (c, u)))
    return "\n".join(rows) + "\n"


def write_atomic(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)


# ----------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lista", default=LISTA, help="lista a actualizar (por defecto %s)" % LISTA)
    ap.add_argument("--index", default=INDEX_URL, help="URL o ruta local del index")
    ap.add_argument("--dry-run", action="store_true", help="muestra el informe sin escribir nada")
    args = ap.parse_args()

    if not os.path.exists(args.lista):
        print("ERROR: no existe %s" % args.lista)
        return 1

    try:
        by_name, total = parse_index(fetch(args.index))
    except Exception as e:  # red caida, 404, etc.
        print("ERROR: no se pudo descargar el index: %s" % e)
        return 1
    if total < MIN_INDEX:
        print("ERROR: el index trae solo %d canales (minimo %d). No se cambia nada." % (total, MIN_INDEX))
        return 1

    with open(args.lista, encoding="utf-8-sig", newline="") as fh:
        raw = fh.read()
    with open(args.lista, "rb") as fh:
        bom = "\ufeff" if fh.read(3) == b"\xef\xbb\xbf" else ""
    lines = raw.splitlines(keepends=True)
    entries = read_entries(lines)
    if not entries:
        print("ERROR: no se encontraron canales en %s" % args.lista)
        return 1

    missing = [n for _, n, _ in entries if norm(n) not in by_name]
    if len(missing) > MAX_MISSING * len(entries):
        print("ERROR: faltan %d de %d canales en el index; algo va mal. No se cambia nada."
              % (len(missing), len(entries)))
        return 1

    flag_lines, flagged = read_flagged(FLAGGED_FILE)
    discarded = read_discarded(DISCARDED_FILE)
    discarded_before = {k: set(v) for k, v in discarded.items()}

    unchanged, updated, replaced_flagged = 0, [], []
    no_alt_flagged, not_in_index = [], []
    done_flags = set()

    for i, name, url in entries:
        key = norm(name)
        cands = by_name.get(key, [])
        is_flagged = key in flagged
        if is_flagged:
            discarded.setdefault(name, set()).add(url)
        avoid = discarded.get(name, set())

        if not is_flagged and url in cands and url not in avoid:
            unchanged += 1
            continue

        options = [u for u in cands if u != url and u not in avoid]
        if options:
            new = options[0]
            eol = lines[i][len(lines[i].rstrip("\r\n")):]
            lines[i] = new + eol
            (replaced_flagged if is_flagged else updated).append((name, url, new))
            if is_flagged:
                done_flags.add(key)
        else:
            if is_flagged:
                no_alt_flagged.append((name, url))
            if not cands:
                not_in_index.append((name, url))
            unchanged += 1

    # ------------------------------------------------------------- informe
    rep = ["# Informe de actualizacion de Respaldos", "",
           "- Canales revisados: %d" % len(entries),
           "- Sin cambios: %d" % unchanged,
           "- Enlaces actualizados: %d" % len(updated),
           "- Cambiados por estar marcados como caidos: %d" % len(replaced_flagged),
           "- No estan hoy en el index (se conserva el enlace anterior): %d" % len(not_in_index), ""]
    if updated:
        rep += ["## Enlaces actualizados", ""]
        rep += ["- **%s**: `%s` -> `%s`" % (n, o, w) for n, o, w in updated] + [""]
    if replaced_flagged:
        rep += ["## Cambiados por estar marcados como caidos", ""]
        rep += ["- **%s**: `%s` -> `%s`" % (n, o, w) for n, o, w in replaced_flagged] + [""]
    if no_alt_flagged:
        rep += ["## Marcados como caidos pero sin otro enlace", "",
                "Se conserva el actual y el nombre sigue en %s; se reintenta en cada ejecucion." % FLAGGED_FILE, ""]
        rep += ["- **%s** - `%s`" % (n, u) for n, u in no_alt_flagged] + [""]
    if not_in_index:
        rep += ["## No estan hoy en el index", "",
                "Se conserva el ultimo enlace. Si vuelven a aparecer, se actualizaran solos.", ""]
        rep += ["- **%s** - `%s`" % (n, u) for n, u in not_in_index] + [""]
    report_text = "\n".join(rep).rstrip() + "\n"

    new_lista = bom + "".join(lines)
    changed_lista = new_lista != bom + raw
    changed_disc = discarded != discarded_before

    print(report_text)
    if args.dry_run:
        print("(--dry-run: no se escribio nada)")
        return 0

    if changed_lista:
        write_atomic(args.lista, new_lista)
    if changed_disc:
        write_atomic(DISCARDED_FILE, discarded_text(discarded))
    if not os.path.exists(FLAGGED_FILE):
        write_atomic(FLAGGED_FILE, FLAGGED_TEMPLATE)
    elif done_flags:
        keep = []
        for l in flag_lines:
            s = l.strip()
            if s and not s.startswith("#") and norm(s) in done_flags:
                continue
            keep.append(l)
        write_atomic(FLAGGED_FILE, "\n".join(keep) + "\n")
    write_atomic(REPORT_FILE, report_text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
