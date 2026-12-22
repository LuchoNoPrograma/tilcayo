"""Pruebas de las inferencias con casos sintéticos (sin datos personales). Corren sin OCR ni servicio:

    .venv/bin/python pruebas/test_inferencia.py

Cada caso nuevo que aparezca en un documento real se agrega aquí, con texto inventado que lo reproduzca.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inferencia.fechas import extraer_fecha, fecha_de_valor  # noqa: E402
from inferencia.lugares import departamento_en_texto, departamento_por_sigla, lugar_por_partes, pais_cercano  # noqa: E402
from inferencia.numeros import leer_anio_ocr  # noqa: E402
from inferencia.texto import normalizar  # noqa: E402
from lectores.carnet import extraer_carnet  # noqa: E402
from lectores.comun import corregir_rotulos  # noqa: E402
from lectores.titulo import extraer_campos  # noqa: E402

fallas = []


def caso(nombre, obtenido, esperado):
    if obtenido != esperado:
        fallas.append("%s: se obtuvo %r, se esperaba %r" % (nombre, obtenido, esperado))


# Años en letras con errores de OCR; None = no adivinar.
ANIOS = {
    "DES MIF VENTICINGO": 2025, "DOS MIL VEINTICINCO": 2025, "DosmilVeinticuatro": 2024, "DOS MIL VEINTI": None,
    "MIL NOVECIENTOS NOVENTA Y OCHO": 1998, "MIL NOVESIENTOS NOVENTA Y OCHO": 1998, "DOS MIL TRECE": 2013,
    "DOS MIL TRESE": None, "DES MIL VENTICINCO": 2025, "DOS MIF VEINTIDOS": 2022, "DOZ MIL DIECIOCHO": 2018,
    "MIL NOVESIENTOS OCHENTA": 1980, "DOS MIL DIEZ": 2010, "LOS MIL VEINTE": 2020, "2025": 2025, "DOS MIL": 2000,
    "DOS MIL VEINTICINCO MSO": 2025,
}
for texto, esperado in ANIOS.items():
    caso("año " + texto, leer_anio_ocr(normalizar(texto))[0], esperado)

# Fechas de emisión: valor, literal e interpretación.
FECHAS = [
    ("A LOS 29DIAS DEL MES DE JULIO DEL ANO DES MIF VENTICINGO\nMSO. FRAGIX", "29/07/2025",
     "29 DIAS DEL MES DE JULIO DEL ANO DES MIF VENTICINGO", "29 · JULIO = 07 · DES MIF VENTICINGO = 2025", True),
    ("A LOS VEINTINUEVE DIAS DEL MES DE JULIO DEL ANO DOS MIL VEINTICINCO", "29/07/2025",
     "VEINTINUEVE DIAS DEL MES DE JULIO DEL ANO DOS MIL VEINTICINCO",
     "VEINTINUEVE = 29 · JULIO = 07 · DOS MIL VEINTICINCO = 2025", False),
    ("COBIJA, 5 DE ABRIL DE 2013", "05/04/2013", "5 DE ABRIL DE 2013", "", False),
    ("A LOS: 26 DIAS DEL MES NOVIEMBRE DE 20 24", "26/11/2024", "A LOS: 26 DIAS DEL MES NOVIEMBRE DE 20 24",
     "26 · NOVIEMBRE = 11 · 20 24 = 2024", False),
    ("EMITIDO EN LA CIUDAD DE COBIJA\nA LOS 06\nDIAS DEL MES DE DICIEMBRE DE 2019", "06/12/2019",
     "A LOS 06 DIAS DEL MES DE DICIEMBRE DE 2019", "", False),
    ("NACIDO EL 25 DE FEBRERO DE 2000", "", "", "", False),
]
for texto, valor, literal, interpretacion, corregido in FECHAS:
    fecha, _ = extraer_fecha(normalizar(texto))
    caso("fecha " + texto[:30], (fecha.valor, fecha.literal, fecha.interpretacion, fecha.corregido),
         (valor, literal, interpretacion, corregido))
caso("fecha rotulada con mes deformado", (fecha_de_valor("24 E NOYEMBRE DE 2031").valor,
     fecha_de_valor("24 E NOYEMBRE DE 2031").interpretacion), ("24/11/2031", "24 · NOYEMBRE = 11 · 2031"))
caso("fecha rotulada sin nada que explicar", fecha_de_valor("EL 28 DE JUNIO DE 2023").interpretacion, "")

# Departamentos.
caso("sigla PD", departamento_por_sigla("PD").valor, "PANDO")
caso("sigla desconocida", departamento_por_sigla("XX").valor, "")
for texto, esperado in [("COBIJA PANDP", "PANDO"), ("COCHABAMBA-CHAPARE- QUINTANILLA", "COCHABAMBA"),
                        ("LA CIUDAD DE ELALTO", "LA PAZ"), ("SANTA CRUZ DE LA SIERRA", "SANTA CRUZ"),
                        ("TRINIDAD", "BENI"), ("SUCRE", "CHUQUISACA"), ("BRASIL", ""), ("", "")]:
    caso("departamento de " + texto, departamento_en_texto(texto, "prueba").valor, esperado)
partes = lugar_por_partes("COCHABAMBA-AYOPAYA-COCAPATA")
caso("lugar por partes", (partes["departamento"].valor, partes["provincia"], partes["localidad"],
                          "lugar" in partes), ("COCHABAMBA", "AYOPAYA", "COCAPATA", False))
partes = lugar_por_partes("PANDP - NICOLAS SUAREZ - COBIJA")
caso("lugar por partes con OCR", (partes["departamento"].valor, partes["provincia"], partes["lugar"].interpretacion),
     ("PANDO", "NICOLAS SUAREZ", "PANDP (PANDO) = departamento · NICOLAS SUAREZ = provincia · COBIJA = localidad"))
caso("lugar sin guiones", lugar_por_partes("SANTA CRUZ")["departamento"].valor, "SANTA CRUZ")
caso("lugar extranjero", lugar_por_partes("SAO PAULO - BRASIL")["departamento"].valor, "")
caso("país BRASIE", pais_cercano("BRASIE").valor, "BRASIL")
caso("país sin parecido", pais_cercano("ATLANTIDA"), "ATLANTIDA")

# Rótulos deformados y prefijos que no se tocan.
caso("rótulo DAMICILIO", corregir_rotulos("DAMICILIO S/N CALLE 1"), "DOMICILIO S/N CALLE 1")
caso("rótulo APELLIDO PATERNO", corregir_rotulos("APELLIDO PATERNO: PEREZ"), "APELLIDO PATERNO: PEREZ")
caso("rótulo PROVINCIAL", corregir_rotulos("PROVINCIAL NORTE"), "PROVINCIAL NORTE")

# Carnet sin MRZ (formato 'BIO'): el nombre va en el renglón siguiente a 'A:' con basura delante.
carnet = extraer_carnet("EL SERVICIO GENERAL DE IDENTIFICACION PERSONAL\nCERTIFICA: QUE LA FIRMA\n"
                        "e impresion pertenece\n1234567\naa A:\nJUAN PEREZ MAMANI\nNacido el 1 de Enero de 2000\n"
                        "En\nPANDO-NICOLAS SUAREZ-COBIJA\nDamicilio CALLE 1, COBIJA")
caso("carnet nombre", carnet["nombre_persona"], "JUAN PEREZ MAMANI")
caso("carnet domicilio como direccion", carnet["direccion"], "CALLE 1, COBIJA")
caso("carnet direccion sin domicilio", extraer_carnet("DIRECCION: CALLE 2, COBIJA")["direccion"], "CALLE 2, COBIJA")
caso("carnet domicilio en dos lineas", extraer_carnet(
    "DOMICILIO: AV. DEL LAGO N°24\nPROFESION: DOCENTE\n"
    "DOMICILIO:\nAV. DEL LAGO N°24\nESQ. CALLE LAS FLORES\nPROFESION: DOCENTE"
)["direccion"], "AV. DEL LAGO N°24 ESQ. CALLE LAS FLORES")
caso("carnet departamento de nacimiento", carnet["departamento_nacimiento"].valor, "PANDO")
caso("carnet provincia y localidad", (carnet["provincia_nacimiento"], carnet["localidad_nacimiento"]),
     ("NICOLAS SUAREZ", "COBIJA"))

# Título: departamento por el lugar de emisión y, si no hay, por la universidad.
titulo = extraer_campos("UNIVERSIDAD AMAZONICA DE PANDO\nLICENCIADO EN DERECHO\nA FAVOR DE:\nJUAN PEREZ MAMANI\n"
                        "en Cobija Pando a los 5 dias del mes de abril de 2013")
caso("título departamento", (titulo["departamento"].valor, titulo["departamento"].fuente), ("PANDO", "lugar de emisión"))
titulo = extraer_campos("UNIVERSIDAD MAYOR DE SAN SIMON\nLICENCIADO EN DERECHO\nA FAVOR DE:\nJUAN PEREZ MAMANI")
caso("título departamento por universidad", (titulo["departamento"].valor, titulo["departamento"].fuente),
     ("COCHABAMBA", "universidad (sede única)"))

from inferencia import detalles, valores  # noqa: E402
# Certificado de nacimiento R-62 (datos inventados): el OCR entrega los datos antes de sus rótulos.
from lectores.nacimiento import extraer_nacimiento  # noqa: E402
R62 = """CERTIFICADO DE NACIMIENTO
02031
4/88--2/90
17
240
Certifico que en la Oficialía No.
Libro No.
Partida No.
Folio No.
Pandp
Nicolas Suarez
Cobija
Del Departamento
Provincia
Localidad
3
marzo
1990
Con fecha de partida: Día
Mes
Año
Se halla inscrita el nacimiento de:
<< ANA MARIA QUISPE ROCA >>
NOMBRES Y APELLIDOS DE LA INSCRITA
Beni
Vaca Diez
Riberalta
LUGAR DE NACIMIENTO:
Departamento
Provincia
Localidad
NACIONALIDAD: Boliviana
21
enero
1990
Femenino
veintiuno de enero de mil novecientos noventa
FECHA DE NACIMIENTO:
SEXO:
<< JUAN QUISPE MAMANI >>
NOMBRES Y APELLIDOS DEL PADRE
<< ROSA ROCA PEREZ >>
NOMBRES Y APELLIDOS DE LA MADRE
LUGAR Y FECHA
Cobija
DE EMISION
X9AB12
DIA
5
MES
AÑO
abril
2024
Form. R-62"""
nac = valores(extraer_nacimiento(R62))
caso("R-62 nombres", (nac["nombre_persona"], nac["nombres"], nac["apellido_paterno"], nac["apellido_materno"],
                      nac["nombre_padre"], nac["nombre_madre"]),
     ("ANA MARIA QUISPE ROCA", "ANA MARIA", "QUISPE", "ROCA", "JUAN QUISPE MAMANI", "ROSA ROCA PEREZ"))
caso("R-62 registro", (nac["oficialia"], nac["libro"], nac["partida"], nac["folio"], nac["departamento"],
                       nac["provincia"], nac["localidad"], nac["fecha_inscripcion"]),
     ("02031", "4/88--2/90", "17", "240", "PANDO", "NICOLAS SUAREZ", "COBIJA", "03/03/1990"))
caso("R-62 nacimiento", (nac["fecha_nacimiento"], nac["sexo"], nac["nacionalidad"], nac["departamento_nacimiento"],
                         nac["provincia_nacimiento"], nac["localidad_nacimiento"]),
     ("21/01/1990", "FEMENINO", "BOLIVIANA", "BENI", "VACA DIEZ", "RIBERALTA"))
caso("R-62 emisión", (nac["fecha_emision"], nac["lugar_emision"]), ("05/04/2024", "COBIJA"))
otra = valores(extraer_nacimiento(R62.replace("veintiuno de enero", "veintidos de enero")))
caso("R-62 letras distintas de cifras", otra["fecha_nacimiento"], "21/01/1990")
caso("R-62 letras distintas avisa", detalles(extraer_nacimiento(R62.replace("veintiuno de enero", "veintidos de enero")))
     ["fecha_nacimiento"]["nota"], "En letras dice 22/01/1990; verificar")
falta = valores(extraer_nacimiento(R62.replace("17\n240\n", "240\n")))
caso("R-62 con un número de menos no adivina", (falta["oficialia"], falta["libro"], falta["partida"], falta["folio"]),
     ("", "", "", ""))
sin_padre = valores(extraer_nacimiento(R62.replace("<< JUAN QUISPE MAMANI >>", "<< JUAN CONDORI MAMANI >>")))
caso("R-62 apellidos sin coincidencia no se separan", (sin_padre["nombres"], sin_padre["apellido_paterno"]), ("", ""))

# Títulos: fórmulas reales de diplomados y CV escaneados (datos inventados).
from lectores.titulo import agrupar_titulos, extraer_campos  # noqa: E402
import rutas  # noqa: E402
dip = valores(extraer_campos("""UNIVERSIDAD AUTONOMA DEL BENI
Certifica que:
Ana Maria Rojas Paz
Ha cumplido con todos los requisitos exigidos, para la obtencion del nivel de:
DIPLOMADO EN
AUDITORIA MEDICA
Realizado en la Ciudad de Cochabamba, con una carga horaria de 240 horas.
Es dado en la ciudad de la Santisima Trinidad, a los catorce dias del mes de marzo del ano dos mil veinte y dos."""))
caso("título: lugar de emisión, no de realización", dip["departamento"], "BENI")
caso("título: fecha en letras", dip["fecha_emision"], "14/03/2022")
uap = valores(extraer_campos("""UNIVERSIDAD AMAZONICA DE PANDO
Es dado en la Ciudad de Cobija, a los 03 dias del mes
Marzo del dos mil Nueve"""))
caso("título: 'del mes Marzo' sin 'de'", uap["fecha_emision"], "03/03/2009")
tutor = valores(extraer_campos("Se otorga el presente\nDIPLOMA\npor haber aprobado los 10 modulos del Diplomado Docente Tutor"))
caso("título: diplomado sin 'en'", tutor["nombre_titulo"], "DIPLOMADO DOCENTE TUTOR")
firmas = valores(extraer_campos("""Se otorga el presente DIPLOMADO EN GESTION
-Guiarlos a tomar buenas decisiones.
Daisy Alejandra Munoz Perez
Directora Ejecutiva de la Fundacion"""))
caso("título: ni viñetas ni firmas como nombre", firmas["nombre_persona"], "")
caso("título: '(A)' de señor(a)", valores(extraer_campos("Otorgado a la senor (a)\n(A) Juan Perez Lopez\nDIPLOMADO EN SALUD"))["nombre_persona"],
     "JUAN PEREZ LOPEZ")
titulos = [{"campos": {"nombre_persona": n}, "campos_pendientes": [] if n else ["nombre_persona"],
            "advertencias": []} for n in ["ANA MARIA ROJAS PAZ", "ANA MARIA ROJAS PAZ", "ANA MARLA R0JAS PAS", "", "PEDRO GIL"]]
rutas._nombre_del_archivo(titulos)
caso("varios títulos: nombre común", [rutas.valor(t["campos"]["nombre_persona"]) for t in titulos],
     ["ANA MARIA ROJAS PAZ"] * 4 + ["PEDRO GIL"])
caso("varios títulos: completado se marca", titulos[3]["campos"]["nombre_persona"].corregido, True)
paginas = ["UNIVERSIDAD X\nCertifica que:\nAna Rojas Paz\nDIPLOMADO EN SALUD PUBLICA",
           "Registrado Fs. No. 12 del Libro 3",
           "Se otorga el presente\nDIPLOMA\nmodulos del Diplomado Docente Tutor"]
caso("agrupar: diploma sin nombre legible abre un título", agrupar_titulos(paginas), [[0, 1], [2]])

# Universidades entre comillas, femenino 'Contadora Pública' y provisión nacional aclarada en reverso.
uajms = valores(extraer_campos('Universidad Autónoma "Juan Misael Saracho"\nCertifica a Maria Paz\nTITULO EN PROVISION NACIONAL\nCONTADORA PUBLICA AUTORIZADA'))
caso("título: universidad entre comillas (UAJMS)", uajms["centro_formacion"], "UNIVERSIDAD AUTONOMA JUAN MISAEL SARACHO")
caso("título: contadora pública -> licenciatura", uajms["nivel"], "LICENCIATURA")
unsxx = valores(extraer_campos('UNIVERSIDAD NACIONAL "SIGLO XX"\nOtorga a Carlos Soliz\nMAGISTER EN INVESTIGACION CIENTIFICA'))
caso("título: universidad entre comillas (UNSXX)", unsxx["centro_formacion"], "UNIVERSIDAD NACIONAL SIGLO XX")
uto_2p = rutas._resultado_titulo([
    "Rector de la Universidad Tecnica de Oruro\nOtorga a Luis Perez\nel Titulo de\nINGENIERO ELECTRICO",
    "UNIVERSIDAD TECNICA DE ORURO REGISTRO DE TITULOS PROFESIONALES\nEN PROVISION NACIONAL\nTitulo No. I-29/89",
])
caso("título: provisión nacional en reverso prevalece sobre fallback", uto_2p["campos"]["tipo"], "TITULO EN PROVISION NACIONAL")
esp_uajms = valores(extraer_campos('UNIVERSIDAD AUTONOMA "JUAN MISAEL SARACHO"\nESPECIALISTA en: Docencia Universitaria e Investigación Educativa\nA:\nMaria Paz\nPortador del Grado de\nLicenciada en Contaduría Pública'))
caso("título: especialidad con 'en:' (UAJMS)", (esp_uajms["nivel"], esp_uajms["nombre_titulo"]),
     ("ESPECIALIDAD", "ESPECIALISTA EN DOCENCIA UNIVERSITARIA E INVESTIGACION EDUCATIVA"))
mae_uajms = valores(extraer_campos('UNIVERSIDAD AUTONOMA "JUAN MISAEL SARACHO"\nMASTER en: Auditoría y Control de Gestión\nA:\nMaria Paz'))
caso("título: maestría con 'en:' (UAJMS)", (mae_uajms["nivel"], mae_uajms["nombre_titulo"]),
     ("MAESTRIA", "MASTER EN AUDITORIA Y CONTROL DE GESTION"))

from lectores.carnet import _sexo  # noqa: E402
caso("carnet: sexo", [_sexo(x) for x in ("FEMENINO", "F", "MASCULINO/M", "T", "")], ["FEMENINO", "FEMENINO", "MASCULINO", "", ""])

# Los mismos apellidos se conservan en carnets sin rótulos y títulos.
for nombre, esperado in (
    ("Mario Andrés Flores Mamani", ("MARIO ANDRES", "FLORES", "MAMANI")),
    ("Ana da Silva", ("ANA", "DA SILVA", "")),
    ("Ana Paula da Silva dos Santos", ("ANA PAULA", "DA SILVA", "DOS SANTOS")),
    ("Luis Miguel de la Cruz del Río", ("LUIS MIGUEL", "DE LA CRUZ", "DEL RIO")),
    ("Ana María Isabel de los Ríos van der Meer", ("ANA MARIA ISABEL", "DE LOS RIOS", "VAN DER MEER")),
):
    for campos in (extraer_carnet("CEDULA DE IDENTIDAD\nA: " + nombre),
                   extraer_campos("LICENCIADO EN DERECHO\nA FAVOR DE:\n" + nombre)):
        caso("separación de apellidos compuestos",
             tuple(campos[k] for k in ("nombres", "apellido_paterno", "apellido_materno")), esperado)

rotulado = extraer_carnet("NOMBRES: ANA PAULA\nAPELLIDOS: DA SILVA")
caso("carnet: conserva rótulo de nombres",
     (rotulado["nombres"], rotulado["apellido_paterno"], rotulado["apellido_materno"]),
     ("ANA PAULA", "DA SILVA", ""))

import struct  # noqa: E402
from motor import elegir_nucleos, leer_cpu_sets  # noqa: E402


def cpu_sets_falsos(nucleos):
    """Registros SYSTEM_CPU_SET_INFORMATION de 32 bytes, ids desde 256 como los da Windows. `nucleos` =
    [(núcleo físico, clase)] por hilo lógico."""
    return b"".join(struct.pack("<IIIHBBBBBBIQ", 32, 0, 256 + i, 0, i, n, 0, 0, c, 0, 0, 0)
                    for i, (n, c) in enumerate(nucleos))


i7_12700 = leer_cpu_sets(cpu_sets_falsos([(i // 2, 1) for i in range(16)] + [(8 + i, 0) for i in range(4)]))
caso("windows: lee los cpu sets", (len(i7_12700), i7_12700[0], i7_12700[-1]), (20, (256, (0, 0), 1), (275, (0, 11), 0)))
caso("windows: intel 8 P con HT usa los P", elegir_nucleos(i7_12700, 8), list(range(256, 272)))
caso("windows: ryzen de escritorio no se toca", elegir_nucleos(leer_cpu_sets(cpu_sets_falsos([(i // 2, 0) for i in range(16)])), 8), [])
laptop = [(i, i // 2, 1) for i in range(8)] + [(8 + i, 4 + i, 0) for i in range(8)]   # 4 P con HT + 8 E
caso("windows: 4 P con HT no alcanzan para 8 hilos", elegir_nucleos(laptop, 8), [])
caso("windows: registro truncado no se lee", leer_cpu_sets(cpu_sets_falsos([(0, 1)])[:20]), [])

if fallas:
    print("\n".join(fallas))
    print("%d fallas" % len(fallas))
    sys.exit(1)
print("Todas las pruebas pasaron")
