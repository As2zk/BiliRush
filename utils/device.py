import base64
import hashlib
import json
import os
import random
import uuid
from typing import Any

from cryptography.hazmat.primitives import padding as sym_padding
from cryptography.hazmat.primitives.asymmetric import padding as asym_padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


def build_encrypted_device_meta(client: Any, public_key: Any) -> tuple[str, str]:
    key = os.urandom(16)
    plain = json.dumps(
        build_device_meta_payload(client),
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")

    padder = sym_padding.PKCS7(128).padder()
    padded = padder.update(plain) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key), modes.CBC(key)).encryptor()
    device_meta = (encryptor.update(padded) + encryptor.finalize()).hex().upper()

    encrypted_key = public_key.encrypt(key, asym_padding.PKCS1v15())
    dt = base64.b64encode(encrypted_key).decode("ascii")
    return device_meta, dt


def build_device_meta_payload(client: Any) -> dict[str, Any]:
    width = random.choice([1080, 1216, 1440])
    height = random.choice([2400, 2640, 3200])
    cpu_count = random.choice([8, 10])
    base = {
        "adid": str(uuid.uuid4()),
        "android_id": hashlib.md5(client.buvid.encode()).hexdigest()[:16],
        "applist": [
            "tv.danmaku.bili",
            "com.android.settings",
            "com.android.providers.media",
            "com.heytap.market",
            "com.coloros.weather2",
        ],
        "app_version": client.app_version,
        "app_build": client.app_build,
        "battery": random.randint(45, 98),
        "battery_health": 2,
        "battery_plugged": random.choice([0, 1, 2]),
        "battery_present": True,
        "battery_scale": 100,
        "battery_status": random.choice([2, 3, 5]),
        "battery_temperature": random.randint(280, 360),
        "battery_voltage": random.randint(3800, 4400),
        "brand": client.brand,
        "bootloader": "unknown",
        "board": "pineapple",
        "brightness": random.randint(80, 240),
        "build_id": "AP3A.240617.008",
        "build_incremental": "Q.20260501",
        "build_product": client.model,
        "build_tags": "release-keys",
        "build_type": "user",
        "carrier": "46001",
        "cpu_count": cpu_count,
        "cpu_hardware": "qcom",
        "cpu_max_freq": "3187200",
        "cpu_min_freq": "300000",
        "cpu_abi": "arm64-v8a",
        "cpu_abi2": "",
        "density": 3.0,
        "device": client.model,
        "device_id": client.fp,
        "device_name": f"{client.brand}{client.model}",
        "display": "AP3A.240617.008 release-keys",
        "fingerprint": (
            f"{client.brand}/{client.model}/{client.model}:16/AP3A.240617.008/"
            f"{random.randint(100000, 999999)}:user/release-keys"
        ),
        "free_memory": random.randint(3_000_000_000, 9_000_000_000),
        "free_storage": random.randint(60_000_000_000, 180_000_000_000),
        "gaid": str(uuid.uuid4()),
        "gl_renderer": "Adreno (TM) 750",
        "gl_vendor": "Qualcomm",
        "has_bluetooth": True,
        "has_camera": True,
        "has_flash": True,
        "has_gps": True,
        "has_nfc": True,
        "has_telephony": True,
        "hardware": "qcom",
        "host": "dg02-pool",
        "imei": "",
        "imsi": "",
        "ip": "",
        "is_emulator": 0,
        "is_root": 0,
        "kernel": "Linux 6.1",
        "language": "zh",
        "locale": "zh_CN",
        "mac": "02:00:00:00:00:00",
        "manufacturer": client.brand,
        "meid": "",
        "model": client.model,
        "network": "wifi",
        "network_operator": "46001",
        "network_type": 1,
        "oaid": str(uuid.uuid4()),
        "os": "Android",
        "osver": "16",
        "platform": "android",
        "product": client.model,
        "radio": "unknown",
        "ram": random.randint(10_000_000_000, 17_000_000_000),
        "resolution": f"{width}*{height}",
        "rom": "ColorOS",
        "screen_brightness_mode": random.choice([0, 1]),
        "screen": f"{width}x{height}",
        "screen_density": 480,
        "screen_height": height,
        "screen_inches": 6.8,
        "screen_width": width,
        "sdk_int": 36,
        "serial": "unknown",
        "sim_country": "cn",
        "sim_operator": "46001",
        "sim_state": 5,
        "sound_effects_enabled": 1,
        "supported_abis": ["arm64-v8a", "armeabi-v7a", "armeabi"],
        "timezone": "Asia/Shanghai",
        "total_storage": random.randint(230_000_000_000, 520_000_000_000),
        "total_memory": random.randint(10_000_000_000, 17_000_000_000),
        "touchscreen": True,
        "usb_debug": 0,
        "user_agent": client.app_ua,
        "ua": client.app_ua,
        "version": client.app_version,
        "volume_alarm": random.randint(3, 7),
        "volume_music": random.randint(4, 12),
        "volume_notification": random.randint(3, 7),
        "volume_ring": random.randint(3, 7),
        "volume_system": random.randint(3, 7),
        "vpn": False,
        "wifi_bssid": "02:00:00:00:00:00",
        "wifi_ip": "",
        "wifi_mac": "02:00:00:00:00:00",
        "wifi_ssid": "<unknown ssid>",
        "xposed": False,
    }
    sensors = [
        "accelerometer",
        "gyroscope",
        "light",
        "magnetic_field",
        "proximity",
        "rotation_vector",
        "step_counter",
    ]
    base["sensor_list"] = sensors
    for index, name in enumerate(sensors, start=1):
        base[f"sensor_{index}_name"] = name
        base[f"sensor_{index}_vendor"] = "QTI"
        base[f"sensor_{index}_version"] = 1
    for index in range(1, cpu_count + 1):
        base[f"cpu{index}_online"] = True
        base[f"cpu{index}_cur_freq"] = str(random.randint(300000, 3187200))
    return base
