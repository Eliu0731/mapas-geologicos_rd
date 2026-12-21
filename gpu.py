"""GPU opcional para el cálculo de rejillas (relieve sombreado). Con GPU NVIDIA y CuPy se calcula allí; si no hay GPU, no está CuPy o
falla algo, todo sigue en NumPy (CPU) sin cambiar el resultado. El render 3D usa la GPU por su cuenta (Blender Cycles: OptiX/CUDA, ver render_bl.py)."""
import subprocess, sys
import numpy as np

_cache = {}


def _nvidia_smi():
    """Ruta de nvidia-smi (en Colab puede no estar en el PATH del kernel), o None."""
    import os, shutil
    for c in (shutil.which("nvidia-smi"), "/usr/bin/nvidia-smi", "/opt/bin/nvidia-smi", "/usr/local/nvidia/bin/nvidia-smi", "/usr/lib/wsl/lib/nvidia-smi"):
        if c and os.path.exists(c): return c
    return None


def _nvidia(args):
    try:
        r = subprocess.run([_nvidia_smi() or "nvidia-smi"] + args, capture_output=True, text=True, timeout=20)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def _detectar():
    """Busca la GPU de varias formas: nvidia-smi (nombre o -L), el controlador de NVIDIA y, si hace falta, torch."""
    import os, glob
    lin = _nvidia(["--query-gpu=name", "--format=csv,noheader"]).splitlines()
    if lin and lin[0].strip(): return lin[0].strip()
    lin = _nvidia(["-L"]).splitlines()                                    # «GPU 0: Tesla T4 (UUID: …)»
    if lin and ":" in lin[0]: return lin[0].split(":", 1)[1].split("(UUID")[0].strip() or None
    try:                                                                  # controlador cargado aunque nvidia-smi no responda
        for f in glob.glob("/proc/driver/nvidia/gpus/*/information"):
            for l in open(f):
                if l.startswith("Model:"): return l.split(":", 1)[1].strip()
    except Exception: pass
    if os.path.exists("/dev/nvidia0"):                                    # torch solo si de verdad hay un dispositivo NVIDIA (importarlo tarda)
        try:
            import torch
            if torch.cuda.is_available(): return torch.cuda.get_device_name(0)
        except Exception: pass
    return None


def nombre_gpu(redetectar=False):
    """Nombre de la GPU NVIDIA (p. ej. «Tesla T4») o None si no hay. Con redetectar=True vuelve a buscarla."""
    if redetectar or "nombre" not in _cache:
        _cache["nombre"] = _detectar()
    return _cache["nombre"]


def hay_gpu(redetectar=False):
    return nombre_gpu(redetectar) is not None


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
