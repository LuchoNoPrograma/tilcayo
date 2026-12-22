"""Campos de certificados de idioma y constancias de experiencia."""
import re

from lectores.curso import fechas_periodo

IDIOMA = "CERTIFICADO DE IDIOMA"
EXPERIENCIA = "CONSTANCIA DE EXPERIENCIA"
_LENGUAS = (
    r"INGLES|FRANCES|PORTUGUES|ALEMAN|ITALIANO|ESPANOL|CASTELLANO|QUECHUA|"
    r"AIMARA|AYMARA|GUARANI|MANDARIN|CHINO|JAPONES|COREANO|RUSO|ARABE"
)
_CERTIFICADO_IDIOMA = re.compile(
    rf"\b(?:CERTIFICADO|CONSTANCIA|ACREDITACION|CERTIFICACION)\s+"
    rf"(?:DE\s+)?(?:(?:DOMINIO|SUFICIENCIA|COMPETENCIA|PROFICIENCIA|NIVEL)\s+(?:DE|EN)\s+)?"
    rf"(?:IDIOMA(?:S)?\b|{_LENGUAS}\b)"
)
_CERTIFICADO_EXPERIENCIA = re.compile(
    r"\b(?:CERTIFICADO|CONSTANCIA|CERTIFICACION)\s+"
    r"(?:DE\s+)?(?:TRABAJO|LABORAL|SERVICIOS|EXPERIENCIA(?:\s+(?:DOCENTE|PROFESIONAL|LABORAL))?)\b"
)


def _valor_rotulado(texto, rotulo):
    m = re.search(rf"(?m)^(?:{rotulo})\s*:\s*([^\n]{{2,100}})", texto)
    return m.group(1).strip(" .") if m else ""


def campos_constancia(texto):
    if _CERTIFICADO_IDIOMA.search(texto[:700]):
        m = re.search(rf"\b(?:{_LENGUAS})\b", texto)
        nivel = re.search(r"\bNIVEL\s*:?\s*([ABC][12]|BASICO|INTERMEDIO|AVANZADO|ELEMENTAL|SUPERIOR)\b", texto)
        return {
            "tipo": IDIOMA,
            "idioma": _valor_rotulado(texto, r"IDIOMA|LENGUA") or (m.group() if m else ""),
            "nivel": nivel.group(1) if nivel else "",
        }
    if _CERTIFICADO_EXPERIENCIA.search(texto[:700]):
        inicio, fin = fechas_periodo(texto)
        cargo = _valor_rotulado(texto, r"CARGO|PUESTO|FUNCION")
        if not cargo:
            m = re.search(
                r"\b(?:EN CALIDAD DE|EN EL CARGO DE|SE DESEMPEN[AO] COMO)\s+"
                r"([A-Z][A-Z .,-]{2,80}?)(?=\s+(?:DESDE|DEL|DURANTE|EN LA)\b|[.;\n]|$)", texto
            )
            cargo = m.group(1).strip(" ,.") if m else ""
        return {
            "tipo": EXPERIENCIA,
            "institucion": _valor_rotulado(texto, r"INSTITUCION|ENTIDAD|EMPLEADOR"),
            "cargo": cargo,
            "asignatura": _valor_rotulado(texto, r"ASIGNATURA|MATERIA"),
            "fecha_inicio": inicio,
            "fecha_fin": fin,
        }
    return {}
