# Fábrica Stock

Aplicación web de inventario de productos construida con **Django, SQLite, htmx y
Tailwind CSS**, con tipografía **Inter**. Incluye búsqueda dinámica, edición de
stock en línea y carga de reportes exportados desde JasperReports.

Sin precios, sin sucursales y sin SKU: la identidad de cada producto es la
combinación **familia + producto + variación**, tal como llega en el reporte.

Todo el sitio exige iniciar sesión y cada cambio de stock queda firmado con el
usuario, la IP y el navegador desde donde se hizo.

## Requisitos

- Python 3.12 o superior
- Node.js 18+ (solo si vas a recompilar los estilos de Tailwind)

## Puesta en marcha

### Windows (PowerShell)

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py importar_stock
python manage.py runserver
```

### Linux / macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py importar_stock
python manage.py runserver
```

Abre <http://127.0.0.1:8000/>. La app pide usuario y contraseña; el superusuario
que acabas de crear sirve para entrar y para gestionar las cuentas en `/admin/`.

El comando `importar_stock` usa por defecto `datos/test_stock.txt`, que contiene
126 productos reales de ejemplo. También puedes pasar otra ruta:

```bash
python manage.py importar_stock "C:/ruta/Stock_de_Inventarios_Actuales.txt"
```

## Acceso y usuarios

La aplicación no tiene autorregistro: las cuentas se crean desde `/admin/`
(**Usuarios → Añadir**). El primer usuario se crea por consola:

```bash
python manage.py createsuperuser
```

- Todo el sitio está detrás de `/login/`; una petición sin sesión se redirige
  allí y, al entrar, vuelve a la página que se estaba abriendo.
- Las peticiones de htmx sin sesión reciben `401` con `HX-Redirect`, así que el
  navegador recarga en la pantalla de acceso en lugar de incrustar el formulario
  dentro de una fila o un modal.
- La sesión dura **12 horas deslizantes** y se cierra al cerrar el navegador. En
  un equipo compartido, el turno siguiente no hereda la sesión del anterior.
- El botón **Cerrar sesión** está en la tarjeta inferior del menú lateral.
- Cada movimiento guarda el usuario, su nombre en ese momento, la IP y el
  navegador. Si después se elimina la cuenta, el historial conserva el nombre y
  muestra **Sistema** solo en los movimientos sin usuario (importaciones por
  consola y registros anteriores a esta función).
- La IP se toma de la conexión (`REMOTE_ADDR`). Si la app está detrás de un
  proxy de confianza, activa `CONFIAR_EN_X_FORWARDED_FOR = True` en
  `core/settings.py`; por defecto se ignora ese encabezado para que nadie pueda
  falsificar su IP.

## Importación de stock

Formato esperado (delimitado por `|`, `;`, tabulador o coma):

```
Familia|Producto|Variacion
CHEESECAKE|CHEESECAKE TRADICIONAL|PX
```

- Las filas se identifican por `familia + producto + variación`, normalizados
  (sin acentos, sin distinguir mayúsculas y colapsando espacios).
- `null`, `NULL` o una variación vacía se guardan como *sin variación*.
- Si el reporte trae columnas numéricas adicionales se **suman** para obtener
  el stock único de la aplicación; las columnas llamadas `Total` se ignoran.
- Reimportar el mismo archivo **no duplica** productos: actualiza los existentes
  y crea los nuevos.
- Las familias nuevas se crean automáticamente.

La importación también está disponible desde la interfaz con el botón
**Importar stock**, que muestra un resumen y recarga la tabla.

## Exportación de stock

El botón **Exportar stock** de la cabecera de Inventario descarga un archivo
`stock-AAAA-MM-DD.xlsx` con una fila por producto activo:

- Familia, producto, variación, stock actual y estado.
- Encabezado fijo con autofiltro, columnas ajustadas y formato numérico.

## Producción del día

Las sumas de stock (botón **Añadir** del buscador y `+` de la tabla) se
registran con origen **Producción**. Cada suma muestra un aviso con
**Deshacer** durante unos segundos; al deshacerla se registra un movimiento de
origen **Deshacer** y el stock vuelve a su valor anterior. Desde **Movimientos**,
el botón **Exportar día** descarga `produccion-AAAA-MM-DD.xlsx` con el día que
estés consultando:

- Hoja **Resumen**: familia, producto, variación, stock al inicio, añadido hoy,
  otros cambios y stock al cierre.
- Hoja **Detalle**: cada suma con hora, stock antes, unidades añadidas, stock
  después y el usuario que la registró.

Solo cuentan como *añadido* las sumas de producción; las ediciones, los
deshaceres y las remisiones aparecen en **Otros cambios**, de forma que
`inicio + añadido + otros = cierre`. Los productos eliminados siguen
apareciendo con la foto guardada en el historial. Un día sin producción genera
un libro válido con los encabezados y nada más.

## Remisiones

El módulo **Remisiones** del menú carga órdenes de despacho exportadas desde
JasperReports (`.xls`) o libros de Excel modernos (`.xlsx`):

```
Familia | Producto | Variación | CEDRITOS | CALLE 109 | … | CHIA
CHEESECAKE | CHEESECAKE TRADICIONAL | PX | 3 | 0 | … | 1
```

- La cabecera puede estar en cualquier fila inicial; se reconocen las columnas
  `Familia`, `Producto` y `Variación`.
- Se **suman todas las columnas de sucursales** posteriores a la variación; las
  columnas tipo `Total` se ignoran.
- Las filas repetidas del mismo producto se agrupan y sus unidades se suman.
- Al subir el archivo se muestra una **previsualización**: stock actual, unidades
  de la remisión, stock resultante y faltante. El stock solo cambia al pulsar
  **Aplicar remisión**.
- Solo se descuentan productos que ya existen en el inventario. Los productos
  del archivo que no están en la base se informan y se ignoran: **nunca se crean**.
- Si la remisión supera el stock, el producto queda en 0 y las unidades que no se
  pudieron descontar se registran como faltante.
- Se guarda el hash del archivo: volver a subir una remisión ya aplicada se
  rechaza para no descontar dos veces.
- Cada remisión aplicada queda en el historial con su detalle y alimenta el
  historial de cambios de stock (por lo que influye en el orden de Magic).
- Eliminar un producto desde el admin no rompe las remisiones: la línea se
  conserva marcada como *Eliminado*, ya no descuenta stock y sus unidades se
  cuentan como faltante.

## Movimientos

El módulo **Movimientos** (en el menú lateral y con el enlace *Ver movimientos
del día* en Inventario) muestra qué productos cambiaron de stock cada día.

- Selector de día con botones **Hoy/Ayer**, flechas de día anterior/siguiente y
  un campo de fecha. No permite avanzar más allá de hoy.
- Resumen del día: productos distintos modificados, número de cambios y
  unidades sumadas y descontadas.
- Cada fila es un cambio individual: hora, producto (familia · variación),
  stock antes, diferencia, stock después, **origen** (edición, producción,
  suma de stock, deshacer, remisión, importación o sin especificar) y
  **usuario** con la IP debajo.
- Paginación de 50 cambios. En móvil la tabla se sustituye por tarjetas que
  muestran el usuario y la IP bajo el origen.
- Cada movimiento guarda una foto del nombre, familia y variación, por lo que
  el historial sigue visible aunque el producto se elimine.

## Respaldos

El módulo **Respaldos** (en el menú lateral) genera un único archivo
`respaldo-AAAA-MM-DD-HHMMSS.zip` con:

- `db-AAAA-MM-DD-HHMMSS.sqlite3`: copia consistente de la base de datos
  (productos, movimientos, remisiones e historial).
- `stock-AAAA-MM-DD.xlsx`: el stock exportado a Excel en ese momento.
- `LEEME.txt`: instrucciones para restaurar.

Los respaldos se guardan en la carpeta `backups/` del proyecto
(`RESPALDOS_DIR` en `core/settings.py`). Desde la web se pueden **crear,
descargar y eliminar**; no se borran automáticamente.

También se puede programar desde la consola, por ejemplo con el Programador de
tareas de Windows:

```bash
python manage.py respaldar                 # crea un respaldo
python manage.py respaldar --conservar 15  # deja solo los 15 más recientes
```

Para restaurar: detén la aplicación, reemplaza `db.sqlite3` por el archivo
`.sqlite3` del respaldo y vuelve a iniciar.

## Uso

- **Buscar**: filtra la tabla y muestra hasta 6 coincidencias con cantidad y
  botón **Añadir**. Cualquier cantidad, incluida 1 unidad, pide confirmación en
  la misma fila. Cada suma muestra un aviso con **Deshacer** (~8 s) que revierte
  la última suma si el stock no cambió después.
- **Tabla**: Magic está activado por defecto y prioriza los productos que han
  tenido más cambios de stock. El historial empieza a contarse al actualizar
  existencias en la aplicación; el botón Magic permite desactivar ese orden y
  el navegador recuerda la elección entre visitas.
  Durante una ráfaga de sumas el orden del listado se mantiene congelado: la
  fila se actualiza en su sitio y solo se refresca si deja de cumplir el filtro
  de estado activo, conservando la página.
  El stock actual se muestra como texto; el campo de la fila indica
  cuántas unidades sumar y el botón `+` las añade. La columna Estado marca
  *Disponible* o *Agotado*.
- **Filtros**: por familia y por estado, con paginación de 40 productos.
- **Nuevo producto / editar**: modal con familia (existente o nueva), producto,
  variación y stock inicial. Al **editar**, la familia, el producto y la
  variación quedan bloqueados: solo se ajusta el stock, y al pulsar **Guardar
  cambios** se piden **tres confirmaciones seguidas** antes de aplicar el
  cambio. La eliminación de productos está deshabilitada en la aplicación (el
  botón aparece inactivo): solo puede hacerse desde el panel de administración.
- **Teclado**: `/` enfoca el buscador, `↓`/`↑` recorren las coincidencias y
  `Enter` añade la seleccionada. Si solo hay una coincidencia, `Enter` abre su
  confirmación igualmente.

## Detalles técnicos

- `inventario/models.py`: `Familia`, `Producto`, `CambioStock`, `Remision` y
  `RemisionLinea`, con clave normalizada única.
- `inventario/services.py`: parser e importador idempotente del reporte de stock.
- `inventario/remisiones.py`: lectura de Excel, previsualización y descuento.
- `inventario/exportacion.py`: generación del Excel con el stock actual y del
  reporte diario de producción.
- `inventario/red.py`: usuario, IP y navegador que firman cada cambio.
- `inventario/middleware.py`: login obligatorio en toda la app, con respuesta
  `401` + `HX-Redirect` para htmx.
- `inventario/movimientos.py`: consultas por día, totales, producción agrupada
  por producto y paginación del historial de cambios de stock.
- `inventario/respaldos.py`: creación del ZIP con la base de datos y el stock,
  listado, descarga y purga de respaldos.
- `inventario/management/commands/respaldar.py`: respaldo desde la consola.
- `inventario/views.py`: vistas HTML y fragmentos htmx.
- `templates/inventario/partials/`: panel de resultados, tabla, métricas y modales.
- `static/css/app.css`: Tailwind compilado (no requiere CDN).
- `static/js/htmx.min.js` y `static/fonts/`: dependencias locales, la app funciona
  sin conexión.
- Base de datos: SQLite (`db.sqlite3`), creada con las migraciones.

### Recompilar Tailwind

Los estilos ya vienen compilados en `static/css/app.css`. Si cambias clases en
las plantillas o en `static/js/app.js`:

```bash
npm install
npm run css:build     # compilación única
npm run css:watch     # modo desarrollo
```

### Tests

```bash
python manage.py test inventario
```

Cubren importación idempotente, búsqueda sin acentos, filtros, paginación,
edición de stock, CRUD, validación de duplicados, exportación a Excel, el flujo
completo de remisiones (lectura de Excel, previsualización, descuento y archivo
repetido) y el historial de movimientos por día (totales, navegación, zona
horaria, productos eliminados, orígenes y paginación). La exportación diaria de
producción se prueba con su resumen, detalle, exclusión de ediciones y
remisiones, días vacíos y fechas inválidas. Los respaldos se prueban con el
contenido del ZIP, la descarga, el borrado y la purga por antigüedad. El acceso
se prueba con login/logout, redirecciones, rechazo de peticiones htmx sin sesión
y la autoría (usuario, IP y navegador) de sumas, deshaceres, remisiones e
importaciones. También se comprueba que solo el superusuario puede borrar
movimientos y remisiones desde el admin, sin alterar el stock.

### Panel de administración

```bash
python manage.py createsuperuser
```

Disponible en `/admin/`. Desde ahí se crean y editan las cuentas que usan la
aplicación, se consulta el historial de cambios de stock y se revisan las
remisiones con su detalle. `CambioStock` y `Remision` son de solo lectura, pero
un **superusuario** puede eliminar movimientos y remisiones. Borrar una remisión
no revierte el stock: solo elimina el registro (y sus líneas).

Para publicar la app fuera de la red local ajusta `DEBUG`, `ALLOWED_HOSTS` y
`SECRET_KEY` en `core/settings.py` y sirve el sitio por HTTPS para que la cookie
de sesión viaje cifrada.
