# Gemma 4 E2B on the VENTUNO Q Hexagon NPU (LiteRT-LM)

How to install and run Gemma 4 E2B (text, image, audio, and native tool calling) on the VENTUNO Q's own Hexagon NPU, with no laptop, LAN, or cloud in the loop.

Every command on this page was run on a VENTUNO Q (QCS8275) on 24 Dec 2026. Numbers marked **measured** come from that board. Numbers marked **published** come from the upstream authors and were not re-measured.

## When to use this

Use this path when the model must run on the board itself, offline, on the Hexagon NPU.

- `llama.cpp` on the Adreno GPU or Kryo CPU takes general GGUF files and wide model choice, but the weights run on GPU or CPU, not the NPU.
- Ollama is the easiest OpenAI-compatible server on the board, but it runs on the CPU only.
- LiteRT-LM with the Qualcomm `.litertlm` build runs on the Hexagon v75 NPU. One fixed model, ahead-of-time compiled for QCS8275, about 0.7 s to load and about 1 s per short answer.

## Requirements

- VENTUNO Q (QCS8275) with Ubuntu 24.04 ARM64 and Python 3.12.
- Host `pip` 22.3 or newer (the venv is created with `--without-pip` and filled by the host pip).
- SSH or adb access, and internet during setup.
- An account in the `fastrpc` group. `setup_npu.py` opens `/dev/fastrpc-cdsp`; check with `id`.
- About 3.5 to 5 GB free on `/`. The model is 2.72 GB and the libraries are about 170 MB. **Check `df -h /` first.** Our 55 GB board finished at 4.2 GB free (93 % used). That is tight.

## Install

### 1. Get the example repository onto the board

```bash
ssh arduino@ventunoq
git clone --depth 1 https://github.com/mostlyheath/google-litert-hackathon.git ~/litert-hackathon
```

The upstream README also gives a `scp` route from a local clone: `ssh arduino@ventunoq 'mkdir -p ~/litert-hackathon'`, then `scp -r examples scripts arduino@ventunoq:litert-hackathon/`. Either route lands the same tree at `~/litert-hackathon`.

### 2. Create the venv and fetch the NPU libraries

Run on the board:

```bash
cd ~/litert-hackathon
python3 -m venv --without-pip .venv-lm
python3 -m pip --python .venv-lm/bin/python install -r examples/standalone-litert-lm-npu/requirements.txt
python3 scripts/setup_npu.py
```

`requirements.txt` pins `litert-lm-api==0.18.0` (the NPU runtime swap depends on the exact version).

`setup_npu.py` does the following, with no `sudo`:

- Checks `/sys/devices/soc0/machine` reports `QCS8275` and that `/dev/fastrpc-cdsp` is readable and writable.
- Downloads about 170 MB into `npu/`. It verifies a pinned SHA-256 for each of 6 Qualcomm libraries: `libQnnHtp`, `libQnnHtpPrepare`, `libQnnHtpV75Skel`, `libQnnHtpV75Stub`, `libQnnSystem`, `libQnnTFLiteDelegate`. The Qualcomm SDK zip is read in pieces by HTTP range request because the archive is 2.6 GB.
- Fetches the LiteRT-LM NPU runtime bundle (33 MB) and verifies `libLiteRtLm.so`, `libLiteRt.so`, `libGemmaModelConstraintProvider.so`, `libLiteRtDispatch_Qualcomm.so`.
- Copies `libatomic.so.1` from the board or fetches `libatomic1` from the Ubuntu archive if missing. That file has no pinned hash.
- Links `npu/lib/libcdsprpc.so` to the board's `/usr/lib/aarch64-linux-gnu/libcdsprpc.so.1`.

It is safe to re-run: files that pass their hash are skipped. Use `--force` to replace cached files.

Expected last lines:

```
Board: QCS8275; NPU device is accessible.
...
Verified libLiteRtLm.so
Installed libatomic.so.1 into npu/lib
Linked libcdsprpc.so to the board's FastRPC library
```

### 3. Download the NPU model

The NPU build is `gemma-4-E2B-it_Qualcomm_QCS8275.litertlm` from Hugging Face:

https://huggingface.co/litert-community/gemma-4-E2B-it-litert-lm/resolve/main/gemma-4-E2B-it_Qualcomm_QCS8275.litertlm

Put it in `~/litert-hackathon/models/`. The upstream README leaves this link as a TODO, so copy the URL from here.

> **The NPU model is a different file from the CPU example's model.** `gemma-4-E2B-it_Qualcomm_QCS8275.litertlm` contains the NPU graphs. The CPU example's `gemma-4-E2B-it.litertlm` contains no NPU graphs, and the NPU file does not run on the CPU.

Verify the byte count after the download. A wrong size is the tell that the download is damaged:

```bash
stat -c %s ~/litert-hackathon/models/gemma-4-E2B-it_Qualcomm_QCS8275.litertlm
# expected: 2722352245
```

> **Download it once, with one writer.** Measured on 24 Dec 2026: the board's Wi-Fi pulled at about 1 MB/s, which is 30+ minutes for 2.72 GB. A much faster route is to pull on the Mac and pipe straight over SSH, about 12 MB/s with zero Mac disk use:
>
> ```bash
> curl -fL -sS "https://huggingface.co/litert-community/gemma-4-E2B-it-litert-lm/resolve/main/gemma-4-E2B-it_Qualcomm_QCS8275.litertlm" \
>   | ssh arduino@ventunoq 'cat > ~/litert-hackathon/models/gemma-4-E2B-it_Qualcomm_QCS8275.litertlm.part && mv ~/litert-hackathon/models/gemma-4-E2B-it_Qualcomm_QCS8275.litertlm.part ~/litert-hackathon/models/gemma-4-E2B-it_Qualcomm_QCS8275.litertlm'
> ```
>
> Two concurrent `curl` runs into the same file produced a 3.7 GB file and `Failed to parse LlmMetadata`. If that happens, check for stale writers with `ps aux | grep curl`, kill them, delete the file, and download again clean.

### 4. Prove it ran on the NPU

```bash
cd ~/litert-hackathon
timeout 120 .venv-lm/bin/python examples/standalone-litert-lm-npu/main.py
```

Expect an answer, then these two lines and exit status 0 (wording varies slightly):

```
NPU evidence: Qualcomm NPU library loaded: True; NPU channel open: True; NPU interrupts during the run: +44
PASS: local Gemma answered; backend=NPU; image=off; audio=off; load=0.65s; generation=0.55s; process_peak_rss=942 MiB
```

A model that loads is not proof it ran on the NPU. The evidence line reports that Qualcomm's NPU library is loaded, that the channel to the NPU is open, and how many interrupts the NPU sent during generation. The run fails if there was no NPU activity. The NPU libraries print many harmless shutdown lines into `npu/last-run.log`.

### 5. Vision and audio on the same NPU

```bash
cd ~/litert-hackathon
python3 scripts/download.py vision
timeout 120 .venv-lm/bin/python examples/standalone-litert-lm-npu/main.py \
  --image models/parrot.jpg --prompt "What animal is this? Answer in one sentence."
```

The `image=NPU` field in the PASS line confirms the image encoder ran on the NPU too.

Audio works the same way with a 16 kHz mono WAV file:

```bash
.venv-lm/bin/python examples/standalone-litert-lm-npu/main.py \
  --audio hello.wav --prompt "Transcribe the audio exactly. Output only the words spoken."
```

No audio file ships with the repository. On a Mac:

```bash
say -o hello.aiff "The access code is blue seven four nine." && afconvert -f WAVE -d LEI16@16000 -c 1 hello.aiff hello.wav
scp hello.wav arduino@ventunoq:litert-hackathon/
```

## Use it as the operator

On the board there is no OpenAI-compatible server. On-board mode calls the LiteRT-LM engine directly, in-process, on the Hexagon NPU.

```bash
cd ~/ventuno-operator
PYTHONPATH=. ~/litert-hackathon/.venv-lm/bin/python -m ventuno_op.onboard \
  "Check OS, disk, memory, and active ROS 2 nodes/topics."
```

`--smoke` runs two quick checks, one docs question and one deliberately refused command. `--model PATH` sets the model file. `--timeout N` sets the bash tool timeout (default 10 s, 12 s hard cap). Defaults can come from `VENTUNO_ONBOARD_MODEL` and `VENTUNO_ONBOARD_SCRIPTS`.

The on-board model gets two tools:

- `bash` is a read-only command guard (a denylist, not a sandbox): Device node reads, follow flags, mutating or privileged commands, mutating `systemctl`/`bluetoothctl` verbs, and output redirection are refused before execution. Each command has a 12 s hard cap and a 3200-char output cap.
- `vq_docs_search` runs BM25 search and line-range read over the repo's `docs/`, plus any cached ROS 2 docs.

## Measured on our board (24 Dec 2026)

| Measurement | Value | Source |
|---|---|---|
| Model load | 0.65 s | measured |
| First answer (text) | 0.55 s | measured |
| Process peak RSS | 942 MiB | measured |
| NPU interrupts, text run | +44 | measured |
| Native tool-calling turn (one `bash` call) | 1.82 s | measured |
| Image run (`parrot.jpg`) | load 0.70 s, generation 2.60 s, 1,217 MiB | measured |
| 36-question board and ROS 2 Q&A bench | 44.9 s total, 0.92 s median, 31/36 hand-verified | measured |
| Free disk after install | 4.2 GB (93 % used) | measured |
| Decode speed, time to first token | ~31.5 tok/s, 66 ms TTFT | published, not measured here |

The decode and TTFT figures are the upstream author's published numbers for this model on the VENTUNO Q Hexagon v75 (`DenisovAV/flutter_edge_ai` PR #602). We did not measure tok/s. The 36-question bench ran the model through a local `bash` and docs tool loop, so its per-item time includes tool calls and document retrieval, not only generation.

## What ends up where on the board

- `~/litert-hackathon/examples/` — upstream example scripts. `standalone-litert-lm-npu/` is the NPU one.
- `~/litert-hackathon/scripts/` — `setup_npu.py`, `npu_runtime.py` (sets `LD_LIBRARY_PATH`, swaps the NPU runtime library, checks for NPU traces), `download.py`.
- `~/litert-hackathon/npu/` — `lib/` with the Qualcomm NPU libraries, `litertlm/` with the LiteRT-LM runtime bundle, and `last-run.log`.
- `~/litert-hackathon/models/` — `gemma-4-E2B-it_Qualcomm_QCS8275.litertlm`, 2,722,352,245 bytes, plus any sample images.
- `~/litert-hackathon/.venv-lm/` — the Python venv.

Nothing is installed system-wide. No `sudo` is used.

## If something fails

| Message | Meaning |
|---|---|
| `NPU libraries not found` | Run `python3 scripts/setup_npu.py`. |
| `Cannot open /dev/fastrpc-cdsp` | Your account needs the `fastrpc` group (check with `id`). |
| `Checksum mismatch` | A download was cut short. Run `setup_npu.py` again. |
| `Could not download libatomic1` | Install `libatomic1` (`sudo apt install libatomic1` if you have sudo). |
| `FAIL: ... no NPU activity was observed` | The model answered without the NPU. Most often this is the CPU model file. Use the NPU file. |
| `Failed to parse LlmMetadata` or `Failed to create LiteRT-LM engine` | The model file is damaged, incomplete, or not a `.litertlm`. Check `stat -c %s` is 2722352245 and download again. |
| `This board reports '...', not QCS8275` | The libraries target QCS8275 only. `--skip-board-check` overrides the check. |

Keep the 128-token output limit in the example while you experiment. The model's context length is fixed when it is compiled and cannot be raised at run time.
