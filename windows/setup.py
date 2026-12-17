"""Verified, restartable installation for the embedded Windows runtime."""
import concurrent.futures
import hashlib
import http.client
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
WIN = ROOT / "windows"
RUNTIME = ROOT / "runtime"
CACHE = ROOT / "downloads"
MODELS = ROOT / "models"
VOICE = MODELS / "IndexTTS-2.5-8bit"
SOURCE = MODELS / "IndexTTS-2.5-source"
BLOCK = 1024 * 1024
MARKS = RUNTIME / "installed"


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def valid(file, item):
    return file.is_file() and file.stat().st_size == item["size"] and digest(file) == item["sha256"]


def fetch(item, dest):
    if valid(dest, item):
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    urls = item.get("urls")
    if not urls:
        url = item["url"]
        urls = [url, url.replace("files.pythonhosted.org", "pypi.tuna.tsinghua.edu.cn"),
                url.replace("files.pythonhosted.org", "mirrors.aliyun.com/pypi")]
    # Respect proxy settings first. Retry directly for stale desktop proxies.
    sources = [(urllib.request.build_opener(), u) for u in urls]
    if urllib.request.getproxies():
        direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        sources += [(direct, u) for u in urls]
    last = ""
    for attempt in range(2):
        for opener, url in sources:
            try:
                if part.exists() and part.stat().st_size >= item["size"]:
                    if valid(part, item):
                        part.replace(dest)
                        return dest
                    part.unlink()
                offset = part.stat().st_size if part.exists() else 0
                headers = {"User-Agent": "Mozilla/5.0 AI-Voice-Generator/1.0", "Accept-Encoding":"identity"}
                if offset:
                    headers["Range"] = f"bytes={offset}-"
                with opener.open(urllib.request.Request(url, headers=headers), timeout=40) as resp:
                    if offset and resp.status != 206:
                        offset = 0
                    if resp.status == 206 and not resp.headers.get("Content-Range","").startswith(f"bytes {offset}-"):
                        raise ValueError("服务器返回了不同的文件区间")
                    tick = time.monotonic()
                    with part.open("ab" if offset else "wb") as stream:
                        while data := resp.read(256*1024):
                            stream.write(data)
                            if stream.tell() > item["size"]:
                                raise ValueError("下载大小不符")
                            if time.monotonic()-tick > 7:
                                print(f"{dest.name}  {stream.tell()/item['size']:.1%}")
                                tick = time.monotonic()
                if valid(part, item):
                    part.replace(dest)
                    return dest
                last = "校验失败"
                if part.stat().st_size >= item["size"]:
                    part.unlink()
            except (OSError, ValueError, EOFError, http.client.HTTPException) as e:
                last = str(e)
        time.sleep(1)
    raise RuntimeError(f"{dest.name} 下载未完成，请检查网络或把完整文件放到 {dest} 后重试。{last}")


def safe(root, name):
    if "\\" in name or ":" in name or ".." in PurePosixPath(name).parts:
        raise ValueError("不安全的压缩包路径")
    result = (root/name).resolve()
    if not result.is_relative_to(root.resolve()):
        raise ValueError("压缩包路径超出目录")
    return result


def save_file(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with source, target.open("wb") as dst:
        shutil.copyfileobj(source, dst, BLOCK)


def unpack(pkg, folder):
    """Install only locked wheel contents or the three pure-Python source trees."""
    if pkg.name.endswith(".whl"):
        with zipfile.ZipFile(pkg) as z:
            for f in z.infolist():
                name = f.filename
                if f.is_dir():
                    continue
                if name.split("/")[0].endswith(".data"):
                    parts = name.split("/",2)
                    if len(parts)!=3 or parts[1] not in ("purelib","platlib"):
                        continue
                    name = parts[2]
                if name.startswith("imageio_ffmpeg/binaries/ffmpeg-") and name.endswith(".exe"):
                    target = ROOT/".install/ffmpeg/ffmpeg.exe"
                else:
                    target = safe(folder,name)
                save_file(z.open(f),target)
        return
    prefixes = {"jieba": "jieba/", "antlr4-python3-runtime": "src/antlr4/",
                "unidic-lite": "unidic_lite/"}
    prefix = next(v for k,v in prefixes.items() if pkg.name.startswith(k+"-"))
    count = 0
    with tarfile.open(pkg, "r:gz") as archive:
        for entry in archive:
            if not entry.isfile():
                continue
            name = entry.name.partition("/")[2]
            if name.startswith(prefix):
                save_file(archive.extractfile(entry),safe(folder,name.removeprefix("src/")))
                count += 1
            elif name.upper().startswith(("LICENSE","COPYING","NOTICE")):
                save_file(archive.extractfile(entry),safe(folder,"_licenses/"+pkg.name+"/"+name))
    if not count:
        raise ValueError("缺少运行文件 " + pkg.name)


def packages(cuda):
    all_items = json.loads((WIN/"packages.json").read_text("utf-8"))
    tasks = []
    for p in all_items:
        name = p["name"]
        mode = ("cuda" if name.startswith("nvidia-") or name=="mlx-cuda-12"
                else "cpu" if name=="mlx-cpu" else "packages")
        if mode=="cuda" and not cuda:
            continue
        for target in (["cpu","cuda"] if name=="mlx" and cuda else ["cpu"] if name=="mlx" else [mode]):
            mark = MARKS/target/(p["sha256"]+".ok")
            if not mark.exists():
                tasks.append((p,target,mark))
    def prepare(p):
        return fetch(p,CACHE/p["filename"])
    unique = {p["name"]:p for p,_,_ in tasks}
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        jobs = {k:pool.submit(prepare,p) for k,p in unique.items()}
        for i,(p,target,mark) in enumerate(tasks):
            print(f"运行组件 {i+1}/{len(tasks)}  {p['name']}")
            unpack(jobs[p["name"]].result(),RUNTIME/target)
            mark.parent.mkdir(exist_ok=True,parents=True)
            mark.touch()


def model_ready():
    return all((VOICE/f).is_file() for f in ["config.json","model_manifest.json",
                 "gpt.safetensors","codec.safetensors","s2mel.safetensors","bigvgan.safetensors",
                 "wav2vec2bert_stats.pt","feat1.pt","feat2.pt","multilingual_zh_ja_yue_char_del.tiktoken"])


def assets():
    ready = model_ready()
    records = json.loads((WIN/"assets.json").read_text("utf-8"))
    records = [r for r in records if not (ready and ("-source/" in r["path"] or "/nvidia/" in r["path"]))]
    samples_available = True
    for i,r in enumerate(records):
        target = safe(ROOT,r["path"])
        print(f"资源 {i+1}/{len(records)}  {target.name}")
        if r["path"].startswith("app/"):
            if not samples_available and not valid(target,r):
                continue
            try:
                fetch(r,target)
            except RuntimeError:
                samples_available = False
                print("上游示例暂不可用。仍可上传自己的授权录音。")
        else:
            fetch(r,target)
    if not ready:
        print("正在本地转换 IndexTTS 2.5 为 8 位模型，可能需要几分钟。")
        env = dict(os.environ, AVG_BACKEND="cpu", INDEXTTS_HF_CACHE=str(MODELS/"hf_cache"),
                   HF_HUB_OFFLINE="1", HF_HOME=str(ROOT/".hf"))
        subprocess.run([sys.executable,"-B","-X","utf8","-u","-m","mlx_indextts.cli","convert",
                        "--model-dir",str(SOURCE),"-o",str(VOICE),"--quantize","8","--dtype","float16"],
                       env=env,check=True,cwd=ROOT)
    if not model_ready():
        raise RuntimeError("模型转换未完成，请检查磁盘空间。")


def main():
    os.chdir(ROOT)
    cuda = "--cuda" in sys.argv
    print("准备 Windows 运行环境，已下载的文件会自动复用。")
    packages(cuda)
    assets()
    if not (ROOT/".install/ffmpeg/ffmpeg.exe").is_file():
        raise RuntimeError("未找到 FFmpeg，请重新安装运行组件。")
    print("下载和模型校验完成。")


if __name__ == "__main__":
    main()
