# ROS 2 CLI Debugging Cheatsheet

Practical, bounded commands for inspecting live ROS 2 graphs (`ros2 node`, `ros2 topic`, `ros2 service`, `ros2 doctor`, `ros2 interface`, and `ros2 param`) over SSH or locally on edge targets.

## Environment Sourcing and Daemon Hygiene

Always source the ROS 2 distribution and any workspace overlay in every new shell or SSH command before running `ros2`:

```bash
source /opt/ros/${ROS_DISTRO:-jazzy}/setup.bash
[ -f ~/ws/install/setup.bash ] && source ~/ws/install/setup.bash
```

The background `ros2` daemon caches discovery state. If graph output looks stale or you changed `ROS_DOMAIN_ID` / `RMW_IMPLEMENTATION`, restart the daemon or bypass it with `--no-daemon`:

```bash
ros2 daemon status
ros2 daemon stop && ros2 daemon start
ros2 topic list -t --no-daemon
```

## Inspecting Nodes (`ros2 node`)

List active nodes (add `--all` to include hidden `_ros2cli_*` nodes) and inspect one node's endpoints:

```bash
ros2 node list
ros2 node list --all
ros2 node info /my_node
```

`ros2 node info` lists:
- Subscribers and Publishers (with message types)
- Service Servers and Service Clients
- Action Servers and Action Clients

Duplicate node names in `ros2 node list` indicate two instances fighting over the same graph namespace; verify processes with `pgrep -af <node_name>`.

## Debugging Topics and QoS (`ros2 topic`)

### Discovery and Endpoint QoS Inspection

```bash
ros2 topic list -t                     # Topic names + message types
ros2 topic list -v                     # Grouped by publishers/subscribers with counts
ros2 topic find sensor_msgs/msg/Image  # Topics matching a specific type
ros2 topic info /my_topic --verbose    # Publisher/subscriber count, node names, GIDs, full QoS
```

Look at the `Reliability:` and `Durability:` lines under every Publisher and Subscriber in `ros2 topic info <topic> --verbose` whenever `Publisher count > 0` yet no data arrives.

### Measuring Rate, Bandwidth, and Delay

Always bound streaming CLI commands with `timeout` when scripting or operating remotely:

```bash
timeout 8 ros2 topic hz --window 30 /my_topic
timeout 8 ros2 topic hz --qos-reliability best_effort --window 30 /camera/image_raw
timeout 8 ros2 topic bw /camera/image_raw/compressed
timeout 8 ros2 topic delay /imu/data
```

- `--window N` averages over `N` received messages; on a 10 Hz topic, `--window 30` fills in ~3 s, whereas `--window 100` cannot fill inside a 5 s timeout.
- Inspect `min` and `max` deltas alongside `average rate` to spot stalling or CPU-starved publishers.

### Sampling and Publishing Bounded Messages

```bash
# Sample one message; omit giant pixel/pointcloud arrays
timeout 5 ros2 topic echo --once --no-arr /camera/image_raw/compressed

# Match sensor BEST_EFFORT or latched TRANSIENT_LOCAL publishers
timeout 5 ros2 topic echo --once --qos-reliability best_effort /scan
timeout 5 ros2 topic echo --once --qos-durability transient_local /map

# Publish a single test message
ros2 topic pub --once /cmd std_msgs/msg/String '{data: "ping"}'
```

Check `header.stamp` against `date +%s` to verify data is fresh rather than replaying a stale buffer.

## Debugging Services and Message Definitions (`ros2 service` / `ros2 interface`)

```bash
ros2 service list -t
ros2 service type /my_service
ros2 service find std_srvs/srv/SetBool
ros2 interface show std_srvs/srv/SetBool
ros2 interface proto std_srvs/srv/SetBool
```

Call a service with YAML arguments (only call state-changing services intentionally):

```bash
ros2 service call /enable_motor std_srvs/srv/SetBool '{data: true}'
```

If `ros2 service call` hangs, verify the server node is alive (`ros2 node info <node>`), `ROS_DOMAIN_ID` matches, and neither side has a `RELIABLE` QoS or firewall drop on DDS unicast ports.

## System Diagnostics with `ros2 doctor`

`ros2 doctor` (alias `ros2 wtf`) inspects ROS environment variables, RMW middleware, network interfaces, package versions, and live topic pub/sub mismatches:

```bash
ros2 doctor                           # Quick summary check
ros2 doctor --report                  # Full diagnostic report (env, network, middleware, topics)
ros2 doctor --report-failed           # Only failed or warned checks
```

Use `--report` when troubleshooting cross-host discovery: it surfaces mismatched multicast interfaces, `ROS_DOMAIN_ID`, active `RMW_IMPLEMENTATION`, and unsubscribed or incompatible topics.

## Parameters, Actions, and Rosbag Quick Reference

```bash
# Parameters
ros2 param list /my_node
ros2 param get /my_node use_sim_time
ros2 param dump /my_node
ros2 param set /my_node rate_hz 10.0

# Actions
ros2 action list -t
ros2 action info /navigate_to_pose

# Rosbag2 (check disk with `df -h` before recording)
ros2 bag info ./my_bag
ros2 bag record -o ./my_bag /odom /imu/data
ros2 bag play ./my_bag --rate 1.0
```
