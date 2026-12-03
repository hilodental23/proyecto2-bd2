import json
import os
import re
import requests
from flask import Flask, jsonify, request, send_file

SOLR = os.environ.get("SOLR_URL", "http://localhost:8983/solr/insectos")
FILAS = 50
CAMPOS_TABLA = "id,orden,familia,especie,provincia,localidad,asp_nombre,asp_categoria,elevacion_min,fecha_inicio,anio"
CAMPOS_LISTA = ["orden", "familia", "provincia", "asp_nombre", "asp_categoria", "temporada"]
CAMPOS_ORDEN = ["anio", "elevacion_min", "fecha_inicio", "duracion_dias", "orden", "familia"]
RANGOS = {"elevacion_min": (0, 4000), "anio": (1940, 2020)}
FACET_UBICACIONES = {"type": "terms", "field": "lat", "limit": -1,
                     "facet": {"lon": {"type": "terms", "field": "lon", "limit": -1}}}

app = Flask(__name__)


class ErrorParametro(Exception):
    pass


def texto(valor):
    if not valor:
        raise ErrorParametro("Falta seleccionar un valor.")
    return '"' + str(valor).replace("\\", "\\\\").replace('"', '\\"') + '"'


def palabras(valor):
    return re.sub(r'([+\-&|!(){}\[\]^"~*?:\\/])', r"\\\1", valor.strip())


def numero(valor, nombre):
    try:
        return float(valor)
    except (TypeError, ValueError):
        raise ErrorParametro(f"El valor de {nombre} debe ser un número.")


def fecha(valor, nombre):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", valor or ""):
        raise ErrorParametro(f"La fecha {nombre} no es válida.")
    return valor


def buckets(facets, nombre):
    return facets.get(nombre, {}).get("buckets", [])


def ubicaciones(facets):
    return [[b["val"], s["val"], s["count"]] for b in buckets(facets, "ubicaciones") for s in b["lon"]["buckets"]]


def solr(params):
    params = {"wt": "json", "rows": FILAS, "fl": CAMPOS_TABLA, **params}
    if "json.facet" in params:
        params["json.facet"] = json.dumps(params["json.facet"])
    r = requests.post(f"{SOLR}/select", data=params, timeout=120)
    try:
        datos = r.json()
    except ValueError:
        raise ErrorParametro(f"Solr respondió con un error ({r.status_code}).")
    if r.status_code != 200:
        raise ErrorParametro("Error de Solr: " + datos.get("error", {}).get("msg", ""))
    return params, datos


def paginacion(fuente):
    filas = int(numero(fuente.get("filas", FILAS), "registros por página"))
    inicio = int(numero(fuente.get("inicio", 0), "inicio"))
    if not 1 <= filas <= 1000 or inicio < 0:
        raise ErrorParametro("La paginación no es válida (de 1 a 1000 registros por página).")
    return {"rows": filas, "start": inicio}


def responder(descripcion, params, fuente, procesar=None):
    params, datos = solr({**params, **paginacion(fuente)})
    facets = datos.get("facets", {})
    return jsonify({"descripcion": descripcion,
                    "consulta": params,
                    "total": datos["response"]["numFound"],
                    "inicio": params["start"],
                    "docs": datos["response"]["docs"],
                    "resumen": procesar(facets) if procesar else None,
                    "ubicaciones": ubicaciones(facets) if "ubicaciones" in facets else None})


def resumen_terms(lista, titulo, col_valor, col_cantidad="Registros"):
    return {"tabla": {"columnas": [col_valor, col_cantidad], "filas": [[b["val"], b["count"]] for b in lista]},
            "grafico": {"titulo": titulo, "etiquetas": [str(b["val"]) for b in lista], "valores": [b["count"] for b in lista]}}


def c1(a):
    q = f"orden:{texto(a.get('orden'))}"
    if a.get("palabra", "").strip():
        q += f" AND localidad:({palabras(a['palabra'])})"
    return "1. Búsqueda por campo: registros de un orden cuya localidad contiene una palabra", {"q": q}, None


def c2(a):
    q = (f"(orden:{texto(a.get('orden1'))} OR orden:{texto(a.get('orden2'))}) "
         f"AND provincia:{texto(a.get('provincia'))} AND NOT asp_nombre:\"Fuera de ASP\"")
    return "2. Operadores AND, OR y NOT: dos órdenes en una provincia, solo dentro de ASP", {"q": q}, None


def c3(a):
    e1, e2 = numero(a.get("elev_min"), "elevación mínima"), numero(a.get("elev_max"), "elevación máxima")
    d1, d2 = fecha(a.get("desde"), "inicial"), fecha(a.get("hasta"), "final")
    fq = [f"elevacion_min:[{e1} TO {e2}]", f"fecha_inicio:[{d1}T00:00:00Z TO {d2}T23:59:59Z]"]
    return "3. Rango numérico y temporal: registros entre dos elevaciones y dos fechas", {"q": "*:*", "fq": fq}, None


def c4(a):
    fq = [f"familia:{texto(a.get('familia'))}", f"temporada:{texto(a.get('temporada'))}"]
    if a.get("solo_asp") == "on":
        fq.append("dentro_asp:true")
    if a.get("sin_anomalias") == "on":
        fq.append("n_algoritmos:0")
    return "4. Combinación de filtros: familia, temporada, ubicación en ASP y anomalías", {"q": "*:*", "fq": fq}, None


def c5(a):
    partes = []
    for campo, direccion in [(a.get("campo1"), a.get("dir1")), (a.get("campo2"), a.get("dir2"))]:
        if campo not in CAMPOS_ORDEN or direccion not in ("asc", "desc"):
            raise ErrorParametro("Campo u orden de ordenamiento no válido.")
        partes.append(f"{campo} {direccion}")
    return ("5. Ordenamiento por varios campos: registros de un ASP",
            {"q": f"asp_nombre:{texto(a.get('asp'))}", "sort": ", ".join(partes)}, None)


def c6(a):
    params = {"q": "*:*", "fq": f"asp_nombre:{texto(a.get('asp'))}",
              "json.facet": {"por_orden": {"type": "terms", "field": "orden", "limit": 30}}}
    return ("6. Field facet: cantidad de registros por orden en un ASP", params,
            lambda f: resumen_terms(buckets(f, "por_orden"), "Registros por orden", "Orden"))


def c7(a):
    campo = a.get("campo")
    if campo not in RANGOS:
        raise ErrorParametro("Campo de rango no válido.")
    gap = int(numero(a.get("gap"), "tamaño del rango"))
    if gap <= 0:
        raise ErrorParametro("El tamaño del rango debe ser mayor que 0.")
    inicio, fin = RANGOS[campo]
    params = {"q": "*:*", "fq": f"orden:{texto(a.get('orden'))}",
              "json.facet": {"rangos": {"type": "range", "field": campo, "start": inicio, "end": fin, "gap": gap}}}

    def procesar(f):
        lista = [{"val": f"{b['val']:g} – {b['val'] + gap:g}", "count": b["count"]} for b in buckets(f, "rangos")]
        return resumen_terms(lista, f"Registros por rango de {campo}", "Rango")
    return "7. Range facet: registros de un orden por rangos de elevación o de año", params, procesar


def c8(a):
    grupos = {"Dentro de ASP": "dentro_asp:true", "Fuera de ASP": "dentro_asp:false",
              "Anomalía (2 o más algoritmos)": "n_algoritmos:[2 TO *]", "Elevación imputada": "elevacion_imputada:true",
              "Fecha imprecisa": "duracion_atipica:true", "Antes de crear el ASP": "recolectado_antes_creacion:true"}
    facet = {f"g{i}": {"type": "query", "q": q} for i, q in enumerate(grupos.values())}
    params = {"q": "*:*", "json.facet": facet}
    if a.get("provincia"):
        params["fq"] = f"provincia:{texto(a['provincia'])}"

    def procesar(f):
        lista = [{"val": nombre, "count": f.get(f"g{i}", {}).get("count", 0)} for i, nombre in enumerate(grupos)]
        return resumen_terms(lista, "Registros por grupo", "Grupo")
    return "8. Query facet: comparación de grupos de registros", params, procesar


def c9(a):
    params = {"q": "*:*",
              "json.facet": {"categorias": {"type": "terms", "field": "asp_categoria", "limit": -1,
                                            "facet": {"ordenes": {"type": "terms", "field": "orden", "limit": 5}}}}}
    if a.get("provincia"):
        params["fq"] = f"provincia:{texto(a['provincia'])}"

    def procesar(f):
        cats = buckets(f, "categorias")
        filas = [[c["val"], c["count"], o["val"], o["count"]] for c in cats for o in c["ordenes"]["buckets"]]
        return {"tabla": {"columnas": ["Categoría de manejo", "Registros", "Orden (top 5)", "Registros del orden"], "filas": filas},
                "grafico": {"titulo": "Registros por categoría de manejo",
                            "etiquetas": [c["val"] for c in cats], "valores": [c["count"] for c in cats]}}
    return "9. Facet anidado: los 5 órdenes principales de cada categoría de manejo", params, procesar


def c10(a):
    stats = {"elev_prom": "avg(elevacion_min)", "elev_min": "min(elevacion_min)",
             "elev_max": "max(elevacion_max)", "dur_prom": "avg(duracion_dias)"}
    params = {"q": "*:*",
              "json.facet": {"categorias": {"type": "terms", "field": "asp_categoria", "limit": -1, "facet": stats}}}
    if a.get("orden"):
        params["fq"] = f"orden:{texto(a['orden'])}"

    def procesar(f):
        cats = buckets(f, "categorias")
        filas = [[c["val"], c["count"], round(c["elev_prom"], 1), c["elev_min"], c["elev_max"], round(c["dur_prom"], 1)]
                 for c in cats]
        return {"tabla": {"columnas": ["Categoría de manejo", "Registros", "Elevación promedio (m)", "Elevación mínima (m)",
                                       "Elevación máxima (m)", "Duración promedio del muestreo (días)"], "filas": filas},
                "grafico": {"titulo": "Elevación promedio por categoría (m)",
                            "etiquetas": [c["val"] for c in cats], "valores": [round(c["elev_prom"], 1) for c in cats]}}
    return "10. Facet con estadísticas: elevación y duración del muestreo por categoría de manejo", params, procesar


CONSULTAS = {1: c1, 2: c2, 3: c3, 4: c4, 5: c5, 6: c6, 7: c7, 8: c8, 9: c9, 10: c10}


def poligono_wkt(puntos):
    if not isinstance(puntos, list) or len(puntos) < 3:
        raise ErrorParametro("El polígono debe tener al menos 3 vértices.")
    coords = [(numero(p[1], "longitud"), numero(p[0], "latitud")) for p in puntos]
    area = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(coords, coords[1:] + coords[:1]))
    if area < 0:
        coords.reverse()
    coords.append(coords[0])
    return "POLYGON((" + ", ".join(f"{x:.6f} {y:.6f}" for x, y in coords) + "))"

def filtros_extra(fuente):
    fq = []
    if fuente.get("orden"):
        fq.append(f"orden:{texto(fuente['orden'])}")
    desde, hasta = fuente.get("anio_desde"), fuente.get("anio_hasta")
    if desde or hasta:
        a1 = int(numero(desde, "año inicial")) if desde else "*"
        a2 = int(numero(hasta, "año final")) if hasta else "*"
        if desde and hasta and a1 > a2:
            raise ErrorParametro("El año inicial no puede ser mayor que el año final.")
        fq.append(f"anio:[{a1} TO {a2}]")
    return fq


@app.errorhandler(ErrorParametro)
def error_parametro(e):
    return jsonify({"error": str(e)}), 400


@app.errorhandler(requests.exceptions.RequestException)
def error_conexion(e):
    return jsonify({"error": "No se pudo conectar con Solr."}), 502


@app.route("/")
def inicio():
    return send_file("index.html")


@app.route("/api/estado")
def estado():
    _, datos = solr({"q": "*:*", "rows": 0})
    return jsonify({"documentos": datos["response"]["numFound"]})


@app.route("/api/valores/<campo>")
def valores(campo):
    if campo not in CAMPOS_LISTA:
        raise ErrorParametro("Campo no permitido.")
    _, datos = solr({"q": "*:*", "rows": 0,
                     "json.facet": {"v": {"type": "terms", "field": campo, "limit": -1, "sort": "index asc"}}})
    return jsonify([b["val"] for b in datos["facets"].get("v", {}).get("buckets", [])])


@app.route("/api/consulta/<int:n>")
def consulta(n):
    if n not in CONSULTAS:
        raise ErrorParametro("Consulta no existe.")
    descripcion, params, procesar = CONSULTAS[n](request.args)
    return responder(descripcion, params, request.args, procesar)


@app.route("/api/geo/proximidad")
def proximidad():
    a = request.args
    lat, lon, km = numero(a.get("lat"), "latitud"), numero(a.get("lon"), "longitud"), numero(a.get("km"), "radio")
    if km <= 0:
        raise ErrorParametro("El radio debe ser mayor que 0.")
    params = {"q": "*:*", "fq": ["{!geofilt}"] + filtros_extra(a), "sfield": "ubicacion", "pt": f"{lat},{lon}", "d": km,
              "sort": "geodist() asc", "fl": CAMPOS_TABLA + ",dist:geodist()",
              "json.facet": {"ubicaciones": FACET_UBICACIONES}}
    return responder(f"11. Proximidad: registros a menos de {km:g} km del punto seleccionado", params, a)


@app.route("/api/geo/poligono", methods=["POST"])
def poligono():
    cuerpo = request.get_json(silent=True) or {}
    wkt = poligono_wkt(cuerpo.get("puntos"))
    facet = {"ubicaciones": FACET_UBICACIONES}
    params = {"q": "*:*", "fq": ["{!field f=ubicacion_rpt}Intersects(" + wkt + ")"] + filtros_extra(cuerpo)}
    if not cuerpo.get("facets"):
        params["json.facet"] = facet
        return responder("12. Polígono: registros dentro del área dibujada", params, cuerpo)

    facet.update({"ordenes": {"type": "terms", "field": "orden", "limit": 10},
                  "asp": {"type": "terms", "field": "asp_nombre", "limit": 10},
                  "elev_prom": "avg(elevacion_min)", "elev_min": "min(elevacion_min)", "elev_max": "max(elevacion_max)"})
    params["json.facet"] = facet

    def procesar(f):
        res = resumen_terms(buckets(f, "ordenes"), "Registros por orden dentro del polígono", "Orden")
        res["tabla"] = {"columnas": ["ASP", "Registros"], "filas": [[b["val"], b["count"]] for b in buckets(f, "asp")]}
        if f.get("count"):
            res["estadisticas"] = {"Elevación promedio (m)": round(f["elev_prom"], 1),
                                   "Elevación mínima (m)": f["elev_min"], "Elevación máxima (m)": f["elev_max"]}
        return res
    return responder("13. Polígono con facets: órdenes, ASP y elevación dentro del área dibujada", params, cuerpo, procesar)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)