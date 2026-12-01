#!/usr/bin/env python3
"""LoxGuard LTE daemon.

Watches the internet connection and sends emergency SMS through the LTE modem
(ModemManager / mmcli). Talks to the Loxone Miniserver only via MQTT, using the
broker configured in LoxBerry.

Status: skeleton (v0.1.0). Watchdog, MQTT and SMS sending are wired up but
untested on real hardware.
"""
import json
import logging
import os
import socket
import subprocess
import sys
import time
import urllib.request

PLUGIN = "loxguardlte"
LBHOMEDIR = os.environ.get("LBHOMEDIR", "/opt/loxberry")
CONFIG_FILE = os.path.join(LBHOMEDIR, "config/plugins", PLUGIN, "pluginconfig.json")
GENERAL_JSON = os.path.join(LBHOMEDIR, "config/system/general.json")
LOG_DIR = os.path.join(LBHOMEDIR, "log/plugins", PLUGIN)

log = logging.getLogger("loxguard")


def setup_logging():
    os.makedirs(LOG_DIR, exist_ok=True)  # log dir is on a RAM disk, recreate after boot
    logging.basicConfig(
        filename=os.path.join(LOG_DIR, "loxguard.log"),
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# --------------------------------------------------------------------------
# Watchdog
# --------------------------------------------------------------------------
def check_target(target, timeout=5):
    """True if a single target is reachable. host:port = TCP, http(s) = GET."""
    try:
        if target.startswith("http"):
            with urllib.request.urlopen(target, timeout=timeout) as resp:
                return resp.status < 500
        host, port = target.rsplit(":", 1)
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except Exception:
        return False


def internet_ok(targets):
    """Online if at least one target answers."""
    return any(check_target(t) for t in targets)


# --------------------------------------------------------------------------
# Modem (ModemManager)
# --------------------------------------------------------------------------
def mmcli(*args):
    out = subprocess.run(["sudo", "/usr/bin/mmcli", *args], capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or out.stdout.strip())
    return out.stdout


def modem_index(cfg):
    if cfg["modem"].get("index", "auto") != "auto":
        return str(cfg["modem"]["index"])
    data = json.loads(mmcli("-L", "-J"))
    modems = data.get("modem-list", [])
    if not modems:
        raise RuntimeError("no modem found")
    return modems[0].rsplit("/", 1)[-1]


def modem_status(idx):
    data = json.loads(mmcli("-m", idx, "-J"))["modem"]
    return {
        "state": data["generic"].get("state"),
        "signal": data["generic"].get("signal-quality", {}).get("value"),
        "operator": data.get("3gpp", {}).get("operator-name"),
    }


def send_sms(idx, number, text):
    text = text.replace("'", " ")
    out = mmcli("-m", idx, f"--messaging-create-sms=text='{text}',number='{number}'")
    sms_path = out.strip().split()[-1]
    mmcli("-s", sms_path.rsplit("/", 1)[-1], "--send")
    log.info("SMS sent to %s", number)


# --------------------------------------------------------------------------
# MQTT (LoxBerry broker)
# --------------------------------------------------------------------------
def mqtt_client():
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        log.warning("paho-mqtt not installed, MQTT disabled")
        return None
    try:
        broker = load_json(GENERAL_JSON).get("Mqtt", {})
    except Exception as exc:
        log.warning("cannot read LoxBerry MQTT settings: %s", exc)
        return None
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="loxguardlte")
    if broker.get("Brokeruser"):
        client.username_pw_set(broker["Brokeruser"], broker.get("Brokerpass", ""))
    client.connect_async(broker.get("Brokerhost", "localhost"), int(broker.get("Brokerport", 1883)))
    client.loop_start()
    return client


def publish(client, base, key, value):
    if client:
        client.publish(f"{base}/{key}", str(value), retain=True)


# --------------------------------------------------------------------------
# Main loop
# --------------------------------------------------------------------------
def fmt_duration(seconds):
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}h {m}min" if h else f"{m}min {s}s"


def notify(cfg, idx, text, sent_log):
    now = time.time()
    sent_log[:] = [t for t in sent_log if now - t < 3600]
    for rcpt in cfg.get("recipients", []):
        if len(sent_log) >= cfg["limits"]["max_sms_per_hour"]:
            log.warning("SMS rate limit reached, message dropped")
            return
        try:
            send_sms(idx, rcpt["number"], text)
            sent_log.append(now)
        except Exception as exc:
            log.error("SMS to %s failed: %s", rcpt.get("number"), exc)


def main():
    setup_logging()
    cfg = load_json(CONFIG_FILE)
    if not cfg["general"].get("enabled"):
        log.info("plugin disabled in config, exiting")
        return 0
    base = cfg["mqtt"].get("base_topic", "loxguard")
    client = mqtt_client()
    idx = None
    fails, online, since, sent_log = 0, True, None, []
    log.info("LoxGuard started")
    while True:
        if idx is None:
            try:
                idx = modem_index(cfg)
                log.info("using modem %s", idx)
            except Exception as exc:
                log.error("modem not available: %s", exc)
        ok = internet_ok(cfg["watchdog"]["targets"])
        fails = 0 if ok else fails + 1
        if online and fails >= cfg["watchdog"]["fail_threshold"]:
            online, since = False, time.time()
            log.warning("internet DOWN")
            if idx:
                notify(cfg, idx, cfg["messages"]["offline"].format(since=time.strftime("%H:%M", time.localtime(since))), sent_log)
        elif not online and ok:
            duration = fmt_duration(time.time() - since)
            online = True
            log.info("internet back after %s", duration)
            if idx:
                notify(cfg, idx, cfg["messages"]["online"].format(duration=duration), sent_log)
        publish(client, base, "status/internet", int(online))
        publish(client, base, "status/outage_seconds", 0 if online else int(time.time() - since))
        publish(client, base, "heartbeat", int(time.time()))
        if idx:
            try:
                st = modem_status(idx)
                publish(client, base, "modem/signal", st["signal"])
                publish(client, base, "modem/operator", st["operator"])
                publish(client, base, "modem/state", st["state"])
            except Exception as exc:
                log.error("modem status failed: %s", exc)
                idx = None
        time.sleep(cfg["watchdog"]["interval_seconds"])


if __name__ == "__main__":
    sys.exit(main())
