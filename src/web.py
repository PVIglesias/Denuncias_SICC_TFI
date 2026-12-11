"""Página web (solo "Modo usuario"): buscar una persona y ver su ficha.

    python -m src.web                      # abre en http://127.0.0.1:8000
    python -m src.web --hoy 2026-11-28     # calcula como si hoy fuera esa fecha (la de la maqueta)

Es un prototipo para usar en la propia computadora: escucha solo en 127.0.0.1, no tiene usuarios ni
contraseña, es de solo lectura y no carga nada desde Internet salvo la tipografía.
"""
import argparse
import logging
import re
from datetime import date
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import pesos
from .ficha import Datos, detalle_denuncia, nombre_completo
from .indicadores import GRUPOS

logger = logging.getLogger(__name__)

_ESTILOS = Path(__file__).with_name("web_estilos.css")
_DESCRIPCIONES = {codigo: texto.split(":")[0] for grupo in GRUPOS.values() for codigo, texto in grupo.items()}
_ETIQUETAS_CATEGORIA = {"denuncias": "Denuncias", "medidas": "Medidas", "penal": "Penal",
                        "salud": "Salud mental", "ninez": "Niñez y familia"}
_CHIP_ESTADO = {"vigente": ("c-red", "vigente"), "sin notificar": ("c-warn", "sin notificar"),
                "vencida": ("", "vencida"), "cancelada": ("", "sin efecto")}


def e(valor) -> str:
    """Todo dato que viene de la base pasa por acá: los textos llegan por mail y no son confiables."""
    return escape("" if valor is None else str(valor), quote=True)


def fecha(valor: date | None) -> str:
    return valor.strftime("%d/%m/%Y") if valor else "—"


def sede(texto: str | None) -> str:
    """'UNIDAD JUDICIAL 16 - DIR. GRAL. POL. JUD.' -> 'UNIDAD JUDICIAL 16' (el OCR a veces cambia un punto por coma)."""
    return re.sub(r"\s*[-–]\s*DIR[.,] GRAL[.,] POL[.,] JUD[.,]?\s*$", "", texto or "")


def plural(n: int, palabra: str, plural_: str | None = None) -> str:
    return f"{n} {palabra if n == 1 else plural_ or palabra + 's'}"


def chip(texto: str, clase: str = "") -> str:
    return f'<span class="chip {clase}">{e(texto)}</span>'


def chip_franja(franja: str) -> str:
    return chip(franja, f"fr{[n for _, n in pesos.FRANJAS].index(franja) + 1}")


def pagina(titulo: str, cuerpo: str, hoy: date) -> str:
    return f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(titulo)} · SICC</title>
<link href="https://fonts.googleapis.com/css2?family=Schibsted+Grotesk:wght@400;500;600;700&display=swap" rel="stylesheet">
<link href="/estilos.css" rel="stylesheet"></head>
<body><header class="top"><a class="brand" href="/"><b>SICC</b><span>Sistema de Identificación de Casos Complejos</span></a>
<span class="today">Hoy: {fecha(hoy)} · datos sintéticos</span></header><main class="wrap">{cuerpo}</main></body></html>"""


# ---------------------------------------------------------------- inicio: buscador
def pantalla_inicio(datos: Datos, busqueda: str = "") -> str:
    if busqueda.strip():
        resultados = datos.buscar(busqueda)
        filas = "".join(
            f'<li><a href="/persona?id={r["persona"]["id"]}"><span class="n">{e(nombre_completo(r["persona"]))}</span>'
            f'<span class="s">DNI {e(r["persona"]["dni"] or "sin dato")} · '
            f'{"denunciado en " + plural(r["denuncias"], "denuncia") if r["denuncias"] else "sin denuncias como denunciado"}'
            f' · últ. mov. {fecha(r["ultimo"])}</span></a></li>'
            for r in resultados)
        lista = (f'<p class="legend">{plural(len(resultados), "resultado")}</p><ul class="rlist">{filas}</ul>'
                 if resultados else '<p class="empty">No se encontraron personas con ese dato.</p>')
    else:
        filas = "".join(_fila_reciente(f) for f in datos.recientes())
        lista = '<h2 class="rtit">Denuncias recientes <small>últimos 90 días</small></h2>' + (
            f'<ul class="rlist">{filas}</ul>' if filas else '<p class="empty">Todavía no hay denuncias recientes.</p>')
    cuerpo = f"""<section class="home"><h1>Buscar persona</h1><p class="legend">Por apellido y nombre, o DNI.</p>
<form class="qrow" method="post" action="/buscar" role="search">
<input class="search" name="q" value="{e(busqueda)}" placeholder="Ej.: Ocampo · 28994120" autocomplete="off" autofocus aria-label="Buscar persona">
<button class="btn" type="submit">Buscar</button></form>{lista}</section>"""
    return pagina("Buscar persona", cuerpo, datos.hoy)


def _fila_reciente(f: dict) -> str:
    d = f["denuncia"]
    base = f'{fecha(d["fecha"])} · {e(sede(d["unidad_judicial"]) or "sin sede informada")}'
    if not f["persona"]:   # no se pudo identificar al denunciado: igual se ve, para que no se pierda
        return (f'<li><a href="/denuncia?id={d["id"]}"><span class="n">Denunciado sin identificar {chip("revisar", "c-warn")}</span>'
                f'<span class="s">{base}</span></a></li>')
    if f["fueros"]:
        detalle = f'antecedentes en {plural(f["fueros"], "fuero")}'
        if f["organismos"]:
            detalle += f' · {plural(f["organismos"], "organismo")} con causas activas'
    else:
        detalle = "sin antecedentes registrados"
    return (f'<li><a href="/persona?id={f["persona"]["id"]}"><span class="n">{e(nombre_completo(f["persona"]))} '
            f'{chip_franja(f["perfil"]["franja"])}</span><span class="s">{base} · {detalle}</span></a></li>')


# ---------------------------------------------------------------- ficha
def pantalla_ficha(datos: Datos, ficha: dict) -> str:
    persona, perfil = ficha["persona"], ficha["perfil"]
    roles = [chip(f'Denunciado en {plural(ficha["denunciado_en"], "denuncia")}' if ficha["denunciado_en"]
                  else "Sin denuncias como denunciado")]
    if ficha["imputado"]:
        roles.append(chip("Imputado"))
    if ficha["denunciante_en"]:
        roles.append(chip(f'Víctima o denunciante en {ficha["denunciante_en"]}', "c-blue"))

    personales = [("Apellido y nombres", nombre_completo(persona)), ("DNI", persona["dni"] or "sin dato")]
    if persona["dni_variantes"]:
        personales.append(("También figura como", ", ".join(persona["dni_variantes"])))
    personales += [("Edad", f'{persona["edad"]} años' if persona["edad"] is not None else "sin dato"),
                   ("Teléfono", persona["telefono"] or "sin dato"), ("Domicilio", persona["domicilio"] or "sin dato")]
    datos_personales = "".join(f"<dt>{e(k)}</dt><dd>{e(v)}</dd>" for k, v in personales)

    avisos = "".join(
        f'<p class="aviso">Posible coincidencia, para revisar: <a href="/persona?id={d["persona"]["id"]}">'
        f'{e(nombre_completo(d["persona"]))}</a> ({e(d["motivo"])}). Sus antecedentes no están sumados acá.</p>'
        for d in ficha["dudas"])

    actuales = ""
    if ficha["actuales"]:
        titulo = "Denuncias recientes" if len(ficha["actuales"]) > 1 else "Denuncia actual"
        actuales = (f'<div class="sec actual"><h2>{titulo} <small>últimos 90 días</small></h2>'
                    + "".join(_actuacion(a) for a in ficha["actuales"]) + "</div>")

    otras = "".join(_expediente(x) for x in ficha["otras"])
    otras += "".join(
        f'<div class="evento"><b>{fecha(d["fecha"])}</b> · Denuncia sin número de expediente'
        f'<p class="eres">{e(d["resumen"])}</p><a class="linkbtn" href="/denuncia?id={d["id"]}">Ver denuncia</a></div>'
        for d in ficha["sueltas"])
    titulo_otras = "Otras causas" if ficha["actuales"] else "Expedientes y operaciones"

    cuerpo = f"""<div class="fwrap"><a class="back" href="/">← Volver a la búsqueda</a><section class="panel">
<div class="fhead"><div class="fid"><h1>{e(nombre_completo(persona))}</h1><div class="roles">{"".join(roles)}</div>
<details><summary class="boton">Datos personales</summary><dl class="kv">{datos_personales}</dl></details></div>
<a class="score" href="#desglose"><span class="lbl">Perfil orientativo (pesos predefinidos)</span>
<span class="big"><b>{perfil["total"]:g}</b>{chip_franja(perfil["franja"])}</span><span class="linkbtn">Ver detalle y desglose</span></a></div>
{_desglose(perfil, {o["id"]: o["operacion"] or o["codigo"] for o in datos.operaciones})}{avisos}{actuales}
<div class="sec"><h2>{titulo_otras} <small>últimos 10 años · por último movimiento</small></h2>
{otras or '<p class="empty">No registra otras causas en el sistema.</p>'}</div>
<div class="sec limits">Muestra solo denuncias recibidas y operaciones del catálogo comunicadas por el SAC. La ausencia de información no equivale a ausencia de la circunstancia. El sistema informa, no decide.</div>
</section></div>"""
    return pagina(nombre_completo(persona), cuerpo, datos.hoy)


def _concepto(texto: str) -> str:
    """'estrangulamiento' -> su descripción; 'DUAL (vigente)' o la recurrencia quedan como están."""
    descripcion = _DESCRIPCIONES.get(texto)
    return descripcion[0].upper() + descripcion[1:] if descripcion else texto


def _concepto_item(item: dict, operaciones: dict[str, str]) -> str:
    """Para las actas del SAC, el nombre completo de la operación y su estado."""
    if item["origen"] not in operaciones:
        return _concepto(item["concepto"])
    estado = item["concepto"][item["concepto"].find("("):]
    return operaciones[item["origen"]] + ("" if estado == "(evento)" else f" {estado}")


def _desglose(perfil: dict, operaciones: dict[str, str]) -> str:
    barras = "".join(
        f'<div class="bar"><span>{_ETIQUETAS_CATEGORIA[c["codigo"]]}</span>'
        f'<span class="t"><i style="width:{c["valor"] / c["tope"] * 100:.0f}%"></i></span>'
        f'<span class="v">{c["valor"]:.1f}/{c["tope"]}</span></div>'
        for c in perfil["categorias"])
    filas = ""
    for c in perfil["categorias"]:
        for n, i in enumerate(c["items"]):
            rotulo = ""
            if n == 0:
                rotulo = f'<b>{e(c["nombre"])}</b>'
                if c["bruto"] > c["tope"]:
                    rotulo += f'<br><span class="legend">tope {c["tope"]}; sumaba {c["bruto"]:.1f}</span>'
            filas += (f'<tr><td>{rotulo}</td><td>{e(_concepto_item(i, operaciones))}</td><td>{fecha(i["fecha"])}</td>'
                      f'<td class="num">{i["peso"]}</td><td class="num">×{i["factor"]:g}</td>'
                      f'<td class="num">{i["valor"]:.1f}</td></tr>')
    return f"""<div class="desglose" id="desglose"><div class="dtitulo"><h2>Detalle del puntaje</h2><a href="#cerrar">Cerrar</a></div>
<div class="bars">{barras}</div>
<p class="legend">Peso × factor temporal, con tope por categoría. Lo vigente cuenta completo. {e(perfil["version_pesos"])}.</p>
<div class="scroll"><table><thead><tr><th>Categoría</th><th>Elemento</th><th>Fecha</th><th class="num">Peso</th><th class="num">Factor</th><th class="num">Aporta</th></tr></thead><tbody>{filas}</tbody></table></div>
<p class="legend">Orientativo: no reemplaza la lectura de las denuncias ni de las actuaciones.</p></div>"""


def _actuacion(a: dict) -> str:
    d = a["denuncia"]
    otra = ""
    if a["otra"]:
        prefijo = chip("acá figura como víctima", "c-blue") + " Denunciado: " if a["como_victima"] else ""
        otra = (f'<div class="epar">{prefijo}<a href="/persona?id={a["otra"]["id"]}"><b>{e(nombre_completo(a["otra"]))}</b></a>'
                f' · {e(a["vinculo"])}</div>')
    revision = " " + chip("datos en revisión", "c-warn") if d["requiere_revision"] else ""
    ampliaciones = "".join(
        f' · <a class="linkbtn" href="/denuncia?id={x["id"]}">Ver ampliación del {fecha(x["fecha"])}</a>'
        for x in a["ampliaciones"])
    expedientes = ""
    if a["expedientes"]:
        titulo = f'Este hecho tramita en {len(a["expedientes"])} expedientes' if len(a["expedientes"]) > 1 else "Expediente"
        expedientes = (f'<div class="eexp"><div class="legend">{titulo}</div>'
                       + "".join(_expediente(x, simple=True) for x in a["expedientes"]) + "</div>")
    return (f'<article class="evento"><div><b>{fecha(d["fecha"])}</b> · {e(sede(d["unidad_judicial"]))}</div>{otra}'
            f'<p class="eres">{e(d["resumen"] or "Sin resumen: el análisis no se pudo completar.")}</p>'
            f'<a class="linkbtn" href="/denuncia?id={d["id"]}">Ver denuncia</a>{ampliaciones}{revision}{expedientes}</article>')


def _expediente(x: dict, simple: bool = False) -> str:
    if simple:   # dentro de la denuncia actual: carátula corta
        quienes = e(sede(x["organismo"]))
    else:
        quienes = "<br>".join(f'<b>{e(nombre_completo(p))}</b> · {e(rel)}' for p, rel in x["contrapartes"]) \
                  or e(sede(x["organismo"]))
    derecha = f'<span>últ. mov. {fecha(x["ultimo"])}</span>'
    if not simple and x["mismo_hecho"]:
        derecha += f'<span>mismo hecho que exp. {e(", ".join(x["mismo_hecho"]))}</span>'
    if x["mismo_hecho_dudoso"]:
        derecha += f'<span>posible mismo hecho (por revisar): {e(", ".join(x["mismo_hecho_dudoso"]))}</span>'
    if x["vigentes"]:
        derecha += chip(plural(x["vigentes"], "vigente"), "c-red")
    if not simple and x["como_victima"]:
        derecha += chip("acá figura como víctima", "c-blue")
    items = "".join(_item(i) for i in x["items"]) or '<li class="empty">Sin operaciones del SAC para esta persona.</li>'
    organismo = " · ".join(v for v in (sede(x["organismo"]), x["caratula"]) if v)
    return (f'<details class="exp"><summary><span class="a">{e(x["fuero"])} · {e(x["nro"])}</span>'
            f'<span class="b">{quienes}</span><span class="r">{derecha}</span></summary>'
            f'<div class="org">{e(organismo)}</div><ul class="ops">{items}</ul></details>')


def _item(i: dict) -> str:
    if "denuncia" in i:
        d = i["denuncia"]
        titulo = "Ampliación de denuncia" if d["ampliacion_de"] else "Denuncia"
        titulo += f' (origen: exp. {i["origen"]})' if i["origen"] else ""
        return (f'<li><span class="d">{fecha(i["fecha"])}</span><span><b>{e(titulo)}</b><br><span class="x">{e(d["resumen"])}</span>'
                f' <a class="linkbtn" href="/denuncia?id={d["id"]}">ver denuncia</a></span><span></span></li>')
    o, estado = i["operacion"], i["estado"]
    vence = ""
    if estado["vence"] and estado["estado"] in ("vigente", "sin notificar"):
        vence = f'<br><span class="x">vence {fecha(estado["vence"])}</span>'
    marca = ""
    if estado["estado"] in _CHIP_ESTADO:   # los "eventos" (imputación, condena...) no tienen estado
        clase, texto = _CHIP_ESTADO[estado["estado"]]
        marca = chip(texto, clase)
    return (f'<li><span class="d">{fecha(i["fecha"])}</span><span><b>{e(o["operacion"] or o["codigo"])}</b><br>'
            f'<span class="x">{e(o["detalle"])}</span>{vence}</span><span>{marca}</span></li>')


# ---------------------------------------------------------------- una denuncia
def pantalla_denuncia(detalle: dict, hoy: date) -> str:
    indicadores = "".join(
        f'<tr><td>{e(_concepto(i["codigo"]))}</td><td>{"formulario" if i["formulario"] else "relato (IA)"}</td>'
        f'<td>{"<br>".join("«" + e(c) + "»" for c in i["citas"]) or "—"}</td></tr>'
        for i in detalle["indicadores"])
    tabla = (f'<div class="scroll"><table><thead><tr><th>Indicador</th><th>Sale de</th><th>Frase de la denuncia</th></tr></thead>'
             f'<tbody>{indicadores}</tbody></table></div>' if indicadores
             else '<p class="empty">No hay indicadores registrados.</p>')
    cuerpo = f"""<div class="fwrap"><a class="back" href="/">← Volver a la búsqueda</a><section class="panel">
<div class="sec"><h1>Denuncia · expediente {e(detalle["expediente"] or "sin número")}</h1>
<p class="legend">{fecha(detalle["fecha"])} · {e(sede(detalle["unidad_judicial"]))}</p></div>
<div class="sec"><h2>Indicadores detectados</h2>{tabla}</div>
<div class="sec limits"><div class="doc">{e(detalle["texto"])}</div></div></section></div>"""
    return pagina("Denuncia", cuerpo, hoy)


# ---------------------------------------------------------------- servidor
def crear_servidor(puerto: int, hoy: date | None = None) -> ThreadingHTTPServer:
    class Pedido(BaseHTTPRequestHandler):
        def _hoy(self) -> date:
            return hoy or date.today()

        def _responder(self, codigo: int, contenido: str, tipo: str = "text/html"):
            cuerpo = contenido.encode("utf-8")
            self.send_response(codigo)
            self.send_header("Content-Type", f"{tipo}; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                             "font-src https://fonts.gstatic.com; form-action 'self'; base-uri 'none'")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(cuerpo)

        def _host_propio(self) -> bool:
            # Evita que otra página abierta en el navegador lea la ficha usando otro nombre de dominio.
            if self.headers.get("Host", "") in (f"127.0.0.1:{puerto}", f"localhost:{puerto}"):
                return True
            self._responder(403, "Acceso no permitido", "text/plain")
            return False

        def _atender(self, generar):
            try:
                contenido = generar()
            except Exception:
                logger.exception("Error al armar la página")
                self._responder(500, "No se pudo armar la página. Revisá que PostgreSQL esté encendido.", "text/plain")
                return
            if contenido is None:
                self._responder(404, "No encontrado", "text/plain")
            else:
                self._responder(200, contenido)

        def do_GET(self):
            if not self._host_propio():
                return
            url = urlsplit(self.path)
            if url.path == "/estilos.css":
                self._responder(200, _ESTILOS.read_text(encoding="utf-8"), "text/css")
                return
            numero = parse_qs(url.query).get("id", [""])[0]
            numero = int(numero) if numero.isdigit() and len(numero) < 10 else None

            def generar():
                if url.path == "/":
                    return pantalla_inicio(Datos(self._hoy()))
                if url.path == "/persona" and numero is not None:
                    datos = Datos(self._hoy())
                    ficha = datos.ficha(numero)
                    return pantalla_ficha(datos, ficha) if ficha else None
                if url.path == "/denuncia" and numero is not None:
                    detalle = detalle_denuncia(numero)
                    return pantalla_denuncia(detalle, self._hoy()) if detalle else None
                return None

            self._atender(generar)

        def do_POST(self):
            # La búsqueda va por POST para que nombres y DNI no queden en la dirección ni en el historial.
            if not self._host_propio():
                return
            if urlsplit(self.path).path != "/buscar":
                self._responder(404, "No encontrado", "text/plain")
                return
            largo = min(int(self.headers.get("Content-Length") or 0), 2000)
            busqueda = parse_qs(self.rfile.read(largo).decode("utf-8", "replace")).get("q", [""])[0][:100]
            self._atender(lambda: pantalla_inicio(Datos(self._hoy()), busqueda))

        def log_message(self, formato, *args):
            pass   # no se registran los pedidos

    return ThreadingHTTPServer(("127.0.0.1", puerto), Pedido)


def main() -> None:
    argumentos = argparse.ArgumentParser(description="Página web del SICC (Modo usuario).")
    argumentos.add_argument("--puerto", type=int, default=8000)
    argumentos.add_argument("--hoy", type=date.fromisoformat, help="fecha de referencia AAAA-MM-DD")
    opciones = argumentos.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    servidor = crear_servidor(opciones.puerto, opciones.hoy)
    print(f"Página disponible en http://127.0.0.1:{opciones.puerto}   (Ctrl+C para apagarla)")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        servidor.server_close()


if __name__ == "__main__":
    main()
