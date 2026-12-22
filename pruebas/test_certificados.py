import unittest

from inferencia import valores
from rutas import _resultado_titulo


class TestCertificados(unittest.TestCase):
    def leer(self, texto):
        respuesta = _resultado_titulo([texto])
        return respuesta["categoria"], valores(respuesta["campos"])

    def test_curso_reconoce_organizador_desconocido_y_periodo(self):
        categoria, campos = self.leer("""
        Centro de Estudios del Atlántico
        Certifica que:
        Laura Núñez Vidal
        aprobó en curso en línea
        Herramientas para la investigación
        que abarcó 42 horas académicas, realizado desde el
        19 de junio al 11 de septiembre de 2024.
        Madrid, 27 de septiembre de 2024
        """)
        self.assertEqual(categoria, "curso")
        self.assertEqual(campos["nombre_titulo"], "HERRAMIENTAS PARA LA INVESTIGACION")
        self.assertEqual(campos["centro_formacion"], "CENTRO DE ESTUDIOS DEL ATLANTICO")
        self.assertEqual(campos["nombre_persona"], "LAURA NUNEZ VIDAL")
        self.assertEqual(campos["duracion_horas"], "42")
        self.assertEqual((campos["fecha_inicio"], campos["fecha_fin"]), ("19/06/2024", "11/09/2024"))
        self.assertEqual(campos["fecha_emision"], "27/09/2024")

    def test_seminario_con_emisor_rotulado_y_sin_fecha_de_emision(self):
        categoria, campos = self.leer("""
        Constancia de participación
        Por cuanto, Diego Pérez Lara,
        asistió al seminario «Comunicación en equipos»
        Organizado por: Red Horizonte Digital
        Del 8 al 10 de mayo de 2025, con una duración de 12,5 horas reloj.
        """)
        self.assertEqual(categoria, "curso")
        self.assertEqual(campos["centro_formacion"], "RED HORIZONTE DIGITAL")
        self.assertEqual(campos["nombre_titulo"], "COMUNICACION EN EQUIPOS")
        self.assertEqual(campos["duracion_horas"], "12.5")
        self.assertEqual(campos["fecha_inicio"], "08/05/2025")
        self.assertEqual(campos["fecha_emision"], "")

    def test_horas_con_miles_y_decimales(self):
        for leido, esperado in (("1.200", "1200"), ("40,00", "40"), ("12,5", "12.5"), ("120", "120")):
            _, campos = self.leer("Certifica que:\nAna Pérez Soto\naprobó el curso de Redes\n"
                                  "con una duración de %s horas" % leido)
            self.assertEqual(campos["duracion_horas"], esperado)

    def test_rechaza_encabezados_como_nombres(self):
        categoria, campos = self.leer("""
        ESTUDIOS UNIVERSITARIOS
        HORAS RELOJ
        CERTIFICADO
        CURSO: Primeros auxilios
        18 horas reloj.
        """)
        self.assertEqual(categoria, "curso")
        self.assertEqual(campos["nombre_persona"], "")

    def test_certificado_de_idioma(self):
        categoria, campos = self.leer("""
        Academia Nueva Lengua
        Certificado de dominio de idioma
        Certifica que: María Gómez Vega
        Idioma: Portugués
        Nivel: B2
        """)
        self.assertEqual(categoria, "idioma")
        self.assertEqual((campos["idioma"], campos["nivel"]), ("PORTUGUES", "B2"))

    def test_constancia_de_experiencia(self):
        categoria, campos = self.leer("""
        Constancia de experiencia docente
        Institución: Escuela Sierra Verde
        Certifica que: Rafael Soto Luna
        se desempeñó como Docente de Matemática desde el 01/02/2020 hasta el 12/12/2024.
        Asignatura: Álgebra
        """)
        self.assertEqual(categoria, "experiencia")
        self.assertEqual(campos["institucion"], "ESCUELA SIERRA VERDE")
        self.assertEqual(campos["cargo"], "DOCENTE DE MATEMATICA")
        self.assertEqual(campos["asignatura"], "ALGEBRA")
        self.assertEqual(campos["fecha_fin"], "12/12/2024")
