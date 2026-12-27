"""Publish simulated BME280 readings (random numbers) to MQTT.

Runs inside Docker (see docker-compose.yml) or directly on your laptop:

    python3 publisher.py                       # -> 127.0.0.1:1883
    SITE=labSF python3 publisher.py            # second simulated site
    MQTT_BROKER=192.168.1.100 python3 publisher.py

Topic: CESMII/<SITE>/<DEVICE>   (default CESMII/labLA/bme280sensor)
"""

import json
import os
import random
import time
from datetime import datetime

import paho.mqtt.client as mqtt

BROKER = os.getenv("MQTT_BROKER", "127.0.0.1")
PORT = int(os.getenv("MQTT_PORT", "1883"))
SITE = os.getenv("SITE", "labLA")
DEVICE = os.getenv("DEVICE", "bme280sensor")
INTERVAL = float(os.getenv("INTERVAL", "2"))
TOPIC = os.getenv("TOPIC", f"CESMII/{SITE}/{DEVICE}")


def on_connect(client, userdata, flags, reason_code, properties):
    print(f"Connected to {BROKER}:{PORT} ({reason_code}); publishing to {TOPIC}", flush=True)


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"publisher-{SITE}-{DEVICE}")
client.on_connect = on_connect
client.reconnect_delay_set(min_delay=1, max_delay=30)

# Retry until the broker is reachable (useful when started together with it).
while True:
    try:
        client.connect(BROKER, PORT, 60)
        break
    except OSError as exc:
        print(f"Broker {BROKER}:{PORT} not reachable ({exc}); retrying in 3 s", flush=True)
        time.sleep(3)

client.loop_start()  # background network thread handles reconnects
print("Publisher started...\n", flush=True)

try:
    while True:
        payload = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "temperature": round(random.uniform(20.0, 35.0), 2),
            "humidity": round(random.uniform(30.0, 80.0), 2),
            "pressure": round(random.uniform(990.0, 1035.0), 2),
        }

        client.publish(TOPIC, json.dumps(payload))

        print(f"Published to {TOPIC}: {json.dumps(payload)}", flush=True)
        time.sleep(INTERVAL)

except KeyboardInterrupt:
    print("\nPublisher stopped.")

finally:
    client.loop_stop()
    client.disconnect()
