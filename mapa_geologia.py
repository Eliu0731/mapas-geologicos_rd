"""Mapas geológicos de las provincias de RD a partir de los planos geológicos del SGN (1:100 000, recortados del mapa 1:250 000).

Una provincia, en plano (rápido, solo CPU):   python mapa_geologia.py "La Vega"
Una provincia, en 3D con Blender:             python mapa_geologia.py "La Vega" --3d
Todas:                                        python mapa_geologia.py --todas        (añade --3d para el estilo Blender)
En Python:   from mapa_geologia import generar_plano, generar_geologia, generar_todas, provincias
Con tu propia capa geológica (en vez del plano del SGN):   generar_plano("La Vega", capa="/content/drive/MyDrive/geologia.gpkg")   ·   --capa ruta.gpkg

El plano PDF de cada provincia se descarga solo desde sgn.gob.do (queda en la carpeta `datos_sgn/`). Los límites provinciales son los del IGN.
"""
import argparse, os, sys, time, traceback, textwrap
AQUI = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, AQUI)
import numpy as np
import sgn_geologia as sg
import capas_geo as cg

ARCHIVO_LIMITES = os.path.join(AQUI, "provincias.gpkg")         # límites del IGN, campo TOPONIMIA
CORRECCIONES = {"SAN PEDRO DE MACORIS": "San Pedro de Macorís", "SANTIAGO RODRIGUEZ": "Santiago Rodríguez"}
MINUSCULAS = {"de", "del", "la", "las", "los", "el", "y"}
FUENTE = "Servicio Geológico Nacional (SGN), mapa geológico 1:250 000 en planos provinciales 1:100 000"


# ------------------------------------------------------------------ créditos editables
CREDITOS_BASE = dict(elaboracion="@elisaurysuárez", inspirado="", datos_plano=FUENTE,
                     datos_3d="SGN (mapa geológico 1:250 000) y SRTM / Terrarium", limites="IGN", render="Blender (Cycles)",
                     nota_plano="Los límites internos pueden ser aproximados (escala del mapa original).", nota_3d="", personalizado="")


def armar_creditos(tipo="plano", elaboracion=None, inspirado=None, datos=None, limites=None, render=None, nota=None, personalizado=None):
    """Texto del pie de página. tipo = "plano" o "3d". Los campos vacíos se omiten; `personalizado` (si no está vacío) reemplaza todo."""
    c = CREDITOS_BASE; g = lambda v, d: d if v is None else v
    if (g(personalizado, c["personalizado"]) or "").strip(): return personalizado.strip()
    el = g(elaboracion, c["elaboracion"]).strip(); ins = g(inspirado, c["inspirado"]).strip()
    d = g(datos, c["datos_plano" if tipo == "plano" else "datos_3d"]).strip(); li = g(limites, c["limites"]).strip()
    rd = g(render, c["render"]).strip() if tipo == "3d" else ""; no = g(nota, c["nota_plano" if tipo == "plano" else "nota_3d"]).strip()
    p1 = el + (f". Diseño inspirado en {ins}" if ins and not el.endswith(ins) else "")
    partes = [p for p in (p1, f"Datos: {d}" if d else "", f"Límites: {li}" if li else "", f"Render: {rd}" if rd else "") if p]
    txt = " | ".join(partes)
    return (txt + (". " + no if txt and no else no)).strip()


def _bonito(n):
    n = n.strip()
    if n.upper() in CORRECCIONES: return CORRECCIONES[n.upper()]
    return " ".join(w.lower() if (i and w.lower() in MINUSCULAS) else w.capitalize() for i, w in enumerate(n.split()))


def _slug(s):
    return sg.clave(s)


def _limites():
    import geopandas as gpd
    return gpd.read_file(ARCHIVO_LIMITES)


def provincias():
    """Nombres de las 32 unidades del límite IGN (como se escriben en el título del mapa)."""
    return sorted({_bonito(str(v)) for v in _limites().TOPONIMIA})


# Unidades que se dibujan juntas aunque se pida solo la primera: el Distrito Nacional queda dentro de Santo Domingo
# (si no, el mapa de Santo Domingo deja un hueco). El título y el nombre del archivo siguen siendo los de la provincia pedida.
UNIR_SIEMPRE = {"santodomingo": ["Santo Domingo", "Distrito Nacional"]}


def partes_de(provincia):
    """Unidades del IGN que forman el mapa de `provincia` (aplica UNIR_SIEMPRE)."""
    return UNIR_SIEMPRE.get(sg.clave(provincia), [provincia])


def _geom_provincia(provincia, unir=True):
    """Geometría (EPSG:32619) de la provincia; con unir=True, Santo Domingo incluye el Distrito Nacional."""
    claves = {sg.clave(n) for n in (partes_de(provincia) if unir else [provincia])}
    g = _limites(); g = g[g.TOPONIMIA.apply(sg.clave).isin(claves)]
    if g.empty: raise SystemExit(f"No encuentro «{provincia}». Nombres válidos: {', '.join(provincias())}")
    geo = g.geometry.union_all()
    return geo.buffer(1).buffer(-1) if len(claves) > 1 else geo          # cierra las rendijas entre límites vecinos


def _combinar(plano, extra, geom_extra, nombre_extra):
    """Pone las unidades de `extra` (p. ej. el plano del DN) dentro de `geom_extra` y las de `plano` fuera de ella.
    Las que comparten código se juntan en una sola unidad (color y leyenda del plano principal)."""
    unidades = []
    for u in plano["unidades"]:
        g = u["geom"].difference(geom_extra)
        if not g.is_empty: unidades.append(dict(u, geom=g))
    por_codigo = {u["codigo"]: u for u in unidades if u["codigo"]}
    for u in extra["unidades"]:
        g = u["geom"].intersection(geom_extra)
        if g.is_empty: continue
        if u["codigo"] and u["codigo"] in por_codigo:
            v = por_codigo[u["codigo"]]; v["geom"] = v["geom"].union(g); v["area"] = v.get("area", 0) + g.area
        else:
            n = dict(u, geom=g, area=g.area, y_ley=u.get("y_ley", 1e9) + 1e6)     # las unidades solo del DN, al final de la leyenda
            unidades.append(n)
            if n["codigo"]: por_codigo[n["codigo"]] = n
    unidades.sort(key=lambda u: (u.get("y_ley", 1e9), -u.get("area", 0)))
    return dict(plano, unidades=unidades, metodo=f"{plano.get('metodo', '')} + {nombre_extra}",
                sub2=f"escala de origen 1:250 000 · planos SGN de la provincia (1:100 000) y del {nombre_extra} (1:{extra.get('escala', 50000):,.0f})".replace(",", " "))


def leer_geologia(provincia, carpeta_datos="datos_sgn", verbose=True, capa=None):
    """Descarga el plano del SGN y devuelve (plano, geometría de la provincia en EPSG:32619).
    capa = ruta de una capa geológica propia (GeoPackage, Shapefile…): se usa en lugar del plano del SGN (ver capa_propia.py).
    Santo Domingo incluye el Distrito Nacional: con los planos del SGN se lee también el plano del DN y se pone en su sitio."""
    geom = _geom_provincia(provincia)
    if capa:
        import capa_propia
        if verbose: print(f"{provincia}:")
        return capa_propia.leer_capa(capa, geom, verbose=verbose), geom
    pdf = sg.descargar_plano(provincia, carpeta_datos)
    if verbose: print(f"{provincia}:")
    plano = sg.leer_plano(pdf, geom, verbose=verbose)
    for extra in partes_de(provincia)[1:]:
        try:
            g_extra = _geom_provincia(extra, unir=False)
            if verbose: print(f"  + {extra}:")
            p_extra = sg.leer_plano(sg.descargar_plano(extra, carpeta_datos, intentos=2), g_extra, verbose=verbose)
            plano = _combinar(plano, p_extra, g_extra, extra)
        except BaseException as e:
            if isinstance(e, KeyboardInterrupt): raise
            print(f"  AVISO: no pude leer el plano de {extra} ({repr(e)[:120]}); esa parte queda con lo que traiga el plano de {provincia}.")
    return plano, geom


def _pct(plano, geom):
    """% del área de la provincia que ocupa cada unidad (áreas vectoriales exactas, recortadas al límite del IGN)."""
    tot = sum(u["geom"].intersection(geom).area for u in plano["unidades"]) or 1.0
    return [100.0 * u["geom"].intersection(geom).area / tot for u in plano["unidades"]]


def exportar_gpkg(plano, geom, ruta):
    """Guarda las unidades como GeoPackage (EPSG:32619): codigo, descripcion, color, km2, pct."""
    import geopandas as gpd
    filas, pcts = [], _pct(plano, geom)
    for u, p in zip(plano["unidades"], pcts):
        g = u["geom"].intersection(geom)
        if g.is_empty: continue
        filas.append(dict(codigo=u["codigo"], descripcion=u["texto"], otros_codigos=", ".join(u["otros"]),
                          color="#%02x%02x%02x" % tuple(int(round(c * 255)) for c in u["color"]), km2=g.area / 1e6, pct=p, geometry=g))
    gpd.GeoDataFrame(filas, crs="EPSG:32619").to_file(ruta, driver="GPKG"); return ruta


# ------------------------------------------------------------------ mapa plano (matplotlib)
def _fuentes():
    from matplotlib import font_manager as fm
    for f in ("FiraSans-Regular.ttf", "FiraSans-Bold.ttf", "FiraSans-SemiBold.ttf", "FiraSans-Medium.ttf"):
        p = os.path.join(AQUI, "fuentes", f)
        if os.path.exists(p): fm.fontManager.addfont(p)
    return "Fira Sans" if any(x.name == "Fira Sans" for x in fm.fontManager.ttflist) else "DejaVu Sans"


def _nombre_largo(u, ancho=62):
    if u["codigo"]:
        t = f"{u['codigo']} · {u['texto']}".rstrip(" ,;:.")
        otros = [o for o in u["otros"] if o.lower() != "q"][:3]
        if otros: t += f"  (y afines: {', '.join(otros)})"
    else: t = "Unidad sin rótulo en el plano"
    return textwrap.fill(t, ancho)


def generar_plano(provincia, salida=None, carpeta_datos="datos_sgn", dpi=200, gpkg=True, autor="@elisaurysuárez", plano_geom=None, fondo="#ffffff", pie=None, titulo=None, subtitulo=None, subtitulo2=None,
                  pueblos=0, picos=0, montanas=0, rios=False, construida=False, tam_rotulos=None, capa=None, municipios=False):
    """Mapa geológico plano de la provincia (PNG), con leyenda del propio plano del SGN y % de área por unidad. Devuelve la ruta.
    Capas opcionales (apagadas por defecto, para no cambiar el aspecto de siempre): pueblos=n (poblados con más nombre, GeoNames),
    picos=n (cimas con su altitud si GeoNames la trae), montanas=n (cordilleras/sierras con nombre), rios=True (OpenStreetMap),
    construida=True (huella de edificios, Overture Maps o, si falla, OpenStreetMap). Cada una se descarga una vez y se cachea en
    `carpeta_datos`; si no hay red o no hay datos para la provincia, esa capa simplemente se omite."""
    import matplotlib; matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Polygon as MPoly, Rectangle, PathPatch
    from matplotlib.path import Path
    fam = _fuentes(); plt.rcParams["font.family"] = fam
    plano, geom = plano_geom or leer_geologia(provincia, carpeta_datos, capa=capa)
    nombre = _bonito(provincia); salida = salida or f"mapa_{_slug(provincia)}_geologia.png"
    uni = plano["unidades"]; pct = _pct(plano, geom)
    x0, y0, x1, y1 = geom.bounds; w, h0 = x1 - x0, y1 - y0; h = h0 * 1.10; y0 -= 0.10 * h0; asp = w / h   # 10 % extra abajo para la barra de escala
    # distribución: leyenda a la derecha si la provincia es alta, debajo si es ancha
    nleg = [len(_nombre_largo(u, 46).split("\n")) for u in uni]
    alto = [0.22 + 0.225 * n for n in nleg]; sep = 0.14
    if asp < 1.05:
        FW, mapw = 15.0, 8.4; maph = mapw / asp; FH = max(maph + 3.0, 2.9 + sum(alto) + sep * len(uni) + 1.0)
        ax = [0.5 / FW, 1.0 - (2.0 + maph) / FH, mapw / FW, maph / FH]; legx, legy0, legw = (mapw + 1.1) / FW, 1.0 - 2.4 / FH, (FW - mapw - 1.6) / FW
        leg_en_pie = False
    else:
        FW = 12.0; mapw = FW - 1.0; maph = mapw / asp; legh = 0.9 + (sum(alto) + sep * len(uni)) / 2 + 0.5
        FH = 2.2 + maph + legh + 0.9
        ax = [0.5 / FW, 1.0 - (2.0 + maph) / FH, mapw / FW, maph / FH]; legx, legy0, legw = 0.5 / FW, (legh + 0.5) / FH, (FW - 1.0) / FW
        leg_en_pie = True
    fig = plt.figure(figsize=(FW, FH), dpi=dpi, facecolor=fondo)
    a = fig.add_axes(ax); a.set_xlim(x0, x1); a.set_ylim(y0, y1); a.set_aspect("equal"); a.axis("off")
    def parches(g, **kw):
        for p in (g.geoms if hasattr(g, "geoms") else [g]):
            if p.geom_type != "Polygon" or p.is_empty: continue
            verts = list(p.exterior.coords); codes = [Path.MOVETO] + [Path.LINETO] * (len(verts) - 2) + [Path.CLOSEPOLY]
            for r in p.interiors:
                v = list(r.coords); verts += v; codes += [Path.MOVETO] + [Path.LINETO] * (len(v) - 2) + [Path.CLOSEPOLY]
            a.add_patch(PathPatch(Path(verts, codes), **kw))
    for u in uni:
        g = u["geom"].intersection(geom)
        if not g.is_empty: parches(g, facecolor=u["color"], edgecolor=(1, 1, 1, 0.55), lw=0.35, zorder=2)
    cg.dibujar_base(a, geom, carpeta_datos, _slug(provincia), construida_on=construida, rios_on=rios)   # huella construida y ríos, bajo el límite
    if municipios: cg.dibujar_municipios(a, geom, tam=tam_rotulos)                                       # límites y nombres de los municipios (IGN)
    parches(geom.buffer(0), facecolor="none", edgecolor="#222", lw=1.0, zorder=5)
    cg.dibujar_rotulos(a, geom, carpeta_datos, w, pueblos, picos, montanas, tam=tam_rotulos)                             # pueblos, montañas y picos, sobre el límite
    # barra de escala y norte
    for L in (5, 10, 20, 25, 50, 100):
        if L * 1000 >= w * 0.18: break
    bx, by = x0 + 0.02 * w, y0 + 0.035 * h
    a.plot([bx, bx + L * 1000], [by, by], color="#222", lw=2.2, solid_capstyle="butt", clip_on=False)
    for k in range(5): a.plot([bx + L * 1000 * k / 4] * 2, [by - 0.007 * h, by + 0.007 * h], color="#222", lw=1, clip_on=False)
    a.text(bx + L * 500, by - 0.014 * h, f"{L} km", ha="center", va="top", fontsize=10.5, color="#111", clip_on=False)
    a.annotate("", xy=(x1 - 0.03 * w, y1 + 0.005 * h0), xytext=(x1 - 0.03 * w, y1 - 0.07 * h0), arrowprops=dict(arrowstyle="-|>", color="#222", lw=1.6), annotation_clip=False)
    a.text(x1 - 0.03 * w, y1 + 0.012 * h0, "N", ha="center", va="bottom", fontsize=12, fontweight="bold", color="#222", clip_on=False)
    # título
    _t = fig.text(0.5, 1 - 0.55 / FH, titulo if titulo else nombre, ha="center", va="center", fontsize=34, fontweight="bold", color="#111")
    _r = fig.canvas.get_renderer()
    while _t.get_fontsize() > 14 and _t.get_window_extent(_r).width > 0.92 * fig.bbox.width: _t.set_fontsize(_t.get_fontsize() - 1)   # título que cabe en el ancho
    fig.text(0.5, 1 - 1.15 / FH, (subtitulo if subtitulo is not None else "Mapa geológico"), ha="center", va="center", fontsize=15, color="#222")
    fig.text(0.5, 1 - 1.55 / FH, (subtitulo2 if subtitulo2 is not None else (plano["sub2"] if "sub2" in plano else f"escala de origen 1:250 000 · plano provincial SGN 1:100 000" + (" (DN: 1:50 000)" if plano["escala"] < 60000 else ""))), ha="center", va="center", fontsize=11.5, color="#333")
    # leyenda
    L_ax = fig.add_axes([legx, 0.0, legw, 1.0], facecolor="none"); L_ax.axis("off"); L_ax.set_xlim(0, legw * FW); L_ax.set_ylim(0, FH)
    y = legy0 * FH if not leg_en_pie else (legy0 * FH)
    ncol = 2 if leg_en_pie else 1; colw = legw * FW / ncol
    L_ax.text(0, y + 0.35, plano.get("titulo_leyenda", "Leyenda (unidades del plano del SGN)"), fontsize=14, fontweight="bold", color="#111", va="bottom")
    L_ax.text(legw * FW, y + 0.35, "% del área", fontsize=10.5, color="#333", va="bottom", ha="right") if not leg_en_pie else None
    if leg_en_pie:                                    # dos columnas, mismo reparto de alturas
        mitad = sum(alto) / 2; acum, corte = 0, len(uni)
        for i, hh in enumerate(alto):
            acum += hh
            if acum >= mitad: corte = i + 1; break
        cols = [list(range(0, corte)), list(range(corte, len(uni)))]
    else: cols = [list(range(len(uni)))]
    for ci, idx in enumerate(cols):
        yy = y
        for i in idx:
            u = uni[i]; xo = ci * colw
            L_ax.add_patch(Rectangle((xo, yy - 0.38), 0.46, 0.30, facecolor=u["color"], edgecolor="#666", lw=0.6))
            L_ax.text(xo + 0.62, yy - 0.06, _nombre_largo(u, 46), fontsize=10.2, va="top", color="#111", linespacing=1.18)
            L_ax.text(xo + colw - 0.15, yy - 0.06, f"{pct[i]:.1f} %".replace(".", ","), fontsize=10.2, fontweight="bold", va="top", ha="right", color="#222")
            yy -= alto[i] + sep
    pie_txt = pie if pie is not None else f"{autor} | Datos: {plano.get('fuente', FUENTE)}; límites provinciales del IGN. Los límites internos pueden ser aproximados (escala del mapa original)."
    extra_f = [s for cond, s in ((pueblos or picos or montanas, "poblados/cimas: GeoNames"), (rios, "ríos: OpenStreetMap"), (construida, "edificios: Overture Maps/OSM"), (municipios, "municipios: IGN")) if cond]
    if extra_f: pie_txt += " Además: " + ", ".join(extra_f) + "."
    pie_lin = textwrap.wrap(pie_txt, 140) or [""]                                    # varias líneas si es largo
    for k_, l_ in enumerate(pie_lin[:3]):
        fig.text(0.5, (0.35 + 0.22 * (len(pie_lin[:3]) - 1) / 2 - 0.22 * k_) / FH, l_, ha="center", va="center", fontsize=8.8, color="#222")
    fig.savefig(salida, dpi=dpi, facecolor=fondo); plt.close(fig)
    if gpkg: exportar_gpkg(plano, geom, os.path.splitext(salida)[0] + ".gpkg")
    print("listo:", salida); return salida


# ------------------------------------------------------------------ mapa 3D (Blender)
def instalar_blender(destino="blender_portable"):
    import mapa_blender as mb
    return mb.instalar_blender(destino)


def generar_geologia(provincia, salida=None, trabajo="trabajo_geologia", carpeta_datos="datos_sgn", autor="@elisaurysuárez", ancho=3000, muestras=32,
                     gpu=False, blender=None, bandera=False, pastel=True, mostrar=False, subtitulo=None, subtitulo2=None, plano_geom=None, pie=None, titulo=None, progreso=None,
                     pueblos=0, picos=0, montanas=0, rios=False, tam_rotulos=None, capa=None, municipios=False, **kw):
    """Mapa 3D (relieve SRTM / Terrarium + Blender/Cycles) coloreado con las unidades del plano geológico del SGN.
    ancho: px del render (3000 = alta calidad; 1200 = borrador). muestras: calidad de Cycles (32 = buena; 8-16 = rápida).
    pueblos/picos/montanas = n.º de rótulos (GeoNames) y rios=True (OpenStreetMap): capas opcionales sobre el 3D, igual que en el mapa plano."""
    import mapa_cobertura as mc, mapa_blender as mb
    plano, geom = plano_geom or leer_geologia(provincia, carpeta_datos, capa=capa)
    capa = sg.capa_de_plano(plano, geom, nombre_max=80)       # la leyenda 3D parte los nombres largos en hasta 3 líneas (ya no hace falta acortarlos tanto)
    capa["textos"] = dict(sub1=(subtitulo if subtitulo is not None else "Mapa geológico"), sub2=(subtitulo2 if subtitulo2 is not None else ("" if plano.get("metodo") == "capa propia" else "Unidades del plano del SGN")), pastel="% del área", clases="Unidad (código · descripción)",
                          pie=pie if pie is not None else f"{autor} | Datos: {plano.get('fuente', 'SGN (mapa geológico 1:250 000)')} y SRTM / Terrarium | Límites: IGN | Render: Blender (Cycles)")
    return mb.generar_blender(provincia, salida or f"mapa_{_slug(provincia)}_geologia_blender.jpg", trabajo=trabajo, capa=capa,
                              limites=dict(archivo=ARCHIVO_LIMITES, campo="TOPONIMIA"), bandera=bandera, pastel=pastel, autor=autor, ancho=ancho,
                              muestras=muestras, gpu=gpu, blender=blender, mostrar=mostrar, titulo=titulo or _bonito(provincia), progreso=progreso,
                              capas=dict(pueblos=pueblos, picos=picos, montanas=montanas, rios=rios, municipios=municipios, carpeta_datos=carpeta_datos, tam_rotulos=tam_rotulos), **kw)


def generar_todas(carpeta="salidas_geologia", lista=None, estilo="plano", saltar_existentes=True, **kw):
    """Genera todas las provincias (o `lista`) en `carpeta`. estilo = "plano" (rápido, PNG + GeoPackage) o "3d" (Blender, JPG).
    Si una falla sigue con la siguiente y al final resume. Se puede relanzar: salta las que ya existen."""
    os.makedirs(carpeta, exist_ok=True); lista = lista or provincias(); ok, fallos, t0 = [], [], time.time()
    for k, p in enumerate(lista, 1):
        destino = os.path.join(carpeta, f"mapa_{_slug(p)}_geologia" + ("_blender.jpg" if estilo == "3d" else ".png"))
        if saltar_existentes and os.path.exists(destino): print(f"[{k}/{len(lista)}] {p}: ya existe, se salta"); ok.append(p); continue
        print(f"\n[{k}/{len(lista)}] {p}  ({(time.time() - t0) / 60:.1f} min transcurridos)")
        try:
            (generar_geologia if estilo == "3d" else generar_plano)(p, salida=destino, **kw); ok.append(p)
        except BaseException as e:                                      # SystemExit incluido
            if isinstance(e, KeyboardInterrupt): raise
            fallos.append((p, repr(e)[:200])); traceback.print_exc()
    print(f"\nListas {len(ok)}/{len(lista)} en {(time.time() - t0) / 60:.1f} min.")
    for p, e in fallos: print("  FALLÓ:", p, "->", e)
    return ok, fallos


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("provincia", nargs="?"); ap.add_argument("-o", "--salida"); ap.add_argument("--todas", action="store_true"); ap.add_argument("--3d", dest="tres_d", action="store_true")
    ap.add_argument("--ancho", type=int, default=3000); ap.add_argument("--muestras", type=int, default=32); ap.add_argument("--gpu", action="store_true")
    ap.add_argument("--blender"); ap.add_argument("--autor", default="@elisaurysuárez"); ap.add_argument("--dpi", type=int, default=200)
    ap.add_argument("--pueblos", type=int, default=0); ap.add_argument("--picos", type=int, default=0); ap.add_argument("--montanas", type=int, default=0)
    ap.add_argument("--rios", action="store_true"); ap.add_argument("--construida", action="store_true")
    for _k in ("pueblos", "picos", "montanas"): ap.add_argument(f"--tam-{_k}", type=int, default=100, help=f"tamaño de los rótulos de {_k} en %% (100 = estándar)")
    ap.add_argument("--capa", help="capa geológica propia (GeoPackage/Shapefile) en lugar de los planos del SGN")
    ap.add_argument("--fondo", default="blanco", help="mapa 3D: blanco/crema/gris claro/azul grisáceo/pizarra/negro, o 'r,g,b'")
    a = ap.parse_args()
    tam = dict(pueblos=a.tam_pueblos / 100, picos=a.tam_picos / 100, montanas=a.tam_montanas / 100)
    capas_kw = dict(pueblos=a.pueblos, picos=a.picos, montanas=a.montanas, rios=a.rios, construida=a.construida, tam_rotulos=tam)
    fondo = tuple(int(v) for v in a.fondo.split(",")) if "," in a.fondo else a.fondo
    if a.tres_d: kw = dict(ancho=a.ancho, muestras=a.muestras, gpu=a.gpu, blender=a.blender, autor=a.autor, fondo=fondo, pueblos=a.pueblos, picos=a.picos, montanas=a.montanas, rios=a.rios, tam_rotulos=tam, capa=a.capa)
    else: kw = dict(dpi=a.dpi, autor=a.autor, capa=a.capa, **capas_kw)
    if a.todas: generar_todas(estilo="3d" if a.tres_d else "plano", **kw)
    elif a.provincia: (generar_geologia if a.tres_d else generar_plano)(a.provincia, salida=a.salida, **kw)
    else: ap.error("indica una provincia o usa --todas")
