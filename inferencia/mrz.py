"""Lectura de la zona MRZ TD1 (3 líneas de 30 caracteres, reverso de la cédula boliviana nueva).

Solo se acepta si los dígitos de control (ICAO 9303) cuadran: número de documento, nacimiento,
vencimiento y el compuesto. Corrige confusiones típicas del OCR según el tipo de cada posición:
en campos numéricos O->0, B->8, I->1; en campos de letras 0->O, 8->B, 1->I, 5->S.
"""
import re
from datetime import date

from inferencia.personas import separar_apellidos

_A_DIGITO = str.maketrans({"O": "0", "Q": "0", "D": "0", "B": "8", "I": "1", "L": "1", "Z": "2", "S": "5", "G": "6"})
_A_LETRA = str.maketrans({"0": "O", "8": "B", "1": "I", "5": "S", "2": "Z", "6": "G"})


def _digito_control(texto):
    pesos, total = (7, 3, 1), 0
    for i, c in enumerate(texto):
        valor = 0 if c == "<" else int(c) if c.isdigit() else ord(c) - 55
        total += valor * pesos[i % 3]
    return str(total % 10)


def _limpiar(token):
    t = token.upper().replace("«", "<").replace("‹", "<").replace("(", "<").replace("K<", "<<")
    return re.sub(r"[^A-Z0-9<]", "", t)


def _ajustar(linea):
    """Lleva una línea a 30 caracteres recortando o completando el relleno '<' del final."""
    if len(linea) > 30:
        sobrante = len(linea) - 30
        # Quitar '<' sobrantes de la racha más larga (el OCR suele duplicar el relleno).
        rachas = sorted(re.finditer(r"<{2,}", linea), key=lambda m: -len(m.group(0)))
        if rachas and len(rachas[0].group(0)) > sobrante:
            m = rachas[0]
            linea = linea[:m.start()] + "<" * (len(m.group(0)) - sobrante) + linea[m.end():]
        else:
            linea = linea[:30]
    return linea.ljust(30, "<")


def _fecha(aammdd, futuro=False):
    try:
        aa, mm, dd = int(aammdd[:2]), int(aammdd[2:4]), int(aammdd[4:6])
        hoy = date.today().year % 100
        siglo = 2000 if (futuro or aa <= hoy) else 1900
        return date(siglo + aa, mm, dd).strftime("%d/%m/%Y")
    except ValueError:
        return ""


def _linea2(token):
    """Línea 2: AAMMDD c S AAMMDD c NAC opcional c."""
    t = _ajustar(token)
    numeros = t[0:7].translate(_A_DIGITO) + t[7].replace("N", "M") + t[8:15].translate(_A_DIGITO)
    nacionalidad = t[15:18].translate(_A_LETRA)
    return numeros + nacionalidad + t[18:29] + t[29:30].translate(_A_DIGITO)


def _linea1(token):
    """Línea 1: tipo(2) país(3) número(9) c opcional(15). El OCR lee la 'I' inicial como '1' o 'L'."""
    t = _ajustar(token)
    return "I" + t[1].replace("1", "<") + t[2:5].translate(_A_LETRA) + t[5:14] + t[14].translate(_A_DIGITO) + t[15:30]


def leer_mrz(texto):
    """Campos de la MRZ si las 3 líneas aparecen y sus dígitos de control cuadran; si no, None."""
    tokens = [_limpiar(t) for t in re.split(r"\s+", texto or "") if t.count("<") >= 2 or re.match(r"\d{7}[MFN<]\d{7}", _limpiar(t))]
    linea2 = next((t for t in tokens if re.match(r"[0-9OQDBILZSG]{7}[MFN<][0-9OQDBILZSG]{7}", t)), None)
    linea1 = next((t for t in tokens if re.match(r"[I1L][<A-Z0-9][A-Z0-9]{3}[A-Z0-9<]{9}", t) and re.search(r"\d{4}", t) and t is not linea2), None)
    if not linea1 or not linea2:
        return None
    nombres_token = next((t for t in tokens if t not in (linea1, linea2) and "<<" in t and re.match(r"[A-Z]{2}", t)), "")
    l1, l2 = _linea1(linea1), _linea2(linea2)
    numero, c_numero = l1[5:14], l1[14]
    nacimiento, c_nacimiento = l2[0:6], l2[6]
    vencimiento, c_vencimiento = l2[8:14], l2[14]
    compuesto = l1[5:30] + l2[0:7] + l2[8:15] + l2[18:29]
    controles = {
        "numero": _digito_control(numero) == c_numero,
        "nacimiento": _digito_control(nacimiento) == c_nacimiento,
        "vencimiento": _digito_control(vencimiento) == c_vencimiento,
        "compuesto": _digito_control(compuesto) == l2[29],
    }
    if not all(controles.values()):
        return {"valida": False, "controles": controles, "lineas": [l1, l2]}
    apellidos, _, nombres = _ajustar(nombres_token).partition("<<")
    apellidos = " ".join(apellidos.split("<")).strip()
    resto, grupos = separar_apellidos(apellidos, maximo=1)
    nombres = " ".join(p for p in nombres.split("<") if p and not re.fullmatch(r"[A-Z]", p))
    return {
        "valida": True,
        "lineas": [l1, l2, _ajustar(nombres_token)],
        "pais": l1[2:5],
        "ci": numero.replace("<", ""),
        "fecha_nacimiento": _fecha(nacimiento),
        "sexo": {"M": "MASCULINO", "F": "FEMENINO"}.get(l2[7], ""),
        "fecha_vencimiento": _fecha(vencimiento, futuro=True),
        "nacionalidad": l2[15:18],
        "apellido_paterno": (resto or grupos[0]) if grupos else "",
        "apellido_materno": grupos[0] if resto else "",
        "apellidos": apellidos,
        "nombres": nombres,
    }
