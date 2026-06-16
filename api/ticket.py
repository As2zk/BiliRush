import json
import random
import time
from typing import Any

from api.bilibili import BilibiliClient


class TicketApi:
    def __init__(self, client: BilibiliClient):
        self.client = client

    def user_info(self) -> dict[str, Any]:
        return self.client.get(
            "https://show.bilibili.com/ticket-c/user/getUserLoginInfo",
            params={"web_location": "mall.ticket-detail"},
            headers=self._ticket_headers(),
        )

    def item_detail(self, project_id: int) -> dict[str, Any]:
        mall_resp = self.client.post(
            "https://mall.bilibili.com/mall-search-items/items_detail/info",
            json={
                "itemsId": project_id,
                "itemsDetailPageType": 3,
                "from": "newhomepage" if self.client.is_app_login() else "pwyx",
            },
            headers=self._ticket_headers(json_content=True, referer=self.detail_referer(project_id)),
        )
        if mall_resp.get("code") in (0, None) and mall_resp.get("success", True) and mall_resp.get("data"):
            mall_resp["code"] = 0
            mall_resp["message"] = mall_resp.get("message") or mall_resp.get("msg") or "success"
            return mall_resp

        return self.client.get(
            "https://show.bilibili.com/api/ticket/project/getV2",
            params={"version": 134, "id": project_id, "servicewechat": ""},
            headers=self._ticket_headers(referer=self.detail_referer(project_id)),
        )

    def prepare(
        self,
        project_id: int,
        screen_id: int,
        sku_id: int,
        count: int,
        order_type: int,
        buyer_info_mode: str,
    ) -> dict[str, Any]:
        payload = {
            "project_id": project_id,
            "screen_id": screen_id,
            "order_type": order_type,
            "count": count,
            "sku_id": sku_id,
            "buyer_info": buyer_info_mode,
            "token": "",
            "ignoreRequestLimit": True,
            "ticket_agent": "",
            "requestSource": "neul-next",
        }
        return self.client.post(
            f"https://show.bilibili.com/api/ticket/order/prepare?project_id={project_id}",
            json=payload,
            headers=self._ticket_headers(json_content=True),
        )

    def confirm_info(self, project_id: int, token: str) -> dict[str, Any]:
        params = {
                "project_id": project_id,
                "requestSource": "neul-next",
                "timestamp": int(time.time() * 1000),
                "token": token,
        }
        if self.client.is_app_login():
            params["show_cashier"] = "1"
        headers = (
            self._app_ticket_headers(json_content=True, referer=self.confirm_referer(project_id, token))
            if self.client.is_app_login()
            else self._ticket_headers(referer=self.confirm_referer(project_id, token))
        )
        return self.client.get(
            "https://show.bilibili.com/api/ticket/order/confirmInfo",
            params=params,
            headers=headers,
        )

    def buyer_list(self) -> dict[str, Any]:
        return self.client.get(
            "https://show.bilibili.com/api/ticket/buyer/list",
            params={"nomask": "1"},
            headers=self._ticket_headers(referer="https://mall.bilibili.com/"),
        )

    def pre_fill_info(self, project_id: int, bs_time: int | str | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"id": project_id}
        if bs_time is not None:
            params["bsTime"] = bs_time
            params["bs_time"] = bs_time
        return self.client.get(
            "https://show.bilibili.com/ticket-c/project/preFillInfo",
            params=params,
            headers=self._ticket_headers(referer=self.detail_referer(project_id)),
        )

    def stock_check(self, project_id: int, screen_id: int, sku_id: int) -> dict[str, Any]:
        return self.client.post(
            "https://show.bilibili.com/api/ticket/stock/check",
            json={"projectId": str(project_id), "skuId": int(sku_id), "screenId": int(screen_id)},
            headers=self._ticket_headers(json_content=True),
        )

    def create_order(
        self,
        project_id: int,
        screen_id: int,
        sku_id: int,
        count: int,
        pay_money: int,
        order_type: int,
        id_bind: int,
        token: str,
        buyers: list[dict[str, Any]] | None = None,
        contact_info: dict[str, Any] | None = None,
        need_contact: int = 0,
        contact_notice_text: str = "",
        is_package: int = 0,
        package_num: int = 1,
        request_ts_ms: int | None = None,
    ) -> dict[str, Any]:
        now = int(request_ts_ms or time.time() * 1000)
        payload: dict[str, Any] = {
            "project_id": project_id,
            "screen_id": screen_id,
            "count": count,
            "pay_money": pay_money,
            "order_type": order_type,
            "timestamp": now,
            "id_bind": id_bind,
            "need_contact": need_contact,
            "contactNoticeText": contact_notice_text,
            "is_package": is_package,
            "package_num": package_num,
            "contactInfo": contact_info,
            "sku_id": sku_id,
            "coupon_code": "",
            "again": 0,
            "token": token,
            "deviceId": self.client.devicefp,
            "clickPosition": {
                "x": random.randint(220, 340),
                "y": random.randint(680, 790) if self.client.is_app_login() else random.randint(840, 930),
                "origin": now - random.randint(1500, 5000),
                "now": now,
            },
            "requestSource": "neul-next",
        }
        if self.client.is_app_login():
            payload["version"] = "1.1.0"
        if id_bind in (1, 2):
            # 遮挡敏感信息
            masked_buyers = []
            for buyer in (buyers or []):
                masked = buyer.copy()
                if "tel" in masked and len(masked["tel"]) > 7:
                    masked["tel"] = masked["tel"][:3] + "****" + masked["tel"][-4:]
                if "personal_id" in masked and len(masked["personal_id"]) > 8:
                    masked["personal_id"] = masked["personal_id"][:4] + "*" * (len(masked["personal_id"]) - 8) + masked["personal_id"][-4:]
                masked_buyers.append(masked)
            payload["buyer_info"] = json.dumps(masked_buyers, ensure_ascii=False)
        else:
            payload["buyer_info"] = ""
            if contact_info:
                payload["buyer"] = contact_info.get("username") or contact_info.get("name") or ""
                payload["tel"] = contact_info.get("tel") or ""
        query = f"project_id={project_id}"
        headers = self._ticket_headers(json_content=True, referer="https://mall.bilibili.com/")

        return self.client.post(
            f"https://show.bilibili.com/api/ticket/order/createV2?{query}",
            json=payload,
            headers=headers,
        )

    def create_status(self, project_id: int, order_id: str | int, token: str) -> dict[str, Any]:
        headers = (
            self._app_ticket_headers(json_content=True, referer=self.confirm_referer(project_id, ""))
            if self.client.is_app_login()
            else self._ticket_headers(referer=self.confirm_referer(project_id, ""))
        )
        return self.client.get(
            "https://show.bilibili.com/api/ticket/order/createstatus",
            params={"orderId": order_id, "project_id": project_id, "token": token},
            headers=headers,
        )

    def pay(self, pay_param: dict[str, Any], channel: str = "alipay") -> dict[str, Any]:
        payload = dict(pay_param)
        payload.update(
            {
                "payChannel": channel,
                "payChannelId": 10007 if channel == "alipay" else 10003,
                "realChannel": channel,
                "accessKey": self.client.get_access_key(),
                "sdkVersion": "1.5.6",
                "network": "WiFi",
                "appName": "tv.danmaku.bili",
                "appVersion": int(self.client.app_build),
                "extField": '{"naAliPreSign":-1}' if channel == "alipay" else "{}",
                "device": "ANDROID",
            }
        )
        return self.client.post(
            "https://pay.bilibili.com/payplatform/pay/pay",
            params=self.client.app_sign_params(),
            json=payload,
            headers={
                "User-Agent": self.client.app_ua,
                "Content-Type": "application/json",
                "x-bili-mid": self.client.uid or self.client.session.cookies.get("DedeUserID") or "",
            },
        )

    def app_event(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.client.post(
            "https://mall.bilibili.com/mall-dayu/muggle/iam",
            params=self.client.mall_app_sign_params(),
            json=payload or {"eventList": [], "imei": ""},
            headers=self._app_headers(json_content=True),
        )

    def _web_headers(
        self,
        json_content: bool = False,
        referer: str = "https://mall.bilibili.com/",
    ) -> dict[str, str]:
        headers = {
            "User-Agent": self.client.web_ua,
            "Accept": "*/*",
            "Origin": "https://mall.bilibili.com",
            "Referer": referer,
            "Pragma": "no-cache",
            "Cache-Control": "no-cache",
            "sec-ch-ua": self.client.web_sec_ch_ua,
            "sec-ch-ua-mobile": "?1",
            "sec-ch-ua-platform": '"Android"',
            "sec-fetch-site": "same-site",
            "sec-fetch-mode": "cors",
            "sec-fetch-dest": "empty",
            "Accept-Language": "zh-CN,zh;q=0.9,ja-JP;q=0.8,ja;q=0.7,en;q=0.6,zh-TW;q=0.5",
        }
        if json_content:
            headers["Content-Type"] = "application/json"
        return headers

    def _app_web_headers(
        self,
        json_content: bool = False,
        referer: str = "https://mall.bilibili.com/",
    ) -> dict[str, str]:
        headers = {
            "User-Agent": self.client.app_webview_ua,
            "Accept": "*/*",
            "Origin": "https://mall.bilibili.com",
            "Referer": referer,
            "X-Requested-With": "tv.danmaku.bili",
            "sec-ch-ua": self.client.app_webview_sec_ch_ua,
            "sec-ch-ua-mobile": "?1",
            "sec-ch-ua-platform": '"Android"',
            "sec-fetch-site": "same-site",
            "sec-fetch-mode": "cors",
            "sec-fetch-dest": "empty",
            "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
        }
        if json_content:
            headers["Content-Type"] = "application/json"
        return headers

    def _ticket_headers(
        self,
        json_content: bool = False,
        referer: str = "https://mall.bilibili.com/",
    ) -> dict[str, str]:
        if not self.client.is_app_login():
            return self._web_headers(json_content=json_content, referer=referer)
        return self._app_web_headers(json_content=json_content, referer=referer)

    def _app_ticket_headers(
        self,
        json_content: bool = False,
        referer: str | None = None,
    ) -> dict[str, str]:
        headers = {
            "User-Agent": self.client.app_ticket_ua,
            "Accept": "*/*",
            "app-key": "android64",
            "bili-http-engine": "ignet",
            "buvid": self.client.buvid,
            "env": "prod",
            "fp_local": self.client.fp,
            "fp_remote": self.client.fp,
            "guestid": self.client.guest_id,
            "native_api_from": "h5",
            "session_id": self.client.login_session_id[:8],
            "x-bili-locale-bin": self.client.bili_locale_bin(),
            "x-bili-metadata-ip-region": "CN",
            "x-bili-metadata-legal-region": "CN",
            "x-bili-mid": self.client.uid or self.client.session.cookies.get("DedeUserID") or "",
            "x-bili-redirect": "1",
        }
        if referer:
            headers["Referer"] = referer
        ticket = self.client.session.cookies.get("bili_ticket")
        if ticket:
            headers["x-bili-ticket"] = ticket
        if json_content:
            headers["Content-Type"] = "application/json"
        return headers

    def _app_headers(
        self,
        json_content: bool = False,
        referer: str | None = None,
    ) -> dict[str, str]:
        headers = {
            "User-Agent": self.client.mall_app_ua,
            "Accept": "*/*",
            "app-key": "android64",
            "bili-http-engine": "ignet",
            "buvid": self.client.buvid,
            "devicefingerprint": self.client.devicefp,
            "env": "prod",
            "fp_local": self.client.fp,
            "fp_remote": self.client.fp,
            "guestid": self.client.guest_id,
            "local_buvid": self.client.buvid,
            "magent": f"BILI_PHONE_ANDROID_16_{self.client.app_version}_{self.client.app_build}",
            "session_id": self.client.login_session_id[:8],
            "traceid_end": f"{self.client.buvid}-{int(time.time() * 1000)}",
            "x-bili-locale-bin": self.client.bili_locale_bin(),
            "x-bili-metadata-ip-region": "CN",
            "x-bili-metadata-legal-region": "CN",
            "x-bili-mid": self.client.uid or self.client.session.cookies.get("DedeUserID") or "",
            "x-bili-redirect": "1",
            "x-mall-client-session-id": self.client.mall_client_session_id,
        }
        if referer:
            headers["Referer"] = referer
        ticket = self.client.session.cookies.get("bili_ticket")
        if ticket:
            headers["x-bili-ticket"] = ticket
        if json_content:
            headers["Content-Type"] = "application/json; charset=utf-8"
        return headers

    def detail_referer(self, project_id: int) -> str:
        if not self.client.is_app_login():
            return (
                "https://mall.bilibili.com/neul-next/ticket-renovation/detail.html"
                f"?id={project_id}&servicewechat&noTitleBar=1"
            )
        return (
            "https://mall.bilibili.com/neul-next/ticket-renovation/detail.html"
            f"?noTitleBar=1&from=newhomepage&id={project_id}&msource=bilibiliapp&outsideMall=no"
        )

    def confirm_referer(self, project_id: int, token: str) -> str:
        if not self.client.is_app_login():
            return "https://mall.bilibili.com/"
        return (
            "https://mall.bilibili.com/neul-next/ticket/confirmOrder.html"
            f"?noTitleBar=1&project_id={project_id}&token={token}&detail_v2=1&msource=bilibiliapp"
        )
