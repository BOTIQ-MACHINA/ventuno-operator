# ROS 2 on the VENTUNO Q Edge

Running ROS 2 on an edge SBC requires explicit environment sourcing, disciplined DDS discovery settings, compatible QoS profiles, and tight image bandwidth control.

## 1. Environment Sourcing

Every new shell or SSH command must source the ROS 2 distribution and any workspace overlay containing custom messages (`msg`/`srv`):

```bash
source /opt/ros/${ROS_DISTRO:-jazzy}/setup.bash
[ -f ~/ws/install/setup.bash ] && source ~/ws/install/setup.bash
```

Without the overlay sourced, `ros2 topic list` may still show topic names while `ros2 topic echo` fails with unknown message type errors.

## 2. DDS Discovery & Domain Isolation

- **`ROS_DOMAIN_ID`:** Default is `0`. Two hosts only discover each other if they share the exact same `ROS_DOMAIN_ID`.
- **`ROS_LOCALHOST_ONLY=1`:** Restricts DDS traffic to loopback (`lo`). Check `env | grep ROS_` whenever a remote workstation cannot see topics that appear locally on the VENTUNO Q.
- **Multi-homed interfaces:** The VENTUNO Q has 2.5 GbE Ethernet (`eth0`/`enP*`) and Wi-Fi 6 (`wlan0`). Pin the DDS interface via FastDDS/CycloneDDS XML config if discovery leaks onto the wrong link or saturates Wi-Fi.

## 3. QoS Compatibility

Matching topic names and types is **not** enough for messages to flow:

- Sensor and camera drivers usually publish with **`BEST_EFFORT`** reliability.
- `ros2 topic echo` and default subscribers often request **`RELIABLE`** reliability.
- A `RELIABLE` subscriber cannot receive from a `BEST_EFFORT` publisher; DDS drops messages silently with zero runtime error on either endpoint.

Inspect offered vs requested QoS on any topic:

```bash
ros2 topic info /camera/image_raw/compressed --verbose
```

Use `--qos-reliability best_effort` with `ros2 topic echo` / `ros2 topic hz` when measuring sensor topics, and check **`TRANSIENT_LOCAL`** vs **`VOLATILE`** durability (`TRANSIENT_LOCAL` topics with 0 active subscribers are valid latched state topics, not orphaned publishers).

## 4. Camera Bandwidth: Raw vs Compressed

Uncompressed frames saturate edge CPU and wireless links fast:

- `sensor_msgs/Image` (`400x300 rgb8`): `360,000 B/frame` (~`1.8 MB/s` = `14.4 Mbit/s` at 5 Hz)
- `sensor_msgs/CompressedImage` (JPEG q85): `~28 KB/frame` (~`142 kB/s` = `1.14 Mbit/s` at 5 Hz)

That is roughly a **13x wire-cost difference**. Republish raw streams once on the board when downstream consumers or dashboards need frames:

```bash
ros2 run image_transport republish raw in:=/camera/image_raw \
  compressed out:=/camera/image_raw/compressed
```

Always check host CPU load (`uptime; nproc; top -bn1 | head -15`) if topic rates look lower than expected; CPU starvation from high-rate raw image encoding or heavy Python callbacks distorts every `ros2 topic hz` measurement on the board.
