# -*- coding: utf-8 -*-
from astrbot.api.event import filter, AstrMessageEvent, MessageEventResult
from astrbot.api.star import Context, Star, register
from astrbot.api import logger, AstrBotConfig
from pathlib import Path
from astrbot.core.utils.astrbot_path import get_astrbot_data_path

from .data_manager import MiHomeDataManager
from .client import DeviceClient

PLUGIN_NAME = "astrbot_plugin_speaker_control"

@register(PLUGIN_NAME, "FICN", "一个简单控制音箱的插件", "1.0.0")
class MyPlugin(Star):
    data_path = None
    client = None
    def __init__(self, context: Context, config: AstrBotConfig = None):
        super().__init__(context)
        self.config = config if config is not None else {}
        self.data_path = Path(get_astrbot_data_path()) / "plugin_data" / self.name
        logger.info("插件数据路径: " + str(self.data_path))
        self.data_manager = MiHomeDataManager(PLUGIN_NAME)
        self.client = DeviceClient(self.data_manager)

    async def initialize(self):
        """可选择实现异步的插件初始化方法，当实例化该插件类之后会自动调用该方法。"""

    # 注册指令的装饰器。指令名为 helloworld。注册成功后，发送 `/helloworld` 就会触发这个指令，并回复 `你好, {user_name}!`
    @filter.command("helloworld")
    async def helloworld(self, event: AstrMessageEvent):
        """这是一个 hello world 指令"""
        user_name = event.get_sender_name()
        message_str = event.message_str
        message_chain = event.get_messages()
        logger.info(message_chain)
        yield event.plain_result(f"Hello, {user_name}, 你发了 {message_str}!")

    @filter.command("登录")
    async def mihome_login(self, event: AstrMessageEvent):
        yield event.plain_result("⏳ 正在拉起独立沙盒环境...")

        async def cb(url):
            try:
                await event.send(event.plain_result(f"🔔 请使用米家APP扫码授权：\n\n{url}"))
            except Exception as e:
                logger.error(f"[MiHome] 往客户端推送授权链接失败: {e}")

        res = await self.client.login(qr_callback=cb)
        s = res.get("status")
        msg = {
            "success": "🎉 授权成功！",
            "timeout": "❌ 超时了。",
            "qrcode_not_found": "⚠️ 未能抓取到链接。",
            "already_logged_in": "✅ 您已登录。",
            "in_progress": "⚠️ 登录流程正在进行中，请稍候。",
        }.get(s, f"❌ 错误: {res.get('message')}")
        yield event.plain_result(msg)

    @filter.llm_tool(name="light_power_control")
    async def operate_light(self, event: AstrMessageEvent, on: bool):
        '''控制夜灯

        Args:
            on(bool): 是否开灯，True为开灯，False为关灯
        '''
        did = self.config.get("night_light_did", "")
        if not isinstance(did, str) or not did.strip():
            return "夜灯配置错误：请在 AstrBot 插件设置中填写夜灯 DID"
        result = self.client.set_device_property(
            did=did.strip(),
            siid=2,
            piid=1,
            value=on
        )
        # 直接返回结果，让模型接收到工具调用的结果
        return f"夜灯控制结果: {result}"

    @filter.command("设备列表")
    async def get_devices(self, event: AstrMessageEvent):
        """获取设备列表"""
        try:
            devices = await self.client.get_devices()
            if devices:
                device_info = "设备列表：\n"
                for device in devices:
                    device_info += f"- {device.get('name', '未知设备')} (型号: {device.get('model', '未知')}, DID: {device.get('did', '未知')}, 在线状态: {device.get('isOnline', '未知')})\n"
                yield event.plain_result(device_info)
            else:
                yield event.plain_result("未找到设备")
        except Exception as e:
            logger.error("获取设备列表失败: " + str(e))
            yield event.plain_result("获取设备列表失败: " + str(e))

    @filter.command("登出")
    async def logout(self, event: AstrMessageEvent):
        """登出指令"""
        try:
            success = await self.client.logout()
            if success:
                yield event.plain_result("登出成功")
            else:
                yield event.plain_result("登出失败")
        except Exception as e:
            logger.error("登出失败: " + str(e))
            yield event.plain_result("登出失败: " + str(e))

    async def terminate(self):
        """可选择实现异步的插件销毁方法，当插件被卸载/停用时会调用。"""
        await self.client.terminate()
