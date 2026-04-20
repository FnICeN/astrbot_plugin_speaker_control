from astrbot.api.event import filter, AstrMessageEvent, MessageEventResult
from astrbot.api.star import Context, Star, register
from astrbot.api import logger
from pathlib import Path
import asyncio
from astrbot.core.utils.astrbot_path import get_astrbot_data_path
from .client import DeviceClient

@register("helloworld", "YourName", "一个简单的 Hello World 插件", "1.0.0")
class MyPlugin(Star):
    data_path = None
    client = None
    def __init__(self, context: Context):
        super().__init__(context)
        self.data_path = Path(get_astrbot_data_path()) / "plugin_data" / self.name
        logger.info("插件数据路径: " + str(self.data_path))
        self.client = DeviceClient(self.data_path / "auth.json")
        logger.info("DeviceClient 实例已创建，登录缓存路径: " + str(self.data_path / "auth.json"))

    async def initialize(self):
        """可选择实现异步的插件初始化方法，当实例化该插件类之后会自动调用该方法。"""

    # 注册指令的装饰器。指令名为 helloworld。注册成功后，发送 `/helloworld` 就会触发这个指令，并回复 `你好, {user_name}!`
    @filter.command("helloworld")
    async def helloworld(self, event: AstrMessageEvent):
        """这是一个 hello world 指令""" # 这是 handler 的描述，将会被解析方便用户了解插件内容。建议填写。
        user_name = event.get_sender_name()
        message_str = event.message_str # 用户发的纯文本消息字符串
        message_chain = event.get_messages() # 用户所发的消息的消息链 # from astrbot.api.message_components import *
        logger.info(message_chain)
        yield event.plain_result(f"Hello, {user_name}, 你发了 {message_str}!") # 发送一条纯文本消息

    @filter.command("登录")
    async def login(self, event: AstrMessageEvent):
        """登录指令"""
        try:
            qr_image_url, already_logged_in, message = await self.client.async_login()

            if already_logged_in:
                yield event.plain_result(message)
                return

            qr_info = f"请使用米家APP扫描以下二维码登录：\n二维码链接: {qr_image_url}\n\n等待扫码中..."
            yield event.plain_result(qr_info)

            success, result_message = await self.client.wait_for_login()

            yield event.plain_result(result_message)

        except Exception as e:
            logger.error("登录失败: " + str(e))
            yield event.plain_result("登录失败: " + str(e))

    @filter.llm_tool(name="light_power_control")
    async def operate_light(self, event: AstrMessageEvent, on: bool):
        '''控制夜灯

        Args:
            on(bool): 是否开灯，True为开灯，False为关灯
        '''
        result = self.client.set_device_property(
            did="917336882",
            siid=2,
            piid=1,
            value=on
        )
        # 直接返回结果，让模型接收到工具调用的结果
        return f"夜灯控制结果: {result}"

    async def terminate(self):
        """可选择实现异步的插件销毁方法，当插件被卸载/停用时会调用。"""