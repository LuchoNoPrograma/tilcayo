"""Campos de un título o diploma boliviano a partir del texto del OCR.

Todo es heurístico: devuelve lo que encuentra y deja vacío lo que no; una persona revisa antes de guardar.

Formatos de referencia con los que se ajustó:
  - UAP Diploma Académico: 'Serie "E" 00738', sin rótulo "Diploma Académico".
  - UAP Título en Provisión Nacional: 'Serie"B" 000716', firma "MSc. ..." en mayúsculas/minúsculas.
  - UAP Diplomado: "Certifica que: NOMBRE", fecha en palabras, 'SERIE D: 075-487-03'.
  - UMSA Diploma / Provisión Nacional (fotocopias legalizadas): grado y carrera a mano
    (el OCR no los lee), sello "Perteneciente a: APELLIDOS NOMBRES" y fecha de la
    legalización ("La Paz, 11 de Marzo de 2022") que NO es la de emisión.
  - USFX Diploma / Provisión Nacional (legalizados): nombre en letra decorativa (el OCR lo
    deforma; abajo se repite limpio), fecha en palabras ("a los cinco días del mes de abril
    de dos mil trece"), "registrado ... en fecha 16 de abril de 2013" en la legalización y
    número de legalización ("NO 006958") que NO es el del título.
"""
import re

from catalogos.grados import GRADOS, TIPOS_DOCUMENTO
from catalogos.lugares import CIUDADES_RE
from inferencia import Inferencia, valor
from inferencia.difuso import distancia, palabras_parecidas
from inferencia.fechas import extraer_fecha
from inferencia.instituciones import departamento_de_universidad, extraer_centro
from inferencia.lugares import departamento_en_texto
from inferencia.personas import campos_nombre
from inferencia.texto import normalizar
from lectores.constancia import EXPERIENCIA, campos_constancia
from lectores.curso import campos_curso, es_curso, sin_periodo

# Reverso de un título: asiento en libros ('Registrado Fs. No.', 'Se tomó razón a fojas').
MARCA_REVERSO = re.compile(r"\bFOJAS\b|\bFS\.?\s*N|TOMO RAZON|\bREGISTRAD[OA]\s+EN\b|\bDEL\s+LIBRO\b")


# Frases tras las que viene el nombre del título en la línea siguiente ("otorga el
# presente Título de:\nAdministrador Financiero")
PRE_TITULO_RE = re.compile(
    r"(?:PRESENTE\s+TITULO|DIPLOMA\s+ACADEMICO|GRADO\s+ACADEMICO|EL\s+GRADO|TITULO\s+PROFESIONAL)"
    r"\s+DE\s*:?\s*\n([^\n]{5,80})")


# A partir de estas marcas empieza la legalización de la fotocopia (sello de archivo,
# certificación del Secretario General): sus fechas, números y firmas no son del título.
MARCAS_LEGALIZACION = ["FOTOCOPIA", "FOTOSTATICA", "ARCHIVO CENTRAL", "REVISADO POR", "LEGALIZ",
                       "PERTENECIENTE A"]


# Frases que suelen preceder al nombre del titulado
PRE_NOMBRE_RE = re.compile(
    r"(?:A\s+FAVOR\s+DE|A\s+NOMBRE\s+DE|CONFIERE\s+A|OTORGA\s+A|CONCEDE\s+A|EXPIDE\s+A|"
    r"CERT[A-Z]{0,4}CAN?\s+QUE|VIEREN\s+QUE|\b(?:PARTICIPANTE|ESTUDIANTE|BENEFICIARI[OA])\s*[:\n]|"
    r"\bDON\b|\bDONA\b|\bSR\.?A?\b|\bSENOR(?:A|ITA)?\b|POR\s+CUANTO\s*[:,]?|\bA\s*:)\s*:?\s*",
)
PALABRAS_NO_NOMBRE = {
    "UNIVERSIDAD", "TITULO", "DIPLOMA", "ACADEMICO", "PROVISION", "NACIONAL", "REPUBLICA",
    "BOLIVIA", "ESTADO", "PLURINACIONAL", "MINISTERIO", "EDUCACION", "FACULTAD", "CARRERA",
    "RECTOR", "RECTORA", "SECRETARIO", "SECRETARIA", "GENERAL", "LICENCIADO", "LICENCIADA",
    "INGENIERO", "INGENIERA", "POR", "CUANTO", "HABIENDO", "CONFIERE", "OTORGA", "SERIE",
    "FIRMA", "SELLO", "PRESENTE", "CEDULA", "IDENTIDAD", "EN", "AMAZONICA", "PANDO",
    "TECNICO", "SUPERIOR", "NACIONALIDAD", "NACIDO", "NACIDA", "JEFE", "DIVISION", "DOCUMENTOS",
    "ARCHIVO", "CERTIFICA", "REVISADO", "ENCARGADO", "UNIDAD", "RECURSOS", "HUMANOS", "SALUD",
    "DEPORTES", "TITULOS", "PROFESIONAL", "REGISTRO", "LIBRO", "RESOLUCION", "GRADO", "OFICINA",
    "VICERRECTOR", "DECANO", "TRAMITE", "COSTO", "REGISTRADO", "NATURAL", "DIPLOMADO",
    # fórmulas de UMSS, UTB y UPEA que el OCR deja en líneas sueltas
    "SENORITA", "SENORA", "SENOR", "LEY", "SENALA", "POSGRADO", "DIRECCION", "VICERRECTORADO", "VERSION",
    # fórmulas y emisores de diplomados y certificados de colegios profesionales
    "HA", "CUMPLIDO", "SATISFACTORIAMENTE", "HABER", "APROBADO", "COLEGIO", "CERTIFICADO", "ESPECIALIDAD",
    "MAGISTER", "ENFERMERAS", "TRABAJADORES", "VALOR", "ESCALAFONARIO", "STRIA", "ASUNTOS", "CONFEDERACION",
    "FUNDACION", "SINDICATO", "INSTITUTO", "COMISION", "PROFESIONALES", "CODIGO", "VERIFICACION",
    "PRESIDENTE", "PRESIDENTA", "DIRECTOR", "DIRECTORA", "EJECUTIVA", "EJECUTIVO", "FUNDADOR",
    "ESTADOS", "UNIDOS", "MEXICANOS", "REPUBLICA",
    # palabras de enlace: no van en un nombre propio («LOS» y «LAS» sí: DE LOS SANTOS)
    "CUANDO", "QUE", "PARA", "CON", "SUS", "UNA", "UNO", "SE", "SU", "TIENEN", "TIENE", "SON", "COMO", "PORQUE",
    "MAS", "MUY", "SIN", "SOBRE", "ENTRE", "HASTA", "TODOS", "TODAS", "ESTE", "ESTA", "SER", "HAN",
    # encabezados de formularios y certificados que no son títulos (declaraciones, croquis, Gestora, libreta)
    "DATOS", "PERSONALES", "APELLIDO", "APELLIDOS", "PATERNO", "MATERNO", "NOMBRES", "FORMULARIO", "DECLARACION",
    "JURADA", "CROQUIS", "DOMICILIO", "RESPONSABLE", "CERTIFICACIONES", "PUBLICA", "SEGURIDAD", "RECLUTAMIENTO",
    "ELECTRONICO", "INCOMPATIBILIDAD", "PERCEPCION", "DEUDAS", "SOLICITUD", "INCORPORACION", "BANCO",
    "FECHA", "PRESENTACION", "PUESTO", "TRABAJO", "CARGO", "DONDE", "TRABAJA", "TIPO", "REMUNERACION", "NUMERO",
    "TELEFONO", "CELULAR", "CENTRO", "INSTRUCCION",
    "HORAS", "RELOJ", "DURACION", "ESTUDIOS", "UNIVERSITARIOS", "CAPACITACION", "SEMINARIO",
    "CURSO", "TALLER", "PARTICIPACION", "ORGANIZACION", "IBEROAMERICANOS", "AMERICANOS",
    "LEARNING", "PRESIDENCIA", "ESTRATEGIA", "HERRAMIENTAS", "APRENDIZAJE", "COLABORACION",
}


# Abreviaturas de grado que preceden a las firmas (MSc. Franz ..., Lic. ...): no son el titulado
TRATAMIENTOS = {"MSC", "MSE", "MGR", "MG", "LIC", "ING", "DR", "DRA", "PHD", "ABOG", "ARQ", "PROF"}


def separar_legalizacion(t):
    """(cuerpo del título, texto de la legalización de la fotocopia)."""
    posiciones = [t.find(m) for m in MARCAS_LEGALIZACION if t.find(m) >= 0]
    # El reverso de un diploma UAP trae el asiento en libros, no su expedición.
    # Acotar a esta fórmula evita cortar menciones genéricas de 'registrado'.
    asiento = re.search(r"\bREGISTRAD[OA]\s+EN\s+(?:FOJAS|FOLIOS)\b", t)
    if asiento:
        posiciones.append(asiento.start())
    if not posiciones:
        return t, ""
    corte = t.rfind("\n", 0, min(posiciones)) + 1
    return t[:corte], t[corte:]


def _limpiar_frase(s):
    s = re.sub(r"\bEN\s*:\s*", "EN ", s, count=1)
    s = re.split(r"\s{2,}|[,;:]|\bCON\s+C\.?I\b|\bPOR\s+HABER\b|\bA\s+FAVOR\b|\bA\s*:", s)[0]
    return re.sub(r"[^A-Z0-9 ()\-\.]", " ", s).strip(" .-")


def _buscar_mencion_titulo(patron, t):
    for m in re.finditer(patron, t):
        previo = t[t.rfind("\n", 0, m.start()) + 1:m.start()]
        if not re.search(r"\bREQUISITOS?\b|\bDIRIGID[OA]S?\s+A\b", previo):
            return m
    return None


def extraer_titulo(t):
    for nivel, patron in GRADOS:
        m = _buscar_mencion_titulo(r"(?:%s)[A-Z \-]{2,80}" % patron, t) or _buscar_mencion_titulo(patron, t)
        if m:
            frase = _limpiar_frase(m.group(0))
            frase = re.sub(r"\s+", " ", frase)
            if nivel == "BACHILLER TECNICO":
                frase = re.sub(r"^BACHILLER.*?\bTECNIC[OA]\b", "BACHILLER TECNICO", frase)
                frase = re.sub(r"\s+EN$", "", frase)
                especialidad = re.search(
                    r"BACHILLERATO\s+EN\s+LA\s+ESPECIALIDAD\s+DE\s*:\s*\n([A-Z][A-Z ()\-]{2,79})(?=\n|$)", t)
                if (especialidad and frase == "BACHILLER TECNICO" and not re.match(
                        r"(?:DE ACUERDO|POR CUANTO|EN CONFORMIDAD|SEGUN|CONFORME)\b", especialidad.group(1))):
                    frase += " EN " + _limpiar_frase(especialidad.group(1))
            if len(frase) >= 5:
                return frase, nivel
    # 'Otorga el Presente:\nDiplomado\n...\nEn:\nPROGRAMA' (UPEA): el programa es la primera
    #    línea de varias palabras dentro de las 5 siguientes.
    m = re.search(r"(?:^|\n)DIPLOMADO\n((?:[^\n]*\n?){1,5})", t)
    if m:
        for linea in m.group(1).split("\n"):
            linea = re.sub(r"^EN\s*:\s*", "", linea).strip()
            if (re.fullmatch(r"[A-Z][A-Z ,\-]{8,80}", linea) and len(linea.split()) >= 2
                    and not re.match(r"VERSION\b|POR\s+HABER\b", linea)):
                return "DIPLOMADO EN " + linea, "DIPLOMADO"
    # "otorga el presente Título de:\n<nombre>" (USFX): se toma la línea siguiente si parece
    # texto legible (el OCR de letras decorativas suele pegar palabras: 'ICENIADAENMMIISRAIN')
    m = PRE_TITULO_RE.search(t)
    if m:
        frase = re.sub(r"[^A-Z ]", " ", m.group(1))
        frase = re.sub(r"\s+", " ", frase).strip()
        palabras = frase.split()
        # La línea siguiente puede ser el resto de la frase y no el título (UMSA: 'el grado
        # de\nOtorgándole el presente Diploma...' cuando el grado está escrito a mano)
        es_frase = re.match(r"(?:OTORG|POR\s+TANTO|POR\s+CUANTO|EN\s+USO|ES\s+DAD|FIRMAD|COMO\b|"
                            r"CON\s+LOS|QUE\b|EL\s+PRESENTE|LA\s+PRESENTE)", frase)
        if (palabras and not es_frase and len(palabras) <= 7
                and all(len(p) <= 14 for p in palabras) and len(frase) >= 5):
            return frase, ""
    return "", ""


def extraer_tipo(t):
    # En diplomas de bachiller (UMSA) el rótulo es el grado, sin «Título de».
    # La palabra «Diploma» del texto ceremonial no lo convierte en diploma académico.
    titulo, nivel = extraer_titulo(t)
    if nivel == "BACHILLER TECNICO":
        return "TITULO DE BACHILLER TECNICO"
    if nivel == "BACHILLER" and re.search(r"\bBACHILLER\s+(?:EN\s+)?HUMANIDADES\b", t):
        return "TITULO DE BACHILLER EN HUMANIDADES"
    if nivel == "BACHILLER" and re.search(r"\bCERTIFICADO\s+DE\s*BACHILLER\b", t):
        return "TITULO DE BACHILLER"
    for patron in TIPOS_DOCUMENTO:
        m = _buscar_mencion_titulo(patron, t)
        if m:
            return re.sub(r"\s+", " ", m.group(0))
    # 'Título de:\n<nombre>\nEn Provisión Nacional' (USFX): el rótulo queda partido
    if re.search(r"EN\s+PROVISION\s+NACIONAL", t):
        return "TITULO EN PROVISION NACIONAL"
    return ""


def _numeros_n(texto):
    """Números precedidos de 'N°'/'No'/'Nro', descartando los de resoluciones y leyes."""
    res = []
    for m in re.finditer(r"\bN\s*(?:RO|O|°|º|\.)\.?\s*[:\-]?\s*(\d[\d\.\- ]{2,12}\d)(?![\d/])", texto):
        linea = texto[texto.rfind("\n", 0, m.start()) + 1:m.start()]
        if re.search(r"RESOLUCI|\bRES\b|HCU|H\.C\.U|DECRETO|LEY\b", linea):
            continue
        res.append(re.sub(r"[\s\.\-]", "", m.group(1)))
    return res


def extraer_serie(cuerpo, legalizacion):
    serie = ""
    numero = ""
    t = cuerpo + "\n" + legalizacion
    # Formatos vistos: 'Serie: A  N° 0045123', 'Serie "E" 00738' (UAP: el número va pegado,
    # sin 'N°'), 'Serie"B" 000716', 'SERIE D: 075-487-03', 'Serie E' ... 'Nº 0033597' (UMSA).
    m = re.search(r"\bSER[IL1]E[ \t]*[:.\-]?[ \t]*[\"'“”*]?[ \t]*([A-Z0-9][A-Z0-9/]{0,14})[\"'“”*]?"
                  r"(?:[ \t]*[:\-]?[ \t]*(?:N\s*(?:RO|O|°|º|\.)\.?\s*[:\-]?\s*)?(\d[\d\-]{2,14}\d))?", t)
    if m:
        serie = m.group(1).strip("-/")
        numero = m.group(2) or ""
        if not numero:
            # separa las columnas, así que el número puede quedar 1 o 2 líneas abajo.
            for linea in t[m.end():].split("\n")[1:3]:
                solo = re.fullmatch(r"\s*N?[°º.]?\s*(\d{4,8})\s*", linea)
                if solo:
                    numero = solo.group(1)
                    break
    elif re.search(r"\bSER[IL1]E\s*$", t, re.M):
        # 'DPG - SERIE' con la letra y el número unas líneas abajo (UPEA). La letra suelta
        # entre comillas se lee mal ('"p"' por 'T'): solo se toma el número.
        rotulo = re.search(r"\bSER[IL1]E\s*$", t, re.M)
        for linea in t[rotulo.end():].split("\n")[1:8]:
            solo = re.fullmatch(r"\s*N?[°º.]?\s*(\d{5,8})\s*", linea)
            if solo:
                numero = solo.group(1)
                break
    if not serie and not numero:
        # código suelto arriba del título ('A-0164707', 'T-0163741' en la UMSS)
        codigo = re.search(r"(?:^|\n)([A-Z])\s*-\s*(\d{6,8})(?:\n|$)", cuerpo)
        if codigo:
            return "%s-%s" % codigo.groups()
    if not numero:
        # En el cuerpo del título cualquier 'N° ...' sirve (el más largo). En la legalización
        # hay números del trámite ('NO 006958' en la USFX): solo vale si coincide con el
        # 'No. de Título/Diploma: 23261' del sello de archivo (UMSA).
        candidatos = _numeros_n(cuerpo)
        confirmado = re.search(r"TITUL[O0]\s*/?\s*DIPLOMA\s*:?\s*(\d{3,10})", legalizacion)
        if confirmado:
            n = confirmado.group(1).lstrip("0")
            candidatos += [c for c in _numeros_n(legalizacion) if c.lstrip("0") == n] or [confirmado.group(1)]
        if candidatos:
            numero = max(candidatos, key=len)
    if not numero:
        # 'N000722' (el OCR pega N° al número) o un número con ceros a la izquierda solo en
        # su línea ('002375', UAP), entre las 4 primeras líneas del título.
        for linea in cuerpo.split("\n")[:4]:
            solo = re.fullmatch(r"N[O°º.]?\s*(\d{5,8})|(0\d{4,7})", linea.strip())
            if solo:
                numero = solo.group(1) or solo.group(2)
                break
    if serie and numero and serie != numero:
        return "%s-%s" % (serie, numero) if len(serie) <= 3 else serie
    return serie or numero


def extraer_ci(t):
    m = re.search(r"(?:C\.?\s?I\.?|CEDULA\s+DE\s+IDENTIDAD)\s*(?:N\s*[O°º\.]*\s*)?[:\-]?\s*(\d{5,9})", t)
    return m.group(1) if m else ""


def _parece_nombre(linea):
    linea = re.sub(r"^\s*\(A\)\s*", "", linea)  # 'señor(a)': '(A) LUIS ALBERTO ...'
    if re.search(r"[A-Z]/[A-Z]|[()\[\]]", linea):  # 'CIUDAD/MUNICIPIO/LOCALIDAD', '(PARENTESCO - ...)': rótulos
        return False
    palabras = re.findall(r"[A-Z]+", linea)
    if palabras and re.fullmatch(r"[IVX]+", palabras[0]) and re.match(r"\s*[IVX]+\s*[.\-)]", linea):
        return False  # 'II.- RECLUTAMIENTO': apartado numerado
    nombres = campos_nombre(linea)["nombres"].split()
    if not (2 <= len(palabras) <= 12 and len(nombres) <= 4) or "DEL" in nombres:
        return False
    sueltas = ("DE", "DEL", "LA", "EL", "LOS", "LAS", "Y", "A", "AL", "EN")
    if palabras[0] in sueltas or palabras[-1] in sueltas:  # 'DE BOLIMA', 'JUCACION DE': restos de una frase
        return False
    if any(p in ("A", "O", "E", "U", "Y") for p in palabras):  # 'GUIARLOS A TOMAR BUENAS DECISIONES'
        return False
    if any(p in PALABRAS_NO_NOMBRE or p in TRATAMIENTOS for p in palabras):
        return False
    return sum(len(p) for p in palabras) >= 8


def _limpiar_nombre(s):
    s = re.sub(r"^\s*\(A\)\s*", "", s)
    s = re.split(r"[,;:]|\bCON\b|\bC\.?\s?I\b|\bNACID|\bNATURAL\b|\d", s)[0]
    s = re.sub(r"(?<!\bDE)\s+(?:%s)\s*$" % CIUDADES_RE, "", s.strip())       # '... JOSUE LA PAZ'
    s = re.sub(r"\s+[A-Z]+\s+DE\s*$", "", s)                          # '... JOSUE TARZO DE'
    return re.sub(r"\s+", " ", s).strip(" .-")


def _nombres_similares(a, b):
    pa, pb = a.split(), b.split()
    if len(pa) != len(pb) or a == b:
        return False
    return all(palabras_parecidas(x, y) or (len(x) >= 4 and len(y) >= 4 and distancia(x, y, 1) <= 1)
               for x, y in zip(pa, pb))


def _nombre_principal(cuerpo, legalizacion, en_mayusculas, excluidas=()):
    # 1) Sello de archivo de las fotocopias legalizadas: 'Perteneciente a: APELLIDOS NOMBRES'
    m = re.search(r"PERTENECIENTE\s+A\s*:?\s*", legalizacion)
    if m:
        for linea in legalizacion[m.end():].split("\n")[:2]:
            cand = _limpiar_nombre(linea)
            if _parece_nombre(cand):
                return cand
    # 2) Texto que sigue a "a favor de", "certifica que:", "por cuanto:", ...
    for m in PRE_NOMBRE_RE.finditer(cuerpo):
        resto = cuerpo[m.end():m.end() + 120].lstrip(" ,:.-")
        primera = resto.split("\n")[0].strip() or (resto.split("\n")[1] if "\n" in resto else "")
        cand = _limpiar_nombre(primera)
        if _parece_nombre(cand):
            return cand
    # el titulado va justo antes de 'Nacido(a) el', 'De nacionalidad' o 'Por haber aprobado'
    #    (UAP, UTB, UPEA), aunque esté en mayúsculas y minúsculas.
    lineas = cuerpo.split("\n")
    for i, linea in enumerate(lineas[1:], 1):
        if re.match(r"NACID[OA]\s*(?:\(A\))?\s*EL\b|DE NACIONALIDAD\b|POR HABER APROBADO\b", linea):
            cand = _limpiar_nombre(lineas[i - 1])
            if _parece_nombre(cand):
                return cand
    # 3) Línea "suelta" que parezca nombre propio. Primero las que en el documento estaban
    #    en MAYÚSCULAS: así viene el titulado; las firmas suelen venir en mayúsculas/minúsculas.
    lineas = cuerpo.split("\n")
    for linea in [l for l in lineas if l in en_mayusculas] + lineas:
        if linea in excluidas:
            continue
        cand = _limpiar_nombre(linea)  # se revisa ya limpio: 'JUCACION DE SANTA CRUZ' queda 'JUCACION DE'
        if linea.lstrip().startswith(("-", "•", "*", "·")):  # viñetas de un programa o temario
            continue
        if _parece_nombre(linea) and _parece_nombre(cand) and not _es_firma(lineas, linea):
            return cand
    return ""


_CARGO = re.compile(r"\b(?:RECTOR[A]?|VICERRECTOR[A]?|SECRETARI[OA]|DIRECTOR[A]?|PRESIDENT[EA]|DECAN[OA]|JEFE|"
                    r"FUNDADOR[A]?|COORDINADOR[A]?|EJECUTIV[OA])")  # sin \b al final: 'DIRECTORAEJECUTIVA'


def _es_firma(lineas, linea):
    """¿Es parte de un bloque de firmas? Junto al nombre del firmante va su cargo, debajo ('Daisy Muñoz Pérez /
    Directora Ejecutiva') o encima ('Presidente y Fundador de la / Fundación Marcelino Muñoz')."""
    i = lineas.index(linea)
    return any(_CARGO.search(cerca) for cerca in lineas[max(0, i - 2):i] + lineas[i + 1:i + 4])


def extraer_nombre(cuerpo, legalizacion="", en_mayusculas=(), lineas_titulo=()):
    nombre = _nombre_principal(cuerpo, legalizacion, en_mayusculas, lineas_titulo)
    if not nombre:
        return ""
    # Si el nombre salió de un encabezado en letra decorativa (USFX: 'IMABEL GRAVO SALAZAR')
    # y más abajo aparece en letra normal casi igual ('MABEL BRAVO SALAZAR'), se usa ese.
    for linea in (cuerpo + "\n" + legalizacion).split("\n"):
        if linea in lineas_titulo:
            continue
        cand = _limpiar_nombre(linea)
        if _parece_nombre(cand) and _nombres_similares(nombre, cand):
            return cand
    return nombre


def _analizar_lineas(texto):
    """(líneas que venían todas en MAYÚSCULAS, líneas que eran encabezados '##' de Docling)."""
    mayusculas, titulos = set(), set()
    for linea in (texto or "").splitlines():
        letras = [c for c in linea if c.isalpha()]
        if len(letras) >= 6 and all(c.isupper() for c in letras):
            mayusculas.add(normalizar(linea))
        if linea.lstrip().startswith("#"):
            titulos.add(normalizar(linea))
    return mayusculas, titulos


# Dónde se emitió: 'Emitido en la ciudad de Cobija', 'en Cobija Pando a los 29 días', 'Cobija, 5 de abril de 2013'.
_LUGAR_EMISION = [
    # 'Es dado en la ciudad de la Santísima Trinidad, a los ...' (no 'Realizado en la Ciudad de Cochabamba')
    r"\b(?:ES\s+DAD[OA]|DAD[OA]|EXPEDID[OA]|EMITID[OA]|EXTENDID[OA])\s+EN\s+(?:LA\s+)?(?:C[IU]{0,2}DAD\s+DE\s+)?"
    r"([A-Z][A-Z .\-]{2,40}?)(?=\s*(?:,|\n|\bA\s*L[OA]?S\b|\bCAPITAL\b|$))",
    r"\bCIUDAD\s+DE\s+([A-Z][A-Z .\-]{2,40}?)(?=\s*(?:,|\n|\bA\s*L[OA]?S\b|\bEN\s+FECHA\b|$))",
    r"\bEN\s+(?:LA\s+CIUDAD\s+DE\s+)?([A-Z][A-Z .\-]{2,40}?)[\s,.]+A\s*L[OA]?S\b",
    r"(?:^|\n)([A-Z][A-Z .\-]{2,30}),\s*(?:A\s+)?\d{1,2}\s+DE\s+[A-Z]{4,10}\s+DE",
]


def extraer_departamento(cuerpo, centro):
    """Departamento donde se emitió el título: por el lugar de emisión, la Dirección Departamental de
    Educación (bachillerato) o, si no hay otra pista, la universidad cuando tiene una sola sede."""
    for patron in _LUGAR_EMISION:
        for m in re.finditer(patron, cuerpo):
            departamento = departamento_en_texto(m.group(1), "lugar de emisión")
            if departamento:
                return departamento
    m = re.search(r"DIRECCION\s+DEPARTAMENTAL\s+DE\s+EDUCACION\s+(?:DE\s+)?([A-Z][A-Z ]{2,20})", cuerpo)
    if m:
        departamento = departamento_en_texto(m.group(1), "Dirección Departamental de Educación")
        if departamento:
            return departamento
    sede = departamento_de_universidad(valor(centro))
    if sede:
        return Inferencia(sede, interpretacion="%s = %s" % (valor(centro), sede), fuente="universidad (sede única)")
    return Inferencia("")


def extraer_campos(texto):
    """campo -> texto o Inferencia (fecha, institución y departamento explican de dónde salieron)."""
    t = normalizar(texto)
    cuerpo, legalizacion = separar_legalizacion(t)
    en_mayusculas, lineas_titulo = _analizar_lineas(texto)
    titulo, nivel = extraer_titulo(cuerpo)
    tipo = extraer_tipo(cuerpo)
    # Los diplomas académicos (UAP, UMSA) no siempre llevan el rótulo como texto: si es de
    # una universidad, menciona un grado o diploma y no es Título en Provisión Nacional,
    # es el diploma académico.
    if not tipo and re.search(r"UNI[VB]ERS[A-Z]{0,2}DAD", cuerpo) and (
            titulo or re.search(r"\bDIPLOMA\b|GRADO\s+ACADEMICO|EL\s+GRADO\s+DE", cuerpo)):
        tipo = "DIPLOMA ACADEMICO"
    if not nivel and tipo == "DIPLOMADO":
        nivel = "DIPLOMADO"
    constancia = campos_constancia(cuerpo)
    curso = not constancia and not nivel and (tipo == "CERTIFICADO" or not tipo) and es_curso(cuerpo)
    if curso:
        tipo = "CERTIFICADO"
    centro = extraer_centro(cuerpo, t)
    if not centro and tipo == "TITULO DE BACHILLER EN HUMANIDADES":
        centro = Inferencia("MINISTERIO DE EDUCACION", fuente="por defecto: el bachillerato lo emite el Ministerio")
    if constancia.get("tipo") == EXPERIENCIA and not constancia["institucion"]:
        constancia["institucion"] = centro
    fecha, fecha_texto = extraer_fecha(
        sin_periodo(cuerpo) if curso or constancia.get("tipo") == EXPERIENCIA else cuerpo, legalizacion
    )
    extra = campos_curso(cuerpo) if curso else {}
    titulo = extra.pop("nombre_titulo", "") or titulo
    lineas_titulo.update((titulo, valor(centro)))
    nombre = extraer_nombre(cuerpo, legalizacion, en_mayusculas, lineas_titulo)
    return {
        "nombre_titulo": titulo,
        "nivel": nivel,
        "tipo": tipo,
        "serie": extraer_serie(cuerpo, legalizacion),
        "fecha_emision": fecha,
        "fecha_texto": fecha_texto,
        "ci": extraer_ci(cuerpo),
        "nombre_persona": nombre,
        **campos_nombre(nombre),
        "centro_formacion": centro,
        "departamento": extraer_departamento(cuerpo, centro),
        **extra,
        **constancia,
    }


CAMPOS_TITULO = ("nombre_persona", "nombre_titulo", "fecha_emision", "serie")


def es_anverso(texto):
    """Página que abre un título: trae el grado, el titulado y la institución o el tipo.
    El reverso (sellos, 'Registrado Fs. No.') no reúne los tres."""
    c = extraer_campos(texto)
    return bool(c["nombre_titulo"] and c["nombre_persona"] and (c["centro_formacion"] or c["tipo"]))


_APERTURA = re.compile(r"\b(?:SE\s+OTORGA|OTORGA[N]?\s+EL\s+PRESENTE|CONFIERE|CERTIFICA\s+QUE|"
                       r"HACE\s+SABER|EXPIDE\s+EL\s+PRESENTE)\b")


def abre_titulo(texto, anterior=""):
    """¿La página empieza un título? Si es anverso; o si, sin nombre legible (letra decorativa), trae la
    fórmula de otorgamiento y un grado distinto del título anterior, y no es un reverso."""
    if es_anverso(texto):
        return True
    t = normalizar(texto)
    grado = valor(extraer_campos(texto)["nombre_titulo"])
    return bool(grado and grado != anterior and _APERTURA.search(t) and not MARCA_REVERSO.search(t))


def agrupar_titulos(textos):
    """[[índices de página]] por título: cada anverso abre un grupo y los reversos siguientes son suyos."""
    grupos, anterior = [], ""
    for i, texto in enumerate(textos):
        abre = abre_titulo(texto, anterior)
        if abre:
            anterior = valor(extraer_campos(texto)["nombre_titulo"])
        if not grupos or abre:
            grupos.append([i])
        else:
            grupos[-1].append(i)
    # Un anverso sin reconocer al inicio queda como grupo propio: se une al siguiente.
    if len(grupos) > 1 and not es_anverso(textos[grupos[0][0]]):
        grupos[1] = grupos[0] + grupos[1]
        grupos.pop(0)
    return grupos
