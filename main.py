from astrbot.api.event import filter, AstrMessageEvent, MessageEventResult
from astrbot.api.star import Context, Star, register
from astrbot.api import logger
from pathlib import Path
import asyncio
import os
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
        """这是一个 hello world 指令"""
        user_name = event.get_sender_name()
        message_str = event.message_str
        message_chain = event.get_messages()
        logger.info(message_chain)
        yield event.plain_result(f"Hello, {user_name}, 你发了 {message_str}!")

    @filter.command("登录")
    async def login(self, event: AstrMessageEvent):
        """登录指令"""
        try:
            # 先发送一条消息，告知用户登录流程开始
            yield event.plain_result("正在启动登录流程，请稍候...")

            # 执行异步登录，不使用回调函数，而是直接获取二维码
            # 先检查是否已经登录
            if self.client.auth_path.exists():
                try:
                    import json
                    with open(self.client.auth_path, 'r', encoding='utf-8') as f:
                        auth_data = json.load(f)
                    if auth_data.get('serviceToken'):
                        yield event.plain_result("Token有效，无需登录")
                        return
                except Exception:
                    pass

            # 启动登录沙盒进程
            import subprocess
            import sys
            import time
            import re

            # 确保认证目录存在
            self.client.auth_path.parent.mkdir(parents=True, exist_ok=True)

            # 启动登录工作进程
            proc = subprocess.Popen(
                [sys.executable, "-u", "_login_worker.py", str(self.client.auth_path)],
                cwd=os.path.dirname(__file__),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding='utf-8'
            )

            qr_found = False
            qr_url = ""
            start_time = time.time()
            timeout = 60  # 60秒超时

            # 读取进程输出，寻找二维码URL
            while time.time() - start_time < timeout:
                line = proc.stdout.readline()
                if not line:
                    break

                logger.debug(f"[Login Worker] {line.strip()}")

                # 提取二维码URL
                if not qr_found:
                    match = re.search(r'(https://account\.xiaomi\.com/pass/qr/login\?[^\s\'\"]+)', line)
                    if match:
                        qr_url = match.group(1).strip()
                        qr_found = True
                        yield event.plain_result(f"请使用米家APP扫描以下二维码登录：")
                        yield event.plain_result(qr_url)

                # 检查登录是否成功
                if "[WORKER_SUCCESS]" in line:
                    yield event.plain_result("登录成功")
                    proc.terminate()
                    return

                # 检查登录是否失败
                if "[WORKER_ERROR]" in line:
                    yield event.plain_result(f"登录失败: {line}")
                    proc.terminate()
                    return

                time.sleep(0.1)

            # 超时处理
            if not qr_found:
                yield event.plain_result("无法获取二维码，请检查网络")
            else:
                yield event.plain_result("登录超时，请重试")

            proc.terminate()

        except Exception as e:
            logger.error("登录失败: " + str(e))
            yield event.plain_result("登录失败: " + str(e))

    # @filter.llm_tool(name="light_power_control")
    # async def operate_light(self, event: AstrMessageEvent, on: bool):
    #     '''控制夜灯

    #     Args:
    #         on(bool): 是否开灯，True为开灯，False为关灯
    #     '''
    #     result = self.client.set_device_property(
    #         did="917336882",
    #         siid=2,
    #         piid=1,
    #         value=on
    #     )
    #     # 直接返回结果，让模型接收到工具调用的结果
    #     return f"夜灯控制结果: {result}"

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

    @filter.llm_tool(name="speaker_control_speak")
    async def operate_speaker(self, event: AstrMessageEvent, read_text: str):
        '''控制智能音箱朗读指定文本

        Args:
            read_text(str): 要朗读的文本
        '''
        result = self.client.run_device_action(
            did="865182185",
            siid=5,
            aiid=1,
            action_params=[read_text]
        )
        # 直接返回结果，让模型接收到工具调用的结果
        return f"智能音箱朗读结果: {result}"
    
    @filter.llm_tool(name="speaker_control_execute_command")
    async def operate_speaker(self, event: AstrMessageEvent, command: str):
        '''用自然语言控制智能音箱执行命令，如设置闹钟、询问天气等

        Args:
            command(str): 要执行的命令
        '''
        result = self.client.run_device_action(
            did="865182185",
            siid=5,
            aiid=5,
            action_params=[command, False]
        )
        # 直接返回结果，让模型接收到工具调用的结果
        return f"智能音箱执行命令结果: {result}"

    async def terminate(self):
        """可选择实现异步的插件销毁方法，当插件被卸载/停用时会调用。"""
        await self.client.terminate()