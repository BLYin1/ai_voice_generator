# IndexTTS 本机音频驱动接口

启动工作台后可从 Windows 上的程序访问 `http://127.0.0.1:7860`。CPU 模式默认使用 7861。端口被占用时请以启动器显示的本机地址为准，并相应修改下面的 `base`。请求使用 JSON，音频采用 Base64 编码。文件最大 16 MB，示范最长 120 秒。使用本机 SenseVoice 识别、IndexTTS 合成和本地韵律处理，无需云端密钥。网页和脚本调用同一套接口。

## 由示范音频直接生成新录音

下面的 Python 示例无需输入文字。在示范文件所在的目录中运行，或将文件路径改为你的示范音频。它会新建项目，并把生成的 WAV 另存到当前目录。

```python
import base64
import json
import time
import urllib.request
from pathlib import Path

base = "http://127.0.0.1:7860/api"
client = urllib.request.build_opener(urllib.request.ProxyHandler({}))

def request(route, payload=None):
    body = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(base + route, body, {"Content-Type": "application/json"})
    with client.open(req, timeout=300) as response:
        return json.load(response)

def audio(filename):
    path = Path(filename)
    return {"kind": "upload", "name": path.name,
            "data": base64.b64encode(path.read_bytes()).decode("ascii")}

guide = audio("示范.wav")
job = request("/jobs", {
    "action": "imitate",
    "model": "IndexTTS-2.5-8bit",
    "reference": {"kind": "sample", "id": "girl"},
    "recording": guide,
    "resident": False,
})
route = "/jobs/" + job["id"]
while True:
    result = request(route)
    if result["status"] not in ("running", "stopping"):
        break
    time.sleep(1)
if result["status"] != "done" or not result["editable"]:
    raise RuntimeError(result.get("postError") or result["lines"][-3:])
with client.open(base + route + "/file", timeout=120) as response:
    Path(job["id"] + ".wav").write_bytes(response.read())
project = request(route + "/timing")
print(project["text"], project["notes"])
```

- `reference` 负责音色。可以用内置录音（sample 的 id 可选 girl、friend、voice01）、`{"kind":"cache","id":"预制音色编号"}` 或 `audio("音色样本.wav")`。
- `recording` 负责内容和读法。即使同时附带 `text` 也会从实际音频识别内容。本模式不叠加其他情绪音频或句尾预设。
- `GET /api/options` 提供模型和内置音色，`GET /api/projects` 提供历史项目。
- 生成完成后，`/file` 是 WAV，`/mp3` 是 MP3，`/original` 是套用读法前的目标声音。

在默认语速和默认模型时长倍率下，`imitate` 会先按示范语速小幅调整 IndexTTS 2.5 的声学生成时长，再逐字处理。短促的字或缺少稳定音高的字可能无法复现示范的全部时长。手动指定的时长仍按编辑值导出。

## 对已有合成项目套用示范

沿用上面的函数和变量。`route` 也可以指向其他已有项目。以下代码只分析与试听，不覆盖已保存的结果。

```python
project = request(route + "/timing")
draft = request(route + "/guide", {
    "revision": project["revision"],
    "source": "upload",
    "recording": guide,
    "strength": 85,
    "rhythm": True,
})
print(draft["count"], draft["guide"]["mapping"])
if draft["applied"]:
    edit = {k: draft[k] for k in ("revision", "values", "expressions", "guide")}
    edit["cuts"] = project["cuts"]
    preview = dict(edit, index=1, endIndex=len(edit["values"])-2)
    req = urllib.request.Request(base+route+"/preview", json.dumps(preview).encode(),
                                 {"Content-Type": "application/json"})
    with client.open(req, timeout=300) as response:
        Path("跟读试听.wav").write_bytes(response.read())
    # 确认满意后才启用下一行。它会更新该项目的 WAV、MP3 和编辑数据。
    # saved = request(route + "/timing", edit)
```

| 字段 | 用法 |
| --- | --- |
| `source` | `upload` 使用示范，`reference` 读取项目的原音色录音，`current` 复用最近保存的曲线 |
| `apply` | 默认 true。false 只测量，不修改读法 |
| `lo` 和 `hi` | 字词范围，从 0 开始，包含 lo，不包含 hi。省略时对应全文 |
| `strength` | 跟随程度，整数 1 至 100，默认 85。即使设为 100，自动跟读也会保护短字，限制过度变调和拉伸 |
| `rhythm` | true 同步时长、停顿和强弱，false 仅改语调 |
| `guide.rows` | 每个示范字的实测 track 为字内毫秒和 Hz，points 为拟合后的时间百分比和相对半音数 |
| `guide.mapping` | 各目标字对应的示范字下标，−1 表示没对齐 |
| `expressions` | 字词使用奇数编号 1、3、5 等。tone.bends 是各段独立的速度参数，−100 至 100。tone.offset 是整体移调，tone.punch 是发力百分比 |

示范与项目差异过大时，新的上传会返回 `applied=false`。检查录音和选区后再试。无稳定基频的片段可能仅调整时长和强弱。版本发生冲突时重新读取项目，勿直接覆盖另一窗口的修改。
