from mijiaAPI import mijiaAPI
from pathlib import Path

class DeviceClient:
    def __init__(self, auth_path: Path):
        self.api = mijiaAPI(auth_path)
    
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
        """登录"""
        return self.api.login()