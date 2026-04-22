from mijiaAPI import mijiaAPI
from pathlib import Path
import asyncio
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
        self._check_idle()
        self._check_api()
        
        try:
            async with self._api_lock:
                await asyncio.wait_for(asyncio.to_thread(self.api.login), timeout=15.0)
                own = await asyncio.wait_for(asyncio.to_thread(self.api.get_devices_list), timeout=20.0)
                if not isinstance(own, list):
                    own = []

                shared = []
                shared_error = ""
                if hasattr(self.api, "get_shared_devices_list"):
                    try:
                        shared = await asyncio.wait_for(
                            asyncio.to_thread(self.api.get_shared_devices_list),
                            timeout=20.0,
                        )
                        if not isinstance(shared, list):
                            shared = []
                    except Exception as e:
                        shared_error = f"共享列表获取异常: {type(e).__name__}"
                        logger.warning(f"[DeviceClient] {shared_error}")

                merged = {}
                for d in (own + shared):
                    if isinstance(d, dict) and d.get("did"):
                        did_str = str(d["did"]).strip()
                        merged[did_str] = d

                return list(merged.values())
        except asyncio.TimeoutError as e:
            raise DeviceClientError("同步设备列表超时，请检查网络") from e
        except Exception as e:
            raise DeviceClientError(str(e)) from e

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