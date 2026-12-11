"""Perfil de riesgo de una persona. Es una CUENTA con pesos fijos (src/pesos.py): no usa IA.
Reproduce el cálculo de la maqueta del grupo. El perfil es orientativo: informa, no decide.

    python -m src.puntaje 28994120                    # perfil de esa persona (por DNI)
    python -m src.puntaje 28994120 --hoy 2026-11-28   # calculado como si hoy fuera esa fecha

Cuenta:
  - De sus denuncias COMO DENUNCIADA: peso de cada indicador x factor según la antigüedad de los hechos.
    Cada indicador cuenta una sola vez (el valor más alto). Suma un extra por recurrencia.
  - De las operaciones del SAC que la afectan: peso x factor (lo vigente cuenta entero).
  - Cada categoría tiene un tope. La suma da el puntaje (0 a 100) y la franja.
"""
import argparse
import math
from datetime import date

from . import db, pesos
from .matching import normalizar_documento


def factor_temporal(fecha: date, hoy: date) -> float:
    dias = (hoy - fecha).days
    if dias < 0:
        return 1.0
    for hasta, factor in pesos.FACTOR_TEMPORAL:
        if dias <= hasta:
            return factor
    return 0.0


def estado_operacion(operacion: dict, todas: list[dict], hoy: date) -> dict:
    """{"estado": evento | cancelada | vigente | sin notificar | vencida, "fecha": la que se usa
    para la antigüedad, "vence": fecha de vencimiento con prórrogas, o None}.
    `todas` son las operaciones donde buscar cancelaciones y prórrogas."""
    _, como_vence, _ = pesos.OPERACIONES[operacion["codigo"]]
    firma = operacion["fecha_firma"]
    if como_vence == "evento":
        return {"estado": "evento", "fecha": firma, "vence": None}
    cancelacion = next((o for o in todas if o["cancela_a"] == operacion["id"]), None)
    if cancelacion:
        return {"estado": "cancelada", "fecha": cancelacion["fecha_firma"], "vence": None}
    notificada = operacion["fecha_notificacion"] is not None
    if como_vence == "hasta_cancelacion":
        return {"estado": "vigente" if notificada else "sin notificar", "fecha": firma, "vence": None}
    vence = operacion["fecha_vencimiento"]
    for otra in todas:   # una prórroga extiende el vencimiento
        if operacion["id"] in (otra["prorroga_de"] or []) and otra["fecha_vencimiento"]:
            vence = max(vence, otra["fecha_vencimiento"]) if vence else otra["fecha_vencimiento"]
    if not notificada:
        return {"estado": "sin notificar", "fecha": firma, "vence": vence}
    if vence and vence >= hoy:
        return {"estado": "vigente", "fecha": firma, "vence": vence}
    return {"estado": "vencida", "fecha": vence or firma, "vence": vence}


def calcular_perfil(denuncias: list[dict], operaciones: list[dict], hoy: date) -> dict:
    """Cuenta pura, sin base de datos.
    denuncias: las que tienen a la persona como denunciada; cada una con "id", "fecha" (de la denuncia),
      "fecha_hechos", "ampliacion_de" e "indicadores" (códigos presentes).
    operaciones: las del SAC que afectan a la persona (formato de estado_operacion)."""
    items: dict[str, list[dict]] = {categoria: [] for categoria in pesos.CATEGORIAS}

    mejores: dict[str, dict] = {}
    for denuncia in denuncias:
        fecha = denuncia["fecha_hechos"] or denuncia["fecha"]
        factor = factor_temporal(fecha, hoy) if fecha else 1.0
        for codigo in denuncia["indicadores"]:
            if codigo not in pesos.INDICADORES:
                continue
            valor = pesos.INDICADORES[codigo] * factor
            grupo = pesos.GRUPOS_DE_PESO.get(codigo, codigo)
            if grupo not in mejores or valor > mejores[grupo]["valor"]:
                mejores[grupo] = {"concepto": codigo, "peso": pesos.INDICADORES[codigo], "factor": factor,
                                  "valor": valor, "fecha": fecha, "origen": denuncia["id"]}
    items["denuncias"] += mejores.values()

    recientes = sum(1 for d in denuncias
                    if not d["ampliacion_de"] and d["fecha"] and (hoy - d["fecha"]).days <= 365)
    if recientes > 1:
        valor = min((recientes - 1) * pesos.RECURRENCIA_POR_DENUNCIA, pesos.RECURRENCIA_MAXIMO)
        items["denuncias"].append({"concepto": f"recurrencia: {recientes} denuncias en 12 meses", "peso": valor,
                                   "factor": 1.0, "valor": valor, "fecha": hoy, "origen": None})

    for operacion in operaciones:
        if operacion["codigo"] not in pesos.OPERACIONES:
            continue
        peso, _, categoria = pesos.OPERACIONES[operacion["codigo"]]
        estado = estado_operacion(operacion, operaciones, hoy)
        if (hoy - estado["fecha"]).days > pesos.DIAS_MAXIMOS_OPERACION:
            continue
        vigente = estado["estado"] in ("vigente", "sin notificar")
        factor = 1.0 if vigente else factor_temporal(estado["fecha"], hoy)
        items[categoria].append({"concepto": f"{operacion['codigo']} ({estado['estado']})", "peso": peso,
                                 "factor": factor, "valor": peso * factor, "fecha": estado["fecha"],
                                 "origen": operacion["id"]})

    categorias = []
    total = 0.0
    for codigo, (nombre, tope) in pesos.CATEGORIAS.items():
        bruto = sum(i["valor"] for i in items[codigo])
        valor = min(bruto, tope)
        total += valor
        categorias.append({"codigo": codigo, "nombre": nombre, "tope": tope, "bruto": bruto, "valor": valor,
                           "items": sorted(items[codigo], key=lambda i: -i["valor"])})
    total = math.floor(total * 10 + 0.5) / 10   # un decimal, como la maqueta
    franja = [nombre for desde, nombre in pesos.FRANJAS if total >= desde][-1]
    return {"total": total, "franja": franja, "categorias": categorias, "version_pesos": pesos.VERSION}


# ---------------------------------------------------------------- lectura de la base
def _filas(cur, sql: str, parametros: tuple) -> list[dict]:
    cur.execute(sql, parametros)
    columnas = [d[0] for d in cur.description]
    return [dict(zip(columnas, fila)) for fila in cur.fetchall()]


def perfil_de_persona(persona_id: int, hoy: date | None = None) -> dict:
    """Perfil de una persona con lo que hay hoy en la base. Se calcula en el momento: no se guarda."""
    hoy = hoy or date.today()
    conn = db.get_connection()
    try:
        with conn.cursor() as cur:
            denuncias = _filas(cur, """
                SELECT d.id, d.fecha_denuncia AS fecha, d.fecha_hechos, d.ampliacion_de,
                       COALESCE((SELECT array_agg(r.indicador) FROM reporte_indicadores r
                                 WHERE r.denuncia_id = d.id AND r.presente), '{}') AS indicadores
                FROM denuncias d
                WHERE EXISTS (SELECT 1 FROM participaciones p WHERE p.denuncia_id = d.id
                              AND p.persona_id = %s AND p.rol = 'denunciado')
                ORDER BY d.id""", (persona_id,))
            operaciones = _filas(cur, """
                SELECT id_operacion AS id, codigo, fecha_firma, fecha_notificacion, fecha_vencimiento,
                       prorroga_de, cancela_a
                FROM operaciones_sac WHERE persona_afectada_id = %s ORDER BY id_operacion""", (persona_id,))
    finally:
        conn.close()
    return calcular_perfil(denuncias, operaciones, hoy)


def main() -> None:
    argumentos = argparse.ArgumentParser(description="Muestra el perfil de riesgo de una persona.")
    argumentos.add_argument("dni")
    argumentos.add_argument("--hoy", type=date.fromisoformat, help="fecha de referencia AAAA-MM-DD")
    opciones = argumentos.parse_args()

    conn = db.get_connection()
    try:
        with conn.cursor() as cur:
            personas = _filas(cur, "SELECT id, apellido, nombre FROM personas WHERE dni = %s ORDER BY id",
                              (normalizar_documento(opciones.dni),))
    finally:
        conn.close()
    if not personas:
        print("No hay ninguna persona con ese DNI.")
        return
    for persona in personas:
        perfil = perfil_de_persona(persona["id"], opciones.hoy)
        print(f"{persona['apellido']}, {persona['nombre']}: {perfil['total']}  {perfil['franja']}")
        for categoria in perfil["categorias"]:
            print(f"  {categoria['nombre']:<26}{categoria['valor']:>6.1f} de {categoria['tope']}"
                  + (f"   (sumaba {categoria['bruto']:.1f}: se aplicó el tope)" if categoria["bruto"] > categoria["tope"] else ""))
            for item in categoria["items"]:
                print(f"      {item['concepto']:<46}{item['peso']:>3} x {item['factor']:<4}= {item['valor']:.1f}")
        print(f"  Pesos: {perfil['version_pesos']}")


if __name__ == "__main__":
    main()
