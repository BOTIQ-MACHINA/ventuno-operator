---
name: ventuno-bringup
description: Use for initial VENTUNO Q board bring-up, SSH connectivity, OS/disk/memory/thermal health checks, NVMe verification, and MCU bridge or App Lab system checks.
---

# VENTUNO Q Bring-Up & Health Triage

Start read-only. Gather hard numbers on OS, storage, memory, thermals, and App Lab status before changing configuration.

## 1. Identity, Uptime, and Resource Headroom

```bash
uname -a
cat /etc/os-release | head -n 6
uptime
free -h
df -h
```

Watch for:
- Root/eMMC usage >85% on the 64 GB onboard eMMC (`df -h /`).
- M.2 2230 NVMe SSD presence and mount status if expected (`lsblk -f`, `nvme list` if installed).
- Unexpected swap thrashing or low free RAM when local AI or Docker bricks are running.

## 2. Thermals & Throttling

```bash
for z in /sys/class/thermal/thermal_zone*; do
  echo "$(basename "$z"): $(cat "$z/type" 2>/dev/null) = $(cat "$z/temp" 2>/dev/null)"
done
```

Temperatures are reported in millidegrees Celsius (e.g. `55000` = 55.0 C). Sustained temps >85 C under NPU/CPU load indicate inadequate airflow or heatsink contact.

## 3. Networking & Interfaces

```bash
ip -br addr
ethtool eth0 2>/dev/null | grep -E 'Speed|Link detected' || true
```

Confirm whether traffic is running over the 2.5 GbE RJ45 port or Wi-Fi 6 (`wlan0`), and check DNS/gateway reachability (`ip route`).

## 4. App Lab & MCU Bridge Health

```bash
arduino-app-cli version
arduino-app-cli system check
arduino-app-cli app ps
```

- If `arduino-app-cli system check` fails on Docker, inspect `systemctl status docker` before debugging individual apps.
- Check kernel messages for MCU RPC bridge, USB-C PD, or storage errors:

```bash
dmesg -T | tail -n 40
```

## 5. Persistent Services & Logs

Prefer `systemd` services for production workloads and inspect failing units with:

```bash
systemctl --failed
journalctl -p err -n 30 --no-pager
```

Only propose `reboot` or package changes after sharing observed diagnostics and getting user approval.
