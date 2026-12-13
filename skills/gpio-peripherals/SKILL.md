---
name: gpio-peripherals
description: Use when inspecting or bringing up GPIO, I2C, Qwiic, SPI, CAN-FD, MIPI-CSI cameras, or STM32H5 MCU bridge peripherals on the VENTUNO Q.
---

# GPIO, Buses & Peripherals on VENTUNO Q

Always check which domain owns the pin or bus before probing or wiring hardware.

## 1. Respect the Dual-Domain Voltage Boundary

- **STM32H5 MCU Domain (`3.3V` logic):** Arduino UNO headers, Qwiic I2C connector, and deterministic <1 ms control pins (PWM, encoders, real-time motor loops via Zephyr/Arduino Core + RPC bridge).
- **Dragonwing IQ-8275 MPU Domain (`1.8V` logic):** 40-pin high-speed header and `JMEDIA` / `JMISC` / `JOMEGA` expansion connectors. Never apply 3.3V or 5V directly to 1.8V MPU pins.

## 2. Read-Only Bus & Device Discovery

Inspect what the Linux kernel already sees before changing pinmux or device trees:

```bash
# GPIO chips and lines (libgpiod)
command -v gpioinfo >/dev/null && gpioinfo | head -n 60 || ls -l /dev/gpiochip*

# I2C buses and devices
ls -l /dev/i2c-*
command -v i2cdetect >/dev/null && i2cdetect -l

# SPI and serial ports
ls -l /dev/spidev* /dev/ttyACM* /dev/ttyUSB* /dev/ttyHS* 2>/dev/null || true

# Video / MIPI-CSI cameras
ls -l /dev/video* /dev/media* 2>/dev/null || true
command -v v4l2-ctl >/dev/null && v4l2-ctl --list-devices 2>/dev/null || true
```

## 3. CAN-FD Interface

The VENTUNO Q includes an onboard CAN-FD screw terminal. Inspect link state and bitrates read-only:

```bash
ip -details link show can0 2>/dev/null || ip -details link show type can
```

If `can0` is `DOWN`, verify termination (120 ohm) and bitrate/dbitrate settings with the user before bringing the interface up.

## 4. Real-Time vs Linux Timing

Do not bit-bang tight timing loops (<10 ms jitter-sensitive PWM, stepper pulses, or fast closed-loop control) from Linux user space. Route real-time I/O through an Arduino sketch on the STM32H5 MCU and expose high-level setpoints over the App Lab / RPC bridge.
