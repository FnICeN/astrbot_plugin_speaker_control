# -*- coding: utf-8 -*-
from astrbot.api.event import filter, AstrMessageEvent, MessageEventResult
from astrbot.api.star import Context, Star, register
from astrbot.api import logger, AstrBotConfig
from pathlib import Path
from astrbot.core.utils.astrbot_path import get_astrbot_data_path

from .data_manager import MiHomeDataManager
from .client import DeviceClient, DeviceClientError

PLUGIN_NAME = "astrbot_plugin_speaker_control"

CONNECTION_TYPE_TEXT = {
    "1": "2.4G",
    "2": "5G",
    "3": "访客",
    "4": "有线",
    "5": "ZigBee",
}


def _format_online_devices(devices) -> str:
    lines = [f"📶 在线设备 {len(devices)} 台："]
    for index, device in enumerate(devices, 1):
        name = (
            device.get("originName") or device.get("name")
            or device.get("mac") or "未知设备"
        )
        band = CONNECTION_TYPE_TEXT.get(str(device.get("connectionType")), "未知")
        ip = device.get("ip") or "-"
        signal = device.get("signal")
        signal_text = f"{signal}dBm" if type(signal) in (int, float) and signal != 0 else "-"
        # 主机名由接入设备上报，避免换行伪造额外设备条目。
        name = " ".join(str(name).split())
        ip = " ".join(str(ip).split())
        lines.append(f"{index}. {name} | {ip} | {band} | {signal_text}")
    return "\n".join(lines)


@register(PLUGIN_NAME, "FICN", "控制米家夜灯和音箱，查询路由器在线设备", "1.0.0")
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
        did = self._did("night_light_did")
        if not did:
            return "夜灯配置错误：请在 AstrBot 插件设置中填写夜灯 DID"
        try:
            result = await self.client.set_device_property(did=did, siid=2, piid=1, value=on)
        except DeviceClientError as e:
            return f"夜灯控制失败：{e}"
        return f"夜灯控制结果: {result}"

    def _did(self, key: str) -> str:
        did = self.config.get(key, "")
        return did.strip() if isinstance(did, str) else ""

    async def _speaker_action(self, label: str, aiid: int, params: list) -> str:
        did = self._did("speaker_did")
        if not did:
            return "音箱配置错误：请在 AstrBot 插件设置中填写音箱 DID"
        try:
            result = await self.client.run_device_action(
                did=did, siid=5, aiid=aiid, action_params=params
            )
        except DeviceClientError as e:
            return f"智能音箱{label}失败：{e}"
        return f"智能音箱{label}结果: {result}"

    @filter.llm_tool(name="speaker_control_speak")
    async def speaker_speak(self, event: AstrMessageEvent, read_text: str):
        '''控制智能音箱朗读指定文本。

        Args:
            read_text(str): 要朗读的文本
        '''
        return await self._speaker_action("朗读", 1, [read_text])

    @filter.llm_tool(name="speaker_control_execute_command")
    async def speaker_execute(self, event: AstrMessageEvent, command: str):
        '''用自然语言控制智能音箱执行命令。

        Args:
            command(str): 要执行的命令
        '''
        return await self._speaker_action("执行命令", 5, [command, False])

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

    @filter.llm_tool(name="router_online_devices")
    async def router_online_devices(self, event: AstrMessageEvent):
        '''查询连接到家里路由器的在线设备列表。

        当用户询问“家里有哪些设备在线”“谁连着路由器”时调用。
        返回设备名称、IP、连接方式和信号强度。
        '''
        did = self._did("router_did")
        if not did:
            return "路由器配置错误：请在 AstrBot 插件设置中填写路由器 DID"
        try:
            devices = await self.client.get_router_online_devices(did)
        except DeviceClientError as e:
            return f"查询在线设备失败：{e}"
        return _format_online_devices(devices) if devices else "当前没有在线设备。"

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
