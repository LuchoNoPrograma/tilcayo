# Tilcayo

Servicio local de OCR para títulos, carnets, certificados de nacimiento y documentos administrativos. Motor RapidOCR PP-OCRv6 sobre
ONNX Runtime, **solo CPU**, con los modelos incluidos en el paquete (no descarga nada al arrancar).
No usa torch ni Docling: unos 410 MB en disco y menos de 1 GB de RAM con 2 procesos.

- Instalarlo en una VM: [INSTALAR.md](INSTALAR.md).
- Usarlo desde un agente o un sistema (contrato, campos, ejemplos): [AGENTES.md](AGENTES.md).

## Contrato (igual que OcrDocling)

| Método | Ruta | Uso |
|---|---|---|
| GET | `/salud` | Estado del servicio |
| POST | `/ocr?nombre=x.pdf` | Título (compatibilidad) |
| POST | `/ocr/titulo?nombre=x.pdf` | Título, diploma, certificado o constancia de experiencia |
| POST | `/ocr/carnet?nombre=x.jpg` | Cédula de identidad |
| POST | `/ocr/certificado-nacimiento?nombre=x.pdf` | Certificado de nacimiento |
| POST | `/ocr/administrativo?nombre=x.docx` | Hoja de vida, registro de beneficiario o registro tributario |
| POST | `/ocr/auto?nombre=x.pdf` | Detecta el tipo y usa el lector que corresponde (agrega `ruta_detectada`) |

El cuerpo son los bytes del archivo: PDF, DOCX, PNG, JPG, TIFF, BMP o WEBP, hasta 20 MB. La respuesta es
`{"ok", "tipo_documento", "texto", "campos", "campos_pendientes", "advertencias"}`. Tilcayo agrega
`mrz` (en carnets), `motor` (giro, regiones y tiempo por página) y `segundos`.

`categoria` clasifica lo leído: `pregrado` (licenciatura, técnico, provisión nacional), `posgrado` (diplomado,
especialidad, maestría, doctorado), `bachillerato`, `curso` (certificado sin grado), `idioma`, `experiencia`, `identidad`, `nacimiento` u
`otros` (reversos y documentos no reconocidos). `documento` dice cuál es: `DIPLOMA ACADEMICO`,
`TITULO EN PROVISION NACIONAL`, `DIPLOMA ACADEMICO · MAESTRIA`, `CEDULA DE EXTRANJERO`, `REVERSO DE TITULO`…

`campos` trae solo texto: es lo que se guarda. `inferencias` explica cada dato que Tilcayo dedujo, con
`{valor, literal, interpretacion, corregido, fuente, nota}`:

| Campo | Ejemplo de `literal` → `interpretacion` | `fuente` |
|---|---|---|
| `fecha_emision` | `29 DIAS DEL MES DE JULIO DEL ANO DES MIF VENTICINGO` → `29 · JULIO = 07 · DES MIF VENTICINGO = 2025` | |
| `centro_formacion` | `UNIVERSIDAD AMAXONICA DE PANDO` → `… = UNIVERSIDAD AMAZONICA DE PANDO` | lista de universidades |
| `departamento` (título) | `COBIJA PANDP` → `COBIJA = PANDO · PANDP = PANDO` | lugar de emisión, Dirección Departamental o universidad |
| `departamento` (carnet) | `PD` → `PD = PANDO` | sigla de expedición del CI |
| `lugar_nacimiento` (carnet) | `COCHABAMBA-AYOPAYA-COCAPATA` → `COCHABAMBA = departamento · AYOPAYA = provincia · COCAPATA = localidad` | orden del carnet; llena `departamento_nacimiento`, `provincia_nacimiento` y `localidad_nacimiento` |
| `ci`, fechas del carnet | | MRZ con dígitos de control válidos |

`interpretacion` solo viene cuando hay algo que explicar (números en letras, un lugar, una corrección); una fecha como «12 DE AGOSTO DE 1983» trae solo `literal`. `corregido: true` significa que se toleraron errores del OCR; su `nota` también va a `advertencias`
(`fecha_emision: Fecha interpretada con corrección de OCR; verificar.`).

Lo esperado es un PDF por título (anverso y reverso). Si el PDF trae varios títulos, por ejemplo un CV
escaneado completo, la respuesta de siempre corresponde al primero. Además agrega `titulos`: una entrada
por título, con sus `paginas`, `campos`, `campos_pendientes` y `advertencias`. Los datos salen del anverso;
el reverso solo completa los que falten. Se leen hasta `TILCAYO_MAX_PAGINAS` páginas.

## Cómo lee

1. Barrido: detecta cajas de texto sin reconocer, corrige el giro de 90/180/270° y agrupa el texto en
   regiones (columnas, bloques del carnet).
2. Cada región se recorta, se amplía si el texto es chico y se lee aparte.
3. Pares rótulo-valor por geometría (`FECHA DE NACIMIENTO: 02/09/1983`), aunque el rótulo esté deformado.
4. Carnet nuevo: la MRZ del reverso se valida con sus dígitos de control. Si es válida, manda sobre CI,
   nacimiento y vencimiento.
5. PDF: usa el texto embebido de la página si lo tiene; si no, cada página va a un proceso.

Las peticiones se atienden en paralelo, sin candado global, en un pool de `TILCAYO_PROCESOS` procesos.

## Uso

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python servicio.py
.venv/bin/python pruebas/medir.py carnet:ci.jpg titulo:titulo.pdf          # en paralelo
.venv/bin/python pruebas/medir.py --cola carnet:ci.jpg titulo:titulo.pdf   # uno tras otro
```

## Arranque automático (local, Linux)

Servicio de usuario de systemd en `~/.config/systemd/user/tilcayo.service`: arranca al encender el equipo
(con `loginctl enable-linger`, aun sin iniciar sesión), se reinicia si se cae y al detenerse no deja procesos OCR.
En local usa 1 proceso (`TILCAYO_PROCESOS=1`, ~250 MB de RAM).

```bash
systemctl --user status tilcayo        # estado
systemctl --user restart tilcayo       # tras cambiar el código
systemctl --user disable --now tilcayo # quitar el arranque automático
journalctl --user -u tilcayo -f        # registro
curl http://127.0.0.1:8766/salud
```

## Variables de entorno

| Variable | Defecto | |
|---|---|---|
| `TILCAYO_HOST` / `TILCAYO_PORT` | `127.0.0.1` / `8766` | |
| `TILCAYO_API_KEY` | vacío | Si se define, exige la cabecera `X-Api-Key` |
| `TILCAYO_PROCESOS` | `2` | Documentos leídos a la vez |
| `TILCAYO_HILOS` | `4` | Hilos de ONNX por proceso. Procesos × hilos ≤ núcleos |
| `TILCAYO_NUCLEOS` | `auto` | Solo Windows: en un procesador híbrido el OCR usa solo los núcleos rápidos; `todos` lo desactiva |
| `TILCAYO_TIEMPO_LIMITE` | `60` | Segundos por página; al superarlo responde 503 |
| `TILCAYO_MAX_PAGINAS` | `30` | Páginas de un PDF que se leen (un CV con todos sus títulos ronda las 20) |
| `TILCAYO_CASCADA` | `0` | `1`: lectura rápida y, si faltan datos, completa. Medido el 04/12/2026 en 49 documentos: 63 % más lenta (casi todos los títulos escalan por la serie y `/ocr/auto` lee dos veces). No activarla |
| `TILCAYO_GEMINI_KEY` | vacío | Respaldo IA **apagado** mientras esté vacío |
| `TILCAYO_GEMINI_MODELOS` | `gemini-3.5-flash-lite,gemini-3.1-flash-lite` | Orden de prueba |

El respaldo IA solo pide a Gemini los campos que quedaron pendientes, y lo deja anotado en `campos_ia`
y en `advertencias`. Al encenderlo, el documento sale del servidor hacia Google.

## Arquitectura

```
servicio.py            HTTP (rutas, clave, tamaños, errores)
  └─ rutas.py          una función por ruta: lee, extrae, clasifica y arma la respuesta (campos + inferencias)
       ├─ lectura.py   archivo → texto: PDF embebido o OCR en el pool de procesos (motor.py)
       ├─ lectores/    texto → campos, por tipo: titulo, carnet, nacimiento; clasificar (categoría y ruta)
       │    └─ inferencia/   deducciones reutilizables, cada una devuelve una Inferencia
       │         fechas, numeros (años en letras), lugares (departamento, país), instituciones, mrz,
       │         difuso (una sola regla de tolerancia), texto (normalización)
       │              └─ catalogos/   datos puros: meses, números, grados, universidades, departamentos, países
       └─ respaldo_ia.py  Gemini, apagado por defecto
```

Las dependencias van hacia abajo: un catálogo no importa nada; una inferencia no sabe de títulos ni de HTTP.

Cómo crecer:

- **Reconocer algo nuevo** (una universidad, un municipio, una sigla): agregarlo en `catalogos/`. La tolerancia a
  errores del OCR ya la aplica `inferencia/difuso.py`.
- **Deducir un dato nuevo** (provincia, carrera): una función en `inferencia/` que devuelva `Inferencia`, usada
  desde el lector que corresponda. Si el dato no necesita explicación, basta con devolver un texto.
- **Un tipo de documento nuevo**: un módulo en `lectores/`, su función en `rutas.py` y su marca en
  `lectores/clasificar.py` para `/ocr/auto`.
- Cada caso nuevo se agrega a `pruebas/test_inferencia.py` con texto inventado que lo reproduzca.

## Pruebas

```bash
.venv/bin/python pruebas/test_inferencia.py     # inferencias con casos sintéticos, sin OCR (segundos)
# Regresión con documentos reales: guarda la salida de referencia y luego compara (el OCR queda en caché).
.venv/bin/python pruebas/regresion.py guardar  --muestras lista.txt --cache resultados/cache --salida resultados/antes
.venv/bin/python pruebas/regresion.py comparar --muestras lista.txt --cache resultados/cache --salida resultados/despues --base resultados/antes
```

`lista.txt`, la caché y las salidas tienen datos personales: van en `resultados/` o fuera del repositorio.

Los documentos reales no se versionan (`muestras/` y `resultados/` están en `.gitignore`).
