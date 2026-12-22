"""Separación heurística de nombres y apellidos del OCR."""

from inferencia.texto import plano


_PARTICULAS = (
    ("DE", "LA"), ("DE", "LAS"), ("DE", "LOS"), ("DE", "LE"),
    ("VAN", "DE"), ("VAN", "DEN"), ("VAN", "DER"), ("VON", "DER"),
    ("DA",), ("DAS",), ("DE",), ("DEL",), ("DI",), ("DO",), ("DOS",),
    ("DU",), ("LA",), ("LE",), ("SAN",), ("SANTA",), ("VAN",), ("VON",),
)


def separar_apellidos(texto, reservar=0, maximo=2):
    """Devuelve las palabras restantes y los apellidos, conservando sus partículas."""
    palabras = texto.split()
    normalizadas = [plano(palabra) for palabra in palabras]
    fin = len(palabras)
    apellidos = []
    while fin > reservar and len(apellidos) < maximo:
        inicio = fin - 1
        for particula in _PARTICULAS:
            prefijo = inicio - len(particula)
            if prefijo >= reservar and tuple(normalizadas[prefijo:inicio]) == particula:
                inicio = prefijo
                break
        apellidos.append(" ".join(palabras[inicio:fin]))
        fin = inicio
    return " ".join(palabras[:fin]), list(reversed(apellidos))


def campos_nombre(nombre):
    nombres, apellidos = separar_apellidos(nombre, reservar=1)
    return {"nombres": nombres, "apellidos": " ".join(apellidos),
            "apellido_paterno": apellidos[0] if apellidos else "",
            "apellido_materno": apellidos[1] if len(apellidos) > 1 else ""}
