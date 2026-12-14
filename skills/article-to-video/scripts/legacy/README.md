# scripts/legacy/

- `regen_chunk.py` — 老版单段重生成（目标 f0 写死 243Hz、不落候选、不量处理后的整段）。挪出
  `scripts/` 是为了让 `cp scripts/*.py "$PROJ"/` 不再把它拷进新项目；新的音色返工一律用
  `scripts/regen_chunk2.py`（`--post --target auto`）。要真跑它，得把 `tts_chunks.py` 一起拷到同一目录。
