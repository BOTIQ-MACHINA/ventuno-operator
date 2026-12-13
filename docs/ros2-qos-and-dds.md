# ROS 2 QoS Policies, DDS Discovery, and RMW Configuration

This guide covers Quality of Service (QoS) compatibility rules, DDS discovery behavior (`ROS_DOMAIN_ID`, discovery range, static peers), and RMW middleware tuning (`rmw_fastrtps_cpp` / `rmw_cyclonedds_cpp`) for ROS 2 edge deployments.

## QoS Reliability and Durability Compatibility

In ROS 2 / DDS, endpoints must match on topic name, message type, **and** compatible QoS policies. Incompatible QoS pairs connect at the discovery layer without raising runtime exceptions, then silently deliver zero messages.

### Reliability (`RELIABLE` vs `BEST_EFFORT`)

- **`RELIABLE`**: DDS acknowledges and retransmits dropped packets while endpoints remain matched. Use for commands, state transitions, transforms (`/tf_static`), and critical events.
- **`BEST_EFFORT`**: Sends each sample once without retransmission. Use for high-rate sensors (cameras, LiDAR, IMU) where stale retransmissions hurt latency more than an occasional dropped frame.

| Publisher (Offered) | Subscriber (Requested) | Result |
|---|---|---|
| `RELIABLE` | `RELIABLE` | Compatible |
| `RELIABLE` | `BEST_EFFORT` | Compatible |
| `BEST_EFFORT` | `RELIABLE` | **Incompatible** (0 messages delivered; DDS reports `RELIABILITY`) |
| `BEST_EFFORT` | `BEST_EFFORT` | Compatible |

### Durability (`VOLATILE` vs `TRANSIENT_LOCAL`)

- **`VOLATILE`**: Publishers do not retain past samples; late-joining subscribers only receive messages published after matching.
- **`TRANSIENT_LOCAL`**: Publishers retain recent samples (up to History `depth`) in memory and replay them to late-joining subscribers. Common for `/map`, `/robot_description`, and latched configuration topics.

| Publisher (Offered) | Subscriber (Requested) | Result |
|---|---|---|
| `TRANSIENT_LOCAL` | `TRANSIENT_LOCAL` | Compatible (late joiners receive retained history) |
| `TRANSIENT_LOCAL` | `VOLATILE` | Compatible |
| `VOLATILE` | `TRANSIENT_LOCAL` | **Incompatible** (0 messages delivered; DDS reports `DURABILITY`) |
| `VOLATILE` | `VOLATILE` | Compatible |

### History, Depth, Deadline, and Liveliness

- **History (`KEEP_LAST` vs `KEEP_ALL`)**: `KEEP_LAST` retains at most `depth` samples in the send/receive queue; `KEEP_ALL` attempts to retain all samples subject to resource limits. A latched state topic typically uses `TRANSIENT_LOCAL` + `KEEP_LAST(1)`.
- **Deadline**: Maximum expected period between consecutive samples. Compatible only when offered period <= requested period.
- **Lifespan**: Duration after which a message expires and is purged from a `TRANSIENT_LOCAL` history buffer before delivery to late joiners.
- **Liveliness (`AUTOMATIC` vs `MANUAL_BY_TOPIC`)**: Signals whether a node/publisher is alive; compatible only when offered lease duration <= requested lease duration.

### Built-in QoS Profiles

- **`SensorDataQoS`**: `BEST_EFFORT`, `VOLATILE`, `KEEP_LAST` (small queue, e.g. `depth=5`). Standard for camera/IMU/scan drivers.
- **`SystemDefaultsQoS`**: `RELIABLE`, `VOLATILE`, `KEEP_LAST`. Default for `ros2 topic echo` / `ros2 topic hz` unless overridden via `--qos-*` flags.
- **`ServicesQoS` / `ParametersQoS`**: `RELIABLE`, `VOLATILE` (service and parameter traffic require reliable delivery).

Inspect offered vs requested QoS on any live topic:

```bash
ros2 topic info /camera/image_raw --verbose
```

## DDS Discovery and `ROS_DOMAIN_ID`

DDS endpoints discover each other automatically via SPDP/SEDP multicast announcements unless restricted by domain ID, discovery range, or interface filters.

### `ROS_DOMAIN_ID`

- Default is `0`. Two processes only discover each other if they share the exact same `ROS_DOMAIN_ID`.
- On Linux, DDS derives UDP ports from `7400 + 250 * ROS_DOMAIN_ID`. Keep `ROS_DOMAIN_ID` within **`0`–`101`** so discovery/unicast ports stay below the Linux ephemeral port range (`32768–60999`).

```bash
export ROS_DOMAIN_ID=42
```

### Discovery Scope: `ROS_LOCALHOST_ONLY`, `ROS_AUTOMATIC_DISCOVERY_RANGE`, and `ROS_STATIC_PEERS`

- **ROS 2 Humble / older**:
  - `ROS_LOCALHOST_ONLY=1` confines DDS discovery and traffic to the loopback interface (`lo`).
- **ROS 2 Jazzy and newer** (`ROS_LOCALHOST_ONLY` is deprecated):
  - `ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET` (default): automatic multicast discovery on the local subnet.
  - `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`: confine discovery to the local host only.
  - `ROS_AUTOMATIC_DISCOVERY_RANGE=OFF`: disable automatic multicast discovery; pair with `ROS_STATIC_PEERS`.
  - `ROS_STATIC_PEERS="192.168.10.20;10.0.0.5"`: semicolon-separated unicast peer IPs/hostnames for routed subnets or Wi-Fi networks that drop UDP multicast.

### Multi-Homed Edge Interfaces and Daemon Cache

- Edge boards often have Ethernet (`eth0` / `enP*`), Wi-Fi (`wlan0`), and virtual/container bridges (`docker0`). Unfiltered DDS announces every address and can leak large streams onto Wi-Fi or fail across unreachable bridges.
- Changing `ROS_DOMAIN_ID`, `RMW_IMPLEMENTATION`, or discovery variables does **not** update an already-running `ros2` CLI daemon. Always reset the daemon after environment changes:

```bash
ros2 daemon stop && ros2 daemon start
```

## RMW Implementations (`rmw_fastrtps_cpp` and `rmw_cyclonedds_cpp`)

Select the DDS middleware per shell with `RMW_IMPLEMENTATION` (verify installed packages first):

```bash
export RMW_IMPLEMENTATION=rmw_fastrtps_cpp
# or
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
```

### Fast DDS (`rmw_fastrtps_cpp`)

- Point to a custom XML profile with `FASTRTPS_DEFAULT_PROFILES_FILE=/path/to/fastdds.xml` (and `RMW_FASTRTPS_USE_QOS_FROM_XML=1` to allow XML QoS overrides).
- If shared memory (`SHM`) causes hangs across containers or different UIDs without shared `/dev/shm`, force UDP transport:

```bash
export FASTDDS_BUILTIN_TRANSPORTS=UDPv4
```

- Use `<interfaceWhiteList>` inside the Fast DDS `<transport_descriptors>` profile to pin traffic to a specific NIC (for example `eth0`).

### Cyclone DDS (`rmw_cyclonedds_cpp`)

- Point to a custom XML config with `CYCLONEDDS_URI=file:///path/to/cyclonedds.xml` (or inline XML).
- Pin the active interface and configure unicast peers when multicast is blocked:

```xml
<CycloneDDS xmlns="https://cdds.io/config">
  <Domain>
    <General>
      <Interfaces>
        <NetworkInterface name="eth0" priority="default" multicast="default"/>
      </Interfaces>
    </General>
  </Domain>
</CycloneDDS>
```

## Quick Environment Verification Checklist

Run these read-only checks whenever nodes cannot see each other:

```bash
env | grep -E '^(ROS_|RMW_|FASTDDS|FASTRTPS|CYCLONEDDS)'
ip -br addr
ros2 doctor --report | head -n 60
ros2 node list --no-daemon
```
