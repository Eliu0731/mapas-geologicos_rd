"""Capas opcionales para el mapa geológico plano: picos, montañas (cordilleras/sierras con nombre), pueblos, ríos y huella
construida. Cada función es independiente y nunca interrumpe el mapa si falla (sin red, sin datos para esa provincia…):
devuelve una lista/máscara vacía y `generar_plano` sigue sin esa capa.

Picos/montañas/pueblos: GeoNames (DO.txt, se descarga una vez y se cachea en `carpeta_datos`).
Ríos: OpenStreetMap (Overpass), `waterway=river`.
Huella construida: Overture Maps (edificios); si falla, OpenStreetMap (Overpass) de respaldo.
"""
import io, os, csv, math, pickle, zipfile
import numpy as np
import httpx
from pyproj import Transformer
import gpu as gpu_mod

UTM = 32619
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter", "https://overpass.private.coffee/api/interpreter"]


# ------------------------------------------------------------------ GeoNames: pueblos, picos, montañas
def _geonames(carpeta_datos):
    f = os.path.join(carpeta_datos, "DO.txt")
    if not os.path.exists(f):
        try:
            z = zipfile.ZipFile(io.BytesIO(httpx.get("https://download.geonames.org/export/dump/DO.zip", timeout=120, follow_redirects=True).content))
            os.makedirs(carpeta_datos, exist_ok=True); open(f, "wb").write(z.read("DO.txt"))
        except Exception as e:
            print("  (GeoNames no disponible, sin pueblos/picos/montañas:", repr(e)[:90], ")"); return []
    return [r for r in csv.reader(open(f, encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE) if len(r) > 16]


def _a_utm(gn_rows):
    """(nombre, fcode, poblacion, elevacion_o_None, x, y) en EPSG:32619, para cada fila de GeoNames dada."""
    if not gn_rows: return []
    T = Transformer.from_crs(4326, UTM, always_xy=True)
    lon = [float(r[5]) for r in gn_rows]; lat = [float(r[4]) for r in gn_rows]
    xs, ys = T.transform(lon, lat); out = []
    for r, x, y in zip(gn_rows, xs, ys):
        elev = None
        for idx in (15, 16):
            try:
                v = int(r[idx])
                if v: elev = v; break
            except (ValueError, IndexError): pass
        out.append((r[1], r[7], int(r[14] or 0), elev, x, y))
    return out


def _min_sep(cands, geom, n, sep_m):
    """De `cands` (ordenados del mejor al peor), hasta n puntos dentro de `geom` separados al menos `sep_m` entre sí."""
    sel = []
    for c in cands:
        x, y = c[4], c[5]
        if not geom.contains(_punto(x, y)): continue
        if all(math.hypot(x - s[4], y - s[5]) > sep_m for s in sel): sel.append(c)
        if len(sel) >= n: break
    return sel


def _punto(x, y):
    from shapely.geometry import Point
    return Point(x, y)


def pueblos(geom, carpeta_datos, n=6):
    """Hasta n poblados (nombre, poblacion, x, y) dentro de geom, los de más población primero (GeoNames fcode 'P')."""
    try:
        gn = _a_utm([r for r in _geonames(carpeta_datos) if r[6] == "P"])
        gn.sort(key=lambda c: (not c[1].startswith("PPLA"), -c[2]))
        sep = 15000 if n <= 4 else 9000 if n <= 8 else 5000
        return [(c[0], c[2], c[4], c[5]) for c in _min_sep(gn, geom, n, sep)]
    except Exception as e:
        print("  (pueblos no disponibles:", repr(e)[:90], ")"); return []


def cimas(geom, carpeta_datos, n=4):
    """Hasta n picos (nombre, altitud_o_None, x, y) dentro de geom (GeoNames 'PK'/'MT'/'HLL'), los más altos primero."""
    try:
        gn = _a_utm([r for r in _geonames(carpeta_datos) if r[7] in ("PK", "MT", "HLL")])
        gn.sort(key=lambda c: -(c[3] or 0))
        return [(c[0], c[3], c[4], c[5]) for c in _min_sep(gn, geom, n, 6000)]
    except Exception as e:
        print("  (picos no disponibles:", repr(e)[:90], ")"); return []


def montanas(geom, carpeta_datos, n=3):
    """Hasta n cordilleras/sierras con nombre (nombre, x, y) dentro de geom (GeoNames 'MTS')."""
    try:
        gn = _a_utm([r for r in _geonames(carpeta_datos) if r[7] == "MTS"])
        gn.sort(key=lambda c: -c[2])                                                  # sin altitud propia: por "población" asociada (desempate estable)
        return [(c[0], c[4], c[5]) for c in _min_sep(gn, geom, n, 12000)]
    except Exception as e:
        print("  (montañas no disponibles:", repr(e)[:90], ")"); return []


def _recortar_lineas(lineas, geom):
    """Recorta cada línea (array Nx2) al polígono de la provincia; una línea puede partirse en varios tramos."""
    from shapely.geometry import LineString
    from shapely import get_parts
    out = []
    for ln in lineas:
        if len(ln) < 2: continue
        rec = LineString(ln).intersection(geom)
        partes = get_parts(rec) if rec.geom_type.startswith("Multi") or rec.geom_type == "GeometryCollection" else [rec]
        for p in partes:
            if p.geom_type == "LineString" and len(p.coords) >= 2: out.append(np.array(p.coords))
    return out


# ------------------------------------------------------------------ ríos (OpenStreetMap)
def rios(geom, carpeta_datos, etiqueta):
    """Líneas (array Nx2 en EPSG:32619) de los ríos (`waterway=river`) que cruzan geom. Se cachean por provincia."""
    cache = os.path.join(carpeta_datos, f"rios_{etiqueta}.pkl".replace(" ", "_"))
    try:
        if os.path.exists(cache): lineas = pickle.load(open(cache, "rb"))
        else:
            s, w, n, e = geom.bounds[1], geom.bounds[0], geom.bounds[3], geom.bounds[2]
            T = Transformer.from_crs(UTM, 4326, always_xy=True)
            (w, s), (e, n) = T.transform([w, e], [s, n])
            q = '[out:json][timeout:180];way["waterway"="river"](%.5f,%.5f,%.5f,%.5f);out geom;' % (s, w, n, e)
            d, ok = None, False
            for url in OVERPASS:
                try:
                    r = httpx.post(url, data={"data": q}, timeout=240, headers={"User-Agent": "mapa-geologia/1.0"}); r.raise_for_status(); d = r.json(); ok = True; break
                except Exception as ex:
                    print(f"    (Overpass {url.split('/')[2]}: {type(ex).__name__})")
            if not ok: raise RuntimeError("Overpass no respondió")
            Ti = Transformer.from_crs(4326, UTM, always_xy=True); lineas = []
            for el in d.get("elements", []):
                if el.get("type") != "way" or len(el.get("geometry", [])) < 2: continue
                lon = [p["lon"] for p in el["geometry"]]; lat = [p["lat"] for p in el["geometry"]]
                x, y = Ti.transform(lon, lat); lineas.append(np.column_stack([x, y]))
            os.makedirs(carpeta_datos, exist_ok=True); pickle.dump(lineas, open(cache, "wb"))
        return _recortar_lineas(lineas, geom)
    except Exception as e:
        print("  (ríos no disponibles:", repr(e)[:90], ")"); return []


# ------------------------------------------------------------------ huella construida (Overture Maps / OpenStreetMap)
def _version_overture():
    import re
    r = httpx.get("https://overturemaps-us-west-2.s3.amazonaws.com/?list-type=2&prefix=release/&delimiter=/", timeout=60); r.raise_for_status()
    v = sorted(re.findall(r"<Prefix>release/([^/<]+)/</Prefix>", r.text))
    if not v: raise RuntimeError("sin versiones de Overture")
    return v[-1]


def _edificios_overture(w, s, e, n):
    import duckdb, shapely
    ver = _version_overture(); con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial; SET s3_region='us-west-2';")
    ruta = f"s3://overturemaps-us-west-2/release/{ver}/theme=buildings/type=building/*"
    filas = con.execute(f"SELECT ST_AsWKB(geometry) FROM read_parquet('{ruta}', hive_partitioning=1) "
                        f"WHERE bbox.xmin<={e} AND bbox.xmax>={w} AND bbox.ymin<={n} AND bbox.ymax>={s}").fetchall()
    g = shapely.from_wkb([bytes(f[0]) for f in filas]); partes = shapely.get_parts(g)
    polis = [p for p in partes if p.geom_type == "Polygon"]
    return polis, f"Overture Maps {ver}"


def _edificios_osm(w, s, e, n):
    """Respaldo: edificios de OpenStreetMap vía Overpass, en teselas (una provincia es mucho área para una sola consulta)."""
    from shapely.geometry import Polygon
    polis = []; xs = np.linspace(w, e, 5); ys = np.linspace(s, n, 5)
    for i in range(4):
        for j in range(4):
            bb = f"{ys[j]:.5f},{xs[i]:.5f},{ys[j + 1]:.5f},{xs[i + 1]:.5f}"; q = '[out:json][timeout:180];way["building"](%s);out geom;' % bb; ok = False
            for url in OVERPASS:
                try:
                    r = httpx.post(url, data={"data": q}, timeout=300, headers={"User-Agent": "mapa-geologia/1.0"}); r.raise_for_status(); d = r.json()
                    for el in d.get("elements", []):
                        pts = el.get("geometry", [])
                        if el.get("type") == "way" and len(pts) >= 4: polis.append(Polygon([(p["lon"], p["lat"]) for p in pts]))
                    ok = True; break
                except Exception as ex:
                    print(f"    (Overpass {url.split('/')[2]}: {type(ex).__name__})")
            if not ok: raise RuntimeError("Overpass no respondió")
    return polis, "OpenStreetMap (Overpass)"


def edificios(geom, carpeta_datos, etiqueta):
    """Edificios (lista de polígonos shapely en EPSG:32619, solo los de el recuadro de `geom`) y el nombre de la fuente.
    Overture Maps y, si falla, OpenStreetMap. Se cachea por provincia en `carpeta_datos`. Devuelve ([], None) si no hay datos."""
    import shapely
    try:
        cache = os.path.join(carpeta_datos, f"edificios_{etiqueta}.pkl".replace(" ", "_"))
        if os.path.exists(cache):
            polis, fuente = pickle.load(open(cache, "rb"))
        else:
            T = Transformer.from_crs(UTM, 4326, always_xy=True)
            x0, y0, x1, y1 = geom.bounds; (w, e), (s, n) = T.transform([x0, x1], [y0, y1])
            print("  huella construida: leyendo edificios…")
            try: polis, fuente = _edificios_overture(w, s, e, n)
            except Exception as ex:
                print(f"    (Overture no disponible: {repr(ex)[:90]}; pruebo OpenStreetMap)"); polis, fuente = _edificios_osm(w, s, e, n)
            os.makedirs(carpeta_datos, exist_ok=True); pickle.dump((polis, fuente), open(cache, "wb"))
        if not len(polis): return [], None
        if abs(polis[0].bounds[0]) <= 180:                                            # vienen en lon/lat: reproyectar a UTM de una vez (vectorizado)
            Ti = Transformer.from_crs(4326, UTM, always_xy=True)
            polis = list(shapely.transform(np.array(polis, dtype=object), lambda c: np.column_stack(Ti.transform(c[:, 0], c[:, 1]))))
        return polis, fuente
    except Exception as e:
        print("  (edificios no disponibles:", repr(e)[:140], ")"); return [], None


def construida(geom, carpeta_datos, etiqueta, ancho=2200):
    """Máscara booleana (alto, ancho) de la huella de edificios sobre el recuadro de `geom` (EPSG:32619), más (x0, y1, cs) para
    dibujarla con imshow. None si no hay datos."""
    try:
        polis, fuente = edificios(geom, carpeta_datos, etiqueta)
        if not polis: print("  (huella construida: no hay edificios en esta provincia)"); return None
        from rasterio.features import rasterize
        from rasterio.transform import from_origin
        x0, y0, x1, y1 = geom.bounds; cs = (x1 - x0) / ancho; Wp = ancho; Hp = max(1, int(round((y1 - y0) / cs)))
        tr = from_origin(x0, y1, cs, cs)
        mask = rasterize([(p, 1) for p in polis if p.is_valid and not p.is_empty], out_shape=(Hp, Wp), transform=tr, dtype=np.uint8, all_touched=True)
        dentro = rasterize([(geom, 1)], out_shape=(Hp, Wp), transform=tr, dtype=np.uint8, all_touched=True)      # solo lo que cae dentro de la provincia
        mask = mask & dentro
        print(f"  huella construida: {len(polis)} edificios · {fuente}")
        return (mask.astype(bool), x0, y1, cs)
    except Exception as e:
        print("  (huella construida no disponible:", repr(e)[:140], ")"); return None


# ------------------------------------------------------------------ dibujo sobre un eje de matplotlib (lo comparten los mapas plano y de capacidad)
def dibujar_base(a, geom, carpeta_datos, etiqueta, construida_on=False, rios_on=False, z_construida=2.5, z_rios=3):
    """Huella construida (mancha gris) y ríos: van bajo el límite provincial."""
    if construida_on:
        try:
            m = construida(geom, carpeta_datos, etiqueta)
            if m is not None:
                mk, mx0, my1, mcs = m
                rgba = np.zeros((*mk.shape, 4), np.float32); rgba[..., :3] = 0.12; rgba[..., 3] = np.where(mk, 0.55, 0.0)
                a.imshow(rgba, extent=(mx0, mx0 + mk.shape[1] * mcs, my1 - mk.shape[0] * mcs, my1), origin="upper", zorder=z_construida, interpolation="nearest")
        except Exception as e:
            print("  (huella construida: no se pudo dibujar:", repr(e)[:90], ")")
    if rios_on:
        try:
            for ln in rios(geom, carpeta_datos, etiqueta):
                a.plot(ln[:, 0], ln[:, 1], color="#1c5a8c", lw=1.1, zorder=z_rios, solid_capstyle="round")
        except Exception as e:
            print("  (ríos: no se pudieron dibujar:", repr(e)[:90], ")")


# ------------------------------------------------------------------ pie de página sin superposiciones
def colocar_pie(fig, lineas, fontsize=8.8, color="#222", paso_in=0.22, abajo_in=0.24, margen_in=0.16):
    """Escribe las líneas del pie (créditos) abajo del todo. Si algún texto del mapa (escala, gráfico, notas…) baja hasta donde
    va el pie, agranda la figura por abajo y sube todo lo demás, para que nada se monte. Devuelve el alto final en pulgadas."""
    import matplotlib.text as mtext
    lineas = [l for l in lineas if l] or [""]
    FW, FH = fig.get_size_inches(); r = fig.canvas.get_renderer(); dpi = fig.dpi
    alto_pie = abajo_in + paso_in * (len(lineas) - 1) + 0.5 * fontsize / 72 + margen_in     # hasta dónde sube el pie (pulgadas desde abajo)
    ymin = FH
    for t in fig.findobj(mtext.Text):
        if not t.get_visible() or not str(t.get_text()).strip(): continue
        try: bb = t.get_window_extent(r)
        except Exception: continue
        if t.get_clip_on() and t.get_clip_box() is not None:                                # un texto recortado por su mapa cuenta solo lo que se ve
            from matplotlib.transforms import Bbox
            cb = t.get_clip_box()
            if bb.x1 < cb.x0 or bb.x0 > cb.x1 or bb.y1 < cb.y0 or bb.y0 > cb.y1: continue
            bb = Bbox.intersection(bb, cb) or bb
        if bb.width > 0 and bb.height > 0: ymin = min(ymin, bb.y0 / dpi)
    for ax in fig.axes:                                                                     # ejes visibles (p. ej. el gráfico de barras)
        if ax.axison:
            try: ymin = min(ymin, ax.get_tightbbox(r).y0 / dpi)
            except Exception: pass
    falta = alto_pie - ymin
    if falta > 0:                                                                           # agranda por abajo y sube el resto
        nuevo = FH + falta; k = FH / nuevo; d = falta / nuevo
        for ax in fig.axes:
            pos = ax.get_position(); ax.set_position([pos.x0, pos.y0 * k + d, pos.width, pos.height * k])
        for t in list(fig.texts):
            x, y = t.get_position(); t.set_position((x, y * k + d))
        fig.set_size_inches(FW, nuevo); FH = nuevo
    n = len(lineas)
    for i, l in enumerate(lineas):
        fig.text(0.5, (abajo_in + paso_in * (n - 1 - i)) / FH, l, ha="center", va="center", fontsize=fontsize, color=color)
    return FH


# ------------------------------------------------------------------ municipios (límites oficiales del IGN, municipios.gpkg)
ARCHIVO_MUNICIPIOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "municipios.gpkg")
_MINUSC = {"de", "del", "la", "las", "los", "el", "y"}


def _nombre_mun(n):
    n = str(n or "").strip()
    return " ".join(w.lower() if (i and w.lower() in _MINUSC) else (w if w[:1].isupper() else w.capitalize()) for i, w in enumerate(n.split()))


def municipios(geom, archivo=None):
    """Municipios del IGN que caen en `geom` (EPSG:32619): lista de (nombre, geometría recortada a geom). Cuenta un municipio si al menos
    la mitad de su área queda dentro (así no salen los vecinos que solo tocan el borde)."""
    import geopandas as gpd
    archivo = archivo or ARCHIVO_MUNICIPIOS
    if not os.path.exists(archivo): print("  (municipios: no encuentro", os.path.basename(archivo), ")"); return []
    m = gpd.read_file(archivo, bbox=tuple(geom.bounds)).to_crs(UTM)
    campo = "TOPO2" if "TOPO2" in m.columns else ("TOPONIMIA" if "TOPONIMIA" in m.columns else m.columns[0])
    sal = []
    for _, r in m.iterrows():
        g = r.geometry
        if g is None or g.is_empty: continue
        g = g.buffer(0); dentro = g.intersection(geom)
        if dentro.is_empty or dentro.area < 0.5 * g.area: continue
        sal.append((_nombre_mun(r[campo]), dentro))
    return sorted(sal, key=lambda t: -t[1].area)


def _punto_rotulo(g):
    """Punto interior cómodo para el nombre (polo de inaccesibilidad: lejos de los bordes)."""
    try:
        from shapely.ops import polylabel
        p = max(getattr(g, "geoms", [g]), key=lambda x: x.area)
        return polylabel(p, tolerance=max(10.0, (p.area ** 0.5) / 200))
    except Exception: return g.representative_point()


def lineas_municipios(geom, munis):
    """Límites entre municipios (sin repetir el borde exterior de la provincia): lista de arrays Nx2 en UTM."""
    from shapely.ops import unary_union
    borde = geom.boundary.buffer(30)
    lin = unary_union([g.boundary for _, g in munis]).difference(borde)
    return [np.asarray(l.coords) for l in getattr(lin, "geoms", [lin]) if l.geom_type == "LineString" and l.length > 0]


def dibujar_municipios(a, geom, tam=None, z_lin=4.5, z_txt=6.8):
    """Límites municipales (línea gris discontinua) y nombre de cada municipio, para los mapas planos."""
    import matplotlib.patheffects as pe
    try:
        munis = municipios(geom)
        for ln in lineas_municipios(geom, munis):
            a.plot(ln[:, 0], ln[:, 1], color="#333333", lw=0.8, ls=(0, (4, 2.2)), zorder=z_lin, solid_capstyle="round")
        f = factor_tam(tam, "municipios"); halo = [pe.withStroke(linewidth=max(1.4, 2.8 * f), foreground="white")]
        for nom, g in munis:
            p = _punto_rotulo(g)
            a.text(p.x, p.y, nom.upper(), fontsize=7.6 * f, fontweight="semibold", color="#333", ha="center", va="center", zorder=z_txt, path_effects=halo, wrap=False)
        print(f"  municipios: {len(munis)}")
    except Exception as e:
        print("  (municipios: no se pudieron dibujar:", repr(e)[:90], ")")


def factor_tam(tam, clave):
    """Escala del rótulo de `clave` ("pueblos", "picos", "montanas" o "municipios"). `tam`: None (1,0 = tamaño estándar), un número (para todos) o un dict por tipo."""
    if tam is None: return 1.0
    if isinstance(tam, (int, float)): return max(0.2, float(tam))
    return max(0.2, float(tam.get(clave, 1.0)))


def dibujar_rotulos(a, geom, carpeta_datos, ancho_mapa, n_pueblos=0, n_picos=0, n_montanas=0, z=7, tam=None):
    """Pueblos, montañas y picos (con halo blanco): van sobre el límite provincial. tam = escala del texto y de los marcadores (ver factor_tam)."""
    import matplotlib.patheffects as pe
    w = ancho_mapa
    if n_pueblos:
        f = factor_tam(tam, "pueblos"); halo = [pe.withStroke(linewidth=max(1.2, 2.6 * f), foreground="white")]
        for nom, pob, x, y in pueblos(geom, carpeta_datos, n_pueblos):
            a.plot(x, y, "o", ms=max(2.0, 4.2 * f), mfc="#222", mec="white", mew=0.6, zorder=z)
            a.text(x + 0.010 * w * (0.5 + 0.5 * f), y, nom.upper(), fontsize=7.6 * f, fontweight="bold", color="#111", va="center", zorder=z, path_effects=halo)
    if n_montanas:
        f = factor_tam(tam, "montanas"); halo = [pe.withStroke(linewidth=max(1.2, 2.6 * f), foreground="white")]
        for nom, x, y in montanas(geom, carpeta_datos, n_montanas):
            a.text(x, y, nom, fontsize=8.2 * f, style="italic", color="#3a3a3a", ha="center", va="center", zorder=z, path_effects=halo)
    if n_picos:
        f = factor_tam(tam, "picos"); halo = [pe.withStroke(linewidth=max(1.2, 2.6 * f), foreground="white")]
        for nom, alt, x, y in cimas(geom, carpeta_datos, n_picos):
            a.plot(x, y, "^", ms=max(3.0, 6.5 * f), mfc="#222", mec="white", mew=0.7, zorder=z)
            a.text(x + 0.010 * w * (0.5 + 0.5 * f), y, f"{nom}\n{alt} m" if alt else nom, fontsize=7.2 * f, color="#111", va="center", zorder=z, path_effects=halo, linespacing=1.15)


# ------------------------------------------------------------------ relieve sombreado (DEM) para poner debajo de un mapa
def relieve(geom, carpeta_datos, etiqueta, dem=None, exageracion=2.0, ancho=2400, azimut=315.0, altura=40.0, gpu=False):
    """Relieve sombreado (gris) del recuadro de `geom` (EPSG:32619), recortado a la provincia. Devuelve (rgba float32 (alto, ancho, 4), x0, y1, cs) o None.
    DEM: SRTM / Terrarium de AWS (~19 m; se baja por teselas y se guarda en `carpeta_datos/terrarium`) o, con `dem="ruta*.tif"`
    (varios separados por «;»), tus propios GeoTIFF. exageracion = exageración vertical (1 = real; 2–3 se ve mejor en provincias llanas). gpu=True calcula el sombreado en la GPU (CuPy) si hay; si no, en CPU."""
    try:
        import glob
        import rasterio
        from rasterio.features import rasterize
        from rasterio.transform import from_origin
        from rasterio.warp import reproject, Resampling
        x0, y0, x1, y1 = geom.bounds; cs = max(19.0, (x1 - x0) / ancho); m = 2 * cs
        x0 -= m; y0 -= m; x1 += m; y1 += m
        Wp = int(math.ceil((x1 - x0) / cs)); Hp = int(math.ceil((y1 - y0) / cs)); tr = from_origin(x0, y0 + Hp * cs, cs, cs); ytop = y0 + Hp * cs
        z = np.full((Hp, Wp), np.nan, np.float32)

        def _poner(src_band, **kw):
            tmp = np.full((Hp, Wp), np.nan, np.float32)
            reproject(src_band, tmp, dst_transform=tr, dst_crs=f"EPSG:{UTM}", resampling=Resampling.bilinear, dst_nodata=np.nan, **kw)
            mk = np.isnan(z) & ~np.isnan(tmp); z[mk] = tmp[mk]
        if dem:                                                                         # GeoTIFF propios
            archivos = []
            for pat in dem.split(";"): archivos += glob.glob(pat.strip())
            if not archivos: print("  (relieve: no hay DEM para esta zona)"); return None
            for f in archivos:
                with rasterio.open(f) as s: _poner(rasterio.band(s, 1))
            fuente_txt = f"{len(archivos)} GeoTIFF propio(s)"
        else:                                                                           # SRTM / Terrarium (~19 m)
            import mdt
            T = Transformer.from_crs(UTM, 4326, always_xy=True); (lo0, lo1), (la0, la1) = T.transform([x0, x1], [y0, ytop])
            bb = (min(lo0, lo1), min(la0, la1), max(lo0, lo1), max(la0, la1))
            print("  relieve: bajando MDT SRTM / Terrarium (~19 m)…")
            mos, tf_m = mdt.terrarium(bb, carpeta=os.path.join(carpeta_datos, "terrarium"))
            _poner(mos, src_transform=tf_m, src_crs="EPSG:3857"); fuente_txt = "SRTM / Terrarium"
        z = np.nan_to_num(z, nan=0.0) * float(exageracion)
        az, al = math.radians(azimut), math.radians(altura)

        def _sombrear(xp, zz):
            gy, gx = xp.gradient(zz, cs); gn = -gy                                      # filas hacia abajo -> derivada hacia el norte
            nz = 1.0 / xp.sqrt(gx ** 2 + gn ** 2 + 1.0)
            hs = (-gx * math.cos(al) * math.sin(az) - gn * math.cos(al) * math.cos(az) + math.sin(al)) * nz
            return xp.clip(hs / math.sin(al), 0, 1.25) / 1.25                           # terreno llano ≈ 0,8
        xp, disp = gpu_mod.modulo(gpu)
        try:
            gris = gpu_mod.a_numpy(_sombrear(xp, xp.asarray(z)))
        except Exception as e:                                                          # cualquier fallo de la GPU: se rehace en CPU
            print("  (relieve: falló la GPU, se calcula en CPU:", repr(e)[:90], ")"); gris = _sombrear(np, z); disp = "CPU"
        dentro = rasterize([(geom, 1)], out_shape=(Hp, Wp), transform=tr, dtype=np.uint8, all_touched=True).astype(bool)
        rgba = np.zeros((Hp, Wp, 4), np.float32); rgba[..., :3] = gris[..., None]; rgba[..., 3] = dentro
        print(f"  relieve: {fuente_txt}, {cs:.0f} m/px · sombreado en {disp}")
        return rgba, x0, ytop, cs
    except Exception as e:
        print("  (relieve no disponible:", repr(e)[:140], ")"); return None
