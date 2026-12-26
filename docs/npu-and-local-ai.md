# Hexagon NPU, QNN, and Local AI on VENTUNO Q

The Dragonwing IQ-8275 integrates a **40 TOPS Qualcomm Hexagon Tensor Processor (HTP / NPU)**, an **Adreno 623 GPU**, and **16 GB LPDDR5** shared across CPU, GPU, and NPU.

## Local LLM on the Hexagon NPU

The board NPU path is **LiteRT-LM** with the Qualcomm `.litertlm` build of Gemma 4 E2B for QCS8275, run through the `mostlyheath/google-litert-hackathon` examples. It is not Ollama: Ollama runs on the CPU only and never touches the Hexagon NPU.

The install runbook, the exact model file and byte size, the NPU evidence line, and measured timings are in [gemma-4-e2b-on-board.md](gemma-4-e2b-on-board.md). Read that page before planning disk space; the model alone is 2.72 GB.

## Execution Backends

1. **Qualcomm QNN / Hexagon HTP (`llama.cpp` Hexagon backend, LiteRT-LM):**
   - Highest efficiency and prefill throughput for supported quantized graphs.
   - Strict quantization and memory-layout requirements.
2. **Adreno GPU (Vulkan / OpenCL via `llama.cpp`):**
   - Broad GGUF operator coverage when a model architecture or quant is unsupported on HTP.
   - Shares the 16 GB LPDDR5 memory bandwidth with CPU and NPU.
3. **Kryo CPU (`llama.cpp` CPU):**
   - Universal fallback for unsupported ops or small models (`<= 3B`), though slower on large prefills.

## GGUF & Quantization Quirks on Hexagon NPU

- **Supported quantizations:** Hexagon HTP LLM backends typically require **`Q4_0`** or **`Q8_0`** weights (check the active `llama.cpp` / QNN runtime build). K-quants such as `Q4_K_M` or `Q5_K_M` run reliably on CPU/Vulkan, whereas experimental HTP backends may reject them or silently fall back to CPU.
- **Per-context memory limits & `GGML_HEXAGON_NDEV`:** Hexagon NPU memory mappings are constrained per HTP device/session (commonly ~4 GB blocks). Larger models (e.g. 9B–35B MoE) may fail allocation unless split across multiple virtual HTP devices:
  - Set `GGML_HEXAGON_NDEV=2` (or higher as supported) or pass `--device HTP0,HTP1` when launching `llama-server` / `llama-cli`.
- **Context length (`-c`):** KV cache shares the same 16 GB LPDDR5 pool. Keep `-c` bounded (e.g., `4096`–`8192` for 9B–35B models) to avoid OOM kills when ROS 2 or App Lab containers are active.

## Memory Budgeting on 16 GB Shared LPDDR5

Before loading a model, measure available memory and active services:

```bash
free -h
ps aux --sort=-%mem | head -n 15
```

Rough budget guidelines:
- Ubuntu OS + App Lab + ROS 2 baseline: **~2.0–3.5 GB**
- 9B `Q4_0` / `Q4_K_M` + 4k–8k context: **~6.0–7.5 GB**
- 35B-A3B MoE `Q4_0` / `Q4_K_M`: verify exact GGUF file size (`ls -lh`) plus KV cache headroom; offload or stop heavy Docker bricks before starting inference.

## Quick Diagnostics

```bash
# Check GGUF files and sizes
ls -lh ~/.cache/ ~/.local/share/ /opt/models/ 2>/dev/null

# Check running inference servers and port bindings
ss -tlnp | grep -E '8080|11434|8000'
pgrep -af 'llama-server|genie|ollama'

# Check thermals during sustained inference
cat /sys/class/thermal/thermal_zone*/type /sys/class/thermal/thermal_zone*/temp 2>/dev/null
```

If an inference server crashes with `Out of memory` or `HVX/HTP alloc failed`, verify GGUF quant type, reduce `-c` context size, or set `GGML_HEXAGON_NDEV` rather than retrying blindly.
