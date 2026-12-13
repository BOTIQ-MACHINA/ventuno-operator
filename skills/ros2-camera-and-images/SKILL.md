---
name: ros2-camera-and-images
description: Use when a ROS 2 camera topic is empty, a snapshot fails, or image bandwidth saturates an edge link. Covers compressed vs raw images, QoS, and republishing.
---

# ROS 2 cameras and images — get a frame, know its cost

## Raw vs compressed is a bandwidth decision

`sensor_msgs/Image` carries uncompressed pixels; `sensor_msgs/CompressedImage` carries a JPEG
or PNG payload. The difference is not cosmetic:

| Shape | One frame | At 5 Hz |
|---|---|---|
| `Image`, 400×300, `rgb8` | 400 × 300 × 3 = **360,000 B** | ~1.8 MB/s (14.4 Mbit/s) |
| `CompressedImage`, same view, JPEG q85 | **~28.5 kB** | ~142 kB/s (1.14 Mbit/s) |

Same camera, ~13× the wire cost. On a wireless or metered edge link that is the difference
between a working edge pipeline and a starved one — and a starved bus does not fail loudly, it
makes every other topic's rate sag.

## Inspecting and capturing an image topic via bash

Check the topic's actual message type from the graph instead of guessing, because a raw `Image`
and a `CompressedImage` need different handling:

```bash
source /opt/ros/${ROS_DISTRO:-jazzy}/setup.bash
ros2 topic list -t | grep -i image
ros2 topic info /camera/image_raw/compressed --verbose
```

- **`sensor_msgs/msg/CompressedImage`** — payload is already JPEG or PNG. You can sample one
  header/metadata check or extract bytes with `ros2 topic echo --once --no-arr` (for metadata) or a
  bounded `rclpy` one-shot script matching the publisher's QoS.
- **`sensor_msgs/msg/Image`** (raw) — inspect `encoding` (`rgb8`, `bgr8`, `rgba8`, `bgra8`, `mono8`,
  `yuyv`), `height`, `width`, `step` (row stride), and `header.stamp`. If decoding on the board to
  JPEG (`q85`), verify `numpy` and Pillow are importable by `python3` and downscale/drop chroma
  pairs on `yuyv` before colour conversion; refuse mismatched encodings or payloads shorter than
  `height × step` instead of guessing.

## When raw is still worth republishing

Republishing raw to compressed is the right fix for bandwidth: raw `Image` costs roughly 13× the
bytes of the same view as JPEG (table above), and every subscriber downstream pays that.
Republish once on the board:

```bash
ros2 run image_transport republish raw in:=/camera/image_raw \
    compressed out:=/camera/image_raw/compressed
```

Topic naming that follows the `image_transport` convention (`/camera/image_raw/compressed`)
means most ROS tooling finds the compressed form without configuration.

## Empty camera topic: check in this order

1. **Publishers exist?** `ros2 topic info <topic> --verbose` — a camera node that started but
   never opened `/dev/video*` or MIPI-CSI shows `Publisher count: 0` while the node itself is alive
   in `ros2 node list`.
2. **QoS.** Sensor drivers are usually `BEST_EFFORT`; a default `RELIABLE` subscriber (`ros2 topic
   echo` without QoS flags) receives nothing at all. Re-test with `--qos-reliability best_effort`.
   See `ros2-graph-triage` for details.
3. **Is the topic the one you think?** Compressed topics are separate topics, often under a
   namespace (`/left/camera/image_raw/compressed`). List with `ros2 topic list -t`, do not assume.
4. **Bandwidth.** A raw stream pinning the link shows up as *other* topics dropping rate —
   look at the whole graph and host CPU (`uptime; top -bn1 | head -15`), not only the camera.

## Freshness beats presence

A frame arriving at a healthy rate can still be stale: check `header.stamp` against the board's
clock (`date +%s`):

```bash
ros2 topic echo --once --no-arr --qos-reliability best_effort /camera/image_raw/compressed
```

A camera re-publishing its last good buffer looks perfect in every rate check and useless in
practice. Compare `header.stamp` to current time — and if the board's clock is unsynchronised,
sample two frames one second apart and verify `stamp` advances.

## Cost discipline

Grabbing frames continuously through an agent is expensive in bytes and attention. Snapshot on
demand, keep the compressed topic at the lowest rate that serves the task (2 Hz is enough for
inspection dashboards), and never stream raw video through a chat channel.
