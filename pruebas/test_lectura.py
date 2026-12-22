from io import BytesIO
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np

import lectura
import motor
from lectores.word import W
from rutas import leer_auto, leer_carnet


class TestLectura(unittest.TestCase):
    def test_docx_usa_encabezado_y_lee_tabla(self):
        buffer = BytesIO()
        ns = W[1:-1]
        with ZipFile(buffer, "w") as archivo:
            archivo.writestr("word/header1.xml", f"""
                <w:hdr xmlns:w="{ns}"><w:p><w:r><w:t>Hoja de vida</w:t></w:r></w:p></w:hdr>
            """)
            archivo.writestr("word/document.xml", f"""
                <w:document xmlns:w="{ns}"><w:body><w:tbl><w:tr><w:tc>
                <w:p><w:r><w:t>Formación académica</w:t></w:r></w:p>
                </w:tc></w:tr></w:tbl></w:body></w:document>
            """)
        respuesta = leer_auto("formulario.docx", buffer.getvalue())
        self.assertEqual(respuesta["ruta_detectada"], "administrativo")
        self.assertEqual(respuesta["texto"], "Hoja de vida\nFormación académica")
        self.assertEqual(respuesta["campos"], {})

    def test_carnet_repite_la_direccion_en_domicilio(self):
        with patch("lectura.leer_crudo", return_value=(
                [({"texto": "CEDULA DE IDENTIDAD\nDOMICILIO: CALLE 1, COBIJA", "pares": []}, "")], None)):
            campos = leer_carnet("ci.png", b"imagen")["campos"]
        self.assertEqual(campos["direccion"], "CALLE 1, COBIJA")
        self.assertEqual(campos["domicilio"], campos["direccion"])

    def test_pdf_conserva_texto_cuando_ocr_lee_menos(self):
        embebido = "Registro de beneficiario"
        with patch("lectura.leer_crudo", return_value=([({"texto": "Registro"}, embebido)], 1)):
            texto, detalle = lectura.leer_texto(b"%PDF-")
        self.assertEqual(texto, embebido)
        self.assertTrue(detalle["paginas"][0]["texto_embebido"])

    def test_ocr_reintenta_pagina_entera_si_no_encuentra_regiones(self):
        imagen = np.zeros((32, 32, 3), dtype=np.uint8)
        texto = "Certificado de formación docente"
        with (
            patch.object(motor, "iniciar"),
            patch.object(motor, "_detectar", return_value=[]),
            patch.object(motor, "_orientacion", return_value=0),
            patch.object(motor, "_lectura_rapida", return_value=(texto, [], [])),
        ):
            self.assertEqual(motor.leer_imagen(imagen)["texto"], texto)
