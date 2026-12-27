"""Print every MQTT message under CESMII/# - a quick way to watch the stream.

    python3 subscriber.py
    TOPIC='CESMII/labLA/#' python3 subscriber.py
    docker compose run --rm publisher python subscriber.py   # from inside Docker
"""

import json
import os

import paho.mqtt.client as mqtt

BROKER = os.getenv("MQTT_BROKER", "127.0.0.1")
PORT = int(os.getenv("MQTT_PORT", "1883"))
TOPIC = os.getenv("TOPIC", "CESMII/#")


def on_connect(client, userdata, flags, reason_code, properties):
    print(f"Connected with result code {reason_code}")
    client.subscribe(TOPIC)
    print(f"Subscribed to: {TOPIC}\n", flush=True)


def on_message(client, userdata, msg):
    try:
        payload = json.loads(msg.payload.decode())
        body = json.dumps(payload, indent=4)
    except (UnicodeDecodeError, json.JSONDecodeError):
        body = msg.payload.decode(errors="replace")

    print(f"Received on {msg.topic}:")
    print(body)
    print("=" * 50, flush=True)


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.on_connect = on_connect
client.on_message = on_message

client.connect(BROKER, PORT, 60)

print("Subscriber waiting for data...\n")

try:
    client.loop_forever()
except KeyboardInterrupt:
    print("\nSubscriber stopped.")
