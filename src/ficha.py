"""Datos que muestra la página web (solo lectura). No arma HTML ni usa IA.

Carga todo lo necesario en memoria con pocas consultas (alcanza de sobra para este prototipo)
y arma el buscador, la lista de denuncias recientes y la ficha de cada persona.
"""
import unicodedata
from datetime import date

from . import db
from .puntaje import calcular_perfil, estado_operacion

DIAS_RECIENTE = 90
_DIAS_HISTORIAL = 3650
_VIGENTES = ("vigente", "sin notificar")
# "Vínculo con el denunciado" dice qué es el denunciante PARA el denunciado; visto al revés se invierte.
_VINCULO_INVERSO = {"madre": "hijo/a", "padre": "hijo/a", "hijo/a": "madre/padre", "hijo": "madre/padre",
                    "hija": "madre/padre"}


def _normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFD", (texto or "").lower())
    return " ".join("".join(c if c.isalnum() else " " for c in texto if unicodedata.category(c) != "Mn").split())


def nombre_completo(persona: dict) -> str:
    partes = [persona.get("apellido"), persona.get("nombre")]
    return ", ".join(p for p in partes if p) or "Persona sin nombre"


class Datos:
    """Una foto de la base en el momento del pedido."""

    def __init__(self, hoy: date):
        self.hoy = hoy
        conn = db.get_connection()
        try:
            with conn.cursor() as cur:
                def filas(sql):
                    cur.execute(sql)
                    columnas = [d[0] for d in cur.description]
                    return [dict(zip(columnas, f)) for f in cur.fetchall()]

                self.personas = {p["id"]: p for p in filas("SELECT * FROM personas")}
                self.denuncias = {d["id"]: d for d in filas(
                    """SELECT d.id, d.expediente_sac, d.unidad_judicial, d.fecha_denuncia AS fecha, d.fecha_hechos,
                              d.resumen, d.requiere_revision, d.ampliacion_de, c.fecha_recibido AS recibida
                       FROM denuncias d LEFT JOIN correos_recibidos c ON c.id = d.correo_id""")}
                self.participaciones = filas("SELECT * FROM participaciones ORDER BY id")
                self.expedientes = {e["nro"]: e for e in filas("SELECT * FROM expedientes")}
                self.operaciones = filas(
                    """SELECT id_operacion AS id, expediente_nro AS expediente, codigo, operacion, detalle,
                              persona_afectada_id AS afectada, persona_protegida_id AS protegida, fecha_firma,
                              fecha_notificacion, fecha_vencimiento, prorroga_de, cancela_a, recibida
                       FROM operaciones_sac ORDER BY fecha_firma, id_operacion""")
                self.relaciones = filas("SELECT * FROM relaciones_expedientes")
                self.indicadores: dict[int, list[str]] = {}
                for f in filas("SELECT denuncia_id, indicador FROM reporte_indicadores WHERE presente"):
                    self.indicadores.setdefault(f["denuncia_id"], []).append(f["indicador"])
                self.coincidencias = filas("SELECT * FROM posibles_coincidencias WHERE estado = 'pendiente'")
        finally:
            conn.close()

    # ------------------------------------------------------------ piezas
    def participantes(self, denuncia_id: int) -> list[dict]:
        return [p for p in self.participaciones if p["denuncia_id"] == denuncia_id]

    def denuncias_de(self, persona_id: int, rol: str | None = None) -> list[dict]:
        ids = {p["denuncia_id"] for p in self.participaciones
               if p["persona_id"] == persona_id and p["denuncia_id"] and (rol is None or p["rol"] == rol)}
        return [self.denuncias[i] for i in sorted(ids)]

    def estado(self, operacion: dict) -> dict:
        return estado_operacion(operacion, self.operaciones, self.hoy)

    def perfil(self, persona_id: int) -> dict:
        denuncias = [{**d, "indicadores": self.indicadores.get(d["id"], [])}
                     for d in self.denuncias_de(persona_id, "denunciado")]
        return calcular_perfil(denuncias, [o for o in self.operaciones if o["afectada"] == persona_id], self.hoy)

    def paralelos(self, expediente: str, estado: str = "confirmada") -> list[str]:
        return sorted({r["paralelo"] if r["expediente"] == expediente else r["expediente"]
                       for r in self.relaciones
                       if r["estado"] == estado and expediente in (r["expediente"], r["paralelo"])})

    def ultimo_movimiento(self, persona_id: int) -> date | None:
        fechas = [o["fecha_firma"] for o in self.operaciones if persona_id in (o["afectada"], o["protegida"])]
        fechas += [d["fecha"] for d in self.denuncias_de(persona_id)]
        return max((f for f in fechas if f), default=None)

    def expedientes_con_participacion(self, persona_id: int) -> set[str]:
        return {p["expediente_nro"] for p in self.participaciones
                if p["persona_id"] == persona_id and p["expediente_nro"]}

    def organismos_activos(self, persona_id: int, hasta=None) -> int:
        """Expedientes del SAC de la persona con una medida vigente o con movimiento en el último año,
        contando solo lo que ya había llegado cuando entró la denuncia (`hasta`)."""
        activos = 0
        for nro in self.expedientes_con_participacion(persona_id):
            ops = [o for o in self.operaciones
                   if o["expediente"] == nro and (hasta is None or o["recibida"] <= hasta)]
            if any(self.estado(o)["estado"] in _VIGENTES or (self.hoy - o["fecha_firma"]).days <= 365 for o in ops):
                activos += 1
        return activos

    def relacion(self, persona_id: int, otra_id: int) -> str:
        """Qué es `otra` respecto de `persona`, según la denuncia más reciente que las une."""
        comunes = sorted(
            (d for d in self.denuncias_de(persona_id)
             if any(p["persona_id"] == otra_id for p in self.participantes(d["id"]))),
            key=lambda d: d["fecha"] or date.min, reverse=True)
        for denuncia in comunes:
            partes = self.participantes(denuncia["id"])
            denunciante = next((p for p in partes if p["rol"] == "denunciante" and p["vinculo_con_denunciado"]), None)
            if denunciante:
                vinculo = denunciante["vinculo_con_denunciado"]
                return vinculo if denunciante["persona_id"] == otra_id else _VINCULO_INVERSO.get(vinculo, vinculo)
        return ""

    # ------------------------------------------------------------ pantallas
    def buscar(self, texto: str) -> list[dict]:
        """Por apellido y nombre (en cualquier orden, sin tildes) o por DNI (3 dígitos o más)."""
        buscado = _normalizar(texto)
        if not buscado:
            return []
        digitos = "".join(c for c in texto if c.isdigit())
        es_dni = len(digitos) >= 3 and not any(c.isalpha() for c in texto)
        encontrados = []
        for persona in self.personas.values():
            if es_dni:
                coincide = any(digitos in (d or "") for d in [persona["dni"], *persona["dni_variantes"]])
            else:
                nombre = _normalizar(f"{persona['apellido'] or ''} {persona['nombre'] or ''}")
                coincide = all(palabra in nombre for palabra in buscado.split())
            if coincide:
                ids = {d["id"] for d in self.denuncias_de(persona["id"], "denunciado") if not d["ampliacion_de"]}
                encontrados.append({"persona": persona, "denuncias": len(ids),
                                    "ultimo": self.ultimo_movimiento(persona["id"])})
        return sorted(encontrados, key=lambda r: r["ultimo"] or date.min, reverse=True)

    def recientes(self) -> list[dict]:
        """Denuncias de los últimos 90 días, con el riesgo de la persona denunciada."""
        resultado = []
        for denuncia in self.denuncias.values():
            if denuncia["ampliacion_de"] or (denuncia["fecha"] and (self.hoy - denuncia["fecha"]).days > DIAS_RECIENTE):
                continue
            denunciado = next((p["persona_id"] for p in self.participantes(denuncia["id"])
                               if p["rol"] == "denunciado"), None)
            fila = {"denuncia": denuncia, "persona": None}
            if denunciado:
                fueros = {self.expedientes[n]["fuero"] for n in self.expedientes_con_participacion(denunciado)}
                fila.update(persona=self.personas[denunciado], perfil=self.perfil(denunciado), fueros=len(fueros),
                            organismos=self.organismos_activos(denunciado, denuncia["recibida"]))
            resultado.append(fila)
        return sorted(resultado, key=lambda f: (f["denuncia"]["fecha"] or date.min, f["denuncia"]["id"]), reverse=True)

    def ficha(self, persona_id: int) -> dict | None:
        if persona_id not in self.personas:
            return None
        como_denunciado = [d for d in self.denuncias_de(persona_id, "denunciado") if not d["ampliacion_de"]]
        como_denunciante = [d for d in self.denuncias_de(persona_id, "denunciante") if not d["ampliacion_de"]]
        recientes = sorted(
            (d for d in self.denuncias_de(persona_id)
             if not d["ampliacion_de"] and d["fecha"] and (self.hoy - d["fecha"]).days <= DIAS_RECIENTE),
            key=lambda d: (d["fecha"], d["id"]), reverse=True)

        actuales, ya_mostrados = [], set()
        for denuncia in recientes:
            nros = [denuncia["expediente_sac"]] if denuncia["expediente_sac"] else []
            if nros:
                nros += self.paralelos(nros[0])
            ya_mostrados.update(nros)
            otro = next((p for p in self.participantes(denuncia["id"]) if p["persona_id"] != persona_id), None)
            mi_rol = next(p["rol"] for p in self.participantes(denuncia["id"]) if p["persona_id"] == persona_id)
            ampliaciones = [d for d in self.denuncias.values() if d["ampliacion_de"] == denuncia["id"]]
            actuales.append({
                "denuncia": denuncia, "ampliaciones": ampliaciones, "como_victima": mi_rol == "denunciante",
                "otra": self.personas.get(otro["persona_id"]) if otro else None,
                "vinculo": self.relacion(persona_id, otro["persona_id"]) or otro["rol"] if otro else "",
                "expedientes": [self._expediente(persona_id, n) for n in nros],
            })

        # Todo lo demás que tenga que ver con la persona, agrupado por expediente.
        nros = {o["expediente"] for o in self.operaciones if persona_id in (o["afectada"], o["protegida"])}
        nros |= self.expedientes_con_participacion(persona_id)
        for denuncia in self.denuncias_de(persona_id):
            if denuncia["expediente_sac"]:
                nros.add(denuncia["expediente_sac"])
                nros.update(self.paralelos(denuncia["expediente_sac"]))
        otras = [self._expediente(persona_id, n) for n in nros - ya_mostrados]
        otras = [e for e in otras if e["ultimo"] is None or (self.hoy - e["ultimo"]).days <= _DIAS_HISTORIAL]
        # Por último movimiento; si empatan, primero la que tiene medidas vigentes.
        otras.sort(key=lambda e: (e["ultimo"] or date.min, e["vigentes"]), reverse=True)

        # Denuncias sin número de expediente: se muestran aparte para que no queden ocultas.
        sueltas = [d for d in self.denuncias_de(persona_id) if not d["expediente_sac"] and d not in recientes]

        dudas = []
        for c in self.coincidencias:
            if persona_id in (c["persona_id"], c["persona_candidata_id"]):
                otra = c["persona_candidata_id"] if c["persona_id"] == persona_id else c["persona_id"]
                dudas.append({"persona": self.personas[otra], "motivo": c["motivo"]})

        return {
            "persona": self.personas[persona_id], "perfil": self.perfil(persona_id),
            "denunciado_en": len(como_denunciado), "denunciante_en": len(como_denunciante),
            "imputado": any(o["codigo"] == "IMPUTACION" and o["afectada"] == persona_id for o in self.operaciones),
            "actuales": actuales, "otras": otras, "sueltas": sueltas, "dudas": dudas,
        }

    def _expediente(self, persona_id: int, nro: str) -> dict:
        """Un expediente visto desde una persona: sus operaciones y denuncias."""
        registro = self.expedientes.get(nro)
        ops = [o for o in self.operaciones if o["expediente"] == nro and persona_id in (o["afectada"], o["protegida"])]
        mias = {d["id"] for d in self.denuncias_de(persona_id)}
        propias = [d for d in self.denuncias.values() if d["id"] in mias and d["expediente_sac"] == nro]
        # Un expediente de VF sin denuncia propia muestra la denuncia penal de la que nace.
        de_origen = [(d, d["expediente_sac"]) for d in self.denuncias.values()
                     if d["id"] in mias and d["expediente_sac"] in self.paralelos(nro)] if registro else []
        items = [{"fecha": d["fecha"], "denuncia": d, "origen": None} for d in propias]
        if not propias:
            items += [{"fecha": d["fecha"], "denuncia": d, "origen": origen} for d, origen in de_origen]
        vigentes = 0
        for operacion in ops:
            estado = self.estado(operacion)
            vigentes += estado["estado"] in _VIGENTES
            items.append({"fecha": operacion["fecha_firma"], "operacion": operacion, "estado": estado})
        items.sort(key=lambda i: i["fecha"] or date.min, reverse=True)

        if registro:
            fuero, organismo, caratula = registro["fuero"], registro["organismo"], registro["caratula"]
        else:   # el SAC todavía no comunicó nada de este expediente: sale de la denuncia
            sede = next((d["unidad_judicial"] for d in self.denuncias.values()
                         if d["expediente_sac"] == nro and d["unidad_judicial"]), None)
            penal = (sede or "").upper().startswith("UNIDAD JUDICIAL")
            fuero = "Penal" if penal else "Violencia Familiar y de Género" if sede else "Denuncia"
            organismo, caratula = sede, None

        contrapartes: dict[int, str] = {}
        for item in items:
            if "denuncia" in item:
                for p in self.participantes(item["denuncia"]["id"]):
                    contrapartes.setdefault(p["persona_id"], p["rol"])
        for operacion in ops:
            for clave, rol in (("protegida", "persona protegida"), ("afectada", "afectado")):
                if operacion[clave]:
                    contrapartes.setdefault(operacion[clave], rol)
        contrapartes.pop(persona_id, None)

        return {
            "nro": nro, "fuero": fuero, "organismo": organismo, "caratula": caratula, "items": items,
            "ultimo": max((i["fecha"] for i in items if i["fecha"]), default=None), "vigentes": vigentes,
            "mismo_hecho": self.paralelos(nro), "mismo_hecho_dudoso": self.paralelos(nro, "por revisar"),
            "contrapartes": [(self.personas[i], self.relacion(persona_id, i) or rol) for i, rol in contrapartes.items()],
            "como_victima": any(o["protegida"] == persona_id for o in ops)
                            or any(p["rol"] == "denunciante" and p["persona_id"] == persona_id
                                   for i in items if "denuncia" in i for p in self.participantes(i["denuncia"]["id"])),
        }


def detalle_denuncia(denuncia_id: int) -> dict | None:
    """El texto de una denuncia y los indicadores encontrados, con sus citas."""
    conn = db.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT expediente_sac, unidad_judicial, fecha_denuncia, relato_completo FROM denuncias WHERE id=%s",
                        (denuncia_id,))
            fila = cur.fetchone()
            if fila is None:
                return None
            cur.execute("""SELECT indicador, camino1_presente, menciones FROM reporte_indicadores
                           WHERE denuncia_id=%s AND presente ORDER BY indicador""", (denuncia_id,))
            indicadores = [
                {"codigo": codigo, "formulario": bool(formulario),
                 "citas": [m["cita"] for m in menciones or [] if m.get("cita_verificada")]}
                for codigo, formulario, menciones in cur.fetchall()
            ]
    finally:
        conn.close()
    return {"expediente": fila[0], "unidad_judicial": fila[1], "fecha": fila[2], "texto": fila[3],
            "indicadores": indicadores}
