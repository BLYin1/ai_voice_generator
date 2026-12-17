# AI Voice Generator · Windows 语音工作台

在 Windows 上用本地模型合成和编辑中文语音。可以输入文稿，也可以直接上传一段示范录音，由工作台识别内容和读法，再用你选择的目标音色合成。支持逐字调整、曲线试听和 WAV / MP3 导出。

**[下载 Windows x64 启动器 1.0.1](https://raw.githubusercontent.com/BLYin1/ai_voice_generator/main/dist/AI-Voice-Generator.exe)** · [SHA-256 校验文件](dist/AI-Voice-Generator.exe.sha256) · [本机 API](docs/API.zh-CN.md) · [模型许可](licenses/IndexTTS-2.5.txt)

> 首次运行需要联网。EXE 内含工作台、安装程序和三段示例录音，模型与依赖按所选模式下载，CPU 约 7.8 GB，NVIDIA 约 10.1 GB。安装完成后，常规合成、示范识别、编辑和导出可以离线使用。程序未做代码签名，请从本仓库下载并核对校验值。

**1.0.1 版**　默认音色精简为「温暖少女」「温暖闺蜜」「Voice 01」。三段录音随 EXE 提供，安装时无需另外下载音色、预制 NPZ 或旧版预设。已有安装请先退出，替换原目录中的 EXE 后重新打开。旧版多余示例不再显示，个人录音、项目和已保存的音色会保留。

## 第一次合成

1. 建立一个可写的短目录，例如 `C:\Voice`，把下载的 `AI-Voice-Generator.exe` 单独放进去。请勿直接从 ZIP、只读介质或系统程序目录运行。
2. 双击 EXE，选择 **CPU** 或 **NVIDIA · CUDA 12**。有合适的 NVIDIA 显卡时优先选后者。阅读许可，点击「启动」并确认。首次准备会下载和校验组件，在本机把 IndexTTS 2.5 转换为 8 位模型。请保持窗口打开。
3. 浏览器会自动进入本机工作台。选一个示例音色或上传有权使用的清晰单人录音，先用一句短文试听。经常使用的参考音色可以点击「预制此音色 NPZ」保存。
4. 生成后可在「逐字调节」中拖选字句、点字间圆点修改停顿、拖动语调曲线。导出 WAV 或 MP3，点击启动器的「输出目录」查看文件。
5. 先保存编辑并等待任务完成，再点「停止」或关闭启动器。只关闭浏览器会保留本机服务。

**用录音带动语气**　选好目标音色，点「上传音频合成」并选择示范录音，最长 120 秒、16 MB。已有项目可选「上传示范并套用」，核对参考音高、语速、重音与停顿后微调。内容相近时逐字对齐效果更好，噪声、多人说话或极端拉伸会降低准确度和自然度。

## 运行环境

| 项目 | 建议与边界 |
| --- | --- |
| 操作系统 | Windows 10 / 11 x64，使用桌面和现代浏览器，原生运行。未验证 Windows on ARM、32 位系统或服务器精简版。 |
| 系统组件 | .NET Framework 4.8，Microsoft Visual C++ 2015–2022 x64 运行库。通常无需管理员权限，补装系统运行库时可能需要。 |
| CPU | 建议较新的 AMD / Intel x64 处理器，支持 AVX2。无独立显卡时选 CPU，合成可能很慢，建议先试短句。 |
| GPU 加速 | 可选支持 CUDA 12 的 NVIDIA 显卡，建议 8 GB 或更多显存和近期驱动。CUDA 运行组件按需下载，无需手动配置 Toolkit。Intel / AMD 显卡请选择 CPU。 |
| 内存与磁盘 | 建议至少 16 GB 内存，模型转换和长文建议 32 GB。首次准备预留 30 GB 以上空间，推荐本地 NTFS 固态盘。 |
| 软件栈 | [嵌入式 Python 3.13.7 x64](https://docs.python.org/3.13/using/windows.html#the-embeddable-package)、MLX 0.32.5、PyTorch 2.10.0、ONNX Runtime、FFmpeg。使用独立目录，无需安装系统 Python、Git 或虚拟机。 |

实测环境为 Windows 11 x64、Ryzen 9 8940HX、16 GB 内存、RTX 5070 Laptop GPU。其他 Windows 版本与硬件配置是兼容性目标，尚未逐台验证。启动器会先检查所选计算设备，再打开工作台。

本机验证通过了 CPU 和 NVIDIA 实际合成、中文及空格路径下的模型转换与合成、端口冲突时自动换端口，以及 WAV 和 MP3 导出。一次 3.42 秒短句的 CPU 合成用时约 15 分钟，NVIDIA 合成用时约 58 秒。两次测试的参考输入和并行任务不同，以上数据仅用于估计等待时间。

## 换电脑或离线使用

程序将数据保存在 EXE 同级的 `VoiceData` 下。可以改变盘符、父文件夹或用户名。路径尽量短，尤其是嵌套较深的 Python 依赖。

```text
AI-Voice-Generator.exe
VoiceData/
  runtime/        独立 Python、共享组件和 CPU / CUDA 后端
  models/         模型、辅助权重与本机语音识别资源
  .install/       FFmpeg 等本机工具
  app/            工作台代码和上游示例
  downloads/      已校验的安装包缓存
  outputs/        项目、预制音色、参考片段和导出文件
  ref_audios/     自备参考录音
```

- **迁移**　退出启动器，把 EXE 和**整个** `VoiceData` 一起复制到新电脑的可写目录。请保留隐藏目录与子目录结构。若用移动硬盘中转，大于 4 GB 的压缩包需要 NTFS 或 exFAT 等支持大文件的文件系统。
- **离线**　在联网电脑上先完成需要的模式并试合成。NVIDIA 模式会同时准备 CPU 后端。只装过 CPU 的电脑首次切换 NVIDIA 仍需联网。模型与 Python 跟随目录迁移，系统驱动和运行库仍由目标 Windows 提供。
- **备份与隐私**　优先备份 `outputs` 和 `ref_audios`。首次准备会访问 Python、PyPI、GitHub、Hugging Face、ModelScope 或镜像站下载公开组件。常规推理和编辑在本机运行，服务仅绑定 `127.0.0.1`。请勿向公网转发端口或公开个人工作目录。
- **释放空间**　确认安装成功并退出程序后，可清理 `VoiceData\downloads` 中的下载缓存。保留 `runtime`、`models` 和 `.install`，以免影响离线使用。再次打开 EXE 会恢复内嵌应用代码，源码修改请在仓库中进行。

## 故障排查

| 现象 | 处理方法 |
| --- | --- |
| 窗口未打开、缺 DLL | 检查系统架构、[.NET Framework 4.8](https://dotnet.microsoft.com/download/dotnet-framework/net48) 和 [Visual C++ x64 运行库](https://aka.ms/vs/17/release/vc_redist.x64.exe)。请勿从第三方 DLL 站点复制系统文件。 |
| 下载中断或校验失败 | 查看窗口最后一条提示，确认空间和网络，再点启动。支持断点续传和 SHA-256 校验。可按 [依赖清单](windows/packages.json) 与 [资源清单](windows/assets.json) 获取缺失文件并放到提示的路径。示例音色无需联网获取。 |
| 显卡不可用或显存不足 | 更新 NVIDIA 驱动，关闭占用显存的软件，缩短文稿或切到 CPU。 |
| 页面没有打开 | 点击「打开工作台」或复制窗口显示的 URL。GPU 默认用 7860，CPU 默认用 7861。端口被占用会另选本机端口。 |
| 迁移后报错 | 确认目录复制完整，使用较短、可写的本地路径。需要重装时可先退出并重命名原 `VoiceData` 留作备份，全新准备后再迁回个人项目和录音。 |

已安装的目录可以在 PowerShell 中检查。检查结果写入 `VoiceData\check.log`。先退出当前启动器，检查 NVIDIA 时把参数改为 `'--check --cuda'`。

```powershell
Get-FileHash .\AI-Voice-Generator.exe -Algorithm SHA256
Start-Process .\AI-Voice-Generator.exe -ArgumentList '--check' -Wait -PassThru
Get-Content .\VoiceData\check.log -Encoding UTF8
```

## 从源码构建

在 Windows x64 上打开仓库根目录，使用 .NET Framework 自带的 C# 编译器和 PowerShell 构建。构建过程只打包应用代码、[校验过的三段示例](windows/samples.json)、下载清单和许可文件。输出位于 `dist`。

```powershell
powershell.exe -NoProfile -File .\windows\build.ps1
.\dist\AI-Voice-Generator.exe
```

- [Launcher.cs](windows/Launcher.cs) 管理准备、检查与停止服务。[setup.py](windows/setup.py) 校验并展开固定版本的依赖，在本机执行模型转换。[launch.py](launch.py) 设置模型路径和本机端口。
- [工作台源码](app/mlx_indextts) 包括合成、语音识别、参考读法迁移、逐字编辑和音频导出。[本机 API 示例](docs/API.zh-CN.md) 提供音频输入和项目编辑调用方法。
- 测试请使用装有上述依赖和 pytest 的 Python 3.13 开发环境，确保 `ffmpeg.exe` 在 PATH 中。下面示例使用已准备好的本地 FFmpeg。

```powershell
$env:PYTHONPATH = "$PWD\app"
$env:PATH = "$PWD\dist\VoiceData\.install\ffmpeg;$env:PATH"
python -m pytest -q tests
```

## 来源和使用授权

基于 [solar2ain/mlx-indextts](https://github.com/solar2ain/mlx-indextts) 和 [IndexTeam/IndexTTS-2.5](https://huggingface.co/IndexTeam/IndexTTS-2.5)。本项目新增代码适用 [Apache 2.0](LICENSE)，上游 MIT 许可保留在 [app/LICENSE](app/LICENSE)。模型、依赖和示例各自适用其授权，请阅读 [第三方声明](NOTICE.md) 和 [bilibili 模型许可](licenses/IndexTTS-2.5.txt)。

请仅使用获得明确授权的声音和文本，按适用规则标识合成内容，尊重说话人的隐私和权益。
