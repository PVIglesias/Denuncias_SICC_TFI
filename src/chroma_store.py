import chromadb
from chromadb.utils import embedding_functions

from . import config

_CHROMA_DIR = str(config.BASE_DIR / "chroma_data")

_cliente = chromadb.PersistentClient(path=_CHROMA_DIR)
_funcion_embeddings = embedding_functions.DefaultEmbeddingFunction()


def guardar_fragmentos(denuncia_uid: str, fragmentos: list[dict]) -> None:
    """Convierte cada fragmento en un embedding y los guarda en una coleccion
    de Chroma propia de esta denuncia (para no mezclarla con las demas)."""
    if not fragmentos:
        return
    coleccion = _coleccion(denuncia_uid)
    ids = [f"fragmento_{f['bloque']}" for f in fragmentos]
    textos = [f["texto"] for f in fragmentos]
    metadatas = [{"pagina": f["pagina"] or 0, "bloque": f["bloque"]} for f in fragmentos]
    coleccion.add(ids=ids, documents=textos, metadatas=metadatas)


def buscar_fragmentos(denuncia_uid: str, consulta: str, k: int = 4) -> list[dict]:
    """Devuelve los k fragmentos mas parecidos a la consulta, dentro de la
    coleccion de UNA denuncia especifica, con su pagina, bloque y distancia."""
    coleccion = _coleccion(denuncia_uid)
    total = coleccion.count()
    if total == 0:
        return []
    resultado = coleccion.query(query_texts=[consulta], n_results=min(k, total))
    return [
        {
            "texto": texto,
            "pagina": metadata["pagina"] or None,
            "bloque": metadata["bloque"],
            "distancia": round(distancia, 4),
        }
        for texto, metadata, distancia in zip(
            resultado["documents"][0], resultado["metadatas"][0], resultado["distances"][0]
        )
    ]


def obtener_cliente():
    """El mismo cliente de Chroma, para que otros modulos usen la misma carpeta chroma_data/."""
    return _cliente


def obtener_funcion_embeddings():
    """La misma funcion de embeddings (all-MiniLM-L6-v2), para que todo se vectorice igual."""
    return _funcion_embeddings


def _coleccion(denuncia_uid: str):
    nombre = f"denuncia_{denuncia_uid}"
    return _cliente.get_or_create_collection(name=nombre, embedding_function=_funcion_embeddings)
