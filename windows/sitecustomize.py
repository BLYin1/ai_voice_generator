"""Load the selected MLX runtime before importing the Windows extensions."""
import os
import sys
from pathlib import Path

runtime = Path(sys.executable).resolve().parent
backend = runtime / ("cuda" if os.environ.get("AVG_BACKEND") == "cuda" else "cpu")
sys.path.insert(0, str(backend))
paths = [backend / "mlx", *sorted((backend/"nvidia").glob("*/bin")),
         runtime/"packages"/"torch"/"lib"]
paths = [str(p) for p in paths if p.is_dir()]
dll_cookies = [os.add_dll_directory(p) for p in paths]
os.environ["PATH"] = os.pathsep.join([*paths, os.environ.get("PATH","")])
os.environ.update(PYTHONUTF8="1", PYTHONNOUSERSITE="1", PYTHONUNBUFFERED="1",
                  OMP_NUM_THREADS="4", OPENBLAS_NUM_THREADS="4",
                  HF_HUB_DISABLE_TELEMETRY="1", TOKENIZERS_PARALLELISM="false")
