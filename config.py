import json
import sys
from pathlib import Path
from typing import Any


def get_application_path() -> Path:
    if "__compiled__" in globals():
        if sys.argv and sys.argv[0]:
            return Path(sys.argv[0]).resolve().parent
        return Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_config_dir() -> Path:
    return get_application_path() / "configs"


def get_auth_path() -> Path:
    return get_config_dir() / "cookies.json"


def ensure_config_dir() -> None:
    get_config_dir().mkdir(parents=True, exist_ok=True)


def default_auth() -> dict[str, Any]:
    return {"cookies": {}, "login_method": "", "contact_info": None}


def ensure_auth_file() -> Path:
    ensure_config_dir()
    auth_path = get_auth_path()
    if not auth_path.exists():
        auth_path.write_text(
            json.dumps(default_auth(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return auth_path


def load_auth() -> dict[str, Any]:
    auth_path = ensure_auth_file()
    try:
        data = json.loads(auth_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return default_auth()
        data.setdefault("cookies", {})
        data.setdefault("login_method", "")
        data.setdefault("contact_info", None)
        return data
    except Exception:
        return default_auth()


def save_auth(cookies: dict[str, str], login_method: str = "") -> None:
    auth_path = ensure_auth_file()
    data = load_auth()
    data["cookies"] = cookies
    data["login_method"] = login_method
    auth_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_contact_info() -> dict[str, Any] | None:
    contact = load_auth().get("contact_info")
    return contact if isinstance(contact, dict) else None


def save_contact_info(contact_info: dict[str, Any]) -> None:
    auth_path = ensure_auth_file()
    data = load_auth()
    data["contact_info"] = contact_info
    auth_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
