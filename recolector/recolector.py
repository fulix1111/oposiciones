#!/usr/bin/env python3
"""Recolector de convocatorias (BOE + BOPA) -> site/data/convocatorias.json

Uso diario:      python recolector/recolector.py
Rellenar pasado: python recolector/recolector.py --desde 2023-01-01 --hasta 2026-12-21
BOPA historico:  python recolector/recolector.py --bopa-xml URL_O_RUTA_DEL_XML_ANUAL --sin-boe
"""
import argparse, csv, hashlib, io, json, os, re, sys, time, unicodedata, datetime as dt
import urllib.request, urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "site" / "data" / "convocatorias.json"
UA = {"User-Agent": "oposiciones-recolector/1.0"}
BOE_API = "https://www.boe.es/datosabiertos/api/boe/sumario/{f}"
BOE_SECCIONES = {"2B"}  # II.B Oposiciones y concursos

SI = re.compile(r"proceso[s]? selectiv|pruebas selectivas|oposici|concurso-oposici|oferta de empleo p[úu]blico|(convoca|bases)[^.]{0,120}plazas?", re.I)
NO = re.compile(r"admitid|excluid|tribunal|nombra|resultado|adjudica|correcci[oó]n de errores|aprobad|libre designaci[oó]n|concurso de m[ée]ritos|concurso de traslados|provisi[oó]n de puestos|toma de posesi[oó]n|desierto|subvenci|ayudas|premios|becas|bolsa|concurso (general|espec[ií]fico|de acceso)|cuerpos docentes universitarios|comisi[oó]n de servicios|adscripci[oó]n|movilidad|traslado", re.I)
EMPLEO = re.compile(r"plaza|puesto|personal|cuerpo|escala|funcionari|laboral|bolsa|proceso selectivo|oposici", re.I)
ASTUR = re.compile(r"asturias|oviedo|gij[oó]n|avil[eé]s|langreo|mieres|siero|sespa|llanera|castrill[oó]n|corvera|carre[ñn]o|llanes|cangas del narcea|cangas de on[ií]s|villaviciosa|ribadesella|laviana", re.I)
TIPOS = [
 ("Policía local", r"polic[ií]a local"),
 ("Policía Nacional / Guardia Civil", r"guardia civil|polic[ií]a nacional|cuerpo nacional de polic"),
 ("Bomberos", r"bombero|extinci[oó]n de incendios"),
 ("Justicia", r"justicia|auxilio judicial|tramitaci[oó]n procesal|gesti[oó]n procesal|letrad|secretari. judicial"),
 ("Sanidad", r"sespa|servicio de salud|enfermer|sanitari|celador|m[eé]dic|facultativ|fisioterap"),
 ("Educación", r"maestro|profesor|catedr[aá]tic|educaci[oó]n|docente|ense[ñn]anza|secundaria"),
 ("Subalterno / Operario", r"subalterno|ordenanza|operario|conserje|pe[oó]n|oficios"),
 ("Auxiliar administrativo", r"auxiliar administrativ|auxiliar de administraci[oó]n|cuerpo (general )?auxiliar"),
 ("Técnico superior", r"t[eé]cnico superior|t[eé]cnico de administraci[oó]n general|cuerpo superior|abogac[ií]a del estado|inspector"),
 ("Gestión / Técnico", r"gesti[oó]n|t[eé]cnico medio|t[eé]cnico de gesti"),
 ("Administrativo", r"administrativ"),
]
GRUPO_DEF = {"Policía local": "C1", "Policía Nacional / Guardia Civil": "C1", "Subalterno / Operario": "E",
             "Auxiliar administrativo": "C2", "Técnico superior": "A1", "Gestión / Técnico": "A2", "Administrativo": "C1"}


def es_convocatoria(t):
    return bool(SI.search(t) and EMPLEO.search(t) and not NO.search(t))


def clasifica(t):
    for nombre, rx in TIPOS:
        if re.search(rx, t, re.I):
            return nombre
    return "Otras"


def organismo(titulo, dep):
    m = re.search(r"(Ayuntamiento|Diputaci[oó]n|Mancomunidad|Consorcio|Universidad)\s+(de |del |de la )?[A-ZÁÉÍÓÚÑ][^,.;]{2,40}", titulo)
    return m.group(0).strip() if m else (dep or "No indicado")


def mas_dias_habiles(d, n):
    while n:
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def registro(id_, titulo, dep, pub, url, bol, fuerza_asturias=False):
    tipo = clasifica(titulo)
    g = re.search(r"\b(?:sub)?grupo\s*(A1|A2|C1|C2|E)\b", titulo, re.I)
    p = re.search(r"(\d[\d\.]*)\s+plazas?", titulo, re.I)
    ast = fuerza_asturias or bool(ASTUR.search(titulo + " " + dep))
    return {
        "id": id_, "t": re.sub(r"\s+", " ", titulo).strip(), "o": organismo(titulo, dep),
        "a": "Asturias" if ast else "España", "tipo": tipo,
        "g": g.group(1).upper() if g else GRUPO_DEF.get(tipo, ""),
        "p": int(p.group(1).replace(".", "")) if p else None,
        "pub": pub.isoformat(), "fin": mas_dias_habiles(pub, 20).isoformat(), "fin_est": True,
        "bol": bol, "url": url,
    }


def http(url, accept=None, reintentos=3):
    h = dict(UA)
    if accept:
        h["Accept"] = accept
    for i in range(reintentos):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = e
        except Exception as e:
            err = e
        time.sleep(2 * (i + 1))
    print(f"  aviso: {url} -> {err}", file=sys.stderr)
    return None


# ---------------- BOE ----------------
def lista(x):
    return x if isinstance(x, list) else ([] if x is None else [x])


def items_boe(nodo, seccion="", dep=""):
    if isinstance(nodo, list):
        for n in nodo:
            yield from items_boe(n, seccion, dep)
    elif isinstance(nodo, dict):
        if "identificador" in nodo and "titulo" in nodo:
            yield seccion, dep, nodo
            return
        for k, v in nodo.items():
            if k == "seccion":
                for s in lista(v):
                    yield from items_boe(s, s.get("codigo", ""), dep)
            elif k == "departamento":
                for d in lista(v):
                    yield from items_boe(d, seccion, d.get("nombre", ""))
            elif isinstance(v, (dict, list)):
                yield from items_boe(v, seccion, dep)


def url_de(n):
    for k in ("url_html", "url_pdf"):
        v = n.get(k)
        if isinstance(v, dict):
            v = v.get("texto")
        if v:
            return v
    return f"https://www.boe.es/diario_boe/txt.php?id={n['identificador']}"


def boe_dia(dia):
    raw = http(BOE_API.format(f=dia.strftime("%Y%m%d")), "application/json")
    if not raw:
        return []
    try:
        sumario = json.loads(raw)["data"]["sumario"]
    except Exception:
        print(f"  aviso: respuesta BOE inesperada el {dia}", file=sys.stderr)
        return []
    out = []
    for sec, dep, n in items_boe(sumario):
        if sec in BOE_SECCIONES and es_convocatoria(n["titulo"]):
            out.append(registro(n["identificador"], n["titulo"], dep, dia, url_de(n), "BOE"))
    return out


# ---------------- BOPA ----------------
def bopa_xml(origen, anio_defecto=None):
    """Lector generico: busca registros cuyo texto parezca una convocatoria de empleo."""
    raw = Path(origen).read_bytes() if os.path.exists(origen) else http(origen)
    if not raw:
        return []
    out, vistos, primero = [], set(), True
    for el in ET.fromstring(raw).iter():
        campos = {c.tag.split("}")[-1]: (c.text or "").strip() for c in el if len(c) == 0 and (c.text or "").strip()}
        if len(campos) < 3:
            continue
        titulo = max((v for v in campos.values() if es_convocatoria(v)), key=len, default=None)
        if not titulo:
            continue
        blob = " ".join(campos.values())
        cod = re.search(r"\b(20\d{2})-(\d{4,5})\b", blob)
        f = re.search(r"(20\d{2})-(\d{2})-(\d{2})", blob) or None
        f2 = re.search(r"(\d{2})/(\d{2})/(20\d{2})", blob)
        try:
            dia = dt.date(int(f[1]), int(f[2]), int(f[3])) if f else dt.date(int(f2[3]), int(f2[2]), int(f2[1]))
        except Exception:
            continue
        if not cod:
            continue
        id_ = "BOPA-" + cod.group(0)
        if id_ in vistos:
            continue
        vistos.add(id_)
        url = f"https://www.asturias.es/bopa/{dia:%Y/%m/%d}/{cod.group(0)}.pdf"
        out.append(registro(id_, titulo, "Principado de Asturias", dia, url, "BOPA", True))
        if primero:
            print("  BOPA, primer registro leido (comprueba que es correcto):", out[-1], file=sys.stderr)
            primero = False
    return out


def bopa_dia(dia):
    plantilla = os.environ.get("BOPA_URL_DIA", "")  # p. ej. https://.../sumario-{y}{m}{d}.xml
    if not plantilla:
        return []
    return bopa_xml(plantilla.format(y=f"{dia:%Y}", m=f"{dia:%m}", d=f"{dia:%d}"))


# ---------------- BOPA: archivos anuales CSV (datos abiertos) ----------------
BASE_BOPA = "https://descargas.asturias.es/asturias/opendata/LegislacionyJusticia/"
csv.field_size_limit(10**7)
FECHA_RX = re.compile(r"(20\d{2})-(\d{2})-(\d{2})|(\d{1,2})/(\d{1,2})/(20\d{2})|^(20\d{2})(\d{2})(\d{2})$")


def urls_bopa(y):
    if y >= 2024:
        return [f"{BASE_BOPA}BOPA2019-28/dataset-sum-bopa-{y}.csv", f"{BASE_BOPA}BOPA2019-28/dataset-sum_bopa_{y}.csv"]
    if y >= 2019:
        return [f"{BASE_BOPA}BOPA2019-28/dataset-sum_bopa_{y}.csv"]
    return [f"{BASE_BOPA}BOPA2009-18/dataset-sum_bopa_{y}.csv"]


def sin_acentos(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def a_fecha(v):
    m = FECHA_RX.search((v or "").strip())
    if not m:
        return None
    try:
        if m.group(1):
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if m.group(4):
            return dt.date(int(m.group(6)), int(m.group(5)), int(m.group(4)))
        return dt.date(int(m.group(7)), int(m.group(8)), int(m.group(9)))
    except ValueError:
        return None


def leer_csv(raw):
    txt = None
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    try:
        dial = csv.Sniffer().sniff(txt[:5000], delimiters=";,\t|")
    except Exception:
        dial = csv.excel
    rdr = csv.DictReader(io.StringIO(txt), dialect=dial)
    return [c for c in (rdr.fieldnames or []) if c], list(rdr)


def columnas(campos, filas):
    mues = filas[:300]
    norm = {c: sin_acentos(c) for c in campos}

    def media(c):
        return sum(len(f.get(c) or "") for f in mues) / max(len(mues), 1)

    def busca(palabras):
        return [c for c, n in norm.items() if any(p in n for p in palabras)]

    tit = busca(("titulo", "sumario", "disposicion", "texto", "asunto", "descripcion", "resumen", "contenido")) or list(norm)
    tit = max(tit, key=media)
    fec = sorted(busca(("fecha", "date")), key=lambda c: 0 if any(p in norm[c] for p in ("public", "bopa", "boletin")) else 1)
    if not fec:
        fec = [c for c in norm if sum(1 for f in mues if a_fecha(f.get(c))) > len(mues) * 0.8]
    org = busca(("organismo", "departamento", "entidad", "emisor", "autoridad", "consejeria", "seccion"))
    return tit, (fec[0] if fec else None), (org[0] if org else None)


def bopa_csv(origen):
    """Devuelve None si el archivo no existe, o la lista (puede estar vacia) de convocatorias."""
    raw = Path(origen).read_bytes() if os.path.exists(origen) else http(origen)
    if not raw:
        return None
    campos, filas = leer_csv(raw)
    if not filas:
        print(f"  BOPA {origen.split('/')[-1]}: archivo vacio o ilegible", file=sys.stderr)
        return []
    tit, fec, org = columnas(campos, filas)
    print(f"  BOPA {origen.split('/')[-1]}: {len(filas)} filas. Columnas: {campos}")
    print(f"  Columna de titulo: {tit!r} | fecha: {fec!r} | organismo: {org!r}")
    out = []
    for f in filas:
        titulo = (f.get(tit) or "").strip()
        if not es_convocatoria(titulo):
            continue
        blob = " ".join(str(v) for v in f.values() if v)
        dia = a_fecha(f.get(fec)) if fec else None
        dia = dia or a_fecha(blob)
        if not dia:
            continue
        cod = re.search(r"\b(20\d{2})-(\d{4,5})\b", blob)
        enlace = re.search(r"https?://\S+", blob)
        if cod:
            id_ = "BOPA-" + cod.group(0)
            url = f"https://www.asturias.es/bopa/{dia:%Y/%m/%d}/{cod.group(0)}.pdf"
        else:
            id_ = "BOPA-" + hashlib.sha1((titulo + str(dia)).encode()).hexdigest()[:10]
            url = enlace.group(0) if enlace else "https://www.asturias.es/bopa"
        dep = (f.get(org) or "").strip() if org else ""
        out.append(registro(id_, titulo, dep or "Principado de Asturias", dia, url, "BOPA", True))
    print(f"  -> {len(out)} convocatorias reconocidas")
    if out:
        print("  Ejemplo:", out[0]["t"][:110], "|", out[0]["pub"], "|", out[0]["url"])
    return out


def grupo_de(titulo, tipo):
    g = re.search(r"\b(?:sub)?grupo\s*(A1|A2|C1|C2|E)\b", titulo, re.I)
    return g.group(1).upper() if g else GRUPO_DEF.get(tipo, "")


# ---------------- principal ----------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dias", type=int, default=3, help="dias hacia atras (por defecto 3, para no perder ninguno)")
    ap.add_argument("--desde"); ap.add_argument("--hasta")
    ap.add_argument("--bopa-xml", action="append", default=[], help="XML anual del BOPA (URL o ruta)")
    ap.add_argument("--bopa-anios", nargs="*", type=int, default=[], help="anios del BOPA a cargar, p. ej. 2019 2020 2021")
    ap.add_argument("--sin-boe", action="store_true"); ap.add_argument("--sin-bopa", action="store_true")
    a = ap.parse_args()

    hoy = dt.date.today()
    hasta = dt.date.fromisoformat(a.hasta) if a.hasta else hoy
    desde = dt.date.fromisoformat(a.desde) if a.desde else hasta - dt.timedelta(days=a.dias)

    previo = json.loads(DATA.read_text("utf-8")) if DATA.exists() else {"items": []}
    todos, descartadas = {}, 0
    for i in previo.get("items", []):   # limpia y reclasifica lo ya guardado con el filtro actual
        if not es_convocatoria(i["t"]):
            descartadas += 1
            continue
        i["tipo"] = clasifica(i["t"])
        i["g"] = grupo_de(i["t"], i["tipo"])
        i["a"] = "Asturias" if (i.get("bol") == "BOPA" or ASTUR.search(i["t"] + " " + i.get("o", ""))) else "España"
        todos[i["id"]] = i
    if descartadas:
        print(f"Limpieza: {descartadas} elementos que no eran convocatorias de empleo, eliminados")
    nuevos = 0
    if a.bopa_anios and not a.desde:
        a.sin_boe = True

    def anota(regs):
        nonlocal nuevos
        for r in regs:
            if r["id"] not in todos:
                nuevos += 1
            todos[r["id"]] = r

    d = desde
    while d <= hasta:
        if not a.sin_boe:
            anota(boe_dia(d))
            time.sleep(0.4)
        if not a.sin_bopa:
            anota(bopa_dia(d))
        d += dt.timedelta(days=1)
    for x in a.bopa_xml:
        anota(bopa_xml(x))
    for y in a.bopa_anios:
        regs = None
        for u in urls_bopa(y):
            regs = bopa_csv(u)
            if regs is not None:
                break
        if regs is None:
            print(f"  BOPA {y}: archivo no disponible todavia")
        else:
            anota(regs)

    items = sorted(todos.values(), key=lambda i: (i["pub"], i["id"]), reverse=True)
    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps({"actualizado": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"), "items": items},
                               ensure_ascii=False, indent=1), "utf-8")
    print(f"{desde} -> {hasta}: {nuevos} nuevas, {len(items)} en total")


if __name__ == "__main__":
    main()
