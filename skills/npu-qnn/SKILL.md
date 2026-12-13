---
name: npu-qnn
description: Use when running, tuning, or troubleshooting local LLMs, VLMs, or neural models on the VENTUNO Q Hexagon NPU (QNN/HTP), Adreno GPU, or llama.cpp.
---

# Hexagon NPU, QNN, and Local AI Tuning

The VENTUNO Q pairs a 40 TOPS Qualcomm Hexagon NPU with 16 GB LPDDR5 shared across CPU, GPU, and NPU. Most failures stem from quantization mismatches, NPU memory-block limits, or shared RAM exhaustion.

## 1. Measure Baseline Memory & Active Runtimes

Check free RAM and active inference processes before launching a model:

```bash
free -h
pgrep -af 'llama-server|llama-cli|genie|ollama'
ss -tlnp | grep -E '8080|11434|8000'
```

Leave at least 2.5–3.5 GB headroom for Ubuntu, App Lab, and ROS 2 nodes; account for both model file size (`ls -lh`) and KV cache (`-c` context window).

## 2. Quantization Rules for Hexagon HTP vs GPU/CPU

- **Hexagon NPU / QNN (`llama.cpp` HTP backend):** Prefer **`Q4_0`** or **`Q8_0`** GGUF weights. K-quants (`Q4_K_M`, `Q5_K_M`) are generally for CPU/Vulkan and can fail or silently fall back to CPU on experimental HTP builds.
- **App Lab model pulls:** Specify exact quant tags (`arduino-app-cli model install llamacpp:<org>/<repo>-GGUF:Q4_K_M`).

## 3. NPU Context Limits (`GGML_HEXAGON_NDEV`)

Hexagon HTP contexts are typically bounded (~4 GB per virtual NPU device). Larger 9B–35B models can fail allocation unless sharded across multiple HTP device handles:

```bash
export GGML_HEXAGON_NDEV=2
# or pass --device HTP0,HTP1 where supported by your llama.cpp build
```

If HTP remains unstable for a specific architecture, fall back to Adreno Vulkan/OpenCL or CPU, or use Qualcomm GenieX / LiteRT-LM pre-compiled packages.

## 4. Verify Actual Acceleration & Health

Never assume NPU offload from process existence alone:
- Inspect startup logs for `HTP` / `QNN` / `Vulkan` device selection and tensor offload counts.
- Run a short prompt with timing enabled and check thermal zones (`/sys/class/thermal/thermal_zone*/temp`) and `dmesg | tail -n 30` for DSP/NPU reset messages.
