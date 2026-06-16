import json
import time
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
import ntplib
import questionary
from loguru import logger

from api.bilibili import BilibiliClient
from api.ticket import TicketApi
from config import ensure_auth_file, load_contact_info, save_contact_info
from utils.logger import format_api_error, setup_logger
from utils.order_token import build_order_token


CHINA_TZ = timezone(timedelta(hours=8))
ORDER_START_LEAD_SECONDS = 0.05
ORDER_INTERVAL_SECONDS = 1.0


def to_int(value: Any, default: int | None = None) -> int | None:
    if value is None or value == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def require_int(label: str, default: int | None = None) -> int:
    while True:
        answer = questionary.text(label, default="" if default is None else str(default)).ask()
        value = to_int(answer, default)
        if value is not None:
            return value
        logger.warning("请输入整数")


def compute_time_offset() -> float:
    if ntplib is None:
        return 0.0
    client = ntplib.NTPClient()
    for _ in range(2):
        try:
            resp = client.request("ntp5.tencent.com", version=4, timeout=1)
            return float(resp.tx_time - time.time())
        except Exception:
            time.sleep(0.1)
    return 0.0


def login_flow(client: BilibiliClient, api: TicketApi) -> bool | None:
    user = api.user_info()
    if user.get("code") == 0:
        data = user.get("data") or {}
        client.uid = str(data.get("mid") or client.uid or "")
        client.username = data.get("uname") or client.username
        logger.success(f"已登录: {data.get('uname')} ({data.get('mid')})")
        return True

    action = questionary.select(
        "未登录，请选择登录方式",
        choices=["二维码登录", "验证码登录(app)", "退出"],
    ).ask()
    if action is None or action == "退出":
        return None
    if action == "二维码登录":
        url, key = client.gen_qr_url()
        if not url or not key:
            return False
        logger.info("请使用 B 站客户端扫码登录")
        client.print_login_qr(url)
        if not client.wait_qr_login(key):
            return False
        user = api.user_info()
        if user.get("code") == 0:
            data = user.get("data") or {}
            client.uid = str(data.get("mid") or client.uid or "")
            client.username = data.get("uname") or client.username
            logger.success(f"已登录: {data.get('uname')} ({data.get('mid')})")
            return True
        return False

    if action == "验证码登录(app)":
        return sms_login_flow(client, api)

    return None


def sms_login_flow(client: BilibiliClient, api: TicketApi) -> bool:
    tel = questionary.text("手机号").ask()
    if not tel:
        return False
    cid = questionary.text("国家/地区码", default="86").ask() or "86"

    send_resp = client.send_sms_code(tel=tel, cid=cid)
    if send_resp.get("code") != 0:
        logger.error(f"验证码发送失败: {send_resp.get('message')}")
        return False

    data = send_resp.get("data") or {}
    captcha_key = data.get("captcha_key") or ""
    recaptcha_url = data.get("recaptcha_url") or ""
    if recaptcha_url:
        captcha = ask_geetest_result(client, recaptcha_url)
        if not captcha:
            return False
        send_resp = client.send_sms_code(tel=tel, cid=cid, captcha=captcha)
        if send_resp.get("code") != 0:
            logger.error(f"验证码发送失败: {send_resp.get('message')}")
            return False
        captcha_key = (send_resp.get("data") or {}).get("captcha_key") or ""

    if not captcha_key:
        logger.error("未获取到短信登录凭据")
        return False

    code = questionary.text("短信验证码").ask()
    if not code:
        return False

    login_resp = client.login_with_sms_code(tel=tel, cid=cid, code=code, captcha_key=captcha_key)
    if login_resp.get("code") != 0:
        logger.error(f"验证码登录失败: {login_resp.get('message')}")
        return False

    user = api.user_info()
    if user.get("code") == 0:
        data = user.get("data") or {}
        client.uid = str(data.get("mid") or client.uid or "")
        client.username = data.get("uname") or client.username
        logger.success(f"已登录: {data.get('uname')} ({data.get('mid')})")
        return True
    logger.error("验证码登录失败")
    return False


def ask_geetest_result(client: BilibiliClient, recaptcha_url: str) -> dict[str, str] | None:
    captcha = client.parse_geetest_url(recaptcha_url)

    solved = solve_geetest_slide(captcha)
    if solved:
        return solved

    gee_validate = questionary.text("gee_validate").ask()
    if not gee_validate:
        return None
    gee_challenge = questionary.text(
        "gee_challenge",
        default=f"{captcha.get('gee_challenge', '')}ac",
    ).ask()
    gee_seccode = questionary.text(
        "gee_seccode",
        default=f"{gee_validate}|jordan",
    ).ask()

    return {
        "recaptcha_token": captcha.get("recaptcha_token", ""),
        "gee_challenge": gee_challenge or "",
        "gee_validate": gee_validate,
        "gee_seccode": gee_seccode or f"{gee_validate}|jordan",
    }


def solve_geetest_slide(captcha: dict[str, str]) -> dict[str, str] | None:
    try:
        import bili_ticket_gt_python
    except ImportError:
        return None

    try:
        slide = bili_ticket_gt_python.SlidePy()
        gt = captcha.get("gee_gt") or ""
        challenge = captcha.get("gee_challenge") or ""
        (_, _) = slide.get_c_s(gt, challenge, None)
        captcha_type = slide.get_type(gt, challenge, None)
        if captcha_type != "slide":
            logger.warning(f"验证码类型不支持自动处理: {captcha_type}")
            return None
        c, s, args = slide.get_new_c_s_args(gt, challenge)
        new_challenge = args[0]
        key = slide.calculate_key(args)
        w = slide.generate_w(key, gt, new_challenge, c, s)
        _, validate = slide.verify(gt, new_challenge, w)
        if not validate:
            return None
        return {
            "recaptcha_token": captcha.get("recaptcha_token", ""),
            "gee_challenge": new_challenge,
            "gee_validate": validate,
            "gee_seccode": f"{validate}|jordan",
        }
    except Exception as exc:
        logger.warning(f"验证码自动处理失败: {exc}")
        return None


def pick_project_id() -> int:
    return require_int("项目 ID")


def load_project_detail(api: TicketApi) -> tuple[int, dict[str, Any]]:
    project_id = pick_project_id()
    detail_resp = api.item_detail(project_id)
    if detail_resp.get("code") != 0:
        logger.warning(f"项目详情接口异常: {format_api_error(detail_resp)}")
        raise RuntimeError("")
    if not extract_screens(detail_resp):
        logger.error("未从项目编号获取到场次/票档信息")
        raise RuntimeError("")

    return project_id, detail_resp


def response_data(resp: dict[str, Any] | None) -> dict[str, Any]:
    data = (resp or {}).get("data") or {}
    return data if isinstance(data, dict) else {}


def get_any(data: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        value = data.get(key)
        if value is not None and value != "":
            return value
    return default


def normalize_timestamp_number(value: int | float) -> int | None:
    ts = int(value)
    if ts <= 0:
        return None
    if ts > 10_000_000_000:
        return ts // 1000
    return ts


def parse_sale_timestamp(value: Any) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return normalize_timestamp_number(value)

    text = str(value).strip()
    if not text:
        return None
    number = to_int(text)
    if number is not None:
        return normalize_timestamp_number(number)

    normalized = (
        text.replace("年", "-")
        .replace("月", "-")
        .replace("日", " ")
        .replace("/", "-")
        .replace(".", "-")
        .replace("T", " ")
        .replace("Z", "")
        .strip()
    )
    normalized = normalized.split("（", 1)[0].split("(", 1)[0].strip()
    formats = (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%m-%d %H:%M:%S",
        "%m-%d %H:%M",
        "%m-%d",
    )
    for fmt in formats:
        try:
            parsed = datetime.strptime(normalized, fmt)
        except ValueError:
            continue
        if fmt.startswith("%m"):
            parsed = parsed.replace(year=datetime.now(CHINA_TZ).year)
        return int(parsed.replace(tzinfo=CHINA_TZ).timestamp())
    return None


def iter_dicts(value: Any):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from iter_dicts(child)
    elif isinstance(value, list):
        for child in value:
            yield from iter_dicts(child)


def find_nested_dict(source: dict[str, Any] | None, *keys: str) -> dict[str, Any]:
    for item in iter_dicts(response_data(source)):
        for key in keys:
            value = item.get(key)
            if isinstance(value, dict):
                return value
    return {}


def extract_bs_time(detail_resp: dict[str, Any]) -> int | None:
    data = response_data(detail_resp)
    sale_time = data.get("saleTimeSummary") or {}
    if not isinstance(sale_time, dict):
        sale_time = {}
    return to_int(
        get_any(
            data,
            "bsTime",
            default=get_any(sale_time, "sale_start"),
        )
    )


def load_pre_fill_info(api: TicketApi, project_id: int, detail_resp: dict[str, Any]) -> dict[str, Any]:
    bs_time = extract_bs_time(detail_resp)
    if bs_time is None:
        return {}
    resp = api.pre_fill_info(project_id, bs_time)
    if resp.get("code") != 0:
        if resp.get("code") == 11119999:
            logger.info("项目无预填信息，继续手动选择")
            return {}
        logger.debug(f"预填信息不可用: {format_api_error(resp)}")
        return {}
    return resp


def get_pre_fill_base(detail_resp: dict[str, Any], pre_fill_resp: dict[str, Any] | None = None) -> dict[str, Any]:
    return (
        find_nested_dict(pre_fill_resp, "preFillBaseInfo")
        or find_nested_dict(detail_resp, "preFillBaseInfo")
    )


def get_pre_fill_realname(detail_resp: dict[str, Any], pre_fill_resp: dict[str, Any] | None = None) -> dict[str, Any]:
    return (
        find_nested_dict(pre_fill_resp, "preFillRealnameInfo")
        or find_nested_dict(detail_resp, "preFillRealnameInfo")
    )


def pre_fill_time_matches(info: dict[str, Any], detail_resp: dict[str, Any]) -> bool:
    bs_time = extract_bs_time(detail_resp)
    if bs_time is None:
        return True
    return to_int(info.get("preFillTime")) == bs_time


def same_id(left: Any, right: Any) -> bool:
    return str(left) == str(right)


def find_screen_by_id(screens: list[dict[str, Any]], screen_id: int) -> dict[str, Any] | None:
    for screen in screens:
        if same_id(screen.get("id"), screen_id):
            return screen
    return None


def find_ticket_by_id(tickets: list[dict[str, Any]], sku_id: int) -> dict[str, Any] | None:
    for ticket in tickets:
        ticket_id = ticket.get("id")
        if same_id(ticket_id, sku_id):
            return ticket
    return None


def extract_order_sale_start(detail_resp: dict[str, Any], params: dict[str, Any]) -> int | None:
    data = response_data(detail_resp)
    sale_time = data.get("saleTimeSummary") or {}
    if not isinstance(sale_time, dict):
        sale_time = {}

    screen = find_screen_by_id(extract_screens(detail_resp), int(params.get("screen_id") or 0))
    ticket = find_ticket_by_id(extract_tickets(screen or {}), int(params.get("sku_id") or 0)) if screen else None
    candidates = []
    if ticket:
        candidates.extend(
            [
                get_any(ticket, "saleStart", "saleTime"),
                ticket.get("preSaleTime"),
            ]
        )
    if screen:
        candidates.extend(
            [
                get_any(screen, "saleStart", "saleTime"),
                screen.get("preSaleTime"),
            ]
        )
    candidates.extend(
        [
            data.get("bsTime"),
            sale_time.get("sale_start"),
        ]
    )

    for candidate in candidates:
        ts = parse_sale_timestamp(candidate)
        if ts is not None:
            return ts
    return None


def prefilled_order_params(
    project_id: int,
    detail_resp: dict[str, Any],
    pre_fill_resp: dict[str, Any] | None = None,
) -> dict[str, int] | None:
    base = get_pre_fill_base(detail_resp, pre_fill_resp)
    if not base:
        return None
    if not pre_fill_time_matches(base, detail_resp):
        return None

    screen_id = to_int(base.get("screenId"))
    sku_id = to_int(base.get("skuId"))
    count = to_int(base.get("count"), 1)
    if not screen_id or not sku_id or not count:
        return None

    screens = extract_screens(detail_resp)
    screen = find_screen_by_id(screens, screen_id)
    if not screen:
        logger.warning(f"预填场次不存在，改为手动选择: 场次编号={screen_id}")
        return None

    ticket = find_ticket_by_id(extract_tickets(screen), sku_id)
    if not ticket:
        logger.warning(f"预填票档不存在，改为手动选择: 票档编号={sku_id}")
        return None

    pay_money = ticket.get("price")
    if pay_money is None:
        logger.warning("预填票档缺少价格，改为手动选择")
        return None

    data = response_data(detail_resp)
    id_bind = int(data.get("idBind") or 2)
    logger.info(f"使用预填项目选择: 场次编号={screen_id}, 票档编号={sku_id}, 数量={count}")
    return {
        "project_id": project_id,
        "screen_id": screen_id,
        "sku_id": sku_id,
        "count": count,
        "pay_money": int(pay_money),
        "order_type": 1,
        "id_bind": id_bind,
        "is_package": int(ticket.get("is_package") or 0),
        "package_num": int(ticket.get("package_num") or 1),
    }


def pick_order_params(
    project_id: int,
    detail_resp: dict[str, Any],
    pre_fill_resp: dict[str, Any] | None = None,
) -> dict[str, int]:
    prefilled = prefilled_order_params(project_id, detail_resp, pre_fill_resp)
    if prefilled:
        return prefilled

    screens = extract_screens(detail_resp)
    if not screens:
        raise RuntimeError("未从项目 ID 获取到场次信息")

    screen = questionary.select(
        "选择场次",
        choices=[
            questionary.Choice(
                title=f"{item.get('name')} | {item.get('sale_flag', '')}".strip(" |"),
                value=item,
            )
            for item in screens
        ],
    ).ask()
    if not screen:
        raise RuntimeError("未选择场次")

    tickets = extract_tickets(screen)
    if not tickets:
        raise RuntimeError("未从项目 ID 获取到票档信息")

    ticket = questionary.select(
        "选择票档",
        choices=[
            questionary.Choice(
                title=(
                    f"{item.get('desc') or item.get('name')} | "
                    f"{format_price(item.get('price'))}"
                ),
                value=item,
            )
            for item in tickets
        ],
    ).ask()
    if not ticket:
        raise RuntimeError("未选择票档")

    screen_id = screen.get("id")
    sku_id = ticket.get("id")
    pay_money = ticket.get("price")
    if not screen_id or not sku_id or pay_money is None:
        raise RuntimeError("场次或票档缺少必要字段")

    count = require_int("数量", 1)
    data = detail_resp.get("data") or {}
    id_bind = int(data.get("idBind") or 2)
    return {
        "project_id": project_id,
        "screen_id": screen_id,
        "sku_id": sku_id,
        "count": count,
        "pay_money": pay_money,
        "order_type": 1,
        "id_bind": id_bind,
        "is_package": int(ticket.get("is_package") or 0),
        "package_num": int(ticket.get("package_num") or 1),
    }


def extract_screens(detail_resp: dict[str, Any]) -> list[dict[str, Any]]:
    data = detail_resp.get("data") or {}
    screens = data.get("screenList") or []
    if not isinstance(screens, list):
        return []
    parsed = []
    for screen in screens:
        if not isinstance(screen, dict):
            continue
        item = dict(screen)
        sale_flag = screen.get("saleFlag") or {}
        if isinstance(sale_flag, dict):
            item["sale_flag"] = sale_flag.get("display_name") or ""
        parsed.append(item)
    return parsed


def extract_tickets(screen: dict[str, Any]) -> list[dict[str, Any]]:
    tickets = screen.get("ticket_list") or []
    return [item for item in tickets if isinstance(item, dict)]


def format_price(value: Any) -> str:
    try:
        return f"{int(value) / 100:.2f} 元"
    except (TypeError, ValueError):
        return str(value)


def get_buyer_info_mode(detail_resp: dict[str, Any]) -> str:
    data = detail_resp.get("data") or {}
    return str(data.get("buyerInfo") or "")


def extract_order_requirements(
    detail_resp: dict[str, Any],
    params: dict[str, Any],
) -> dict[str, Any]:
    data = response_data(detail_resp)
    id_bind = to_int(data.get("idBind"))
    buyer_info = get_buyer_info_mode(detail_resp)
    contact_notice = to_int(data.get("contactNotice"), 0) or 0

    if id_bind is None:
        id_bind = 2 if buyer_info else 0

    return {
        "id_bind": int(id_bind or 0),
        "need_contact": 1 if int(id_bind or 0) == 0 or contact_notice == 1 else 0,
        "contact_notice_text": "",
    }


def get_order_identity(
    api: TicketApi,
    project_id: int,
    prepare_token: str,
    count: int,
) -> tuple[list[dict[str, Any]] | None, dict[str, Any] | None, dict[str, Any]]:
    resp = api.confirm_info(project_id, prepare_token)
    if resp.get("code") != 0:
        logger.warning(f"确认信息获取失败: {format_api_error(resp)}")
        return None, None, {}

    info = resp.get("data") or {}
    id_bind = int(info.get("id_bind") or 0)
    need_contact = int(info.get("need_contact") or 0)

    if id_bind == 0:
        contact_info = info.get("contact_info")
        if need_contact and not contact_info:
            contact_info = manual_contact()
        return [], contact_info, info

    buyer_resp = api.buyer_list()
    if buyer_resp.get("code") != 0:
        logger.warning(f"购票人列表获取失败: {format_api_error(buyer_resp)}")
        return None, None, info

    buyers = (buyer_resp.get("data") or {}).get("list") or []
    valid = [sanitize_buyer(item) for item in buyers if item.get("id")]
    if not valid:
        logger.warning("未获取到可用购票人")
        return None, None, info

    choices = [
        questionary.Choice(
            title=f"{buyer.get('name')} | {buyer.get('tel')} | {buyer.get('personal_id')} | id={buyer.get('id')}",
            value=buyer,
        )
        for buyer in valid
    ]
    while True:
        selected = questionary.checkbox("选择购票人", choices=choices).ask()
        if selected is None:
            return None, None, info
        if len(selected) == count:
            return selected, None, info
        logger.warning(f"请选择 {count} 位购票人")


def normalize_contact_info(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    name = raw.get("username") or raw.get("name") or raw.get("buyer")
    tel = raw.get("tel") or raw.get("phone")
    if not name or not tel:
        return None
    return {
        "uid": raw.get("uid"),
        "username": name,
        "tel": tel,
    }


def manual_contact() -> dict[str, Any]:
    saved = load_contact_info() or {}
    contact_info = {
        "uid": None,
        "username": questionary.text("联系人姓名", default=str(saved.get("username") or saved.get("name") or "")).ask() or "",
        "tel": questionary.text("联系人手机号", default=str(saved.get("tel") or "")).ask() or "",
    }
    save_contact_info(contact_info)
    return contact_info

def sanitize_buyer(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": raw.get("id"),
        "name": raw.get("name") or raw.get("buyer"),
        "tel": raw.get("tel"),
        "personal_id": raw.get("personal_id"),
        "id_type": raw.get("id_type", 0),
    }


def extract_pre_fill_buyer_ids(
    detail_resp: dict[str, Any],
    pre_fill_resp: dict[str, Any] | None = None,
) -> list[str]:
    realname = get_pre_fill_realname(detail_resp, pre_fill_resp)
    if not realname or not pre_fill_time_matches(realname, detail_resp):
        return []
    raw_ids = realname.get("buyerIds") or []
    if not isinstance(raw_ids, list):
        return []
    return [str(item) for item in raw_ids if item is not None and str(item) != ""]


def prefilled_buyers(
    valid_buyers: list[dict[str, Any]],
    count: int,
    detail_resp: dict[str, Any],
    pre_fill_resp: dict[str, Any] | None = None,
) -> list[dict[str, Any]] | None:
    buyer_ids = extract_pre_fill_buyer_ids(detail_resp, pre_fill_resp)
    if not buyer_ids:
        return None

    buyers_by_id = {str(buyer.get("id")): buyer for buyer in valid_buyers if buyer.get("id") is not None}
    selected = []
    missing = []
    for buyer_id in buyer_ids:
        buyer = buyers_by_id.get(buyer_id)
        if buyer:
            selected.append(buyer)
        else:
            missing.append(buyer_id)

    if missing:
        logger.warning(f"预填购票人不在购票人列表中: {', '.join(missing)}")
        return None
    if len(selected) != count:
        logger.warning(f"预填购票人数量不匹配，需要 {count} 位，实际 {len(selected)} 位")
        return None

    names = ", ".join(str(buyer.get("name") or buyer.get("id")) for buyer in selected)
    logger.info(f"使用预填购票人: {names}")
    return selected


def prefilled_contact_info(
    detail_resp: dict[str, Any],
    pre_fill_resp: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    realname = get_pre_fill_realname(detail_resp, pre_fill_resp)
    if not realname or not pre_fill_time_matches(realname, detail_resp):
        return None
    name = realname.get("name")
    tel = realname.get("phone")
    if not name or not tel:
        return None
    logger.info(f"使用预填联系人: {name} | {tel}")
    return {"uid": None, "username": name, "tel": tel}


def choose_buyers(
    api: TicketApi,
    count: int,
    detail_resp: dict[str, Any],
    pre_fill_resp: dict[str, Any] | None = None,
) -> list[dict[str, Any]] | None:
    buyer_resp = api.buyer_list()
    if buyer_resp.get("code") != 0:
        logger.warning(f"购票人列表获取失败: {format_api_error(buyer_resp)}")
        return None

    buyer_list = (buyer_resp.get("data") or {}).get("list") or []
    valid = [sanitize_buyer(item) for item in buyer_list if item.get("id")]
    if not valid:
        logger.warning("未获取到可用购票人")
        return None

    selected = prefilled_buyers(valid, count, detail_resp, pre_fill_resp)
    if selected is not None:
        return selected

    choices = [
        questionary.Choice(
            title=f"{buyer.get('name')} | {buyer.get('tel')} | {buyer.get('personal_id')} | id={buyer.get('id')}",
            value=buyer,
        )
        for buyer in valid
    ]
    while True:
        selected = questionary.checkbox("选择购票人", choices=choices).ask()
        if selected is None:
            return None
        if len(selected) == count:
            return selected
        logger.warning(f"请选择 {count} 位购票人")


class OrderFrequency:
    ONE_SECOND_LIMIT_CODES = {100001, 100041, 900002, 3}
    ACCOUNT_ONE_SECOND_CODES = {900001}

    def __init__(self, interval: float = ORDER_INTERVAL_SECONDS, delta: float = 0.05):
        self.interval = max(interval, 0)
        self.delta = max(delta, 0)
        self.last_order_time = 0.0
        self.last_order_check_time = 0.0
        self.last_account_check_time = 0.0
        self.count_412 = 0

    def mark_response(self, resp: dict[str, Any]) -> None:
        try:
            code = int(resp.get("code"))
        except (TypeError, ValueError):
            return

        if code == 412:
            self.count_412 = 0
            logger.warning("返回 412，暂停 300 秒")
            time.sleep(300)
            return

        if code in self.ACCOUNT_ONE_SECOND_CODES:
            self.last_account_check_time = time.time()
        if code in self.ONE_SECOND_LIMIT_CODES or 200 <= code < 299:
            self.last_order_check_time = time.time()
        if 200 <= code < 299:
            self.last_order_time = time.time()

    def wait_next(self) -> None:
        now = time.time()
        waits = [self.interval]
        order_wait = self.last_order_time + 5 - self.delta - now
        if order_wait > 0:
            waits.append(order_wait)

        account_check_wait = self.last_account_check_time + 1 - now
        if account_check_wait > 0:
            waits.append(account_check_wait)

        check_wait = self.last_order_check_time + 1 - self.delta - now
        if check_wait > 0:
            waits.append(check_wait)

        time.sleep(max(waits))


def format_timestamp(ts: int) -> str:
    return datetime.fromtimestamp(ts, CHINA_TZ).strftime("%Y-%m-%d %H:%M:%S")


def format_seconds(seconds: float) -> str:
    seconds = max(0, int(seconds))
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    if hours:
        return f"{hours}小时 {minutes}分 {seconds}秒"
    if minutes:
        return f"{minutes}分 {seconds}秒"
    return f"{seconds}秒"


def wait_until_sale_start(sale_start_ts: int | None, time_offset: float) -> None:
    if sale_start_ts is None:
        logger.info("未解析到开售时间，立即开始下单")
        return

    target_ts = sale_start_ts - ORDER_START_LEAD_SECONDS
    remaining = target_ts - (time.time() + time_offset)
    if remaining <= 0:
        return

    logger.info(
        f"定时下单时间: {format_timestamp(sale_start_ts)}，"
        f"等待 {format_seconds(remaining)}"
    )
    while True:
        remaining = target_ts - (time.time() + time_offset)
        if remaining <= 0:
            break
        if remaining > 60:
            logger.info(f"等待开售: {format_seconds(remaining)}")
            time.sleep(min(60, remaining - 30))
        elif remaining > 5:
            time.sleep(min(1, remaining - 4))
        else:
            time.sleep(min(0.02, remaining))


def create_order_once(
    api: TicketApi,
    params: dict[str, Any],
    buyers: list[dict[str, Any]],
    contact_info: dict[str, Any] | None,
    order_token: str,
    request_ts_ms: int | None = None,
) -> dict[str, Any] | None:
    return api.create_order(
        token=order_token,
        buyers=buyers,
        contact_info=contact_info,
        request_ts_ms=request_ts_ms,
        **params,
    )


def handle_order_success(
    api: TicketApi,
    params: dict[str, Any],
    order_data: dict[str, Any],
) -> None:
    order_id = order_data.get("orderId")
    order_token = order_data.get("token")
    logger.success(f"订单创建成功: {order_id}")

    status = {}
    for _ in range(5):
        status = api.create_status(params["project_id"], order_id, order_token)
        if status.get("code") == 0:
            break

    pay_param = (status.get("data") or {}).get("payParam")
    if pay_param and questionary.confirm("request pay params?", default=False).ask():
        channel = questionary.select("pay channel", choices=["alipay", "wechat"]).ask() or "alipay"
        pay_resp = api.pay(pay_param, channel=channel)
        if pay_resp.get("code") != 0:
            logger.error(f"支付参数获取失败: {format_api_error(pay_resp)}")


def run_order_flow(client: BilibiliClient, api: TicketApi) -> None:
    try:
        project_id, detail_resp = load_project_detail(api)
    except RuntimeError as exc:
        if str(exc):
            logger.error(str(exc))
        return
    pre_fill_resp = load_pre_fill_info(api, project_id, detail_resp)

    try:
        params = pick_order_params(project_id, detail_resp, pre_fill_resp)
    except RuntimeError as exc:
        logger.error(str(exc))
        return

    time_offset = compute_time_offset()
    sale_start_ts = extract_order_sale_start(detail_resp, params)
    data = response_data(detail_resp)
    project_name = data.get("name") or data.get("projectName") or data.get("project_name") or data.get("itemsName")
    if project_name:
        sale_start_text = format_timestamp(sale_start_ts) if sale_start_ts is not None else "未解析"
        logger.info(f"项目: {project_name}，开售时间: {sale_start_text}")
    logger.info(f"时间校准偏移: {time_offset:.3f} 秒")

    requirements = extract_order_requirements(detail_resp, params)
    params["id_bind"] = requirements["id_bind"]
    params["need_contact"] = requirements["need_contact"]
    params["contact_notice_text"] = requirements["contact_notice_text"]
    logger.info(
        f"下单信息要求: 实名={'是' if params['id_bind'] in (1, 2) else '否'}，"
        f"联系人={'是' if params['need_contact'] else '否'}"
    )

    buyers, contact_info = None, None
    if params["id_bind"] in (1, 2):
        buyers = choose_buyers(api, params["count"], detail_resp, pre_fill_resp)
        if buyers is None:
            return
    else:
        buyers = []

    if params["need_contact"]:
        contact_info = (
            prefilled_contact_info(detail_resp, pre_fill_resp)
            or normalize_contact_info(load_contact_info())
            or manual_contact()
        )

    sale_start_remaining = (
        sale_start_ts - (time.time() + time_offset)
        if sale_start_ts is not None
        else None
    )
    if sale_start_remaining is None or sale_start_remaining <= 0:
        stock = api.stock_check(params["project_id"], params["screen_id"], params["sku_id"])
        if stock.get("code") != 0:
            logger.warning(f"库存检查失败，继续尝试下单: {format_api_error(stock)}")
        else:
            stock_data = stock.get("data") or {}
            if stock_data.get("hasStock") is False:
                logger.warning("当前票档无库存，继续尝试下单")
    else:
        logger.info("开售时间未到，跳过开售前库存检查")

    frequency = OrderFrequency()
    wait_until_sale_start(sale_start_ts, time_offset)

    while True:
        ts_ms = int((time.time() + time_offset) * 1000)
        order_token = build_order_token(
            project_id=params["project_id"],
            screen_id=params["screen_id"],
            sku_id=params["sku_id"],
            count=params["count"],
            order_type=params["order_type"],
            ts=ts_ms // 1000,
        )

        create_resp = create_order_once(
            api=api,
            params=params,
            buyers=buyers,
            contact_info=contact_info,
            order_token=order_token,
            request_ts_ms=ts_ms,
        )
        if create_resp is None:
            return

        frequency.mark_response(create_resp)
        if create_resp.get("code") == 0:
            handle_order_success(api, params, create_resp.get("data") or {})
            try:
                logger.info("下单成功，等待 10 分钟后继续")
                time.sleep(60 * 10)
                continue
            except KeyboardInterrupt:
                logger.info("下单循环已停止")
                return

        try:
            code = int(create_resp.get("code"))
        except (TypeError, ValueError):
            code = None
        if code in (-401, -352, 412, 100044):
            logger.error(f"创建订单遇到当前程序无法处理的状态: {format_api_error(create_resp)}")
        else:
            logger.error(f"创建订单失败: {format_api_error(create_resp)}")
        frequency.wait_next()


def main() -> int:
    setup_logger()
    ensure_auth_file()

    client = BilibiliClient()
    api = TicketApi(client)
    logged_in = False
    try:
        login_result = login_flow(client, api)
    except KeyboardInterrupt:
        logger.warning("操作已取消，已返回主菜单")
    else:
        if login_result is None:
            return 0
        logged_in = bool(login_result)
        if logged_in:
            client.refresh_web_ticket()
        else:
            logger.error("登录未完成，已返回主菜单")

    while True:
        choices = ["下单流程", "重新登录", "退出"] if logged_in else ["登录", "退出"]
        try:
            action = questionary.select("主菜单", choices=choices).ask()
        except KeyboardInterrupt:
            logger.warning("操作已取消，已返回主菜单")
            continue
        if action is None or action == "退出":
            return 0

        if action in ("登录", "重新登录"):
            try:
                login_result = login_flow(client, api)
            except KeyboardInterrupt:
                logger.warning("登录已取消，已返回主菜单")
                continue
            if login_result is None:
                continue
            logged_in = bool(login_result)
            if logged_in:
                client.refresh_web_ticket()
            else:
                logger.error("登录未完成，已返回主菜单")
            continue

        if action == "下单流程":
            if not logged_in:
                logger.warning("请先登录")
                continue
            try:
                run_order_flow(client, api)
            except KeyboardInterrupt:
                logger.warning("下单流程已停止，已返回主菜单")
            continue


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        logger.warning("操作已取消，程序已退出")
        raise SystemExit(0)
