from mijiaAPI import LoginError, mijiaAPI
from mijiaAPI.miutils import decrypt, gen_nonce, generate_enc_params, get_signed_nonce
from requests.exceptions import Timeout
import asyncio
import json
import os
import sys
import re
from typing import Dict, Callable, Awaitable, Union, Any, Optional, List
from astrbot.api import logger
from datetime import datetime
from .data_manager import MiHomeDataManager

LOGIN_IDLE = "idle"
LOGIN_RUNNING = "running"


class DeviceClientError(Exception):
    pass


class DeviceAuthError(DeviceClientError):
    pass


class DeviceControlError(DeviceClientError):
    pass


def _response_code(result: Any) -> int:
    code = result.get("code") if isinstance(result, dict) else None
    if not re.fullmatch(r"-?[0-9]{1,12}", str(code).strip()):
        raise DeviceClientError("米家返回的状态码格式异常")
    return int(code)


class DeviceClient:
    def __init__(self, data_manager: MiHomeDataManager):
        self.data_manager = data_manager
        self.api = mijiaAPI(self.data_manager.get_auth_path())
        self._api_lock = asyncio.Lock()
        self._login_status = LOGIN_IDLE
        self._login_process: Optional[asyncio.subprocess.Process] = None
        self._worker_script = os.path.join(os.path.dirname(__file__), "_login_worker.py")

    def _check_idle(self):
        if self._login_status != LOGIN_IDLE:
            raise DeviceClientError("登录沙盒正在运行中。")
    
    def _check_api(self):
        if not self.api:
            raise DeviceClientError("插件已被终止或未初始化。")

    async def _call_api_locked(self, operation: Callable[[], Any]):
        """调用方持有 _api_lock，避免在同一会话中交叉刷新授权。"""
        self._check_idle()
        self._check_api()
        # mijiaAPI.login() 可能启动扫码轮询，只允许“登录”指令触发。
        if not self.api.auth_data.get("ssecurity"):
            raise DeviceAuthError("请先发送“登录”指令授权米家")
        try:
            return await asyncio.wait_for(asyncio.to_thread(operation), timeout=20)
        except (asyncio.TimeoutError, Timeout) as e:
            raise DeviceClientError("米家请求超时，请检查网络") from e
        except LoginError as e:
            raise DeviceAuthError("米家授权失效，请重新登录") from e
        except DeviceClientError:
            raise
        except Exception as e:
            logger.warning(f"[MiHome] 请求失败: {type(e).__name__}")
            raise DeviceClientError("米家请求失败，请检查网络和设备权限") from e

    async def _control(self, operation: Callable[[], Any]) -> str:
        async with self._api_lock:
            code = _response_code(await self._call_api_locked(operation))
        if code == 0:
            return "成功"
        if code == 1:
            return "网关已接收指令，尚未确认执行结果"
        raise DeviceControlError(f"设备返回错误 code={code}")
    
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

    async def set_device_property(self, did: str, siid: int, piid: int, value):
        """设置设备属性

        Args:
            did: 设备ID
            siid: 服务ID
            piid: 属性ID
            value: 属性值
        """
        payload = {
            "did": did,
            "siid": siid,
            "piid": piid,
            "value": value
        }
        return await self._control(lambda: self.api.set_devices_prop(payload))

    async def run_device_action(self, did: str, siid: int, aiid: int, action_params: list = None):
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
        return await self._control(lambda: self.api.run_action(payload))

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
    
    def _extract_qr_url_from_buffer(self, buffer_text: str) -> str:
        """
        从 stdout 缓冲区中提取二维码登录链接。
        需要兼容：
        1. URL 被拆成多行输出
        2. URL 后面紧跟 DEBUG/INFO 日志
        """
        if not buffer_text:
            return ""

        compact = buffer_text.replace("\r", "").replace("\n", "")

        match = re.search(
            r'(https://account\.xiaomi\.com/pass/qr/login\?[^\s\'"]+)',
            compact,
        )
        if not match:
            return ""

        url = match.group(1).strip()

        # 切掉可能拼接进来的日志尾巴
        tail_markers = [
            "DEBUG:",
            "INFO:",
            "[WORKER",
            "urllib3.",
            "Starting new HTTPS connection",
            "HTTP/1.1",
        ]
        for marker in tail_markers:
            pos = url.find(marker)
            if pos > 0:
                url = url[:pos].strip()

        # 防御性裁剪，避免把一些明显非 URL 内容拼进去
        weird_markers = [
            "也可以访问链接查看二维码图片:",
            "请使用米家APP扫描下方二维码",
        ]
        for marker in weird_markers:
            pos = url.find(marker)
            if pos > 0:
                url = url[:pos].strip()

        return url
    
    async def get_login_status(self) -> Dict[str, Any]:
        state = self.data_manager.load_state()
        return {
            "auth_exists": self.data_manager.auth_exists(),
            "login_in_progress": self._login_status != LOGIN_IDLE,
            "last_login_at": state.get("last_login_at", ""),
            "last_login_error": state.get("last_login_error", ""),
            "last_shared_error": state.get("last_shared_error", ""),
            "last_control_error": state.get("last_control_error", ""),
            "last_control_device": state.get("last_control_device", ""),
            "last_scene_error": state.get("last_scene_error", ""),
            "last_scene_name": state.get("last_scene_name", ""),
            "scene_cache_updated_at": state.get("scene_cache_updated_at", ""),
        }
    
    async def login(
        self,
        qr_callback: Union[Callable[[str], Awaitable[None]], Callable[[str], None]],
    ) -> Dict[str, Any]:
        if self._login_status != LOGIN_IDLE:
            return {"status": "in_progress"}

        logger.info(f"[MiHome] 启动登录沙盒进程 -> {self._worker_script}")
        self._login_status = LOGIN_RUNNING
        qr_found = False
        full_buffer = ""
        proc: Optional[asyncio.subprocess.Process] = None

        try:
            async with self._api_lock:
                proc = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-u",
                    self._worker_script,
                    self.data_manager.get_auth_path(),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                )
                self._login_process = proc
                if proc.stdout is None:
                    raise DeviceClientError("Stdout 管道损坏")

            async def read_stdout():
                nonlocal qr_found, full_buffer
                while True:
                    chunk = await proc.stdout.read(256)
                    if not chunk:
                        break

                    text = chunk.decode("utf-8", errors="replace")
                    full_buffer = (full_buffer + text)[-16384:]

                    if text.strip():
                        for line in text.split("\n"):
                            if line.strip():
                                logger.debug(f"[Sandbox] {line.strip()}")

                    if not qr_found:
                        url = self._extract_qr_url_from_buffer(full_buffer)
                        if url and "ticket=" in url and "dc=" in url and "sid=" in url:
                            qr_found = True
                            logger.info("[MiHome] 成功提取完整登录链接。")
                            if asyncio.iscoroutinefunction(qr_callback):
                                await qr_callback(url)
                            else:
                                qr_callback(url)

            try:
                await asyncio.wait_for(
                    asyncio.gather(proc.wait(), read_stdout()),
                    timeout=120.0,
                )
            except asyncio.TimeoutError:
                async with self._api_lock:
                    try:
                        proc.kill()
                        await proc.wait()
                    except ProcessLookupError:
                        pass
                    except Exception:
                        pass
                msg = "授权确认已超时 (120秒)" if qr_found else "超时未能提取登录链接"
                self.data_manager.update_state(last_login_error=msg)
                return {"status": "timeout" if qr_found else "qrcode_not_found"}

            async with self._api_lock:
                if proc.returncode == 0:
                    self.data_manager.update_state(
                        last_login_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        last_login_error="",
                    )
                    self.api = mijiaAPI(self.data_manager.get_auth_path())
                    return {"status": "success" if qr_found else "already_logged_in"}
                else:
                    err = full_buffer[-800:].strip()
                    logger.error(f"[MiHome] 沙盒异常退出: {err}")
                    self.data_manager.update_state(last_login_error=err)
                    return {"status": "error", "message": err}
        except Exception as e:
            self.data_manager.update_state(last_login_error=str(e))
            return {"status": "error", "message": str(e)}
        finally:
            self._login_status = LOGIN_IDLE
            async with self._api_lock:
                if self._login_process is proc:
                    self._login_process = None

    async def logout(self) -> bool:
        async with self._api_lock:
            if self._login_process and self._login_process.returncode is None:
                try:
                    self._login_process.kill()
                    await self._login_process.wait()
                except ProcessLookupError:
                    pass
                except Exception as e:
                    logger.warning(f"[MiHome] 强制中止登录进程失败: {e}")
                finally:
                    self._login_process = None

            self._login_status = LOGIN_IDLE
            ok = self.data_manager.clear_auth_file()
            self.api = mijiaAPI(self.data_manager.get_auth_path())

            self.data_manager.update_state(
                last_login_at="",
                last_login_error="",
                last_shared_error="",
                last_control_error="",
                last_control_device="",
                last_scene_error="",
                last_scene_name="",
            )
            return ok

    async def get_devices(self) -> List[Dict[str, Any]]:
        """获取设备列表，包括自有设备和共享设备"""
        async with self._api_lock:
            own = await self._call_api_locked(self.get_devices_list)
            try:
                shared = await self._call_api_locked(self.get_shared_devices_list)
            except DeviceClientError as e:
                logger.warning(f"[DeviceClient] 共享列表获取异常: {e}")
                shared = []
        merged = {}
        for devices in (own, shared):
            if isinstance(devices, list):
                for device in devices:
                    if isinstance(device, dict) and device.get("did"):
                        merged[str(device["did"]).strip()] = device
        return list(merged.values())

    def _router_request(self, path: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """appgateway 直接返回 devices，不能用要求 result 字段的 mijiaAPI._request。"""
        self.api._refresh_token()
        secret = self.api.auth_data["ssecurity"]
        payload = {"method": "GET", "params": params}
        body = {"data": json.dumps(payload, separators=(",", ":"))}
        nonce = gen_nonce()
        signed_nonce = get_signed_nonce(secret, nonce)
        body = generate_enc_params(path, "POST", signed_nonce, nonce, body, secret)
        response = self.api.session.post(
            self.api.api_base_url + path, data=body, timeout=15
        )
        response.raise_for_status()
        try:
            return response.json()
        except ValueError:
            try:
                return json.loads(decrypt(secret, nonce, response.text))
            except (ValueError, OSError, EOFError) as e:
                raise DeviceClientError("路由器返回格式异常") from e

    async def get_router_online_devices(self, router_did: str) -> List[Dict[str, Any]]:
        """读取指定米家路由器当前在线的设备。"""
        if not isinstance(router_did, str) or not router_did.strip():
            raise DeviceClientError("请在 AstrBot 插件设置中填写路由器 DID")
        router_id = router_did.strip()
        if router_id.lower().startswith("miwifi."):
            router_id = router_id[len("miwifi."):].strip()
        if not router_id or router_id.lower().startswith("miwifi.") or re.search(r"\s", router_id):
            raise DeviceClientError("路由器 DID 格式无效")

        path = "/appgateway/third/miwifi/app/s/api/device_list"
        params = {
            "routerID": router_id,
            "v": "2",
            "locale": "zh_cn",
            "refresh": "1",
        }
        async with self._api_lock:
            result = await self._call_api_locked(lambda: self._router_request(path, params))
        code = _response_code(result)
        if code != 0:
            raise DeviceClientError(f"路由器返回错误 code={code}")
        devices = result.get("devices")
        if not isinstance(devices, list):
            raise DeviceClientError("路由器返回的设备列表格式异常")
        return [
            device for device in devices
            if isinstance(device, dict)
            and str(device.get("online", "")).strip().lower() in ("1", "true")
        ]

    async def terminate(self):
        """终止插件，清理资源"""
        async with self._api_lock:
            if self._login_process and self._login_process.returncode is None:
                try:
                    self._login_process.kill()
                    await self._login_process.wait()
                except ProcessLookupError:
                    pass
                except Exception as e:
                    logger.warning(f"[MiHome] 终止进程失败: {e}")
            self._login_status = LOGIN_IDLE
            self._login_process = None
