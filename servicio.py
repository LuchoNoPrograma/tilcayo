"""Tilcayo: servicio local de OCR para títulos, carnets y certificados de nacimiento (solo HTTP).

    GET  /salud
    POST /ocr?nombre=titulo.pdf                         -> títulos (compatibilidad)
    POST /ocr/titulo?nombre=titulo.pdf
    POST /ocr/carnet?nombre=ci.jpg
    POST /ocr/certificado-nacimiento?nombre=certificado.pdf
    POST /ocr/auto?nombre=documento.pdf                 -> detecta el tipo y usa el lector que corresponde
         cuerpo = bytes del archivo (PDF o imagen)
         <- {"ok": true, "texto": "...", "campos": {...}, "inferencias": {...}, ...}

Capas: servicio.py (HTTP) -> rutas.py (una función por ruta) -> lectura.py (OCR en un pool de procesos, motor.py)
y lectores/ (campos por tipo de documento) -> inferencia/ (fechas, números, lugares, instituciones, MRZ)
-> catalogos/ (datos puros). Ver README.md.

Variables de entorno:
    TILCAYO_HOST (127.0.0.1)  TILCAYO_PORT (8766)  TILCAYO_API_KEY ()  -> exige X-Api-Key si se define
    TILCAYO_PROCESOS (2)      TILCAYO_HILOS (4, por proceso)          TILCAYO_TIEMPO_LIMITE (60 s por página)
    TILCAYO_NUCLEOS (auto = en Windows con procesador híbrido, solo los núcleos rápidos; todos)
    TILCAYO_MAX_PAGINAS (30)  TILCAYO_GEMINI_KEY ()  TILCAYO_GEMINI_MODELOS (gemini-3.5-flash-lite,gemini-3.1-flash-lite)
"""
import json
import logging
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import motor
import respaldo_ia
from lectura import PROCESOS, TIEMPO_LIMITE, iniciar_pool
from rutas import LECTORES

HOST = os.environ.get("TILCAYO_HOST", "127.0.0.1")
PORT = int(os.environ.get("TILCAYO_PORT", "8766"))
API_KEY = os.environ.get("TILCAYO_API_KEY", "")
MAX_BYTES = 20 * 1024 * 1024
EXTENSIONES = {".docx", ".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("tilcayo")


class Manejador(BaseHTTPRequestHandler):
    def _responder(self, codigo, cuerpo):
        datos = json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def do_GET(self):
        if urlparse(self.path).path == "/salud":
            self._responder(200, {"ok": True, "motor": "tilcayo", "procesos": PROCESOS, "hilos": motor.HILOS,
                                  "nucleos": os.cpu_count(), "ia": respaldo_ia.activo(),
                                  **({"rendimiento_windows": RENDIMIENTO_WINDOWS} if RENDIMIENTO_WINDOWS else {})})
        else:
            self._responder(404, {"ok": False, "mensaje": "Ruta no encontrada"})

    def do_POST(self):
        url = urlparse(self.path)
        lector = LECTORES.get(url.path)
        if lector is None:
            return self._responder(404, {"ok": False, "mensaje": "Ruta no encontrada"})
        if API_KEY and self.headers.get("X-Api-Key") != API_KEY:
            return self._responder(401, {"ok": False, "mensaje": "No autorizado"})
        nombre = os.path.basename(parse_qs(url.query).get("nombre", ["documento.pdf"])[0])
        if os.path.splitext(nombre)[1].lower() not in EXTENSIONES:
            return self._responder(400, {"ok": False, "mensaje": "Formato no soportado"})
        try:
            largo = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._responder(400, {"ok": False, "mensaje": "Tamaño de archivo no válido"})
        if largo <= 0 or largo > MAX_BYTES:
            return self._responder(400, {"ok": False, "mensaje": "Archivo vacío o mayor a 20 MB"})
        datos = self.rfile.read(largo)
        if len(datos) != largo:
            return self._responder(400, {"ok": False, "mensaje": "Archivo incompleto"})
        inicio = time.time()
        try:
            respuesta = lector(nombre, datos)
            respuesta["segundos"] = round(time.time() - inicio, 2)
            # El texto y los campos nunca van al log: son datos personales.
            log.info("%s (%d bytes) en %.1fs", url.path, largo, respuesta["segundos"])
            self._responder(200, respuesta)
        except TimeoutError:
            log.warning("%s superó %.0fs", url.path, TIEMPO_LIMITE)
            self._responder(503, {"ok": False, "mensaje": "El servicio OCR está ocupado; intente de nuevo en unos segundos."})
        except ValueError as ex:
            self._responder(400, {"ok": False, "mensaje": str(ex)})
        except Exception:
            log.error("Error procesando la petición %s", url.path)
            self._responder(500, {"ok": False, "mensaje": "No se pudo leer el documento"})

    def log_message(self, formato, *args):
        pass  # cada petición ya deja su línea (ruta, tamaño y tiempo) en do_POST


RENDIMIENTO_WINDOWS = ""

if __name__ == "__main__":
    log.info("Cargando %d procesos OCR (%d hilos cada uno)...", PROCESOS, motor.HILOS)
    # Lo informan los procesos del pool, que son los que leen; si difieren entre sí, se muestran todos.
    RENDIMIENTO_WINDOWS = " | ".join(sorted(set(iniciar_pool()) - {""}))
    if RENDIMIENTO_WINDOWS:
        log.info("Rendimiento en Windows: %s", RENDIMIENTO_WINDOWS)
    servidor = ThreadingHTTPServer((HOST, PORT), Manejador)
    log.info("Tilcayo escuchando en http://%s:%d (IA de respaldo: %s)", HOST, PORT, "activa" if respaldo_ia.activo() else "apagada")
    servidor.serve_forever()
