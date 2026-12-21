"""Paneles interactivos (ipywidgets) para Colab: elegir provincia y generar su mapa geológico una a una, y editar los créditos.

    import panel_geologia as pg
    pg.mostrar()            # muestra el panel de créditos y el panel de generación
"""
import os, time, traceback
from mapa_geologia import (provincias, generar_plano, generar_geologia, instalar_blender, armar_creditos, CREDITOS_BASE, _slug)
from mapa_blender import FONDOS
import gpu as gpu_mod
import mapa_capacidad as mcap

AZUL = "#1a73e8"


def letrero_azul(html):
    """Recuadro azul bien visible para avisar de que la GPU está activa (mismo estilo que Mapas Atlas)."""
    return (f"<div style='font:13px sans-serif;color:#0b57d0;background:#e8f0fe;border-left:4px solid {AZUL};padding:6px 10px;width:500px'>{html}</div>")


def aviso_gpu(gpu, usar=True):
    """HTML del aviso de GPU: recuadro azul si hay GPU y se usará, aviso gris si está desmarcada, aviso naranja si no hay."""
    if not gpu:
        return ("<span style='font:12px sans-serif;color:#a60'>Sin GPU en esta sesión (Entorno de ejecución → Cambiar tipo de entorno → GPU T4): "
                "el 3D y el relieve irán por CPU, más lento.</span>")
    if usar:
        return letrero_azul(f"<b>GPU activa:</b> {gpu}. El 3D (Blender) y el relieve del mapa plano se calcularán con la GPU.")
    return f"<span style='font:12px sans-serif;color:#555'>GPU detectada ({gpu}) pero desmarcada: todo irá por la CPU.</span>"


CALIDAD_PLANO = {"borrador (110 dpi)": 110, "buena (200 dpi)": 200, "impresión (300 dpi)": 300}
CALIDAD_3D = {"borrador (1200 px, 8 muestras)": (1200, 8), "buena (2000 px, 16 muestras)": (2000, 16), "alta (3000 px, 32 muestras)": (3000, 32)}
CAMPOS = [  # (clave, etiqueta, ayuda)
    ("elaboracion", "Elaboración", "Quién hizo el mapa. Ej.: Elaboración: @Tu Nombre"),
    ("inspirado", "Diseño inspirado en", "Opcional. Ej.: Milos Popovic (milospopovic.net)"),
    ("datos_plano", "Datos (mapa plano)", "Fuente de la geología"),
    ("datos_3d", "Datos (mapa 3D)", "Geología + relieve"),
    ("limites", "Límites", "Fuente de los límites provinciales"),
    ("render", "Render (3D)", "Programa de render; déjalo vacío para omitirlo"),
    ("nota_plano", "Nota (mapa plano)", "Texto final del pie; vacío = sin nota"),
    ("nota_3d", "Nota (mapa 3D)", "Texto final del pie; vacío = sin nota"),
]


def generar_una(provincia, tipo, calidad, creditos, titulo=None, subtitulo=None, subtitulo2=None, progreso=None, blender=None, gpu=False, carpeta="salidas_geologia", carpeta_datos="datos_sgn",
                pueblos=0, picos=0, montanas=0, rios=False, construida=False, fondo="blanco",
                relieve=False, transparencia=None, exageracion=2.0, huella=False, tam_rotulos=None, capa=None, municipios=False):
    """Genera UN mapa y devuelve la lista de archivos creados. `creditos` = dict con las claves de CREDITOS_BASE.
    tipo: "plano" (geología), "capacidad" (capacidad productiva; con huella=True, más el gráfico de huella edificada por clase de suelo), "3d" (geología en Blender)
    o "capacidad3d" (capacidad productiva en Blender, igual que el 3D de geología).
    pueblos/picos/montanas/rios: capas opcionales en todos los tipos (en el 3D se dibujan sobre el relieve); construida (huella de edificios): solo en los mapas planos.
    tam_rotulos: tamaño de los nombres, dict(pueblos=1.0, picos=1.0, montanas=1.0) (1.0 = estándar; 0.7 = 30 % más pequeño).
    relieve/transparencia/exageracion/huella: solo para tipo="capacidad" (relieve sombreado bajo la capa; % de transparencia de la capa; exageración vertical).
    fondo: solo para el mapa 3D (nombre de mapa_blender.FONDOS o tupla (r,g,b)).
    capa: ruta de una capa geológica propia (GeoPackage, Shapefile…) para los tipos "plano" y "3d", en lugar del plano del SGN."""
    P = progreso or (lambda f, t="": None)
    os.makedirs(carpeta, exist_ok=True); c = dict(CREDITOS_BASE); c.update(creditos or {})
    kw = lambda t: dict(elaboracion=c["elaboracion"], inspirado=c["inspirado"], limites=c["limites"], render=c["render"], personalizado=c["personalizado"],
                        datos=c["datos_plano" if t == "plano" else "datos_3d"], nota=c["nota_plano" if t == "plano" else "nota_3d"])
    if capa and tipo in ("plano", "3d"):                                 # con capa propia, el pie dice de dónde salen los datos (si no editaste esos campos)
        _kw, _base = kw, os.path.basename(capa)
        def kw(t):
            d = _kw(t)
            if t == "plano" and c["datos_plano"] == CREDITOS_BASE["datos_plano"]: d["datos"] = f"capa geológica propia ({_base})"
            if t == "3d" and c["datos_3d"] == CREDITOS_BASE["datos_3d"]: d["datos"] = f"capa geológica propia ({_base}) y SRTM / Terrarium"
            return d
    suf = "_capa" if capa else ""
    if tipo == "capacidad":
        P(0.1, "Leyendo la capa de capacidad productiva" + (" y los edificios…" if huella else "…"))
        sal = os.path.join(carpeta, f"mapa_{_slug(provincia)}_capacidad_productiva.png")
        pie = armar_creditos("plano", elaboracion=c["elaboracion"], inspirado=c["inspirado"], limites=c["limites"], personalizado=c["personalizado"], datos=mcap.FUENTE_CAP + ("; edificios: Overture Maps/OpenStreetMap" if (huella or construida) else ""), nota="")
        mcap.generar_capacidad(provincia, salida=sal, carpeta_datos=carpeta_datos, dpi=CALIDAD_PLANO[calidad], autor=c["elaboracion"], pie=pie, titulo=titulo or None, subtitulo=subtitulo, subtitulo2=subtitulo2,
                               pueblos=pueblos, picos=picos, montanas=montanas, rios=rios, construida=construida,
                               relieve=relieve, transparencia=transparencia, exageracion=exageracion, gpu=gpu, grafico=huella, tam_rotulos=tam_rotulos, municipios=municipios)
        P(1.0, "Listo"); return [sal, sal.replace(".png", ".gpkg"), sal.replace(".png", "_huella_por_clase.csv" if huella else "_clases.csv")]
    if tipo == "plano":
        P(0.1, ("Leyendo tu capa geológica" if capa else "Leyendo el plano del SGN") + " y dibujando…")
        sal = os.path.join(carpeta, f"mapa_{_slug(provincia)}_geologia{suf}.png")
        generar_plano(provincia, salida=sal, carpeta_datos=carpeta_datos, dpi=CALIDAD_PLANO[calidad], autor=c["elaboracion"], pie=armar_creditos("plano", **kw("plano")),
                      titulo=titulo or None, subtitulo=subtitulo, subtitulo2=subtitulo2, pueblos=pueblos, picos=picos, montanas=montanas, rios=rios, construida=construida, tam_rotulos=tam_rotulos, capa=capa, municipios=municipios)
        P(1.0, "Listo"); return [sal, sal.replace(".png", ".gpkg")]
    ancho, muestras = CALIDAD_3D[calidad]
    if tipo == "capacidad3d":
        sal = os.path.join(carpeta, f"mapa_{_slug(provincia)}_capacidad_productiva_blender.jpg")
        k3 = kw("3d")
        if c["datos_3d"] == CREDITOS_BASE["datos_3d"]: k3["datos"] = "Capacidad productiva de los suelos y SRTM / Terrarium"      # si editaste «Datos (mapa 3D)», se respeta tu texto
        mcap.generar_capacidad_3d(provincia, salida=sal, autor=c["elaboracion"], ancho=ancho, muestras=muestras, gpu=gpu, blender=blender, trabajo="trabajo",
                                  pueblos=pueblos, picos=picos, montanas=montanas, rios=rios, carpeta_datos=carpeta_datos, tam_rotulos=tam_rotulos, municipios=municipios,
                                  pie=armar_creditos("3d", **k3), titulo=titulo or None, subtitulo=subtitulo, subtitulo2=subtitulo2, progreso=progreso, fondo=fondo)
        return [sal]
    sal = os.path.join(carpeta, f"mapa_{_slug(provincia)}_geologia{suf}_blender.jpg")
    generar_geologia(provincia, salida=sal, capa=capa, carpeta_datos=carpeta_datos, autor=c["elaboracion"], ancho=ancho, muestras=muestras, gpu=gpu, blender=blender,
                     pueblos=pueblos, picos=picos, montanas=montanas, rios=rios, tam_rotulos=tam_rotulos, municipios=municipios, trabajo="trabajo", pie=armar_creditos("3d", **kw("3d")), titulo=titulo or None, subtitulo=subtitulo, subtitulo2=subtitulo2, progreso=progreso, fondo=fondo)
    return [sal]


def mostrar(carpeta="salidas_geologia"):
    import ipywidgets as W
    from IPython.display import display, Image as IPImage, HTML, clear_output
    estado = dict(blender=None, gpu=gpu_mod.hay_gpu())               # la GPU se detecta al abrir el panel (sirve para el 3D y para el relieve del mapa plano)
    ancho = W.Layout(width="620px"); est = {"description_width": "170px"}

    # ---------------- panel de créditos ----------------
    cw = {k: W.Text(value=CREDITOS_BASE[k], description=lab, placeholder=ayuda, layout=ancho, style=est) for k, lab, ayuda in CAMPOS}
    cw["personalizado"] = W.Textarea(value="", description="Pie completo (reemplaza todo)", placeholder="Si escribes aquí, se usa tal cual en lugar de los campos de arriba.",
                                     layout=W.Layout(width="620px", height="70px"), style=est)
    vista = W.HTML()

    def valores(): return {k: w.value for k, w in cw.items()}

    def actualizar(_=None):
        v = valores()
        def arma(t):
            return armar_creditos(t, elaboracion=v["elaboracion"], inspirado=v["inspirado"], limites=v["limites"], render=v["render"], personalizado=v["personalizado"],
                                  datos=v["datos_plano" if t == "plano" else "datos_3d"], nota=v["nota_plano" if t == "plano" else "nota_3d"])
        esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;")
        vista.value = (f"<div style='font:12px sans-serif;color:#333;border:1px solid #ccc;padding:6px;margin-top:4px;max-width:620px'>"
                       f"<b>Vista previa · plano:</b> {esc(arma('plano'))}<br><b>Vista previa · 3D:</b> {esc(arma('3d'))}</div>")
    for w in cw.values(): w.observe(actualizar, names="value")
    b_reset = W.Button(description="Restablecer créditos", icon="undo", layout=W.Layout(width="200px"))

    def reset(_):
        for k, w in cw.items(): w.value = CREDITOS_BASE[k]
    b_reset.on_click(reset); actualizar()
    panel_cred = W.VBox([W.HTML("<h3>Créditos</h3><div style='font:12px sans-serif;color:#555'>Edita los textos; se aplican al siguiente mapa que generes.</div>")]
                        + [cw[k] for k, _, _ in CAMPOS] + [cw["personalizado"], vista, b_reset])

    # ---------------- panel de generación ----------------
    dd_prov = W.Dropdown(options=provincias(), description="Provincia", layout=W.Layout(width="420px"), style={"description_width": "110px"})
    tb_tipo = W.ToggleButtons(options=[("Geología plano + GeoPackage", "plano"), ("Capacidad productiva", "capacidad"), ("Geología 3D (Blender)", "3d"), ("Capacidad productiva 3D (Blender)", "capacidad3d")], description="Tipo", style={"description_width": "110px", "button_width": "230px"})
    dd_cal = W.Dropdown(options=list(CALIDAD_PLANO), value="buena (200 dpi)", description="Calidad", layout=W.Layout(width="420px"), style={"description_width": "110px"})
    t_tit = W.Text(value="", description="Título", placeholder="vacío = nombre de la provincia", layout=W.Layout(width="520px"), style={"description_width": "110px"})
    t_sub = W.Text(value="Mapa geológico", description="Subtítulo", placeholder="vacío = sin subtítulo", layout=W.Layout(width="520px"), style={"description_width": "110px"})
    t_sub2 = W.Text(value="", description="Subtítulo 2", placeholder="vacío = el predeterminado (escala / unidades)", layout=W.Layout(width="520px"), style={"description_width": "110px"})
    cb_sub2 = W.Checkbox(value=False, description="Sin subtítulo 2", indent=False)
    cb_gpu = W.Checkbox(value=True, description="Usar GPU si hay (3D y relieve del mapa plano)", indent=False)
    html_gpu = W.HTML()

    def actualiza_gpu(redetectar=False):
        if redetectar: estado["gpu"] = gpu_mod.hay_gpu(redetectar=True)
        html_gpu.value = aviso_gpu(gpu_mod.nombre_gpu() if estado["gpu"] else None, cb_gpu.value)
    cb_gpu.observe(lambda _: actualiza_gpu(), names="value"); actualiza_gpu()
    cb_desc = W.Checkbox(value=True, description="Descargar al terminar", indent=False)
    cb_pueblos = W.Checkbox(value=False, description="Pueblos", indent=False)
    cb_picos = W.Checkbox(value=False, description="Picos", indent=False)
    cb_montanas = W.Checkbox(value=False, description="Montañas", indent=False)
    cb_rios = W.Checkbox(value=False, description="Ríos", indent=False)
    cb_construida = W.Checkbox(value=False, description="Huella construida", indent=False)
    cb_municipios = W.Checkbox(value=False, description="Municipios", indent=False)
    capas_lbl = W.HTML("<span style='font:12px sans-serif;color:#555'>Capas opcionales (GeoNames / OpenStreetMap / Overture Maps / municipios del IGN):</span>")
    capas_fila = W.HBox([cb_pueblos, cb_picos, cb_montanas, cb_rios, cb_municipios, cb_construida])
    tam_lbl = W.HTML("<span style='font:12px sans-serif;color:#555'>Tamaño de los nombres (100 % = estándar; bájalo si se ven muy grandes). Cada control se activa con su capa:</span>")
    _sl = lambda d: W.IntSlider(value=100, min=40, max=200, step=5, description=d, readout_format="d", layout=W.Layout(width="290px"), style={"description_width": "90px"})
    sl_tp, sl_tk, sl_tm, sl_tu = _sl("Pueblos (%)"), _sl("Picos (%)"), _sl("Montañas (%)"), _sl("Municipios (%)")
    tam_fila = W.VBox([W.HBox([sl_tp, sl_tk, sl_tm]), W.HBox([sl_tu])])
    def _act_tam(_=None):
        sl_tp.disabled = not cb_pueblos.value; sl_tk.disabled = not cb_picos.value; sl_tm.disabled = not cb_montanas.value; sl_tu.disabled = not cb_municipios.value
    for _cb in (cb_pueblos, cb_picos, cb_montanas, cb_municipios): _cb.observe(_act_tam, names="value")
    _act_tam()
    cb_relieve = W.Checkbox(value=False, description="Relieve (MDT SRTM / Terrarium, ~19 m) bajo la capa", indent=False, layout=W.Layout(width="360px"))
    sl_transp = W.IntSlider(value=0, min=0, max=90, step=5, description="Transparencia capa", readout_format="d", layout=W.Layout(width="420px"), style={"description_width": "130px"})
    sl_exag = W.FloatSlider(value=2.0, min=1.0, max=6.0, step=0.5, description="Exageración relieve", layout=W.Layout(width="420px"), style={"description_width": "130px"})
    cb_huella = W.Checkbox(value=False, description="Gráfico: huella edificada sobre cada clase de suelo (descarga edificios; más lento)", indent=False, layout=W.Layout(width="560px"))
    relieve_caja = W.VBox([cb_huella, cb_relieve, sl_transp, sl_exag])
    def _relieve_cambia(_):
        if cb_relieve.value and sl_transp.value == 0: sl_transp.value = 40            # con relieve, la capa necesita algo de transparencia para que se vea
        sl_exag.layout.display = "" if cb_relieve.value else "none"
    cb_relieve.observe(_relieve_cambia, names="value"); _relieve_cambia(None)
    # ---- fuente de la geología: planos del SGN (descarga automática) o una capa propia (GeoPackage, Shapefile en .zip, GeoJSON) ----
    tb_fuente = W.ToggleButtons(options=[("Planos del SGN (automático)", "sgn"), ("Mi capa geológica", "propia")], description="Geología",
                                style={"description_width": "110px", "button_width": "230px"})
    t_capa = W.Text(value="", continuous_update=False, description="Ruta o enlace", placeholder="vacío = tu capa fija de Drive (geologia.gpkg) · o una ruta / enlace de Drive / la que subas",
                    layout=W.Layout(width="620px"), style={"description_width": "110px"})
    up_capa = W.FileUpload(accept=".gpkg,.geojson,.json,.zip", multiple=False, description="Subir capa")
    html_capa = W.HTML()
    caja_capa = W.VBox([W.HTML("<span style='font:12px sans-serif;color:#555'>Por defecto usa tu capa fija de Google Drive (geologia.gpkg): se baja sola la primera vez. "
                               "Para usar otra, pega su ruta o enlace de Drive, o súbela aquí. Formatos: GeoPackage, GeoJSON o Shapefile en .zip. "
                               "La simbología sale del campo de código (SIGLAS) y la leyenda de la descripción (DLO).</span>"),
                        t_capa, up_capa, html_capa])

    def ruta_capa():
        """Ruta de la capa propia: la escrita (ruta o enlace de Drive), la subida o, si no hay ninguna, la capa fija de Drive
        (y si falla la descarga, geologia.gpkg en el Drive montado). Si es .zip, lo descomprime."""
        import glob, zipfile, capa_propia as cp_
        r = t_capa.value.strip() or estado.get("capa_subida")
        if r and not os.path.exists(r) and cp_.id_drive(r): r = cp_.bajar_drive(r)          # enlace de Drive pegado
        if not r: r = cp_.bajar_drive(cp_.ENLACE_DRIVE)                                        # la capa fija de Drive
        if not r:
            for pat in ("/content/drive/MyDrive/geologia.gpkg", "/content/drive/MyDrive/*/geologia.gpkg", "/content/drive/MyDrive/*/*/geologia.gpkg"):
                hall = sorted(glob.glob(pat))
                if hall: r = hall[0]; break
        if r and r.lower().endswith(".zip") and os.path.exists(r):
            dest = os.path.splitext(r)[0] + "_zip"; zipfile.ZipFile(r).extractall(dest)
            hall = sorted(glob.glob(os.path.join(dest, "**", "*.gpkg"), recursive=True) + glob.glob(os.path.join(dest, "**", "*.shp"), recursive=True))
            r = hall[0] if hall else None
        return r

    def info_capa(_=None):
        html_capa.value = "<span style='font:12px sans-serif;color:#555'>Buscando la capa (la primera vez se baja de Google Drive)…</span>"
        with out: r = ruta_capa()
        if not r: html_capa.value = "<span style='font:12px sans-serif;color:#a60'>No pude bajar la capa de Drive: revisa que esté compartida con «cualquiera con el enlace», monta Drive o súbela aquí.</span>"; return
        if not os.path.exists(r): html_capa.value = f"<span style='font:12px sans-serif;color:#b00'>No encuentro «{r}».</span>"; return
        try:
            import pyogrio, capa_propia as cp_
            lay = (cp_.capas(r) or [None])[0]; i = pyogrio.read_info(r, layer=lay); campos = list(i["fields"])
            fc, fd = cp_._campo(campos, cp_.CAMPOS_CODIGO), cp_._campo(campos, cp_.CAMPOS_DESC)
            html_capa.value = (f"<span style='font:12px sans-serif;color:#2a7'>Capa lista: <b>{os.path.basename(r)}</b> [{lay}] · {i['features']} polígonos · {i['crs']} · "
                               f"código: <b>{fc or '—'}</b> · descripción: <b>{fd or '—'}</b></span>")
        except Exception as e: html_capa.value = f"<span style='font:12px sans-serif;color:#b00'>No pude leer la capa: {repr(e)[:160]}</span>"

    def subir_capa(_):
        v = up_capa.value
        archivos = list(v.values()) if isinstance(v, dict) else list(v)               # ipywidgets 7 (dict) u 8 (tupla)
        if not archivos: return
        a = archivos[-1]; nombre = a.get("name") or (list(v.keys())[-1] if isinstance(v, dict) else "capa.gpkg")
        os.makedirs("capas_propias", exist_ok=True); dest = os.path.join("capas_propias", os.path.basename(nombre))
        open(dest, "wb").write(bytes(a["content"])); estado["capa_subida"] = os.path.abspath(dest); t_capa.value = ""; info_capa()
    up_capa.observe(subir_capa, names="value"); t_capa.observe(info_capa, names="value")

    dd_fondo = W.Dropdown(options=list(FONDOS), value="blanco", description="Fondo (solo 3D)", layout=W.Layout(width="420px"), style={"description_width": "110px"})
    b_gen = W.Button(description="Generar mapa", button_style="primary", icon="map", layout=W.Layout(width="200px"))
    barra = W.FloatProgress(value=0, min=0, max=1, description="Progreso", bar_style="info", layout=W.Layout(width="520px"), style={"description_width": "110px"})
    etq = W.HTML("<span style='font:12px sans-serif;color:#555'>En espera</span>")
    def prog(f, t=""):
        barra.value = max(0.0, min(1.0, f)); etq.value = f"<span style='font:12px sans-serif;color:#333'><b>{int(barra.value * 100)} %</b> · {t}</span>"
    out = W.Output()
    hist = W.Dropdown(options=[], description="Ya generados", layout=W.Layout(width="520px"), style={"description_width": "110px"})
    b_redesc = W.Button(description="Descargar", icon="download", layout=W.Layout(width="130px"))

    def cambia_tipo(_):
        es_plano = tb_tipo.value in ("plano", "capacidad")
        if es_plano: dd_cal.options = list(CALIDAD_PLANO); dd_cal.value = "buena (200 dpi)"
        else: dd_cal.options = list(CALIDAD_3D); dd_cal.value = "borrador (1200 px, 8 muestras)"
        cb_construida.layout.display = "" if es_plano else "none"                     # la huella de edificios solo existe en los mapas planos
        dd_fondo.layout.display = "none" if es_plano else ""
        relieve_caja.layout.display = "" if tb_tipo.value == "capacidad" else "none"
        es_geo = tb_tipo.value in ("plano", "3d")                                      # la capa propia solo sirve para los mapas geológicos
        tb_fuente.layout.display = "" if es_geo else "none"
        caja_capa.layout.display = "" if es_geo and tb_fuente.value == "propia" else "none"
        t_sub.value = {"plano": "Mapa geológico", "capacidad": "Capacidad productiva de los suelos", "3d": "Mapa geológico", "capacidad3d": "Capacidad productiva de los suelos"}[tb_tipo.value]
        capas_lbl.value = ("<span style='font:12px sans-serif;color:#555'>Capas opcionales (se activan y desactivan; GeoNames / OpenStreetMap / Overture Maps / municipios del IGN)"
                           + (" · «Huella construida» dibuja los edificios sobre el mapa (es independiente del gráfico de huella por clase):" if tb_tipo.value == "capacidad" else (" · en el 3D se dibujan sobre el relieve:" if not es_plano else ":")) + "</span>")
    tb_tipo.observe(cambia_tipo, names="value")
    def cambia_fuente(_):
        cambia_tipo(None)
        if tb_fuente.value == "propia": info_capa()
    tb_fuente.observe(cambia_fuente, names="value"); cambia_tipo(None)

    def descargar(arch):
        try:
            from google.colab import files
            for a in arch:
                if os.path.exists(a): files.download(a)
        except ImportError: print("(fuera de Colab: los archivos quedan en", os.path.abspath(carpeta), ")")

    def refrescar_hist():
        arch = sorted(f for f in os.listdir(carpeta) if f.endswith((".png", ".jpg")) and not f.startswith("_")) if os.path.isdir(carpeta) else []   # sin la vista previa interna
        hist.options = arch

    def generar(_):
        b_gen.disabled = True; barra.bar_style = "info"; prog(0.0, "Iniciando…")
        with out:
            clear_output(); prov, tipo, cal = dd_prov.value, tb_tipo.value, dd_cal.value; t0 = time.time()
            try:
                actualiza_gpu(redetectar=True)                                  # vuelve a mirar la GPU por si cambió la sesión
                capa = None
                if tipo in ("plano", "3d") and tb_fuente.value == "propia":
                    capa = ruta_capa()
                    if not capa or not os.path.exists(capa): raise SystemExit("Elegiste «Mi capa geológica» pero no encuentro la capa: escribe su ruta, súbela o monta Drive.")
                    print("Capa geológica propia:", capa)
                if tipo in ("plano", "3d") and capa is None:                     # baja antes el plano del SGN: si su servidor falla, avisa sin esperar a Blender
                    import sgn_geologia as sg_, mapa_geologia as mg_
                    prog(0.02, "Descargando el plano del SGN…")
                    _partes = mg_.partes_de(prov); sg_.descargar_plano(_partes[0], "datos_sgn")
                    for _p in _partes[1:]:                                       # el plano del DN es un extra: si falla, se sigue sin él
                        try: sg_.descargar_plano(_p, "datos_sgn", intentos=2)
                        except SystemExit: print(f"  (no pude bajar el plano de {_p}; el mapa seguirá sin él)")
                if tipo in ("3d", "capacidad3d") and estado["blender"] is None:
                    print("Instalando Blender (una sola vez por sesión, ≈1 min)…"); estado["blender"] = instalar_blender()
                nom_tipo = dict(plano="plano", capacidad="capacidad productiva", capacidad3d="capacidad productiva 3D").get(tipo, "3D"); print(f"Generando {prov} ({nom_tipo}, {cal})…")
                arch = generar_una(prov, tipo, cal, valores(), progreso=prog, titulo=t_tit.value.strip() or None, subtitulo=t_sub.value, subtitulo2=("" if cb_sub2.value else (t_sub2.value or None)), blender=estado["blender"], gpu=bool(cb_gpu.value and estado["gpu"]), carpeta=carpeta,
                                    pueblos=(6 if cb_pueblos.value else 0), picos=(4 if cb_picos.value else 0), montanas=(3 if cb_montanas.value else 0), rios=cb_rios.value, construida=cb_construida.value, fondo=dd_fondo.value,
                                    relieve=cb_relieve.value, transparencia=sl_transp.value, exageracion=sl_exag.value, huella=cb_huella.value, capa=capa, municipios=cb_municipios.value,
                                    tam_rotulos=dict(pueblos=sl_tp.value / 100, picos=sl_tk.value / 100, montanas=sl_tm.value / 100, municipios=sl_tu.value / 100))
                from PIL import Image
                im = Image.open(arch[0]); im.thumbnail((1200, 1500)); vp = os.path.join(carpeta, "_vista.jpg"); im.convert("RGB").save(vp, quality=90); display(IPImage(vp))
                print(f"Listo en {(time.time() - t0) / 60:.1f} min: {', '.join(os.path.basename(a) for a in arch)}")
                refrescar_hist(); barra.bar_style = "success"; prog(1.0, f"Listo en {(time.time() - t0) / 60:.1f} min")
                if cb_desc.value: descargar(arch)
            except BaseException as e:
                if isinstance(e, KeyboardInterrupt): raise
                barra.bar_style = "danger"; etq.value = "<span style='font:12px sans-serif;color:#b00'>Falló (ver detalle abajo)</span>"
                if isinstance(e, SystemExit):                                   # error previsto (servidor caído, archivo que falta…): solo el mensaje, sin traceback
                    print("No se pudo generar el mapa.\n" + str(e.code if e.code is not None else e))
                else:
                    print("Falló:", repr(e)[:300]); traceback.print_exc()
        b_gen.disabled = False
    b_gen.on_click(generar)

    def redescargar(_):
        with out:
            if hist.value:
                base = os.path.join(carpeta, hist.value); arch = [base] + ([base.replace(".png", ".gpkg")] if base.endswith(".png") else [])
                descargar(arch)
    b_redesc.on_click(redescargar); refrescar_hist()
    panel_gen = W.VBox([W.HTML("<h3>Generar un mapa</h3><div style='font:12px sans-serif;color:#555'>Elige provincia, tipo y calidad y pulsa <b>Generar mapa</b>. Puedes cambiar de provincia y repetir tantas veces como quieras.</div>"),
                        dd_prov, tb_tipo, tb_fuente, caja_capa, dd_cal, t_tit, t_sub, W.HBox([t_sub2, cb_sub2]), W.HBox([cb_gpu, cb_desc]), html_gpu,
                        capas_lbl, capas_fila, tam_lbl, tam_fila, relieve_caja, dd_fondo,
                        b_gen, barra, etq, out, W.HBox([hist, b_redesc])])
    tabs = W.Tab(children=[panel_gen, panel_cred]); tabs.set_title(0, "Generar"); tabs.set_title(1, "Créditos")
    display(tabs); return dict(titulo=t_tit, subtitulo=t_sub, subtitulo2=t_sub2, provincia=dd_prov, tipo=tb_tipo, calidad=dd_cal, creditos=cw, generar=generar, panel=tabs)
