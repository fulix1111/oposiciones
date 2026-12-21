# Oposiciones Asturias y España

Web sencilla + recolector diario del BOE y del BOPA, todo gratis con GitHub.

## Puesta en marcha (10 minutos)
1. Crea un repositorio en GitHub y sube el contenido de esta carpeta (rama `main`).
2. En **Settings → Pages**, en *Source* elige **GitHub Actions**.
3. En **Actions → Actualizar oposiciones → Run workflow**, rellena el histórico con `desde` = `2023-01-01` (o la fecha que quieras). Tarda un rato: una consulta por día, con pausa.
4. Tu web quedará en `https://TU-USUARIO.github.io/NOMBRE-DEL-REPO/`.
5. Desde ahí se actualiza sola cada día. Para rellenar más años, repite el paso 3 con otras fechas.

## Qué recoge
- **BOE**: API oficial de datos abiertos (sumario diario, sección II.B «Oposiciones y concursos»). Incluye también muchas convocatorias de ayuntamientos asturianos, que publican su extracto en el BOE.
- **BOPA**: lector preparado, pero **hay que validarlo** (ver abajo).

## Importante
- El plazo mostrado es una **estimación** (20 días hábiles tras la publicación). El plazo real está en las bases.
- Tipo, grupo y plazas se deducen del título de la convocatoria; algunas saldrán como «Otras» o «ver bases».
- Sueldos y temarios de las fichas son orientativos.

## Validar el BOPA
El Principado publica el BOPA como datos abiertos (XML anual en datos.gob.es, «Disposiciones publicadas en el BOPA»).
- Histórico: descarga el XML del año y ejecuta `python recolector/recolector.py --bopa-xml RUTA_O_URL.xml --sin-boe`. Imprime el primer registro leído: comprueba que título, fecha y enlace son correctos.
- Diario: si encuentras una URL diaria con el sumario en XML, guárdala en *Settings → Secrets and variables → Actions → Variables* como `BOPA_URL_DIA`, usando `{y}`, `{m}` y `{d}` para año, mes y día.
