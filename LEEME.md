# Mapas geológicos de las 32 provincias de RD (SGN)

Convierte los planos geológicos provinciales del Servicio Geológico Nacional (PDF vectoriales, 1:100 000, recortados del mapa 1:250 000) en:
- **Mapa plano** (PNG) con leyenda (código · descripción) y porcentaje de área por unidad.
- **GeoPackage** (EPSG:32619) con `codigo`, `descripcion`, `otros_codigos`, `color`, `km2`, `pct`.
- **Mapa 3D** opcional (relieve SRTM / Terrarium de ~19 m renderizado con Blender/Cycles, coloreado con las unidades).

## Uso rápido (Colab)
1. Abre `mapa_geologia_colab.ipynb` en Google Colab.
2. Ejecuta las celdas en orden y sube `mapa_geologia_panel.zip` cuando se pida.
3. En el panel, elige la provincia en la lista desplegable y pulsa **Generar mapa**; se hace de una en una (puedes repetir cambiando la provincia).

## Uso en Python
```python
from mapa_geologia import generar_plano, generar_geologia, generar_todas, provincias
generar_plano("La Vega", dpi=200)                       # PNG + GPKG
generar_todas("salidas_geologia", estilo="plano")       # las 32; se puede relanzar
blender = instalar_blender()
generar_geologia("Peravia", ancho=2000, muestras=16, blender=blender)   # 3D
```

## Archivos
- `sgn_geologia.py` – descarga y lectura del PDF (georreferencia, leyenda, polígonos).
- `mapa_geologia.py` – mapa plano, GeoPackage, 3D, lote y línea de comandos.
- `mapa_blender.py`, `render_bl.py`, `mapa_cobertura.py` – render 3D y utilidades.
- `provincias.gpkg` – límites oficiales IGN; `fuentes/` – Fira Sans (OFL).

## Cómo funciona
Los PDF se descargan de `sgn.gob.do/images/docs/repo/mg100_prov/MG_100_<Provincia>.pdf`. La cuadrícula UTM impresa (NAD27 / 19N) se convierte a EPSG:32619; cada color de relleno es una unidad, y se nombra con la leyenda del propio plano y los códigos impresos sobre el mapa. El Distrito Nacional (1:50 000, tramas de imagen) se lee por píxeles.

## Límites
- Los contactos son los de la escala 1:250 000; no sirven para trabajo de detalle.
- Un color puede agrupar varias unidades afines (se muestra la dominante y las afines).
- Las tramas del plano original no se reproducen; solo el color.
- Algunas descripciones largas de la leyenda salen recortadas.
- Cobertura frente al límite IGN: 86–100 % según la provincia (el resto son costas, lagos y recuadros).
- Distrito Nacional: contornos más toscos.
- Contrasta siempre con el plano original antes de citar una unidad.

## Panel interactivo (nuevo)
`panel_geologia.py` → `pg.mostrar()` muestra dos pestañas:
- **Generar**: lista de las 32 provincias, tipo (plano + GeoPackage / 3D Blender), calidad, botón *Generar mapa* (una provincia por vez), vista previa y descarga; menú "Ya generados" para volver a descargar.
- **Créditos**: Elaboración, Diseño inspirado en, Datos (plano/3D), Límites, Render, Notas y "Pie completo" (reemplaza todo). Vista previa del texto en vivo; *Restablecer créditos* vuelve a lo original.
Programáticamente: `pg.generar_una(provincia, "plano"|"3d", calidad, dict_creditos)`.
- En la pestaña **Generar** también puedes cambiar el **Título** (vacío = nombre de la provincia), el **Subtítulo** y el **Subtítulo 2** (vacío = el predeterminado; casilla "Sin subtítulo 2" para quitarlo). Programáticamente: `generar_una(..., titulo=, subtitulo=, subtitulo2=)`.
- **Barra de progreso** en la pestaña Generar: en 3D muestra la muestra de Cycles (p. ej. 9/24) y el tiempo restante estimado; en plano, las etapas. Programáticamente: `generar_una(..., progreso=lambda fraccion, texto: ...)`.

## Capas opcionales (nuevo): picos, montañas, pueblos, ríos, huella construida
Pueblos, picos, montañas y ríos sirven para el **mapa plano y también para el 3D** (en el 3D se dibujan sobre el relieve, con halo blanco; la *huella construida* solo existe en el plano). Todas apagadas por defecto; se activan con casillas en la pestaña Generar o con parámetros de `generar_plano(...)`:
- **Pueblos** (`pueblos=n`) – los *n* poblados de más población dentro de la provincia (GeoNames), con punto y nombre.
- **Picos** (`picos=n`) – las *n* cimas más altas (GeoNames, fcode PK/MT/HLL), con triángulo, nombre y altitud cuando GeoNames la trae.
- **Montañas** (`montanas=n`) – hasta *n* cordilleras/sierras con nombre dentro de la provincia (GeoNames, fcode MTS), en cursiva.
- **Ríos** (`rios=True`) – ríos (`waterway=river`) de OpenStreetMap, recortados al límite provincial.
- **Huella construida** (`construida=True`) – edificios de Overture Maps (con OpenStreetMap de respaldo si Overture falla), rasterizados como una mancha gris semitransparente.

**Tamaño de los nombres:** en el panel, tres deslizadores (Pueblos, Picos, Montañas; 40–200 %, 100 % = estándar) se activan con su capa. En Python: `tam_rotulos=dict(pueblos=0.7, picos=0.8, montanas=0.6)` (o un solo número para todos); en la terminal: `--tam-pueblos 70 --tam-picos 80 --tam-montanas 60`. Vale para los mapas planos y para el 3D (el 3D bajó su tamaño estándar a ≈ 2/3 del anterior; el anterior equivale a 150 %).

**Encuadre del 3D:** la cámara ahora se ajusta a cada provincia (provincia + el espacio justo para la sombra), así que se ve más grande (p. ej. Monte Plata pasó de ocupar ≈ 77 % del ancho a ≈ 94 %). Las provincias altas ya estaban limitadas por el ancho y crecen poco. Si prefieres el marco amplio de antes: `encuadre="amplio"` en `generar_geologia(...)` / `generar_capacidad_3d(...)`. Los mapas planos ya usan toda el área del mapa.

Todo vive en `capas_geo.py`. GeoNames (pueblos/picos/montañas) y los edificios/ríos se descargan una vez y se guardan en `datos_sgn/` (no se vuelven a bajar). Si no hay red, o Overpass/Overture no responden, esa capa simplemente se omite (se avisa por consola) y el resto del mapa se genera igual. Los créditos del pie mencionan automáticamente las fuentes usadas (GeoNames, OpenStreetMap, Overture Maps) cuando alguna capa está activa.

Línea de comandos: `python mapa_geologia.py "La Vega" --pueblos 6 --picos 4 --montanas 3 --rios --construida`; en 3D: `python mapa_geologia.py "La Vega" --3d --pueblos 6 --picos 4` (en Python: `generar_geologia("La Vega", pueblos=6, picos=4, ...)`; el pie añade «Además: poblados/cimas: GeoNames…»).


## Mapa de capacidad productiva (y, opcional, huella edificada por clase de suelo)

Tercer tipo de mapa del panel («Capacidad productiva»; el 3D es el cuarto, ver más abajo) y módulo `mapa_capacidad.py`. Pinta la provincia con las clases de capacidad productiva (I–VIII y lagos) de `capacidad_productiva.gpkg` (todo el país, EPSG:32619; si el archivo no está junto a los scripts se baja de Drive una sola vez) y añade:

- **Leyenda** con la descripción corta de cada clase y su % del área de la provincia.
- **Gráfico «Huella edificada sobre cada clase de suelo» (opcional, apagado por defecto)**: se activa con la casilla «Gráfico: huella edificada sobre cada clase de suelo» del panel (`grafico=True`, `--huella`); descarga los edificios de la provincia, así que tarda más. Por clase, una barra gris (% del área de la provincia) frente a una barra de color (% de la huella edificada), con km² de huella, n.º de edificios y % de la clase que está edificado. Cada edificio (Overture Maps; respaldo OpenStreetMap) cuenta en la clase donde cae su centroide.
- **Capas activables**: pueblos, picos, montañas, ríos y huella construida (mancha de edificios sobre el mapa); las mismas casillas del mapa geológico plano. Es independiente del gráfico de huella por clase.
- **Relieve y transparencia**: casilla «Relieve (MDT SRTM / Terrarium, ~19 m) bajo la capa», control de **transparencia de la capa** (0–90 %; al activar el relieve sube sola a 40 %) y exageración vertical (1–6). El MDT se baja por teselas de AWS Terrain Tiles a `datos_sgn/terrarium/` una sola vez; con `dem="ruta*.tif"` puedes usar tu propio DEM.
- Salidas: PNG + GeoPackage (una fila por clase con `area_km2` y `pct_area`; superficies en km²) + CSV `_clases.csv`. Con el gráfico de huella, el GeoPackage y el CSV (`_huella_por_clase.csv`) añaden `huella_km2`, edificios y % de la clase edificado.

Las descripciones de clase son el resumen estándar de las clases agrológicas; el archivo solo trae el código de clase. Los créditos del pie de este tipo de mapa se arman con los campos del panel de créditos (Elaboración, Límites, Pie completo); la fuente de datos y la nota se ponen solas.

Línea de comandos: `python mapa_capacidad.py "La Vega" --pueblos 6 --picos 4 --montanas 3 --rios --construida` (`--huella` (añade el gráfico de huella por clase), `--dpi`, `--capacidad ruta.gpkg`, `--relieve --transparencia 40 --exageracion 2.5 --dem ruta.tif`).
En Python: `import mapa_capacidad as mcap; mcap.generar_capacidad("La Vega", pueblos=6, rios=True, relieve=True, transparencia=40)`; con el gráfico de huella: `grafico=True`.

## Capacidad productiva en 3D (nuevo)

Cuarto tipo del panel: **«Capacidad productiva 3D (Blender)»**. Igual que el 3D de geología (relieve SRTM / Terrarium renderizado con Blender/Cycles), pero coloreado con las clases I–VIII y lagos de `capacidad_productiva.gpkg`. Incluye leyenda por clase (con descripción corta), gráfico de pastel con el % del área, títulos y créditos editables en la pestaña **Créditos**. Si el 0,5 % o más de la provincia queda sin clasificar, aparece como una clase gris «Sin clasificar» (no se reparte entre las vecinas).

- Calidad, fondo (blanco, crema, pizarra, etc.) y GPU funcionan igual que en el 3D de geología.
- Admite las mismas capas que el 3D de geología: pueblos, picos, montañas y ríos (`pueblos=6, picos=4, montanas=3, rios=True`; casillas del panel).
- En Python: `import mapa_capacidad as mcap; mcap.generar_capacidad_3d("Espaillat", blender=blender, ancho=3000, muestras=32, fondo="crema")`; en el panel: `pg.generar_una("Espaillat", "capacidad3d", "alta (3000 px, 32 muestras)", creditos)`.
- Línea de comandos: `python mapa_capacidad.py "Espaillat" --3d --ancho 3000 --muestras 32 --blender /ruta/blender`.
- Salida: `mapa_<provincia>_capacidad_productiva_blender.jpg`.

## Fondo del mapa 3D (nuevo)
El mapa 3D (Blender) ya no es solo fondo blanco. En el panel, el selector **"Fondo (solo 3D)"** (pestaña Generar, solo visible con tipo "Mapa 3D") ofrece: `blanco`, `crema`, `gris claro`, `azul grisáceo`, `pizarra`, `negro`. El texto y los bordes de la leyenda se ajustan solos (claros sobre fondo oscuro, oscuros sobre fondo claro), y una unidad con color muy parecido al fondo recibe un borde de contraste automático.

Programáticamente: `generar_geologia(provincia, fondo="pizarra")` (o una tupla `(r, g, b)` propia). Línea de comandos: `python mapa_geologia.py "La Vega" --3d --fondo pizarra` (o `--fondo 40,40,40`).

## GPU en Colab (9-dic-2026)
- **Mapa 3D:** Blender Cycles usa la GPU (OptiX o CUDA) y, con OptiX, también limpia el ruido en la GPU.
- **Mapa plano (capacidad productiva con relieve):** el sombreado del DEM se calcula en la GPU con CuPy (`gpu=True` en `generar_capacidad`, `--gpu` en terminal). CuPy se instala solo la primera vez si hay GPU. Si no hay GPU, no se puede instalar CuPy o algo falla, se calcula en CPU con el mismo resultado.
- **Panel:** detecta la GPU al abrirse (y otra vez al pulsar Generar). Con GPU sale un recuadro azul «GPU activa: Tesla T4», como en Mapas Atlas; sin GPU, un aviso naranja con cómo activarla. La casilla «Usar GPU si hay» vale para los dos modos.
- Lo que no usa GPU: descargas, edificios, rasterio (reproyección del DEM) y el dibujo con matplotlib. Por eso en el mapa plano la mejora es pequeña; el 3D es donde la GPU marca la diferencia.

## MDT (21-dic-2026)
- El único MDT es **SRTM / Terrarium** (AWS Terrain Tiles, ~19 m a zoom 13), igual que la opción «SRTM / Terrarium» de Mapas Atlas. Sirve para el 3D (Blender) y para el relieve bajo la capa del mapa plano. Ya no se usa Copernicus GLO-30.
- Las teselas se guardan (`trabajo*/terrarium/`, `datos_sgn/terrarium/`) para no bajarlas otra vez. Con `dem="ruta*.tif"` se puede usar un GeoTIFF propio.

## Capa geológica propia (21-dic-2026)
- En el panel, **Geología → Mi capa geológica** usa tu propia capa en lugar de los planos PDF del SGN, para la geología plano y 3D. La opción de siempre («Planos del SGN») sigue igual.
- **Cómo se carga en Colab:** por defecto se baja sola de Google Drive la capa fija `geologia.gpkg` (enlace en `capa_propia.ENLACE_DRIVE`; hace falta que esté compartida con «cualquiera con el enlace»). Para otra capa, pega su ruta o enlace de Drive en el panel, o súbela con **Subir capa**. Si la descarga falla, monta Drive (celda «Montar Google Drive») y busca `geologia.gpkg` allí. Formatos: GeoPackage, GeoJSON o Shapefile en `.zip`. Cualquier CRS (se pasa a UTM 19N).
- **Simbología:** una unidad por **SIGLAS** (código); la leyenda usa **DLO** (descripción); el orden y el color salen de la edad (**SERIE**, o **SISTEMA** si falta) con colores de la carta cronoestratigráfica, y las rocas ígneas, metamórficas y los depósitos cuaternarios toman su color del tipo de roca (DLO / LITO_1). Si la capa trae un campo `color` en hexadecimal (`#a6d84a`), se usa ese color tal cual. En la capa 1:250 000 de RD, ID 0 (mar) se omite e ID 5000 sale como «Cuerpos de agua».
- Los archivos salen como `mapa_<provincia>_geologia_capa.png/.gpkg` (y `_capa_blender.jpg` en 3D), para no pisar los del SGN. Con la capa propia no sale subtítulo 2 bajo «Mapa geológico»: la fuente va solo en los créditos del pie («Datos: capa geológica propia (archivo)»), salvo que edites ese campo en **Créditos** o escribas un «Subtítulo 2».
- Por código: `generar_plano("La Vega", capa="ruta.gpkg")`, `generar_geologia(..., capa=...)` o `python mapa_geologia.py "La Vega" --capa ruta.gpkg`.

## Santo Domingo incluye el Distrito Nacional (21-dic-2026)
- Al generar **Santo Domingo**, el mapa incluye también el **Distrito Nacional** (ya no queda el hueco en medio), en todos los tipos: geología plano y 3D, capacidad productiva plano y 3D, con los planos del SGN o con tu capa propia. El título y el nombre del archivo siguen siendo «Santo Domingo».
- Con los planos del SGN se lee además el plano del DN (1:50 000) y sus unidades se ponen dentro del DN; las que comparten código con Santo Domingo se juntan en la misma unidad de la leyenda. Se configura en `UNIR_SIEMPRE` (mapa_geologia.py y mapa_cobertura.py).

## Municipios (21-dic-2026)
- Nueva casilla **Municipios** en las capas opcionales del panel: dibuja los límites municipales (línea discontinua) y el nombre de cada municipio, en todos los tipos de mapa (geología y capacidad productiva, plano y 3D). Su tamaño se ajusta con «Municipios (%)».
- Datos: `municipios.gpkg` (límites oficiales del IGN, 158 municipios). Entra un municipio si al menos la mitad de su área queda en la provincia; con Santo Domingo sale también el Distrito Nacional. El pie añade «municipios: IGN».
- Por código: `municipios=True` en `generar_plano`, `generar_capacidad`, `generar_geologia` y `generar_capacidad_3d`.

## Si el SGN no responde (21-dic-2026)
- El error **HTTP 522** viene del servidor del SGN (sgn.gob.do no contestó a tiempo), no del cuaderno. Ahora el panel reintenta la descarga hasta 4 veces con espera (10, 20 y 40 s), y lo hace **antes** de instalar Blender.
- Si ya tienes el PDF (`MG_100_<provincia>.pdf`) en `datos_sgn/`, en `/content` o en tu Google Drive montado, se usa esa copia y no se descarga.
- Si aun así falla, el panel muestra en palabras qué hacer (esperar y reintentar, usar «Mi capa geológica» o subir el PDF), sin el detalle técnico.
