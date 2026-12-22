# Tilcayo para agentes

Guía para un agente o un sistema que envía documentos a Tilcayo y usa lo que devuelve. La instalación está en
[INSTALAR.md](INSTALAR.md).

## Qué hace

Recibe un PDF o una imagen de un título, diploma, certificado de curso, cédula de identidad o certificado de
nacimiento boliviano. Devuelve el texto leído, los datos detectados y la categoría del documento. No guarda nada:
cada petición se lee y se descarta.

## Reglas

- **Los documentos tienen datos personales.** No los copie a logs, repositorios, tickets ni servicios externos.
  Tilcayo tampoco escribe el texto ni los campos en su registro.
- **Lo leído es una propuesta, no un dato verificado.** Mírelo junto con `campos_pendientes`, `advertencias` y
  `fecha_nota`. Si hay avisos, una persona debe revisar el documento antes de guardar.
- No reintente en bucle. Si recibe 503, espere unos segundos y vuelva a intentar **una** vez.
- Un documento por petición. Si el tipo es conocido, use su ruta. Si no, use `/ocr/auto`.

## Llamada

```
POST http://<host>:8766/ocr/auto?nombre=documento.pdf
Content-Type: application/octet-stream
X-Api-Key: <clave>            # solo si el servidor define TILCAYO_API_KEY
<bytes del archivo>
```

- El cuerpo son los **bytes crudos** del archivo, no multipart ni base64.
- `nombre` solo sirve para saber la extensión: docx, pdf, png, jpg, jpeg, tif, tiff, bmp o webp.
- Tamaño máximo: 20 MB. Un PDF se lee hasta su página 30 (`TILCAYO_MAX_PAGINAS`).
- Tiempo típico en CPU: entre 2 y 4 s por página; un PDF de 18 páginas tarda unos 50 s (25 s con GPU). Ponga un
  tiempo de espera de 300 s en el cliente.

| Ruta | Para |
|---|---|
| `GET /salud` | Saber si está encendido: `{"ok": true, "motor": "tilcayo", "procesos": 2, "hilos": 4, "nucleos": 8, "ia": false}`; en Windows agrega `rendimiento_windows` |
| `POST /ocr/auto` | Tipo desconocido: lo detecta y agrega `ruta_detectada` (`titulo`, `carnet`, `certificado-nacimiento` o `administrativo`) |
| `POST /ocr/titulo` | Título en provisión nacional, diploma académico, posgrado, bachillerato, certificado de curso o idioma, o constancia de experiencia |
| `POST /ocr/carnet` | Cédula de identidad o de extranjero (anverso, reverso o ambos en un PDF) |
| `POST /ocr/certificado-nacimiento` | Certificado de nacimiento |
| `POST /ocr/administrativo` | Hojas de vida, registros SIGEP y tributarios. Devuelve el texto sin campos estructurados. En DOCX lee el texto del cuerpo, los encabezados y las tablas |
| `POST /ocr` | Igual que `/ocr/titulo`; se mantiene por compatibilidad |

Ejemplos:

```bash
curl -s http://127.0.0.1:8766/salud
curl -s -X POST --data-binary @titulo.pdf -H "X-Api-Key: $CLAVE" \
     "http://127.0.0.1:8766/ocr/auto?nombre=titulo.pdf"
```

```python
import json, urllib.request
datos = open("titulo.pdf", "rb").read()
pedido = urllib.request.Request("http://127.0.0.1:8766/ocr/auto?nombre=titulo.pdf", datos,
                                {"Content-Type": "application/octet-stream", "X-Api-Key": CLAVE})
respuesta = json.load(urllib.request.urlopen(pedido, timeout=120))
```

## Respuesta

Ejemplo con datos ficticios:

```json
{
  "ok": true,
  "ruta_detectada": "titulo",
  "tipo_documento": "titulo",
  "categoria": "pregrado",
  "documento": "TITULO EN PROVISION NACIONAL",
  "texto": "Serie \"B\" ... a los 29dias del mes de Julio del año Des mif Venticingo ...",
  "campos": {
    "nombre_persona": "JUAN PEREZ MAMANI",
    "nombre_titulo": "LICENCIADO EN LA CARRERA DE INGENIERIA DE SISTEMAS",
    "nivel": "LICENCIATURA",
    "tipo": "TITULO EN PROVISION NACIONAL",
    "serie": "B-000123",
    "fecha_emision": "29/07/2025",
    "fecha_texto": "",
    "ci": "",
    "centro_formacion": "UNIVERSIDAD AMAZONICA DE PANDO",
    "departamento": "PANDO"
  },
  "inferencias": {
    "fecha_emision": {"valor": "29/07/2025", "literal": "29 DIAS DEL MES DE JULIO DEL ANO DES MIF VENTICINGO",
                      "interpretacion": "29 · JULIO = 07 · DES MIF VENTICINGO = 2025", "corregido": true,
                      "fuente": "", "nota": "Fecha interpretada con corrección de OCR; verificar"},
    "departamento": {"valor": "PANDO", "literal": "COBIJA", "interpretacion": "COBIJA = PANDO",
                     "corregido": false, "fuente": "lugar de emisión", "nota": ""}
  },
  "campos_pendientes": [],
  "advertencias": ["Revise los campos detectados antes de guardar.",
                   "fecha_emision: Fecha interpretada con corrección de OCR; verificar."],
  "motor": {"paginas": [...], "paginas_pdf": 2},
  "segundos": 5.2
}
```

| Campo | Qué es |
|---|---|
| `ok` | `true` si se pudo leer. Con `false` viene `mensaje` |
| `categoria` | `pregrado`, `posgrado`, `bachillerato`, `curso`, `idioma`, `experiencia`, `identidad`, `nacimiento` u `otros` |
| `documento` | Nombre del documento: `DIPLOMA ACADEMICO`, `TITULO EN PROVISION NACIONAL`, `DIPLOMA ACADEMICO · MAESTRIA`, `CERTIFICADO`, `CEDULA DE IDENTIDAD`, `CEDULA DE EXTRANJERO`, `CERTIFICADO DE NACIMIENTO`, `REVERSO DE TITULO` o vacío |
| `texto` | Todo el texto leído, en orden de lectura |
| `campos` | Datos detectados, solo texto: es lo que se guarda. Si un dato no está, viene como cadena vacía |
| `inferencias` | Solo de los datos deducidos: `{valor, literal, interpretacion, corregido, fuente, nota}`. Muestre `literal` e `interpretacion` a la persona que revisa |
| `campos_pendientes` | Datos obligatorios que no se pudieron leer. Pídalos a una persona |
| `advertencias` | Avisos para la revisión: correcciones, MRZ distinta del texto o «Parece …: use la ruta …» |
| `legibilidad` | Evaluación de calidad del escaneo: `{"legible": bool, "confianza": 0..100, "nitidez": float\|null, "contraste": int\|null, "motivo": str}`. Si `legible` es `false`, pedir un PDF o imagen de mejor calidad |
| `titulos` | Solo si un PDF trae varios títulos: una entrada por título, con `paginas`, `campos`, `inferencias`, `campos_pendientes` y `advertencias`. Si el nombre de un título salió deformado o no se leyó, se usa el que se repite en los demás títulos del archivo (marcado en `inferencias` para verificar) |
| `mrz` | Solo en carnets: `{"valida": bool, "lineas": [...]}`. Si es válida, CI y fechas salen de ella |
| `campos_ia` | Solo si está encendido el respaldo de IA: datos que completó Gemini |
| `segundos` | Tiempo de la lectura |

Las fechas vienen como `dd/mm/aaaa`.

### Campos por tipo

- **Título:** `nombre_persona`, `nombre_titulo`, `nivel` (`LICENCIATURA`, `TECNICO SUPERIOR`, `DIPLOMADO`,
  `MAESTRIA`…), `tipo`, `serie`, `fecha_emision`, `fecha_texto` (solo mes y año, cuando falta el día), `ci`,
  `centro_formacion` y `departamento` (donde se emitió). Los obligatorios son
  `nombre_persona`, `nombre_titulo`, `fecha_emision` y `serie`.
- **Curso o seminario:** `nombre_titulo` es el nombre del evento y `centro_formacion` identifica al organizador.
  `duracion_horas` se devuelve como texto numérico con punto decimal. `fecha_inicio` y `fecha_fin` se extraen
  cuando el período consta en el documento. La fecha de emisión se lee por separado. Los campos requeridos son
  `nombre_persona`, `nombre_titulo` y `centro_formacion`.
- **Certificado de idioma:** `idioma` y `nivel` (p. ej. `B2`), cuando constan en el certificado.
- **Constancia de experiencia:** `institucion`, `cargo`, `asignatura`, `fecha_inicio` y `fecha_fin`, según el texto.
- **Carnet:** `ci`, `complemento`, `expedido`, `nombres`, `apellido_paterno`, `apellido_materno`, `apellidos`,
  `nombre_persona`, `fecha_nacimiento`, `fecha_emision`, `fecha_vencimiento`, `lugar_nacimiento`, `nacionalidad`,
  `direccion` (leída de «DOMICILIO» o «DIRECCIÓN»; se repite en `domicilio` por compatibilidad), `estado_civil`, `sexo`, `profesion`, `departamento` (de expedición, por la sigla del carnet
  antiguo) y, del lugar de nacimiento («COCHABAMBA-AYOPAYA-COCAPATA»), `departamento_nacimiento`,
  `provincia_nacimiento` y `localidad_nacimiento`. Las cédulas de extranjero traen además
  `resolucion_migratoria` y `tipo_permanencia`. Los obligatorios son `ci`, `nombre_persona` y `fecha_nacimiento`.
- **Certificado de nacimiento:** `nombre_persona`, `nombres`, `apellido_paterno`, `apellido_materno` (separados
  solo si las dos últimas palabras coinciden con los apellidos del padre y de la madre), `fecha_nacimiento`
  (comparada con la fecha en letras), `sexo`, `nacionalidad`, `lugar_nacimiento` con `departamento_nacimiento`,
  `provincia_nacimiento` y `localidad_nacimiento`, `nombre_padre`, `nombre_madre`, `oficialia`, `libro`,
  `partida`, `folio`, `departamento`, `provincia` y `localidad` (de la oficialía donde se inscribió),
  `fecha_inscripcion` (fecha de partida), `fecha_emision` y `lugar_emision`. El formulario R-62 del SERECI se
  lee por secciones; otros formatos, por rótulos.

### Datos deducidos (`inferencias`)

Muchos títulos dicen «a los veintinueve días del mes de julio del año dos mil veinticinco». Tilcayo la convierte a
`fecha_emision` y tolera errores del OCR: «Des mif Venticingo» se lee como 2025. Lo mismo hace con la universidad
(«Amaxónica»), el departamento («Cobija» → Pando; «PD» → Pando) y la nacionalidad («BRASIE» → BRASIL).
Para que alguien pueda comprobarlo, cada dato deducido trae en `inferencias`:

- `literal`: lo que dice el documento, tal como lo leyó el OCR.
- `interpretacion`: el valor que se le dio a cada parte.
- `fuente`: de dónde salió (lugar de emisión, sigla del CI, universidad, MRZ…).
- `corregido` y `nota`: si hubo que tolerar errores. En ese caso, muestre el literal a la persona antes de guardar.

## Errores

| Código | Cuándo | Qué hacer |
|---|---|---|
| 400 | Formato no soportado, archivo vacío, mayor a 20 MB o incompleto | Corregir el archivo. No reintentar |
| 401 | Falta la cabecera `X-Api-Key` o es incorrecta | Revisar la clave |
| 404 | Ruta inexistente | Revisar la URL |
| 503 | El OCR está ocupado o una página superó el tiempo límite | Esperar unos segundos y reintentar una sola vez |
| 500 | Falla al leer, por ejemplo un PDF dañado | Mostrar `mensaje` a la persona |

Todas las respuestas de error vienen como `{"ok": false, "mensaje": "..."}`.

## Prueba rápida

```bash
.venv/bin/python pruebas/medir.py --url http://127.0.0.1:8766 auto:titulo.pdf carnet:ci.jpg
```
