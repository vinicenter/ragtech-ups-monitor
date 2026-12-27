# Ragtech UPS Monitor

A Python-based monitoring solution for Ragtech UPS systems with serial communication support. This tool monitors UPS status and sends alerts to Uptime Kuma and Home Assistant.

This script was only tested with Ragtech 1200VA UPS, but it may work with other models as well, maybe with some adjustments.
This script only works if the UPS is connected via serial (USB). It does not support network monitoring.

If you have tested this with other models, please open an issue or PR.
Share with the community!

## Features

- 📊 Real-time UPS monitoring via serial communication
- 🔋 Battery voltage and charge percentage tracking
- 🌡️ Temperature monitoring
- ⚡ Load usage detection
- 🔌 Input AC voltage monitoring
- 📢 Uptime Kuma integration for status notifications
- 🏠 Home Assistant webhook support for metrics
- 🐳 Docker support with Docker Compose

## Monitored Metrics

- **UPS Status**: Online, On Battery, Low Battery, Replace Battery
- **Battery Percentage**: Current charge level
- **Battery Voltage**: Voltage measurement
- **Input Voltage (AC)**: AC input voltage from the mains
- **Load**: Current load on the UPS
- **Temperature**: UPS temperature

## Requirements

- Python 3.12+ (or Docker)
- Serial connection to Ragtech UPS
- (Optional) Uptime Kuma instance
- (Optional) Home Assistant instance

## Installation

### Docker Compose (Recommended)

#### Option 1: Using Pre-built Image

1. Create a directory and download the configuration files:
```bash
mkdir ragtech-ups-monitor && cd ragtech-ups-monitor
wget https://raw.githubusercontent.com/vinicenter/ragtech-ups-monitor/main/docker-compose.yml
wget https://raw.githubusercontent.com/vinicenter/ragtech-ups-monitor/main/.env.example
cp .env.example .env
```

2. Update `docker-compose.yml` to use the pre-built image:
```yaml
services:
  ups-monitor:
    image: vinicenter/ragtech-ups-monitor:latest
    container_name: ragtech-ups-monitor
    restart: unless-stopped
    volumes:
      - /dev:/dev
    env_file:
      - .env
    privileged: true
```

3. Configure your `.env` file and start the service:
```bash
docker-compose up -d
```

#### Option 2: Building from Source

1. Clone the repository:
```bash
git clone https://github.com/vinicenter/ragtech-ups-monitor.git
cd ragtech-ups-monitor
```

2. Copy the example environment file:
```bash
cp .env.example .env
```

3. Edit `.env` with your configuration:
```env
# Serial port where the UPS is connected
SERIAL_PORT=/dev/ttyACM0

# Baud rate for serial communication
BAUD_RATE=2560

# Timeout for serial communication in seconds
TIMEOUT=0.1

# Hex command to request UPS data
# Tested value for Ragtech 1200VA: AA0400801E9E
UPS_REQUEST_HEX=AA0400801E9E

# Enable/disable integrations
ENABLE_UPTIME_KUMA=true
ENABLE_HOME_ASSISTANT=true

# Your Uptime Kuma push URL
UPTIME_KUMA_URL=https://uptimekuma.example.com/api/push/YOUR_PUSH_KEY

# Your Home Assistant webhook URL
HA_WEBHOOK_URL=https://homeassistant.example.com/api/webhook/YOUR_WEBHOOK_ID
```

4. Adjust `SERIAL_PORT` in `.env` if needed (default is `/dev/ttyACM0`)

5. Start the service:
```bash
docker-compose up -d
```

6. View logs:
```bash
docker-compose logs -f
```

### Manual Installation

1. Install dependencies:
```bash
pip install -r requirements.txt
```

2. Set environment variables or create a `.env` file.

3. Run the monitor:
```bash
python main.py
```

## Configuration

### Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `SERIAL_PORT` | No | `/dev/ttyACM0` | Serial port where UPS is connected |
| `BAUD_RATE` | No | `2560` | Baud rate for serial communication |
| `TIMEOUT` | No | `0.1` | Timeout for serial communication (seconds) |
| `UPS_REQUEST_HEX` | **Yes** | - | Hex command to request UPS data |
| `ENABLE_UPTIME_KUMA` | No | `true` | Enable Uptime Kuma integration |
| `ENABLE_HOME_ASSISTANT` | No | `true` | Enable Home Assistant integration |
| `POLL_INTERVAL` | No | `2` | Seconds between readings of the UPS |
| `KUMA_INTERVAL` | No | `10` | Seconds between heartbeats sent to Uptime Kuma |
| `HA_INTERVAL` | No | `10` | Seconds between updates sent to Home Assistant |
| `STALE_AFTER` | No | `60` | Seconds without a valid reading before reporting `down` |
| `LOG_LEVEL` | No | `INFO` | Use `DEBUG` to log every reading |
| `UPTIME_KUMA_URL` | No* | - | Uptime Kuma push URL |
| `HA_WEBHOOK_URL` | No* | - | Home Assistant webhook URL |

\* Required if the corresponding integration is enabled

### Finding Your Serial Port

On Linux:
```bash
# List all serial devices
ls /dev/tty*

# Or use dmesg after connecting the UPS
dmesg | grep tty
```

Common ports: `/dev/ttyUSB0`, `/dev/ttyACM0`, `/dev/ttyS0`

The number can change when the UPS is reconnected (`ttyACM0` becomes `ttyACM1`). To avoid that, set
`SERIAL_PORT` to its stable name, listed by:
```bash
ls -l /dev/serial/by-id/
```

### Finding the UPS Request Hex

The `UPS_REQUEST_HEX` value is specific to your UPS model. For Ragtech 1200VA, use: `AA0400801E9E`

If you have a different model, you may need to debug the protocol and find the correct command.
Maybe even modify the code to suit your model.
If you have tested other models, please open an issue or PR to share it with the community!

## Docker Compose Examples

### Basic Setup
```yaml
services:
  ups-monitor:
    build: .
    container_name: ragtech-ups-monitor
    restart: unless-stopped
    volumes:
      - /dev:/dev
    environment:
      - SERIAL_PORT=/dev/ttyACM0
      - BAUD_RATE=2560
      - UPS_REQUEST_HEX=AA0400801E9E
      - ENABLE_UPTIME_KUMA=true
      - ENABLE_HOME_ASSISTANT=true
      - UPTIME_KUMA_URL=https://uptimekuma.example.com/api/push/abc123
      - HA_WEBHOOK_URL=https://homeassistant.example.com/api/webhook/xyz789
    privileged: true
```

### With Pre-built Image
```yaml
services:
  ups-monitor:
    image: vinicenter/ragtech-ups-monitor:latest
    container_name: ragtech-ups-monitor
    restart: unless-stopped
    volumes:
      - /dev:/dev
    env_file:
      - .env
    privileged: true
```

### Multiple UPS Monitoring
```yaml
services:
  ups-monitor-1:
    build: .
    container_name: ups-monitor-1
    restart: unless-stopped
    volumes:
      - /dev:/dev
    environment:
      - SERIAL_PORT=/dev/ttyACM0
      - UPS_REQUEST_HEX=AA0400801E9E
      - UPTIME_KUMA_URL=https://uptimekuma.example.com/api/push/ups1
      - HA_WEBHOOK_URL=https://homeassistant.example.com/api/webhook/ups1
    privileged: true

  ups-monitor-2:
    build: .
    container_name: ups-monitor-2
    restart: unless-stopped
    volumes:
      - /dev:/dev
    environment:
      - SERIAL_PORT=/dev/ttyUSB1
      - UPS_REQUEST_HEX=AA0400801E9E
      - UPTIME_KUMA_URL=https://uptimekuma.example.com/api/push/ups2
      - HA_WEBHOOK_URL=https://homeassistant.example.com/api/webhook/ups2
    privileged: true
```

## Integrations

### Uptime Kuma

1. Create a new Push monitor in Uptime Kuma
2. Copy the push URL
3. Set it as `UPTIME_KUMA_URL` in your environment

The monitor will send:
- `status=up` with `msg=ok` when UPS is online
- `status=down` with the UPS status when on battery or having issues
- `status=down` with `No data from the UPS (<reason>)` when there is no valid reading for `STALE_AFTER` seconds

A heartbeat is sent every `KUMA_INTERVAL` seconds, and immediately when the status changes. A change
of status is only reported after two equal readings in a row.

If Uptime Kuma runs in the same Docker network, prefer its internal address
(`http://uptimekuma:3001/api/push/YOUR_PUSH_KEY`, where `uptimekuma` is the container name), so that
heartbeats do not depend on DNS, the reverse proxy or certificates.

### Home Assistant

1. Add the webhook template sensor configuration to your `configuration.yaml`:

```yaml
template:
  - trigger:
      - platform: webhook
        webhook_id: YOUR_WEBHOOK_ID  # Choose a unique ID (e.g., "ups_monitor_data")
        allowed_methods:
          - POST
        local_only: true
    sensor:
      - name: "UPS Temperature"
        state: "{{ trigger.json.temperature }}"
        unit_of_measurement: "°C"

      - name: "UPS Load"
        state: "{{ trigger.json.load }}"
        unit_of_measurement: "%"

      - name: "UPS Battery Percentage"
        state: "{{ trigger.json.battery_percentage }}"
        unit_of_measurement: "%"

      - name: "UPS Status"
        state: "{{ trigger.json.status }}"

      - name: "UPS Battery Voltage"
        state: "{{ trigger.json.battery_voltage }}"
        unit_of_measurement: "V"

      - name: "UPS Input Voltage"
        state: "{{ trigger.json.input_voltage }}"
        unit_of_measurement: "V"
```

2. Restart Home Assistant to load the webhook

3. The webhook URL will be constructed as:
```
http://YOUR_HOME_ASSISTANT_IP:8123/api/webhook/YOUR_WEBHOOK_ID
```

For example, if your `webhook_id` is `ups_monitor_data`:
```
http://192.168.1.100:8123/api/webhook/ups_monitor_data
```

4. Set this URL as `HA_WEBHOOK_URL` in your `.env` file

**Security Notes:**
- The `local_only: true` setting restricts webhook access to local network only
- Choose a unique and hard-to-guess `webhook_id` for additional security
- If exposing Home Assistant externally, use HTTPS and consider authentication
- Never expose webhook IDs publicly or commit them to version control

The monitor sends a JSON payload with all metrics:
```json
{
  "status": "Online",
  "battery_percentage": 100,
  "battery_voltage": 13.5,
  "input_voltage": 220,
  "load": 25,
  "temperature": 28
}
```

After configuration, you'll have the following sensors available:
- `sensor.ups_temperature`
- `sensor.ups_load`
- `sensor.ups_battery_percentage`
- `sensor.ups_status`
- `sensor.ups_battery_voltage`
- `sensor.ups_input_voltage`

You can use these sensors in automations, dashboards, and other Home Assistant integrations.

## Troubleshooting

### "No heartbeat in the time window"

Uptime Kuma writes this message itself when no push arrives in time. Problems with the UPS are reported
as `No data from the UPS (...)` instead, so look at:

1. Is the container running? `docker ps -a --filter name=ragtech-ups-monitor`
2. Are pushes being rejected or failing? `docker logs ragtech-ups-monitor 2>&1 | grep "Uptime Kuma"`
3. Is the "Heartbeat Interval" of the monitor at least 3 times `KUMA_INTERVAL`? 60 seconds is a good value.
4. Was the UPS already `down`? Uptime Kuma also uses this text while the last push was `down`, for
   example during a power outage, if the monitor has "Retries" or "Resend Notification" above 0.
   Set both to 0: the monitor already filters brief failures.

### Permission Denied on Serial Port

If running without Docker:
```bash
sudo usermod -a -G dialout $USER
# Log out and back in
```

If using Docker, ensure `privileged: true` is set in docker-compose.yml.

### No Data Received

1. Verify the serial port is correct: `ls -l /dev/ttyACM* /dev/ttyUSB*`
2. Check the baud rate matches your UPS model
3. Verify the `UPS_REQUEST_HEX` value is correct
4. Check connections and cables

### Container Keeps Restarting

Check logs:
```bash
docker-compose logs ups-monitor
```

Common issues:
- Missing `UPS_REQUEST_HEX` environment variable
- Invalid value in a numeric variable or URL (the log says which one)

A missing or disconnected UPS does not stop the container: it keeps trying to reconnect,
and restarts itself after 5 minutes without the serial port.

## License

MIT License - feel free to use and modify as needed.

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

### Running the Tests

```bash
pip install -r requirements.txt pytest
pytest
```

### Building and Publishing the Docker Image

To build and push the multi-architecture Docker image:

```bash
docker buildx create --name multi --use
docker buildx build \
  --platform linux/amd64,linux/arm64 \
  -t vinicenter/ragtech-ups-monitor \
  --push .
```

## Tested Hardware

- ✅ Ragtech 1200VA UPS (Request Hex: `AA0400801E9E`)

If you've tested this with other models, please open an issue or PR to update this list!

## Support

For issues and questions, please open an issue on GitHub.
