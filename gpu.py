"""GPU opcional para el cálculo de rejillas (relieve sombreado). Con GPU NVIDIA y CuPy se calcula allí; si no hay GPU, no está CuPy o
falla algo, todo sigue en NumPy (CPU) sin cambiar el resultado. El render 3D usa la GPU por su cuenta (Blender Cycles: OptiX/CUDA, ver render_bl.py)."""
import subprocess, sys
import numpy as np

_cache = {}


def _nvidia(args):
    try:
        r = subprocess.run(["nvidia-smi"] + args, capture_output=True, text=True, timeout=20)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def nombre_gpu():
    """Nombre de la GPU NVIDIA (p. ej. «Tesla T4») o None si no hay."""
    if "nombre" not in _cache:
        _cache["nombre"] = (_nvidia(["--query-gpu=name", "--format=csv,noheader"]).splitlines() or [None])[0] or None
    return _cache["nombre"]


def hay_gpu():
    return nombre_gpu() is not None


def _importar_cupy(instalar):
    try:
        import cupy as cp
        cp.zeros(1) + 1                                                   # comprueba que el dispositivo responde
        return cp
    except Exception:
        if not instalar: return None
    print("  GPU: instalando CuPy (una sola vez por sesión)…")
    for paquete in ("cupy-cuda12x", "cupy-cuda11x"):
        if subprocess.run([sys.executable, "-m", "pip", "install", "-q", paquete], capture_output=True).returncode == 0:
            try:
                import importlib; importlib.invalidate_caches()
                import cupy as cp; cp.zeros(1) + 1; return cp
            except Exception: pass
    return None


def modulo(usar=True):
    """(xp, descripcion): CuPy si `usar` y hay GPU con CuPy funcionando; si no, NumPy."""
    if not usar or not hay_gpu(): return np, "CPU"
    if "cupy" not in _cache: _cache["cupy"] = _importar_cupy(True)
    cp = _cache["cupy"]
    return (cp, f"GPU {nombre_gpu()} (CuPy)") if cp is not None else (np, "CPU (CuPy no disponible)")


def a_numpy(x):
    return x.get() if hasattr(x, "get") else np.asarray(x)
