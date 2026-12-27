# 环境搭建（Windows + WSL）

参考流程跑在 Windows 11 + WSL、RTX 5080 Laptop（16GB）、Python 3.13、WinGet 安装的 ffmpeg 上。可以从 WSL 直接调用 Windows 解释器，例如：

```bash
/mnt/d/project/.venv-tts/Scripts/python.exe D:\project\script.py
```

## Python / VoxCPM（当前默认配音链路：VoxCPM2 + 内置参考音 q1）

默认配音就是 **VoxCPM2 + 内置参考音 q1**：`TTS_BACKEND="voxcpm"`、`VOICE="q1"`（代码与 `scripts/project_config.py` 模板均已默认），
参考音在 `scripts/voices/q1/`（脚手架会随 `voices/` 一起拷入项目，无需自己准备 `prompt_ref.wav`）。
依赖 `voxcpm` 与 CUDA 版 PyTorch；模型缓存约 4GB（见下）。Qwen3-TTS 为备用链路（见下一节）。

系统 Python 可能是 CPU 版 torch。先检查：

```bash
python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

如果输出 `+cpu` / `False`，建一个继承已安装 `voxcpm` 的隔离 venv，补 CUDA torch：

```bash
python -m venv --system-site-packages .venv-tts
.venv-tts/Scripts/python.exe -m pip install --no-deps \
  torch==2.11.0+cu128 torchaudio==2.11.0+cu128 \
  -f https://mirror.sjtu.edu.cn/pytorch-wheels/cu128/
.venv-tts/Scripts/python.exe -c "import torch; print(torch.cuda.is_available())"
```

- 默认 PyTorch 源可能很慢；SJTU 镜像实测约 15MB/s。
- 不要为此往系统 Python 里 `pip install`；venv 放项目本地。
- VoxCPM 模型缓存：`~/.cache/huggingface/hub/models--openbmb--VoxCPM2`，约 4GB。
- 不要同时跑两个 VoxCPM2 推理进程（单进程 reserved 已约 7.3GB，两个会顶满 16GB 并互相拖慢）。
- pip 包可能比 GitHub README 旧；加 `seed` 前先看真实的 `generate` / `build_prompt_cache` 签名。

## Qwen3-TTS（备用配音链路；设 `TTS_BACKEND="qwen"` 才启用）

Windows venv 里装官方包，模型权重放工作区 `models/`，脚本会自动优先用本地目录：

```bash
.venv-tts/Scripts/python.exe -m pip install -U qwen-tts
# 约 4.5GB，含 speech_tokenizer；HF 断开时用 modelscope 镜像也行
.venv-tts/Scripts/python.exe -c "from huggingface_hub import snapshot_download; snapshot_download('Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice', local_dir=r'D:\test\sp01\models\Qwen3-TTS-12Hz-1.7B-CustomVoice')"
```

- Qwen 模式默认模型 `Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice`（Apache-2.0），
  显式 `TTS_BACKEND="qwen"`、`SPEAKER="Vivian"`。
- 预置音色的参考音在 `scripts/voices/qwen_<speaker>/`，Qwen 模式下可直接用 `SPEAKER` /
  `SPEAKER_MAP` 切换；它们只用于音色门禁参考，不参与生成。
- 没有 flash-attn 时用 `attn_implementation="sdpa"`；RTX 5080 Laptop 实测约 15x RTF
  （16 秒音频约 4 分钟），不是环境故障，Qwen 默认 `--max-rtf` 放宽到 25。
- Qwen 输出 24kHz，`tts_chunks.py` 会自动重采样到 48kHz 给 `clean_audio.py`。

## ffmpeg / ffprobe

WinGet 安装路径：

```
C:\Users\<user>\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-9.0.2-full_build\bin\ffmpeg.exe
```

`ffprobe.exe` 在同目录。脚本通过 `ffmpeg_path.py` 自动查找（`FFMPEG`/`FFPROBE` 环境变量优先，然后 PATH，再 glob WinGet 目录），这样不依赖 `%USERNAME%`——从 WSL 启动 Windows Python 时该变量可能乱码。FFmpeg 9 移除了 `-vsync`，用 `-fps_mode passthrough`。

## 字体

WSL 通常没有中文字体（`fc-list :lang=zh` 为空）。用 Windows Python + Windows 字体文件渲染：

```
C:\Windows\Fonts\Noto Sans SC Bold (TrueType).otf
C:\Windows\Fonts\Noto Sans SC Medium (TrueType).otf
```

Pillow 可以直接加载带空格的 `.otf` 路径。不要依赖 fontconfig。

## ASR（faster-whisper）

```bash
.venv-tts/Scripts/python.exe -m pip install faster-whisper
```

`small` 模型首次使用会下载（约 460MB）。用 CPU `int8`：CUDA 可能报 `Library cublas64_12.dll is not found`；3 分钟口播用 CPU 足够，也省去修 CUDA DLL PATH。`transcribe` 前一定重采样到 16kHz（见踩坑文档）。

## 脚本用到的 Python 包

`numpy`、`soundfile`、`scipy`、`librosa`、`Pillow`、`torch`、`voxcpm`、`faster-whisper`。系统 Python 通常已随 VoxCPM 装了 Pillow/numpy/scipy/librosa，venv 会继承。

## 路径与编码注意事项

- Python `subprocess` 能处理中文用户名；`ls`/`tasklist` 里可能显示乱码，但路径本身能解析。
- Windows 路径用原始字符串传（`r"D:\project\out"`）；不要在 WSL 里 `cd` 到 Windows 风格路径。
- 当前工作目录和 DSH checkout 无关；不要从 checkout 位置推断项目路径。
- 磁盘：3 分钟、1080×1920、CRF 18–20 的成片约 40–60MB；中间文件（口播/音乐/音效分轨）再加约 100MB；
  有动态 B-roll 时 `clips/` 再加约 40MB。
- **从 WSL 调 Windows Python 时，环境变量不会自动透传**（Win32 进程默认只拿 `WSLENV` 白名单）。
  `VIDEO_OUT=xxx.mp4 python.exe render.py` 实测被忽略，成片写进了默认文件名。改脚本默认值，
  或把变量写进 `WSLENV`。
- **但 `WSLENV` 里只能放纯文本变量。** 把路径变量也登记进去会被 WSL 做路径转换：
  `VOX_MODEL=C:/Users/x/.cache/...` 到了 Windows python 里变成 `C;\\wsl.localhost\Ubuntu\...`，
  VoxCPM 直接抛 `HFValidationError: Repo id must use alphanumeric chars`。
  只登记 `VIDEO_*`；`VOX_MODEL` / `ASSET_DIR` 用脚本默认值或绝对路径写死。
- **`run_env.sh` 必须是 LF。** 用 Windows 编辑器保存成 CRLF 之后，`export VIDEO_OUT="xxx.mp4"` 的
  值末尾会多一个 `\r`：ffmpeg 收到非法文件名，`render.py parallel` 在 concat 阶段报
  `CalledProcessError`（退出码 4294967274），日志里只看到一行 traceback，很容易以为是编码器问题。
  修法：`sed -i 's/\r$//' run_env.sh`，`file run_env.sh` 确认没有 `CRLF`。
- **用 `io.open(path, "w")` 批量改 skill 文件会把整份文件转成 CRLF**（Windows 上 `\n` 被翻译）。
  改完先 `git diff --stat` 看一眼：如果显示"整份文件都改了"，`sed -i 's/\r$//'` 再提交。
- **WSL 里调 Windows ffmpeg，输出路径必须是 Windows 路径**：`ffmpeg ... "$(wslpath -w out/x.mp4)"`，
  否则报 `Could not open file`。用 Windows Python 跑脚本时则直接用 `D:\...` 或相对路径。
- `.agents/skills/...` 在 Windows 侧可能是 WSL 符号链接，Windows Python 读不到（`WinError 1920`）；
  要测试 skill 脚本，先复制到普通目录（如 `_skilltest/`）再跑。

## PowerShell 与 UTF-8 日志

- Python 脚本 `print` 以 UTF-8 写日志/管道；Windows PowerShell 5 的 `Get-Content` 不指定编码时按
  系统代码页（GBK）解，中文会变成 `鈥?` 之类的乱码。**日志文件本身没坏**，别因为控制台乱码判定
  渲染失败、杀掉正常进程（v50《现金奶牛》实测误杀两次，12:53–12:56）。
- 正确读法：`Get-Content -Encoding UTF8 out\render.log -Tail 40`；命令前可设
  `$env:PYTHONIOENCODING="utf-8"; [Console]::OutputEncoding=[System.Text.Encoding]::UTF8`。
- 判断渲染是否还活着，看 `out/*.mp4` / 临时帧的 mtime、大小和 ffmpeg/python 进程，不看乱码文本。
- 容易被 PowerShell 引号/编码绊住的 `VIDEO_*` 环境变量，可以像本片 `_launch_render.py` 那样：
  用 Python `os.environ` 设好后 `runpy.run_path("render.py", run_name="__main__")`，`sys.argv`
  原样传参数，绕开 shell 转义和代码页。

## torchcodec / ZIP-Enhancer

VoxCPM2 的 `ZipEnhancer` 用 `torchaudio.load`，而 torchaudio 2.11 默认走 torchcodec。Windows 上如果没装 **shared** FFmpeg（WinGet 的 Gyan 包是静态编译），会报：

```
FileNotFoundError: Could not find module '...\torchcodec\libtorchcodec_core4.dll'
```

不要为此换 ffmpeg。`scripts/make_voice_ref.py` 在调用去噪前把 `torchaudio.load/save` 换成 soundfile 实现即可：

```python
import soundfile as sf, torch, torchaudio
torchaudio.load = lambda p, **k: (torch.from_numpy(sf.read(str(p), dtype="float32", always_2d=True)[0].T.copy()),
                                 sf.info(str(p)).samplerate)
torchaudio.save = lambda p, w, sr, **k: sf.write(str(p), w.detach().cpu().numpy().T, int(sr))
```

去噪模型从 ModelScope 拉取，首次约几十 MB，缓存后离线可用。
