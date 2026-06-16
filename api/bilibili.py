import hashlib
import random
import time
import uuid
from functools import reduce
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import qrcode
from loguru import logger

from config import load_auth, save_auth
from utils.device import build_encrypted_device_meta
from utils.locale import build_bili_locale_bin


DEVICE_PROFILES: list[tuple[str, str]] = [
    ("OnePlus", "CPH2581"),
    ("OnePlus", "PGEM10"),
    ("Xiaomi", "23049RAD8C"),
    ("OPPO", "PHZ110"),
    ("vivo", "V2302A"),
    ("HONOR", "MPN-AN00"),
]


class BilibiliClient:
    def __init__(self, timeout: float = 15.0):
        self.uid = ""
        self.username = ""
        self.brand, self.model = random.choice(DEVICE_PROFILES)
        self.app_build = "8970300"
        self.app_version = "8.97.0"
        self.locale_language = "zh"
        self.locale_script = "Hans"
        self.locale_region = "CN"
        self.timezone_name = "Asia/Shanghai"
        self.utc_offset: str | None = None
        self.buvid = self._gen_buvid()
        self.guest_id = str(random.randint(10**13, 10**14 - 1))
        self.login_session_id = uuid.uuid4().hex
        self.devicefp = uuid.uuid4().hex
        self.fp = hashlib.md5(str(random.random()).encode()).hexdigest()
        self.login_method = ""
        self.mall_client_session_id = str(uuid.uuid4())
        self.img_key = ""
        self.sub_key = ""
        self.session = httpx.Client(
            headers={"User-Agent": self.web_ua},
            timeout=timeout,
            http2=True,
            verify=False,
        )
        self._init_base_cookies()
        self.load_saved_auth()
        self._sync_device_fp()

    @property
    def web_ua(self) -> str:
        return (
            f"Mozilla/5.0 (Linux; Android 13; {self.model}) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/149.0.0.0 Mobile Safari/537.36"
        )

    @property
    def web_sec_ch_ua(self) -> str:
        return '"Google Chrome";v="149", "Chromium";v="149", "Not)A;Brand";v="24"'

    @property
    def app_webview_ua(self) -> str:
        return (
            f"Mozilla/5.0 (Linux; Android 16; {self.model} Build/AP3A.240617.008; wv) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Version/4.0 Chrome/138.0.7204.179 Mobile Safari/537.36 "
            f"BiliApp/{self.app_build} mobi_app/android isNotchWindow/1 NotchHeight=39 "
            f"mallVersion/{self.app_build} mVersion/358 disable_rcmd/0 "
            f"magent/BILI_H5_ANDROID_16_{self.app_version}_{self.app_build}"
        )

    @property
    def app_webview_sec_ch_ua(self) -> str:
        return '"Not)A;Brand";v="8", "Chromium";v="138", "Android WebView";v="138"'

    @property
    def app_ticket_ua(self) -> str:
        return (
            f"{self.app_webview_ua} {self.app_version} os/android model/{self.model} "
            f"mobi_app/android build/{self.app_build} channel/oppo_tv.danmaku.bili_20200623 "
            "innerVer/8970310 osVer/16 network/2"
        )

    @property
    def app_ua(self) -> str:
        return (
            f"Mozilla/5.0 BiliDroid/{self.app_version} (bbcallen@gmail.com) "
            f"{self.app_version} os/android model/{self.model} mobi_app/android "
            f"build/{self.app_build} channel/oppo_tv.danmaku.bili_20200623 "
            f"innerVer/8970310 osVer/16 network/2"
        )

    @property
    def mall_app_ua(self) -> str:
        return (
            f"Mozilla/5.0 BiliDroid/{self.app_version} (bbcallen@gmail.com) "
            f"mallVersion/{self.app_build} mNative/1 "
            f"magent/BILI_PHONE_ANDROID_16_{self.app_version}_{self.app_build} "
            f"{self.app_version} os/android model/{self.model} mobi_app/android "
            f"build/{self.app_build} channel/oppo_tv.danmaku.bili_20200623 "
            "innerVer/8970310 osVer/16 network/2"
        )

    def _gen_buvid(self) -> str:
        random_md5 = hashlib.md5(str(random.random()).encode()).hexdigest()
        return f"XU{random_md5[2]}{random_md5[12]}{random_md5[22]}{random_md5}".upper()

    def _init_base_cookies(self) -> None:
        self.session.cookies.update(
            {
                "Buvid": self.buvid,
                "buvid_fp": self.fp,
                "_uuid": str(uuid.uuid4()) + "infoc",
                "themeType": "1",
                "msource": "bilibiliapp",
                "kfcSource": "bilibiliapp",
                "from": "newhomepage",
                "kfcFrom": "newhomepage",
                "deviceFingerprint": self.devicefp,
            }
        )
        try:
            resp = self.session.get("https://api.bilibili.com/x/frontend/finger/spi")
            data = resp.json()
            if data.get("code") == 0:
                self.session.cookies.update(
                    {
                        "buvid3": data["data"]["b_3"],
                        "buvid4": data["data"]["b_4"],
                    }
                )
        except Exception as exc:
            logger.debug(f"初始化 buvid 失败，继续使用本地生成值: {exc}")

    def load_saved_auth(self) -> None:
        auth = load_auth()
        cookies = auth.get("cookies") or {}
        if cookies:
            self.session.cookies.update(cookies)
        login_method = str(auth.get("login_method") or "").lower()
        if login_method in ("app", "h5"):
            self.login_method = login_method
        elif self.has_access_key():
            self.login_method = "app"

    def _sync_device_fp(self) -> None:
        fe_sign = self.session.cookies.get("feSign")
        device_fingerprint = self.session.cookies.get("deviceFingerprint")
        self.devicefp = fe_sign or device_fingerprint or self.devicefp
        self.session.cookies.set("deviceFingerprint", self.devicefp)
        self.session.cookies.set("feSign", self.devicefp)

    def save_auth(self) -> None:
        cookies: dict[str, str] = {}
        for cookie in self.session.cookies.jar:
            cookies[cookie.name] = cookie.value
        save_auth(cookies=cookies, login_method=self.login_method)

    def get_csrf(self) -> str:
        return self.session.cookies.get("bili_jct") or ""

    def get_access_key(self) -> str:
        return self.session.cookies.get("access_key") or ""

    def has_access_key(self) -> bool:
        return bool(self.get_access_key())

    def is_app_login(self) -> bool:
        if self.login_method in ("app", "h5"):
            return self.login_method == "app"
        return self.has_access_key()

    def set_login_method(self, login_method: str) -> None:
        if login_method not in ("app", "h5"):
            return
        self.login_method = login_method
        if login_method == "h5":
            self._delete_cookies("access_key", "refresh_token")

    def _delete_cookies(self, *names: str) -> None:
        target_names = set(names)
        for cookie in list(self.session.cookies.jar):
            if cookie.name in target_names:
                self.session.cookies.jar.clear(cookie.domain, cookie.path, cookie.name)

    def gen_qr_url(self) -> tuple[str | None, str | None]:
        resp = self.get("https://passport.bilibili.com/x/passport-login/web/qrcode/generate")
        if resp.get("code") != 0:
            logger.error(f"二维码生成失败: {resp}")
            return None, None
        return resp["data"]["url"], resp["data"]["qrcode_key"]

    def print_login_qr(self, url: str) -> None:
        qr = qrcode.QRCode(version=1, box_size=2, border=1)
        qr.add_data(url)
        qr.make(fit=True)
        qr.print_ascii(invert=True)

    def wait_qr_login(self, key: str, timeout: int = 180) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(2)
            resp = self.get(
                "https://passport.bilibili.com/x/passport-login/web/qrcode/poll",
                params={"source": "main-fe-header", "qrcode_key": key},
            )
            data = resp.get("data") or {}
            code = data.get("code")
            if code == 0:
                self.set_login_method("h5")
                self.check_login()
                self.save_auth()
                return True
            if code in (86101, 86090):
                logger.info(data.get("message") or "等待扫码确认")
                continue
            logger.error(data.get("message") or f"二维码登录失败: {resp}")
            return False
        logger.error("二维码登录超时")
        return False

    def send_sms_code(
        self,
        tel: str,
        cid: str = "86",
        captcha: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        params = self.passport_sign_params(
            {
                "cid": cid,
                "device_tourist_id": self.guest_id,
                "extend": "",
                "login_session_id": self.login_session_id,
                "spm_id": "main.homepage.bottombar.myinfo",
                "tel": tel,
            }
        )
        if captcha:
            params.update(
                {
                    "recaptcha_token": captcha.get("recaptcha_token", ""),
                    "gee_challenge": captcha.get("gee_challenge", ""),
                    "gee_validate": captcha.get("gee_validate", ""),
                    "gee_seccode": captcha.get("gee_seccode", ""),
                }
            )
            params = self.passport_sign_params(params, signed=True)
        return self.post(
            "https://passport.bilibili.com/x/passport-login/sms/send",
            data=params,
            headers=self.passport_headers(form=True),
        )

    def login_with_sms_code(self, tel: str, code: str, captcha_key: str, cid: str = "86") -> dict[str, Any]:
        device_meta, dt = build_encrypted_device_meta(self, self.get_oauth_public_key())
        params = self.passport_sign_params(
            {
                "bili_local_id": self.fp,
                "captcha_key": captcha_key,
                "cid": cid,
                "code": code,
                "device": "phone",
                "device_id": self.fp,
                "device_meta": device_meta,
                "device_name": f"{self.brand}{self.model}",
                "device_platform": f"Android16{self.brand}{self.model}",
                "device_tourist_id": self.guest_id,
                "dt": dt,
                "extend": "",
                "from_pv": "",
                "from_url": "",
                "local_id": self.buvid,
                "login_session_id": self.login_session_id,
                "scene": "",
                "spm_id": "main.homepage.bottombar.myinfo",
                "tel": tel,
            }
        )
        resp = self.post(
            "https://passport.bilibili.com/x/passport-login/login/sms",
            data=params,
            headers=self.passport_headers(form=True),
        )
        if resp.get("code") == 0:
            self.apply_app_login_response(resp)
        return resp

    def get_oauth_public_key(self):
        resp = self.get(
            "https://passport.bilibili.com/x/passport-login/web/key",
            params=self.passport_sign_params(),
            headers=self.passport_headers(),
        )
        if resp.get("code") != 0:
            raise RuntimeError(f"获取登录公钥失败: {resp.get('message')}")
        data = resp.get("data") or {}
        key_text = data.get("key")
        if not key_text:
            raise RuntimeError("登录公钥为空")
        from cryptography.hazmat.primitives import serialization

        return serialization.load_pem_public_key(key_text.encode("utf-8"))

    def parse_geetest_url(self, recaptcha_url: str) -> dict[str, str]:
        query = parse_qs(urlparse(recaptcha_url).query)
        return {
            "captcha_type": query.get("ct", ["geetest"])[0],
            "generation": "3",
            "recaptcha_token": query.get("recaptcha_token", [""])[0],
            "gee_gt": query.get("gee_gt", [""])[0],
            "gee_challenge": query.get("gee_challenge", [""])[0],
            "hash": query.get("hash", [""])[0],
        }

    def apply_app_login_response(self, resp: dict[str, Any]) -> None:
        data = resp.get("data") or {}
        token_info = data.get("token_info") or {}
        access_key = token_info.get("access_token")
        refresh_token = token_info.get("refresh_token")
        cookie_info = data.get("cookie_info") or {}
        for item in cookie_info.get("cookies") or []:
            name = item.get("name")
            value = item.get("value")
            if name and value is not None:
                self.session.cookies.set(name, str(value), domain=".bilibili.com")
        if access_key:
            self.session.cookies.set("access_key", access_key)
        if refresh_token:
            self.session.cookies.set("refresh_token", refresh_token)
        mid = token_info.get("mid")
        if mid:
            self.uid = str(mid)
        self.set_login_method("app")
        self._sync_device_fp()
        self.save_auth()

    def check_login(self) -> tuple[bool, dict[str, Any] | None]:
        resp = self.get("https://api.bilibili.com/x/web-interface/nav")
        if resp.get("code") == 0 and resp.get("data", {}).get("isLogin"):
            data = resp["data"]
            self.uid = str(data.get("mid") or "")
            self.username = data.get("uname") or ""
            return True, data
        return False, None

    def refresh_web_ticket(self) -> None:
        ts = int(time.time())
        params = {
            "key_id": "ec02",
            "hexsign": self._hmac_sha256("XgwSnGZ1p", f"ts{ts}"),
            "context[ts]": ts,
            "csrf": self.get_csrf(),
        }
        resp = self.post("https://api.bilibili.com/bapis/bilibili.api.ticket.v1.Ticket/GenWebTicket", params=params)
        if resp.get("code") != 0:
            logger.debug(f"刷新 bili_ticket 失败: {resp}")
            return
        data = resp.get("data") or {}
        ticket = data.get("ticket")
        if ticket:
            self.session.cookies.set("bili_ticket", ticket)
            self.session.cookies.set("bili_ticket_expires", str(data.get("created_at", 0) + data.get("ttl", 0)))
            self.save_auth()

    def app_sign_params(self, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        params = {
            "access_key": self.get_access_key(),
            "appkey": "1d8b6e7d45233436",
            "build": self.app_build,
            "c_locale": "zh-Hans_CN",
            "channel": "oppo_tv.danmaku.bili_20200623",
            "disable_rcmd": "0",
            "mobi_app": "android",
            "platform": "android",
            "s_locale": "zh-Hans_CN",
            "statistics": '{"appId":1,"platform":3,"version":"8.97.0","abtest":""}',
            "ts": str(int(time.time())),
        }
        if extra:
            params.update(extra)
        return self._app_sign(params)

    def passport_sign_params(
        self,
        extra: dict[str, Any] | None = None,
        signed: bool = False,
    ) -> dict[str, Any]:
        params = dict(extra or {}) if signed else {
            "appkey": "783bbb7264451d82",
            "build": self.app_build,
            "buvid": self.buvid,
            "c_locale": "zh-Hans_CN",
            "channel": "oppo_tv.danmaku.bili_20200623",
            "disable_rcmd": "0",
            "local_id": self.buvid,
            "mobi_app": "android",
            "platform": "android",
            "s_locale": "zh-Hans_CN",
            "statistics": '{"appId":1,"platform":3,"version":"8.97.0","abtest":""}',
            "ts": str(int(time.time())),
        }
        if extra and not signed:
            params.update(extra)
        params.pop("sign", None)
        return self._sign_with_salt(params, "2653583c8873dea268ab9386918b1d65")

    def mall_app_sign_params(self, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        params = {
            "access_key": self.get_access_key(),
            "appkey": "1d8b6e7d45233436",
            "brand": self.brand,
            "build": self.app_build,
            "c_locale": "zh-Hans_CN",
            "channel": "oppo_tv.danmaku.bili_20200623",
            "disable_rcmd": "0",
            "mVersion": "358",
            "mallVersion": self.app_build,
            "mobi_app": "android",
            "platform": "android",
            "s_locale": "zh-Hans_CN",
            "statistics": '{"appId":1,"platform":3,"version":"8.97.0","abtest":""}',
            "tribeVersion": "0",
            "ts": str(int(time.time())),
        }
        if extra:
            params.update(extra)
        return self._app_sign(params)

    def get(self, url: str, **kwargs) -> dict[str, Any]:
        try:
            resp = self.session.get(url, **kwargs)
            return self._decode(resp)
        except Exception as exc:
            return {"code": -114514, "message": f"请求失败: {exc}", "data": None}

    def post(self, url: str, **kwargs) -> dict[str, Any]:
        try:
            resp = self.session.post(url, **kwargs)
            return self._decode(resp)
        except Exception as exc:
            return {"code": -114514, "message": f"请求失败: {exc}", "data": None}

    def _decode(self, resp: httpx.Response) -> dict[str, Any]:
        response_headers = {key.lower(): value for key, value in resp.headers.items()}
        if resp.status_code == 429:
            return {"code": 429, "message": "请求被限流: [429]", "data": None}
        if resp.status_code == 412:
            return {"code": 412, "message": "当前程序无法处理: [412]", "data": None}
        try:
            data = resp.json()
        except Exception as exc:
            text = resp.text if len(resp.text) < 200 else resp.text[:200]
            if resp.status_code == 200:
                return {"code": -114514, "message": f"响应解析失败: {exc}", "data": None}
            return {
                "code": -resp.status_code,
                "message": f"非标状态码返回: [{resp.status_code}] {text}",
                "data": text,
            }
        if "code" not in data and "errno" in data:
            data["code"] = data.get("errno")
        if "message" not in data and "msg" in data:
            data["message"] = data.get("msg")
        if "data" not in data:
            data["data"] = None
        data["_headers"] = response_headers
        return data

    def _app_sign(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._sign_with_salt(params, "560c52ccd288fed045859ed18bffd973")

    def _sign_with_salt(self, params: dict[str, Any], salt: str) -> dict[str, Any]:
        params = dict(sorted(params.items()))
        query = urlencode(params)
        params["sign"] = hashlib.md5((query + salt).encode()).hexdigest()
        return params

    def bili_locale_bin(self) -> str:
        return build_bili_locale_bin(
            language=self.locale_language,
            script=self.locale_script,
            region=self.locale_region,
            timezone_name=self.timezone_name,
            utc_offset=self.utc_offset,
        )

    def passport_headers(self, form: bool = False) -> dict[str, str]:
        headers = {
            "User-Agent": self.app_ua,
            "Accept": "*/*",
            "app-key": "android64",
            "bili-http-engine": "ignet",
            "buvid": self.buvid,
            "env": "prod",
            "fp_local": self.fp,
            "fp_remote": self.fp,
            "guestid": self.guest_id,
            "session_id": self.login_session_id[:8],
            "x-bili-locale-bin": self.bili_locale_bin(),
            "x-bili-metadata-ip-region": "CN",
            "x-bili-metadata-legal-region": "CN",
            "x-bili-redirect": "1",
        }
        ticket = self.session.cookies.get("bili_ticket")
        if ticket:
            headers["x-bili-ticket"] = ticket
        if form:
            headers["Content-Type"] = "application/x-www-form-urlencoded; charset=utf-8"
        return headers

    def _hmac_sha256(self, key: str, message: str) -> str:
        import hmac

        return hmac.new(key.encode(), message.encode(), hashlib.sha256).digest().hex()

    def _wbi_sign(self, params: dict[str, Any]) -> dict[str, Any]:
        mixin_key_enc_tab = [
            46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
            27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
            37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
            22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
        ]
        mixin_key = reduce(lambda s, i: s + (self.img_key + self.sub_key)[i], mixin_key_enc_tab, "")[:32]
        params["wts"] = round(time.time())
        params = dict(sorted(params.items()))
        query = urlencode({k: "".join(c for c in str(v) if c not in "!'()*") for k, v in params.items()})
        params["w_rid"] = hashlib.md5((query + mixin_key).encode()).hexdigest()
        return params
