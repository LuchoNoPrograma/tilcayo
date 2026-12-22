"""Lectura del cuerpo de un DOCX y de sus tablas en orden de documento."""
import re
from io import BytesIO
from itertools import chain
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MAX_XML = 20 * 1024 * 1024


def leer_docx(datos):
    try:
        with ZipFile(BytesIO(datos)) as archivo:
            cuerpo = archivo.getinfo("word/document.xml")
            encabezados = [parte for parte in archivo.infolist()
                           if re.fullmatch(r"word/header[0-9]+\.xml", parte.filename)]
            partes = [*encabezados, cuerpo]
            if sum(parte.file_size for parte in partes) > MAX_XML:
                raise ValueError("El contenido del documento Word supera el límite de lectura")
            documentos = [ET.fromstring(archivo.read(parte)) for parte in partes]
    except (BadZipFile, KeyError, ET.ParseError, RuntimeError):
        raise ValueError("Documento DOCX ilegible") from None

    lineas = []
    for parrafo in chain.from_iterable(doc.iter(W + "p") for doc in documentos):
        fragmentos = []
        for nodo in parrafo.iter():
            if nodo.tag == W + "t":
                fragmentos.append(nodo.text or "")
            elif nodo.tag in (W + "br", W + "cr"):
                fragmentos.append("\n")
            elif nodo.tag == W + "tab":
                fragmentos.append("\t")
        linea = "".join(fragmentos).strip()
        if linea:
            lineas.append(linea)
    return "\n".join(lineas)
