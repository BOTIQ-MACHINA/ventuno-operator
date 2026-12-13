# Arduino VENTUNO Q — Hardware & Architecture Overview

The **Arduino VENTUNO Q** is a dual-brain edge-AI and robotics single-board computer combining a Linux application processor (MPU), a dedicated Hexagon NPU, and a real-time microcontroller (MCU).

## Compute & Memory

- **MPU (AI / Linux Brain):** Qualcomm Dragonwing IQ-8275 (QCS8275)
  - **CPU:** Octa-core Qualcomm Kryo Gen 6 (4 performance + 4 efficiency cores, up to 2.36 GHz)
  - **NPU:** Qualcomm Hexagon Tensor Processor, up to **40 Dense TOPS**
  - **GPU:** Qualcomm Adreno 623
  - **ISP:** Qualcomm Spectra 692
  - **OS:** Ubuntu / Debian Linux
- **MCU (Action / Real-Time Brain):** STMicroelectronics STM32H5F5
  - **Core:** Arm Cortex-M33 up to 250 MHz (4 MB Flash, 1.5 MB RAM)
  - **Runtime:** Zephyr RTOS via the Arduino Core
  - **Role:** Deterministic sub-millisecond I/O, PWM, motor control, and Arduino shield compatibility
- **RAM & Storage:**
  - **Memory:** 16 GB LPDDR5 shared across CPU, GPU, and NPU
  - **Onboard Flash:** 64 GB eMMC
  - **Expansion:** M.2 M-key slot (PCIe Gen 4 x4) for 2230 NVMe SSDs

## MPU–MCU Bridge

The Linux MPU and STM32H5 MCU communicate over an **RPC (Remote Procedure Call) Bridge**. High-level Python code or App Lab services running on Linux issue RPC calls to read sensors or drive actuators on the MCU without sacrificing deterministic timing on the real-time side.

## Voltage Domains & Physical Headers

Always verify which processor owns a pin before wiring peripherals:

- **MCU Domain (STM32H5):** **3.3V logic** — Arduino UNO-style headers, Qwiic I2C connector, and real-time control pins.
- **MPU Domain (Dragonwing IQ-8275):** **1.8V logic** — 40-pin high-speed expansion header and media connectors (`JMEDIA`, `JMISC`, `JOMEGA`). Never drive 3.3V or 5V signals directly into 1.8V MPU pins without level shifting.

## Connectivity, Cameras & Indicators

- **Networking:** 1x 2.5 GbE RJ45 Ethernet, Wi-Fi 6 (tri-band 2.4/5/6 GHz), Bluetooth 5.3
- **USB & Video:** 2x USB 3.0 Type-A, 1x USB Type-C (host/device role switch, USB PD, DisplayPort Alt Mode), HDMI Type-A, MIPI-DSI
- **Cameras:** 3x onboard MIPI-CSI connectors
- **Industrial Bus:** Onboard CAN-FD screw terminal
- **Debug / Recovery:** 10-pin (2x5) `JCTL` remote debug header (Pin 1 `GND`, Pin 2 `FORCED_USB_BOOT_N` for Qualcomm EDL mode)
- **Status UI:** 4x RGB LED groups and an 8x13 monochrome blue LED matrix driven by the STM32H5 MCU

## Arduino App Lab

**Arduino App Lab** is the native workspace linking Python services on Linux, containerized Bricks, local AI models, and Arduino sketches on the STM32H5 MCU. Headless and SSH workflows use `arduino-app-cli`.
