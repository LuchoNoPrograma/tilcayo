"""Motor OCR de Tilcayo: RapidOCR (PP-OCRv6 sobre ONNX Runtime, solo CPU, sin red).

Cada proceso del pool carga su propio motor con `iniciar()` y atiende trabajos con `procesar()`.

Barrido de una imagen (o de una página de PDF):
  1. Detección sola (sin reconocer) para ubicar las cajas de texto.
  2. Orientación: si la mayoría de las cajas son verticales, la foto está girada 90°. Se elige el
     giro que mejor lee un puñado de cajas grandes (reconocimiento solo, milisegundos).
  3. Regiones: las cajas cercanas se agrupan (una cara del carnet, un bloque del título). Cada región
     pequeña se recorta y se amplía antes de leerla: la letra queda más grande para el reconocedor.
  4. Malla: filas por centro vertical, y celdas separadas cuando el hueco horizontal es grande
     (no mezcla «Sexo / Nacionalidad» ni la serie con el escudo).
  5. Pares rótulo → valor por geometría: el valor está a la derecha o debajo del rótulo.
"""
import os

HILOS = int(os.environ.get("TILCAYO_HILOS", "4"))
os.environ.setdefault("OMP_NUM_THREADS", str(HILOS))

import re
import time

import cv2
import numpy as np

from inferencia.difuso import distancia
from inferencia.texto import plano

LADO_MAXIMO = 2600          # imagen leída sin reducir hasta este lado (el valor por defecto 2000 achica rótulos)
LADO_PDF = 2200             # página de PDF renderizada a este lado mayor
GPU = os.environ.get("TILCAYO_GPU", "0") == "1"
MODELO_DET = os.environ.get("TILCAYO_MODELO_DET", "small")
MODELO_REC = os.environ.get("TILCAYO_MODELO_REC", "small")
DET_UMBRAL_CAJA = float(os.environ.get("TILCAYO_DET_UMBRAL_CAJA", "0.5"))  # más bajo: detecta texto más tenue
DET_EXPANSION = float(os.environ.get("TILCAYO_DET_EXPANSION", "1.6"))      # más alto: cajas con más margen
GIRO_POR_BLOQUE = os.environ.get("TILCAYO_GIRO_BLOQUE", "0") == "1"  # enderezar cada bloque de cabeza (180°)
ESTIRAMIENTOS = [tuple(float(v) for v in e.split("x")) for e in
                 os.environ.get("TILCAYO_ESTIRAMIENTOS", "1x1,1x1.25,1x1.5,2x1.25,2x1.5").split(",")]  # alto x ancho
VOTACION = os.environ.get("TILCAYO_VOTACION", "0") == "1"  # votación por carácter entre 3 lecturas por renglón
LADO_DETECCION = 1600       # la pasada rápida (ubicar cajas y orientación) se hace a esta resolución
LADO_REGION = 1800          # una región pequeña se amplía hasta este lado (factor máximo AMPLIACION_MAXIMA)
AMPLIACION_MAXIMA = float(os.environ.get("TILCAYO_AMPLIACION", "3.0"))

# Rótulos impresos en carnets (en mayúsculas y sin tildes) y su forma canónica.
ROTULOS = {
    "NOMBRES": "NOMBRES", "APELLIDOS": "APELLIDOS", "FECHA DE NACIMIENTO": "FECHA DE NACIMIENTO",
    "FECHA DE EMISION": "FECHA DE EMISION", "FECHA DE EXPIRACION": "FECHA DE EXPIRACION",
    "FECHA DE VENCIMIENTO": "FECHA DE VENCIMIENTO", "LUGAR DE NACIMIENTO": "LUGAR DE NACIMIENTO",
    "DOMICILIO": "DOMICILIO", "DIRECCION": "DIRECCION", "OCUPACION": "OCUPACION", "PROFESION": "PROFESION",
    "ESTADO CIVIL": "ESTADO CIVIL", "GRUPO SANGUINEO": "GRUPO SANGUINEO", "SERIE": "SERIE", "SECCION": "SECCION",
    "SEXO": "SEXO", "NACIONALIDAD": "NACIONALIDAD", "NUMERO DE CEDULA": "NUMERO DE CEDULA",
    "TIPO DE PERMANENCIA": "TIPO DE PERMANENCIA", "RESOLUCION ADMINISTRATIVA": "RESOLUCION ADMINISTRATIVA",
}

_ocr = None


WINDOWS = ""  # resultado de rendimiento_windows() en este proceso; calentar() lo devuelve para /salud


def elegir_nucleos(cpu_sets, necesarios):
    """Hilos lógicos de los núcleos rápidos de un procesador híbrido. `cpu_sets` = [(id, núcleo físico, clase de
    eficiencia)]; Windows da la clase más alta a los núcleos más rápidos.

    Devuelve [] si todos los núcleos son de la misma clase (Ryzen de escritorio, Intel sin núcleos E) o si los
    rápidos tienen menos núcleos físicos que `necesarios` hilos de OCR: con HT, dos hilos de ONNX en el mismo
    núcleo compiten por las mismas unidades vectoriales y conviene usar también los lentos."""
    clases = {clase for _, _, clase in cpu_sets}
    if len(clases) < 2:
        return []
    rapidos = [(i, nucleo) for i, nucleo, clase in cpu_sets if clase == max(clases)]
    return [i for i, _ in rapidos] if len({nucleo for _, nucleo in rapidos}) >= necesarios else []


def leer_cpu_sets(datos):
    """Registros SYSTEM_CPU_SET_INFORMATION -> [(Id, (Group, CoreIndex), EfficiencyClass)]. Cada registro empieza
    con su tamaño (DWORD) y su tipo (DWORD; 0 = CpuSetInformation); Id en el byte 8, Group en el 12 (WORD),
    CoreIndex en el 15 y EfficiencyClass en el 18."""
    import struct
    cpu_sets, pos = [], 0
    while pos + 8 <= len(datos):
        tamano, tipo = struct.unpack_from("<II", datos, pos)
        if tamano < 8 or pos + tamano > len(datos):
            break
        if tipo == 0 and tamano >= 19:
            grupo = struct.unpack_from("<H", datos, pos + 12)[0]
            cpu_sets.append((struct.unpack_from("<I", datos, pos + 8)[0], (grupo, datos[pos + 15]), datos[pos + 18]))
        pos += tamano
    return cpu_sets


def _nucleos_rapidos(kernel32, ctypes, wintypes, proceso):
    """Limita el proceso a los núcleos rápidos de un procesador híbrido (ver elegir_nucleos), para que Windows no
    deje hilos del OCR en los núcleos lentos: una página espera al hilo más lento. TILCAYO_NUCLEOS=todos lo
    desactiva."""
    if os.environ.get("TILCAYO_NUCLEOS", "auto").lower() == "todos":
        return "todos (TILCAYO_NUCLEOS)"
    largo = wintypes.ULONG(0)
    kernel32.GetSystemCpuSetInformation(None, 0, ctypes.byref(largo), proceso, 0)
    if not largo.value:
        return "sin datos (error %d)" % ctypes.get_last_error()
    bufer = ctypes.create_string_buffer(largo.value)
    if not kernel32.GetSystemCpuSetInformation(bufer, largo.value, ctypes.byref(largo), proceso, 0):
        return "sin datos (error %d)" % ctypes.get_last_error()
    cpu_sets = leer_cpu_sets(bufer.raw[:largo.value])
    elegidos = elegir_nucleos(cpu_sets, HILOS * int(os.environ.get("TILCAYO_PROCESOS", "2")))
    if not elegidos:
        return "todos (%d hilos; iguales o pocos rápidos)" % len(cpu_sets)
    ids = (wintypes.ULONG * len(elegidos))(*elegidos)
    if not kernel32.SetProcessDefaultCpuSets(proceso, ids, len(elegidos)):
        return "sin efecto (error %d)" % ctypes.get_last_error()
    return "rápidos (%d de %d hilos)" % (len(elegidos), len(cpu_sets))


def rendimiento_windows():
    """En Windows 11, un proceso que el sistema considera de segundo plano (tarea programada, consola minimizada o
    tapada) puede entrar en «modo de eficiencia» (EcoQoS): baja su frecuencia y, en un procesador híbrido, va a
    los núcleos de bajo consumo. Vale igual para Intel y AMD:
      1. Se pide no frenar el proceso (sin EcoQoS).
      2. Si la prioridad es baja o «por debajo de lo normal» (la tarea programada arranca así), se sube a normal;
         una prioridad más alta puesta a propósito se respeta.
      3. En un procesador híbrido, limitarse a los núcleos rápidos (ver _nucleos_rapidos); en uno con todos los
         núcleos iguales (Ryzen de escritorio) no se toca nada.
    Devuelve un resumen ('ecoqos: desactivado; prioridad: normal; núcleos: rápidos (16 de 20 hilos)') o '' fuera de Windows; si algo
    falla, lo dice con el código de error de Windows y el servicio sigue igual."""
    if os.name != "nt":
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        class EstadoAhorro(ctypes.Structure):  # PROCESS_POWER_THROTTLING_STATE
            _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel32.SetProcessInformation.restype = wintypes.BOOL
        kernel32.GetPriorityClass.argtypes = [wintypes.HANDLE]
        kernel32.GetPriorityClass.restype = wintypes.DWORD
        kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.SetPriorityClass.restype = wintypes.BOOL
        kernel32.GetSystemCpuSetInformation.argtypes = [ctypes.c_void_p, wintypes.ULONG,
                                                        ctypes.POINTER(wintypes.ULONG), wintypes.HANDLE,
                                                        wintypes.ULONG]
        kernel32.GetSystemCpuSetInformation.restype = wintypes.BOOL
        kernel32.SetProcessDefaultCpuSets.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.ULONG), wintypes.ULONG]
        kernel32.SetProcessDefaultCpuSets.restype = wintypes.BOOL
        proceso = kernel32.GetCurrentProcess()
        partes = []
        # ProcessPowerThrottling = 4; controlar EXECUTION_SPEED (1) con estado 0 = nunca en modo de eficiencia.
        estado = EstadoAhorro(1, 1, 0)
        if kernel32.SetProcessInformation(proceso, 4, ctypes.byref(estado), ctypes.sizeof(estado)):
            partes.append("ecoqos: desactivado")
        else:
            partes.append("ecoqos: sin efecto (error %d)" % ctypes.get_last_error())
        clase = kernel32.GetPriorityClass(proceso)
        if clase in (0x40, 0x4000):  # IDLE_PRIORITY_CLASS, BELOW_NORMAL_PRIORITY_CLASS
            subida = kernel32.SetPriorityClass(proceso, 0x20)  # NORMAL_PRIORITY_CLASS
            partes.append("prioridad: normal (era baja)" if subida else
                          "prioridad: baja (error %d)" % ctypes.get_last_error())
        else:
            partes.append("prioridad: %s" % {0x20: "normal", 0x8000: "sobre lo normal", 0x80: "alta",
                                             0x100: "tiempo real"}.get(clase, hex(clase)))
        try:
            partes.append("núcleos: " + _nucleos_rapidos(kernel32, ctypes, wintypes, proceso))
        except Exception as error:
            partes.append("núcleos: sin efecto (%s)" % type(error).__name__)
        return "; ".join(partes)
    except Exception as error:
        return "sin efecto (%s)" % type(error).__name__


def iniciar():
    """Carga el motor en este proceso (una vez)."""
    global _ocr, WINDOWS
    if _ocr is None:
        WINDOWS = rendimiento_windows()
        import logging
        from rapidocr import RapidOCR
        logging.getLogger("RapidOCR").setLevel(logging.ERROR)
        # Sin clasificador de orientación por línea (use_cls): en stream-management volteaba dígitos de fuentes
        # manuscritas; la orientación de la página la resuelve el paso 2.
        from rapidocr import ModelType, OCRVersion
        # Modelos PP-OCRv6: small (por defecto, liviano) o medium (gama servidor, más preciso y más lento).
        tipos = {"small": ModelType.SMALL, "medium": ModelType.MEDIUM, "tiny": ModelType.TINY}
        params = {"Global.log_level": "error", "Global.max_side_len": LADO_MAXIMO, "Global.text_score": 0.5,
                  "Global.use_cls": False, "EngineConfig.onnxruntime.intra_op_num_threads": HILOS,
                  "Det.ocr_version": OCRVersion.PPOCRV6, "Det.model_type": tipos[MODELO_DET],
                  "Rec.ocr_version": OCRVersion.PPOCRV6, "Rec.model_type": tipos[MODELO_REC],
                  "Det.box_thresh": DET_UMBRAL_CAJA, "Det.unclip_ratio": DET_EXPANSION}
        cpu = RapidOCR(params=params)
        _ocr = _ConRespaldoCpu(RapidOCR(params={**params, **_motor_gpu()}), cpu) if GPU else cpu
    return _ocr


class _ConRespaldoCpu:
    """Lee en la GPU; si la GPU se queda sin memoria (la comparte con otros programas, p. ej. ComfyUI),
    esa llamada se repite en CPU y el documento sigue."""

    def __init__(self, gpu, cpu):
        self.gpu, self.cpu, self.respaldos = gpu, cpu, 0

    def __call__(self, *args, **kwargs):
        try:
            return self.gpu(*args, **kwargs)
        except RuntimeError as error:  # torch.OutOfMemoryError es un RuntimeError
            if "out of memory" not in str(error).lower():
                raise
            import torch
            torch.cuda.empty_cache()
            self.respaldos += 1
            return self.cpu(*args, **kwargs)


def _motor_gpu():
    """TILCAYO_GPU=1: detección y reconocimiento con el motor PyTorch de RapidOCR en la GPU (CUDA o ROCm;
    en ROCm, PyTorch expone la GPU AMD como 'cuda'). Sin la variable, ONNX Runtime en CPU."""
    if not GPU:
        return {}
    from rapidocr import EngineType
    return {"Det.engine_type": EngineType.TORCH, "Rec.engine_type": EngineType.TORCH, "EngineConfig.torch.use_cuda": True}


# ---------------------------------------------------------------------------
# Preparado
# ---------------------------------------------------------------------------

def decodificar_imagen(datos):
    # imdecode aplica la orientación EXIF de las fotos de celular.
    imagen = cv2.imdecode(np.frombuffer(datos, dtype=np.uint8), cv2.IMREAD_COLOR)
    if imagen is None:
        raise ValueError("imagen ilegible")
    return imagen


def renderizar_pagina(datos_pdf, indice):
    import pypdfium2 as pdfium
    documento = pdfium.PdfDocument(datos_pdf)
    try:
        pagina = documento[indice]
        escala = LADO_PDF / max(pagina.get_size())
        imagen = pagina.render(scale=escala).to_numpy()
    finally:
        documento.close()
    if imagen.ndim == 2:
        return cv2.cvtColor(imagen, cv2.COLOR_GRAY2BGR)
    return cv2.cvtColor(imagen, cv2.COLOR_BGRA2BGR if imagen.shape[2] == 4 else cv2.COLOR_RGB2BGR)


# ---------------------------------------------------------------------------
# Barrido
# ---------------------------------------------------------------------------

def _rectangulo(caja):
    xs, ys = caja[:, 0], caja[:, 1]
    return float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())


def _detectar(imagen):
    """Cajas de texto (sin reconocer) sobre una copia reducida; coordenadas de la imagen original."""
    factor = min(1.0, LADO_DETECCION / max(imagen.shape[:2]))
    reducida = imagen if factor == 1.0 else cv2.resize(imagen, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
    salida = _ocr(reducida, use_det=True, use_cls=False, use_rec=False)
    return [] if salida.boxes is None else [caja / factor for caja in salida.boxes]


def _girar(imagen, giro):
    return imagen if giro == 0 else cv2.rotate(imagen, {90: cv2.ROTATE_90_CLOCKWISE, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}[giro])


def _orientacion(imagen, cajas):
    """0, 90 o 270: giro horario que deja el texto derecho. 180 (de cabeza) no se corrige aún."""
    medidas = [(np.linalg.norm(c[1] - c[0]), np.linalg.norm(c[2] - c[1]), c) for c in cajas]
    altas = [m for m in medidas if m[1] > 1.5 * m[0] and m[1] > 20]
    anchas = [m for m in medidas if m[0] > 1.5 * m[1] and m[0] > 20]
    if len(altas) <= len(anchas):
        return 0
    puntajes = {90: 0.0, 270: 0.0}
    for _, _, caja in sorted(altas, key=lambda m: -m[1])[:6]:
        x0, y0, x1, y1 = (int(v) for v in _rectangulo(caja))
        recorte = imagen[max(0, y0):y1, max(0, x0):x1]
        if recorte.size == 0:
            continue
        for giro in puntajes:
            salida = _ocr(_girar(recorte, giro), use_det=False, use_cls=False, use_rec=True)
            if salida.txts:
                puntajes[giro] += sum(float(s) * len(t) for t, s in zip(salida.txts, salida.scores))
    return max(puntajes, key=puntajes.get)


def _de_cabeza(imagen, rectangulos):
    """¿El bloque está girado 180°? En una hoja con fotocopias del anverso y el reverso del carnet, cada
    lado puede estar pegado en sentido opuesto: el giro de página endereza uno y deja el otro de cabeza.
    Compara la confianza de los renglones más anchos leídos tal cual y girados 180°."""
    anchas = sorted((r for r in rectangulos if r[2] - r[0] > 1.5 * (r[3] - r[1])), key=lambda r: r[1] - r[3] - (r[2] - r[0]))[:5]
    puntajes = [0.0, 0.0]
    for x0, y0, x1, y1 in anchas:
        recorte = imagen[max(0, int(y0)):int(y1), max(0, int(x0)):int(x1)]
        if recorte.size == 0:
            continue
        for k, version in enumerate((recorte, cv2.rotate(recorte, cv2.ROTATE_180))):
            salida = _ocr(version, use_det=False, use_cls=False, use_rec=True)
            if salida.txts:
                puntajes[k] += sum(float(s) * len(t) for t, s in zip(salida.txts, salida.scores))
    return puntajes[1] > 1.15 * puntajes[0]


def _regiones(rectangulos, alto, ancho):
    """Agrupa cajas cercanas (unión de rectángulos ampliados). Devuelve rectángulos de región con margen."""
    if not rectangulos:
        return []
    h = float(np.median([r[3] - r[1] for r in rectangulos])) or 10.0
    padre = list(range(len(rectangulos)))

    def raiz(i):
        while padre[i] != i:
            padre[i] = padre[padre[i]]
            i = padre[i]
        return i

    ampliados = [(r[0] - 2.5 * h, r[1] - 1.5 * h, r[2] + 2.5 * h, r[3] + 1.5 * h) for r in rectangulos]
    for i, a in enumerate(ampliados):
        for j in range(i + 1, len(ampliados)):
            b = ampliados[j]
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                padre[raiz(i)] = raiz(j)
    grupos = {}
    for i, r in enumerate(rectangulos):
        grupos.setdefault(raiz(i), []).append(r)
    regiones = []
    for miembros in grupos.values():
        x0 = max(0, min(r[0] for r in miembros) - h)
        y0 = max(0, min(r[1] for r in miembros) - h)
        x1 = min(ancho, max(r[2] for r in miembros) + h)
        y1 = min(alto, max(r[3] for r in miembros) + h)
        regiones.append((int(x0), int(y0), int(x1), int(y1)))
    # Orden de lectura: de arriba hacia abajo; en la misma franja, de izquierda a derecha.
    return sorted(regiones, key=lambda r: (round(r[1] / (4 * h)), r[0]))


def _leer_region(imagen, region):
    x0, y0, x1, y1 = region
    recorte = imagen[y0:y1, x0:x1]
    factor = min(AMPLIACION_MAXIMA, LADO_REGION / max(recorte.shape[:2]))
    if factor > 1.15:
        recorte = cv2.resize(recorte, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
    else:
        factor = 1.0
    # Indicar siempre las tres etapas: RapidOCR recuerda las de la llamada anterior.
    salida = _ocr(recorte, use_det=True, use_cls=False, use_rec=True)
    cajas = []
    # Sin texto detectado RapidOCR devuelve la salida de la detección, sin txts.
    if getattr(salida, "boxes", None) is None or getattr(salida, "txts", None) is None:
        return cajas
    for caja, texto, puntaje in zip(salida.boxes, salida.txts, salida.scores):
        texto = str(texto).strip()
        if texto:
            a, b, c, d = _rectangulo(caja / factor)
            cajas.append({"x0": a + x0, "y0": b + y0, "x1": c + x0, "y1": d + y0, "texto": _canonizar(texto), "conf": float(puntaje)})
    return cajas


def _compacto(texto):
    return "".join(c for c in _plano(texto) if c.isalnum())


def _releer_renglon(imagen, caja):
    """Segunda lectura del renglón, recortado solo y con margen (solo reconocimiento, sin detección).

    Dentro del bloque, el recorte de la detección queda pegado a las letras y un trazo de fondo entre dos
    palabras (marca de agua) borra el espacio: 'DIONICIAHERRERA'. Leído solo, con aire alrededor, sale
    'DIONICIA HERRERA'. Se acepta si solo cambian los espacios y la confianza no baja; si cambian letras,
    solo con una mejora clara y un texto parecido al original.
    """
    alto = caja["y1"] - caja["y0"]
    y0, y1 = int(max(0, caja["y0"] - 0.15 * alto)), int(min(imagen.shape[0], caja["y1"] + 0.15 * alto))
    x0, x1 = int(max(0, caja["x0"] - 0.3 * alto)), int(min(imagen.shape[1], caja["x1"] + 0.3 * alto))
    recorte = imagen[y0:y1, x0:x1]
    if recorte.size == 0:
        return caja
    salida = _ocr(cv2.copyMakeBorder(recorte, 12, 12, 12, 12, cv2.BORDER_REPLICATE), use_det=False, use_cls=False, use_rec=True)
    if not getattr(salida, "txts", None):
        return caja
    texto, conf = str(salida.txts[0]).strip(), float(salida.scores[0])
    original, nuevo = _compacto(caja["texto"]), _compacto(texto)
    if not texto or texto == caja["texto"]:
        return caja
    tolerancia = max(2, len(original) // 4)
    if (nuevo == original and conf >= caja["conf"] - 0.01) or \
            (conf > caja["conf"] + 0.05 and _distancia(nuevo, original, tolerancia) <= tolerancia):
        return dict(caja, texto=_canonizar(texto), conf=conf)
    return caja


def _alinear(pivote, otra):
    """Alineación de edición: para cada carácter del pivote, qué puso la otra lectura ('' si lo omitió),
    y qué agregó la otra antes de cada posición (len(pivote) + 1 huecos)."""
    n, m = len(pivote), len(otra)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (pivote[i - 1] != otra[j - 1]))
    sustituye, agrega = [""] * n, [""] * (n + 1)
    i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0 and d[i][j] == d[i - 1][j - 1] + (pivote[i - 1] != otra[j - 1]):
            sustituye[i - 1] = otra[j - 1]
            i, j = i - 1, j - 1
        elif i > 0 and d[i][j] == d[i - 1][j] + 1:
            i -= 1  # la otra omitió pivote[i]
        else:
            agrega[i] = otra[j - 1] + agrega[i]
            j -= 1
    return sustituye, agrega, d[n][m]


def _votar(lecturas):
    """Votación por carácter (como OCROMORE): pivote = la lectura más parecida a las demás; en cada
    posición gana la mayoría; en empate, el pivote."""
    textos = [t for t, _ in lecturas]
    distancias = [sum(_alinear(a, b)[2] for b in textos) for a in textos]
    pivote_i = distancias.index(min(distancias))
    pivote = textos[pivote_i]
    otras = [(_alinear(pivote, t)[:2], c) for k, (t, c) in enumerate(lecturas) if k != pivote_i]
    resultado = []
    for i in range(len(pivote) + 1):
        agregados = [a[i] for (_, a), _ in otras if a[i]]
        if agregados:
            propuesta = max(set(agregados), key=agregados.count)
            if agregados.count(propuesta) * 2 > len(otras):
                resultado.append(propuesta)  # la mayoría de las otras agregó lo mismo: el pivote lo omitió
        if i == len(pivote):
            break
        votos = [pivote[i]] + [s[i] for (s, _), _ in otras]
        ganador = max(set(votos), key=lambda v: (votos.count(v), v == pivote[i]))
        resultado.append(ganador)
    return " ".join("".join(resultado).split())


def _votar_renglon(imagen, caja):
    """Tres lecturas del renglón (en el bloque, recortado con small, recortado con medium) y votación."""
    alto = caja["y1"] - caja["y0"]
    y0, y1 = int(max(0, caja["y0"] - 0.15 * alto)), int(min(imagen.shape[0], caja["y1"] + 0.15 * alto))
    x0, x1 = int(max(0, caja["x0"] - 0.3 * alto)), int(min(imagen.shape[1], caja["x1"] + 0.3 * alto))
    recorte = imagen[y0:y1, x0:x1]
    if recorte.size == 0:
        return caja
    lecturas = [(caja["texto"], caja["conf"])]
    # Las letras condensadas de los carnets se confunden (COBIJA → COBUJA); estiradas a lo ancho cambian
    # de forma ante el reconocedor y sus errores dejan de coincidir.
    for alto_x, ancho_x in ESTIRAMIENTOS:
        version = cv2.resize(recorte, None, fx=alto_x * ancho_x, fy=alto_x, interpolation=cv2.INTER_CUBIC)
        salida = _ocr(cv2.copyMakeBorder(version, 12, 12, 12, 12, cv2.BORDER_REPLICATE), use_det=False, use_cls=False, use_rec=True)
        if getattr(salida, "txts", None) and str(salida.txts[0]).strip():
            lecturas.append((str(salida.txts[0]).strip(), float(salida.scores[0])))
    # Solo votan lecturas parecidas a la original: leído suelto, un renglón a veces sale como basura y dos
    # basuras parecidas entre sí ganarían la votación.
    original = _compacto(caja["texto"])
    tolerancia = max(2, len(original) // 4)
    lecturas = [l for l in lecturas if _distancia(_compacto(l[0]), original, tolerancia) <= tolerancia]
    if len(lecturas) < 3:
        return _releer_renglon(imagen, caja)
    if len(lecturas) % 2 == 0:  # número impar de votantes: sin empates entre dos bandos
        lecturas = lecturas[:-1]
    return dict(caja, texto=_canonizar(_votar(lecturas)), conf=max(c for _, c in lecturas))


# ---------------------------------------------------------------------------
# Malla y pares rótulo → valor
# ---------------------------------------------------------------------------

def _filas(cajas):
    """Filas por centro vertical (la malla de stream-management) y celdas por hueco horizontal.

    Tilcayo: la fila no crece con cada caja (una caja alta, como el texto vertical del borde del carnet,
    encadenaba renglones); se compara con el centro de la fila y la altura mediana de la región.
    """
    if not cajas:
        return []
    mediana = float(np.median([c["y1"] - c["y0"] for c in cajas]))
    cajas = sorted(cajas, key=lambda c: (c["y0"] + c["y1"]) / 2)
    filas = []
    for caja in cajas:
        centro = (caja["y0"] + caja["y1"]) / 2
        alta = caja["y1"] - caja["y0"] > 2.5 * mediana
        fila = next((f for f in reversed(filas[-3:]) if not alta and not f["alta"] and abs(centro - f["centro"]) < 0.55 * mediana), None)
        if fila:
            fila["cajas"].append(caja)
            fila["centro"] = sum((c["y0"] + c["y1"]) / 2 for c in fila["cajas"]) / len(fila["cajas"])
        else:
            filas.append({"centro": centro, "alta": alta, "cajas": [caja]})
    resultado = []
    for fila in filas:
        ordenadas = sorted(fila["cajas"], key=lambda c: c["x0"])
        alto = float(np.median([c["y1"] - c["y0"] for c in ordenadas]))
        celdas = [[ordenadas[0]]]
        for caja in ordenadas[1:]:
            if caja["x0"] - celdas[-1][-1]["x1"] > 2.0 * alto:
                celdas.append([caja])
            else:
                celdas[-1].append(caja)
        resultado.append([{"texto": " ".join(c["texto"] for c in celda),
                           "x0": min(c["x0"] for c in celda), "y0": min(c["y0"] for c in celda),
                           "x1": max(c["x1"] for c in celda), "y1": max(c["y1"] for c in celda)} for celda in celdas])
    return resultado


# Una sola normalización y una sola distancia para todo Tilcayo (inferencia/).
_plano = plano
_distancia = distancia


_ROTULOS_COMPACTOS = {re.sub(r"[^A-Z]", "", k): v for k, v in ROTULOS.items()}


def _rotulo(texto):
    """Forma canónica si la caja es solo un rótulo (tolera letras deformadas: 'FECHADENACMENTO', 'SERE')."""
    compacto = re.sub(r"[^A-Z]", "", _plano(texto))
    if not compacto or re.search(r"\d", texto):
        return None
    for clave, canonico in _ROTULOS_COMPACTOS.items():
        tolerancia = 0 if len(clave) <= 4 else (1 if len(clave) <= 9 else 2)
        if len(compacto) > len(clave) and len(clave) <= 5:
            tolerancia = 0  # 'Serie "E"' es rótulo y valor juntos, no un rótulo deformado
        if _distancia(compacto, clave, tolerancia) <= tolerancia:
            return canonico
    return None


def _canonizar(texto):
    """'Fecha de Nacimlento: 01/12/1998' -> 'FECHA DE NACIMIENTO: 01/12/1998' (rótulo deformado antes de ':')."""
    if ":" not in texto:
        return texto
    antes, despues = texto.split(":", 1)
    rotulo = _rotulo(antes)
    return "%s:%s" % (rotulo, despues) if rotulo else texto


def _valor_vecino(rotulo, valores, direccion):
    """Caja de valor más cercana a la derecha (misma línea) o debajo (alineada) del rótulo."""
    alto = rotulo["y1"] - rotulo["y0"]
    centro = (rotulo["y0"] + rotulo["y1"]) / 2
    mejor, distancia = None, None
    for valor in valores:
        if direccion == "derecha":
            if abs((valor["y0"] + valor["y1"]) / 2 - centro) >= 0.6 * alto or not 0 <= valor["x0"] - rotulo["x1"] < 6 * alto:
                continue
            d = valor["x0"] - rotulo["x1"]
        else:
            # Por centros: en el carnet el valor (letra grande) se monta sobre el rótulo (letra chica).
            bajada = (valor["y0"] + valor["y1"]) / 2 - centro
            if not 0.5 * alto < bajada < 3 * alto or abs(valor["x0"] - rotulo["x0"]) >= 4 * alto:
                continue
            d = bajada + 0.3 * abs(valor["x0"] - rotulo["x0"])
        if distancia is None or d < distancia:
            mejor, distancia = valor, d
    return mejor


def _pares(cajas):
    """Líneas 'ROTULO: valor' por geometría, caja por caja (no por celdas, que pueden juntar dos columnas).

    Un rótulo con dos puntos ('Sexo:') busca primero a la derecha; uno sin ellos (carnet boliviano) busca
    primero debajo, como está impreso.
    """
    rotulos = [(caja, _rotulo(caja["texto"])) for caja in cajas]
    valores = [caja for caja, rotulo in rotulos if rotulo is None]
    pares = []
    for caja, rotulo in rotulos:
        if rotulo is None:
            continue
        orden = ("derecha", "debajo") if caja["texto"].rstrip().endswith(":") else ("debajo", "derecha")
        valor = _valor_vecino(caja, valores, orden[0]) or _valor_vecino(caja, valores, orden[1])
        if valor:
            pares.append("%s: %s" % (rotulo, valor["texto"]))
    return pares


# ---------------------------------------------------------------------------
# Trabajo del pool
# ---------------------------------------------------------------------------

def _lectura_rapida(imagen):
    """Una sola pasada sobre la página entera (como el lector de stream-management): sin bloques ampliados
    ni relectura por renglón. Basta para capturas y documentos nítidos."""
    salida = _ocr(imagen, use_det=True, use_cls=False, use_rec=True)
    cajas = []
    if getattr(salida, "boxes", None) is not None and getattr(salida, "txts", None) is not None:
        for caja, texto, puntaje in zip(salida.boxes, salida.txts, salida.scores):
            texto = str(texto).strip()
            if texto:
                a, b, c, d = _rectangulo(caja)
                cajas.append({"x0": a, "y0": b, "x1": c, "y1": d, "texto": _canonizar(texto), "conf": float(puntaje)})
    return "\n".join(celda["texto"] for fila in _filas(cajas) for celda in fila), _pares(cajas), cajas


def _metricas_calidad(imagen, cajas):
    """Métricas livianas de legibilidad (~2 ms): confianza OCR ponderada por longitud, nitidez (Laplaciano)
    y contraste (p95 - p5) localizados sobre las cajas de texto detectadas para evitar sesgo por márgenes blancos."""
    alto, ancho = imagen.shape[:2]
    lado_menor = int(min(alto, ancho))
    gris = cv2.cvtColor(imagen, cv2.COLOR_BGR2GRAY) if imagen.ndim == 3 else imagen

    total_peso = 0
    suma_conf = 0.0
    peso_bajo = 0
    caracteres = 0
    for c in cajas:
        txt = c.get("texto") or ""
        n_alfa = sum(1 for ch in txt if ch.isalnum())
        caracteres += n_alfa
        peso = max(1, len(txt.strip()))
        conf = float(c.get("conf", 0.0))
        total_peso += peso
        suma_conf += conf * peso
        if conf < 0.70:
            peso_bajo += peso

    confianza = int(round((suma_conf / total_peso) * 100)) if total_peso else 0
    ratio_baja_conf = round(peso_bajo / total_peso, 3) if total_peso else 1.0

    # Seleccionar hasta 24 cajas representativas para nitidez y contraste localizados.
    candidatas = sorted(
        (c for c in cajas if (c["x1"] - c["x0"]) >= 16 and (c["y1"] - c["y0"]) >= 10),
        key=lambda c: len(c.get("texto") or ""),
        reverse=True,
    )[:24]

    nitideces = []
    contrastes = []
    for c in candidatas:
        x0 = max(0, int(c["x0"]) - 2)
        y0 = max(0, int(c["y0"]) - 2)
        x1 = min(ancho, int(c["x1"]) + 2)
        y1 = min(alto, int(c["y1"]) + 2)
        recorte = gris[y0:y1, x0:x1]
        if recorte.size < 64:
            continue
        h_rec = recorte.shape[0]
        if h_rec > 48:
            escala = 48.0 / h_rec
            recorte = cv2.resize(recorte, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
        nitideces.append(float(cv2.Laplacian(recorte, cv2.CV_64F).var()))
        p5, p95 = np.percentile(recorte, (5, 95))
        contrastes.append(float(p95 - p5))

    if not nitideces:
        factor = min(1.0, 1000.0 / max(alto, ancho))
        muestra = gris if factor == 1.0 else cv2.resize(gris, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
        nitidez = float(cv2.Laplacian(muestra, cv2.CV_64F).var())
        p5, p95 = np.percentile(muestra, (5, 95))
        contraste = float(p95 - p5)
    else:
        nitidez = float(np.median(nitideces))
        contraste = float(np.median(contrastes))

    return {
        "confianza": confianza,
        "ratio_baja_conf": ratio_baja_conf,
        "nitidez": round(nitidez, 1),
        "contraste": int(round(contraste)),
        "caracteres": caracteres,
        "lado_menor": lado_menor,
    }


# Fondo de seguridad del carnet: microletra «ESTADOPLURINACIONALDEBOLIVIA» repetida. El OCR la lee como
# decenas de renglones sueltos ('IONALDEBOLIVIAES', 'STADC') que ensucian el texto y cuestan relecturas.
_MICROLETRA = "ESTADOPLURINACIONALDEBOLIVIA" * 4
_MINIMO_MICROLETRA = 8  # solo se descarta si hay muchos: un 'NACIONAL' suelto en un título es texto real


def _parece_microletra(texto):
    """¿Es un trozo de la microletra? Sin espacios, 4+ letras, dentro del patrón con ~1 error cada 5 letras."""
    if " " in texto.strip():
        return False
    letras = re.sub(r"[^A-Z]", "", plano(texto))
    if len(letras) < 4 or len(letras) < 0.8 * len(texto.strip()):
        return False
    # Distancia de edición del texto contra cualquier tramo del patrón (alineación libre en el patrón).
    previa = [0] * (len(_MICROLETRA) + 1)
    for i, letra in enumerate(letras, 1):
        actual = [i] + [0] * len(_MICROLETRA)
        for j, otra in enumerate(_MICROLETRA, 1):
            actual[j] = min(previa[j] + 1, actual[j - 1] + 1, previa[j - 1] + (letra != otra))
        previa = actual
    return min(previa) <= max(1, len(letras) // 5)


def _sin_microletra(cajas):
    """Si la página tiene fondo de microletra: quita los renglones que son solo microletra y, en los demás,
    las palabras largas (9+ letras) pegadas al texto real. Las cortas ('ESTADO' de 'ESTADO CIVIL') se quedan."""
    ruido = [c for c in cajas if _parece_microletra(c["texto"])]
    if len(ruido) < _MINIMO_MICROLETRA:
        return cajas
    limpias = []
    for caja in cajas:
        if caja in ruido:
            continue
        palabras = caja["texto"].split()
        quedan = [w for w in palabras if len(w) < 9 or not _parece_microletra(w)]
        if quedan:
            limpias.append(caja if len(quedan) == len(palabras) else dict(caja, texto=" ".join(quedan)))
    return limpias


def leer_imagen(imagen, modo="completo"):
    """Texto de una imagen: pares rótulo → valor primero, luego las celdas en orden de lectura.

    modo 'rapido': una pasada sobre la página (la cascada del servicio escala a 'completo' si faltan campos)."""
    iniciar()
    inicio = time.time()
    cajas = _detectar(imagen)
    giro = _orientacion(imagen, cajas)
    if giro:
        imagen = _girar(imagen, giro)
        cajas = _detectar(imagen)
    if modo == "rapido":
        texto, pares, cajas_rapidas = _lectura_rapida(imagen)
        return {"texto": texto, "pares": pares, "giro": giro, "regiones": 0, "modo": modo,
                "calidad": _metricas_calidad(imagen, cajas_rapidas), "segundos": round(time.time() - inicio, 2)}
    alto, ancho = imagen.shape[:2]
    rectangulos = [_rectangulo(c) for c in cajas]
    regiones = _regiones(rectangulos, alto, ancho)
    bloques, pares, todas = [], [], []
    for region in regiones:
        relectura = _votar_renglon if VOTACION else _releer_renglon
        x0, y0, x1, y1 = region
        bloque = imagen[y0:y1, x0:x1]
        dentro = [(a - x0, b - y0, c - x0, d - y0) for a, b, c, d in rectangulos
                  if x0 <= (a + c) / 2 <= x1 and y0 <= (b + d) / 2 <= y1]
        # Coordenadas relativas al bloque: las filas y los pares se arman dentro de cada bloque.
        if GIRO_POR_BLOQUE and _de_cabeza(bloque, dentro):
            bloque = cv2.rotate(bloque, cv2.ROTATE_180)
        cajas = [relectura(bloque, c) if len(c["texto"]) >= 6 else c
                 for c in _sin_microletra(_leer_region(bloque, (0, 0, x1 - x0, y1 - y0)))]
        filas = _filas(cajas)
        pares += _pares(cajas)
        todas += [dict(c, x0=c["x0"] + x0, x1=c["x1"] + x0, y0=c["y0"] + y0, y1=c["y1"] + y0) for c in cajas]
        bloques.append("\n".join(celda["texto"] for fila in filas for celda in fila))
    texto = "\n\n".join(b for b in bloques if b)
    if not texto.strip():
        # En capturas compactas, el recorte por regiones puede perder texto visible en la página entera.
        texto_rapido, pares_rapidos, cajas_rapidas = _lectura_rapida(imagen)
        if sum(c.isalnum() for c in texto_rapido) >= 20:
            texto, pares, todas = texto_rapido, pares_rapidos, cajas_rapidas
    # Los pares van aparte: sirven en carnets, pero en un título confunden ('NACIONALIDAD: requisitos...').
    return {"texto": texto, "pares": pares, "giro": giro, "regiones": len(regiones), "modo": modo,
            "calidad": _metricas_calidad(imagen, todas),
            "sobre_mrz": _sobre_mrz(todas), "segundos": round(time.time() - inicio, 2)}


def _sobre_mrz(cajas):
    """Renglones encima de la MRZ como [x, y, texto], medidos desde el inicio y el centro de su primera línea
    y en anchos de MRZ: no dependen del tamaño ni de la resolución de la foto. Permiten ubicar un dato por
    su casilla cuando el rótulo impreso no se lee."""
    mrz = [c for c in cajas if c["texto"].count("<") >= 5 and len(c["texto"]) >= 25]
    if len(mrz) < 2:
        return []
    primera = min(mrz, key=lambda c: c["y0"])
    ancho, centro = primera["x1"] - primera["x0"], (primera["y0"] + primera["y1"]) / 2
    renglones = []
    for c in sorted(cajas, key=lambda c: c["y0"]):
        y = ((c["y0"] + c["y1"]) / 2 - centro) / ancho
        if c not in mrz and -0.7 < y < 0:
            renglones.append([round((c["x0"] - primera["x0"]) / ancho, 3), round(y, 3), c["texto"]])
    return renglones


def calentar(_=None):
    """Primera lectura (más lenta) sobre una imagen sintética, para no cargarla a la primera petición real."""
    iniciar()
    imagen = np.full((80, 360, 3), 255, np.uint8)
    cv2.putText(imagen, "TILCAYO 2026", (10, 55), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 3)
    _ocr(imagen, use_det=True, use_cls=False, use_rec=True)
    return WINDOWS


def procesar(trabajo):
    """('imagen', bytes, None, modo) o ('pdf', bytes, indice_pagina, modo) -> dict con texto. Corre dentro del pool."""
    tipo, datos, indice = trabajo[0], trabajo[1], trabajo[2] if len(trabajo) > 2 else None
    modo = trabajo[3] if len(trabajo) > 3 else "completo"
    imagen = decodificar_imagen(datos) if tipo == "imagen" else renderizar_pagina(datos, indice)
    return leer_imagen(imagen, modo)
