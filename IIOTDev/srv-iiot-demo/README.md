# IIoT Demo: MQTT → Telegraf → InfluxDB 3 → Grafana

This folder updates the IIoT demo from `../srv-iiot`, which was based on Lucas
Sardois' article
[*Handling IoT data with MQTT, Telegraf, InfluxDB and Grafana*](https://lucassardois.medium.com/handling-iot-data-with-mqtt-telegraf-influxdb-and-grafana-5a431480217),
to the current release of every component. One `docker compose up` starts the
whole pipeline. A simulated BME280 sensor sends random readings, and a Grafana
dashboard shows them a few seconds later. You don't need to install anything on
your laptop except Docker.

To run it on a Linux machine from the tar file, see
[README-Deployment-Instructions.md](README-Deployment-Instructions.md).

```
 ┌──────────────────┐  MQTT   ┌───────────┐  MQTT   ┌──────────┐  HTTP    ┌──────────────┐  SQL /   ┌─────────┐
 │ publisher.py     │ ──────▶ │ Mosquitto │ ──────▶ │ Telegraf │ ───────▶ │ InfluxDB 3   │ ───────▶ │ Grafana │
 │ (random numbers) │  1883   │  broker   │         │ mqtt_    │  write   │ Core         │ InfluxQL │  :3000  │
 │ or Arduino BME280│         │           │         │ consumer │  (v3)    │  :8181       │          │         │
 └──────────────────┘         └───────────┘         └──────────┘          └──────────────┘          └─────────┘
   topic CESMII/<site>/bme280sensor                                         db "iiot",
   payload {"temperature":…, "humidity":…, "pressure":…}                    table "bme280sensor"
```

---

## Versions

Every image is pinned to the latest stable release as of 2026-11-28:

| Component | Image | Version | Was (2019 demo) |
|---|---|---|---|
| MQTT broker | `eclipse-mosquitto` | **2.1.4-alpine** | `latest` (1.6/2.0) |
| Collector | `telegraf` | **1.40.4** | `latest` |
| Time-series DB | `influxdb` | **3.12.3-core** | **1.8** |
| Dashboards | `grafana/grafana` | **13.3.2** | `latest` |
| DB web UI (optional) | `influxdata/influxdb3-ui` | **1.12.0** | – |
| Publisher | `python` | 3.13-slim + paho-mqtt 2.x | – |

### What changed from the old setup

| | Old (`../srv-iiot`) | New (this folder) |
|---|---|---|
| InfluxDB | 1.8, port **8086**, no auth | **3 Core**, port **8181**, **token auth** |
| Query languages | InfluxQL | **SQL** (default) and InfluxQL (still supported) |
| Telegraf output | `outputs.influxdb` | `outputs.influxdb_v3` (native) |
| Telegraf MQTT server | `tcp://0.0.0.0:1883` (wrong inside a container) | `tcp://mosquitto:1883` |
| Table name | `mqtt_consumer` | `bme280sensor`, with a `site` tag taken from the topic |
| Grafana setup | Data source and dashboard made by hand | **Provisioned automatically** |
| Publisher | Run by hand on the laptop | Runs as a container. You can still run it on the laptop. |
| Compose | `version: "3.8"`, `docker-compose` | No `version:` key (obsolete), `docker compose` v2 |

---

## Folder layout

```
srv-iiot-demo/
├── docker-compose.yml                  # whole stack
├── .env                                # token, passwords, host ports, publisher settings
├── mosquitto/config/mosquitto.conf     # listeners 1883 (MQTT) + 9001 (WebSockets)
├── telegraf/telegraf.conf              # mqtt_consumer -> influxdb_v3
├── grafana/
│   ├── provisioning/datasources/influxdb3.yml   # SQL + InfluxQL data sources
│   ├── provisioning/dashboards/dashboards.yml   # loads ../dashboards/*.json
│   └── dashboards/iiot-bme280.json              # "IIoT Demo - BME280 Sensors"
└── mqtt_demo/
    ├── Dockerfile, requirements.txt
    ├── publisher.py                    # random-number sensor (env-configurable)
    ├── subscriber.py                   # prints everything under CESMII/#
    ├── publisher_arduino.py            # real BME280 over USB serial
    └── Arduino/bme280i2c.ino           # Arduino sketch
```

---

## Quick start

**Prerequisite:** Docker Desktop, or Docker Engine with the Compose v2 plugin.

```bash
cd srv-iiot-demo
```

```bash
docker compose up -d --build
```

Wait about 20 seconds for the health checks to pass, then:

```bash
docker compose ps
```

| Open | URL | Login |
|---|---|---|
| Grafana dashboard | http://localhost:3000 | `admin` / `admin` (click **Skip** at the password-change prompt) |
| InfluxDB 3 API | http://localhost:8181 | `Authorization: Bearer <INFLUX_TOKEN>` |
| MQTT | `localhost:1883` (WebSockets `localhost:9001`) | anonymous |

The Grafana home page is the **IIoT Demo - BME280 Sensors** dashboard. It
refreshes every 5 seconds and has:

* "latest" stat panels for temperature, humidity and pressure, one per site,
  each with a sparkline
* time-series graphs showing min, mean, max and last values in the legend
* a table of the 50 most recent raw readings
* a **Site** filter at the top

> **Port 1883 already in use?** If Mosquitto is installed on the laptop (for
> example `brew services start mosquitto`), it already listens on 1883 and
> `docker compose up` stops with `address already in use`. Either stop it with
> `brew services stop mosquitto`, or set `MQTT_HOST_PORT=11883` in `.env`.
> Containers talk to each other on the internal `iot` network, so only
> programs on the laptop need the new port.

---

## Check each step of the pipeline

These are useful to show live during the demo.

**1. MQTT: see the raw messages on the broker**

```bash
docker exec mosquitto mosquitto_sub -t 'CESMII/#' -v
```

Publish a message by hand (Telegraf picks it up too):

```bash
docker exec mosquitto mosquitto_pub -t 'CESMII/labLA/bme280sensor' -m '{"temperature": 99.9, "humidity": 50, "pressure": 1000}'
```

**2. Telegraf: see each metric as it is written** (InfluxDB line protocol)

```bash
docker compose logs -f telegraf
```

```
bme280sensor,site=labLA,topic=CESMII/labLA/bme280sensor temperature=21.46,humidity=74.46,pressure=1012.03 1795911550064822589
```

**3. InfluxDB 3: query the data**

```bash
docker exec influxdb3 influxdb3 show databases --token apiv3_iiot-demo-token-change-me
```

```bash
docker exec influxdb3 influxdb3 query --database iiot --token apiv3_iiot-demo-token-change-me "SELECT * FROM bme280sensor ORDER BY time DESC LIMIT 5"
```

The old InfluxQL syntax still works:

```bash
docker exec influxdb3 influxdb3 query --database iiot --token apiv3_iiot-demo-token-change-me --language influxql 'SELECT last(temperature) FROM bme280sensor GROUP BY site'
```

The same query over the HTTP API:

```bash
curl -s "http://localhost:8181/api/v3/query_sql?db=iiot&format=pretty&q=SELECT+site,count(*)+FROM+bme280sensor+GROUP+BY+site" -H "Authorization: Bearer apiv3_iiot-demo-token-change-me"
```

**4. Grafana:** open http://localhost:3000.

---

## Running the publishers on your laptop

The `publisher` container already sends random data. The scripts in
`mqtt_demo/` also run directly on the laptop, as in the original demo. All of
them are configured with environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `MQTT_BROKER` | `127.0.0.1` | broker host |
| `MQTT_PORT` | `1883` | broker port (use your `MQTT_HOST_PORT` if you changed it) |
| `SITE` | `labLA` | 2nd topic level, which becomes the `site` tag |
| `DEVICE` | `bme280sensor` | 3rd topic level, which becomes the table name |
| `INTERVAL` | `2` | seconds between messages |
| `TOPIC` | `CESMII/<SITE>/<DEVICE>` | overrides the whole topic |
| `SERIAL_PORT` | `/dev/cu.usbmodem2101` | Arduino serial port (`publisher_arduino.py` only) |

```bash
cd mqtt_demo
```

```bash
python3 -m pip install --user -r requirements.txt
```

The same with uv: `uv run --no-project --with paho-mqtt python publisher.py`

```bash
SITE=labHome python3 publisher.py
```

```bash
python3 subscriber.py
```

A new `SITE` value shows up in the dashboard's **Site** filter on the next
refresh. No configuration changes are needed.

### Real sensor: Arduino + BME280

1. In the Arduino IDE, install the *Adafruit BME280* and *Adafruit Unified
   Sensor* libraries, then upload `mqtt_demo/Arduino/bme280i2c.ino`.
2. Find the board's serial port (`ls /dev/cu.usbmodem*` on macOS,
   `/dev/ttyACM0` on Linux).
3. Run the publisher on the laptop. Docker Desktop on macOS can't pass USB
   serial devices into containers.

```bash
SERIAL_PORT=/dev/cu.usbmodem2101 python3 mqtt_demo/publisher_arduino.py
```

It publishes to the same topic in the same JSON format, plus an `altitude`
field. Telegraf stores the extra field automatically.

You can stop the simulated sensor so that only real data reaches the dashboard:

```bash
docker compose stop publisher
```

---

## Optional extras

### A second simulated site

```bash
docker compose --profile multisite up -d
```

This adds `publisher-sf`, which publishes to `CESMII/labSF/bme280sensor`. Every
dashboard panel then shows two series, and you can filter between them with
**Site**.

### InfluxDB 3 Explorer (web UI for the database)

```bash
docker compose --profile explorer up -d
```

Open http://localhost:8888. The connection to `influxdb3` is already set up
with the token from `.env`. On first launch, Explorer asks you to accept
InfluxData's terms and conditions. You can then browse databases and tables,
run SQL, and write data.

Run everything at once:

```bash
docker compose --profile multisite --profile explorer up -d --build
```

---

## How the configuration works

### Topic → table and tags (Telegraf)

`telegraf/telegraf.conf` subscribes to `CESMII/#` and parses the topic:

```toml
[[inputs.mqtt_consumer.topic_parsing]]
  topic       = "CESMII/+/+"
  measurement = "_/_/measurement"   # 3rd level -> table name
  tags        = "_/site/_"          # 2nd level -> tag "site"
```

So `CESMII/labLA/bme280sensor` becomes table **`bme280sensor`** with tag
**`site=labLA`** (and tag `topic`). Numeric JSON keys become fields. The
`timestamp` string in the payload is ignored, and each point gets the time
Telegraf received it.

InfluxDB 3 creates the `iiot` database on the first write.

### Token (one value shared by three services)

`INFLUX_TOKEN` in `.env` is used in three places:

* **InfluxDB 3**: on start-up the container writes the token to an *offline
  admin token file* (`--admin-token-file`), so the token is known before the
  first request arrives.
* **Telegraf** uses it to write (`token = "${INFLUX_TOKEN}"`).
* **Grafana** uses it to read (`$INFLUX_TOKEN` in the data source provisioning
  file).

To use your own token:

```bash
echo "apiv3_$(openssl rand -hex 32)"
```

Paste the result into `.env`. Because InfluxDB stores the first admin token it
sees, reset its volume after changing the token:

```bash
docker compose down -v && docker compose up -d
```

### Grafana data sources

Both data sources are provisioned:

* **InfluxDB3 (SQL)** is the default and is used by the dashboard. Example
  panel query:

  ```sql
  SELECT $__dateBin(time) AS time, site, avg(temperature) AS temperature
  FROM bme280sensor
  WHERE $__timeFilter(time) AND site IN (${site:singlequote})
  GROUP BY 1, site
  ORDER BY 1
  ```

  Set the query's *Format* to **Time series** so Grafana draws one line per
  `site`.

* **InfluxDB3 (InfluxQL)** lets you reuse the queries from the old demo:

  ```sql
  SELECT mean("temperature") FROM "bme280sensor" WHERE $timeFilter GROUP BY time($__interval), "site" fill(null)
  ```

The dashboard is loaded from `grafana/dashboards/iiot-bme280.json`. You can
edit it in the Grafana UI (*Save* works). To keep your changes after
`docker compose down -v`, export the JSON with *Share → Export* and copy it
over that file.

---

## Stop and clean up

Stop the containers and keep the data:

```bash
docker compose --profile multisite --profile explorer down
```

Also delete InfluxDB, Grafana, Mosquitto and Explorer data:

```bash
docker compose --profile multisite --profile explorer down -v
```

Also remove the locally built publisher image:

```bash
docker image rm iiot-demo-publisher:latest
```

## Upgrading later

Change the image tags in `docker-compose.yml`, then:

```bash
docker compose pull && docker compose up -d
```

To check for new tags, see
[influxdb](https://hub.docker.com/_/influxdb/tags),
[telegraf](https://hub.docker.com/_/telegraf/tags),
[grafana](https://hub.docker.com/r/grafana/grafana/tags) and
[eclipse-mosquitto](https://hub.docker.com/_/eclipse-mosquitto/tags).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `bind: address already in use` on 1883, 3000, 8181… | Change the matching `*_HOST_PORT` in `.env` |
| Grafana panels show *No data* | `docker compose logs telegraf`: are metrics being written? Is `publisher` running? |
| Telegraf `401 Unauthorized` | You changed `INFLUX_TOKEN` after the first start: `docker compose down -v` |
| Dashboard missing | `docker compose logs grafana \| grep -i provision` |
| `influxdb3` log shows `ERROR … /api/v3/authorize` or `/api/v3/configure/user` not found | Harmless. Explorer is probing for features that only InfluxDB 3 Enterprise has. |
| Laptop script can't connect | Use `MQTT_PORT=$MQTT_HOST_PORT`. From another machine, use the laptop's IP address. |

## Security note

This stack is for a **laptop demo**. Mosquitto allows anonymous clients, the
InfluxDB token and the Grafana password are well-known defaults, and nothing
uses TLS. Before you run it on a shared network, set a password file in
Mosquitto, generate a new token, change the Grafana password, and put the
services behind TLS.

## References

* Original article: https://lucassardois.medium.com/handling-iot-data-with-mqtt-telegraf-influxdb-and-grafana-5a431480217
* InfluxDB 3 Core docs: https://docs.influxdata.com/influxdb3/core/
* Telegraf MQTT consumer: https://github.com/influxdata/telegraf/tree/master/plugins/inputs/mqtt_consumer
* Telegraf InfluxDB v3 output: https://github.com/influxdata/telegraf/tree/master/plugins/outputs/influxdb_v3
* Grafana InfluxDB data source (SQL): https://grafana.com/docs/grafana/latest/datasources/influxdb/
