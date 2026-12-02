"""OCR skanow PDF: Mistral OCR (gdy jest klucz) albo lokalny tesseract + poppler."""
import base64
import os
import re
import shutil
import subprocess
import tempfile

from . import config, http


def mistral_available() -> bool:
    return bool(os.environ.get("MISTRAL_API_KEY", "").strip())


def _engine_order() -> list:
    """OCR_PROVIDER: mistral (domyślnie, gdy jest klucz) | tesseract | none."""
    forced = os.environ.get("OCR_PROVIDER", "").strip().lower()
    if forced == "none":
        return []
    if forced == "tesseract":
        return ["tesseract"]
    return ["mistral", "tesseract"] if mistral_available() else ["tesseract"]


def _ocr_mistral(pdf_url: str) -> str:
    import requests

    payload = http.get_bytes(pdf_url)
    data_uri = "data:application/pdf;base64," + base64.b64encode(payload).decode("ascii")
    response = requests.post(
        config.MISTRAL_API_BASE + "/ocr",
        headers={"Authorization": "Bearer " + os.environ["MISTRAL_API_KEY"]},
        json={
            "model": config.OCR_MODEL,
            "document": {"type": "document_url", "document_url": data_uri},
        },
        timeout=300,
    )
    if response.status_code != 200:
        raise RuntimeError("Mistral OCR HTTP %d: %s" % (response.status_code, response.text[:200]))
    pages = response.json().get("pages", [])
    return "\n\n".join(page.get("markdown", "") for page in pages).strip()


def _ocr_tesseract(pdf_url: str) -> str:
    if shutil.which("tesseract") is None or shutil.which("pdftoppm") is None:
        raise RuntimeError("Brak tesseract/pdftoppm w systemie; nie mozna przetworzyc skanu")
    payload = http.get_bytes(pdf_url)
    texts = []
    with tempfile.TemporaryDirectory() as tmp:
        pdf_path = os.path.join(tmp, "scan.pdf")
        with open(pdf_path, "wb") as handle:
            handle.write(payload)
        subprocess.run(["pdftoppm", "-r", "250", "-png", pdf_path, os.path.join(tmp, "strona")],
                       check=True)
        for name in sorted(os.listdir(tmp)):
            if not (name.startswith("strona") and name.endswith(".png")):
                continue
            result = subprocess.run(
                ["tesseract", os.path.join(tmp, name), "stdout", "-l", "pol"],
                capture_output=True, text=True, check=True,
            )
            texts.append(result.stdout)
    return "\n\n".join(texts).strip()


def ocr_quality(text: str) -> float:
    """Prosty wskaznik jakosci OCR: odsetek slow zlozonych z liter."""
    if not text:
        return 0.0
    words = re.findall(r"\S+", text)
    if not words:
        return 0.0
    good = 0
    for word in words:
        stripped = re.sub(r"[^\w]", "", word, flags=re.UNICODE)
        if len(stripped) >= 2 and sum(ch.isalpha() for ch in stripped) / len(stripped) >= 0.6:
            good += 1
    return round(good / len(words), 2)


def ocr_pdf(pdf_url: str) -> tuple:
    """Zwraca (tekst, silnik, jakosc). Najpierw Mistral, przy braku/awarii tesseract."""
    order = _engine_order()
    if not order:
        return None, None, None
    if order[0] == "mistral":
        try:
            text = _ocr_mistral(pdf_url)
            if text:
                return text, "mistral-ocr", ocr_quality(text)
        except Exception as error:  # noqa: BLE001 - stiff fallback na tesseract
            print("  ! Mistral OCR nie powiodl sie (%s); probuje tesseract" % error)
    text = _ocr_tesseract(pdf_url)
    return text, "tesseract", ocr_quality(text)


def text_from_docx(docx_url: str) -> tuple:
    """Tekst z wersji tekstowej .docx (bez OCR i bez kosztów): (tekst, "docx", jakość)."""
    import html
    import io
    import zipfile

    payload = http.get_bytes(docx_url)
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        xml = archive.read("word/document.xml").decode("utf-8", errors="replace")
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab/>", "\t", xml)
    xml = re.sub(r"<w:br[^>]*/>", "\n", xml)
    text = html.unescape(re.sub(r"<[^>]+>", "", xml))
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text, "docx", ocr_quality(text)


def document_text(pdf_url: str, docx_url: str = None) -> tuple:
    """Najpierw darmowa wersja tekstowa .docx, potem OCR PDF-u."""
    if docx_url:
        try:
            text, engine, quality = text_from_docx(docx_url)
            if text and len(text) >= 200:
                return text, engine, quality
        except Exception as error:  # noqa: BLE001 - uszkodzony docx -> OCR
            print("  ! docx %s: %s" % (docx_url[-60:], str(error)[:120]))
    return ocr_pdf(pdf_url)
