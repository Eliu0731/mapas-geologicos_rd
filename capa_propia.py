"""Capa geológica PROPIA (GeoPackage, Shapefile, GeoJSON…) como fuente de los mapas geológicos, en lugar de los planos PDF del SGN.

Devuelve lo mismo que `sgn_geologia.leer_plano` (dict con `unidades`), así que el mapa plano, el GeoPackage de salida y el 3D de Blender
funcionan igual. Pensado para la capa del mapa geológico 1:250 000 de RD (campos SIGLAS, DLO, SERIE, SISTEMA, LITO_1…), pero sirve
para cualquier capa de polígonos: busca solo los campos de código, descripción, edad y color.

    from capa_propia import leer_capa
    plano = leer_capa("/content/drive/MyDrive/geologia.gpkg", geom_provincia)

Simbología: una unidad por código (SIGLAS). Si la capa trae un campo de color en hexadecimal (p. ej. «color» = «#a6d84a», como el
GeoPackage que exporta este proyecto), se usa tal cual; si no, el color sale de la edad (SERIE/SISTEMA, colores de la carta
cronoestratigráfica) y, para rocas ígneas, metamórficas y depósitos cuaternarios, del tipo de roca de la descripción (DLO/LITO_1).
"""
import colorsys, os, re, unicodedata

CAMPOS_CODIGO = ("SIGLAS", "SIGLAS_1", "CODIGO", "COD", "UNIDAD", "SIMBOLO", "LABEL")
CAMPOS_DESC = ("DLO", "DESCRIPCION", "DESCRIPCIO", "DESC", "LITOLOGIA", "NOMBRE_UNIDAD", "TEXTO")
CAMPOS_EDAD = ("SERIE", "EDAD", "SISTEMA", "PERIODO")
CAMPOS_LITO = ("LITO_1", "LITOLOGIA", "LITO")
CAMPOS_COLOR = ("COLOR_HEX", "HEX", "COLOR", "RGB")

# Colores base por edad (carta cronoestratigráfica internacional, algo suavizados para el mapa). De más joven a más antigua.
EDADES = [
    ("holoceno", "#fef2e0"), ("pleistoceno", "#fff2ae"), ("cuaternario", "#f9f97f"),
    ("plioceno-pleistoceno", "#ffeb85"), ("plioceno", "#ffff99"), ("mioceno-plioceno", "#fff266"), ("mioceno", "#fff04d"),
    ("oligoceno-mioceno", "#fed99a"), ("eoceno-oligoceno-mioceno", "#fdd08a"), ("oligoceno", "#fdc07a"), ("eoceno-oligoceno", "#fdba74"),
    ("eoceno", "#fdb46c"), ("paleoceno-eoceno", "#fdae66"), ("paleoceno", "#fda75f"), ("paleogeno", "#fd9a52"), ("terciario-cuaternario", "#ffe680"),
    ("terciario", "#fdc07a"), ("cretacico superior-paleogeno", "#cfd56a"), ("cretacico-terciario", "#cfd56a"), ("cretacico superior", "#a6d84a"),
    ("cretacico inferior-cretacico superior", "#99d16a"), ("cretacico inferior", "#8ccd57"), ("cretacico", "#7fc64e"),
    ("jurasico", "#34b2c9"), ("triasico", "#812b92"), ("paleozoico", "#99c08d"),
]
# Por tipo de roca (se mira en la descripción y en LITO_1). Gana sobre la edad: así las rocas ígneas y metamórficas no se confunden con las sedimentarias.
ROCAS = [
    (("agua", "lago", "laguna", "embalse", "presa"), "#a9d3ee"),
    (("marisma", "manglar", "maglar"), "#c9e6e0"), (("duna",), "#fbe8a6"), (("lacustre",), "#e2efcf"),
    (("aluvion", "aluvial"), "#fff8cc"), (("abanico", "talud"), "#f6e3a6"), (("fluvial", "terraza"), "#fff1b0"),
    (("eclogita", "esquistos azules"), "#7f8fc9"), (("ultramafic", "serpentin", "peridotit", "harzburgit"), "#3f8f6b"),
    (("piroxenit", "hornblendit"), "#5c9e7a"), (("gabro",), "#7fae86"), (("anfibolit",), "#8b8fb8"),
    (("marmol",), "#c7b8e0"), (("esquisto",), "#b6a3d6"), (("melange", "olistostroma"), "#b5aaa0"),
    (("granito",), "#f4a6a6"), (("tonalita",), "#ef8f8f"), (("diorit",), "#e7a1a1"), (("riolit", "riodacit"), "#f2b5c8"),
    (("traquiandesit", "latita", "andesit", "andosit"), "#e59ac0"), (("basalto", "toba", "aglomerado", "volcanic"), "#d98cb3"),
    (("magmatic", "arco de islas"), "#9fc27a"),
]
ORDEN_EDAD = {k: i for i, (k, _) in enumerate(EDADES)}

# Capa geológica propia fija (Google Drive, compartida con «cualquiera con el enlace»): «Mi capa geológica» la baja sola.
ENLACE_DRIVE = "https://drive.google.com/file/d/1yFNmunuz9YaV7fTqwfFPo36QtwyoZWdC/view?usp=drive_link"


def id_drive(texto):
    """Id de un archivo de Google Drive a partir de su enlace (…/file/d/ID/…, ?id=ID) o el id suelto; None si no parece un enlace de Drive."""
    t = str(texto or "").strip()
    m = re.search(r"/d/([\w-]{20,})", t) or re.search(r"[?&]id=([\w-]{20,})", t)
    if m: return m.group(1)
    return t if re.fullmatch(r"[\w-]{25,}", t) else None


def _tipo(ruta):
    """Extensión según el contenido del archivo (GeoPackage, zip o GeoJSON); None si no es ninguno (p. ej. una página de error HTML)."""
    try: cab = open(ruta, "rb").read(64)
    except Exception: return None
    if cab.startswith(b"SQLite format 3"): return ".gpkg"
    if cab.startswith(b"PK"): return ".zip"
    if cab.lstrip()[:1] == b"{": return ".geojson"
    return None


def bajar_drive(enlace=ENLACE_DRIVE, carpeta="capas_propias/drive", nombre=None, verbose=True):
    """Baja (una sola vez por sesión) el archivo de Drive del enlace y devuelve su ruta, o None si no se pudo.
    Funciona sin iniciar sesión si el archivo está compartido con «cualquiera con el enlace». `nombre`: nombre del archivo guardado (sale en el pie)."""
    fid = id_drive(enlace)
    if not fid: return None
    nombre = nombre or ("geologia" if fid == id_drive(ENLACE_DRIVE) else f"drive_{fid}")
    os.makedirs(carpeta, exist_ok=True)
    for ext in (".gpkg", ".zip", ".geojson"):                              # ya bajado antes en esta sesión
        r = os.path.join(carpeta, f"{nombre}{ext}")
        if os.path.exists(r) and _tipo(r) == ext: return r
    tmp = os.path.join(carpeta, f"{nombre}.descarga")
    if verbose: print("Bajando tu capa geológica desde Google Drive…")
    try:                                                                    # gdown (viene en Colab) maneja el aviso de «archivo grande» de Drive
        try: import gdown
        except ImportError:
            import subprocess, sys; subprocess.run([sys.executable, "-m", "pip", "install", "-q", "gdown"], check=False); import gdown
        gdown.download(id=fid, output=tmp, quiet=True)
    except Exception as e:
        if verbose: print("  gdown no pudo:", repr(e)[:120])
    if not _tipo(tmp):                                                      # respaldo: descarga directa
        try:
            import httpx
            r_ = httpx.get(f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t", follow_redirects=True, timeout=300)
            if r_.status_code == 200: open(tmp, "wb").write(r_.content)
        except Exception as e:
            if verbose: print("  descarga directa no pudo:", repr(e)[:120])
    ext = _tipo(tmp)
    if not ext:
        if os.path.exists(tmp): os.remove(tmp)
        if verbose: print("  No pude bajarla: revisa que el archivo esté compartido con «cualquiera con el enlace», o monta Drive / súbela en el panel.")
        return None
    dest = os.path.join(carpeta, f"{nombre}{ext}"); os.replace(tmp, dest)
    if verbose: print(f"  lista: {dest} ({os.path.getsize(dest) / 1e6:.1f} MB)")
    return dest


def _n(s):
    """minúsculas sin tildes ni espacios dobles (para comparar textos)."""
    s = unicodedata.normalize("NFD", str(s or "").lower()).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip()


def _campo(cols, opciones):
    up = {c.upper(): c for c in cols}
    for o in opciones:
        if o.upper() in up: return up[o.upper()]
    return None


def _hex(c):
    c = str(c or "").strip()
    if re.fullmatch(r"#?[0-9a-fA-F]{6}", c): c = c.lstrip("#"); return tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))
    m = re.fullmatch(r"\(?\s*(\d{1,3})\s*[,; ]\s*(\d{1,3})\s*[,; ]\s*(\d{1,3})\s*\)?", c)
    return tuple(int(v) / 255 for v in m.groups()) if m else None


def _edad(txt):
    t = _n(txt).replace(" - ", "-")
    if not t: return None
    if t in ORDEN_EDAD: return t
    for k, _ in EDADES:                                    # el primer nombre conocido que aparezca (los compuestos van antes)
        if k in t: return k
    return None


def _color_base(desc, lito, edad):
    t = _n(f"{lito} {desc}")
    for claves, col in ROCAS:
        if any(k in t for k in claves): return _hex(col), "roca"
    if edad: return _hex(dict(EDADES)[edad]), "edad"
    return _hex("#cfcfcf"), "sin dato"


def _variar(rgb, k):
    """k-ésima variante de un color (para que dos unidades con la misma edad no salgan iguales): alterna más claro / más oscuro."""
    if k == 0: return rgb
    h, l, s = colorsys.rgb_to_hls(*rgb)
    paso = ((k + 1) // 2) * (0.075 if k % 2 else -0.075)
    return colorsys.hls_to_rgb((h + 0.006 * k) % 1.0, min(0.93, max(0.30, l + paso)), min(1.0, s * (0.85 if k % 2 else 0.95)))


def _texto(desc):
    """«CALIZA;MARGA» -> «Caliza; marga» (las descripciones del SGN vienen en mayúsculas)."""
    d = re.sub(r"\s*;\s*", "; ", str(desc or "").strip()); d = re.sub(r"\s*:\s*", ": ", d); d = re.sub(r"\s+", " ", d)
    if d.isupper() or d.upper() == d: d = d.lower()
    return d[:1].upper() + d[1:]


def capas(ruta):
    """Lista de capas de polígonos del archivo."""
    import pyogrio
    return [str(n) for n, t in pyogrio.list_layers(ruta) if t is None or "polygon" in str(t).lower()]


def leer_capa(ruta, geom_prov, capa=None, campo_codigo=None, campo_desc=None, margen=3000, verbose=True):
    """Lee la capa propia, la recorta a la provincia (EPSG:32619) y agrupa los polígonos por unidad.
    Devuelve dict(unidades=[dict(color, geom, codigo, texto, otros, area, edad)], escala, epsg_origen, cobertura, metodo, fuente, sub2, titulo_leyenda).
    `unidades` va de más joven a más antigua (como la leyenda del SGN); el agua y las unidades sin edad, al final."""
    import geopandas as gpd, pandas as pd, shapely
    from pyproj import Transformer
    if not ruta or not os.path.exists(ruta): raise SystemExit(f"No encuentro la capa geológica propia: «{ruta}». Súbela o pon la ruta del archivo en Drive.")
    capa = capa or (capas(ruta) or [None])[0]
    import pyogrio
    info = pyogrio.read_info(ruta, layer=capa); crs = info.get("crs") or "EPSG:32619"
    aoi = geom_prov.buffer(margen)
    x0, y0, x1, y1 = aoi.bounds
    T = Transformer.from_crs(32619, crs, always_xy=True)
    xs, ys = T.transform([x0, x1, x0, x1], [y0, y0, y1, y1])
    g = gpd.read_file(ruta, layer=capa, bbox=(min(xs), min(ys), max(xs), max(ys)))
    if g.crs is None: g = g.set_crs(32619)
    g = g.to_crs(32619); g = g[g.geometry.notna() & ~g.geometry.is_empty]
    g["geometry"] = shapely.make_valid(g.geometry.values)
    cols = list(g.columns)
    fc = campo_codigo or _campo(cols, CAMPOS_CODIGO); fd = campo_desc or _campo(cols, CAMPOS_DESC)
    fe = [c for c in (_campo(cols, ("SERIE", "EDAD")), _campo(cols, ("SISTEMA", "PERIODO"))) if c]
    fl = _campo(cols, CAMPOS_LITO); fcol = _campo(cols, CAMPOS_COLOR); fid = _campo(cols, ("ID",))
    if fcol and pd.api.types.is_numeric_dtype(g[fcol]): fcol = None                 # un número de paleta (p. ej. COLOR de ArcInfo) no es un color: se genera
    if not (fc or fd): raise SystemExit(f"La capa no tiene un campo de código ni de descripción reconocible (busco {CAMPOS_CODIGO[0]} o {CAMPOS_DESC[0]}). Campos: {', '.join(cols[:20])}")
    if verbose: print(f"  capa propia {os.path.basename(ruta)} [{capa}], CRS {crs}: {len(g)} polígonos · código={fc}, descripción={fd}, edad={'/'.join(fe) or '—'}, color={fcol or 'automático'}")
    v = lambda r, c: (None if not c or r[c] is None or str(r[c]).strip() in ("", "nan", "None") else str(r[c]).strip())
    grupos = {}
    for _, r in g.iterrows():
        cod, desc = v(r, fc), v(r, fd)
        idv = v(r, fid)
        if not cod and not desc:
            if idv == "5000": cod, desc = "agua", "Cuerpos de agua (lagos y embalses)"          # en la capa 1:250 000 de RD, ID 5000 = lagos; ID 0 = mar/fuera
            else: continue
        k = cod or _n(desc)[:40]
        d = grupos.setdefault(k, dict(codigo=cod, desc=desc, geoms=[], edad=None, lito=None, color=None))
        d["geoms"].append(r.geometry)
        if not d["desc"] and desc: d["desc"] = desc
        if d["edad"] is None:
            for c in fe:
                e = _edad(v(r, c))
                if e: d["edad"] = e; break
        if d["lito"] is None and fl: d["lito"] = v(r, fl)
        if d["color"] is None and fcol: d["color"] = _hex(v(r, fcol))
    unidades, usados = [], {}
    for k, d in grupos.items():
        geom = shapely.make_valid(shapely.unary_union(d["geoms"])).intersection(aoi)
        geom = shapely.unary_union([p for p in getattr(geom, "geoms", [geom]) if p.geom_type in ("Polygon", "MultiPolygon")]) if geom.geom_type == "GeometryCollection" else geom
        a = geom.intersection(geom_prov).area
        if geom.is_empty or a < 2e-4 * geom_prov.area: continue                       # restos mínimos (bordes de hojas, astillas)
        if d["color"]: col = d["color"]
        else:
            base, _ = _color_base(d["desc"], d["lito"], d["edad"]); kb = tuple(round(c, 3) for c in base)
            col = _variar(base, usados.get(kb, 0)); usados[kb] = usados.get(kb, 0) + 1
        agua = d["codigo"] == "agua"
        unidades.append(dict(color=tuple(float(c) for c in col), geom=geom, area=a, codigo=d["codigo"], texto=_texto(d["desc"]) if d["desc"] else None,
                             otros=[], edad=d["edad"], y_ley=(9e9 if agua else ORDEN_EDAD.get(d["edad"], 5e9))))
    unidades.sort(key=lambda u: (u["y_ley"], -u["area"]))
    cob = sum(u["area"] for u in unidades) / geom_prov.area if unidades else 0.0
    if verbose: print(f"  unidades: {len(unidades)} · cobertura {cob * 100:.0f}% de la provincia")
    base = os.path.basename(ruta)
    return dict(unidades=unidades, escala=250000, epsg_origen=crs, cobertura=cob, metodo="capa propia", archivo=base,
                fuente=f"capa geológica propia ({base})", sub2="",          # sin subtítulo 2: la fuente ya va en los créditos del pie
                titulo_leyenda="Leyenda (unidades de la capa geológica)")
