import base64
import time


def build_order_token(
    project_id: int,
    screen_id: int,
    sku_id: int,
    count: int,
    order_type: int,
    ts: int | None = None,
) -> str:
    table_src = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789/+="
    table_dst = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-."

    token = bytes([192])
    token += int(time.time() if ts is None else ts).to_bytes(4)
    token += int(project_id).to_bytes(4)
    token += int(screen_id).to_bytes(4)
    token += int(order_type).to_bytes(1)
    token += int(count).to_bytes(2)
    token += int(sku_id).to_bytes(4)
    return base64.b64encode(token).decode().translate(str.maketrans(table_src, table_dst))
