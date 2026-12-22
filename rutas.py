"""Una función por ruta HTTP: lee el archivo, extrae los campos, los clasifica y arma la respuesta.

Los extractores devuelven campo -> texto o Inferencia; `_final` separa lo que se guarda (`campos`, solo texto)
de la explicación de cada dato deducido (`inferencias`)."""
from datetime import datetime

import respaldo_ia
from inferencia import Inferencia, detalles, valor, valores
from inferencia.difuso import distancia
from inferencia.texto import normalizar
from inferencia.personas import campos_nombre
from lectores.carnet import completar_con_mrz, extraer_carnet
from lectores.clasificar import aviso_ruta, clasificar_titulo, detectar, documento_administrativo
from lectores.comun import resultado_documento, sin_pendientes
from lectores.nacimiento import extraer_nacimiento
from lectores.titulo import CAMPOS_TITULO, agrupar_titulos, es_anverso, extraer_campos
from lectura import CASCADA, MAX_PAGINAS, REUSO, leer_crudo, leer_texto, mime


def evaluar_legibilidad(paginas, texto=""):
    """Consolida la calidad de imagen y confianza OCR en un bloque compacto y retrocompatible.

    Pondera por cantidad de caracteres reconocidos de cada página para que un reverso casi vacío
    (p. ej. solo un sello) no penalice un anverso nítido. Los PDF con texto embebido real son legibles."""
    paginas = paginas or []
    con_calidad = [p["calidad"] for p in paginas if isinstance(p, dict) and isinstance(p.get("calidad"), dict)]
    embebidas = [p for p in paginas if isinstance(p, dict) and p.get("texto_embebido")]

    if not con_calidad:
        caracteres_txt = sum(1 for ch in (texto or "") if ch.isalnum())
        if embebidas and caracteres_txt >= 20:
            return {"legible": True, "confianza": 100, "nitidez": None, "contraste": None, "motivo": ""}
        if caracteres_txt < 20:
            return {
                "legible": False,
                "confianza": 0,
                "nitidez": None,
                "contraste": None,
                "motivo": "No se pudo leer texto suficiente del documento. Suba un escaneo o fotografía más nítida y bien iluminada.",
            }
        return {"legible": True, "confianza": 100, "nitidez": None, "contraste": None, "motivo": ""}

    total_chars = sum(int(m.get("caracteres", 0)) for m in con_calidad)
    pesos = [max(1, int(m.get("caracteres", 0))) if total_chars > 0 else 1 for m in con_calidad]
    suma_pesos = sum(pesos)

    confianza = int(round(sum(m.get("confianza", 0) * w for m, w in zip(con_calidad, pesos)) / suma_pesos))
    ratio_baja = sum(m.get("ratio_baja_conf", 0.0) * w for m, w in zip(con_calidad, pesos)) / suma_pesos
    nitidez = round(sum(m.get("nitidez", 0.0) * w for m, w in zip(con_calidad, pesos)) / suma_pesos, 1)
    contraste = int(round(sum(m.get("contraste", 0) * w for m, w in zip(con_calidad, pesos)) / suma_pesos))
    lado_menor = max(int(m.get("lado_menor", 0)) for m in con_calidad)

    # Si hubo páginas con texto embebido real junto a escaneos, sumar esos caracteres.
    if embebidas:
        total_chars = max(total_chars, sum(1 for ch in (texto or "") if ch.isalnum()))

    motivo = ""
    if total_chars < 20:
        motivo = "No se pudo leer texto suficiente del documento. Suba un escaneo o fotografía más nítida y bien iluminada."
    elif 0 < lado_menor < 400 or (0 < lado_menor < 500 and confianza < 85):
        motivo = (
            "La resolución de la imagen es demasiado baja para leerla con precisión. "
            "Suba el documento en mayor calidad."
        )
    elif confianza < 72 or (ratio_baja >= 0.45 and confianza < 80):
        motivo = (
            "El documento no tiene la nitidez suficiente para una lectura confiable (confianza OCR %d%%). "
            "Suba un escaneo o imagen de mayor calidad." % confianza
        )
    elif nitidez < 40.0 or (nitidez < 60.0 and confianza < 84):
        motivo = (
            "La imagen está borrosa o fuera de foco (nitidez %.0f, confianza OCR %d%%). "
            "Suba un escaneo o fotografía más nítida." % (nitidez, confianza)
        )
    elif contraste < 32 or (contraste < 45 and confianza < 84):
        motivo = (
            "El documento tiene muy bajo contraste o iluminación deficiente. "
            "Suba una copia más clara."
        )

    return {
        "legible": not motivo,
        "confianza": confianza,
        "nitidez": nitidez,
        "contraste": contraste,
        "motivo": motivo,
    }


def _final(respuesta):
    """Separa lo que se guarda (`campos`: solo texto) de la explicación de lo deducido (`inferencias`).
    Cada nota de una inferencia se suma a las advertencias ('fecha_emision: Fecha interpretada con ...')."""
    paginas_motor = (respuesta.get("motor") or {}).get("paginas") or []
    for destino in [respuesta] + respuesta.get("titulos", []):
        campos = destino.get("campos") or {}
        explicados = detalles(campos)
        destino["campos"] = valores(campos)
        destino["inferencias"] = explicados
        for clave, inferencia in explicados.items():
            aviso = "%s: %s." % (clave, inferencia["nota"])
            if inferencia["nota"] and aviso not in destino.setdefault("advertencias", []):
                destino["advertencias"].append(aviso)
        if destino is respuesta:
            destino["legibilidad"] = evaluar_legibilidad(paginas_motor, destino.get("texto") or "")
        else:
            indices = [i - 1 for i in (destino.get("paginas") or []) if 1 <= i <= len(paginas_motor)]
            subpaginas = [paginas_motor[i] for i in indices] if indices else paginas_motor
            destino["legibilidad"] = evaluar_legibilidad(subpaginas, destino.get("texto") or "")
    return respuesta


def _respaldo(respuesta, datos, documento):
    """Completa con Gemini los campos pendientes (si está activo) y lo deja anotado."""
    pendientes = respuesta.get("campos_pendientes") or []
    if not pendientes or datos.startswith(b"PK\x03\x04") or not respaldo_ia.activo():
        return
    leidos, modelo = respaldo_ia.completar(datos, mime(datos), documento, pendientes)
    if not leidos:
        return
    for clave, leido in leidos.items():
        respuesta["campos"][clave] = Inferencia(leido, corregido=True, fuente="IA (%s)" % modelo)
    respuesta["campos_ia"] = sorted(leidos)
    respuesta["campos_pendientes"] = [k for k in pendientes if k not in leidos]
    respuesta["advertencias"].append("Completado con IA (%s): %s. Verificar contra el documento." % (modelo, ", ".join(sorted(leidos))))


def _en_cascada(leer, nombre, datos, completos):
    """Lectura rápida; si quedan vacíos campos de `completos`, se repite con la lectura completa."""
    previa = getattr(REUSO, "lectura", None)
    if CASCADA and not (previa and previa[0] is datos and previa[1] == "completo"):
        respuesta = leer(nombre, datos, "rapido")
        campos = respuesta.get("campos") or {}
        if all(campos.get(k) for k in completos):
            return respuesta
    return leer(nombre, datos, "completo")


# ---------------------------------------------------------------------------
# Títulos y diplomas
# ---------------------------------------------------------------------------

def _resultado_titulo(textos):
    """Campos del anverso; el reverso (registro, sellos) solo completa los que falten.
    Si la primera página no se reconoce como anverso, se lee todo junto, como siempre."""
    texto = "\n\n".join(textos)
    if len(textos) > 1 and es_anverso(textos[0]):
        campos = extraer_campos(textos[0])
        completo = extraer_campos(texto)
        for clave, dato in completo.items():
            if dato and not campos.get(clave):
                campos[clave] = dato
        # Si el anverso cayó en el fallback DIPLOMA ACADEMICO (sin decirlo) y el reverso aclara PROVISION NACIONAL, prevalece este.
        if (campos.get("tipo") == "DIPLOMA ACADEMICO"
                and completo.get("tipo") == "TITULO EN PROVISION NACIONAL"
                and "DIPLOMA ACADEMICO" not in normalizar(textos[0])):
            campos["tipo"] = "TITULO EN PROVISION NACIONAL"
    else:
        campos = extraer_campos(texto)
    campos.update(campos_nombre(valor(campos["nombre_persona"])))
    categoria, documento = clasificar_titulo(campos, texto)
    requeridos = {
        "curso": ("nombre_persona", "nombre_titulo", "centro_formacion"),
        "idioma": ("nombre_persona", "idioma"),
        "experiencia": ("nombre_persona", "institucion"),
    }.get(categoria, CAMPOS_TITULO)
    pendientes = [k for k in requeridos if not campos.get(k)]
    advertencias = ["Revise los campos detectados antes de guardar."]
    emision, fin = (valor(campos.get(clave)) for clave in ("fecha_emision", "fecha_fin"))
    if emision and fin and datetime.strptime(emision, "%d/%m/%Y") < datetime.strptime(fin, "%d/%m/%Y"):
        advertencias.append("La fecha de emisión leída es anterior al fin del período. Revise ambas fechas.")
    sin_pendientes(advertencias, pendientes)
    return {"texto": texto, "categoria": categoria, "documento": documento, "campos": campos,
            "campos_pendientes": pendientes, "advertencias": advertencias}


def leer_titulo(nombre, datos):
    respuesta = _en_cascada(_leer_titulo, nombre, datos, CAMPOS_TITULO)
    _respaldo(respuesta, datos, "título o diploma académico")
    respuesta["campos"].update(campos_nombre(valor(respuesta["campos"].get("nombre_persona")) or ""))
    respuesta["categoria"], respuesta["documento"] = clasificar_titulo(respuesta["campos"], respuesta.get("texto") or "")
    aviso_ruta(respuesta, "titulo")
    return _final(respuesta)


def _nombre_del_archivo(titulos):
    """En un PDF con varios títulos de la misma persona (un CV escaneado), el nombre que más se repite corrige
    al que el OCR deformó ('DAUYTZA BATRICIA MACHIADO BORORIEL', letra manuscrita) y completa el que no se
    leyó (letra decorativa). Solo con un nombre repetido en 2+ títulos y parecido en un 70 % o más."""
    from collections import Counter
    nombres = Counter(valor(t["campos"].get("nombre_persona")) for t in titulos)
    nombres.pop("", None)
    if not nombres:
        return
    comun, veces = nombres.most_common(1)[0]
    if veces < 2:
        return
    fuente = "nombre de los demás títulos del archivo"
    for titulo in titulos:
        leido = valor(titulo["campos"].get("nombre_persona"))
        if leido == comun:
            continue
        if not leido:
            dato = Inferencia(comun, corregido=True, fuente=fuente,
                              nota="No se leyó el nombre; se tomó el de los demás títulos del archivo; verificar")
        elif distancia(leido, comun, int(0.3 * len(comun))) <= int(0.3 * len(comun)):
            dato = Inferencia(comun, literal=leido, interpretacion="%s = %s" % (leido, comun), corregido=True,
                              fuente=fuente, nota="Nombre leído con errores de OCR; se usó el de los demás títulos; verificar")
        else:
            continue  # Otro nombre: puede ser otra persona.
        titulo["campos"]["nombre_persona"] = dato
        titulo["campos"].update(campos_nombre(comun))
        titulo["campos_pendientes"] = [k for k in titulo["campos_pendientes"] if k != "nombre_persona"]
        sin_pendientes(titulo["advertencias"], titulo["campos_pendientes"])


def _leer_titulo(nombre, datos, modo):
    """Un PDF por título es lo esperado. Si trae varios (CV escaneado completo), la respuesta de siempre
    es la del primero y 'titulos' trae cada uno con sus páginas, sin mezclar datos entre títulos."""
    texto, detalle = leer_texto(datos, modo=modo)
    textos = detalle.get("textos") or [texto]
    grupos = agrupar_titulos(textos) if len(textos) > 1 else [[0]]
    if len(grupos) == 1:
        respuesta = {"ok": True, "tipo_documento": "titulo", **_resultado_titulo(textos)}
    else:
        titulos = [{"paginas": [i + 1 for i in grupo], **_resultado_titulo([textos[i] for i in grupo])}
                   for grupo in grupos]
        _nombre_del_archivo(titulos)
        primero = titulos[0]
        respuesta = {"ok": True, "tipo_documento": "titulo", "texto": texto, "campos": dict(primero["campos"]),
                     "campos_pendientes": primero["campos_pendientes"], "advertencias": list(primero["advertencias"]),
                     "titulos": titulos}
        respuesta["advertencias"].append(
            "El archivo contiene %d títulos; los campos son del primero (páginas %s). Lo esperado es un PDF por título."
            % (len(titulos), ", ".join(map(str, primero["paginas"]))))
    if detalle.get("paginas_pdf", 0) > MAX_PAGINAS:
        respuesta["advertencias"].append("Solo se leyeron las primeras %d de %d páginas." % (MAX_PAGINAS, detalle["paginas_pdf"]))
    respuesta["motor"] = {k: v for k, v in detalle.items() if k != "textos"}
    return respuesta


# ---------------------------------------------------------------------------
# Cédula de identidad y certificado de nacimiento
# ---------------------------------------------------------------------------

def leer_carnet(nombre, datos):
    respuesta = _en_cascada(_leer_carnet, nombre, datos, ("ci", "nombre_persona", "fecha_nacimiento", "fecha_emision", "fecha_vencimiento"))
    _respaldo(respuesta, datos, "cédula de identidad")
    respuesta["categoria"] = "identidad"
    campos = respuesta["campos"]
    extranjero = valor(campos.get("ci") or "").startswith("E-") or campos.get("resolucion_migratoria") \
        or campos.get("tipo_permanencia") or "EXTRANJERO" in normalizar(respuesta.get("texto") or "")
    respuesta["documento"] = "CEDULA DE EXTRANJERO" if extranjero else "CEDULA DE IDENTIDAD"
    campos["domicilio"] = campos.get("direccion") or ""  # nombre anterior del campo: lo leen MUKE y otros clientes
    aviso_ruta(respuesta, "identidad")
    return _final(respuesta)


def _leer_carnet(nombre, datos, modo):
    texto, detalle = leer_texto(datos, con_pares=True, modo=modo)
    respuesta = resultado_documento("carnet", texto, extraer_carnet)
    campos, advertencias = respuesta["campos"], respuesta["advertencias"]
    respuesta["mrz"] = completar_con_mrz(campos, advertencias, texto, detalle.get("paginas") or [])
    respuesta["campos_pendientes"] = [k for k in ("ci", "nombre_persona", "fecha_nacimiento") if not campos.get(k)]
    sin_pendientes(advertencias, respuesta["campos_pendientes"])
    respuesta["motor"] = detalle
    return respuesta


def leer_nacimiento(nombre, datos):
    texto, detalle = leer_texto(datos)
    respuesta = resultado_documento("certificado-nacimiento", texto, extraer_nacimiento)
    _respaldo(respuesta, datos, "certificado de nacimiento")
    respuesta["motor"] = detalle
    respuesta["categoria"] = "nacimiento"
    respuesta["documento"] = "CERTIFICADO DE NACIMIENTO"
    aviso_ruta(respuesta, "nacimiento")
    return _final(respuesta)


# ---------------------------------------------------------------------------
# Detección automática
# ---------------------------------------------------------------------------

def leer_administrativo(nombre, datos):
    texto, detalle = leer_texto(datos)
    advertencias = []
    if detalle.get("paginas_pdf", 0) > MAX_PAGINAS:
        advertencias.append("Solo se leyeron las primeras %d de %d páginas." % (MAX_PAGINAS, detalle["paginas_pdf"]))
    return _final({
        "ok": True,
        "tipo_documento": "administrativo",
        "categoria": "otros",
        "documento": documento_administrativo(texto) or "DOCUMENTO ADMINISTRATIVO",
        "texto": texto,
        "campos": {},
        "campos_pendientes": [],
        "advertencias": advertencias,
        "motor": {k: v for k, v in detalle.items() if k != "textos"},
    })


def leer_auto(nombre, datos):
    """Detecta el documento y lo lee con el lector que le corresponde, sin volver a hacer OCR."""
    REUSO.lectura = (datos, "completo", leer_crudo(datos, "completo"))
    try:
        texto, _ = leer_texto(datos, con_pares=True)
        ruta = detectar(texto)
        respuesta = LECTORES["/ocr/" + ruta](nombre, datos)
    finally:
        REUSO.lectura = None
    respuesta["ruta_detectada"] = ruta
    return respuesta


LECTORES = {
    "/ocr": leer_titulo,  # compatibilidad con los módulos de títulos
    "/ocr/titulo": leer_titulo,
    "/ocr/carnet": leer_carnet,
    "/ocr/certificado-nacimiento": leer_nacimiento,
    "/ocr/administrativo": leer_administrativo,
    "/ocr/auto": leer_auto,  # detecta título, carnet o certificado de nacimiento
}
