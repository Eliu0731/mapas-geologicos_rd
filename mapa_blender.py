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


def generar_blender(provincia, salida=None, trabajo="trabajo_blender", anio=2024, dem=None, autor="Elaborado por Claude",
                    quitar_clases=(), ocultar_vacias=True, ancho=3600, muestras=40, azimut=60, elevacion=34, exageracion=None,
                    sol=2.0, ambiente=0.5, gpu=False, blender=None, mostrar=True, pastel=True, render_existente=None, capa=None, limites=None, bandera=True, titulo=None, progreso=None, fondo="blanco"):
    """ancho: px del render (3600 = alta calidad; 1800 = borrador rápido). azimut: de dónde viene el sol (60 = ENE, sombra a la izquierda;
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
    # ---- Blender ----
    out_png = f"{carp}/render.png"
    par = dict(carpeta=carp, salida=out_png, ancho=ancho, muestras=muestras, paso=paso, azimut=azimut, elevacion=elevacion,
               exageracion=ex, sol=sol, ambiente=ambiente, gpu=gpu, zmin=zmin)
    json.dump(par, open(f"{carp}/params.json", "w"))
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
    img = _componer(out_png, titulo or provincia, anio, autor, pal, pct if pastel else None, nombres, T, bandera, fondo)
    img.save(salida, quality=93); print("listo:", salida, img.size); P(1.0, "Listo")
    if mostrar:
        try:
            from IPython.display import display; display(img.resize((img.width // 5, img.height // 5), Image.LANCZOS))
        except Exception: pass
    return salida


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


def _componer(src, provincia, anio, autor, pal, pct=None, nombres=None, T=None, bandera=True, fondo="blanco"):
    nombres = nombres or mc.NOMBRES; T = T or {}
    col_fondo, oscuro = _color_fondo(fondo)
    texto = (232, 232, 232) if oscuro else (20, 20, 20); texto_tenue = (205, 205, 205) if oscuro else (30, 30, 30)
    r = Image.open(src).convert("RGBA")
    a_ = np.asarray(r).copy(); al = a_[..., 3].astype(np.float32) / 255
    hh, ww = al.shape; m = int(0.05 * max(hh, ww))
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
    dr = ImageDraw.Draw(img)
    centro = lambda t, y, fo, fill=texto: dr.text(((CW - dr.textlength(t, font=fo)) / 2, y * S), t, font=fo, fill=fill)
    centro(provincia, 140, F("Bold", 300)); centro(T.get("sub1", "Mapa de cobertura del suelo"), 500, F("Regular", 95)); (centro(T.get("sub2", str(anio)), 625, F("Regular", 95)) if T.get("sub2", str(anio)) else None)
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
    pie_t, pie_f = _ajustar(dr, T.get("pie") or f"{autor} | Datos: Esri Land Cover {anio} (Sentinel-2, 10 m) y Copernicus GLO-30 | Render: Blender (Cycles)", F, 68, CW - 160 * S, tam_min=0.6)   # un pie largo se encoge para caber
    centro(pie_t, (CH / S) - 150, pie_f, fill=texto_tenue)
    return img


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("provincia"); ap.add_argument("-o", "--salida")
    ap.add_argument("--ancho", type=int, default=3600); ap.add_argument("--muestras", type=int, default=40)
    ap.add_argument("--quitar", type=int, nargs="*", default=[]); ap.add_argument("--gpu", action="store_true")
    ap.add_argument("--blender"); ap.add_argument("--autor", default="Elaborado por Claude"); ap.add_argument("--trabajo", default="trabajo_blender")
    ap.add_argument("--azimut", type=float, default=60); ap.add_argument("--fondo", default="blanco", help="nombre de FONDOS o 'r,g,b'")
    a = ap.parse_args()
    fondo = tuple(int(v) for v in a.fondo.split(",")) if "," in a.fondo else a.fondo
    generar_blender(a.provincia, a.salida, a.trabajo, autor=a.autor, quitar_clases=tuple(a.quitar), ancho=a.ancho, muestras=a.muestras,
                    gpu=a.gpu, blender=a.blender, azimut=a.azimut, mostrar=False, fondo=fondo)
