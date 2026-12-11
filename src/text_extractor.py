from pathlib import Path

import pdfplumber
from docx import Document

from . import config

_tesseract_configured = False


def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".docx":
        return _extract_docx(path)
    if ext == ".pdf":
        return _extract_pdf(path)
    raise ValueError(f"Extension no soportada: {ext}")


def _extract_docx(path: Path) -> str:
    doc = Document(str(path))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                if cell.text.strip():
                    parts.append(cell.text.strip())
    return "\n".join(parts)


def _extract_pdf(path: Path) -> str:
    parts = []
    with pdfplumber.open(str(path)) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            page_text = page.extract_text()
            if page_text:
                parts.append(f"--- Página {i} ---\n{page_text}")
    text = "\n\n".join(parts).strip()

    if text:
        return text

    # El PDF no tenia texto seleccionable (caso tipico: denuncia escaneada) -> se intenta con OCR
    return _extract_pdf_con_ocr(path)


def _configure_tesseract(pytesseract):
    global _tesseract_configured
    if _tesseract_configured:
        return
    if config.TESSERACT_CMD:
        pytesseract.pytesseract.tesseract_cmd = config.TESSERACT_CMD
    _tesseract_configured = True


def _extract_pdf_con_ocr(path: Path) -> str:
    try:
        import pytesseract
        from pdf2image import convert_from_path
    except ImportError:
        return "(PDF sin texto extraible: parece escaneado y faltan las librerias de OCR)"

    _configure_tesseract(pytesseract)

    convert_kwargs = {"poppler_path": config.POPPLER_PATH} if config.POPPLER_PATH else {}

    try:
        paginas = convert_from_path(str(path), **convert_kwargs)
    except Exception as exc:
        return f"(No se pudo convertir el PDF a imagen para hacer OCR: {exc})"

    textos = []
    for i, pagina in enumerate(paginas, start=1):
        try:
            texto_pagina = pytesseract.image_to_string(pagina, lang=config.OCR_LANG).strip()
        except Exception as exc:
            texto_pagina = f"(Error de OCR en esta pagina: {exc})"
        if texto_pagina:
            textos.append(f"--- Página {i} ---\n{texto_pagina}")

    resultado = "\n\n".join(textos)
    return resultado or "(OCR no logro extraer texto de este PDF escaneado)"
#RAG #1 → fragmenta UNA denuncia (por página) para extraer sus datos
#RAG #2 → busca ENTRE TODAS las denuncias anteriores, para el matching de denunciados