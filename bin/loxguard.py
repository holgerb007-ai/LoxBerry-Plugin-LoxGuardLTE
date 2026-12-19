#!/usr/bin/env python3
"""LoxGuard LTE daemon (v0.4.0).

Alarm system for LoxBerry: every SMS is the result of a confirmed state change
of a defined alarm (normal -> suspect -> alarm -> clear). Manual SMS from
the Miniserver or the web UI use the same send queue without the state logic.

Alarm sources
  internet     own checks (TCP, DNS, HTTP) + optional Miniserver ping via MQTT
  miniserver   own TCP check of the Miniserver + optional MQTT heartbeat
  mqttgateway  LoxBerry keepalive topic stops updating
  healthcheck  LoxBerry daily healthcheck summary reports errors
  voltage      under-voltage on the Raspberry Pi
  modem        LTE modem not usable (reported via MQTT only)
  <id>         alarms sent by the Miniserver to <base>/alarm/<id> (1/0)

SMS go out one by one through ModemManager (mmcli). The queue is ordered by
alarm priority, then recipient number, so a more important alarm overtakes
a running lower-priority send-out.
"""
import base64
import hashlib
import heapq
import hmac
import itertools
import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import glob

PLUGIN = "loxguardlte"
LBHOMEDIR = os.environ.get("LBHOMEDIR", "/opt/loxberry")
CONFIG_FILE = os.environ.get("LOXGUARD_CONFIG", os.path.join(LBHOMEDIR, "config/plugins", PLUGIN, "pluginconfig.json"))
DATA_DIR = os.environ.get("LOXGUARD_DATA", os.path.join(LBHOMEDIR, "data/plugins", PLUGIN))
OUTBOX = os.path.join(DATA_DIR, "outbox")
STATUS_FILE = os.path.join(DATA_DIR, "status.json")
HISTORY_FILE = os.path.join(DATA_DIR, "history.jsonl")
SIMCHECK_FILE = os.path.join(DATA_DIR, "simcheck.json")
LOG_DIR = os.environ.get("LOXGUARD_LOG", os.path.join(LBHOMEDIR, "log/plugins", PLUGIN))
PIN_FILE = os.path.join(os.path.dirname(CONFIG_FILE), "sim_pin.enc")
MMCLI = os.environ.get("LOXGUARD_MMCLI", "sudo /usr/bin/mmcli").split()

log = logging.getLogger("loxguard")

PRIO = {"kritisch": 0, "normal": 1, "info": 2}
NORMAL, SUSPECT, ACTIVE = 0, 1, 2
STATE_NAME = {NORMAL: "normal", SUSPECT: "suspect", ACTIVE: "alarm"}

# built-in alarms: defaults (all times in seconds). Names and SMS texts come from
# texts.json in the configured language; an empty value in the config means "default".
_B = {"enabled": True, "reminder_seconds": 0, "groups": [], "name": "", "text": "", "clear_text": ""}
BUILTIN = {
    "internet": dict(_B, priority="normal", confirm_seconds=60, stable_seconds=120, cooldown_seconds=600,
                     sms=True, clear_sms=True),
    "miniserver": dict(_B, priority="normal", confirm_seconds=180, stable_seconds=120, cooldown_seconds=600,
                       sms=True, clear_sms=True),
    "mqttgateway": dict(_B, priority="normal", confirm_seconds=300, stable_seconds=60, cooldown_seconds=1800,
                        sms=True, clear_sms=False),
    "healthcheck": dict(_B, priority="info", confirm_seconds=0, stable_seconds=0, cooldown_seconds=86400,
                        sms=False, clear_sms=False),
    "voltage": dict(_B, priority="info", confirm_seconds=90, stable_seconds=600, cooldown_seconds=3600,
                    sms=True, clear_sms=False),
    "modem": dict(_B, priority="info", confirm_seconds=600, stable_seconds=60, cooldown_seconds=3600,
                  sms=False, clear_sms=False),
    # SMS sending failed (monthly test SMS or any other SMS): mainly for the Miniserver via MQTT
    "simcheck": dict(_B, priority="info", confirm_seconds=0, stable_seconds=0, cooldown_seconds=86400,
                     sms=False, clear_sms=False),
}
CUSTOM_DEFAULTS = {"priority": "kritisch", "confirm_seconds": 0, "stable_seconds": 0, "cooldown_seconds": 900,
                   "reminder_seconds": 0, "sms": True, "clear_sms": False, "groups": [], "enabled": True,
                   "text": "", "clear_text": ""}

DEFAULTS = {
    "checks": {
        "interval_seconds": 30,
        "suspect_interval_seconds": 10,
        "tcp_targets": ["1.1.1.1:443", "9.9.9.9:443", "8.8.8.8:53"],
        "dns_names": ["www.loxone.com", "www.google.com"],
        "http_targets": ["http://connectivitycheck.gstatic.com/generate_204"],
        "use_miniserver_ping": True,
        "miniserver_host": "auto",
        "miniserver_heartbeat_seconds": 0,
    },
    "builtin": {},
    "alarms": [],
    "recipients": [],
    # groups carry the rights: which alarms their members receive (min_priority) and
    # whether they may acknowledge by SMS. Recipients get the rights of their groups.
    "groups": [{"name": "Familie", "min_priority": "info", "can_ack": True},
               {"name": "Nachbarn", "min_priority": "kritisch", "can_ack": False}],
    "language": "auto",
    "messages": {"prefix": "LoxGuard:", "combined": ""},
    "limits": {"max_events_per_hour": 20, "max_length": 300, "dedupe_seconds": 300, "combine_seconds": 60},
    "mqtt": {"base_topic": "loxguard"},
    "ack": {"enabled": True, "keywords": ["OK", "QUITT"], "notify_others": True, "hint": "", "only_own": True},
    # modem: switch on a "disabled" modem automatically, optional SMS centre number
    # (e.g. o2 Germany +491760000443). The SIM PIN is not kept here but in sim_pin.enc.
    "modem": {"auto_enable": True, "smsc": "", "sms_via_ps": True},
    # SIM send check (off by default): if no SMS went out successfully for `days` days, send one
    # test SMS to `number` (checked once a day from `hour` o'clock).
    "simcheck": {"enabled": False, "days": 28, "hour": 10, "number": ""},
}


TEXTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "texts.json")
with open(TEXTS_FILE, encoding="utf-8") as _fh:
    TEXTS = json.load(_fh)
# every default text in every language: a saved value equal to one of these follows the language
ALL_DEFAULTS = {v for lang in TEXTS.values() for v in lang.values() if isinstance(v, str)} | \
               {v for lang in TEXTS.values() for k in ("names", "text", "clear_text") for v in lang[k].values()}
ACK_WORDS = ("OK", "QUITT", "ACK")


def lb_language():
    try:
        with open(os.path.join(LBHOMEDIR, "config/system/general.json"), encoding="utf-8") as fh:
            return str(json.load(fh).get("Base", {}).get("Lang", "de")).lower()[:2]
    except Exception:
        return "de"


def resolve_language(setting):
    lang = str(setting or "auto").lower()
    if lang == "auto":
        lang = lb_language()
    return lang if lang in TEXTS else "en"


def own_or_default(value, default):
    return value if value and value not in ALL_DEFAULTS else default


# ==========================================================================
# Helpers
# ==========================================================================
# LoxBerry topics are published under the short host name (default "loxberry")
LBHOST = socket.gethostname().split(".")[0]
GW_KEEPALIVE_TOPIC = f"{LBHOST}/mqttgateway/keepaliveepoch"
HEALTHCHECK_TOPIC = f"{LBHOST}/healthcheck/summary"


def setup_logging():
    """Log file registered by daemon/daemon in the LoxBerry log database (Logs tab);
    line format like LoxBerry's own logs: <INFO>, <WARNING>, <ERROR> ..."""
    logfile = os.environ.get("LOXGUARD_LOGFILE") or os.path.join(LOG_DIR, "loxguard.log")
    os.makedirs(os.path.dirname(logfile), exist_ok=True)  # RAM disk, recreated after boot
    logging.basicConfig(filename=logfile, level=logging.INFO,
                        format="%(asctime)s <%(levelname)s> %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    apply_loglevel()


def lb_loglevel():
    """Log level chosen in LoxBerry's plugin management (0..7), None if unknown."""
    try:
        with open(os.path.join(LBHOMEDIR, "data/system/plugindatabase.json"), encoding="utf-8") as fh:
            db = json.load(fh)
        plugins = db.get("plugins", db) if isinstance(db, dict) else {}
        for p in (plugins.values() if isinstance(plugins, dict) else plugins):
            if isinstance(p, dict) and PLUGIN in (p.get("name"), p.get("folder")):
                return int(p.get("loglevel"))
    except Exception:
        pass
    env = os.environ.get("LOXGUARD_LOGLEVEL", "")
    return int(env) if env.isdigit() else None


def apply_loglevel():
    lvl = lb_loglevel()
    if lvl is None:
        lvl = 6
    py = logging.ERROR if lvl <= 3 else logging.WARNING if lvl == 4 else logging.INFO if lvl <= 6 else logging.DEBUG
    if logging.getLogger().level != py:
        logging.getLogger().setLevel(py)


def merge(defaults, cfg):
    out = dict(defaults)
    for k, v in (cfg or {}).items():
        if isinstance(defaults.get(k), dict):
            # a section with the wrong type (e.g. [] from a hand-edited file) keeps its defaults
            out[k] = merge(defaults[k], v) if isinstance(v, dict) else defaults[k]
        else:
            out[k] = v
    return out


# ==========================================================================
# SIM PIN store (sim_pin.enc, same format as in index.php)
# ==========================================================================
# The PIN is encrypted with a key derived from this device's machine-id, file mode 600.
# This keeps it out of pluginconfig.json, exports and copies of the config folder; the
# file alone is useless on another device. It does not protect against someone who has
# full access to this LoxBerry: the key has to be on the device for the daemon to use the PIN.
def _pin_key():
    mid = ""
    for f in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            with open(f, encoding="ascii") as fh:
                mid = fh.read().strip()
            if mid:
                break
        except OSError:
            pass
    return hashlib.sha256(("loxguardlte-sim-pin|" + mid).encode()).digest()


def pin_encrypt(pin):
    key, nonce = _pin_key(), os.urandom(16)
    ks = hmac.new(key, nonce + b"enc", hashlib.sha256).digest()
    ct = bytes(a ^ b for a, b in zip(pin.encode(), ks))
    tag = hmac.new(key, nonce + ct, hashlib.sha256).digest()[:16]
    return "v1:" + base64.b64encode(nonce + tag + ct).decode()


def pin_decrypt(blob):
    """PIN, or None if the blob is broken or was made on another device."""
    try:
        raw = base64.b64decode(blob.strip()[3:], validate=True) if blob.strip().startswith("v1:") else b""
    except ValueError:
        return None
    nonce, tag, ct = raw[:16], raw[16:32], raw[32:]
    if len(nonce) < 16 or len(tag) < 16 or not 1 <= len(ct) <= 32:
        return None
    key = _pin_key()
    if not hmac.compare_digest(tag, hmac.new(key, nonce + ct, hashlib.sha256).digest()[:16]):
        return None
    ks = hmac.new(key, nonce + b"enc", hashlib.sha256).digest()
    return bytes(a ^ b for a, b in zip(ct, ks)).decode("ascii", "replace")


def read_pin():
    """("1234", "") if a PIN is stored, ("", "") if none, ("", "pin_unreadable") if it can't be read."""
    try:
        with open(PIN_FILE, encoding="ascii") as fh:
            blob = fh.read()
    except FileNotFoundError:
        return "", ""
    except OSError as exc:
        log.warning("cannot read %s: %s", PIN_FILE, exc)
        return "", "pin_unreadable"
    pin = pin_decrypt(blob)
    if pin is None or not re.fullmatch(r"\d{4,8}", pin):
        return "", "pin_unreadable"
    return pin, ""


def write_pin(pin):
    tmp = PIN_FILE + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as fh:
        fh.write(pin_encrypt(pin) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, PIN_FILE)


def migrate_pin(raw):
    """Up to 0.4.0-beta.11 the PIN was stored in plain text in pluginconfig.json:
    move it to sim_pin.enc and remove it from the config (and its import backup)."""
    pin = re.sub(r"\D", "", str((raw.get("modem") or {}).get("pin") or ""))[:8]
    if pin and not os.path.exists(PIN_FILE):
        write_pin(pin)
    raw["modem"].pop("pin", None)
    atomic_write_json(CONFIG_FILE, raw)
    bak = CONFIG_FILE + ".bak"
    try:
        with open(bak, encoding="utf-8") as fh:
            old = json.load(fh)
        if isinstance(old.get("modem"), dict) and "pin" in old["modem"]:
            old["modem"].pop("pin")
            atomic_write_json(bak, old)
    except (OSError, ValueError, AttributeError):
        pass
    log.info("SIM PIN moved from pluginconfig.json to %s", os.path.basename(PIN_FILE))


def load_config():
    try:
        with open(CONFIG_FILE, encoding="utf-8") as fh:
            raw = json.load(fh)
    except Exception as exc:
        log.error("cannot read config %s: %s", CONFIG_FILE, exc)
        raw = {}
    if isinstance(raw, dict) and isinstance(raw.get("modem"), dict) and "pin" in raw["modem"]:
        try:
            migrate_pin(raw)
        except Exception as exc:
            log.error("cannot move the SIM PIN out of the config: %s", exc)
    cfg = merge(DEFAULTS, raw)
    cfg["builtin"] = {k: merge(v, (raw.get("builtin") or {}).get(k)) for k, v in BUILTIN.items()}
    cfg["alarms"] = [merge(CUSTOM_DEFAULTS, a) for a in raw.get("alarms", []) if a.get("id")]
    cfg["groups"] = normalize_groups(cfg.get("groups"))
    lang = resolve_language(cfg.get("language"))
    T = TEXTS[lang]
    cfg["lang"] = lang
    for k, b in cfg["builtin"].items():
        b["name"] = own_or_default(b.get("name"), T["names"][k])
        b["text"] = own_or_default(b.get("text"), T["text"][k])
        b["clear_text"] = own_or_default(b.get("clear_text"), T["clear_text"][k])
    cfg["messages"]["combined"] = own_or_default(cfg["messages"].get("combined"), T["combined"])
    cfg["ack"]["hint"] = own_or_default(cfg["ack"].get("hint"), T["ack_hint"])
    return cfg


def normalize_groups(groups):
    """Groups as dicts; plain names (config of 0.3/0.4-beta.1) get full rights."""
    out = []
    for g in groups or []:
        if isinstance(g, str):
            g = {"name": g}
        if not isinstance(g, dict) or not str(g.get("name", "")).strip():
            continue
        out.append({"name": str(g["name"]).strip(),
                    "min_priority": g.get("min_priority") if g.get("min_priority") in PRIO else "info",
                    "can_ack": bool(g.get("can_ack", True))})
    return out


def fmt_duration(seconds):
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h} h {m} min"
    return f"{m} min {s} s" if m else f"{s} s"


def hhmm(ts):
    return time.strftime("%H:%M", time.localtime(ts))


def atomic_write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def history(event, **kw):
    try:
        with open(HISTORY_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"t": int(time.time()), "event": event, **kw}, ensure_ascii=False) + "\n")
        if os.path.getsize(HISTORY_FILE) > 2_000_000:  # keep it small
            with open(HISTORY_FILE, encoding="utf-8") as fh:
                lines = fh.readlines()[-5000:]
            with open(HISTORY_FILE, "w", encoding="utf-8") as fh:
                fh.writelines(lines)
    except OSError as exc:
        log.error("history: %s", exc)


def load_simcheck():
    """State of the SIM send check. On the first start the last successful SMS is taken
    from the history; without one the 4 weeks start counting now."""
    try:
        with open(SIMCHECK_FILE, encoding="utf-8") as fh:
            st = json.load(fh)
        if isinstance(st, dict) and st.get("last_ok"):
            return st
    except (OSError, ValueError):
        pass
    last = None
    try:
        with open(HISTORY_FILE, encoding="utf-8") as fh:
            for line in fh:
                if '"sms_ok"' in line:
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    if e.get("event") == "sms_ok":
                        last = e.get("t") or last
    except OSError:
        pass
    return {"last_ok": int(last or time.time()), "last_test": None, "result": "", "fault": "", "checked_day": ""}


# ==========================================================================
# Checks
# ==========================================================================
def check_tcp(target, timeout=4):
    host, port = target.rsplit(":", 1)
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def check_dns(name, timeout=4):
    result = {}

    def run():
        try:
            result["ok"] = bool(socket.getaddrinfo(name, 443))
        except OSError:
            result["ok"] = False

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    return result.get("ok", False)


def check_http(url, timeout=5):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status in (200, 204)
    except Exception:
        return False


def default_gateway():
    try:
        with open("/proc/net/route") as fh:
            for line in fh.readlines()[1:]:
                f = line.split()
                if f[1] == "00000000" and int(f[3], 16) & 2:
                    return socket.inet_ntoa(bytes.fromhex(f[2])[::-1])
    except OSError:
        pass
    return None


def default_route_iface():
    """Interface of the default route with the lowest metric."""
    best = None
    try:
        with open("/proc/net/route") as fh:
            for line in fh.readlines()[1:]:
                f = line.split()
                if f[1] == "00000000" and int(f[3], 16) & 1:
                    metric = int(f[6])
                    if best is None or metric < best[0]:
                        best = (metric, f[0])
    except (OSError, ValueError, IndexError):
        pass
    return best[1] if best else None


def ping(host):
    if not host:
        return False
    try:
        return subprocess.run(["ping", "-c", "1", "-W", "2", host], capture_output=True, timeout=5).returncode == 0
    except Exception:
        return False


def probe_internet(c):
    """Online as soon as one external check answers. Returns (online, cause)."""
    for t in c["tcp_targets"]:
        if check_tcp(t):
            return True, ""
    if any(check_dns(n) for n in c["dns_names"]) or any(check_http(u) for u in c["http_targets"]):
        return True, ""
    return False, ("cause_provider" if ping(default_gateway()) else "cause_router")


def miniserver_address(c):
    host = str(c.get("miniserver_host") or "auto").strip()
    if host and host != "auto":
        return host if ":" in host else host + ":80"
    php = ('require_once "loxberry_system.php"; $m = LBSystem::get_miniservers(); $f = reset($m);'
           'echo $f ? $f["IPAddress"] . ":" . ($f["Port"] ? $f["Port"] : 80) : "";')
    try:
        out = subprocess.run(["php", "-r", php], capture_output=True, text=True, timeout=15).stdout.strip()
        return out or None
    except Exception:
        return None


def undervoltage():
    try:
        out = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=5).stdout
        return bool(int(out.strip().split("=")[1], 16) & 0x1)
    except Exception:
        return None  # not a Raspberry Pi / no vcgencmd


# ==========================================================================
# Modem (ModemManager)
# ==========================================================================
def mmcli(*args, timeout=60):
    out = subprocess.run(MMCLI + list(args), capture_output=True, text=True, timeout=timeout)
    if out.returncode != 0:
        # drop sudo noise such as "sudo: unable to resolve host loxberry" (DietPi /etc/hosts)
        err = "\n".join(l for l in (out.stderr or "").splitlines() if not l.startswith("sudo: unable to resolve"))
        raise RuntimeError((err or out.stdout).strip())
    return out.stdout


def modem_index():
    modems = json.loads(mmcli("-L", "-J")).get("modem-list", [])
    if not modems:
        raise RuntimeError("kein Modem gefunden")
    return modems[0].rsplit("/", 1)[-1]


def modem_status(idx):
    m = json.loads(mmcli("-m", idx, "-J"))["modem"]
    g = m.get("generic", {})
    return {"state": g.get("state"), "signal": g.get("signal-quality", {}).get("value"),
            "access_tech": ",".join(g.get("access-technologies", []) or []),
            "operator": m.get("3gpp", {}).get("operator-name"),
            "model": " ".join(x for x in (g.get("manufacturer"), g.get("model")) if x),
            # network interfaces of the modem (e.g. cdc_ether usb0 of Quectel modules)
            "net_ports": [p.split()[0] for p in g.get("ports", []) or [] if "(net)" in p],
            "unlock": g.get("unlock-required") or "", "retries": unlock_retries(g.get("unlock-retries")),
            "sim": g.get("sim") if str(g.get("sim", "")).startswith("/") else "",
            "failed_reason": g.get("state-failed-reason") or ""}


def unlock_retries(items):
    """["sim-pin (3)", "sim-puk (10)"] -> {"sim-pin": 3, "sim-puk": 10}"""
    out = {}
    for it in items or []:
        m = re.match(r"\s*([\w-]+)\s*\((\d+)\)", str(it))
        if m:
            out[m.group(1)] = int(m.group(2))
    return out


def clean_text(text, max_len):
    return re.sub(r"[\'\"\\]", " ", str(text)).replace("\r", " ").strip()[:max_len]


def send_sms(idx, number, text, smsc=""):
    if not re.fullmatch(r"\+?[0-9]{3,20}", number):
        raise ValueError(f"invalid number {number!r}")
    props = f"text='{text}',number='{number}'"
    if re.fullmatch(r"\+?[0-9]{3,20}", smsc or ""):
        props += f",smsc='{smsc}'"   # SMS centre of the provider, if the SIM has none or a wrong one
    out = mmcli("-m", idx, "--messaging-create-sms=" + props)
    match = re.search(r"/SMS/(\d+)", out)
    if not match:
        raise RuntimeError("SMS konnte nicht angelegt werden: " + out.strip())
    sms = match.group(1)
    try:
        mmcli("-s", sms, "--send", timeout=90)
    except RuntimeError as exc:
        # +CMS ERROR 350 (Qualcomm catch-all): the network refused the SMS
        if re.search(r"error: 350\b", str(exc)):
            raise RuntimeError(f"{exc} - network refused the SMS: check setting SMS over LTE (AT+CGSMS=3), SIM credit "
                               "and the SMS centre number (settings, LTE modem)") from None
        raise
    finally:
        try:
            mmcli("-m", idx, f"--messaging-delete-sms={sms}")
        except Exception:
            pass


def received_sms(idx):
    """Yield (sms_id, number, text) of received SMS in the modem."""
    data = json.loads(mmcli("-m", idx, "--messaging-list-sms", "-J"))
    for path in data.get("modem.messaging.sms", []) or []:
        sid = path.rsplit("/", 1)[-1]
        try:
            sms = json.loads(mmcli("-s", sid, "-J"))["sms"]
        except Exception:
            continue
        props = sms.get("properties", {})
        if props.get("pdu-type") == "deliver" and props.get("state") == "received":
            yield sid, sms.get("content", {}).get("number", ""), sms.get("content", {}).get("text", "")


def same_number(a, b):
    """Compare phone numbers loosely (+49170..., 0049170..., 0170...)."""
    da, db = re.sub(r"\D", "", a), re.sub(r"\D", "", b)
    return bool(da) and bool(db) and da[-9:] == db[-9:]


# ==========================================================================
# MQTT
# ==========================================================================
def broker_settings():
    php = 'require_once "loxberry_io.php"; echo json_encode(mqtt_connectiondetails());'
    try:
        data = json.loads(subprocess.run(["php", "-r", php], capture_output=True, text=True, timeout=15).stdout)
        if data and data.get("brokerhost"):
            return {"host": data["brokerhost"], "port": int(data.get("brokerport") or 1883),
                    "user": data.get("brokeruser") or "", "password": data.get("brokerpass") or ""}
    except Exception as exc:
        log.warning("mqtt_connectiondetails() failed: %s", exc)
    try:
        with open(os.path.join(LBHOMEDIR, "config/system/general.json"), encoding="utf-8") as fh:
            m = json.load(fh).get("Mqtt", {})
        return {"host": m.get("Brokerhost", "localhost"), "port": int(m.get("Brokerport", 1883)),
                "user": m.get("Brokeruser", ""), "password": m.get("Brokerpass", "")}
    except Exception as exc:
        log.warning("no MQTT broker settings found: %s", exc)
    return None


class Mqtt:
    def __init__(self, base, on_message):
        self.base = base.strip("/")
        self.client = None
        self.connected = False
        self.on_message = on_message
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            log.error("python3-paho-mqtt missing, MQTT disabled")
            return
        broker = broker_settings()
        if not broker:
            return
        try:
            self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="loxguardlte")
        except AttributeError:  # paho-mqtt 1.x
            self.client = mqtt.Client(client_id="loxguardlte")
        if broker["user"]:
            self.client.username_pw_set(broker["user"], broker["password"])
        self.client.will_set(f"{self.base}/status/daemon", "offline", retain=True)
        self.client.on_connect = self._connected
        self.client.on_disconnect = lambda *a, **k: setattr(self, "connected", False)
        self.client.on_message = lambda c, u, msg: self.on_message(msg.topic, msg.payload.decode("utf-8", "replace"))
        self.client.reconnect_delay_set(1, 60)
        self.client.connect_async(broker["host"], broker["port"])
        self.client.loop_start()
        log.info("MQTT broker %s:%s", broker["host"], broker["port"])

    def _connected(self, client, userdata, flags, rc, properties=None):
        self.connected = True
        log.info("MQTT connected (%s)", rc)
        for t in (f"{self.base}/sms/#", f"{self.base}/alarm/#", f"{self.base}/miniserver/#",
                  f"{self.base}/ack/#", GW_KEEPALIVE_TOPIC, HEALTHCHECK_TOPIC):
            client.subscribe(t)
        client.publish(f"{self.base}/status/daemon", "online", retain=True)

    def publish(self, key, value, retain=True):
        if self.client:
            self.client.publish(f"{self.base}/{key}", "" if value is None else str(value), retain=retain)


# ==========================================================================
# Alarm state machine
# ==========================================================================
class Alarm:
    """Normal -> Verdacht -> Alarm -> (stable) -> Normal."""

    def __init__(self, aid):
        self.id = aid
        self.state = NORMAL
        self.since = None          # first time the fault was seen
        self.ok_since = None       # first time the fault was gone again (while Alarm)
        self.raised_at = None
        self.cleared_at = 0
        self.last_reminder = None
        self.acked_by = None       # name of whoever acknowledged the running alarm
        self.detail = ""

    def update(self, fault, conf, now, detail=""):
        """Feed the current observation. Returns 'raise', 'clear', 'remind' or None."""
        if fault:
            self.detail = detail or self.detail
            self.ok_since = None
            if self.state == NORMAL:
                self.state, self.since = SUSPECT, now
            if self.state == SUSPECT and now - self.since >= float(conf["confirm_seconds"]):
                self.state, self.raised_at, self.last_reminder, self.acked_by = ACTIVE, now, now, None
                return "raise"
            rem = float(conf.get("reminder_seconds") or 0)
            if self.state == ACTIVE and rem > 0 and not self.acked_by and now - self.last_reminder >= rem:
                self.last_reminder = now
                return "remind"
            return None
        if self.state == SUSPECT:
            self.state, self.since = NORMAL, None
        elif self.state == ACTIVE:
            if self.ok_since is None:
                self.ok_since = now
            if now - self.ok_since >= float(conf["stable_seconds"]):
                self.state, self.cleared_at = NORMAL, now
                return "clear"
        return None


# ==========================================================================
# Daemon
# ==========================================================================
class LoxGuard:
    def __init__(self):
        self.cfg = load_config()
        self.cfg_mtime = self._mtime()
        self.queue = []                    # heap of (prio, recipient order, seq, job)
        self.seq = itertools.count()
        self.events = []                   # timestamps of SMS events (rate limit)
        self.recent = {}                   # (number, text) -> ts (dedupe)
        self.sent_total = 0
        self.last_sms = ""
        self.alarms = {}                   # id -> Alarm
        self.custom_value = {}             # Miniserver alarm id -> bool
        self.ms_internet = None            # Miniserver's own ping result
        self.ms_seen = None                # last MQTT message from the Miniserver
        self.gw_keepalive = None           # last LoxBerry MQTT gateway keepalive
        self.hc_summary = None             # LoxBerry healthcheck summary
        self.internet_cause = ""
        self.route_via_modem = ""
        self.route_iface = ""
        self.idx = None
        self.modem = {}
        self.next_enable = 0               # earliest time for the next "mmcli -e"
        self.bad_pin = None                # PIN that the SIM refused: never try it again
        self._last_hint = ""
        self.cgsms_checked = (None, 0)     # (modem index, time) of the last AT+CGSMS check
        self.started = time.monotonic()
        self.next_check = 0
        self.sim = load_simcheck()          # SIM send check: last successful SMS, test result
        self.mqtt = Mqtt(self.cfg["mqtt"]["base_topic"], self.on_mqtt)

    # ---------------------------------------------------------- config
    def _mtime(self):
        try:
            return os.path.getmtime(CONFIG_FILE)
        except OSError:
            return 0

    def reload_if_changed(self):
        now = time.time()
        if now - getattr(self, "_lvl_checked", 0) > 30:  # log level changed in the plugin management
            self._lvl_checked = now
            apply_loglevel()
        mt = self._mtime()
        if mt != self.cfg_mtime:
            self.cfg_mtime = mt
            self.cfg = load_config()
            log.info("config reloaded")

    def t(self, key, **kw):
        text = TEXTS[self.cfg.get("lang", "de")].get(key, key)
        return text.format(**kw) if kw else text

    def conf(self, aid):
        if aid in self.cfg["builtin"]:
            return self.cfg["builtin"][aid]
        return next((a for a in self.cfg["alarms"] if a["id"] == aid), None)

    def alarm(self, aid):
        if aid not in self.alarms:
            self.alarms[aid] = Alarm(aid)
        return self.alarms[aid]

    # ---------------------------------------------------------- recipients
    def recipients(self, groups=None, names=None, priority="normal", respect_min=True):
        """Active recipients sorted by their number (order). groups/names restrict the list."""
        out = []
        wanted_names = {str(n).strip().lower() for n in names} if names else None
        wanted_groups = {str(g).strip().lower() for g in groups} if groups else None
        for r in self.cfg["recipients"]:
            if not r.get("number") or not r.get("enabled", True):
                continue
            if wanted_names is not None:
                if r.get("name", "").lower() not in wanted_names and r["number"] not in wanted_names:
                    continue
            elif wanted_groups is not None:
                if not wanted_groups & {g.lower() for g in r.get("groups", [])}:
                    continue
            if respect_min and names is None and not self.receives(r, priority):
                continue  # recipient's groups only get more important alarms
            out.append(r)
        return sorted(out, key=lambda r: int(r.get("order") or 999))

    def member_groups(self, r):
        mine = {str(g).strip().lower() for g in r.get("groups", [])}
        return [g for g in self.cfg["groups"] if g["name"].lower() in mine]

    def receives(self, r, priority):
        """Recipient gets alarms of this priority if one of its groups does (no group = everything)."""
        if "min_priority" in r and PRIO.get(priority, 1) > PRIO.get(r["min_priority"], 2):
            return False  # recipient setting from 0.3 / 0.4-beta.1, dropped on the next save
        gs = self.member_groups(r)
        if not gs:
            return True
        return any(PRIO.get(priority, 1) <= PRIO[g["min_priority"]] for g in gs)

    def can_ack(self, r):
        """Recipient may acknowledge by SMS if one of its groups may (no group = yes)."""
        if not r.get("enabled", True):
            return False
        gs = self.member_groups(r)
        return not gs or any(g["can_ack"] for g in gs)

    # ---------------------------------------------------------- queue
    def enqueue(self, reason, priority, recipients, text, count_event=True):
        """Queue one SMS per recipient. Lower priority number and lower recipient order go first."""
        if not recipients:
            log.warning("%s: no recipients for: %s", reason, text)
            history("no_recipients", reason=reason, text=text)
            return
        now = time.time()
        self.events = [t for t in self.events if now - t < 3600]
        if count_event and priority != "kritisch" and len(self.events) >= int(self.cfg["limits"]["max_events_per_hour"]):
            log.warning("event limit reached, %s dropped", reason)
            history("ratelimit", reason=reason, text=text)
            return
        if count_event:
            self.events.append(now)
        prefix = self.cfg["messages"].get("prefix", "")
        text = (prefix + " " + text).strip() if prefix else text
        for r in recipients:
            heapq.heappush(self.queue, (PRIO.get(priority, 1), int(r.get("order") or 999), next(self.seq),
                                        {"reason": reason, "prio": priority, "r": r, "text": text, "t": now}))
        history("queued", reason=reason, priority=priority, recipients=len(recipients), text=text)

    def send_next(self):
        """Send exactly one SMS (the most important one). Called every loop, so a
        new, more important alarm overtakes a running send-out."""
        if not self.queue:
            return
        prio, order, _, job = heapq.heappop(self.queue)
        r = job["r"]
        # combine further queued texts of the same priority for this recipient into one SMS
        texts = [job["text"]]
        rest = []
        while self.queue:
            item = heapq.heappop(self.queue)
            if item[0] == prio and item[3]["r"]["number"] == r["number"] and item[3]["t"] - job["t"] <= float(self.cfg["limits"]["combine_seconds"]):
                if item[3]["text"] not in texts:
                    texts.append(item[3]["text"])
            else:
                rest.append(item)
        for item in rest:
            heapq.heappush(self.queue, item)
        text = clean_text(" | ".join(texts), int(self.cfg["limits"]["max_length"]))
        now = time.time()
        key = (r["number"], text)
        if now - self.recent.get(key, 0) < float(self.cfg["limits"]["dedupe_seconds"]):
            log.info("duplicate SMS to %s suppressed", r.get("name"))
            return
        ok, err = False, ""
        for attempt in range(3):
            try:
                if self.idx is None:
                    self.idx = modem_index()
                send_sms(self.idx, r["number"], text, self.cfg.get("modem", {}).get("smsc", ""))
                ok = True
                break
            except Exception as exc:
                err = str(exc)
                log.error("SMS to %s failed (try %d): %s", r.get("name"), attempt + 1, exc)
                self.idx = None
                time.sleep(3)
        self.recent = {k: v for k, v in self.recent.items() if now - v < 3600}
        if ok:
            self.recent[key] = now
            self.sent_total += 1
            self.last_sms = time.strftime("%d.%m. %H:%M") + f" {r.get('name')}: {text}"
        history("sms_ok" if ok else "sms_error", name=r.get("name"), reason=job["reason"], text=text, error=err)
        self.sim_result(ok, job["reason"], err)
        p = self.mqtt.publish
        p("sms/result", f"{'ok' if ok else 'error'} {r.get('name')}", retain=False)
        p("sms/last", self.last_sms)
        p("sms/sent_total", self.sent_total)
        p("sms/queue", len(self.queue))

    # ---------------------------------------------------------- SIM send check
    def sim_save(self):
        try:
            atomic_write_json(SIMCHECK_FILE, self.sim)
        except OSError as exc:
            log.error("cannot write %s: %s", SIMCHECK_FILE, exc)

    def sim_result(self, ok, reason, err=""):
        """Every SMS counts: a sent one proves the SIM works, a failed one raises 'simcheck'."""
        if ok:
            self.sim["last_ok"] = int(time.time())
            self.sim["fault"] = ""
        else:
            self.sim["fault"] = err or "error"
        if reason == "simcheck":
            self.sim["result"] = "ok" if ok else "error"
        self.sim_save()

    def sim_days(self):
        return int((time.time() - float(self.sim.get("last_ok") or time.time())) // 86400)

    def sim_test(self, manual=False):
        """Queue one test SMS to the number set for the SIM check."""
        number = re.sub(r"[^0-9+]", "", str(self.cfg["simcheck"].get("number") or ""))
        rcpts = [{"name": number, "number": number, "order": 0}] if re.fullmatch(r"\+?[0-9]{3,20}", number) else []
        self.sim["last_test"] = int(time.time())
        if not rcpts:
            log.warning("SIM check: no valid number for the test SMS")
            self.sim["result"] = "error"
            self.sim["fault"] = self.t("simcheck_no_number")
            history("simcheck", result="no_recipient", manual=manual)
            self.sim_save()
            return
        log.info("SIM check: test SMS to %s (last SMS %d days ago)", rcpts[0].get("name"), self.sim_days())
        history("simcheck", result="test", name=rcpts[0].get("name"), manual=manual)
        self.sim_save()
        self.enqueue("simcheck", "info", rcpts[:1], self.t("simcheck_test", days=self.sim_days()), count_event=False)

    def sim_daily(self):
        """Once a day (from the configured hour): test SMS if nothing went out for `days` days,
        or the last SMS failed."""
        sc = self.cfg["simcheck"]
        try:
            days = float(sc.get("days") or 0)
            hour = min(23, max(0, int(sc.get("hour") or 0)))
        except (TypeError, ValueError):
            days, hour = 28, 10
        lt = time.localtime()
        today = time.strftime("%Y-%m-%d", lt)
        if not sc.get("enabled") or days <= 0 or lt.tm_hour < hour or self.sim.get("checked_day") == today:
            return
        self.sim["checked_day"] = today
        if time.time() - float(self.sim.get("last_ok") or 0) >= days * 86400 or self.sim.get("fault"):
            self.sim_test()
        else:
            self.sim_save()

    # ---------------------------------------------------------- MQTT input
    def on_mqtt(self, topic, payload):
        base = self.cfg["mqtt"]["base_topic"].strip("/")
        try:
            if topic == GW_KEEPALIVE_TOPIC:
                self.gw_keepalive = time.time()
                return
            if topic == HEALTHCHECK_TOPIC:
                self.hc_summary = json.loads(payload)
                return
            if not topic.startswith(base + "/"):
                return
            sub = topic[len(base) + 1:]
            if sub in ("sms/result", "sms/last", "sms/sent_total", "sms/queue"):
                return  # our own status topics
            if sub == "sms" or sub.startswith("sms/"):
                self.handle_sms_command(sub[4:], payload)
            elif sub.startswith("alarm/"):
                p = payload.strip().lower()
                try:
                    self.custom_value[sub[6:]] = float(p.replace(",", ".") or 0) != 0
                except ValueError:
                    self.custom_value[sub[6:]] = p in ("on", "true", "ein")
                self.ms_seen = time.time()
                self.evaluate_custom(sub[6:])
            elif sub == "ack" or sub.startswith("ack/"):
                if payload.strip() not in ("", "0"):
                    self.acknowledge(sub[4:] or None, "Loxone")
            elif sub.startswith("miniserver/"):
                self.ms_seen = time.time()
                if sub == "miniserver/internet":
                    try:
                        self.ms_internet = float(payload.strip().replace(",", ".") or 0) != 0
                    except ValueError:
                        self.ms_internet = None
        except Exception as exc:
            log.error("MQTT %s: %s", topic, exc)

    def handle_sms_command(self, target, payload):
        """<base>/sms text | <base>/sms/<name or group> text | JSON {"to": [...], "text": "...", "priority": "..."}"""
        payload = payload.strip()
        if not payload:
            return
        to, text, prio = ([target] if target else None), payload, "normal"
        if payload.startswith("{"):
            data = json.loads(payload)
            text, prio = data.get("text", ""), data.get("priority", "normal")
            t = data.get("to")
            to = [t] if isinstance(t, str) else (t or to)
        if not text:
            return
        rcpts = self.recipients(names=to) if to else self.recipients(priority=prio)
        if to and not rcpts:  # maybe it is a group name: explicit choice, ignore min priority
            rcpts = self.recipients(groups=to, respect_min=False)
        self.enqueue("manuell", prio, rcpts, text)

    # ---------------------------------------------------------- acknowledgement
    def active_alarms(self):
        return [a for a in self.alarms.values() if a.state == ACTIVE]

    def may_ack(self, r, a):
        """May recipient r acknowledge alarm a by SMS? One of r's groups must be allowed and,
        with ack.only_own, the alarm must be one that r receives (group + priority)."""
        if not self.can_ack(r):
            return False
        if not self.cfg["ack"].get("only_own", True):
            return True
        conf = self.conf(a.id) or {}
        prio = conf.get("priority", "normal")
        return any(same_number(x["number"], r["number"])
                   for x in self.recipients(groups=conf.get("groups") or None, priority=prio))

    def acknowledge(self, aid, who, notify=True, sender=None):
        """Acknowledge one alarm (aid) or all running alarms (aid None). Stops reminders.
        sender: recipient who answered by SMS (permission check); None = Loxone / web UI."""
        hit = [a for a in self.active_alarms() if (aid is None or a.id == aid) and not a.acked_by
               and (sender is None or self.may_ack(sender, a))]
        for a in hit:
            a.acked_by = who
            history("ack", alarm=a.id, by=who)
            self.mqtt.publish(f"alarm_ack/{a.id}", who)
            log.info("alarm %s acknowledged by %s", a.id, who)
        if hit and notify and self.cfg["ack"].get("notify_others", True):
            names = ", ".join(self.conf(a.id).get("name", a.id) for a in hit)
            self.enqueue("quittung", "info", self.recipients(priority="normal"),
                         self.t("acked_by", names=names, who=who))
        return hit

    def check_incoming(self):
        """Handle SMS sent to LoxGuard: OK / OK <id> = acknowledge, STATUS = reply with state."""
        if self.idx is None:
            return
        try:
            incoming = list(received_sms(self.idx))
        except Exception as exc:
            log.debug("cannot read incoming SMS: %s", exc)
            return
        for sid, number, text in incoming:
            try:
                mmcli("-m", self.idx, f"--messaging-delete-sms={sid}")
            except Exception:
                pass
            sender = next((r for r in self.cfg["recipients"] if same_number(r.get("number", ""), number)), None)
            history("sms_in", number=number, text=text, known=bool(sender))
            if not sender:
                log.warning("SMS from unknown number %s ignored", number)
                continue
            words = text.strip().split()
            cmd = words[0].upper() if words else ""
            keywords = set(ACK_WORDS) | {k.upper() for k in self.cfg["ack"].get("keywords", [])}
            if cmd in keywords:
                if not self.can_ack(sender):
                    log.warning("acknowledgement by %s refused (not allowed)", sender.get("name", number))
                    self.enqueue("antwort", "info", [sender], self.t("not_allowed"))
                    continue
                open_before = [a for a in self.active_alarms() if not a.acked_by]
                hit = self.acknowledge(words[1].lower() if len(words) > 1 else None, sender.get("name", number),
                                       sender=sender)
                if not hit:
                    self.enqueue("antwort", "info", [sender], self.t("no_open_own" if open_before else "no_open"))
            elif cmd == "STATUS":
                act = self.active_alarms()
                acked = " (" + self.t("acked") + ")"
                state = ", ".join(self.conf(a.id).get("name", a.id) + (acked if a.acked_by else "")
                                  for a in act) or self.t("no_alarms")
                m = self.modem
                self.enqueue("antwort", "info", [sender],
                             self.t("status_reply", state=state, signal=m.get("signal"), operator=m.get("operator")))

    # ---------------------------------------------------------- alarms
    def fire(self, aid, action, **fmt):
        conf = self.conf(aid)
        a = self.alarm(aid)
        state = {"raise": ACTIVE, "remind": ACTIVE, "clear": NORMAL}[action]
        history(action, alarm=aid, detail=a.detail)
        log.info("alarm %s: %s", aid, action)
        self.mqtt.publish(f"alarm_state/{aid}", state)
        if not conf.get("enabled", True):
            return
        if action == "raise" and time.time() - a.cleared_at < float(conf.get("cooldown_seconds") or 0):
            log.info("alarm %s within cooldown, no SMS", aid)
            return
        hint = ""
        if action in ("raise", "remind") and conf.get("sms", True):
            text = conf.get("text") or self.t("alarm_default", name=conf.get("name", aid))
            if action == "remind":
                text = self.t("reminder") + text
            if self.cfg["ack"].get("enabled", True):
                hint = " " + self.cfg["ack"]["hint"]  # only for recipients who may acknowledge
        elif action == "clear" and conf.get("clear_sms") and conf.get("clear_text"):
            text = conf["clear_text"]
        else:
            return
        fmt.setdefault("since", hhmm(a.since or time.time()))
        fmt.setdefault("detail", a.detail)
        fmt.setdefault("duration", fmt_duration(time.time() - (a.since or time.time())))
        fmt.setdefault("cause", self.internet_cause)
        try:
            text = text.format(**fmt)
        except (KeyError, IndexError, ValueError):
            pass
        prio = conf.get("priority", "normal")
        rcpts = self.recipients(groups=conf.get("groups") or None, priority=prio)
        if not hint:
            self.enqueue(aid, prio, rcpts, text)
            return
        ack = [r for r in rcpts if self.can_ack(r)]
        other = [r for r in rcpts if not self.can_ack(r)]
        if ack:
            self.enqueue(aid, prio, ack, text + hint)
        if other:  # same event, counted once for the rate limit
            self.enqueue(aid, prio, other, text, count_event=not ack)

    def observe(self, aid, fault, detail=""):
        conf = self.conf(aid)
        if conf is None:
            return None
        a = self.alarm(aid)
        old = a.state
        action = a.update(fault, conf, time.time(), detail)
        if a.state != old:
            self.mqtt.publish(f"alarm_state/{aid}", a.state)
        return action

    def evaluate_custom(self, aid):
        if self.conf(aid) is None:
            log.warning("unknown alarm %r (configure it in the web UI)", aid)
            return
        action = self.observe(aid, self.custom_value.get(aid, False))
        if action:
            self.fire(aid, action)

    def run_checks(self):
        c = self.cfg["checks"]
        now = time.time()
        actions = {}

        # internet (the Miniserver's own ping can only shorten the confirmation)
        online, cause = probe_internet(c)
        cause = self.t(cause) if cause else ""
        self.internet_cause = cause
        if not online and c.get("use_miniserver_ping") and self.ms_internet is False:
            a = self.alarm("internet")
            if a.state == SUSPECT:
                a.since = min(a.since, now - float(self.conf("internet")["confirm_seconds"]))
        actions["internet"] = self.observe("internet", not online, cause)

        # miniserver: own TCP check, plus optional MQTT heartbeat
        addr = miniserver_address(c)
        ms_ok = check_tcp(addr) if addr else None
        hb = float(c.get("miniserver_heartbeat_seconds") or 0)
        if hb > 0 and self.ms_seen is not None and now - self.ms_seen > hb:
            ms_ok = False
        if ms_ok is not None:
            actions["miniserver"] = self.observe("miniserver", not ms_ok,
                                                 self.t("no_answer") if addr else self.t("no_address"))

        # LoxBerry MQTT gateway keepalive (only once we have seen it at least once)
        if self.gw_keepalive is not None:
            actions["mqttgateway"] = self.observe("mqttgateway", now - self.gw_keepalive > 120)

        # LoxBerry healthcheck summary
        if self.hc_summary is not None:
            errors = int(self.hc_summary.get("errors", 0) or 0)
            detail = self.t("errors", n=errors)
            if str(self.hc_summary.get("errorstrings") or "").strip():
                detail += ": " + str(self.hc_summary["errorstrings"]).strip()
            actions["healthcheck"] = self.observe("healthcheck", errors > 0, detail)

        # under-voltage
        uv = undervoltage()
        if uv is not None:
            actions["voltage"] = self.observe("voltage", uv)

        # modem
        try:
            if self.idx is None:
                self.idx = modem_index()
            self.modem = modem_status(self.idx)
            self.prepare_modem()
            bad = self.modem["state"] not in ("registered", "connected", "connecting", "enabled")
            # right after boot / ModemManager start the modem is still being probed,
            # enabled and registered: show "starting" instead of a suspected fault
            if bad and self.modem["state"] not in ("failed", "locked") and self.modem_starting():
                self.modem["starting"] = True
                bad = False
            actions["modem"] = self.observe("modem", bad, self.t("modem_state", state=self.modem["state"]))
        except Exception as exc:
            self.modem = {"state": "error", "error": str(exc)}
            self.idx = None
            starting = self.modem_starting()
            if starting:
                self.modem["starting"] = True
            actions["modem"] = self.observe("modem", not starting, str(exc))

        # Some modems (e.g. Quectel EG800K with cdc_ether) bring their own network interface.
        # If the default route runs over it, the internet check measures LTE instead of the
        # house connection and data costs money: warn loudly.
        iface = default_route_iface() or ""
        self.route_iface = iface
        via = iface if iface and (iface in self.modem.get("net_ports", []) or iface.startswith(("ppp", "wwan"))) else ""
        if via != self.route_via_modem:
            if via:
                log.warning("default route runs over the modem interface %s - internet check is not reliable", via)
            self.route_via_modem = via
            self.mqtt.publish("status/route_via_modem", 1 if via else 0)

        # combine: internet and Miniserver raised together -> one SMS about the home network
        if actions.get("internet") == "raise" and self.alarm("miniserver").state == ACTIVE \
                or actions.get("miniserver") == "raise" and self.alarm("internet").state == ACTIVE:
            for aid in ("internet", "miniserver"):
                if actions.get(aid) == "raise":
                    actions[aid] = None
                    history("raise", alarm=aid, detail="zusammengefasst")
                    self.mqtt.publish(f"alarm_state/{aid}", ACTIVE)
            since = min(self.alarm("internet").since or now, self.alarm("miniserver").since or now)
            text = self.cfg["messages"]["combined"].format(since=hhmm(since))
            self.enqueue("hausnetz", "normal", self.recipients(priority="normal"), text)

        # SMS sending: last test SMS or any other SMS failed
        # (only while the SIM check is switched on)
        sim_fault = bool(self.cfg["simcheck"].get("enabled") and self.sim.get("fault"))
        actions["simcheck"] = self.observe("simcheck", sim_fault, str(self.sim.get("fault") or ""))

        for aid, action in actions.items():
            if action:
                self.fire(aid, action)
        # custom alarms: confirmation / reminder timers also run without new MQTT input
        for a in self.cfg["alarms"]:
            if a["id"] in self.custom_value:
                self.evaluate_custom(a["id"])

    def prepare_modem(self):
        """Bring a locked or disabled modem up without help: SIM PIN, then enable.
        A wrong PIN is tried only once, and never when fewer than 2 attempts are left."""
        m, mc, now = self.modem, self.cfg.get("modem", {}), time.time()
        state, hint = m.get("state"), ""
        if state == "locked":
            pin, pin_err = read_pin()
            left = m["retries"].get("sim-pin", 0)
            if m["unlock"] != "sim-pin":
                hint = "puk" if m["unlock"] == "sim-puk" else "locked"
            elif not pin:
                hint = pin_err or "pin_missing"
            elif pin == self.bad_pin:
                hint = "pin_wrong"
            elif left < 2 or not m["sim"]:
                hint = "pin_retries"
            else:
                try:
                    mmcli("-i", m["sim"].rsplit("/", 1)[-1], "--pin=" + pin, timeout=30)
                    log.info("SIM unlocked with the configured PIN")
                    history("modem", detail="SIM PIN ok")
                except Exception as exc:
                    self.bad_pin = pin
                    hint = "pin_wrong"
                    log.error("SIM refused the configured PIN (%s) - not trying it again", exc)
                    history("modem", detail="SIM PIN rejected")
                self.next_enable = 0
        elif state == "disabled" and mc.get("auto_enable", True) and now >= self.next_enable:
            self.next_enable = now + 120
            try:
                mmcli("-m", self.idx, "-e", timeout=90)
                log.info("modem was disabled - enabled it")
                history("modem", detail="enabled")
            except Exception as exc:
                log.warning("cannot enable the modem: %s", exc)
        elif state == "failed" and m.get("failed_reason"):
            hint = "failed"
        elif state in ("enabled", "searching", "registered", "connecting", "connected") and mc.get("sms_via_ps", True):
            self.ensure_sms_domain()
        if state in ("locked", "disabled"):
            try:
                self.modem = modem_status(self.idx)
            except Exception:
                pass
        if self.modem.get("state") in ("locked", "failed"):
            self.modem["hint"] = hint
        if hint and hint != self._last_hint:
            log.warning("modem: %s %s", hint, self.modem.get("failed_reason", ""))
        self._last_hint = hint

    def modem_starting(self, grace=180):
        """True within `grace` seconds after the daemon (i.e. boot) or ModemManager started."""
        ref = self.started
        try:
            out = subprocess.run(["systemctl", "show", "ModemManager", "-p", "ActiveEnterTimestampMonotonic", "--value"],
                                 capture_output=True, text=True, timeout=5).stdout.strip()
            ref = max(ref, int(out) / 1e6) if out.isdigit() and int(out) > 0 else ref
        except Exception:
            pass
        return time.monotonic() - ref < grace

    def ensure_sms_domain(self):
        """Allow SMS over the packet domain too (AT+CGSMS=3, circuit switched preferred).
        Some modems (Fibocom NL668) default to 1 = circuit switched only and then get
        "+CMS ERROR 350" on LTE. Checked for every new modem object and hourly, because the
        setting is lost when the modem restarts. Needs ModemManager --debug (set by the plugin)."""
        idx, last = self.cgsms_checked
        if idx == self.idx and time.time() - last < 3600:
            return
        new_modem = idx != self.idx
        self.cgsms_checked = (self.idx, time.time())
        if new_modem:
            try:  # --debug would otherwise fill the journal; mmcli -G DEBUG turns it back on
                mmcli("-G", "WARN", timeout=15)
            except Exception:
                pass
        try:
            cur = mmcli("-m", self.idx, "--command=AT+CGSMS?", timeout=15)
            if re.search(r"\+CGSMS:\s*3\b", cur):
                return
            mmcli("-m", self.idx, "--command=AT+CGSMS=3", timeout=15)
            log.info("SMS domain set to AT+CGSMS=3 (was %s)", cur.strip().replace("\n", " "))
        except Exception as exc:
            log.warning("cannot set AT+CGSMS=3 (ModemManager without --debug?): %s", exc)

    def publish_status(self):
        p = self.mqtt.publish
        inet = self.alarm("internet")
        p("status/internet", 0 if inet.state == ACTIVE else 1)
        p("status/outage_seconds", int(time.time() - inet.since) if inet.state != NORMAL and inet.since else 0)
        p("status/cause", self.internet_cause)
        p("heartbeat", int(time.time()))
        for k in ("state", "signal", "operator", "access_tech"):
            p("modem/" + k, self.modem.get(k))
        p("sim/last_sms_ok", int(self.sim.get("last_ok") or 0))
        p("sim/days_since_sms", self.sim_days())
        p("sim/test_result", self.sim.get("result") or "")
        try:
            atomic_write_json(STATUS_FILE, {
                "time": int(time.time()),
                "alarms": {aid: {"state": a.state, "since": int(a.since) if a.since else None, "detail": a.detail}
                           for aid, a in self.alarms.items()},
                "acked": {aid: a.acked_by for aid, a in self.alarms.items() if a.acked_by},
                "cause": self.internet_cause, "modem": self.modem,
                "last_sms": self.last_sms, "sent_total": self.sent_total, "queue": len(self.queue),
                "mqtt": self.mqtt.connected, "route_via_modem": self.route_via_modem, "route_iface": self.route_iface, "miniserver_internet": self.ms_internet,
                "miniserver_seen": int(self.ms_seen) if self.ms_seen else None,
                "sim": {"last_ok": self.sim.get("last_ok"), "last_test": self.sim.get("last_test"),
                        "result": self.sim.get("result"), "fault": self.sim.get("fault"),
                        "enabled": bool(self.cfg["simcheck"].get("enabled")), "days": self.cfg["simcheck"].get("days")},
            })
        except OSError as exc:
            log.error("cannot write status: %s", exc)

    # ---------------------------------------------------------- outbox (web UI)
    def read_outbox(self):
        for path in sorted(glob.glob(os.path.join(OUTBOX, "*.json"))):
            try:
                with open(path, encoding="utf-8") as fh:
                    job = json.load(fh)
                if job.get("ack"):
                    self.acknowledge(None if job["ack"] == "all" else job["ack"], self.t("web"))
                    continue
                if job.get("simcheck"):
                    self.sim_test(manual=True)
                    continue
                to = job.get("to") or None
                rcpts = self.recipients(names=to) if to else self.recipients(priority="normal")
                if to and not rcpts:
                    rcpts = self.recipients(groups=to, respect_min=False)
                self.enqueue(job.get("reason", "test"), job.get("priority", "normal"), rcpts, job["text"])
            except Exception as exc:
                log.error("outbox %s: %s", path, exc)
            finally:
                try:
                    os.remove(path)
                except OSError:
                    pass

    # ---------------------------------------------------------- main loop
    def run(self):
        os.makedirs(OUTBOX, exist_ok=True)
        log.info("LoxGuard started")
        history("start")
        errors = 0
        while True:
            try:
                self.loop_once()
                errors = 0
            except Exception:
                # one bad step (e.g. an odd config value) must not stop the alarming:
                # log it, wait a little and carry on; loxguard-run.sh restarts us if we ever exit
                errors += 1
                log.exception("error in main loop (%d in a row)", errors)
                if errors == 1:
                    history("error", detail="main loop error, see log")
                self.next_check = time.time() + min(60, 5 * errors)
                time.sleep(min(30, errors))
            time.sleep(0.5)

    def loop_once(self):
        self.reload_if_changed()
        self.read_outbox()
        if time.time() >= self.next_check:
            # set first, so a failing check does not run again right away
            self.next_check = time.time() + 30
            self.sim_daily()
            self.run_checks()
            self.check_incoming()
            self.publish_status()
            c = self.cfg["checks"]
            suspect = any(a.state == SUSPECT for a in self.alarms.values())
            self.next_check = time.time() + float(c["suspect_interval_seconds"] if suspect else c["interval_seconds"])
        self.send_next()


def main():
    setup_logging()
    try:
        LoxGuard().run()
    except KeyboardInterrupt:
        return 0
    except Exception:
        log.exception("daemon crashed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
