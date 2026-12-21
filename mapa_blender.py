"""Mapa de cobertura del suelo 3D renderizado con Blender (Cycles) para una provincia de RD.

    from mapa_blender import generar_blender
    generar_blender("La Vega")

Flujo (el del tutorial QGIS+Blender): mapa de relieve (DEM) + mapa de color (cobertura Esri) -> malla con desplazamiento ->
cámara ortográfica + sol -> render -> título, leyenda y créditos.
Necesita Blender: o el módulo `bpy` (pip install bpy) o el binario (en Colab: instalar_blender()).
"""
import argparse, json, math, os, shutil, subprocess, sys, tarfile
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage as ndi
Image.MAX_IMAGE_PIXELS = None
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import mapa_cobertura as mc

BLENDER_URL = "https://download.blender.org/release/Blender4.2/blender-4.2.3-linux-x64.tar.xz"

FONDOS = {           # paleta de fondos para el mapa 3D; también se puede pasar una tupla (r, g, b) propia
    "blanco": (255, 255, 255), "crema": (250, 246, 236), "gris claro": (228, 228, 228),
    "azul grisáceo": (210, 219, 224), "pizarra": (46, 54, 64), "negro": (18, 18, 20),
}


def _color_fondo(fondo):
    """Resuelve `fondo` (nombre de FONDOS o tupla (r,g,b)) y dice si conviene texto claro u oscuro encima."""
    col = FONDOS.get(fondo, fondo) if isinstance(fondo, str) else tuple(fondo)
    oscuro = sum(col[:3]) < 400                                   # luminancia aproximada baja -> fondo oscuro
    return col, oscuro


def instalar_blender(destino="blender_portable"):
    """Descarga Blender 4.2 LTS portable (Linux) y devuelve la ruta al ejecutable. Útil en Google Colab."""
    exe = os.path.join(destino, "blender-4.2.3-linux-x64", "blender")
    if os.path.exists(exe): return exe
    os.makedirs(destino, exist_ok=True); tar = os.path.join(destino, "b.tar.xz")
    subprocess.run(["curl", "-sL", "-o", tar, BLENDER_URL], check=True)
    with tarfile.open(tar) as t: t.extractall(destino)
    os.remove(tar); return exe


def _correr_con_progreso(cmd, P):
    """Ejecuta Blender leyendo su salida en vivo; convierte 'Sample 12/24' en fracción 0.15–0.90 y llama P(fraccion, texto)."""
    import re, time
    pr = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    rx_s = re.compile(r"Sample (\d+)/(\d+)"); rx_t = re.compile(r"Remaining:(?:(\d+):)?(\d+):(\d+)"); rx_d = re.compile(r"Denois", re.I)
    buf = b""; cola = ""; ultimo = 0.0; fin = False
    while True:
        trozo = pr.stdout.read1(4096) if hasattr(pr.stdout, "read1") else pr.stdout.read(4096)
        if not trozo: break
        buf += trozo; partes = re.split(rb"[\r\n]", buf); buf = partes.pop()
        for ln in partes:
            t = ln.decode("utf-8", "replace"); cola = (cola + t + "\n")[-3000:]
            m = rx_s.search(t)
            if m and (time.time() - ultimo > 0.4 or int(m.group(1)) >= int(m.group(2))):
                a, b = int(m.group(1)), max(int(m.group(2)), 1); fin = fin or a >= b; ultimo = time.time(); eta = ""
                mt = rx_t.search(t)
                if mt: seg = int(mt.group(1) or 0) * 3600 + int(mt.group(2)) * 60 + int(mt.group(3)); eta = f" · faltan ≈{seg // 60}:{seg % 60:02d} min"
                P(0.15 + 0.75 * a / b, f"Render Cycles: muestra {a}/{b}{eta}")
            elif fin and rx_d.search(t): P(0.90, "Reduciendo ruido (denoise)…")
    pr.wait()
    return subprocess.CompletedProcess(cmd, pr.returncode, cola, "")


def _comando_blender(params, blender):
    script = os.path.join(AQUI, "render_bl.py")
    blender = blender or os.environ.get("BLENDER") or shutil.which("blender")
    if blender:
        return [blender, "-b", "--python", script, "--", params]
    try:
        import bpy  # noqa: F401
        return [sys.executable, script, params]
    except ImportError:
        raise SystemExit("No encuentro Blender. En Colab:  blender = instalar_blender()  y  generar_blender(..., blender=blender).\n"
                         "En tu PC:  pip install bpy   (Python 3.11/3.13)  o instala Blender y pasa blender=r'C:\\...\\blender.exe'.")


def generar_blender(provincia, salida=None, trabajo="trabajo_blender", anio=2024, dem=None, autor="@elisaurysuárez",
                    quitar_clases=(), ocultar_vacias=True, ancho=3600, muestras=40, azimut=60, elevacion=34, exageracion=None,
                    sol=2.0, ambiente=0.5, gpu=False, blender=None, mostrar=True, pastel=True, render_existente=None, capa=None, limites=None, bandera=True, titulo=None, progreso=None, fondo="blanco", capas=None, encuadre="ajustado"):
    """encuadre: "ajustado" (por defecto) = la cámara encuadra la provincia con poco margen, para que se vea lo más grande posible; "amplio" = el marco fijo de antes.
    capas: None o dict(pueblos=n, picos=n, montanas=n, rios=bool, carpeta_datos="datos_sgn") = rótulos y ríos sobre el mapa (GeoNames / OpenStreetMap).
    ancho: px del render (3600 = alta calidad; 1800 = borrador rápido). azimut: de dónde viene el sol (60 = ENE, sombra a la izquierda;
    315 = NO, sombra a la derecha-abajo). exageracion: None = automática según el relieve. gpu=True usa OptiX/CUDA si hay GPU."""
    P = progreso or (lambda f, t="": None); P(0.02, "Preparando relieve y colores…")
    mc.FUENTE_LIMITES = limites        # p. ej. dict(archivo="provincias.gpkg", campo="TOPONIMIA") para usar el IGN
    D = mc.cargar_datos(provincia, trabajo, anio, dem, quitar_clases, sin_lc=bool(capa))
    slug, lc, z, K, pal = D["slug"], D["lc"], D["z"], D["K"], D["pal"]
    nombres, pesos, T = mc.NOMBRES, mc.PESOS, {}
    if capa: lc, pal, nombres, pesos, T = _rasterizar_capa(capa, D); pal = dict(pal)
    H, W = lc.shape; h2, w2 = H // K, W // K; cs = float(D["RES"] * K)
    salida = salida or f"mapa_{slug}_blender.jpg"
    carp = os.path.abspath(f"{trabajo}/{slug}_bl"); os.makedirs(carp, exist_ok=True)
    # ---- mapa de color (clases con prioridad a lo pequeño) + alfa de la provincia ----
    best = np.zeros((h2, w2), np.float32); cls = np.full((h2, w2), next(iter(pal)), np.uint8)
    for c, wt in pesos.items():
        if c not in pal: continue
        cnt = (lc == c).reshape(h2, K, w2, K).sum((1, 3)).astype(np.float32) * wt
        m = cnt > best; best[m] = cnt[m]; cls[m] = c
    SS = 2; mk = Image.new("L", (w2 * SS, h2 * SS), 0); d = ImageDraw.Draw(mk)
    px = lambda ring: [((x - D["X0"]) / cs * SS, (D["Y1"] - y) / cs * SS) for x, y in (D["tr"].transform(p[0], p[1]) for p in ring)]
    for pl in D["polys"]:
        d.polygon(px(pl[0]), fill=255)
        for hole in pl[1:]: d.polygon(px(hole), fill=0)
    alfa = np.asarray(mk.resize((w2, h2), Image.LANCZOS))
    if ocultar_vacias:                                         # sin clases que no aparecen dentro de la provincia (se quitan de la leyenda)
        pres = set(np.unique(cls[alfa > 127]).tolist()); pal = {c: v for c, v in pal.items() if c in pres}
    dentro_m = alfa > 127; tot_ = max(1, int(dentro_m.sum()))
    pct = sorted([(c, 100.0 * float(((cls == c) & dentro_m).sum()) / tot_) for c in pal if ((cls == c) & dentro_m).any()], key=lambda q: -q[1])
    rgb = np.zeros((h2, w2, 3), np.uint8)
    for c, col in pal.items(): rgb[cls == c] = col
    Image.fromarray(np.dstack([rgb, alfa]), "RGBA").save(f"{carp}/color.png")
    # ---- mapa de relieve (a la misma rejilla) ----
    zz = ndi.gaussian_filter(z[:h2 * K, :w2 * K].reshape(h2, K, w2, K).mean((1, 3)), 1.0).astype(np.float32)
    dentro = zz[alfa > 127]
    p99 = float(np.percentile(dentro, 99) - np.percentile(dentro, 1)) if dentro.size else 300.0
    zmin = float(np.percentile(dentro, 0.5)) if dentro.size else 0.0
    np.save(f"{carp}/height.npy", zz); json.dump({"w": w2, "h": h2, "cs": cs}, open(f"{carp}/meta.json", "w"))
    ex = exageracion if exageracion else float(np.clip(2.0 * (1500 / max(p99, 100)) ** 0.6, 2.0, 8.0))
    paso = max(1, math.ceil(math.sqrt(w2 * h2 / 3.5e6)))                # malla <= ~3,5 M de vértices
    print(f"relieve útil {p99:.0f} m -> exageración ×{ex:.1f}; malla cada {cs*paso:.0f} m; render {ancho} px, {muestras} muestras")
    marco = _encuadre(alfa, w2, h2, (-(-w2 // paso) - 1) * cs * paso, (-(-h2 // paso) - 1) * cs * paso, azimut, elevacion, ex, p99, encuadre)
    # ---- Blender ----
    out_png = f"{carp}/render.png"
    par = dict(carpeta=carp, salida=out_png, ancho=ancho, muestras=muestras, paso=paso, azimut=azimut, elevacion=elevacion,
               exageracion=ex, sol=sol, ambiente=ambiente, gpu=gpu, zmin=zmin, marco=marco)
    json.dump(par, open(f"{carp}/params.json", "w"))
    rotulos = []
    if capas and (capas.get("pueblos") or capas.get("picos") or capas.get("montanas") or capas.get("rios") or capas.get("municipios")):
        try: rotulos = _rotulos_3d(capas, D, slug, w2, h2, cs, paso, marco)
        except Exception as ex: print("  (pueblos/picos/montañas/ríos: no se pudieron colocar:", repr(ex)[:120], ")")
    if render_existente: out_png = render_existente
    else:
        cmd = _comando_blender(f"{carp}/params.json", blender)
        P(0.12, "Blender: construyendo la malla…")
        r = _correr_con_progreso(cmd, P)
    if not render_existente and (r.returncode or not os.path.exists(out_png)):
        print(r.stdout[-1500:], r.stderr[-2500:]); raise SystemExit("falló el render de Blender")
    P(0.92, "Componiendo mapa final (leyenda, título, créditos)…")
    print("render listo")
    # ---- composición final ----
    img = _componer(out_png, titulo or provincia, anio, autor, pal, pct if pastel else None, nombres, T, bandera, fondo, rotulos, (capas or {}).get("tam_rotulos"))
    img.save(salida, quality=93); print("listo:", salida, img.size); P(1.0, "Listo")
    if mostrar:
        try:
            from IPython.display import display; display(img.resize((img.width // 5, img.height // 5), Image.LANCZOS))
        except Exception: pass
    return salida


def _encuadre(alfa, w2, h2, Wm, Hm, azimut, elevacion, ex, relieve, modo="ajustado"):
    """Marco de la cámara [centro x, centro y, ancho, alto] en metros de la malla. "ajustado": la provincia + un margen pequeño + el espacio por donde cae la sombra
    (según el sol y el relieve); "amplio": el marco fijo de antes (1,35 × 1,12 de la malla, con sitio de sobra a la izquierda)."""
    amplio = [Wm / 2 - 0.10 * Wm, Hm / 2, 1.35 * Wm, 1.12 * Hm]
    cols = np.flatnonzero((alfa > 127).any(0)); filas = np.flatnonzero((alfa > 127).any(1))
    if modo == "amplio" or not len(cols): return amplio
    x0, x1 = cols[0] / w2 * Wm, (cols[-1] + 1) / w2 * Wm; y1, y0 = Hm - filas[0] / h2 * Hm, Hm - (filas[-1] + 1) / h2 * Hm       # y hacia el norte
    an, al = x1 - x0, y1 - y0
    L = 1.3 * relieve * ex / math.tan(math.radians(max(elevacion, 10)))                       # largo de la sombra más larga (m)
    a = math.radians(azimut); sx, sy = -L * math.sin(a), -L * math.cos(a)                     # hacia dónde cae (+x este, +y norte)
    base, tope = 0.04, 0.09 * an                                                              # margen fijo; la sombra se limita a un 9 % del ancho (en la costa es mucho más corta que la de las cumbres)
    ml, mr = base * an + min(max(0, -sx), tope), base * an + min(max(0, sx), tope)
    mb, mt = base * al + min(max(0, -sy), tope), base * al + min(max(0, sy), tope)
    return [(x0 - ml + x1 + mr) / 2, (y0 - mb + y1 + mt) / 2, an + ml + mr, al + mb + mt]


def _rasterizar_capa(capa, D):
    """capa = dict(archivo, campo, orden=[claves], paleta=[(r,g,b)], nombres=[etiquetas], textos={sub1, sub2, pastel, clases, pie}).
    Rasteriza una capa vectorial de clases a la rejilla de 10 m; los huecos dentro de la provincia toman la clase más cercana."""
    import shapely
    from pyogrio import raw
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    if "formas" in capa:                                       # formas ya en EPSG:32619: [(geometría, clave), ...] (p. ej. de un plano PDF, ver geologia_pdf.py)
        g = np.array([f[0] for f in capa["formas"]], dtype=object); claves = [str(f[1]).strip().upper() for f in capa["formas"]]
    else:
        meta, _, geom, campos = raw.read(capa["archivo"], force_2d=True)
        claves = [str(v).strip().upper() for v in campos[list(meta["fields"]).index(capa["campo"])]]
        g = shapely.from_wkb(geom); crs = str(meta.get("crs") or "")
        if crs and not crs.upper().endswith(str(mc.EPSG)):
            from pyproj import Transformer
            t = Transformer.from_crs(crs, mc.EPSG, always_xy=True)
            g = shapely.transform(g, lambda c: np.column_stack(t.transform(c[:, 0], c[:, 1])))
    g = shapely.make_valid(g)
    orden = [str(o).strip().upper() for o in capa["orden"]]; cod = {o: i + 1 for i, o in enumerate(orden)}
    H, W = D["lc"].shape
    formas = [(geo, cod[k]) for geo, k in zip(g, claves) if geo is not None and not geo.is_empty and k in cod]
    lc = rasterize(formas, out_shape=(H, W), transform=from_origin(D["X0"], D["Y1"], D["RES"], D["RES"]), fill=0, dtype="uint8")
    vacio = lc == 0
    if vacio.any() and not vacio.all(): lc = lc[tuple(ndi.distance_transform_edt(vacio, return_distances=False, return_indices=True))]
    pal = {i + 1: tuple(c) for i, c in enumerate(capa["paleta"])}; nombres = {i + 1: n for i, n in enumerate(capa["nombres"])}
    return lc, pal, nombres, {c: 1.0 for c in pal}, capa.get("textos", {})



def _rotulos_3d(capas, D, slug, w2, h2, cs, paso, marco):
    """Pueblos, picos, montañas y ríos como lista de dicts con posición FRACCIONAL en la imagen del render (0-1, y hacia abajo).
    La cámara es ortográfica cenital, así que el relieve no desplaza nada: solo hay que convertir UTM -> malla -> encuadre (igual que render_bl.py)."""
    import capas_geo as cg
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    carp = capas.get("carpeta_datos", "datos_sgn"); tr = D["tr"]
    geom = unary_union([Polygon([tr.transform(p[0], p[1]) for p in pl[0]], [[tr.transform(p[0], p[1]) for p in hole] for hole in pl[1:]]).buffer(0) for pl in D["polys"]])
    w, h = -(-w2 // paso), -(-h2 // paso)                                   # filas/columnas de la malla (se toma 1 de cada `paso`)
    Wm, Hm = (w - 1) * cs * paso, (h - 1) * cs * paso
    cxm, cym, FW, FH = marco                                                # el mismo marco que se le pasa a render_bl.py
    def frac(x, y):
        xm = (x - D["X0"]) / cs / w2 * Wm; ym = Hm - (D["Y1"] - y) / cs / h2 * Hm     # la textura de color se estira sobre toda la malla
        return 0.5 + (xm - cxm) / FW, 0.5 - (ym - cym) / FH
    sal = []
    if capas.get("rios"):
        for ln in cg.rios(geom, carp, slug):
            sal.append(dict(tipo="rio", pts=[frac(x, y) for x, y in ln[::max(1, len(ln) // 400)]]))
    if capas.get("municipios"):                                             # límites (línea) y nombre de cada municipio del IGN
        munis = cg.municipios(geom)
        for ln in cg.lineas_municipios(geom, munis): sal.append(dict(tipo="municipio_lim", pts=[frac(x, y) for x, y in ln[::max(1, len(ln) // 400)]]))
        for nom, g in munis: p = cg._punto_rotulo(g); sal.append(dict(tipo="municipio", texto=nom.upper(), xy=frac(p.x, p.y)))
    if capas.get("montanas"):
        for nom, x, y in cg.montanas(geom, carp, int(capas["montanas"])): sal.append(dict(tipo="montana", texto=nom, xy=frac(x, y)))
    if capas.get("pueblos"):
        for nom, pob, x, y in cg.pueblos(geom, carp, int(capas["pueblos"])): sal.append(dict(tipo="pueblo", texto=nom.upper(), xy=frac(x, y)))
    if capas.get("picos"):
        for nom, alt, x, y in cg.cimas(geom, carp, int(capas["picos"])): sal.append(dict(tipo="pico", texto=(f"{nom}\n{alt} m" if alt else nom), xy=frac(x, y)))
    print("  capas en el 3D:", {k: sum(1 for r in sal if r["tipo"] == k) for k in ("pueblo", "pico", "montana", "rio", "municipio")})
    return sal


def _dibujar_rotulos(img, rotulos, RW, RH, sup, S, F, tam=None):
    """Dibuja ríos (líneas suavizadas), montañas, pueblos y picos sobre el mapa 3D ya compuesto. Los rótulos llevan halo blanco y se colocan
    (derecha, izquierda, arriba o abajo del punto) donde no pisen a otro; el render va desde la fila `sup` y mide RW×RH."""
    import capas_geo as cg
    fz = lambda k: cg.factor_tam(tam, k)                                    # escala por tipo (1,0 = estándar): se elige en el panel
    dr = ImageDraw.Draw(img)
    rios = [r for r in rotulos if r["tipo"] == "rio"]
    if rios:                                                                # ríos a doble resolución en una máscara y luego se reducen (bordes lisos)
        SS = 2; m = Image.new("L", (RW * SS, RH * SS), 0); dm = ImageDraw.Draw(m)
        for r in rios:
            pts = [(fx * RW * SS, fy * RH * SS) for fx, fy in r["pts"]]
            if len(pts) >= 2: dm.line(pts, fill=255, width=max(2, int(11 * S * SS / 2)), joint="curve")
        m = m.resize((RW, RH), Image.LANCZOS)
        img.paste(Image.new("RGB", (RW, RH), (28, 90, 140)), (0, sup), m); dr = ImageDraw.Draw(img)
    munl = [r for r in rotulos if r["tipo"] == "municipio_lim"]
    if munl:                                                                # límites municipales: línea gris oscura con borde blanco, a doble resolución
        SS = 2; mb_ = Image.new("L", (RW * SS, RH * SS), 0); mn_ = Image.new("L", (RW * SS, RH * SS), 0)
        db_, dn_ = ImageDraw.Draw(mb_), ImageDraw.Draw(mn_)
        for r in munl:
            pts = [(fx * RW * SS, fy * RH * SS) for fx, fy in r["pts"]]
            if len(pts) >= 2:
                db_.line(pts, fill=255, width=max(3, int(15 * S * SS / 2)), joint="curve"); dn_.line(pts, fill=255, width=max(2, int(7 * S * SS / 2)), joint="curve")
        mb_, mn_ = mb_.resize((RW, RH), Image.LANCZOS), mn_.resize((RW, RH), Image.LANCZOS)
        img.paste(Image.new("RGB", (RW, RH), (255, 255, 255)), (0, sup), mb_.point(lambda v: int(v * 0.7)))
        img.paste(Image.new("RGB", (RW, RH), (45, 45, 45)), (0, sup), mn_); dr = ImageDraw.Draw(img)
    ocupado = []
    def solape(a, b): return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    def colocar(x, y, texto, fo, r_marca, relleno, f=1.0, centrado=False):
        halo = max(2, int(6 * S * max(f, 0.6))); esp = int(6 * S * f)
        bb = dr.multiline_textbbox((0, 0), texto, font=fo, spacing=esp, stroke_width=halo); tw, th = bb[2] - bb[0], bb[3] - bb[1]; g = r_marca + 10 * S * f
        if centrado: cand = [(x - tw / 2, y - th / 2)]
        else:                                                              # 8 posiciones alrededor del punto; se elige la que menos pise (el orden es la preferencia)
            cand = [(x + g, y - th / 2), (x - g - tw, y - th / 2), (x - tw / 2, y - g - th), (x - tw / 2, y + g),
                    (x + g, y - g - th), (x - g - tw, y - g - th), (x + g, y + g), (x - g - tw, y + g),
                    (x + g, y - th / 2 - 1.2 * th), (x + g, y - th / 2 + 1.2 * th)]
        mejor = None
        for cx, cy in cand:
            caja = (cx, cy, cx + tw, cy + th)
            fuera = max(0, -caja[0]) + max(0, caja[2] - RW) + max(0, sup - caja[1]) + max(0, caja[3] - (sup + RH))
            pena = sum(solape(caja, o) for o in ocupado) + 1e6 * fuera
            if mejor is None or pena < mejor[0] - 1e-9: mejor = (pena, cx, cy, caja)
            if pena == 0: break
        _, cx, cy, caja = mejor; ocupado.append(caja)
        dr.multiline_text((cx - bb[0], cy - bb[1]), texto, font=fo, fill=relleno, spacing=esp, stroke_width=halo, stroke_fill=(255, 255, 255))
    pos = lambda r: (r["xy"][0] * RW, sup + r["xy"][1] * RH)
    for r in rotulos:                                                       # primero los marcadores, para que ningún rótulo caiga encima de un punto
        if r["tipo"] == "pueblo":
            x, y = pos(r); k = 15 * S * fz("pueblos"); dr.ellipse([x - k, y - k, x + k, y + k], fill=(25, 25, 25), outline=(255, 255, 255), width=max(2, int(4 * S * max(fz("pueblos"), 0.7)))); ocupado.append((x - k, y - k, x + k, y + k))
        elif r["tipo"] == "pico":
            x, y = pos(r); k = 21 * S * fz("picos"); dr.polygon([(x, y - k), (x + k, y + 0.8 * k), (x - k, y + 0.8 * k)], fill=(25, 25, 25), outline=(255, 255, 255), width=max(2, int(4 * S * max(fz("picos"), 0.7)))); ocupado.append((x - k, y - k, x + k, y + k))
    for r in rotulos:
        if r["tipo"] == "pico": f = fz("picos"); colocar(*pos(r), r["texto"], F("Regular", 46 * f), 21 * S * f, (17, 17, 17), f)
    for r in rotulos:
        if r["tipo"] == "pueblo": f = fz("pueblos"); colocar(*pos(r), r["texto"], F("Bold", 52 * f), 15 * S * f, (17, 17, 17), f)
    for r in rotulos:
        if r["tipo"] == "municipio": f = fz("municipios"); colocar(*pos(r), r["texto"], F("Bold", 44 * f), 0, (45, 45, 45), f, centrado=True)
    for r in rotulos:
        if r["tipo"] == "montana": f = fz("montanas"); colocar(*pos(r), r["texto"], F("Regular", 48 * f), 0, (55, 55, 55), f, centrado=True)


def _ajustar(dr, texto, F, tam, ancho_max, tam_min=0.8):
    """Devuelve (texto, fuente) que cabe en `ancho_max` px: primero reduce el cuerpo hasta `tam_min`×, y si aún no cabe recorta con «…»."""
    for k in (1.0, 0.94, 0.88, 0.84, tam_min):
        f = F("Regular", tam * k)
        if dr.textlength(texto, font=f) <= ancho_max: return texto, f
    t = texto
    while len(t) > 4 and dr.textlength(t.rstrip(" ,;:.") + "…", font=f) > ancho_max: t = t[:-1]
    return (t.rstrip(" ,;:.") + "…") if t != texto else texto, f


def _envolver(dr, texto, fo, ancho, max_lin):
    """Parte `texto` en líneas (por palabras) que caben en `ancho` px. Devuelve (líneas, cabe)."""
    lin, act = [], ""
    for w in texto.split():
        t = (act + " " + w).strip()
        if act and dr.textlength(t, font=fo) > ancho: lin.append(act); act = w
        else: act = t
    lin.append(act)
    return lin, (len(lin) <= max_lin and all(dr.textlength(l, font=fo) <= ancho for l in lin))


def _lineas_leyenda(dr, textos, F, tam, ancho, max_lin=3, tam_min=72):
    """Un único tamaño para toda la leyenda: el mayor (hasta `tam`) con el que todos los nombres caben en `max_lin` líneas; si ni al mínimo, recorta con «…».
    Devuelve (lista de líneas por nombre, fuente, tamaño)."""
    tam_ = tam
    while True:
        fo = F("Regular", tam_); res = [_envolver(dr, t, fo, ancho, max_lin) for t in textos]
        if all(ok for _, ok in res): return [l for l, _ in res], fo, tam_
        if tam_ <= tam_min: break
        tam_ = max(tam_min, tam_ - 4)
    salida = []
    for (l, ok), t in zip(res, textos):
        if not ok:
            l = l[:max_lin - 1] + [" ".join(l[max_lin - 1:])]
            while len(l[-1]) > 4 and dr.textlength(l[-1].rstrip(" ,;:.") + "…", font=fo) > ancho: l[-1] = l[-1][:-1]
            l[-1] = l[-1].rstrip(" ,;:.") + "…"
        salida.append(l)
    return salida, fo, tam_


def _componer(src, provincia, anio, autor, pal, pct=None, nombres=None, T=None, bandera=True, fondo="blanco", rotulos=None, tam_rotulos=None):
    nombres = nombres or mc.NOMBRES; T = T or {}
    col_fondo, oscuro = _color_fondo(fondo)
    texto = (232, 232, 232) if oscuro else (20, 20, 20); texto_tenue = (205, 205, 205) if oscuro else (30, 30, 30)
    r = Image.open(src).convert("RGBA")
    a_ = np.asarray(r).copy(); al = a_[..., 3].astype(np.float32) / 255
    hh, ww = al.shape; m = int(0.03 * max(hh, ww))
    ramp = lambda n: np.clip(np.minimum(np.arange(n), np.arange(n)[::-1]) / m, 0, 1) ** 2
    al = np.where(al > 0.95, al, np.clip((al - 0.012) / 0.988, 0, 1) * ramp(hh)[:, None] * ramp(ww)[None, :])   # sombra sin borde de cuadro
    a_[..., 3] = (al * 255).astype(np.uint8); r = Image.fromarray(a_, "RGBA")
    RW, RH = r.size; S = RW / 3600.0
    n = len(pal); CW = RW; F = lambda n, s: mc._fuente(n, int(s * S))
    dr = ImageDraw.Draw(Image.new("RGB", (8, 8)))                                              # solo para medir texto
    lx = int(300 * S); max_x = (mc._pastel_x_min(CW - 900 * S, 380 * S, S, F, pct) - 70 * S) if pct else (CW - 300 * S)    # la leyenda no entra en la zona del pastel ni de sus etiquetas
    lin_l, f_l, tam_l = _lineas_leyenda(dr, [nombres[c] for c in pal], F, 92, max_x - (lx + 235 * S))
    alto_f = [max(112.0, len(l) * tam_l * 1.12 + 26) for l in lin_l]                           # alto de cada fila (px a escala 3600), con 1 a 3 líneas
    leg_h = 365 + sum(alto_f)
    sup, inf = int((1150 if (pct and bandera) else 900) * S), int((570 + leg_h + (150 if pct else 0)) * S); CW, CH = RW, RH + sup + inf
    img = Image.new("RGBA", (CW, CH), (*col_fondo, 255)); img.alpha_composite(r, (0, sup)); img = img.convert("RGB")
    if rotulos: _dibujar_rotulos(img, rotulos, RW, RH, sup, S, F, tam_rotulos)
    dr = ImageDraw.Draw(img)
    centro = lambda t, y, fo, fill=texto: dr.text(((CW - dr.textlength(t, font=fo)) / 2, y * S), t, font=fo, fill=fill)
    tam_t = 300                                                                              # el título se achica hasta caber en el ancho (nombres largos: «María Trinidad Sánchez»)
    while tam_t > 110 and dr.textlength(provincia, font=F("Bold", tam_t)) > CW * 0.92: tam_t -= 5
    centro(provincia, 140 + (300 - tam_t) * 0.35, F("Bold", tam_t)); centro(T.get("sub1", "Mapa de cobertura del suelo"), 500, F("Regular", 95)); (centro(T.get("sub2", str(anio)), 625, F("Regular", 95)) if T.get("sub2", str(anio)) else None)
    if pct:
        if bandera: mc._bandera_rd(dr, int(CW / 2 - 120 * S), int(790 * S), int(240 * S), int(160 * S))
        mc._pastel(img, int(CW - 900 * S), int(CH - 770 * S), int(380 * S), pct, pal, S, F, titulo=T.get("pastel", "% de cobertura"), oscuro=oscuro); dr = ImageDraw.Draw(img)
    ly = int(CH - (leg_h + 310) * S)
    dr.text((lx, ly), "Leyenda", font=F("Bold", 147), fill=texto); dr.text((lx, ly + 224 * S), T.get("clases", "Clases"), font=F("Regular", 95), fill=texto)
    acum = 0.0
    for k, c in enumerate(pal):
        y = ly + (365 + acum) * S; acum += alto_f[k]
        bajo_contraste = sum(abs(a - b) for a, b in zip(pal[c], col_fondo)) < 90             # la unidad se confunde con el fondo
        borde = ((60, 60, 60) if oscuro else (225, 225, 225)) if bajo_contraste else None
        dr.rectangle([lx, y, lx + 173 * S, y + 82 * S], fill=pal[c], outline=borde)
        for j, t_ in enumerate(lin_l[k]): dr.text((lx + 235 * S, y - 8 * S + j * tam_l * 1.12 * S), t_, font=f_l, fill=texto)
    pie_base = T.get("pie") or f"{autor} | Datos: Esri Land Cover {anio} (Sentinel-2, 10 m) y SRTM / Terrarium | Render: Blender (Cycles)"
    extra = [t for cond, t in ((any(r["tipo"] in ("pueblo", "pico", "montana") for r in (rotulos or [])), "poblados/cimas: GeoNames"), (any(r["tipo"] == "rio" for r in (rotulos or [])), "ríos: OpenStreetMap"), (any(r["tipo"] == "municipio" for r in (rotulos or [])), "municipios: IGN")) if cond]
    if extra: pie_base = pie_base.rstrip(" .") + ". Además: " + ", ".join(extra) + "."
    pie_t, pie_f = _ajustar(dr, pie_base, F, 68, CW - 160 * S, tam_min=0.84)   # un pie largo se encoge un poco para caber…
    if pie_t != pie_base:                                                       # …y si aun así no cabe, pasa a dos líneas (sin recortar nada)
        fo2 = F("Regular", 60); l2, ok2 = _envolver(dr, pie_base, fo2, CW - 160 * S, 2)
        if ok2:
            for j, t2 in enumerate(l2): centro(t2, (CH / S) - 150 - 38 * (len(l2) - 1) + 76 * j, fo2, fill=texto_tenue)
        else: pie_t, pie_f = _ajustar(dr, pie_base, F, 68, CW - 160 * S, tam_min=0.6); centro(pie_t, (CH / S) - 150, pie_f, fill=texto_tenue)
    else: centro(pie_t, (CH / S) - 150, pie_f, fill=texto_tenue)
    return img


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("provincia"); ap.add_argument("-o", "--salida")
    ap.add_argument("--ancho", type=int, default=3600); ap.add_argument("--muestras", type=int, default=40)
    ap.add_argument("--quitar", type=int, nargs="*", default=[]); ap.add_argument("--gpu", action="store_true")
    ap.add_argument("--blender"); ap.add_argument("--autor", default="@elisaurysuárez"); ap.add_argument("--trabajo", default="trabajo_blender")
    ap.add_argument("--azimut", type=float, default=60); ap.add_argument("--fondo", default="blanco", help="nombre de FONDOS o 'r,g,b'")
    a = ap.parse_args()
    fondo = tuple(int(v) for v in a.fondo.split(",")) if "," in a.fondo else a.fondo
    generar_blender(a.provincia, a.salida, a.trabajo, autor=a.autor, quitar_clases=tuple(a.quitar), ancho=a.ancho, muestras=a.muestras,
                    gpu=a.gpu, blender=a.blender, azimut=a.azimut, mostrar=False, fondo=fondo)
