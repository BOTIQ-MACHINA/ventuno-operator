---
name: app-lab-deploy
description: Use when creating, building, configuring bricks, starting, stopping, or debugging Arduino App Lab applications and models with arduino-app-cli on VENTUNO Q.
---

# App Lab Deploy & Operations (`arduino-app-cli`)

App Lab applications couple a Linux Python/container runtime on the Dragonwing MPU with an Arduino sketch on the STM32H5 MCU.

## 1. Pre-flight System Check (Read-Only)

Always verify the runtime and list existing apps before deploying or restarting:

```bash
arduino-app-cli version
arduino-app-cli system check
arduino-app-cli app list
arduino-app-cli app ps
```

If `system check` reports Docker errors, verify `systemctl is-active docker` and disk space (`df -h`).

## 2. Inspect App & Brick Configuration

Before modifying variables in `brick_config.yaml`, inspect the app's declared bricks and metadata:

```bash
arduino-app-cli --format json app details <app_id>
```

Look for exact brick names and expected variable keys. To update a brick variable:

```bash
arduino-app-cli app brick config <app_id> <brick_name> <var>=<value>
```

## 3. Build, Start, and Verify Logs

Never assume `app start` succeeded without checking both process status and logs:

```bash
arduino-app-cli app build <app_id>
arduino-app-cli app start <app_id>
arduino-app-cli app ps
arduino-app-cli app logs <app_id> | tail -n 50
```

If a running app hangs or needs reconfiguration, use `arduino-app-cli app restart <app_id>` or `stop` then `start`, and re-verify `app ps` + `app logs`.

## 4. Model Dependencies

If the app relies on local AI models managed by App Lab:

```bash
arduino-app-cli model list
```

When pulling Hugging Face GGUF weights, always include the explicit quantization tag (e.g. `llamacpp:org/repo-GGUF:Q4_K_M`); omitting the quant tag fails on multi-quant repos.

Deleting models (`arduino-app-cli model delete`) or apps modifies persistent state and requires user approval.
