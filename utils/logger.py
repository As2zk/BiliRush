import sys

from loguru import logger


STATUS_MESSAGES = {
    -114514: "网络请求失败",
    -401: "当前程序无法处理",
    3: "当前程序无法处理",
    221: "当前程序无法处理",
    219: "当前程序无法处理",
    412: "当前程序无法处理",
    429: "请求被限流",
    100001: "",
    100009: "库存不足",
    100041: "提前下单限制",
    100044: "当前程序无法处理",
    900001: "当前程序无法处理",
    900002: "当前程序无法处理",
}


def setup_logger(debug: bool = True):
    logger.remove()
    logger.add(
        sys.stdout,
        level="DEBUG" if debug else "INFO",
        colorize=True,
        format=(
            "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
            "<level>{level: <8}</level> | <level>{message}</level>"
        ),
    )
    return logger


def status_message(code: object) -> str:
    try:
        return STATUS_MESSAGES.get(int(code), "")
    except (TypeError, ValueError):
        return ""


def format_api_error(resp: dict) -> str:
    code = resp.get("code")
    message = resp.get("message") or resp.get("msg") or ""
    hint = status_message(code)
    if hint and message:
        return f"{code} - {message} ({hint})"
    if hint:
        return f"{code} - {hint}"
    if message:
        return f"{code} - {message}"
    return str(code)
