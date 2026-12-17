# 软件与模型声明

AI Voice Generator 1.0.1 的 Windows 启动器、打包脚本和本项目新增代码按根目录的 [Apache License 2.0](LICENSE) 分发。第三方代码和资源保留各自的许可与声明。

- 语音引擎及工作台基于 [solar2ain/mlx-indextts](https://github.com/solar2ain/mlx-indextts/tree/c25a3dbb0e3a2cbb6ee0bcbccb768b59098ff29a)，Copyright (c) 2026 Didi，见 [MIT 许可](app/LICENSE)。本项目修改了本地模型加载、Windows 音频解码、工作台、时长和音高编辑、示范音频驱动与导出流程。
- [IndexTeam/IndexTTS-2.5](https://huggingface.co/IndexTeam/IndexTTS-2.5) 由用户在本地转换为 8 位模型。下载、使用及分发前请阅读并遵守 [bilibili 模型许可](licenses/IndexTTS-2.5.txt)。仓库中的 EXE 不包含权重。
- 辅助资源包括 [W2V-BERT](https://huggingface.co/facebook/w2v-bert-2.0)、[CAMPPlus](https://huggingface.co/funasr/campplus)、[BigVGAN](https://huggingface.co/nvidia/bigvgan_v2_22khz_80band_256x)、[SenseVoice ONNX](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17)。模型来源与校验摘要见 [assets.json](windows/assets.json)。随程序提供的温暖少女、温暖闺蜜和 Voice 01 来自上游公开示例，原始文件地址与校验摘要见 [samples.json](windows/samples.json)。
- 运行环境使用 [Python](https://www.python.org/)、MLX、PyTorch、Praat-Parselmouth、ONNX Runtime 等组件，FFmpeg 来自 [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg)。版本和下载地址见 [packages.json](windows/packages.json)。第三方依赖、示例音频、模型和预设音色均有各自的使用条件。复制或再分发包含这些资源的目录前，请分别核对其授权和相关义务。

Any modifications made to the original model in this Derivative Work are not endorsed, warranted, or guaranteed by the original right-holder of the original model, and the original right-holder disclaims all liability related to this Derivative Work.

仅使用本人或已获得明确授权的声音和文稿。请按适用规则标识合成内容，不得冒充他人、欺骗或侵犯隐私。
