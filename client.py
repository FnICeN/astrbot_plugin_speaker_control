from mijiaAPI import mijiaAPI
from pathlib import Path
import asyncio
import threading

class DeviceClient:
    def __init__(self, auth_path: Path):
        self.api = mijiaAPI(auth_path)
        self._login_qr_url = None
        self._login_qr_image_url = None
        self._login_lp_url = None
        self._login_result = None
        self._login_done = threading.Event()
        self._login_error = None
    
    def get_device_property(self, did: str, siid: int, piid: int):
        """获取设备属性

        Args:
            did: 设备ID
            siid: 服务ID
            piid: 属性ID
        """
        return self.api.get_devices_prop({
            "did": did,
            "siid": siid,
            "piid": piid
        })

    def set_device_property(self, did: str, siid: int, piid: int, value):
        """设置设备属性

        Args:
            did: 设备ID
            siid: 服务ID
            piid: 属性ID
            value: 属性值
        """
        return self.api.set_devices_prop({
            "did": did,
            "siid": siid,
            "piid": piid,
            "value": value
        })

    def run_device_action(self, did: str, siid: int, aiid: int, action_params: list = None):
        """执行设备动作

        Args:
            did: 设备ID
            siid: 服务ID
            aiid: 动作ID
            action_params: 动作参数列表
        """
        payload = {
            "did": did,
            "siid": siid,
            "aiid": aiid
        }
        if action_params is not None:
            payload["in"] = action_params
        return self.api.run_action(payload)

    def get_homes_list(self):
        """获取所有家庭"""
        return self.api.get_homes_list()

    def get_devices_list(self, home_id: str = None):
        """获取设备列表

        Args:
            home_id: 家庭ID，不指定则获取所有设备
        """
        return self.api.get_devices_list(home_id=home_id)

    def get_shared_devices_list(self):
        """获取共享设备列表"""
        return self.api.get_shared_devices_list()

    def login(self):
        """登录（同步阻塞，会自动处理Token刷新）"""
        return self.api.login()

    def get_qr_code_info(self):
        """获取二维码信息（仅获取二维码，不等待扫码）

        Returns:
            tuple: (qr_url, qr_image_url, lp_url) 二维码URL、二维码图片URL、轮询URL
        """
        from astrbot.api import logger

        location_data = self.api._get_location()
        if location_data.get("code", -1) == 0 and location_data.get("message", "") == "刷新Token成功":
            self.api._save_auth_data()
            self.api._init_session()
            logger.info("刷新Token成功，无需登录")
            return None, None, None

        location_data.update({
            "theme": "",
            "bizDeviceType": "",
            "_hasLogo": "false",
            "_qrsize": "240",
            "_dc": str(int(__import__("time").time() * 1000)),
        })
        url = self.api.login_url + "?" + __import__("urllib.parse").parse.urlencode(location_data)
        headers = {
            "User-Agent": self.api.user_agent,
            "Accept-Encoding": "gzip",
            "Content-Type": "application/x-www-form-urlencoded",
            "Connection": "keep-alive",
        }
        import requests
        login_ret = requests.get(url, headers=headers)
        login_data = self.api._handle_ret(login_ret)

        self._login_qr_url = login_data["loginUrl"]
        self._login_qr_image_url = login_data["qr"]
        self._login_lp_url = login_data["lp"]

        return self._login_qr_url, self._login_qr_image_url, self._login_lp_url

    def _poll_login_result(self):
        """在后台线程中轮询登录结果"""
        import requests
        from astrbot.api import logger

        try:
            headers = {
                "User-Agent": self.api.user_agent,
                "Accept-Encoding": "gzip",
                "Content-Type": "application/x-www-form-urlencoded",
                "Connection": "keep-alive",
            }
            lp_ret = requests.get(self._login_lp_url, headers=headers, timeout=120)
            lp_data = self.api._handle_ret(lp_ret)

            auth_keys = ["psecurity", "nonce", "ssecurity", "passToken", "userId", "cUserId"]
            for key in auth_keys:
                self.api.auth_data[key] = lp_data[key]

            callback_url = lp_data["location"]
            session = requests.Session()
            session.get(callback_url, headers=headers)
            cookies = session.cookies.get_dict()
            self.api.auth_data.update(cookies)
            self.api.auth_data.update({
                "expireTime": int((__import__("datetime").datetime.now() + __import__("datetime").timedelta(days=30)).timestamp() * 1000),
            })
            self.api._save_auth_data()
            logger.info("登录成功")
            self._login_result = self.api.auth_data
        except Exception as e:
            logger.error("登录轮询失败: " + str(e))
            self._login_error = e
        finally:
            self._login_done.set()

    def start_async_login(self):
        """启动异步登录，在后台线程中轮询登录结果

        调用此方法后，主线程可以继续执行其他操作，
        然后通过 is_login_done() 检查登录是否完成，
        通过 get_login_result() 获取登录结果。
        """
        thread = threading.Thread(target=self._poll_login_result, daemon=True)
        thread.start()

    def is_login_done(self):
        """检查登录是否完成"""
        return self._login_done.is_set()

    def get_login_result(self):
        """获取登录结果（如果登录完成）

        Returns:
            dict: 登录结果，如果登录失败或未完成返回 None
        """
        if self._login_error:
            raise self._login_error
        return self._login_result

    async def async_login(self):
        """异步登录，发送二维码给用户并等待扫码完成

        Returns:
            tuple: (qr_image_url, success, message)
        """
        from astrbot.api import logger

        qr_url, qr_image_url, lp_url = self.get_qr_code_info()

        if qr_url is None:
            return None, True, "Token刷新成功，无需登录"

        self._login_lp_url = lp_url
        self._login_done.clear()
        self._login_result = None
        self._login_error = None

        self.start_async_login()

        return qr_image_url, False, ""

    async def wait_for_login(self, callback_func=None):
        """等待异步登录完成

        Args:
            callback_func: 可选的回调函数，每秒调用一次，可用于发送心跳消息

        Returns:
            tuple: (success, message)
        """
        from astrbot.api import logger

        while not self.is_login_done():
            if callback_func:
                await callback_func()
            await asyncio.sleep(1)

        try:
            result = self.get_login_result()
            if result:
                logger.info("异步登录完成，成功")
                return True, "登录成功"
            else:
                logger.info("异步登录完成，但无结果")
                return False, "登录失败"
        except Exception as e:
            logger.error("异步登录失败: " + str(e))
            return False, "登录失败: " + str(e)