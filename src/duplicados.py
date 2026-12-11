"""Control de denuncias repetidas. Sin IA: se decide ANTES de gastar consultas a Gemini.

  - Duplicado:  el mismo texto ya está registrado. No se guarda de nuevo, pero queda en "descartes".
  - Paralelo:   el mismo texto pero con otro número de expediente. No se guarda de nuevo: se
                relacionan los dos expedientes.
  - Ampliación: mismo expediente con OTRO texto. No es un repetido: se guarda y se enlaza con la
                original (esto lo hace guardar_denuncia).

La "huella" es un resumen (SHA-256) del texto de los adjuntos ya normalizado. No incluye el asunto
ni el cuerpo del mail: el mismo archivo reenviado con otro asunto sigue siendo la misma denuncia.
"""
import hashlib
import logging
import re
import unicodedata

from . import db
from .relaciones import relacionar

logger = logging.getLogger(__name__)

# Con menos texto que esto no se compara: no alcanza para asegurar que dos denuncias son la misma.
_MINIMO_CARACTERES = 300
# Mensajes que deja text_extractor cuando no pudo leer algo. Dos archivos distintos que fallaron
# tendrían el mismo "texto": compararlos haría descartar una denuncia que nunca se leyó.
_SENALES_DE_FALLA = (
    "(PDF sin texto extraible", "(No se pudo convertir", "(OCR no logro", "(Error de OCR",
    "(error al extraer texto)",
)


def calcular_huella(textos: list[str]) -> str | None:
    """Huella del texto de los adjuntos, o None si no se puede comparar con seguridad."""
    if any(senal in texto for texto in textos for senal in _SENALES_DE_FALLA):
        return None
    normalizados = []
    for texto in textos:
        texto = re.sub(r"(?m)^--- Página \d+ ---$", " ", texto)
        texto = re.sub(r"(?im)^\s*EXPEDIENTE SAC:.*$", " ", texto)   # permite detectar el caso "paralelo"
        texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
        normalizados.append(" ".join(texto.split()))
    unido = "\n".join(sorted(n for n in normalizados if n))
    if len(unido) < _MINIMO_CARACTERES:
        return None
    return hashlib.sha256(unido.encode()).hexdigest()


def registrar_descarte(cur, tipo: str, referencia: str | None, motivo: str, denuncia_id: int | None = None,
                       correo: dict | None = None, texto: str | None = None) -> None:
    """Deja constancia de un ingreso que no se registró de nuevo (nada se pierde en silencio)."""
    correo = correo or {}
    cur.execute(
        """INSERT INTO descartes
           (tipo, referencia, motivo, denuncia_original_id, correo_remitente, correo_asunto, correo_fecha, texto)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
        (tipo, referencia, motivo, denuncia_id, correo.get("remitente"), correo.get("asunto"),
         correo.get("fecha_recibido"), texto),
    )


def descartar_si_repetida(huella: str | None, expediente: str | None, correo: dict, texto: str) -> bool:
    """Si la denuncia ya está registrada, la anota en "descartes" (y relaciona expedientes si cambió
    el número) y devuelve True. Si es nueva, devuelve False y no escribe nada."""
    if huella is None:
        return False
    conn = db.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, expediente_sac FROM denuncias WHERE huella = %s ORDER BY id LIMIT 1", (huella,))
            original = cur.fetchone()
            if original is None:
                return False
            original_id, expediente_original = original
            if expediente and expediente_original and expediente != expediente_original:
                relacionar(cur, expediente_original, expediente, "texto idéntico")
                motivo = (f"Mismo texto que la denuncia {original_id} pero con el expediente {expediente}: "
                          f"se relacionó con el {expediente_original}.")
            else:
                motivo = f"Duplicado: mismo texto que la denuncia {original_id}."
            registrar_descarte(cur, "denuncia", expediente, motivo, original_id, correo, texto)
        conn.commit()
    finally:
        conn.close()
    logger.warning("Denuncia no registrada de nuevo. %s", motivo)
    return True
