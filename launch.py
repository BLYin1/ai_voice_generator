"""Local-only Windows launcher for solar2ain/mlx-indextts."""
from pathlib import Path
import json, os, sys, threading, urllib.request, webbrowser

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
cpu = '--cpu' in sys.argv or os.environ.get('AVG_BACKEND','cpu') == 'cpu'
headless = '--no-browser' in sys.argv or os.environ.get("INDEXTTS_NO_BROWSER") == "1"
dirs = [ROOT / 'app']
os.environ['AVG_BACKEND'] = 'cpu' if cpu else 'cuda'
sys.path[:0] = list(map(str, dirs))
os.environ.update(
    PYTHONUTF8='1', PYTHONUNBUFFERED='1', PYTHONPATH=os.pathsep.join(map(str, dirs)),
    INDEXTTS_HF_CACHE=str(ROOT / 'models' / 'hf_cache'),
    HF_HOME=str(ROOT / '.hf'), HF_HUB_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1',
    NUMBA_CACHE_DIR=str(ROOT / '.install' / 'numba'), TOKENIZERS_PARALLELISM='false',
    MLX_INDEXTTS_TORCH_THREADS='4', MLX_INDEXTTS_MEMORY_LIMIT_GB='5.8',
    MLX_INDEXTTS_CACHE_LIMIT_GB='0.35', OMP_NUM_THREADS='4', OPENBLAS_NUM_THREADS='4',
)
from mlx_indextts.webui import LocalServer, WebUI

def main():
    for d in ('outputs','ref_audios'):
        (ROOT/d).mkdir(exist_ok=True)
    app = WebUI(ROOT / 'models', ROOT / 'outputs', ROOT / 'ref_audios')
    if not app.models:
        raise SystemExit('没有找到转换后的模型。请检查 models 文件夹。')
    port = 7861 if cpu else 7860
    url = 'http://127.0.0.1:' + str(port)
    LocalServer.allow_reuse_address = False
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with op.open(url + '/api/options', timeout=2) as response:
            existing = Path(json.load(response)['modelsDir']) == ROOT / 'models'
    except (OSError, ValueError, KeyError, TypeError):
        existing = False
    if existing:
        print(url)
        if not headless:
            webbrowser.open(url)
        return
    try:
        server = LocalServer(port, app)
    except OSError:
        server = LocalServer(0, app)
        url = 'http://127.0.0.1:' + str(server.server_port)
    url = 'http://127.0.0.1:' + str(server.server_port)
    with server:
        print('MLX IndexTTS 2.5  |  Windows  |  ' + ('CPU' if cpu else 'NVIDIA CUDA'))
        print(url)
        print('此窗口需要保持打开。按 Ctrl+C 可以退出。')
        print('首次合成可能需要几分钟。生成结果位于',ROOT / 'outputs')
        if not headless:
            threading.Timer(0.8,webbrowser.open,args=[url]).start()
        def wait_for_stop():
            import time
            request = ROOT / ('stop-' + str(os.getpid()) + '.request')
            while True:
                time.sleep(.25)
                if request.exists():
                    request.unlink(missing_ok=True)
                    server.shutdown()
                    return
        threading.Thread(target=wait_for_stop,daemon=True).start()
        try:
            server.serve_forever(poll_interval=0.2)
        except KeyboardInterrupt:
            pass
        finally:
            from mlx_indextts.webui import stop_process
            with app.lock:
                for job in app.jobs.values():
                    if job.process is not None and job.process is not app.resident:
                        stop_process(job.process)
                app.stop_resident()

if __name__=='__main__':
    main()

