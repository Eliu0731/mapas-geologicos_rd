"""MDT (modelo digital del terreno) de los mapas: SRTM / Terrarium de AWS Terrain Tiles (~19 m por píxel a zoom 13 en RD).
Se baja por teselas PNG públicas (sin cuentas) y se usa tanto para el 3D (Blender) como para el relieve sombreado del mapa plano."""
import io, math, os, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np, httpx
from PIL import Image

NOMBRE = "SRTM / Terrarium (AWS Terrain Tiles, ~19 m)"      # para los créditos
ZOOM = 13


def terrarium(bb, z=ZOOM, carpeta=None):
    """Mosaico de teselas AWS Terrarium (SRTM) que cubre bb=(lon0, lat0, lon1, lat1).
    Devuelve (array de alturas en m, transform en Web Mercator EPSG:3857). Con `carpeta`, guarda las teselas para no bajarlas otra vez."""
    from rasterio.transform import from_origin
    n = 2 ** z; tx = lambda lo: (lo + 180) / 360 * n; ty = lambda la: (1 - math.asinh(math.tan(math.radians(la))) / math.pi) / 2 * n
    x0, x1 = int(tx(bb[0])) - 1, int(tx(bb[2])) + 1; y0, y1 = int(ty(bb[3])) - 1, int(ty(bb[1])) + 1
    mos = np.zeros(((y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256), np.float32)
    if carpeta: os.makedirs(carpeta, exist_ok=True)

    def pedir(xy):
        x, y = xy; f = os.path.join(carpeta, f"{z}_{x}_{y}.png") if carpeta else None
        if f and os.path.exists(f):
            datos = open(f, "rb").read()
        else:
            url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"; err = None; datos = None
            for k in range(5):
                try:
                    r = httpx.get(url, timeout=60, follow_redirects=True); r.raise_for_status(); datos = r.content; break
                except Exception as e:
                    err = e; time.sleep(1 + k)
            if datos is None: raise err
            if f: open(f, "wb").write(datos)
        a = np.asarray(Image.open(io.BytesIO(datos)).convert("RGB"), np.float32)
        return x, y, a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768
    with ThreadPoolExecutor(8) as ex:
        for x, y, a in ex.map(pedir, [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]):
            mos[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = a
    c = 2 * math.pi * 6378137.0; res = c / (256 * n)
    return mos, from_origin(x0 * 256 * res - c / 2, c / 2 - y0 * 256 * res, res, res)
