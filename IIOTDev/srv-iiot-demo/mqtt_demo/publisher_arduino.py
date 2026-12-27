"""Publish real BME280 readings from an Arduino (USB serial) to MQTT.

The Arduino sketch (Arduino/bme280i2c.ino) prints one CSV line per second:
    temperature,pressure,altitude,humidity

Run on the laptop the Arduino is plugged into (not in Docker):

    SERIAL_PORT=/dev/cu.usbmodem2101 python3 publisher_arduino.py

The payload format and topic match publisher.py, so Telegraf and the Grafana
dashboard pick the data up with no changes.
"""

import json
import os
import sys
import time
from datetime import datetime

import paho.mqtt.client as mqtt
import serial

# MQTT settings
BROKER = os.getenv("MQTT_BROKER", "127.0.0.1")
PORT = int(os.getenv("MQTT_PORT", "1883"))
SITE = os.getenv("SITE", "labLA")
DEVICE = os.getenv("DEVICE", "bme280sensor")
TOPIC = os.getenv("TOPIC", f"CESMII/{SITE}/{DEVICE}")

# Arduino serial settings (macOS: /dev/cu.usbmodem*, Linux: /dev/ttyACM0)
SERIAL_PORT = os.getenv("SERIAL_PORT", "/dev/cu.usbmodem2101")
BAUD_RATE = int(os.getenv("BAUD_RATE", "9600"))
INTERVAL = float(os.getenv("INTERVAL", "2"))

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.connect(BROKER, PORT, 60)
client.loop_start()

print("Publisher started...\n")

# Open Arduino serial connection
try:
    ser = serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=2)
    time.sleep(2)  # Allow Arduino time to reset
    print(f"Connected to Arduino on {SERIAL_PORT}")
except serial.SerialException as e:
    print(f"Failed to open serial port: {e}")
    sys.exit(1)

try:
    while True:
        line = ser.readline().decode("utf-8", errors="replace").strip()
        if not line:
            continue

        try:
            temperature, pressure, altitude, humidity = map(float, line.split(","))
        except ValueError:
            print(f"Skipping non-data line from Arduino: {line}")
            continue

        payload = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "temperature": round(temperature, 2),
            "humidity": round(humidity, 2),
            "pressure": round(pressure, 2),
            "altitude": round(altitude, 2),
        }

        client.publish(TOPIC, json.dumps(payload))
        print(f"Published to {TOPIC}: {json.dumps(payload)}")

        # The sketch prints every second; drop the readings in between.
        time.sleep(INTERVAL)
        ser.reset_input_buffer()

except KeyboardInterrupt:
    print("\nPublisher stopped.")

finally:
    ser.close()
    client.loop_stop()
    client.disconnect()
