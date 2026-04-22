from mijiaAPI import mijiaAPI
from pathlib import Path
import asyncio
from typing import Dict, Any, List


class DeviceClientError(Exception):
    pass


class DeviceAuthError(DeviceClientError):
    pass


class DeviceControlError(DeviceClientError):
    pass


class DeviceClient:
    def __init__(self, auth_path: Path):
        self.auth_path = auth_path
        self.api = mijiaAPI(auth_path)
        self._api_lock = asyncio.Lock()
    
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

    async def logout(self) -> bool:
        """登出，清除认证信息"""
        async with self._api_lock:
            if self.auth_path.exists():
                try:
                    self.auth_path.unlink()
                except Exception as e:
                    from astrbot.api import logger
                    logger.error(f"[DeviceClient] 清除认证文件失败: {e}")
                    return False
            
            self.api = mijiaAPI(self.auth_path)
            return True

    async def get_devices(self) -> List[Dict[str, Any]]:
        """获取设备列表，包括自有设备和共享设备"""
        self._check_api()
        from astrbot.api import logger
        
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
        pass