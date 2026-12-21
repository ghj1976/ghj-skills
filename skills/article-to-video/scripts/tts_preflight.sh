#!/usr/bin/env bash
# v41：TTS 开跑前预检。在 WSL 里、source run_env.sh 之后跑：
#   bash tts_preflight.sh            # 只报告
#   bash tts_preflight.sh --strict   # 有高 CPU 进程或其他占卡进程时退出 2
#
# 为什么需要：v41 同一台机器上，后台一个占满 CPU 的旧 Python 进程把 VoxCPM2 的
# RTF 从 1.2x 拖到 7–11x；GPU 利用率只有 10–30%，光看 nvidia-smi 以为“卡不行”。
# 先杀干净后台 python / ffmpeg，再跑 tts_chunks --probe，能把一场 3 分钟 TTS 压回 30 秒。
set -u

STRICT=0
LIMIT="${TTS_PREFLIGHT_CPU_LIMIT:-20}"
for arg in "$@"; do
  case "$arg" in
    --strict) STRICT=1 ;;
    --help|-h)
      echo "用法: bash tts_preflight.sh [--strict]"
      echo "环境变量 TTS_PREFLIGHT_CPU_LIMIT 可改高 CPU 报警线（默认 20，单位 %CPU）"
      exit 0 ;;
    *) echo "未知参数: $arg" >&2; exit 64 ;;
  esac
done

echo "== TTS preflight（$(date '+%F %T')） =="
printf 'CPU limit=%s%%  STRICT=%s\n' "$LIMIT" "$STRICT"

if [ -r /proc/loadavg ]; then
  echo "load avg: $(cut -d' ' -f1-3 /proc/loadavg)   （含本脚本启动前的 1/5/15 分钟均值）"
fi

if command -v nvidia-smi >/dev/null 2>&1; then
  echo "-- GPU --"
  nvidia-smi --query-gpu=name,utilization.gpu,memory.used,memory.total,power.draw \
    --format=csv,noheader 2>&1 | sed 's/^/  /'
  echo "-- GPU compute apps（理论上开跑前应为空）--"
  gpu_apps=$(nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader 2>/dev/null | sed '/^$/d')
  if [ -n "$gpu_apps" ]; then
    echo "$gpu_apps" | sed 's/^/  /'
  else
    echo "  （空）"
  fi
else
  gpu_apps=""
  echo "[warn] 没找到 nvidia-smi；只做 CPU 检查" >&2
fi

echo "-- 高 CPU 的 python / ffmpeg（>= ${LIMIT}%CPU，TTS 前应没有）--"
heavy=$(ps -eo pid=,pcpu=,pmem=,etime=,args= 2>/dev/null | awk -v lim="$LIMIT" '
  $2+0 >= lim && $0 ~ /(python|ffmpeg|ffprobe)/ && $0 !~ /tts_preflight/ && $0 !~ /awk/ {print}
' | head -20)
if [ -n "$heavy" ]; then
  echo "$heavy" | sed 's/^/  /'
else
  echo "  （无）"
fi

echo "-- 其他 python / ffmpeg 进程（不管 CPU，跑之前看一眼有没有旧任务）--"
ps -eo pid=,pcpu=,pmem=,etime=,args= 2>/dev/null \
  | awk '$0 ~ /(python|ffmpeg|ffprobe)/ && $0 !~ /tts_preflight/ && $0 !~ /awk/ {print}' \
  | head -15 | sed 's/^/  /' || true

echo "提示：跑完 tts_chunks.py --probe 再正式生成；RTF 约 1.2–2x，或本机稳定在 6.5–8x 也是历史基线。"
echo "      连续两次 probe 同档且 preflight 干净 → 按“基线+1–2x”设 --max-rtf，不再反复 probe/清场。"
if [ "$STRICT" -eq 1 ]; then
  if [ -n "$heavy" ]; then
    echo "RESULT: FAIL —— 有高 CPU 进程；先杀掉/等待，或确认它不是别的会话在跑 TTS。" >&2
    exit 2
  fi
  if [ -n "$gpu_apps" ]; then
    echo "RESULT: FAIL —— 显存里已有别的计算进程（可能是另一个 TTS/训练会话）。" >&2
    exit 2
  fi
  echo "RESULT: PASS —— 没有发现高 CPU 的旧 python/ffmpeg，也没有其他占卡进程。"
fi
