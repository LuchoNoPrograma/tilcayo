"""Cédula de identidad boliviana (antigua, nueva con MRZ) y cédula de extranjero."""
import re

from inferencia import Inferencia, valor
from inferencia.lugares import departamento_por_sigla, lugar_por_partes, pais_cercano
from inferencia.mrz import leer_mrz
from inferencia.personas import campos_nombre, separar_apellidos
from inferencia.texto import normalizar, plano
from lectores.comun import ROTULOS, campo, corregir_rotulos, fecha_rotulada, persona


def _direccion(t):
    """Lee DOMICILIO/DIRECCION, incluso cuando el valor ocupa dos renglones.

    El motor puede anteponer un par rótulo-valor recortado al texto completo. Se toma
    la lectura más larga para conservar el segundo renglón del domicilio.
    """
    candidatos = [campo(t, r"DOMICILIO|DIRECCION")]
    lineas = t.splitlines()
    for i, linea in enumerate(lineas):
        rotulo = re.match(r"^(?:DOMICILIO|DIRECCION)\s*[:.\-]?\s*(.*)$", linea)
        if not rotulo:
            continue
        partes = [rotulo.group(1)] if rotulo.group(1) else []
        for siguiente in lineas[i + 1:i + (2 if partes else 3)]:
            if re.match(r"(?:" + ROTULOS + r")\b", siguiente):
                break
            partes.append(siguiente)
        if partes:
            candidatos.append(" ".join(partes).strip(" .:-"))
    return max(candidatos, key=len)


def extraer_carnet(texto):
    t = corregir_rotulos(normalizar(texto))
    campos = persona(t)
    # cédula de extranjero 'Nombres/ Apellidos:' con ambos en la misma línea separados por '/'.
    barra = re.search(r"NOMBRES\s*/\s*APELLIDOS\s*:?\s*\n?\s*([A-Z][A-Z ]{1,60}?)\s*/\s*([A-Z][A-Z ]{1,80})", t)
    if barra:
        nombres, apellidos = barra.group(1).strip(), barra.group(2).strip()
        campos.update({"nombres": nombres, "apellidos": apellidos, "nombre_persona": nombres + " " + apellidos})
    # también 'NUMERO DE CEDULA: E-11642597' (cédula de extranjero, con letra).
    ci = re.search(r"\b(?:NUMERO DE CEDULA|CEDULA DE IDENTIDAD|CARNET DE IDENTIDAD|C\.?\s*I\.?|NUMERO DE DOCUMENTO|NUMERO|N[°º.]|NO\.|NRO\.?)"
                   r"\s*(?:N[°º.]|NRO\.?|NUMERO)?\s*[:.\-]?\s*(E\s*-\s*)?(\d{5,10})(?:\s*-\s*([0-9][A-Z]))?(?:\s+(LP|CB|SC|OR|PT|CH|TJ|BE|PD))?\b", t)
    numero = (("E-" if ci.group(1) else "") + ci.group(2)) if ci else ""
    campos.update({"ci": numero, "complemento": (ci.group(3) or "") if ci else "",
                   "expedido": (ci.group(4) or "") if ci else "",
                   "fecha_nacimiento": fecha_rotulada(t, r"FECHA DE NACIMIENTO|NACIDO EL|NACIDA EL"),
                   "fecha_emision": fecha_rotulada(t, r"FECHA DE EMISION|EMITID[OA] EL|EM\s?I?TIDA E[LIH1]"),
                   "fecha_vencimiento": fecha_rotulada(t, r"FECHA DE VENCIMIENTO|FECHA DE EXPIRACION|VALIDO HASTA|VENCIMIENTO|EXPIRA E[LFHI1]?"),
                   "profesion": campo(t, r"PROFESION\s*/\s*OCUPACION|PROFESION|OCUPACION"),
                   "lugar_nacimiento": campo(t, r"LUGAR DE NACIMIENTO"),
                   "nacionalidad": campo(t, r"NACIONALIDAD"), "direccion": _direccion(t),
                   "estado_civil": campo(t, r"ESTADO CIVIL"), "sexo": campo(t, r"SEXO"),
                   # reverso de la cédula de extranjero.
                   "resolucion_migratoria": campo(t, r"RESOLUCION ADMINISTRATIVA\s*(?:\(\s*DIGEMIG\s*\))?"),
                   "tipo_permanencia": campo(t, r"TIPO DE PERMANENCIA")})
    # reverso del carnet antiguo, sin rótulos de nombre: 'A: NOMBRE COMPLETO', o el primer renglón
    # solo de letras (2 a 6 palabras) después de 'impresión pertenece'.
    if not campos["nombre_persona"]:
        # El rótulo puede quedar con basura delante ('AA A:') y el nombre en el renglón siguiente.
        a = re.search(r"(?:^|\n)\s*(?:[A-Z]{1,3}\s+)?A\s*:\s*\n?\s*([A-Z]+(?:[-'][A-Z]+)*(?: [A-Z]+(?:[-'][A-Z]+)*){1,11})\s*(?:\n|$)", t)
        if not a:
            a = re.search(r"PERTENECE[^\n]*\n(?:[^\n]*\n){0,4}?\s*([A-Z]{2,}(?:[-'][A-Z]+)*(?: [A-Z]{2,}(?:[-'][A-Z]+)*){1,11})\s*(?:\n|$)", t)
        if a:
            campos["nombre_persona"] = a.group(1)
    if not campos["lugar_nacimiento"]:
        en = re.search(r"NACID[OA] EL[^\n]*\n\s*EN\b\s*:?\s*([^\n]*)(?:\n\s*([A-Z][A-Z .,-]{4,80}))?", t)
        if en:
            campos["lugar_nacimiento"] = (en.group(1) or en.group(2) or "").strip()
    campos["sexo"] = _sexo(campos["sexo"], campos.get("estado_civil"))
    _completar_nombres_desde_persona(campos)
    # Departamento de expedición (carnet antiguo: 'EXP. PD') y de nacimiento ('COCHABAMBA-CHAPARE-QUINTANILLA').
    campos["departamento"] = departamento_por_sigla(campos["expedido"], "sigla de expedición del CI")
    _lugar_de_nacimiento(campos)
    return campos


def _completar_nombres_desde_persona(campos):
    """Si solo se leyó nombre_persona (carnet antiguo sin MRZ), separa nombres y apellidos."""
    if campos.get("apellido_paterno") or campos.get("apellido_materno"):
        return
    if campos.get("apellidos"):
        resto, apellidos = separar_apellidos(valor(campos["apellidos"]), maximo=1)
        campos["apellido_paterno"] = resto or apellidos[0]
        campos["apellido_materno"] = apellidos[0] if resto else ""
    elif not campos.get("nombres"):
        campos.update(campos_nombre(valor(campos.get("nombre_persona")) or ""))


def _sexo(leido, estado_civil=""):
    """'FEMENINO', 'F', 'FEMENINO/F' -> FEMENINO. Si falta, infiere de estado_civil ('SOLTERA'/'SOLTERO')."""
    palabra = re.match(r"\s*([A-Z]+)", leido or "")
    palabra = palabra.group(1) if palabra else ""
    if palabra == "F" or palabra.startswith("FEM"):
        return "FEMENINO"
    if palabra == "M" or palabra.startswith("MAS"):
        return "MASCULINO"
    ec = (estado_civil or "").strip().upper()
    if ec in ("SOLTERA", "CASADA", "VIUDA", "DIVORCIADA"):
        return "FEMENINO"
    if ec in ("SOLTERO", "CASADO", "VIUDO", "DIVORCIADO"):
        return "MASCULINO"
    return ""


def _lugar_de_nacimiento(campos):
    """Separa 'COCHABAMBA-AYOPAYA-COCAPATA' en departamento, provincia y localidad de nacimiento."""
    crudo = re.sub(r"[^A-Z0-9Ñ]+$", "", valor(campos.get("lugar_nacimiento") or "").strip())
    partes = lugar_por_partes(crudo)
    if partes.get("lugar"):
        campos["lugar_nacimiento"] = re.sub(r"[^A-Z0-9Ñ]+$", "", partes["lugar"])
    elif crudo:
        campos["lugar_nacimiento"] = crudo
    campos["departamento_nacimiento"] = partes["departamento"]
    campos["provincia_nacimiento"] = re.sub(r"[^A-Z0-9Ñ]+$", "", partes.get("provincia", ""))
    campos["localidad_nacimiento"] = re.sub(r"[^A-Z0-9Ñ]+$", "", partes.get("localidad", ""))


# La MRZ protege con dígitos de control el número, el nacimiento y el vencimiento: si es válida, manda.
_MRZ_VERIFICADOS = ("ci", "fecha_nacimiento", "fecha_vencimiento")
# Nombres y sexo no tienen dígito de control: la MRZ solo los completa si faltan.
_MRZ_COMPLETAR = ("nombres", "apellido_paterno", "apellido_materno", "apellidos", "sexo", "nacionalidad")


def completar_con_mrz(campos, advertencias, texto, paginas):
    """Aplica la MRZ del reverso (carnet nuevo, cédula de extranjero) y devuelve {'valida', 'lineas'}."""
    lectura = leer_mrz(texto)
    if lectura and lectura.get("valida"):
        for clave in _MRZ_VERIFICADOS:
            anterior = valor(campos.get(clave, ""))
            if anterior and re.sub(r"\W", "", anterior) != re.sub(r"\W", "", lectura[clave]):
                advertencias.append("%s: se usó la MRZ (%s); el texto impreso se leyó como %s." % (clave, lectura[clave], anterior))
            distinto = anterior and re.sub(r"\W", "", anterior) != re.sub(r"\W", "", lectura[clave])
            campos[clave] = Inferencia(lectura[clave], literal=anterior if distinto else "",
                                       fuente="MRZ con dígitos de control válidos")
        for clave in _MRZ_COMPLETAR:
            if not campos.get(clave) and lectura.get(clave):
                campos[clave] = Inferencia(lectura[clave], fuente="MRZ")
        if not campos.get("nombre_persona") or not campos.get("nombres"):
            campos["nombre_persona"] = " ".join(valor(x) for x in (campos.get("nombres"), campos.get("apellidos")) if x)
        if lectura.get("pais") == "BOL":
            por_casilla(campos, advertencias, paginas)
    if campos.get("nacionalidad"):
        campos["nacionalidad"] = pais_cercano(valor(campos["nacionalidad"]))
    return {"valida": bool(lectura and lectura.get("valida")), "lineas": (lectura or {}).get("lineas", [])}


# Reverso del carnet boliviano con MRZ (SEGIP): cuatro valores en una columna, a una altura fija medida desde
# la MRZ (en anchos de MRZ). Se usa solo para los campos cuyo rótulo no se leyó, y solo si están los cuatro
# renglones y cada uno cae en su casilla; el contenido no importa (sirve para nacidos fuera de Bolivia).
_CASILLAS_REVERSO = (("lugar_nacimiento", -0.48), ("direccion", -0.40), ("profesion", -0.325), ("estado_civil", -0.245))
_COLUMNA_REVERSO, _ROTULOS_REVERSO = 0.13, re.compile(r"LUGAR|NACIMIENTO|DOMICILIO|OCUPACION|PROFESION|ESTADO CIVIL")


def por_casilla(campos, advertencias, paginas):
    for pagina in paginas:
        renglones = [(y, t) for x, y, t in pagina.get("sobre_mrz") or []
                     if abs(x - _COLUMNA_REVERSO) < 0.06 and not _ROTULOS_REVERSO.search(plano(t))]
        if len(renglones) != len(_CASILLAS_REVERSO) or \
                any(abs(y - altura) > 0.05 for (y, _), (_, altura) in zip(renglones, _CASILLAS_REVERSO)):
            continue
        ubicados = [clave for (_, t), (clave, _) in zip(renglones, _CASILLAS_REVERSO) if not campos.get(clave)]
        for (_, t), (clave, _) in zip(renglones, _CASILLAS_REVERSO):
            if clave in ubicados:
                campos[clave] = Inferencia(t, fuente="posición en el reverso (rótulo ilegible)")
        if ubicados:
            advertencias.append("Ubicados por su posición en el reverso (rótulo ilegible), revisar: %s." % ", ".join(ubicados))
            if "lugar_nacimiento" in ubicados:
                _lugar_de_nacimiento(campos)
        return
