#!/usr/bin/env bash
# Lokales Modell für die Harness über llama.cpp (OpenAI-kompatibler Endpunkt, JSON-Schema per Grammatik).
#
#   MODEL=~/data/inbound-eval/models/Qwen3-8B-Q4_K_M.gguf LLAMA_SERVER=/pfad/zu/llama-server \
#     evaluation/benchmark/llama_server.sh
#
# Danach in einer zweiten Shell:
#   EVAL_OPENAI_BASE_URL=http://127.0.0.1:8089/v1 EVAL_OPENAI_MODEL=qwen3-8b \
#     python -I evaluation/benchmark/cli.py run --split dev --model qwen3-8b-local --sample 300
#
# Laptop-Vorgaben: 12 Threads, nice 10, Kontext 8192, ein Slot. Auf fedora-2 (GPU) stattdessen z. B.
# THREADS=8 NGL=99 PARALLEL=4 CTX=32768 setzen (Kontext wird auf die Slots verteilt) und --concurrency 4 nutzen.
# Reasoning ist aus wie in der Produktion (--reasoning off).
set -euo pipefail
: "${MODEL:?MODEL=/pfad/zur/datei.gguf setzen}"
: "${LLAMA_SERVER:=llama-server}"
: "${THREADS:=12}"
: "${CTX:=8192}"
: "${PARALLEL:=1}"
: "${NGL:=0}"
: "${PORT:=8089}"
exec nice -n "${NICE:-10}" "$LLAMA_SERVER" \
  -m "$MODEL" --alias qwen3-8b \
  -t "$THREADS" -c "$CTX" -np "$PARALLEL" -ngl "$NGL" \
  --reasoning off --jinja --temp 0 \
  --host 127.0.0.1 --port "$PORT" --no-webui
