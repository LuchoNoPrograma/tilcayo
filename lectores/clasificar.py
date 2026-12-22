"""Qué documento es: ruta para /ocr/auto, categoría y nombre del documento, y aviso de ruta equivocada."""
import re

from catalogos.grados import NIVELES_POSGRADO, NIVELES_PREGRADO
from inferencia.mrz import leer_mrz
from inferencia.texto import normalizar
from lectores.constancia import EXPERIENCIA, IDIOMA
from lectores.titulo import MARCA_REVERSO, extraer_campos


# Encabezados que delatan un documento distinto al de la ruta usada.
# El reverso de la cédula de extranjero solo trae la resolución de DIGEMIG y el tipo de permanencia.
MARCA_CARNET = re.compile(r"CEDULA DE IDENTIDAD|SEGIP|SERVICIO GENERAL DE IDENTIFICACION|DIGEMIG|TIPO DE PERMANENCIA")
# Encabezado propio del carnet: «CÉDULA DE IDENTIDAD» como renglón solo, no citada en un formulario o un título
# («Tipo de Identificación: Cédula de Identidad 4200914»).
ENCABEZADO_CARNET = re.compile(r"(?m)^CEDULA DE (?:IDENTIDAD|EXTRANJERO)(?: DE EXTRANJERO)?$|"
                               r"SERVICIO GENERAL DE IDENTIFICACION|\bSEGIP\b|\bDIGEMIG\b")
MARCA_NACIMIENTO = re.compile(r"CERTIFICADO DE NACIMIENTO|SERECI")




def clasificar_titulo(campos, texto=""):
    """(categoria, documento): ('pregrado', 'DIPLOMA ACADEMICO'), ('posgrado', 'DIPLOMA ACADEMICO · MAESTRIA')..."""
    nivel, tipo = campos.get("nivel") or "", campos.get("tipo") or ""
    if tipo in (IDIOMA, EXPERIENCIA):
        return ("idioma" if tipo == IDIOMA else "experiencia"), tipo
    if nivel in NIVELES_POSGRADO:
        categoria = "posgrado"
    elif nivel in NIVELES_PREGRADO or tipo in ("TITULO EN PROVISION NACIONAL", "CERTIFICADO DE EGRESO"):
        categoria = "pregrado"
    elif nivel.startswith("BACHILLER") or "BACHILLER" in tipo:
        categoria = "bachillerato"
    elif tipo == "CERTIFICADO":
        categoria = "curso"
    else:
        return "otros", "REVERSO DE TITULO" if MARCA_REVERSO.search(normalizar(texto)) else ""
    if categoria == "posgrado" and tipo and tipo != nivel:
        return categoria, "%s · %s" % (tipo, nivel)
    return categoria, tipo or nivel


def aviso_ruta(respuesta, esperada):
    """Advierte si el documento parece de otra categoría que la ruta usada (p. ej. un carnet en /ocr/titulo)."""
    t = normalizar(respuesta.get("texto") or "")
    # Un título puede citar la cédula del titulado: en /ocr/titulo solo cuenta si no se reconoció el título.
    libre = esperada != "titulo" or respuesta.get("categoria") == "otros"
    parece = None
    if esperada != "identidad" and libre and MARCA_CARNET.search(t):
        parece = ("una cédula de identidad", "carnet")
    elif esperada != "nacimiento" and libre and MARCA_NACIMIENTO.search(t):
        parece = ("un certificado de nacimiento", "certificado-nacimiento")
    elif esperada != "titulo" and clasificar_titulo(extraer_campos(respuesta.get("texto") or ""))[0] in ("pregrado", "posgrado"):
        parece = ("un título o diploma", "titulo")
    if parece:
        respuesta["advertencias"].append("Parece %s: use la ruta /ocr/%s." % parece)


def documento_administrativo(texto):
    """Identifica formularios por sus encabezados y rótulos característicos."""
    t = " ".join(normalizar(texto).split())
    encabezado = t[:500]
    if re.search(r"\b(?:HOJA DE VIDA|CURRICULUM VITAE|FICHA (?:DE|DEL) DOCENTE)\b", encabezado):
        return "HOJA DE VIDA"
    if "BENEFICIARIO" in encabezado and re.search(
        r"\b(?:SIGEP|REGISTRO DE BENEFICIARIOS?|SISTEMA DE GESTION PUBLICA)\b", t
    ):
        return "REGISTRO DE BENEFICIARIO"
    if re.search(
        r"\b(?:REGISTRO UNICO DE CONTRIBUYENTES|NUMERO DE IDENTIFICACION TRIBUTARIA|"
        r"CERTIFICADO DE INSCRIPCION)\b", encabezado
    ) and re.search(r"\b(?:NIT|IMPUESTOS NACIONALES|CONTRIBUYENTES)\b", t):
        return "REGISTRO TRIBUTARIO"
    return ""


def detectar(texto):
    """Ruta según el texto: nacimiento por su encabezado, carnet por su encabezado o MRZ, título si se
    reconoce grado o tipo; lo demás va al lector de títulos y queda como 'otros'."""
    if documento_administrativo(texto):
        return "administrativo"
    t = normalizar(texto)
    if MARCA_NACIMIENTO.search(t):
        return "certificado-nacimiento"
    # El carnet va antes que los títulos: su profesión ('LICENCIADA EN ENFERMERIA') parece un grado.
    lectura = leer_mrz(texto)
    if ENCABEZADO_CARNET.search(t) or (lectura and lectura.get("lineas")):
        return "carnet"
    if clasificar_titulo(extraer_campos(texto))[0] != "otros":
        return "titulo"
    return "titulo"
