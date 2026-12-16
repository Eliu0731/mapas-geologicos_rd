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


def factor_tam(tam, clave):
    """Escala del rótulo de `clave` ("pueblos", "picos" o "montanas"). `tam`: None (1,0 = tamaño estándar), un número (para todos) o un dict por tipo."""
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
    DEM: Copernicus GLO-30 (se baja por mosaicos de 1°, ~30 MB c/u, y se cachea en `carpeta_datos/copernicus`) o, con `dem="ruta*.tif"`
    (varios separados por «;»), tus propios GeoTIFF. exageracion = exageración vertical (1 = real; 2–3 se ve mejor en provincias llanas). gpu=True calcula el sombreado en la GPU (CuPy) si hay; si no, en CPU."""
    try:
        import glob
        import rasterio
        from rasterio.features import rasterize
        from rasterio.transform import from_origin
        from rasterio.warp import reproject, Resampling
        x0, y0, x1, y1 = geom.bounds; cs = max(30.0, (x1 - x0) / ancho); m = 2 * cs
        x0 -= m; y0 -= m; x1 += m; y1 += m
        Wp = int(math.ceil((x1 - x0) / cs)); Hp = int(math.ceil((y1 - y0) / cs)); tr = from_origin(x0, y0 + Hp * cs, cs, cs); ytop = y0 + Hp * cs
        archivos = []
        if dem:
            for pat in dem.split(";"): archivos += glob.glob(pat.strip())
        else:
            T = Transformer.from_crs(UTM, 4326, always_xy=True); (lo0, lo1), (la0, la1) = T.transform([x0, x1], [y0, y0 + Hp * cs])
            carp = os.path.join(carpeta_datos, "copernicus"); os.makedirs(carp, exist_ok=True)
            for la in range(math.floor(min(la0, la1)), math.floor(max(la0, la1)) + 1):
                for lo in range(math.floor(min(lo0, lo1)), math.floor(max(lo0, lo1)) + 1):
                    n = f"Copernicus_DSM_COG_10_{'N' if la >= 0 else 'S'}{abs(la):02d}_00_{'E' if lo >= 0 else 'W'}{abs(lo):03d}_00_DEM"; f = os.path.join(carp, n + ".tif")
                    if not os.path.exists(f):
                        print(f"  relieve: bajando {n} (≈30 MB, una sola vez)…"); r = None
                        for intento in range(4):
                            try:
                                r = httpx.get(f"https://copernicus-dem-30m.s3.amazonaws.com/{n}/{n}.tif", timeout=300, follow_redirects=True)
                                if r.status_code in (200, 404): break
                            except Exception: pass
                            import time; time.sleep(2 + 2 * intento)
                        if r is None or r.status_code != 200: print(f"    (sin mosaico {n}: esa zona saldrá sin relieve)"); continue
                        open(f, "wb").write(r.content)
                    archivos.append(f)
        if not archivos: print("  (relieve: no hay DEM para esta zona)"); return None
        z = np.full((Hp, Wp), np.nan, np.float32)
        for f in archivos:
            with rasterio.open(f) as s:
                tmp = np.full((Hp, Wp), np.nan, np.float32)
                reproject(rasterio.band(s, 1), tmp, dst_transform=tr, dst_crs=f"EPSG:{UTM}", resampling=Resampling.bilinear, dst_nodata=np.nan)
                mk = np.isnan(z) & ~np.isnan(tmp); z[mk] = tmp[mk]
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
        print(f"  relieve: {len(archivos)} mosaico(s) DEM, {cs:.0f} m/px · sombreado en {disp}")
        return rgba, x0, ytop, cs
    except Exception as e:
        print("  (relieve no disponible:", repr(e)[:140], ")"); return None
