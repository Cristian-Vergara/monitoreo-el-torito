# Prototipo de monitoreo ambiental · Tranque de relaves El Torito

## Autores

Ingeniería Ambiental · Universidad Tecnológica Metropolitana (UTEM) · Sección 411 · Grupo 1  
Autores: Cristóbal Carreño, Fernando Neculqueo, Elliot Acevedo, Benjamin Aballay, Cristian Vergara  
Profesora: Carolina Parodi  
Año: 2026

(Ver también [AUTORES.md](AUTORES.md). En la aplicación, los autores aparecen en la pantalla de ingreso, en la
barra lateral, en el menú ⋮ → *About*, al final de las instrucciones de uso y en los informes de salida.)

Aplicación web (Python + Streamlit) que hace el **seguimiento y control** de las variables ambientales
propuestas en el informe del proyecto: **pH, conductividad eléctrica y sulfato** en cuatro puntos de
monitoreo del tranque El Torito, y **calcula la matriz de impactos ambientales** con los datos de ingreso.

> Usa datos históricos reales (planillas de seguimiento ambiental reportadas a la SMA, marzo 2021 –
> septiembre 2022). No es un diagnóstico actual del tranque. Una alerta indica la necesidad de revisar,
> no un incumplimiento normativo.

---

## 1. Instalación y ejecución

Requisitos: Python 3.11 o superior (probado con Python 3.13; las versiones exactas están en `requirements.txt`).

```bash
# 1) instalar las librerías
pip install -r requirements.txt          # en Windows: py -m pip install -r requirements.txt

# 2) cuentas de demostración para uso local (solo la primera vez)
cp .streamlit/secrets.toml.ejemplo .streamlit/secrets.toml     # en Windows: copy .streamlit\secrets.toml.ejemplo .streamlit\secrets.toml

# 3) ejecutar la aplicación
streamlit run app.py                     # en Windows: py -m streamlit run app.py
```

Se abre en el navegador en `http://localhost:8501` con la **pantalla de ingreso**. La primera vez crea la base
`datos/monitoreo.db` con los 1.869 registros reales de `datos/torito_4_puntos.csv`. Para cerrarla: **Ctrl + C**
en la terminal donde se ejecuta.

### 1.1 Ingreso y cuentas

Cada persona ingresa con su **usuario y contraseña**; el **rol viene de la cuenta** (no se elige en la
aplicación). Las cuentas se definen en los **Secrets de Streamlit**, no en la base de datos (la base de la versión
web se reinicia; los Secrets no). Si no hay cuentas configuradas, la aplicación no abre y explica cómo hacerlo.

**Cuentas de demostración (SOLO PARA USO LOCAL; en la versión publicada se usan otras):**

| Usuario | Contraseña | Rol |
|---|---|---|
| `demo.operador` | `demo-operador` | Operador |
| `demo.encargado` | `demo-encargado` | Encargado ambiental |
| `demo.admin` | `demo-admin1` | Administrador |

Vienen en `.streamlit/secrets.toml.ejemplo` (con las contraseñas cifradas). `.streamlit/secrets.toml` no se sube
al repositorio (está en `.gitignore`).

**Crear una cuenta nueva** (en la carpeta del proyecto):

```bash
py crear_usuario.py          # o: .venv\Scripts\python.exe crear_usuario.py
```

Pide usuario, nombre, rol y contraseña (dos veces, mínimo 8 caracteres, sin mostrarla) e imprime un bloque como:

```toml
[usuarios.operador1]
nombre = "Nombre Apellido"
rol = "Operador"            # Operador | Encargado ambiental | Administrador
clave = "pbkdf2_sha256$260000$<sal>$<hash>"
```

- **Local**: pegue el bloque al final de `.streamlit/secrets.toml` y vuelva a cargar la página.
- **Streamlit Cloud**: en <https://share.streamlit.io> → la aplicación → **⋮ → Settings → Secrets**, pegue el
  bloque y presione **Save** (los cambios se aplican en aproximadamente un minuto, sin volver a publicar).

Detalles de seguridad: las contraseñas se guardan cifradas con PBKDF2-HMAC-SHA256 (sal aleatoria de 16 bytes,
260.000 iteraciones) y se comparan con `hmac.compare_digest`; nunca se guardan en texto. El usuario no distingue
mayúsculas y la contraseña sí. El mensaje de error es siempre «Usuario o contraseña incorrectos». Tras **5
intentos fallidos** con un mismo usuario, ese usuario queda **bloqueado 5 minutos** (en todas las sesiones del
servidor). Tras **30 minutos sin actividad** se vuelve a pedir el ingreso. La bitácora registra los inicios y
cierres de sesión, los intentos fallidos (con el usuario intentado) y los bloqueos. **Cambiar una contraseña o
borrar una cuenta** se hace editando los Secrets (crear el hash nuevo con `crear_usuario.py`).

**Migración automática.** Una base creada con una versión anterior se actualiza sola al abrir la aplicación,
sin perder registros, alertas ni bitácora: se crean las tablas nuevas (`equipos`, `configuracion`, `cargas`)
con `CREATE TABLE IF NOT EXISTS` y se agregan a `alertas` las columnas `rango_min`, `rango_max` y `unidad`
con `ALTER TABLE` si faltan.

Casos de prueba automáticos (incluyen los archivos de ejemplo de `datos/prueba/`, cuyos resultados esperados
están en `datos/prueba/LEEME_resultados_esperados.txt`):

```bash
pytest -q          # 132 pruebas (test_reglas.py: cálculos, base y gráficos del Dashboard; test_acceso.py: ingreso, contraseñas y permisos)
```

## 2. Variables de ingreso

| Variable | Dónde se ingresa | Formato |
|---|---|---|
| Datos de calidad de agua | Pestaña **Datos de ingreso** → cargar archivos | **Uno o varios archivos a la vez** (CSV y Excel mezclados) con columnas `fecha, punto, parametro, valor, unidad` y opcionales `calificador, grupo, fuente, simulado` (descargue la plantilla). Se muestra un resumen por archivo (leídos, inválidos o el error) y una vista previa combinada; un archivo con error no impide cargar los demás |
| Una campaña de terreno | **Datos de ingreso** → ingreso de campaña | Punto, fecha y hora una sola vez, y una tabla Parámetro / Valor (los 49 parámetros de la base, con pH, Conductividad, Sulfato y Temperatura primero). La unidad y el grupo se asignan solos; se ignoran las filas sin valor y se acepta la coma decimal; casilla "simulado" desactivada por defecto (los datos ingresados se tratan como reales) |
| Corrección de un dato | **Datos de ingreso** → corregir un valor | Se elige el registro por su ID, en un desplegable filtrado por punto y parámetro, o seleccionando su fila en la tabla de registros. Se muestra su ficha (fecha, punto, parámetro, valor actual, unidad, calificador, fuente, simulado, válido y motivo); el nuevo valor viene precargado, se ve «actual → nuevo» y se exige un motivo (queda en la bitácora) |
| Línea base y margen | Barra lateral | Fecha de corte de la línea base y margen de tolerancia (%). **Configuración oficial** guardada en la base (ver 2.1) |
| Límite de sulfato en ET-0F | **Alertas** → configuración oficial | 250 mg/L por defecto (RCA N.º 02/2020) |
| Equipos de la plataforma | Pestaña **Matriz ambiental** → variables de ingreso | **Tabla de equipos, uno por uno** (nombre, tipo Notebook/Router/Monitor/Impresora/Otro, cantidad, potencia W, horas/día, días/mes, activo). Se agregan, quitan o modifican filas y se presiona **Guardar equipos**. **Restablecer equipos iniciales** (con confirmación, queda en la bitácora) vuelve a 3 notebooks y 1 router. Validación: cantidad entera ≥ 0, potencia y horas > 0, horas ≤ 24, días ≤ 31. Más el n.º de vCPU del servidor |
| Umbrales de magnitud | **Matriz ambiental** → umbrales | Cortes para calcular M (criterio del grupo), guardados en la base |
| Capacidad de la base | Pestaña **Base de datos** (solo Administrador) | Capacidad contratada (500 MB por defecto) y rangos de uso (Alerta desde 70 %, Crítico sobre 90 %) |

### 2.1 Configuración oficial (tabla `configuracion`)

El margen, la fecha de corte, el límite de 250 mg/L, los umbrales de magnitud y la capacidad de la base se
guardan en la base de datos (clave, valor, descripción, modificado por, modificado el) y son **los mismos para
todos los usuarios y sesiones**. Solo el Encargado ambiental y el Administrador pueden cambiarlos (la capacidad,
solo el Administrador); el Operador los ve deshabilitados.

- Los controles **no guardan al moverlos**: aparece un aviso «cambios sin guardar» (en la barra lateral y en la
  sección del control) y los cálculos siguen usando la configuración guardada. **💾 Guardar configuración** guarda
  todos los cambios juntos y deja **una** entrada en la bitácora con cada valor anterior → nuevo; **Descartar
  cambios** vuelve a lo guardado. Si la configuración resultante no es válida, no se guarda nada.
- **Restablecer** carga en los controles los valores por defecto oficiales (luego hay que guardar). La fecha de
  corte oficial es **fija: 27/09/2022**, el último dato real de la carga inicial; así los datos que se carguen
  después se evalúan contra la línea base y pueden generar alertas.

Puntos aceptados: `Laguna AO-3`, `Dren AO-1`, `Pozo 8/A`, `ET-0F` (también `laguna`, `dren`, `pozo`, `estero`).
Un punto vacío deja el registro inválido («Punto vacío») y cualquier otro nombre lo deja inválido como
«Punto desconocido (…)», sin detener la carga.

**Formato de los números en pantalla.** Todos los números se muestran con **coma decimal y punto de miles**
(1.234,5), salvo los ID y los años; las fechas, como dd/mm/aaaa (hh:mm cuando corresponde). Esto vale para tablas,
métricas, gráficos y el informe HTML. En el Excel de salida los números y fechas se guardan como números y fechas
(Excel los muestra según la configuración regional del equipo). En la tabla editable de equipos los números siguen
la configuración regional del navegador.

**Números escritos como texto** (CSV con coma decimal, campaña): si el valor tiene coma, la coma es decimal y
los puntos son de miles (`1.400,5` → 1400,5; `0,02` → 0,02). Si no tiene coma y tiene la forma `2.950` o
`12.345.678` (1 a 3 dígitos y grupos de 3), los puntos son de miles (`2.950` → 2950). En otro caso el punto es
decimal (`7.4`, `0.02`, `2900.0`). **Ambigüedad:** `1.234` sin coma se lee como **1234** (miles), no como 1,234;
si quiere decir un decimal con tres cifras, escríbalo con coma (`1,234`). Esta regla se aplica solo a valores
leídos como texto: en un CSV que usa punto decimal en todos sus valores, pandas los lee directamente como números
(`2.950` → 2,95), y las celdas numéricas de Excel no se modifican.
Unidades esperadas: pH en `unidad pH`, conductividad en `uS/cm`, sulfato en `mg/L`.

## 3. Cálculos

1. **Validación (K1 = registros válidos / cargados × 100).** Es inválido un registro con un campo
   obligatorio vacío, una copia repetida exacta, una unidad atípica, un pH fuera de 0–14 o una
   concentración negativa. Con la base real: 16 inválidos de 1.869 → **K1 = 99,1 %**. Un valor anómalo
   (por ejemplo, 18,67 µS/cm en el Pozo 8/A, contra 2.499 µS/cm del laboratorio) no se descarta: se marca
   para revisión.
2. **Línea base.** Mínimo, mediana y máximo por punto y parámetro con los datos reales hasta la fecha de
   corte (reproduce la Tabla 24 del informe). Los valores «Menor a» no entran al rango.
3. **Alertas con umbral justificado.** Se evalúan las mediciones posteriores al corte. Cada alerta guarda,
   al emitirse, el **rango que debía cumplir el valor** (`rango_min`, `rango_max`, `unidad`) y se muestra con
   «Valor», «Rango aceptado» (p. ej. «12,3 – 250 mg/L») y «Desvío» (cuánto se pasó, en unidades y en %). Las
   alertas antiguas, emitidas sin rango, muestran «—». La tabla **Rangos de alerta vigentes** (pestaña Alertas)
   muestra por punto y parámetro el rango histórico, el rango ampliado por el margen y el límite normativo.
   - 🟡 **Revisión**: valor fuera del rango histórico del punto, ampliado en el margen (%). *No es un incumplimiento.*
   - 🔴 **Posible superación normativa**: sulfato > 250 mg/L en ET-0F, único límite aplicable a los datos
     (RCA N.º 02/2020). Requiere verificar la vigencia del límite y el calificador del dato.
   - ⚪ **Calidad del dato**: registro inválido o anómalo (rango válido cuando aplica: pH 0–14, concentración ≥ 0).
   - 🟣 **Capacidad de la base**: el uso de espacio entró en el rango Alerta o Crítico (ver 3.1).
4. **Ciclo de cada alerta**: Abierta → Revisada (responsable, confirmada o descartada) → Acción registrada →
   Cerrada (con verificación obligatoria). **K2** = horas promedio entre emisión y acción; **K3** = alertas
   cerradas con verificación / emitidas × 100.
5. **Matriz ambiental.** P = M + E + D (cada uno de 1 a 3); prioridad baja 3–4, media 5–6, alta 7–9.
   La magnitud M se **calcula con los datos de ingreso**:

   | Fila | Variable | Regla (umbrales ajustables) |
   |---|---|---|
   | T1 acidez | pH mínimo medido | M1 si ≥ 6,0; M2 si 4,5–6,0; M3 si < 4,5 |
   | T2 agua subterránea | sulfato mediano del Pozo 8/A ÷ 200 mg/L (agua natural, RCA) | M1 si ≤ 1,5; M2 si ≤ 3; M3 si > 3 |
   | T3 estero y T4 peces | sulfato máximo en ET-0F ÷ 250 mg/L (límite RCA) | M1 si ≤ 80 %; M2 si ≤ 100 %; M3 si > 100 % |
   | R3, R4 electricidad | kWh/año, **Ecuación 1 por equipo**: Σ cantidad · potencia_w · horas_dia · dias_mes · 12 / 1000 (equipos activos) | M1 si ≤ 1.000; M2 si ≤ 10.000 |
   | R1, R2, R10 equipos | total de equipos activos (suma de cantidades) | M1 si ≤ 10; M2 si ≤ 50 |
   | R5–R7 nube | vCPU contratadas | M1 si ≤ 4; M2 si ≤ 16 |

   El resto de las filas (T5–T12 de la RCA y R8, R9, R11–R13) usa los puntajes del informe y se puede
   ajustar. También se calcula:
   - **Criterio de significancia**: significativo si M ≥ 2 y P ≥ 7, o si la RCA lo declara significativo.
   - **Prueba de sensibilidad**: P' = 2M + E + D (baja 4–6, media 7–9, alta 10–12). Con P', las filas de
     la plataforma (todas de magnitud pequeña) dejan de ser prioridad alta.
6. **Indicadores**: K1–K13 calculados o propuestos y K14–K19 de seguimiento del titular (fuera de la
   plataforma), como en el informe. K4 es el total de la Ecuación 1 por equipo y K6 el total de equipos activos.
   Los equipos iniciales (3 notebooks de 30 W y 1 router de 10 W, 8 h/día y 22 días/mes) dan exactamente los
   mismos 211,2 kWh/año y 4 equipos que la versión anterior.

### 3.1 Capacidad de la base de datos

- **Tamaño** = `page_count × page_size` de SQLite (MB) y cantidad de registros.
- **% de uso** = tamaño / capacidad contratada. **Estable** < 70 %, **Alerta** 70–90 %, **Crítico** > 90 %
  (configurables por el Administrador).
- Cada carga (archivo o campaña) queda en la tabla `cargas` (momento, usuario, origen, n.º de registros, tamaño
  antes y después). Con eso se calcula el **crecimiento por carga** (promedio, mínimo, máximo), el **ritmo**
  (crecimiento total / meses entre la primera y la última carga; si fueron el mismo día se toma 1 día) y la
  **proyección**: meses hasta llegar al 70 % y al 100 %.
- Si el uso entra en Alerta o Crítico se emite una alerta «Capacidad de la base» con el mismo ciclo que las demás.
  Para probarla: Administrador → Base de datos → capacidad 0,25 MB → **Guardar configuración**; luego
  **Restablecer** (500 MB) → **Guardar configuración**.

## 4. Resultados

- **Encabezado**: tarjetas de KPI (registros, K1, alertas vigentes, superación normativa, K2, K3, K4 y uso de
  la base), cada una con un ícono ? que explica cómo se calcula.
- **Dashboard**: el filtro de **puntos** queda arriba y se aplica a tres subpestañas. Cada punto tiene un **color
  fijo** (Laguna AO-3 azul, Dren AO-1 naranjo, Pozo 8/A morado, ET-0F verde azulado) en todos los gráficos y en el
  informe HTML; los números van con coma decimal y las fechas como dd/mm/aaaa. Solo se grafican datos válidos y los
  simulados se marcan con X. Cada gráfico tiene como título **la pregunta que responde** y una nota de cómo leerlo.
  Todos los roles ven el Dashboard completo. La preparación de los datos de cada gráfico está en `reglas.py`
  (sección 8, con pruebas en `test_reglas.py`); `app.py` solo dibuja.
  - **Evolución**: evolución por punto de pH, conductividad y sulfato (los que generan alertas), con la línea del
    límite de 250 mg/L, la banda del rango histórico (al elegir un solo punto) y las mediciones con alerta marcadas.
    Debajo de «Otros parámetros (solo visualización)» se puede graficar cualquier otro parámetro con datos (por
    ejemplo, Cobre Total); los valores «Menor a» se muestran como ▽ en el valor del límite de detección. Debajo, la
    tabla de **tendencias** del período.
  - **Comparación**:
    - *¿Suben juntos el sulfato y la conductividad?* — dispersión sulfato (mg/L) vs. conductividad (µS/cm) por punto,
      emparejando las mediciones del mismo punto y el mismo día (promedio diario si hay más de una). Una línea de
      tendencia por punto y el **coeficiente de correlación r** en la leyenda y en una tabla (r con todos los pares
      válidos y r solo con los reales; con menos de 3 pares no se calcula). Escala logarítmica opcional. Correlación
      no implica causa.
    - *¿Qué punto está peor?* — diagrama de cajas de pH, conductividad o sulfato por punto con los datos **reales
      hasta el corte** (los mismos de la línea base); las mediciones **posteriores al corte** se marcan encima
      (● real, X simulada). Línea de 250 mg/L cuando el parámetro es sulfato. Tabla con mediana y máximo por período.
    - *¿Estamos muestreando lo que deberíamos?* — mapa de calor mes × punto con el n.º de mediciones válidas de pH,
      conductividad y sulfato; los meses sin datos aparecen en **rosado** (todos los meses entre la primera y la
      última medición).
  - **Gestión**:
    - *¿Qué tan cerca está ET-0F del límite?* — medidor con el último sulfato válido de ET-0F como % del límite
      oficial de la configuración. Bandas: verde ≤ 80 %, amarillo 80–100 %, rojo > 100 %, que son los cortes del
      umbral T3/T4 de la matriz (`et0f_u1`, `et0f_u2`): si se cambian en la configuración, el medidor los usa.
      Debajo, el valor y la fecha del dato usado.
    - *¿Estamos gestionando las alertas?* — barras por **mes del dato** (`fecha_dato`) con las alertas vigentes
      apiladas por tipo y una línea con cuántas están cerradas (las alertas de capacidad de la base no tienen fecha
      de dato: van en su mes de emisión); al lado, el estado actual (Abierta, Revisada, Acción registrada,
      Cerrada). Las alertas de capacidad de la base y las de un punto vacío o desconocido se muestran con cualquier
      filtro. Sin alertas se muestra un mensaje en lugar de un gráfico vacío.
  - **⬇️ Descargar dashboard (HTML)** (arriba, junto al filtro): genera `dashboard_el_torito_AAAAMMDD_HHMM.html`, un
    único archivo con el encabezado (proyecto, autores, quién lo generó, fecha, línea base y margen), las 8 tarjetas
    de KPI, **todos** los gráficos de las tres subpestañas (no solo el visible) con sus títulos y notas, y la tabla de
    tendencias. Plotly va incluido una sola vez, así que se abre sin internet. Para PDF: Imprimir → Guardar como PDF;
    la hoja queda horizontal (A4) y ningún gráfico se corta entre páginas. El ícono de cámara de cada gráfico lo
    descarga como PNG con un nombre claro (p. ej. `dashboard_Sulfato_4_puntos_20261201.png`).
- **Calidad de datos**: K1 por punto, registros inválidos, anómalos y meses sin mediciones.
- **Alertas**: tabla con colores, Valor / Rango aceptado / Desvío, ficha de la alerta seleccionada, gestión del
  ciclo, tabla de rangos de alerta vigentes, configuración oficial y bitácora.
- **Matriz ambiental** (con la tabla de equipos y el aporte de cada uno) e **Indicadores**.
- **Base de datos**: medidor del % usado (verde/amarillo/rojo), MB usados / capacidad, crecimiento por carga,
  proyección de llenado, gráfico del tamaño en el tiempo y tabla de cargas.

## 5. Informe de salida

Pestaña **Informe de salida**:
- **Excel** con hojas: Resumen, Matriz tranque, Matriz plataforma, Indicadores, Alertas (con rango aceptado y
  desvío), Línea base, Rangos de alerta, **Equipos**, Cargas de la base, Datos inválidos, Bitácora y Datos
  validados. Los números y las fechas se guardan como números y fechas, no como texto.
- **Informe HTML** con resumen, matrices, equipos, indicadores, alertas (con rango aceptado y desvío), línea base,
  rangos de alerta y gráfico de sulfato, en formato chileno. Para
  obtener un PDF: abrirlo en el navegador → Imprimir → Guardar como PDF.

## 6. Instrucciones de uso

El botón **📖 Instrucciones de uso**, arriba en la barra lateral, abre una ventana con la guía rápida: qué hacer
antes de empezar, cómo ingresar datos, qué muestra cada pestaña y qué puede hacer cada rol. Los casos de
prueba manuales (archivos de ejemplo con su resultado esperado) se entregan aparte, en
`Datos_de_prueba_El_Torito.zip`.

## 7. Roles

El rol viene de la cuenta con la que se ingresa (sección 1.1) y se verifica **en el servidor** en cada acción
(no basta con ocultar botones): si un rol sin permiso intentara la acción, no se guarda nada.

- **Operador**: carga archivos, ingresa campañas y corrige datos. Ve las alertas y los valores de la configuración,
  pero no ve los formularios de gestión de alertas ni los controles de configuración.
- **Encargado ambiental**: revisa, registra acciones y cierra alertas; cambia la configuración oficial (margen,
  línea base, límite, umbrales y puntajes de la matriz) y los equipos. No ve los formularios de carga, campaña ni
  corrección (en su lugar, un aviso).
- **Administrador**: todo lo anterior, además de la capacidad contratada y los rangos de uso de la base. En la versión oficial no existe un botón para borrar la base: los datos,
  las alertas y la bitácora no se pueden eliminar desde la aplicación.

Cada acción queda registrada en la bitácora (quién, cuándo y qué) con el usuario de la cuenta. Las escrituras en la base pasan por un
candado, por lo que varios clics seguidos no dejan la base a medias.

## 7.1 Modo oscuro

Menú ⋮ (arriba a la derecha) → **System**, **Light** o **Dark**. Los colores de ambos temas están en
`.streamlit/config.toml` (`[theme.light]` y `[theme.dark]`). Las celdas coloreadas de la matriz y de las alertas
usan texto oscuro fijo para leerse en los dos modos. El navegador recuerda la elección.

## 8. Publicación en un sitio seguro (entrega final)

Opción recomendada: **Streamlit Community Cloud** (gratuito, con HTTPS).
1. Crear un repositorio en GitHub y subir esta carpeta completa (el `.gitignore` excluye la base local y
   `.streamlit/secrets.toml`).
2. Entrar a <https://share.streamlit.io> con la cuenta de GitHub → **Create app** → elegir el repositorio,
   la rama `main` y el archivo `app.py`.
3. En **Advanced settings** elegir **Python 3.13** (la versión probada) y, en **Secrets**, pegar las cuentas de la
   versión publicada (bloques `[usuarios.…]` creados con `crear_usuario.py`, con contraseñas **distintas** de las
   de demostración). Si la aplicación ya está publicada: **⋮ → Settings → Secrets**.
4. **Deploy**. La aplicación queda en una dirección `https://<nombre>.streamlit.app` y pide usuario y contraseña.

Si el servidor se reinicia, la base se vuelve a crear automáticamente con los datos reales (las alertas
gestionadas se pierden; para conservarlas habría que usar una base externa).

## 9. Estructura

```
app.py              interfaz (pantalla de ingreso y pestañas)
acceso.py           cuentas, contraseñas cifradas, permisos por rol, bloqueo e inactividad (sin Streamlit)
crear_usuario.py    crea una cuenta e imprime el bloque para los Secrets
reglas.py           validación, línea base, alertas, KPI, matriz, carga de archivos y campañas,
                    y preparación de los datos de los gráficos del Dashboard
                    (sin Streamlit, probado con pytest)
almacen.py          base SQLite: registros, alertas, bitácora, equipos, configuración y cargas
                    (escrituras protegidas con un candado; migración automática de bases antiguas)
informe.py          informe de salida (Excel y HTML) y HTML del dashboard completo
test_reglas.py      casos de prueba de cálculos, base de datos y preparación de los gráficos del Dashboard
test_acceso.py      casos de prueba (ingreso, contraseñas, bloqueo, formato de los Secrets y permisos)
datos/prueba/       6 archivos de prueba (simulados) y LEEME_resultados_esperados.txt
datos/torito_4_puntos.csv   1.869 registros reales de los 4 puntos
requirements.txt    librerías
.streamlit/         temas claro y oscuro, y secrets.toml.ejemplo con las cuentas de demostración local
```
