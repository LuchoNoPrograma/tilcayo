"""Extracción de programas de corta duración, con fechas ligadas al evento."""
import re
from datetime import datetime

from inferencia import valor
from inferencia.fechas import MES_RE, fecha_de_valor

EVENTO = r"(?:CURSO(?:[- ]TALLER)?|SEMINARIO(?:[- ]TALLER)?|TALLER|WEBINARIO|CONGRESO|SIMPOSIO|JORNADAS?|CAPACITACION)"
HORAS = re.compile(r"\b(\d{1,3}[.,]\d{3}|\d{1,4}(?:[.,]\d{1,2})?)\s*(?:\(\s*\d{1,4}\s*\)\s*)?HORAS?\b")
_FECHA = rf"(?:\d{{1,2}}[/.-]\d{{1,2}}[/.-]\d{{4}}|\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}\s+DE\s+(?:{MES_RE})\s+DE(?:L)?\s+\d{{4}})"
_RANGO = re.compile(rf"\b(?:DEL?|DESDE(?:\s+EL)?|ENTRE)\s+({_FECHA})\s+(?:AL?|HASTA(?:\s+EL)?|Y)\s+({_FECHA})\b")
_RANGO_CORTO = re.compile(
    rf"\b(?:DEL?|DESDE(?:\s+EL)?|ENTRE)\s+(\d{{1,2}})(?:\s+DE\s+({MES_RE}))?\s+"
    rf"(?:AL?|HASTA(?:\s+EL)?|Y)\s+(\d{{1,2}})\s+DE\s+({MES_RE})\s+DE(?:L)?\s+(\d{{4}})\b"
)
_INICIO = re.compile(rf"\b(?:FECHA DE INICIO|INICIO DEL CURSO|INICIAD[OA] EL)\s*[:\-]?\s*({_FECHA})\b")
_FIN = re.compile(
    rf"\b(?:FECHA DE (?:FIN|FINALIZACION|CONCLUSION)|FIN DEL CURSO|FINALIZAD[OA] EL)\s*[:\-]?\s*({_FECHA})\b"
)
_MARCA_CURSO = re.compile(
    rf"\b(?:EL|DEL|UN|ESTE|PRESENTE)\s+{EVENTO}\b|"
    rf"\b(?:APROB[OA]|COMPLET[OA]|CURS[OA])\s+EN\s+{EVENTO}\b|"
    rf"(?m:^\s*{EVENTO}(?:\s*[:\-]|\s+(?:DE|EN|VIRTUAL)\b))|"
    rf"\bCERTIFICADO\s+(?:DE\s+)?{EVENTO}\b"
)
_CORTE = re.compile(
    r"\s+(?:ORGANIZAD[OA]|DICTAD[OA]|DESARROLLAD[OA]|REALIZAD[OA]|IMPARTID[OA]|"
    r"CON\s+(?:UNA\s+)?(?:DURACION|CARGA|INTENSIDAD)|EQUIVALENTE|DEL?\s+\d{1,2}\b|"
    r"EN\s+(?:CALIDAD|MODALIDAD)|DE\s+\d{1,4}\s+HORAS)\b|\s+\d{1,4}\s+HORAS\b"
)


def es_curso(texto):
    return bool(_MARCA_CURSO.search(texto) or (
        (HORAS.search(texto) or re.search(r"\bHORAS\s+(?:RELOJ|ACADEMICAS|LECTIVAS)\b", texto))
        and re.search(r"\b(?:CERTIFICA\w*|APROBADO|PARTICIPA\w*|ASISTEN\w*)\b", texto)
    ))


def nombre_curso(texto):
    """Busca el nombre en fórmulas de aprobación y encabezados del evento."""
    menciones = list(re.finditer(rf"\b{EVENTO}\b", texto))

    def contexto(m):
        anterior = texto[max(0, m.start() - 85):m.start()]
        if re.search(r"\b(?:APROB[OA]|ASISTI[OA]|PARTICIP[OA]|COMPLET[OA]|CURS[OA])\b[^.]{0,65}$", anterior):
            return 0
        if re.search(r"\b(?:EL|DEL|PRESENTE)\s+$", anterior):
            return 1
        return 2

    for coincidencia in sorted(menciones, key=contexto):
        resto = texto[coincidencia.end():coincidencia.end() + 220]
        resto = re.sub(r"^\s*(?:(?:EN LINEA|VIRTUAL|PRESENCIAL|INTERNACIONAL|NACIONAL)\b\s+)?"
                       r"(?:(?:DENOMINADO|TITULADO|SOBRE|DE|EN)\b\s*)?[:\-]?\s*", "", resto)
        cita = re.match(r'["“«]\s*([^"”»]{3,180})["”»]', resto)
        candidato = cita.group(1) if cita else _CORTE.split(resto.split("\n", 1)[0])[0]
        candidato = candidato.strip(' "“”«»:;,.–-')
        if (len(candidato) >= 4 and re.search(r"[A-Z]{2,}", candidato)
                and not re.match(r"^(?:FUE|QUE|Y|POR|CON|SE|CERTIFICA|HA|NRO|DURACION|PARA|HORAS)\b", candidato)
                and not re.search(r"\b(?:CERTIFICADO|SE CERTIFICA|APROBADO EL)\b", candidato)):
            return " ".join(candidato.split())
    return ""


def fechas_periodo(texto):
    plano = " ".join(texto.split())
    rango = _RANGO.search(plano)
    if rango:
        inicio, fin = map(fecha_de_valor, rango.groups())
    elif rango := _RANGO_CORTO.search(plano):
        dia, mes, ultimo_dia, ultimo_mes, anio = rango.groups()
        inicio = fecha_de_valor(f"{dia} DE {mes or ultimo_mes} DE {anio}")
        fin = fecha_de_valor(f"{ultimo_dia} DE {ultimo_mes} DE {anio}")
    else:
        inicio, fin = (
            fecha_de_valor(m.group(1)) if (m := patron.search(plano)) else ""
            for patron in (_INICIO, _FIN)
        )
    if inicio and fin and datetime.strptime(valor(inicio), "%d/%m/%Y") > datetime.strptime(valor(fin), "%d/%m/%Y"):
        return "", ""
    return inicio, fin


def _horas(leido):
    """'1.200' -> '1200' (separador de miles), '40,00' -> '40', '12,5' -> '12.5'."""
    if re.fullmatch(r"\d{1,3}[.,]\d{3}", leido):
        return re.sub(r"[.,]", "", leido)
    return re.sub(r"\.0+$", "", leido.replace(",", "."))


def campos_curso(texto):
    duracion = HORAS.search(texto)
    inicio, fin = fechas_periodo(texto)
    return {
        "nombre_titulo": nombre_curso(texto),
        "duracion_horas": _horas(duracion.group(1)) if duracion else "",
        "fecha_inicio": inicio,
        "fecha_fin": fin,
    }


def sin_periodo(texto):
    """Oculta las fechas del evento antes de buscar la fecha de expedición."""
    for patron in (_RANGO, _RANGO_CORTO, _INICIO, _FIN):
        texto = patron.sub(lambda m: "\n" * m.group().count("\n") or " ", texto)
    return texto
