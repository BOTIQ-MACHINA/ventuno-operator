---
name: ros2-graph-triage
description: Use when a ROS 2 topic is silent, a node looks alive but does nothing, or a rate reads wrong. Triage order that separates a dead publisher from a QoS mismatch from a discovery problem.
---

# ROS 2 graph triage — why is nothing coming out?

A ROS 2 graph fails in ways that all look identical from the outside: no data. This is the
order that separates them, cheapest test first. Every command here runs via `bash` on the target
with the ROS 2 distro sourced:

```bash
source /opt/ros/${ROS_DISTRO:-jazzy}/setup.bash
[ -f ~/ws/install/setup.bash ] && source ~/ws/install/setup.bash
```

## Health is six states, not two

Interpret every topic as one of six states (`live`, `silent`, `state`, `dead_input`, `dead_output`,
`unmeasured`). Reading them as merely "up or down" produces wrong conclusions:

- `state` — the publisher uses `TRANSIENT_LOCAL` durability and publishes on change. Zero subscribers
  is correct here: a late consumer still receives the current value. Do not report it as an orphan.
- `silent` — publisher and subscriber are connected (`Publisher count > 0` and `Subscription count > 0`),
  but no message arrived inside a short 2 s window. For an event-driven topic that is normal; confirm
  with `ros2 topic hz` over a longer window before calling it broken.
- `unmeasured` — no measurement exists: counts are missing, both counts are 0 (nothing is
  connected), or endpoints are connected but no rate sample came back. Not evidence of health, and
  never `live`.
- `live` — endpoints connected **and** a rate above 0 Hz measured in the sample window. If the rate
  is missing, the answer is `unmeasured`, not `live`.
- `dead_output` with `VOLATILE` durability — publishers > 0, subscribers == 0, and nothing is
  retained. Data is being produced and discarded.

For ROS 2 on VENTUNO Q reference questions (QoS, DDS, camera bandwidth), use
`vq-docs search "<query>"` and `vq-docs read <file> <start> <end>` rather than guessing.

## 1. Is the graph even populated?

Run `ros2 node list` and `ros2 topic list -t`, then `ros2 topic info <topic> --verbose` for the
topics of interest.

- `dead_input` — subscribers > 0, `Publisher count: 0`. The consumer is waiting forever and
  **still looks healthy in `ros2 node list`**. This is the most expensive failure to notice by
  eye because every process is up.
- `dead_output` — publishers > 0, `Subscription count: 0` (check durability: `VOLATILE` discards
  messages; `TRANSIENT_LOCAL` is latched `state`).
- `unmeasured` — counts unavailable or `0/0` endpoints, or no rate sample taken yet.

If `ros2 node list` fails (command not found, daemon/DDS error), that is an environment/sourcing
failure, not an empty graph — source `/opt/ros/$ROS_DISTRO/setup.bash` and workspace overlays
before triaging topics.

If `ros2 node list` succeeds and returns empty, stop triaging topics: check `env | grep ROS_` for
`ROS_DOMAIN_ID` / `ROS_LOCALHOST_ONLY` or blocked DDS discovery first.

## 2. Does it publish at all, and at what rate?

Measure receive rate with a bounded timeout and explicit window:

```bash
timeout 8 ros2 topic hz --window 30 <topic>
```

Two traps:
- **0 Hz with publishers > 0** is usually QoS, not a stopped node. Go to step 3.
- **A rate that reads low** is usually the measurement window, not the robot. `ros2 topic hz`
  averages over a *message count*, so a window of 50 on a 10 Hz topic needs 5 seconds to fill;
  sampling a 50-message window for only 5 s can read ~6.3–6.9 Hz on a publisher genuinely doing
  10.0 Hz. Use a window the measurement time can fill (e.g. `--window 30` for ~3 s on a 10 Hz
  topic) and inspect min/max alongside average — a stalling publisher hides inside an average.

## 3. QoS mismatch — the silent one

Matching topic names and types are **not** enough. Reliability is a compatibility contract:
a `RELIABLE` subscriber cannot receive from a `BEST_EFFORT` publisher, and no error is raised
to either side (20/20 messages arrive on a `BEST_EFFORT` subscriber while 0/20 arrive on a
`RELIABLE` subscriber, with DDS logging `Last incompatible policy: RELIABILITY`).

Sensor drivers default to `BEST_EFFORT`; `ros2 topic echo` and naive subscribers default to
`RELIABLE`. That is the classic "the camera publishes fine but my tool sees nothing". When a
rate reads 0 Hz with publishers > 0, inspect endpoints:

```bash
ros2 topic info <topic> --verbose
```

Compare each endpoint's `Reliability:` and `Durability:` lines, and re-measure with matched QoS:

```bash
timeout 8 ros2 topic hz --qos-reliability best_effort --window 30 <topic>
timeout 5 ros2 topic echo --once --qos-reliability best_effort <topic>
```

A `RELIABLE` subscriber should usually be changed to `BEST_EFFORT` (raising a wireless sensor
publisher to `RELIABLE` is usually the wrong direction).

## 4. Domain and discovery

Two machines only see each other with the same `ROS_DOMAIN_ID` (default `0`).
`ROS_LOCALHOST_ONLY=1` confines a process to loopback, so a node can run on the board and remain
invisible to a remote workstation. On multi-homed hosts (2.5 GbE + Wi-Fi 6), discovery can also
bind the wrong interface; check `env | grep -E 'ROS_|RMW_|FASTDDS|CYCLONEDDS'` and `ip -br addr`
before suspecting the node.

## 5. Read one message

Sample a single bounded message (`ros2 topic echo --once --no-arr <topic>` for big payloads, or
`--once` for small messages). Check `header.frame_id` and compare `header.stamp` against
`date +%s` to tell whether the pipeline is fresh (stamp within ~1 s) or replaying stale data
(stamp minutes old while rate looks healthy).

## Order to keep

1. graph populated? (environment, host, `ROS_DOMAIN_ID`, interface)
2. rate: 0, low, or right?
3. QoS endpoints compatible?
4. one message: fresh or stale?
5. only then read the node's logs.
