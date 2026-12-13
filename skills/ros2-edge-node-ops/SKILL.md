---
name: ros2-edge-node-ops
description: Use when running, restarting or debugging ROS 2 nodes on an edge device over SSH. Keeps a node alive across disconnects and proves it works instead of assuming it.
---

# ROS 2 node operations on an edge device over SSH

> **Read-only first.** Inspect processes, graphs, rates, and logs before starting, stopping,
> killing, or restarting any node. Get explicit user approval before stopping or restarting
> production nodes.

## A process that is running is not a node that works

The cheapest false positive in robotics is `systemctl status` or `pgrep` saying the node is up.
A node can be alive and still be doing nothing useful: subscribed to a topic nobody publishes
(`dead_input`), publishing into a topic nobody subscribes to (`dead_output`), or holding a
device handle it never reads. Always finish with a graph check, not a process check:

```bash
source /opt/ros/${ROS_DISTRO:-jazzy}/setup.bash
ros2 node list && ros2 topic list -t                 # is my node there, and what topics exist?
ros2 topic info <topic> --verbose                    # publishers, subscribers, QoS
ros2 topic hz --window 30 <topic>                    # is it actually moving messages?
ros2 topic echo --once --no-arr <topic>              # is the content fresh (header.stamp) and shaped right?
```

## Survive the SSH session

A bare `ros2 run pkg node` launched inside a transient command dies when the SSH connection drops.
For interactive long-running nodes, run inside a terminal multiplexer (`tmux`) on the device:

```bash
tmux new -d -s edge_ros "source /opt/ros/${ROS_DISTRO:-jazzy}/setup.bash && ros2 run pkg node"
tmux ls                               # is it still there?
tmux attach -t edge_ros               # watch it (detach with ctrl-b d)
```

Keep the log somewhere you can read it after the fact — `tmux pipe-pane` or a redirect:

```bash
tmux new -d -s edge_ros "source /opt/ros/${ROS_DISTRO:-jazzy}/setup.bash && \
  ros2 run pkg node > /tmp/edge_ros.log 2>&1"
tail -n 50 /tmp/edge_ros.log
```

A redirect alone (`nohup ... &`) also survives, but then you have no attached console to debug
in — the multiplexer gives you both.

## Source the environment explicitly

Every command that touches `ros2` needs the distro sourced, and usually the workspace's overlay
too, which is where custom message types come from. Without the overlay, `ros2 topic list`
shows a bare graph and custom types appear as unknown — that is a sourcing problem, not a
broken build.

```bash
source /opt/ros/${ROS_DISTRO:-jazzy}/setup.bash
source ~/ws/install/setup.bash        # custom msg/srv types live here
```

## Restart without lying to yourself

1. Confirm whether an old process is running (`pgrep -af <node_or_pkg>`), because two instances
   of the same node name silently fight over topics and each looks half-alive.
2. With user approval, stop the old process cleanly and confirm it is gone (`pgrep -f`).
3. Start the new one under `tmux` (or its `systemd` unit).
4. Verify with `ros2 node list`, `ros2 topic info --verbose`, `ros2 topic hz`, and one sampled
   message (`ros2 topic echo --once`).
5. Only then report success. A restart "verified" by a PID is the same false positive as before.

## Do not trust rates on a saturated host

On an edge SBC, multiple nodes competing with high-rate JPEG/raw cameras on CPU cores will
distort every rate measurement: for example, six nodes competing with a 5 Hz JPEG camera can make
a genuinely 10 Hz talker measure ~6.3 Hz until the camera rate drops to 2 Hz, even though the
talker itself never changed.

So when rates look wrong on an edge device, check the load before you debug the node:

```bash
uptime; nproc; top -bn1 | head -15
```

and prefer one process per role, or a lower sensor rate, over tuning the code.

## Resource and watchdog habits

- Keep an eye on disk: rosbags and JPEG bursts fill onboard 64 GB eMMC quickly (`df -h`).
- A node that must survive reboots belongs in a `systemd` unit (or App Lab service), not in
  a `tmux` session — the multiplexer is for interactive work, the unit is for production.
- Log rotation matters more than log verbosity on an edge flash filesystem.
