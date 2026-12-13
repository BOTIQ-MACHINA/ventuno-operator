---
name: edl-recovery
description: Use when a VENTUNO Q fails to boot, shows fault LEDs, or requires Qualcomm EDL (Emergency Download) mode recovery and reflashing with arduino-flasher-cli.
---

# VENTUNO Q EDL Recovery & Flashing

> **Safety Gate:** Flashing or invoking `edl`, `qdl`, `arduino-flasher-cli`, or raw `dd` wipes board storage and requires explicit user confirmation before execution.

## 1. Confirm It Is Actually Unbootable First

Before entering EDL recovery, rule out a network/SSH or display issue:
- Check 8x13 LED matrix / RGB fault indicators and power supply (PD or barrel/screw terminal voltage).
- Check USB-C connection or UART debug console from the host:

```bash
lsusb | grep -iE 'qualcomm|arduino|9008|05c6'
ls -l /dev/ttyUSB* /dev/ttyACM* 2>/dev/null || true
```

If Linux is reachable over serial or Ethernet, triage normally (`ventuno-bringup`) instead of wiping eMMC.

## 2. Entering Qualcomm EDL Mode (Physical Procedure)

Guide the user through these physical steps on the board:
1. Disconnect the USB-C data cable and remove external power completely.
2. Locate the 10-pin (2x5) **`JCTL`** (MPU Remote Debug) header.
3. Place a jumper bridging **Pin 1 (`GND`)** and **Pin 2 (`FORCED_USB_BOOT_N`)**.
4. Connect the external power supply.
5. Connect the USB-C data cable between the host computer and the VENTUNO Q.
6. Remove the jumper once powered and connected (the SoC remains in EDL mode until power-cycled).

## 3. Verify EDL USB Enumeration (Read-Only)

On the host machine, verify the Qualcomm EDL USB device (`05c6:9008`) appears:

```bash
lsusb | grep -i '05c6:9008\|qualcomm'
```

## 4. Reflashing (Requires User Approval)

Once EDL enumeration is verified and the user explicitly confirms data loss is acceptable, use `arduino-flasher-cli` on the host machine to flash the official VENTUNO Q image. Always verify the exact target image path and CLI flags (`arduino-flasher-cli --help`) before running.
