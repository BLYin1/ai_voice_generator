"""Check actual backend execution in an isolated child process."""
import os
from pathlib import Path
import sys

home = Path(__file__).resolve().parents[1]
os.environ.update(INDEXTTS_HF_CACHE=str(home/"models"/"hf_cache"), HF_HUB_OFFLINE="1",
                  HF_HOME=str(home/".hf"), NUMBA_CACHE_DIR=str(home/"cache"/"numba"))
try:
    import mlx.core as mx
    import torch, torchaudio, parselmouth, soundfile, transformers
    from mlx_indextts.generate_v25 import IndexTTSv25
    from mlx_indextts.webui import WebUI
    from mlx_indextts.alignment import Recognizer
    from mlx_indextts.model_assets import local_model_asset
    mode = os.environ.get("AVG_BACKEND", "cpu")
    device = mx.gpu if mode == "cuda" else mx.cpu
    mx.set_default_device(device)
    a=mx.ones((32,32))
    if (a@a)[0,0].item()!=32:
        raise RuntimeError("MLX 计算测试失败")
    print("MLX",mx.default_device()," / Python",sys.version.split()[0])
    app = WebUI(home/"models",home/"outputs",home/"ref_audios")
    if not app.models or not (home/".install/ffmpeg/ffmpeg.exe").is_file():
        raise RuntimeError("缺少模型或 FFmpeg")
    for repo, name in [("facebook/w2v-bert-2.0","model.safetensors"),
                       ("funasr/campplus","campplus_cn_common.bin")]:
        if not local_model_asset(repo,name,None):
            raise RuntimeError("缺少 "+repo+"/"+name)
    Recognizer()
    print("环境检查完成  ·  "+", ".join(app.models))
except Exception as exc:
    print("环境检查失败",str(exc))
    raise
