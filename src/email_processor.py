import email
import email.policy
import json
import logging
import re
from datetime import datetime
from pathlib import Path

from . import config
from .text_extractor import extract_text
from .orquestador import procesar_denuncia

logger = logging.getLogger(__name__)


def process_new_messages(client):
    uids = client.search("UNSEEN")
    if not uids:
        return
    logger.info("Encontrados %d mensaje(s) nuevo(s)", len(uids))
    response = client.fetch(uids, ["RFC822"])
    for uid, data in response.items():
        try:
            _process_one(uid, data[b"RFC822"])
        except Exception:
            logger.exception("Error procesando el mensaje uid=%s", uid)


def _process_one(uid, raw_bytes):
    msg = email.message_from_bytes(raw_bytes, policy=email.policy.default)

    sender = msg.get("From", "desconocido")
    subject = msg.get("Subject", "(sin asunto)")
    date = msg.get("Date", "")
    received_at = datetime.now()

    body_text = _extract_body(msg)
    case_dir = _case_dir(uid)
    saved_attachments = _save_attachments(case_dir, msg)
    if not saved_attachments:
        logger.warning("El mail uid=%s de %s no trae adjuntos .pdf ni .docx: no se procesa como denuncia", uid, sender)
        return

    extracted_texts = {}
    for attachment_path in saved_attachments:
        try:
            extracted_texts[attachment_path.name] = extract_text(attachment_path)
        except Exception:
            logger.exception("No se pudo extraer texto de %s", attachment_path)
            extracted_texts[attachment_path.name] = "(error al extraer texto)"

    case_dir.mkdir(parents=True, exist_ok=True)
    texto_completo = _save_plain_text_bundle(case_dir, subject, sender, date, body_text, extracted_texts)

    metadata = {
        "uid": uid,
        "from": sender,
        "subject": subject,
        "date": date,
        "received_at": received_at.isoformat(timespec="seconds"),
        "attachments": [str(p) for p in saved_attachments],
    }
    (case_dir / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("Procesado uid=%s de %s -> %s", uid, sender, case_dir)

    correo = {
        "remitente": sender,
        "asunto": subject,
        "cuerpo_mail": body_text,
        "fecha_recibido": received_at,
    }
    try:
        procesar_denuncia(texto_completo, correo, textos_adjuntos=list(extracted_texts.values()))
    except Exception:
        logger.exception("Error al procesar/guardar la denuncia en la base de datos, uid=%s", uid)


def _extract_body(msg) -> str:
    body_part = msg.get_body(preferencelist=("plain", "html"))
    if body_part is None:
        return ""
    content = body_part.get_content()
    if body_part.get_content_type() == "text/html":
        content = re.sub(r"<[^>]+>", " ", content)
        content = re.sub(r"\s+", " ", content).strip()
    return content


def _sanitize_filename(name: str) -> str:
    name = Path(name).name
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)


def _case_dir(uid) -> Path:
    return config.DATA_DIR / f"denuncia_{uid}"


def _save_attachments(case_dir: Path, msg) -> list[Path]:
    saved = []
    for part in msg.iter_attachments():
        filename = part.get_filename()
        if not filename:
            continue
        ext = Path(filename).suffix.lower()
        if ext not in config.ALLOWED_EXTENSIONS:
            continue
        case_dir.mkdir(parents=True, exist_ok=True)
        dest = case_dir / _sanitize_filename(filename)
        dest.write_bytes(part.get_content())
        saved.append(dest)
    return saved


def _save_plain_text_bundle(case_dir, subject, sender, date, body_text, extracted_texts) -> str:
    lines = [
        f"Asunto: {subject}",
        f"De: {sender}",
        f"Fecha: {date}",
        "",
        "--- Cuerpo del mail ---",
        body_text or "(vacio)",
    ]
    for filename, text in extracted_texts.items():
        lines.append("")
        lines.append(f"--- Adjunto: {filename} ---")
        lines.append(text or "(no se pudo extraer texto)")

    texto_completo = "\n".join(lines)
    out_path = case_dir / "texto_plano.txt"
    out_path.write_text(texto_completo, encoding="utf-8")
    return texto_completo
