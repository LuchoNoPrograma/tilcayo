"""Grados académicos y tipos de documento de los títulos bolivianos (patrones sobre texto normalizado)."""

# Grado académico -> frase que lo introduce en el título
GRADOS = [
    ("DOCTORADO", r"DOCTOR[A]?\s+EN:?\s+"),
    ("MAESTRIA", r"(?:MAGISTER|MAGISTRA|MASTER|MAESTRIA)\s+(?:EN:?\s+)?"),
    ("ESPECIALIDAD", r"(?:ESPECIALISTA|ESPECIALIDAD|ESPECIALIZACION)\s+EN:?\s+"),
    ("DIPLOMADO", r"DIPLOMADO\s+EN:?\s+"),
    ("DIPLOMADO", r"(?<=\bDEL )DIPLOMADO[ \t]+(?!EN\b)(?=[A-Z]+[ \t]+[A-Z])"),  # 'módulos del Diplomado Docente Tutor'

    ("LICENCIATURA", r"LICENCIAD[OA]\s+EN\s+|LICENCIATURA\s+EN\s+"),
    ("LICENCIATURA", r"INGENIER[OA]\s+(?:EN\s+)?"),
    ("LICENCIATURA", r"ARQUITECT[OA]\b|ABOGAD[OA]\b|MEDICO\s+CIRUJANO\b|CIRUJANO\s+DENTISTA\b|CONTADOR[A]?\s+PUBLIC[OA]\b|AUDITOR[A]?\b"),
    ("BACHILLER TECNICO", r"BACHILLER\s+(?:HUMANISTICO\s*[-–—]?\s*(?:Y\s+)?|HUMANIDADES\s*[-–—]\s*)?TECNIC[OA]\b(?:\s+EN\s+)?"),
    ("TECNICO SUPERIOR", r"TECNICO\s+SUPERIOR\s+(?:EN\s+)?"),
    ("TECNICO MEDIO", r"TECNICO\s+MEDIO\s+(?:EN\s+)?"),
    ("BACHILLER", r"BACHILLER(?:\s+EN\s+|\s+|$)"),
]

TIPOS_DOCUMENTO = [
    r"TITULO\s+EN\s+PROVISION\s+NACIONAL",
    r"TITULO\s+PROFESIONAL",
    r"TITULO\s+DE\s+BACHILLER",
    r"DIPLOMA\s+ACADEMICO",
    r"DIPLOMA\s+DE\s+BACHILLER",
    r"CERTIFICADO\s+DE\s+EGRESO",
    r"DIPLOMADO(?!\s*\(A\))",  # 'ha sido diplomado(a) en la Universidad' (UMSS) no es el tipo
    r"CERTIFICADO",
]

# Niveles por categoría (clasificación del documento)
NIVELES_POSGRADO = {"DIPLOMADO", "ESPECIALIDAD", "MAESTRIA", "DOCTORADO"}
NIVELES_PREGRADO = {"LICENCIATURA", "TECNICO SUPERIOR", "TECNICO MEDIO"}
