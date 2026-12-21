"""Planos geológicos provinciales del SGN (PDF vectorial de ArcMap, 1:100 000, recortados del mapa 1:250 000) -> capa de unidades
georreferenciada (EPSG:32619) lista para `mapa_blender.generar_blender(capa=...)` o para dibujar en plano.

Qué hace, para cualquiera de las 32 provincias:
  1. Descarga el PDF desde sgn.gob.do (y lo guarda en caché).
  2. Georreferencia con la cuadrícula del propio plano (líneas de «Measured Grid» + rótulos «300000m.E», «2150000m.N»; datum NAD27 / UTM 19N).
  3. Extrae los POLÍGONOS RELLENOS de cada unidad (color de relleno = unidad; sin tramas, ríos, curvas ni rótulos).
     Si el plano pinta las unidades con tramas de imagen y casi no trae rellenos (Distrito Nacional), cae a un método por píxeles.
  4. Lee la leyenda del plano (códigos y descripciones) y, con los códigos impresos sobre el mapa, pone nombre a cada color.
"""
import os, re, sys, collections, unicodedata
import numpy as np

URL = "https://sgn.gob.do/images/docs/repo/mg100_prov/MG_100_{}.pdf"
ARCHIVOS = {  # nombre normalizado de la provincia -> sufijo del archivo en el SGN
    "azua": "Azua", "baoruco": "Baoruco", "barahona": "Barahona", "dajabon": "Dajabon", "distritonacional": "DN", "duarte": "Duarte",
    "elseibo": "El_Seibo", "eliaspina": "Elias_Pina", "espaillat": "Espaillat", "hatomayor": "Hato_Mayor", "hermanasmirabal": "Hermanas_Mirabal",
    "independencia": "Independencia", "laaltagracia": "La_Altagracia", "laromana": "La_Romana", "lavega": "La_Vega",
    "mariatrinidadsanchez": "Maria_Trinidad_Sanchez", "monsenornouel": "Monsenor_Nouel", "montecristi": "Monte_Cristi",
    "monteplata": "Monte_Plata", "pedernales": "Pedernales", "peravia": "Peravia", "puertoplata": "Puerto_Plata", "samana": "Samana",
    "sancristobal": "San_Cristobal", "sanjosedeocoa": "SanJosedeOcoa", "sanjuan": "San_Juan", "sanpedrodemacoris": "SanPedrodeMacoris",
    "santiago": "Santiago", "santiagorodriguez": "Santiago_Rodriguez", "santodomingo": "Santo_Domingo", "sanchezramirez": "Sanchez_Ramirez",
    "valverde": "Valverde"}


def clave(s):
    return re.sub(r"[^a-z]", "", unicodedata.normalize("NFD", s.lower()).encode("ascii", "ignore").decode())


class SGNNoResponde(SystemExit):
    """El servidor del SGN no entregó el PDF (caído, lento o sin red). El mensaje ya explica qué hacer."""


def _es_pdf(ruta):
    try: return os.path.getsize(ruta) > 1000 and open(ruta, "rb").read(4) == b"%PDF"
    except Exception: return False


def _buscar_copia(nombre, carpeta):
    """Una copia ya descargada o subida del PDF: en `carpeta`, en la carpeta actual, en /content o en tu Google Drive montado."""
    import glob
    for pat in (os.path.join(carpeta, nombre), nombre, os.path.join("/content", nombre), os.path.join("/content/datos_sgn", nombre),
                os.path.join("/content/drive/MyDrive", nombre), os.path.join("/content/drive/MyDrive/*", nombre), os.path.join("/content/drive/MyDrive/*/*", nombre)):
        for r in sorted(glob.glob(pat)):
            if _es_pdf(r): return r
    return None


def descargar_plano(provincia, carpeta="datos_sgn", intentos=4, esperas=(10, 20, 40), verbose=True):
    """Devuelve la ruta del PDF geológico provincial del SGN: usa una copia guardada si existe (carpeta de datos, /content o Drive montado);
    si no, lo descarga de sgn.gob.do reintentando varias veces con espera (el servidor a veces da error 5xx, p. ej. 522, por estar caído o lento)."""
    import shutil, time
    k = clave(provincia)
    if k not in ARCHIVOS: raise SystemExit(f"No conozco la provincia «{provincia}». Usa uno de los nombres de provincias().")
    nombre = f"MG_100_{ARCHIVOS[k]}.pdf"
    os.makedirs(carpeta, exist_ok=True); ruta = os.path.join(carpeta, nombre)
    copia = _buscar_copia(nombre, carpeta)
    if copia:
        if os.path.abspath(copia) != os.path.abspath(ruta): shutil.copy(copia, ruta)
        return ruta
    import httpx
    ultimo = "sin respuesta"
    for i in range(intentos):
        try:
            r = httpx.get(URL.format(ARCHIVOS[k]), follow_redirects=True, timeout=90, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code == 200 and r.content[:4] == b"%PDF":
                open(ruta, "wb").write(r.content); return ruta
            ultimo = f"error {r.status_code}"
            if r.status_code == 404: break                                     # no existe: no tiene sentido reintentar
        except Exception as e:
            ultimo = type(e).__name__
        if i < intentos - 1:
            esp = esperas[min(i, len(esperas) - 1)]
            if verbose: print(f"  El servidor del SGN no respondió ({ultimo}). Reintento {i + 2} de {intentos} en {esp} s…")
            time.sleep(esp)
    raise SGNNoResponde(
        f"No pude descargar el plano geológico de {provincia} del SGN: su página (sgn.gob.do) no responde ahora ({ultimo}). "
        f"No es un fallo del cuaderno, es su servidor, y suele volver en un rato.\n"
        f"Qué puedes hacer:\n"
        f"  1. Esperar unos minutos y pulsar «Generar mapa» otra vez.\n"
        f"  2. Elegir «Geología → Mi capa geológica» en el panel, que no depende del SGN.\n"
        f"  3. Si tienes el PDF {nombre}, subirlo a la carpeta «{carpeta}/» de Colab o dejarlo en tu Google Drive (montado): el panel lo encuentra solo.")


# ------------------------------------------------------------------ georreferencia
def _georref(pg):
    """Devuelve (E,N en el datum del plano) <- (x,y del papel) y su inversa, más el EPSG del datum del plano."""
    W, H = pg.rect.width, pg.rect.height
    words = pg.get_text("words"); txt = " ".join(w[4] for w in words)
    epsg = 26719 if re.search(r"NAD\s?27", txt, re.I) else 32619
    dr = pg.get_drawings()
    V = sorted({round((d["rect"].x0 + d["rect"].x1) / 2, 2) for d in dr if d["rect"].height > 0.5 * H and d["rect"].width < 3})
    Hh = sorted({round((d["rect"].y0 + d["rect"].y1) / 2, 2) for d in dr if d["rect"].width > 0.5 * W and d["rect"].height < 3})
    if len(V) < 2 or len(Hh) < 2: raise SystemExit("No encuentro la cuadrícula del plano (líneas de «Measured Grid»).")
    ex, ny = [], []
    for w in words:
        m = re.fullmatch(r"(\d{6,7})m\.([EN])", w[4])
        if not m: continue
        (ex if m.group(2) == "E" else ny).append((((w[0] + w[2]) / 2) if m.group(2) == "E" else ((w[1] + w[3]) / 2), int(m.group(1))))
    ex = [(min(V, key=lambda v: abs(v - x)), val) for x, val in ex]; ny = [(min(Hh, key=lambda v: abs(v - y)), val) for y, val in ny]
    if len({p for p, _ in ex}) < 2 or len({p for p, _ in ny}) < 2: raise SystemExit("Faltan rótulos de coordenadas (p. ej. «300000m.E») para georreferenciar.")
    (x1, e1), (x2, e2) = min(ex), max(ex); (y1, n1), (y2, n2) = min(ny), max(ny)
    ke = (e2 - e1) / (x2 - x1); kn = (n2 - n1) / (y2 - y1)
    escala = abs(ke) * 72 / 0.0254
    return dict(ll_e=lambda x: e1 + (x - x1) * ke, ll_n=lambda y: n1 + (y - y1) * kn,
                px=lambda e: x1 + (e - e1) / ke, py=lambda n: y1 + (n - n1) / kn, epsg=epsg, escala=escala)


def _a_utm(G):
    """Transformador (x,y papel) -> (E,N) EPSG:32619 y su inverso."""
    from pyproj import Transformer
    if G["epsg"] != 32619:
        t = Transformer.from_crs(f"EPSG:{G['epsg']}", "EPSG:32619", always_xy=True); ti = Transformer.from_crs("EPSG:32619", f"EPSG:{G['epsg']}", always_xy=True)
    else: t = ti = None
    def directo(x, y):
        e, n = G["ll_e"](x), G["ll_n"](y)
        if t is not None: e, n = t.transform(e, n)
        return e, n
    def inverso(e, n):
        if ti is not None: e, n = ti.transform(e, n)
        return G["px"](e), G["py"](n)
    return directo, inverso


# ------------------------------------------------------------------ leyenda
def _norm(s):
    s = s.replace("´", "'").replace("’", "'").replace("`", "'").replace("‘", "'").replace("¡", "i")
    return re.sub(r"[\s ()]+", "", s).lower()


def _leyenda(pg, dr):
    """Texto de la leyenda: descripciones «código.- texto» y celdas de color (con su posición vertical = orden estratigráfico)."""
    import pymupdf
    # el recuadro de la leyenda es el rectángulo (sin relleno) que contiene más líneas «código.- descripción»
    pat = re.compile(r"^.{1,28}?\.\s?-\s*\S")
    pts = []
    for b_ in pg.get_text("dict")["blocks"]:
        for l in b_.get("lines", []):
            t = "".join(s_["text"] for s_ in l["spans"] if "Arial" in s_["font"]).strip()
            if pat.match(t) and not t.startswith("("): pts.append((l["bbox"][0], l["bbox"][1]))
    cajas = {}
    for d in dr:
        r = d["rect"]
        if d.get("fill") is None and r.width > 250 and r.height > 100 and r.width < pg.rect.width * 0.95 and r.height < pg.rect.height * 0.6:
            cajas[tuple(round(v) for v in r)] = r
    mejor, n_mejor = None, 0
    for r in cajas.values():
        n = sum(1 for x, y in pts if r.x0 <= x <= r.x1 and r.y0 <= y <= r.y1)
        if n > n_mejor or (n == n_mejor and mejor is not None and r.get_area() < mejor.get_area()): mejor, n_mejor = r, n
    if mejor is None: return dict(desc={}, celdas={}, region=None)
    R = mejor
    spans = []
    for b in pg.get_text("dict", clip=R)["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                if ("Arial" in s["font"] or "Times" in s["font"]) and s["text"].strip():
                    spans.append((pymupdf.Rect(s["bbox"]), s["text"].strip(), s["size"]))
    tam = collections.Counter(round(s[2], 1) for s in spans if len(s[1]) > 12)
    t_desc = tam.most_common(1)[0][0] if tam else 3.8
    crudas = sorted([s for s in spans if abs(s[2] - t_desc) < 0.35], key=lambda s: s[0].x0)
    cols, lin = [], []
    for sp in crudas:                                    # columnas de texto: x0 parecidos (±8 pt)
        if cols and abs(sp[0].x0 - cols[-1][0]) <= 8: cols[-1][1].append(sp)
        else: cols.append([sp[0].x0, [sp]])
    for _, c in cols: lin += sorted(c, key=lambda s: s[0].y0)
    patron = re.compile(r"^(.{1,28}?)\.\s?-\s*(.*)$"); desc, cur = {}, None
    for r, t, sz in lin:
        m = patron.match(t)
        if m and not m.group(1).startswith("("):
            cur = dict(texto=m.group(2).strip(), x=r.x0, y=r.y1, y0=r.y0, codigo=re.sub(r"\s+", " ", m.group(1).replace("´", "'").replace("’", "'")).strip()); k = _norm(m.group(1))
            if k not in desc or len(cur["texto"]) > len(desc[k]["texto"]): desc[k] = cur
            else: cur = None
        elif cur and abs(r.x0 - cur["x"]) < 6 and 0 < r.y0 - cur["y"] < 5.5 * (t_desc / 3.8) and not t.isupper():
            cur["texto"] += " " + t; cur["y"] = r.y1
        else: cur = None
    for v in desc.values():                      # algunas descripciones del plano quedan cortadas («…con intercalaciones de»): se quita el conector final
        v["texto"] = re.sub(r"(\s+(de|del|con|y|e|a|la|el|los|las|en|o))+\s*$", "", re.sub(r"\s+", " ", v["texto"]).strip(" .,;:"))
    celdas = {}                                             # color -> y mínima (arriba = más joven), códigos y rectángulos de sus celdas
    import itertools
    peq = [s for s in spans if len(s[1]) <= 18]                  # códigos (a veces partidos en trozos) dentro de las celdas de color
    for d in dr:
        f = d.get("fill"); r = d["rect"]
        if f is None or not r.intersects(R): continue
        col = tuple(round(c, 3) for c in f)
        if sum(col) >= 2.999 or sum(col) <= 0.001 or r.width < 5 or r.height < 3.5 or r.width > 120 or r.height > 90: continue
        g = celdas.setdefault(col, dict(y=1e9, codigos=[], rects=[]))
        g["rects"].append(r); g["y"] = min(g["y"], r.y0)
        frag = [_norm(t) for rr, t, _ in sorted(peq, key=lambda p: (p[0].y0, p[0].x0)) if r.contains(rr.tl) or (rr & r).get_area() > 0.6 * rr.get_area()]
        cand = dict.fromkeys(frag)                        # dict = conjunto con orden fijo (un set cambia de orden en cada ejecución y el código principal de la unidad variaba)
        if 2 <= len(frag) <= 4:                           # texto vertical partido en trozos: prueba todas las uniones
            for n in range(2, len(frag) + 1):
                for sub in itertools.permutations(frag, n): cand["".join(sub)] = None
        for c in cand:
            if c in desc and c not in g["codigos"]: g["codigos"].append(c)
    return dict(desc=desc, celdas=celdas, region=R)


# ------------------------------------------------------------------ rellenos
def _anillos(d):
    anillos, cur = [], []
    for it in d["items"]:
        if it[0] != "l": continue
        p1, p2 = it[1], it[2]
        if cur and (abs(cur[-1][0] - p1.x) > 1e-3 or abs(cur[-1][1] - p1.y) > 1e-3): anillos.append(cur); cur = []
        if not cur: cur.append((p1.x, p1.y))
        cur.append((p2.x, p2.y))
    if cur: anillos.append(cur)
    return anillos


def _rellenos_vector(dr, directo, aoi, excluir=None):
    import shapely
    from shapely.geometry import Polygon
    grupos = {}
    for d in dr:
        f = d.get("fill")
        if f is None: continue
        col = tuple(round(c, 3) for c in f)
        if sum(col) >= 2.999 or sum(col) <= 0.001: continue
        if excluir is not None and d["rect"].intersects(excluir) and d["rect"].get_area() < excluir.get_area(): continue
        geom = None
        for a in _anillos(d):
            if len(a) < 4: continue
            pts = [directo(x, y) for x, y in a]
            p = shapely.make_valid(Polygon(pts))
            if p.is_empty: continue
            if aoi is not None and not aoi.intersects(p.representative_point()): continue
            geom = p if geom is None else geom.symmetric_difference(p)
        if geom is not None and not geom.is_empty: grupos.setdefault(col, []).append(geom)
    return {c: shapely.make_valid(shapely.unary_union(g)) for c, g in grupos.items()}


def _rellenos_raster(pg, directo, inverso, geom, colores, dpi=110):
    """Plan B (Distrito Nacional): clasifica por píxeles, dentro de la provincia, según el color más cercano de la leyenda."""
    import pymupdf, shapely
    from scipy import ndimage as ndi
    from rasterio.features import shapes
    from rasterio.transform import Affine
    from shapely.geometry import shape
    xs, ys = [], []
    for x, y in np.array(geom.buffer(300).convex_hull.exterior.coords):
        px, py = inverso(x, y); xs.append(px); ys.append(py)
    clip = pymupdf.Rect(min(xs), min(ys), max(xs), max(ys)); z = dpi / 72
    pix = pg.get_pixmap(dpi=dpi, clip=clip, alpha=False)
    im = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)[..., :3]
    im = ndi.median_filter(im, size=(5, 5, 1))
    cols = list(colores); C = np.array([[v * 255 for v in c] for c in cols], np.float32)
    d = ((im[:, :, None, :].astype(np.float32) - C[None, None]) ** 2).sum(-1); cls = d.argmin(-1).astype(np.uint8)
    # transformación píxel -> UTM (aprox. afín con las 3 esquinas, el plano es casi ortogonal)
    p0 = np.array(directo(clip.x0, clip.y0)); px_ = np.array(directo(clip.x1, clip.y0)); py_ = np.array(directo(clip.x0, clip.y1))
    A = Affine(( px_[0] - p0[0]) / pix.width, (py_[0] - p0[0]) / pix.height, p0[0], (px_[1] - p0[1]) / pix.width, (py_[1] - p0[1]) / pix.height, p0[1])
    dentro = np.zeros(cls.shape, np.uint8)
    from rasterio.features import rasterize
    dentro = rasterize([(geom, 1)], out_shape=cls.shape, transform=A, fill=0, dtype="uint8")
    ok = np.zeros(cls.shape, bool); lim = int(1e6 / (12.0 * 12.0 * (110.0 / dpi) ** 2))      # componentes < ~1 km² se consideran ruido (rótulos, tramas)
    keep = np.full(cls.shape, 255, np.uint8)
    for i, c in enumerate(cols):
        m = (cls == i) & (dentro == 1)
        lab, n = ndi.label(m)
        if n == 0: continue
        tam = ndi.sum(m, lab, range(1, n + 1)); bueno = np.isin(lab, 1 + np.flatnonzero(tam >= lim))
        keep[bueno] = i
    vac = keep == 255
    if vac.any() and not vac.all(): keep = keep[tuple(ndi.distance_transform_edt(vac, return_distances=False, return_indices=True))]
    res = {}
    for i, c in enumerate(cols):
        m = ((keep == i) & (dentro == 1)).astype(np.uint8)
        if not m.any(): continue
        polys = [shape(g) for g, v in shapes(m, mask=m.astype(bool), transform=A) if v == 1]
        polys = [p.simplify(12) for p in polys if p.area > 5e3]
        if polys: res[c] = shapely.make_valid(shapely.unary_union(polys))
    return res


# ------------------------------------------------------------------ función principal
def leer_plano(pdf, geom_prov, margen=3000, verbose=True):
    """Devuelve dict(unidades=[dict(color, geom, codigo, texto, otros, area)], escala, epsg_origen, cobertura).
    `unidades` va ordenada de más joven a más antigua (orden de la leyenda del plano)."""
    import pymupdf, shapely
    pg = pymupdf.open(pdf)[0]; dr = pg.get_drawings()
    G = _georref(pg); directo, inverso = _a_utm(G)
    if verbose: print(f"  plano {os.path.basename(pdf)}: escala 1:{G['escala']:,.0f}, datum EPSG:{G['epsg']}")
    aoi = geom_prov.buffer(margen).simplify(50)
    ley = _leyenda(pg, dr)
    rel = _rellenos_vector(dr, directo, aoi)
    cob = shapely.unary_union(list(rel.values())).intersection(geom_prov).area / geom_prov.area if rel else 0.0
    metodo = "vectorial"
    if cob < 0.5 and ley["celdas"]:
        rel = _rellenos_raster(pg, directo, inverso, geom_prov, list(ley["celdas"]))
        cob = shapely.unary_union(list(rel.values())).intersection(geom_prov).area / geom_prov.area if rel else 0.0; metodo = "por píxeles"
    if verbose: print(f"  rellenos: {len(rel)} colores, cobertura {cob * 100:.0f}% de la provincia ({metodo})")
    # etiquetas impresas sobre el mapa (códigos de unidad) -> a qué color pertenecen
    cuenta = collections.defaultdict(collections.Counter)
    if rel and ley["desc"]:
        from shapely.geometry import Point
        from shapely.prepared import prep
        pp = {c: prep(g) for c, g in rel.items()}
        for b in pg.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                t = "".join(s["text"] for s in l["spans"] if "Arial" in s["font"]).strip()
                k = _norm(t)
                if k not in ley["desc"] or (ley["region"] is not None and ley["region"].get_area() < 0.25 * pg.rect.get_area() and ley["region"].contains(pymupdf.Rect(l["bbox"]).tl)): continue
                c = pymupdf.Rect(l["bbox"]); p = Point(*directo((c.x0 + c.x1) / 2, (c.y0 + c.y1) / 2))
                if not aoi.contains(p): continue
                for col, pr_ in pp.items():
                    if pr_.contains(p): cuenta[col][k] += 1; break
    casa = collections.defaultdict(set)                    # código -> colores cuyas celdas de la leyenda lo contienen
    for col, cel in ley["celdas"].items():
        for k in cel["codigos"]: casa[k].add(col)
    unidades = []
    for col, g in rel.items():
        a = g.intersection(geom_prov).area
        if a < 0.0005 * geom_prov.area: continue                        # restos mínimos (p. ej. recuadros)
        cel = ley["celdas"].get(col)
        # un rótulo cuyo código «pertenece» (en la leyenda) a otro color es una llamada con línea que cayó en este polígono: se ignora
        cods = [k for k, _ in cuenta[col].most_common() if k not in casa or col in casa[k]]
        if cel: cods += [k for k in cel["codigos"] if k not in cods]
        if not cods and cel:                              # respaldo: leyenda en filas (celda de color a la izquierda de su descripción)
            for r in cel["rects"]:
                f = [k for k, v in ley["desc"].items() if r.y0 - 3 <= (v["y0"] + v["y"]) / 2 <= r.y1 + 3 and v["x"] >= r.x1 - 5]
                if f: cods = [min(f, key=lambda k: ley["desc"][k]["x"])]; break
        top = cods[0] if cods else None
        unidades.append(dict(color=col, geom=g, area=a, codigo=(ley["desc"][top]["codigo"] if top else None), texto=(ley["desc"][top]["texto"] if top else None),
                             otros=[ley["desc"][k]["codigo"] for k in cods[1:5]], y_ley=(cel["y"] if cel else 1e9)))
    unidades.sort(key=lambda u: (u["y_ley"], -u["area"]))
    return dict(unidades=unidades, escala=G["escala"], epsg_origen=G["epsg"], cobertura=cob, metodo=metodo)


def capa_de_plano(plano, geom_prov, nombre_max=60):
    """Convierte la lectura del plano en el dict `capa` de mapa_blender (formas, orden, nombres, paleta)."""
    formas, orden, nombres, paleta = [], [], [], []
    for i, u in enumerate(plano["unidades"]):
        k = f"U{i:02d}"
        if u["codigo"]:
            n = f"{u['codigo']} · {u['texto']}"
        else: n = "Unidad sin rótulo (color %02x%02x%02x)" % tuple(int(round(c * 255)) for c in u["color"])
        n = n.rstrip(" ,;:.")
        if len(n) > nombre_max: n = n[:nombre_max - 1].rstrip(" ,;:.") + "…"
        orden.append(k); nombres.append(n); paleta.append(tuple(int(round(c * 255)) for c in u["color"]))
        for g in (u["geom"].geoms if hasattr(u["geom"], "geoms") else [u["geom"]]):
            if g.geom_type == "Polygon": formas.append((g, k))
    return dict(formas=formas, orden=orden, nombres=nombres, paleta=paleta)
