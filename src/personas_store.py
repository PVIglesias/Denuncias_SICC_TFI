"""RAG #2: busca entre TODAS las personas guardadas a cuáles se parece una nueva.

Cada persona se guarda en Chroma como una "ficha" (texto corto con apellido, nombre, documento y
domicilio). Chroma solo PROPONE candidatos; los datos para comparar se leen siempre de PostgreSQL y
decide matching.decidir() (reglas en código). Los candidatos se juntan de dos maneras:
  1. Coincidencia EXACTA de documento (o de una variante), directo en PostgreSQL: no depende de los
     embeddings, que son flojos con números y nombres propios.
  2. Retriever de LangChain (similitud por significado): trae los k más cercanos, así aparecen quienes
     tienen el documento mal escrito o el nombre distinto.
"""
import logging

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from . import chroma_store, db
from .matching import decidir, normalizar_documento

logger = logging.getLogger(__name__)

NOMBRE_COLECCION = "personas"
_K_CANDIDATOS = 4


class _EmbeddingsLocales(Embeddings):
    """Adaptador: le presta a LangChain la misma función de embeddings que ya usamos en Chroma."""

    def embed_documents(self, textos: list[str]) -> list[list[float]]:
        return [[float(x) for x in vector] for vector in chroma_store.obtener_funcion_embeddings()(textos)]

    def embed_query(self, texto: str) -> list[float]:
        return self.embed_documents([texto])[0]


def _vectorstore(coleccion: str | None = None) -> Chroma:
    return Chroma(
        client=chroma_store.obtener_cliente(),
        collection_name=coleccion or NOMBRE_COLECCION,
        embedding_function=_EmbeddingsLocales(),
    )


def obtener_retriever(k: int = _K_CANDIDATOS, coleccion: str | None = None):
    """Retriever de LangChain sobre las fichas de personas."""
    return _vectorstore(coleccion).as_retriever(search_kwargs={"k": k})


def ficha_a_texto(ficha: dict) -> str:
    """El texto que se vectoriza. Se escribe el documento solo con números."""
    partes = [
        f"{ficha.get('apellido') or ''} {ficha.get('nombre') or ''}".strip(),
        f"documento {normalizar_documento(ficha.get('documento')) or ''}".strip(),
        f"domicilio {ficha.get('domicilio') or ''}".strip(),
    ]
    return ". ".join(p for p in partes if p not in ("documento", "domicilio", ""))


def indexar_persona(persona_id: int, ficha: dict, coleccion: str | None = None) -> None:
    """Guarda (o actualiza) la ficha de una persona en Chroma."""
    # Chroma no admite None en la metadata: se guarda texto vacío.
    metadata = {
        "persona_id": persona_id,
        "documento": ficha.get("documento") or "",
        "documento_norm": normalizar_documento(ficha.get("documento")) or "",
        "apellido": ficha.get("apellido") or "",
        "nombre": ficha.get("nombre") or "",
        "domicilio": ficha.get("domicilio") or "",
    }
    documento = Document(page_content=ficha_a_texto(ficha), metadata=metadata)
    _vectorstore(coleccion).add_documents([documento], ids=[f"persona_{persona_id}"])


def _a_ficha(metadata: dict) -> dict:
    return {
        "id": metadata["persona_id"],
        "documento": metadata.get("documento") or None,
        "apellido": metadata.get("apellido") or None,
        "nombre": metadata.get("nombre") or None,
        "domicilio": metadata.get("domicilio") or None,
    }


def buscar_candidatos(ficha: dict, k: int = _K_CANDIDATOS, coleccion: str | None = None) -> list[dict]:
    """Devuelve, según Chroma, las fichas que podrían ser la misma persona (cada una con su "id")."""
    vectorstore = _vectorstore(coleccion)
    candidatos: dict[int, dict] = {}

    documento = normalizar_documento(ficha.get("documento"))
    if documento:
        for metadata in vectorstore.get(where={"documento_norm": documento})["metadatas"]:
            candidatos[metadata["persona_id"]] = _a_ficha(metadata)

    texto = ficha_a_texto(ficha)
    if texto:
        for doc in vectorstore.as_retriever(search_kwargs={"k": k}).invoke(texto):
            candidatos.setdefault(doc.metadata["persona_id"], _a_ficha(doc.metadata))

    return list(candidatos.values())


def _leer_personas(condicion: str, parametros: tuple) -> list[dict]:
    conn = db.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, apellido, nombre, dni, dni_variantes, domicilio FROM personas "
                f"WHERE {condicion} ORDER BY id",
                parametros,
            )
            return [
                {"id": id_, "apellido": apellido, "nombre": nombre, "documento": dni,
                 "dni_variantes": variantes or [], "domicilio": domicilio}
                for id_, apellido, nombre, dni, variantes, domicilio in cur.fetchall()
            ]
    finally:
        conn.close()


def evaluar_persona(ficha: dict) -> dict:
    """Decide qué hacer con una persona de una denuncia nueva: unir, dejar como posibles o crear nueva.
    Devuelve lo mismo que matching.decidir().

    Si Chroma falla, se avisa y se sigue solo con las coincidencias exactas de documento
    (la denuncia nunca se pierde)."""
    ids: set[int] = set()

    documento = normalizar_documento(ficha.get("documento"))
    if documento:
        ids.update(p["id"] for p in _leer_personas("dni = %s OR %s = ANY(dni_variantes)", (documento, documento)))

    try:
        ids.update(c["id"] for c in buscar_candidatos(ficha))
    except Exception:
        logger.exception("No se pudo consultar Chroma; se sigue solo con coincidencias exactas de documento")

    # Se leen de la base: así están los datos actuales y se ignora cualquier ficha vieja de Chroma.
    candidatos = _leer_personas("id = ANY(%s)", (list(ids),)) if ids else []
    return decidir(ficha, candidatos)


def reindexar_desde_base(coleccion: str | None = None) -> int:
    """Vuelve a cargar en Chroma todas las personas de PostgreSQL."""
    personas = _leer_personas("TRUE", ())
    for persona in personas:
        indexar_persona(persona["id"], persona, coleccion)
    return len(personas)


if __name__ == "__main__":
    print(f"Personas indexadas en Chroma: {reindexar_desde_base()}")
