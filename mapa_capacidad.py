"""Mapa de capacidad productiva de los suelos por provincia (clases I–VIII y lagos). Opcional: un gráfico de cuánta huella edificada cae sobre cada clase de suelo.

    import mapa_capacidad as mcap
    mcap.generar_capacidad("La Vega", pueblos=6, picos=4, montanas=3, rios=True)     # mapa plano de capacidad productiva
    mcap.generar_capacidad("La Vega", grafico=True)                                  # …con el gráfico de huella edificada por clase (descarga edificios; es más lento)
    mcap.generar_capacidad_3d("La Vega", blender=ruta_blender)                      # mapa 3D (relieve + Blender/Cycles), como el de geología

Datos: `capacidad_productiva.gpkg` (clases I–VIII y lagos, EPSG:32619; va junto a los scripts, y si falta se baja de Drive).
Huella edificada (solo con grafico=True): Overture Maps (respaldo OpenStreetMap) vía capas_geo.edificios; cada edificio se asigna a la clase de suelo donde cae su centroide.
Pueblos, picos, montañas, ríos y huella construida (sobre el mapa) son opcionales, igual que en el mapa geológico plano.
"""
import os, textwrap
import numpy as np
import capas_geo as cg
import mapa_geologia as mg

AQUI = os.path.dirname(os.path.abspath(__file__))
ARCHIVO = os.path.join(AQUI, "capacidad_productiva.gpkg")
DRIVE_ID = "1nDvegWYg_Olzx8WcuIeTJo2G66Mwvydj"
FUENTE_CAP = "Capacidad productiva de los suelos (capacidad_productiva.gpkg)"

# clave -> (color, descripción corta). Las descripciones son el resumen estándar de las clases agrológicas (el archivo solo trae el código de clase).
CLASES = {
    "I":   ("#1f7a3d", "Sin limitaciones; cultivos intensivos"),
    "II":  ("#74b84e", "Limitaciones ligeras; cultivos con prácticas sencillas"),
    "III": ("#bfdc6e", "Limitaciones moderadas; cultivos con conservación"),
    "IV":  ("#f4e56b", "Limitaciones severas; cultivos ocasionales o restringidos"),
    "V":   ("#f6bd48", "No arable; pasto o bosque (limitación no erosiva)"),
    "VI":  ("#ea8a3e", "No arable; pasto y bosque, limitaciones severas"),
    "VII": ("#b5552b", "No arable; bosque o protección, limitaciones muy severas"),
    "VIII": ("#7d7d7d", "Sin uso productivo; conservación y protección"),
    "L":   ("#6fb3e0", "Cuerpos de agua; no se clasifica el suelo"),
    "S":   ("#e3e3e3", "Sin clasificar"),
}


def _rotulo(k): return {"L": "Lagos y lagunas", "S": "Sin clasificar"}.get(k, f"Clase {k}")


def _num(v, dec=0):
    """Formato con separador de miles en espacio y coma decimal: 12 345,6"""
    return f"{v:,.{dec}f}".replace(",", " ").replace(".", ",")


def _asegurar_archivo(ruta):
    if os.path.exists(ruta): return ruta
    import httpx
    print("Bajando capacidad_productiva.gpkg de Drive (19 MB, una sola vez)…")
    with httpx.stream("GET", f"https://drive.google.com/uc?export=download&id={DRIVE_ID}", follow_redirects=True, timeout=300) as r:
        r.raise_for_status()
        with open(ruta, "wb") as f:
            for b in r.iter_bytes(): f.write(b)
    return ruta


def leer_capacidad(provincia, ruta=None):
    """(clases, geom, km2_provincia). clases = lista de dict(k, color, desc, geom, km2, pct) con la capa recortada a la provincia, en orden I..VIII, lagos."""
    import warnings, geopandas as gpd, shapely
    warnings.filterwarnings("ignore", "GeoSeries.notna", UserWarning)
    ruta = _asegurar_archivo(ruta or ARCHIVO); geom = mg._geom_provincia(provincia)
    g = gpd.read_file(ruta, bbox=tuple(geom.bounds))
    g["k"] = g.CLAVE.astype(str).str.upper().str.replace("CLASE", "", regex=False).str.strip()
    g.loc[g.CLAVE.astype(str).str.upper().str.startswith("LAGO"), "k"] = "L"
    g["geometry"] = shapely.make_valid(g.geometry.values); g["geometry"] = g.geometry.intersection(geom)
    g = g[~g.geometry.is_empty & g.geometry.notna()]
    km2_prov = geom.area / 1e6; clases = []
    for k in CLASES:
        if k == "S": continue
        sub = g[g.k == k]
        if sub.empty: continue
        gg = sub.geometry.union_all(); km2 = gg.area / 1e6
        if km2 > 0: clases.append(dict(k=k, color=CLASES[k][0], desc=CLASES[k][1], geom=gg, km2=km2, pct=100 * km2 / km2_prov))
    if not clases: raise SystemExit(f"La capa de capacidad productiva no cubre «{provincia}».")
    return clases, geom, km2_prov


def huella_por_clase(clases, geom, carpeta_datos, etiqueta):
    """Edificios de la provincia repartidos por clase de suelo (por el centroide). Devuelve dict o None si no hay datos de edificios.
    dict(filas={k: (n_edificios, km2_huella)}, n, km2, fuente)."""
    import shapely
    polis, fuente = cg.edificios(geom, carpeta_datos, etiqueta)
    if not polis: return None
    arr = np.array(polis, dtype=object); cen = shapely.centroid(arr); cx, cy = shapely.get_x(cen), shapely.get_y(cen)
    dentro = shapely.contains_xy(geom, cx, cy); arr, cx, cy = arr[dentro], cx[dentro], cy[dentro]
    if not len(arr): return None
    area = shapely.area(arr) / 1e6                                                      # km² de huella de cada edificio
    libre = np.ones(len(arr), bool); filas = {}
    for c in clases:
        m = shapely.contains_xy(c["geom"], cx, cy) & libre
        filas[c["k"]] = (int(m.sum()), float(area[m].sum())); libre &= ~m
    if libre.any(): filas["S"] = (int(libre.sum()), float(area[libre].sum()))
    return dict(filas=filas, n=int(len(arr)), km2=float(area.sum()), fuente=fuente)


def _grafico(fig, rect, clases, huella, km2_prov, nota_fuente):
    """Barras emparejadas por clase: % del área de la provincia (gris) frente a % de la huella edificada (color de la clase)."""
    ax = fig.add_axes(rect, facecolor="none")
    for s_ in ("top", "right", "left"): ax.spines[s_].set_visible(False)
    ax.spines["bottom"].set_color("#777"); ax.tick_params(axis="y", length=0, labelsize=11.5); ax.tick_params(axis="x", labelsize=9.5, colors="#333")
    ax.set_title("Huella edificada sobre cada clase de suelo", loc="left", fontsize=13.5, fontweight="bold", color="#111", pad=46)
    ax.text(0, 1.012, "barra gris: % del área de la provincia\nbarra de color: % de la huella edificada", transform=ax.transAxes, fontsize=9.2, color="#333", va="bottom", linespacing=1.3)
    if huella is None:
        ax.set_xticks([]); ax.set_yticks([]); ax.spines["bottom"].set_visible(False)
        ax.text(0.5, 0.5, "Sin datos de edificios\n(no hubo conexión con Overture Maps / OpenStreetMap)", ha="center", va="center", transform=ax.transAxes, fontsize=9, color="#777")
        return ax
    km2_sin = max(0.0, km2_prov - sum(c["km2"] for c in clases))
    filas = [(c["k"], c["pct"], c["km2"]) for c in clases] + ([("S", 100 * km2_sin / km2_prov, km2_sin)] if "S" in huella["filas"] else [])
    n = len(filas); tot_km2 = huella["km2"] or 1.0; xmax = 1.0
    for i, (k, pa, km2_cl) in enumerate(filas):
        nn, hh = huella["filas"].get(k, (0, 0.0)); ph = 100 * hh / tot_km2; xmax = max(xmax, pa, ph)
        ax.barh(i - 0.2, pa, height=0.36, color="#c9c9c9", zorder=2)
        ax.barh(i + 0.2, ph, height=0.36, color=CLASES[k][0], edgecolor="#555", linewidth=0.4, zorder=2)
    ax.set_xlim(0, xmax * 2.0); ax.set_ylim(n - 0.4, -0.7); ax.set_yticks(range(n)); ax.set_yticklabels([_rotulo(f[0]).replace("Clase ", "").replace("Lagos y lagunas", "Lagos").replace("Sin clasificar", "s/c") for f in filas], fontweight="bold")
    paso = 5 if xmax <= 25 else 10 if xmax <= 60 else 20; ax.set_xticks(np.arange(0, xmax * 1.05 + 1e-9, paso)); ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0f} %"); ax.grid(axis="x", color="#e6e6e6", lw=0.6, zorder=0); ax.set_axisbelow(True)
    for i, (k, pa, km2_cl) in enumerate(filas):
        nn, hh = huella["filas"].get(k, (0, 0.0)); ph = 100 * hh / tot_km2
        ocup = (100 * hh / km2_cl) if km2_cl > 0 else float("nan")
        ax.text(pa + xmax * 0.02, i - 0.2, f"{_num(pa, 1)} %", va="center", fontsize=9, color="#444")
        sub = f"{_num(nn)} edif." + (f" · {_num(ocup, 2)} % de la clase" if ocup == ocup else "")
        ax.text(ph + xmax * 0.02, i + 0.2, f"{_num(ph, 1)} % · {_num(hh, 3 if hh < 0.1 else 2 if hh < 10 else 1 if hh < 100 else 0)} km²", va="center", fontsize=9.8, color="#111", fontweight="bold")
        ax.text(ph + xmax * 0.02, i + 0.5, sub, va="center", fontsize=8, color="#333")
    ax.annotate(f"Total: {_num(huella['n'])} edificios · {_num(huella['km2'], 1)} km² de huella\n{nota_fuente}", xy=(0, 0), xycoords="axes fraction",   # justo bajo los números del eje
                xytext=(0, -26), textcoords="offset points", fontsize=9, color="#333", va="top", ha="left", linespacing=1.3, annotation_clip=False)
    return ax


def exportar(clases, huella, salida):
    """GeoPackage con una fila por clase (área; con huella, también huella y edificios) y un CSV con la misma tabla (`_huella_por_clase.csv` con huella, `_clases.csv` sin ella)."""
    import geopandas as gpd, pandas as pd
    filas = []
    for c in clases:
        nn, hh = (huella["filas"].get(c["k"], (0, 0.0)) if huella else (None, None))
        filas.append(dict(clase=_rotulo(c["k"]), descripcion=c["desc"], area_km2=round(c["km2"], 2), pct_area=round(c["pct"], 2),
                          edificios=nn, huella_km2=None if hh is None else round(hh, 3),
                          pct_huella=None if not huella or not huella["km2"] else round(100 * hh / huella["km2"], 2),
                          pct_de_la_clase_edificado=None if hh is None or c["km2"] <= 0 else round(100 * hh / c["km2"], 3), geometry=c["geom"]))
    gdf = gpd.GeoDataFrame(filas, crs=32619); base = os.path.splitext(salida)[0]
    if not huella: gdf = gdf.drop(columns=["edificios", "huella_km2", "pct_huella", "pct_de_la_clase_edificado"])
    csv = base + ("_huella_por_clase.csv" if huella else "_clases.csv")
    gdf.to_file(base + ".gpkg", layer="capacidad_productiva", driver="GPKG"); pd.DataFrame(gdf.drop(columns="geometry")).to_csv(csv, index=False, encoding="utf-8-sig")
    return [base + ".gpkg", csv]


def generar_capacidad(provincia, salida=None, carpeta_datos="datos_sgn", dpi=200, autor="@elisaurysuárez", fondo="#ffffff", pie=None, titulo=None, subtitulo=None, subtitulo2=None,
                      pueblos=0, picos=0, montanas=0, rios=False, construida=False, grafico=False, exportar_datos=True, ruta_capacidad=None,
                      relieve=False, transparencia=None, exageracion=2.0, dem=None, gpu=False, tam_rotulos=None, municipios=False):
    """Mapa de capacidad productiva de la provincia (PNG) con leyenda por clase. Con grafico=True (apagado por defecto) añade el gráfico «Huella edificada sobre cada clase de suelo»
    (descarga los edificios de la provincia, así que tarda más).
    Capas opcionales como en generar_plano: pueblos=n, picos=n, montanas=n, rios=True, construida=True (mancha de edificios sobre el mapa).
    relieve=True pone un relieve sombreado (SRTM / Terrarium ~19 m, o `dem="ruta*.tif"`) bajo la capa de capacidad; exageracion = exageración vertical.
    transparencia = % de transparencia de la capa de capacidad (0 = opaca, 90 = casi invisible); por defecto 0, o 40 si relieve=True (para que el relieve se vea).
    Devuelve la ruta del PNG (y, con exportar_datos, deja al lado un .gpkg y un CSV por clase: `_huella_por_clase.csv` con el gráfico, `_clases.csv` sin él)."""
    import matplotlib; matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle, PathPatch
    from matplotlib.path import Path
    plt.rcParams["font.family"] = mg._fuentes()
    clases, geom, km2_prov = leer_capacidad(provincia, ruta_capacidad)
    nombre = mg._bonito(provincia); slug = mg._slug(provincia); salida = salida or f"mapa_{slug}_capacidad_productiva.png"
    huella = huella_por_clase(clases, geom, carpeta_datos, slug) if grafico else None
    km2_sin = max(0.0, km2_prov - sum(c["km2"] for c in clases)); pct_sin = 100 * km2_sin / km2_prov
    leyenda = [(c["color"], _rotulo(c["k"]), c["desc"], c["pct"]) for c in clases] + ([("#e3e3e3", "Sin clasificar", "Sin dato en la capa", pct_sin)] if pct_sin >= 0.5 else [])
    nfil = len(clases) + (1 if huella and "S" in huella["filas"] else 0)
    x0, y0, x1, y1 = geom.bounds; w, h0 = x1 - x0, y1 - y0; h = h0 * 1.10; y0 -= 0.10 * h0; asp = w / h
    ancho_txt = 46 if asp < 1.05 else 56
    lin = [textwrap.wrap(d, ancho_txt) or [""] for _, _, d, _ in leyenda]; alto_l = [0.27 + 0.19 * len(l) for l in lin]; sep = 0.12
    leg_h = 0.65 + sum(alto_l) + sep * len(leyenda); graf_h = (0.76 * nfil + 2.2) if grafico else 0.0
    if asp < 1.05:                                                             # provincia alta: mapa a la izquierda, leyenda y gráfico a la derecha
        FW, mapw = 15.0, 8.4; maph = mapw / asp; FH = max(maph + 3.0, 2.3 + leg_h + 0.3 + graf_h + 1.6)
        axr = [0.5 / FW, 1.0 - (2.0 + maph) / FH, mapw / FW, maph / FH]
        px, pw = (mapw + 1.1) / FW, (FW - mapw - 1.6) / FW; leg_top = 2.4
        gr = [px + 0.06 * pw, 1.0 - (leg_top + leg_h + 0.3 + graf_h) / FH + 0.0, pw * 0.92, (graf_h - 1.1) / FH]
        leg_x, leg_w = px * FW, pw * FW
    else:                                                                      # provincia ancha: mapa arriba; abajo, leyenda a la izquierda y gráfico a la derecha
        FW = 12.0; mapw = FW - 1.0; maph = mapw / asp; fila = max(leg_h, graf_h, 3.0); FH = 2.2 + maph + fila + (1.9 if grafico else 1.0)
        axr = [0.5 / FW, 1.0 - (2.0 + maph) / FH, mapw / FW, maph / FH]
        leg_x, leg_w, leg_top = (0.5, 5.1, 2.2 + maph + 0.3) if grafico else ((FW - 7.0) / 2, 7.0, 2.2 + maph + 0.3)     # sin gráfico, la leyenda va centrada
        gr = [(5.9 + 0.35) / FW, 1.9 / FH, 5.3 / FW, (fila - 1.1) / FH] if grafico else None
    fig = plt.figure(figsize=(FW, FH), dpi=dpi, facecolor=fondo)
    a = fig.add_axes(axr); a.set_xlim(x0, x1); a.set_ylim(y0, y1); a.set_aspect("equal"); a.axis("off")
    def parches(g, **kw):
        for p in (g.geoms if hasattr(g, "geoms") else [g]):
            if p.geom_type != "Polygon" or p.is_empty: continue
            verts = list(p.exterior.coords); codes = [Path.MOVETO] + [Path.LINETO] * (len(verts) - 2) + [Path.CLOSEPOLY]
            for r in p.interiors:
                v = list(r.coords); verts += v; codes += [Path.MOVETO] + [Path.LINETO] * (len(v) - 2) + [Path.CLOSEPOLY]
            a.add_patch(PathPatch(Path(verts, codes), **kw))
    parches(geom.buffer(0), facecolor="#e3e3e3", edgecolor="none", zorder=1)
    if relieve:
        rl = cg.relieve(geom, carpeta_datos, slug, dem=dem, exageracion=exageracion, gpu=gpu)
        if rl is not None:
            im, rx0, ry1, rcs = rl
            a.imshow(im, extent=(rx0, rx0 + im.shape[1] * rcs, ry1 - im.shape[0] * rcs, ry1), origin="upper", zorder=1.5, interpolation="bilinear")
        else: relieve = False
    alfa = 1.0 - min(max(float(transparencia if transparencia is not None else (40 if relieve else 0)), 0.0), 95.0) / 100.0
    for c in clases: parches(c["geom"], facecolor=c["color"], edgecolor=(1, 1, 1, 0.35 * alfa), lw=0.25, zorder=2, alpha=alfa)
    cg.dibujar_base(a, geom, carpeta_datos, slug, construida_on=construida, rios_on=rios)
    if municipios: cg.dibujar_municipios(a, geom, tam=tam_rotulos)
    parches(geom.buffer(0), facecolor="none", edgecolor="#222", lw=1.0, zorder=5)
    cg.dibujar_rotulos(a, geom, carpeta_datos, w, pueblos, picos, montanas, tam=tam_rotulos)
    for L in (5, 10, 20, 25, 50, 100):                                         # barra de escala y norte
        if L * 1000 >= w * 0.18: break
    bx, by = x0 + 0.02 * w, y0 + 0.035 * h
    a.plot([bx, bx + L * 1000], [by, by], color="#222", lw=2.2, solid_capstyle="butt", clip_on=False)
    for k in range(5): a.plot([bx + L * 1000 * k / 4] * 2, [by - 0.007 * h, by + 0.007 * h], color="#222", lw=1, clip_on=False)
    a.text(bx + L * 500, by - 0.014 * h, f"{L} km", ha="center", va="top", fontsize=10.5, color="#111", clip_on=False)
    a.annotate("", xy=(x1 - 0.03 * w, y1 + 0.005 * h0), xytext=(x1 - 0.03 * w, y1 - 0.07 * h0), arrowprops=dict(arrowstyle="-|>", color="#222", lw=1.6), annotation_clip=False)
    a.text(x1 - 0.03 * w, y1 + 0.012 * h0, "N", ha="center", va="bottom", fontsize=12, fontweight="bold", color="#222", clip_on=False)
    _t = fig.text(0.5, 1 - 0.55 / FH, titulo if titulo else nombre, ha="center", va="center", fontsize=34, fontweight="bold", color="#111")
    _r = fig.canvas.get_renderer()
    while _t.get_fontsize() > 14 and _t.get_window_extent(_r).width > 0.92 * fig.bbox.width: _t.set_fontsize(_t.get_fontsize() - 1)   # título que cabe en el ancho
    fig.text(0.5, 1 - 1.15 / FH, subtitulo if subtitulo is not None else "Capacidad productiva de los suelos", ha="center", va="center", fontsize=15, color="#222")
    fig.text(0.5, 1 - 1.55 / FH, subtitulo2 if subtitulo2 is not None else f"{_num(km2_prov, 1)} km² · clases agrológicas I–VIII" + (f" · {_num(huella['n'])} edificios analizados" if huella else ""),
             ha="center", va="center", fontsize=11.5, color="#333")
    L_ax = fig.add_axes([0, 0, 1, 1], facecolor="none"); L_ax.axis("off"); L_ax.set_xlim(0, FW); L_ax.set_ylim(FH, 0)   # coordenadas en pulgadas, y hacia abajo
    yy = leg_top
    L_ax.text(leg_x, yy, "Capacidad productiva del suelo", fontsize=14, fontweight="bold", color="#111", va="bottom")
    L_ax.text(leg_x + leg_w, yy, "% del área", fontsize=10.5, color="#333", va="bottom", ha="right"); yy += 0.16
    for (col, rot, desc, pc), ls, ah in zip(leyenda, lin, alto_l):
        L_ax.add_patch(Rectangle((leg_x, yy + 0.02), 0.40, 0.27, facecolor="white", edgecolor="none")); L_ax.add_patch(Rectangle((leg_x, yy + 0.02), 0.40, 0.27, facecolor=col, edgecolor="#666", lw=0.6, alpha=alfa))
        L_ax.text(leg_x + 0.54, yy + 0.02, rot, fontsize=11, fontweight="bold", va="top", color="#111")
        L_ax.text(leg_x + leg_w, yy + 0.02, f"{_num(pc, 1)} %", fontsize=11, fontweight="bold", va="top", ha="right", color="#222")
        L_ax.text(leg_x + 0.54, yy + 0.24, "\n".join(ls), fontsize=9.2, va="top", color="#333", linespacing=1.22)
        yy += ah + sep
    if grafico and gr: _grafico(fig, gr, clases, huella, km2_prov, f"Edificios: {huella['fuente']}; cada edificio se asigna por su centroide." if huella else "")
    pie_txt = pie if pie is not None else f"{autor} | Datos: {FUENTE_CAP}" + ("; edificios: Overture Maps/OpenStreetMap" if (grafico or construida) else "") + "; límites provinciales del IGN."
    extra_f = [s_ for cond, s_ in ((pueblos or picos or montanas, "poblados/cimas: GeoNames"), (rios, "ríos: OpenStreetMap"), (relieve, "relieve: " + ("DEM propio" if dem else "SRTM / Terrarium")), (municipios, "municipios: IGN")) if cond]
    if extra_f: pie_txt = pie_txt.rstrip() + ("" if pie_txt.rstrip()[-1:] in ".!" else ".") + " Además: " + ", ".join(extra_f) + "."
    cg.colocar_pie(fig, textwrap.wrap(pie_txt, 140)[:3])                         # el pie va abajo sin montarse con el gráfico ni la escala
    fig.savefig(salida, dpi=dpi, facecolor=fondo); plt.close(fig)
    if exportar_datos: exportar(clases, huella, salida)
    print("listo:", salida); return salida


CORTOS = {"I": "Sin limitaciones", "II": "Limitaciones ligeras", "III": "Limitaciones moderadas", "IV": "Limitaciones severas",
          "V": "No arable · pasto o bosque", "VI": "No arable · limitaciones severas", "VII": "No arable · muy severas", "VIII": "Sin uso productivo", "L": "Lagos y lagunas", "S": "Sin clasificar"}


def capa_3d(clases, geom, km2_prov, nombre_max=44):
    """Convierte las clases de capacidad (leer_capacidad) en el dict `capa` de mapa_blender (formas, orden, nombres, paleta).
    Si queda sin clasificar el 0,5 % o más de la provincia, se añade como clase «S» (gris) para no repartirlo entre las vecinas."""
    import shapely
    formas, orden, nombres, paleta = [], [], [], []
    def nuevo(k, color, geo):
        orden.append(k); paleta.append(tuple(int(color[i:i + 2], 16) for i in (1, 3, 5)))
        nombres.append((CORTOS[k] if k in ("L", "S") else f"{k} · {CORTOS[k]}")[:nombre_max])
        for g in (geo.geoms if hasattr(geo, "geoms") else [geo]):
            if g.geom_type == "Polygon" and not g.is_empty: formas.append((g, k))
    for c in clases: nuevo(c["k"], c["color"], c["geom"])
    resto = geom.difference(shapely.union_all([c["geom"] for c in clases]).buffer(0))
    if 100 * resto.area / 1e6 / km2_prov >= 0.5: nuevo("S", CLASES["S"][0], resto)
    return dict(formas=formas, orden=orden, nombres=nombres, paleta=paleta)


def generar_capacidad_3d(provincia, salida=None, trabajo="trabajo_capacidad", autor="@elisaurysuárez", ancho=3000, muestras=32, gpu=False, blender=None,
                         bandera=False, pastel=True, mostrar=False, subtitulo=None, subtitulo2=None, pie=None, titulo=None, progreso=None, ruta_capacidad=None,
                         pueblos=0, picos=0, montanas=0, rios=False, carpeta_datos="datos_sgn", tam_rotulos=None, municipios=False, **kw):
    """Mapa 3D de capacidad productiva (relieve SRTM / Terrarium + Blender/Cycles) coloreado con las clases I–VIII y lagos, con leyenda y gráfico de pastel (% del área).
    Mismo flujo y mismos parámetros que mapa_geologia.generar_geologia. ancho: px del render (3000 = alta calidad; 1200 = borrador). muestras: calidad de Cycles (32 = buena; 8-16 = rápida).
    **kw: exageracion, azimut, elevacion, fondo, dem... (ver mapa_blender.generar_blender). pueblos/picos/montanas = n.º de rótulos (GeoNames) y rios=True (OpenStreetMap): capas opcionales sobre el 3D, igual que en el mapa plano."""
    import mapa_blender as mb
    clases, geom, km2_prov = leer_capacidad(provincia, ruta_capacidad)
    capa = capa_3d(clases, geom, km2_prov)
    capa["textos"] = dict(sub1=(subtitulo if subtitulo is not None else "Capacidad productiva de los suelos"), sub2=(subtitulo2 if subtitulo2 is not None else "Clases agrológicas I–VIII"),
                          pastel="% del área", clases="Clase de suelo",
                          pie=pie if pie is not None else f"{autor} | Datos: Capacidad productiva de los suelos y SRTM / Terrarium | Límites: IGN | Render: Blender (Cycles)")
    return mb.generar_blender(provincia, salida or f"mapa_{mg._slug(provincia)}_capacidad_productiva_blender.jpg", trabajo=trabajo, capa=capa,
                              limites=dict(archivo=mg.ARCHIVO_LIMITES, campo="TOPONIMIA"), bandera=bandera, pastel=pastel, autor=autor, ancho=ancho,
                              muestras=muestras, gpu=gpu, blender=blender, mostrar=mostrar, titulo=titulo or mg._bonito(provincia), progreso=progreso,
                              capas=dict(pueblos=pueblos, picos=picos, montanas=montanas, rios=rios, municipios=municipios, carpeta_datos=carpeta_datos, tam_rotulos=tam_rotulos), **kw)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Mapa de capacidad productiva por provincia (opcional: gráfico de huella edificada por clase de suelo)")
    ap.add_argument("provincia"); ap.add_argument("--salida"); ap.add_argument("--dpi", type=int, default=200)
    ap.add_argument("--pueblos", type=int, default=0, help="n.º de poblados"); ap.add_argument("--picos", type=int, default=0); ap.add_argument("--montanas", type=int, default=0)
    ap.add_argument("--gpu", action="store_true", help="calcula el relieve sombreado en la GPU (CuPy) si hay"); ap.add_argument("--rios", action="store_true"); ap.add_argument("--construida", action="store_true", help="dibuja la mancha de edificios sobre el mapa")
    ap.add_argument("--relieve", action="store_true", help="relieve sombreado (DEM) bajo la capa"); ap.add_argument("--transparencia", type=float, help="%% de transparencia de la capa (0-90)")
    ap.add_argument("--exageracion", type=float, default=2.0); ap.add_argument("--dem", help="GeoTIFF propio (varios con «;»)")
    ap.add_argument("--3d", dest="tres_d", action="store_true", help="mapa 3D con Blender (como el de geología)"); ap.add_argument("--ancho", type=int, default=3000); ap.add_argument("--muestras", type=int, default=32)
    ap.add_argument("--blender", help="ruta al ejecutable de Blender (3D)"); ap.add_argument("--autor", default="@elisaurysuárez")
    ap.add_argument("--huella", action="store_true", help="añade el gráfico de huella edificada por clase (descarga edificios; más lento)"); ap.add_argument("--datos", default="datos_sgn"); ap.add_argument("--capacidad", help="ruta de capacidad_productiva.gpkg")
    for _k in ("pueblos", "picos", "montanas"): ap.add_argument(f"--tam-{_k}", type=int, default=100, help=f"tamaño de los rótulos de {_k} en %% (100 = estándar)")
    a_ = ap.parse_args(); tam = dict(pueblos=a_.tam_pueblos / 100, picos=a_.tam_picos / 100, montanas=a_.tam_montanas / 100)
    if a_.tres_d:
        generar_capacidad_3d(a_.provincia, salida=a_.salida, ancho=a_.ancho, muestras=a_.muestras, gpu=a_.gpu, blender=a_.blender, autor=a_.autor, ruta_capacidad=a_.capacidad,
                             pueblos=a_.pueblos, picos=a_.picos, montanas=a_.montanas, rios=a_.rios, carpeta_datos=a_.datos, tam_rotulos=tam); raise SystemExit(0)
    generar_capacidad(a_.provincia, salida=a_.salida, carpeta_datos=a_.datos, dpi=a_.dpi, pueblos=a_.pueblos, picos=a_.picos, montanas=a_.montanas, rios=a_.rios,
                      construida=a_.construida, grafico=a_.huella, ruta_capacidad=a_.capacidad, gpu=a_.gpu,
                      relieve=a_.relieve, transparencia=a_.transparencia, exageracion=a_.exageracion, dem=a_.dem, tam_rotulos=tam)
