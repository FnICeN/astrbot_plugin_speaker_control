"""Load device IDs from the local, untracked configuration file."""

import json
from pathlib import Path


CONFIG_PATH = Path(__file__).with_name("device_config.json")


class DeviceConfigError(Exception):
    pass


def load_device_did(key: str, config_path: Path = CONFIG_PATH) -> str:
    if not config_path.is_file():
        raise DeviceConfigError(
            "请复制 device_config.example.json 为 device_config.json 并填写设备 DID"
        )

    try:
        with config_path.open("r", encoding="utf-8") as config_file:
            config = json.load(config_file)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise DeviceConfigError("device_config.json 无法读取或 JSON 格式有误") from exc

    if not isinstance(config, dict):
        raise DeviceConfigError("device_config.json 须为 JSON 对象")

    did = config.get(key)
    if not isinstance(did, str) or not did.strip():
        raise DeviceConfigError(f"请在 device_config.json 中填写 {key}")
    return did.strip()
