# `arduino-app-cli` Reference (Arduino App Lab)

`arduino-app-cli` manages hybrid MPU/MCU applications, modular Bricks, and local AI models on the VENTUNO Q from SSH or a local shell.

## Global Flags

- `--format <text|json|json-lines>` — Select output format (default `text`; use `json` for scripts).
- `--log-level <debug|info|warn|error>` — Set logging verbosity (default `error`).

```bash
arduino-app-cli version
arduino-app-cli system check
```

Run `arduino-app-cli system check` first whenever containerized Bricks fail to start; it verifies Docker daemon connectivity and board runtime prerequisites.

## Application Lifecycle (`app`)

Applications combine an Arduino sketch (MCU) and a Python environment (MPU).

```bash
arduino-app-cli app list                  # List user apps (user:<name>)
arduino-app-cli app list --examples       # List built-in examples (examples:<name>)
arduino-app-cli app ps                    # Show running app processes and status
arduino-app-cli app details <app_id>      # Show app metadata and brick configuration
arduino-app-cli app logs <app_id>         # View or stream app logs
```

Lifecycle commands:

```bash
arduino-app-cli app new <name>            # Create a new template app
arduino-app-cli app build <app_id>        # Build Python/container environment and sketch
arduino-app-cli app start <app_id>        # Start an app
arduino-app-cli app stop <app_id>         # Stop a running app
arduino-app-cli app restart <app_id>      # Restart an app
```

## Bricks (`app brick`)

Bricks are reusable pure-Python or Dockerized microservices configured via `brick_config.yaml`.

```bash
arduino-app-cli app brick config <app_id> <brick_name> <var>=<value>
```

Always check `arduino-app-cli app details <app_id>` before setting a variable so you use the exact brick name and key defined by the app.

## AI Models (`model`)

Manage local LLM, VLM, and vision model artifacts stored on eMMC or NVMe:

```bash
arduino-app-cli model list
arduino-app-cli model install <model_id>
arduino-app-cli model delete <model_id>    # Destructive: removes cached weights
```

### Hugging Face GGUF Quantization Requirement

When installing GGUF models from Hugging Face for `llama.cpp`, specify the quantization tag explicitly. Omitting the quantization tag on multi-quant repositories causes installation to fail:

```bash
arduino-app-cli model install llamacpp:<org>/<repo>-GGUF:Q4_K_M
```

## Disk Hygiene & Cleanup

On the 64 GB onboard eMMC, Docker layers, unused model weights, and build caches fill storage quickly:

```bash
df -h
arduino-app-cli model list
arduino-app-cli app ps
docker system df                          # If Docker bricks are enabled
```

Stop unused apps before starting memory-heavy models, and remove unused models or stale container images only after confirming they are not referenced by active apps.
