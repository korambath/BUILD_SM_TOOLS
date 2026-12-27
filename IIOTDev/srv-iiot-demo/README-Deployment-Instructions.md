# Deploying the IIoT Demo on a Linux Machine

These steps take you from `srv-iiot-demo.tar.gz` to a running Grafana dashboard
on Linux. For how the pipeline works, the optional extras and example queries,
see [README.md](README.md).

## 1. What you need on the Linux machine

| Requirement | Check with |
|---|---|
| 64-bit x86 or ARM CPU | `uname -m` prints `x86_64` or `aarch64` |
| Docker Engine **25 or newer** | `docker version` |
| Docker Compose v2 plugin | `docker compose version` |
| About 6 GB of free disk space | `df -h` |
| Internet access on the first start, to download the images | |
| Free ports 1883, 9001, 8181 and 3000 (plus 8888 for Explorer) | step 4 |

If Docker is missing or too old, follow the official guide for your
distribution: https://docs.docker.com/engine/install/

To run `docker` without `sudo`, run this once, then log out and back in:

```bash
sudo usermod -aG docker $USER
```

Members of the `docker` group effectively have root access. If you'd rather not
do this, put `sudo` in front of every `docker` command below.

## 2. Copy the tar file

Run this on the Mac, from the folder that holds the tar file. Replace `user`
and `linux-host` with your own:

```bash
scp srv-iiot-demo.tar.gz user@linux-host:~/
```

## 3. Extract it

Run this and everything that follows on the Linux machine:

```bash
cd ~ && tar -xzpf srv-iiot-demo.tar.gz && cd srv-iiot-demo
```

Keep the `p` in `-xzpf`. It preserves the file permissions, and the containers
need to be able to read the configuration files.

The settings are in `.env`, a hidden file that only `ls -a` shows. If you move
the project later, move the whole folder so `.env` goes with it.

## 4. Check the ports

```bash
sudo ss -ltnp | grep -E ':(1883|9001|8181|3000|8888)\b'
```

No output means all the ports are free. If one is taken, change the matching
`*_HOST_PORT` line in `.env`. For example, if Mosquitto is already installed on
the machine, set `MQTT_HOST_PORT=11883`.

## 5. Set your own token and password

**Do this before the first start.** The ports are open to the whole network by
default, and the token and password in the tar file are well-known demo values.
You can skip this step on an isolated test machine.

Generate a new InfluxDB token and save it in `.env`:

```bash
sed -i "s/^INFLUX_TOKEN=.*/INFLUX_TOKEN=apiv3_$(openssl rand -hex 32)/" .env
```

Then open `.env` and change `GRAFANA_ADMIN_PASSWORD`:

```bash
nano .env
```

InfluxDB, Telegraf and Grafana all read these values from `.env`, so there is
nothing else to edit.

### Limit access to the machine itself (recommended on shared networks)

The MQTT broker accepts anyone who can reach it. Docker also publishes ports in
a way that **bypasses `ufw` rules**, so a firewall rule may not protect you. To
accept connections only from the Linux machine itself, put `127.0.0.1:` in front
of the ports in `.env`:

```
MQTT_HOST_PORT=127.0.0.1:1883
MQTT_WS_HOST_PORT=127.0.0.1:9001
INFLUX_HOST_PORT=127.0.0.1:8181
GRAFANA_HOST_PORT=127.0.0.1:3000
EXPLORER_HOST_PORT=127.0.0.1:8888
```

You can still open Grafana from your Mac through an SSH tunnel:

```bash
ssh -L 3000:localhost:3000 user@linux-host
```

While that is connected, open http://localhost:3000 on the Mac.

## 6. Start it

```bash
docker compose up -d --build
```

The first start downloads the images and builds the publisher, so it can take a
few minutes.

## 7. Check that it works

**All five containers are up.** `mosquitto` and `influxdb3` should also say
`(healthy)`:

```bash
docker compose ps
```

**Data is reaching InfluxDB.** Run this twice, a few seconds apart. The count
should go up:

```bash
docker compose exec influxdb3 sh -c 'influxdb3 query --database iiot --token "$INFLUX_TOKEN" "SELECT site, count(*) AS n FROM bme280sensor GROUP BY site"'
```

**The dashboard shows data.** Open `http://linux-host:3000` in a browser, using
the machine's name or IP address (`hostname -I` lists the addresses). Log in as
`admin` with the password from `.env`. The dashboard is the home page and should
look like `grafana_panels.png` in this folder.

If the page doesn't load from another computer, first check it on the Linux
machine itself:

```bash
curl -s http://localhost:3000/api/health
```

If that answers, something on the network is blocking port 3000, such as a
cloud security group. Open the port there, or use the SSH tunnel from step 5.

## 8. Everyday commands

Run these from the `srv-iiot-demo` folder.

| To | Run |
|---|---|
| Watch the metrics arrive | `docker compose logs -f telegraf` |
| Stop, keeping the data | `docker compose down` |
| Start again | `docker compose up -d` |
| Stop and **delete all data** | `docker compose down -v` |
| Add a second simulated site | `docker compose --profile multisite up -d` |
| Add the InfluxDB Explorer web UI (port 8888) | `docker compose --profile explorer up -d` |

If you started a profile, add the same `--profile` option to `down` as well.

The containers restart after a reboot as long as Docker itself does:

```bash
sudo systemctl enable --now docker
```

## 9. Optional: real sensor data on Linux

The publisher container already sends simulated readings. To read a real
Arduino with a BME280 sensor, plug it into the Linux machine and run the script
outside Docker. Current distributions block `pip install` into the system
Python, so use a virtual environment (on Debian and Ubuntu you may first need
`sudo apt install python3-venv`):

```bash
python3 -m venv ~/iiot-venv && ~/iiot-venv/bin/pip install -r mqtt_demo/requirements.txt
```

Find the serial port:

```bash
ls /dev/ttyACM* /dev/ttyUSB*
```

Stop the simulated sensor and start the real one:

```bash
docker compose stop publisher
```

```bash
SERIAL_PORT=/dev/ttyACM0 ~/iiot-venv/bin/python mqtt_demo/publisher_arduino.py
```

If you changed `MQTT_HOST_PORT`, also set `MQTT_PORT` to that port number. For
`Permission denied` on the serial port, add yourself to its group (`dialout` on
Debian, Ubuntu and Fedora; `uucp` on Arch), then log out and back in:

```bash
sudo usermod -aG dialout $USER
```

## 10. Troubleshooting

| Symptom | Fix |
|---|---|
| `permission denied ... docker.sock` | Use `sudo`, or join the `docker` group (step 1) and log in again |
| `address already in use` | Change that port in `.env` (step 4) |
| Error mentioning `start_interval` | Docker Engine is older than 25. Upgrade it, or delete the `start_interval` line from `docker-compose.yml` |
| `container name ... is already in use` | Another container has the same name, for example `grafana`. Remove or rename it |
| `INFLUX_TOKEN variable is not set` | `.env` is missing. Extract the tar file again |
| A container logs `permission denied` on its configuration file | Run `chmod -R a+rX mosquitto telegraf grafana`. If that doesn't help and `getenforce` prints `Enforcing` (Fedora, RHEL, Rocky), also run `sudo chcon -Rt container_file_t mosquitto telegraf grafana`. Then `docker compose restart` |
| Telegraf logs `401`, or Grafana shows no data, after you changed the token | InfluxDB keeps the first token it was started with. Run `docker compose down -v`, which deletes the data, then start again |
| Grafana ignores a new password in `.env` | The password is only read on the first start. Run `docker compose exec grafana grafana cli admin reset-admin-password NEW_PASSWORD` |
| Grafana logs `Failed to read plugin provisioning files` or `can't read alerting provisioning files` | Harmless. Those optional folders aren't part of this demo |
| Anything else | `docker compose logs --tail 50` |

## Removing everything

This deletes the containers, data and downloaded images:

```bash
docker compose --profile multisite --profile explorer down -v --rmi all
```

Then delete the folder:

```bash
cd ~ && rm -r srv-iiot-demo srv-iiot-demo.tar.gz
```
