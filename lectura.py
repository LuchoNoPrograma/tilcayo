"""Lectura de un archivo con el OCR: imagen, PDF o DOCX.

El OCR corre en un pool de procesos (`iniciar_pool`). PDFium no admite llamadas desde varios hilos: abrir el
PDF y leer su texto embebido va de a uno (es rápido); el render y el OCR de cada página corren en el pool.
"""
import multiprocessing
import os
import threading
from concurrent.futures import ProcessPoolExecutor

import motor
from lectores.word import leer_docx


PROCESOS = int(os.environ.get("TILCAYO_PROCESOS", "2"))
TIEMPO_LIMITE = float(os.environ.get("TILCAYO_TIEMPO_LIMITE", "60"))
MAX_PAGINAS = int(os.environ.get("TILCAYO_MAX_PAGINAS", "30"))  # un CV escaneado con todos sus títulos pasa las 12


# Cascada: primero una lectura rápida; la completa (bloques ampliados + relectura por renglón) solo si faltan campos.
CASCADA = os.environ.get("TILCAYO_CASCADA", "0") == "1"
TEXTO_PDF_MINIMO = 200  # caracteres: con menos, la página se trata como escaneada
POOL = None


# PDFium no admite llamadas desde varios hilos: abrir el PDF y leer su texto embebido va de a uno
# (es rápido). El render y el OCR de cada página corren en los procesos del pool.
CANDADO_PDF = threading.Lock()


def _con_pares(resultado, con_pares):
    if con_pares and resultado.get("pares"):
        return "\n".join(resultado["pares"]) + "\n\n" + resultado["texto"]
    return resultado["texto"]


# /ocr/auto lee el documento una vez y el lector del tipo detectado reutiliza esa lectura (mismo hilo).
REUSO = threading.local()


def leer_crudo(datos, modo):
    """([(resultado del OCR o None, texto embebido)], páginas del PDF o None si es imagen)."""
    previa = getattr(REUSO, "lectura", None)
    if previa and previa[0] is datos and previa[1] == modo:
        return previa[2]
    if datos.startswith(b"PK\x03\x04"):
        return [(None, leer_docx(datos))], None
    if datos[:5] != b"%PDF-":
        resultado = POOL.submit(motor.procesar, ("imagen", datos, None, modo)).result(timeout=TIEMPO_LIMITE)
        return [(resultado, "")], None
    import pypdfium2 as pdfium
    with CANDADO_PDF:
        documento = pdfium.PdfDocument(datos)
        try:
            paginas = len(documento)
            embebidos = []
            for i in range(min(paginas, MAX_PAGINAS)):
                pagina = documento[i]
                embebidos.append(pagina.get_textpage().get_text_range())
        finally:
            documento.close()
    trabajos = {i: POOL.submit(motor.procesar, ("pdf", datos, i, modo))
                for i, texto in enumerate(embebidos) if sum(c.isalnum() for c in texto) < TEXTO_PDF_MINIMO}
    return [(trabajos[i].result(timeout=TIEMPO_LIMITE) if i in trabajos else None, embebido)
            for i, embebido in enumerate(embebidos)], paginas


def leer_texto(datos, con_pares=False, modo="completo"):
    """(texto, detalle). Imagen: un trabajo. PDF: texto embebido si lo hay; si no, una página por proceso.

    con_pares antepone las líneas 'ROTULO: valor' que arma el motor (útiles en carnets).
    """
    leidas, paginas = leer_crudo(datos, modo)
    if paginas is None:
        resultado, embebido = leidas[0]
        if resultado is None:
            return embebido, {"paginas": [{"texto_embebido": True}]}
        return _con_pares(resultado, con_pares), {"paginas": [resultado]}
    textos, detalle = [], []
    for resultado, embebido in leidas:
        ocr = _con_pares(resultado, con_pares) if resultado else ""
        if resultado and sum(c.isalnum() for c in resultado["texto"]) >= max(1, sum(c.isalnum() for c in embebido)):
            textos.append(ocr)
            detalle.append(resultado)
        else:
            textos.append(embebido)
            detalle.append({"texto_embebido": True} if embebido.strip() else resultado or {})
    return "\n\n".join(textos), {"paginas": detalle, "paginas_pdf": paginas, "textos": textos}


def mime(datos):
    if datos[:5] == b"%PDF-":
        return "application/pdf"
    if datos[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def iniciar_pool():
    """Crea el pool y devuelve lo que informó cada proceso sobre el rendimiento en Windows ('' en Linux)."""
    global POOL
    # spawn: igual en Windows y Linux; cada proceso carga su motor una vez.
    POOL = ProcessPoolExecutor(max_workers=PROCESOS, mp_context=multiprocessing.get_context("spawn"), initializer=motor.iniciar)
    # Calentar: que todos los procesos tengan el motor cargado antes de la primera petición real.
    return list(POOL.map(motor.calentar, range(PROCESOS)))
