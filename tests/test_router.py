"""Offline checks for the router integration and AstrBot configuration."""

import asyncio
import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]


def module(name, **attrs):
    result = types.ModuleType(name)
    result.__dict__.update(attrs)
    sys.modules[name] = result
    return result


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


with patch.dict(sys.modules):
    module("mijiaAPI", mijiaAPI=lambda path: Mock(), LoginError=type("LoginError", (Exception,), {}))
    module(
        "mijiaAPI.miutils",
        decrypt=Mock(),
        gen_nonce=lambda: "nonce",
        generate_enc_params=lambda path, method, signed, nonce, params, secret: params,
        get_signed_nonce=lambda secret, nonce: "signed",
    )
    module("requests")
    module("requests.exceptions", Timeout=type("Timeout", (Exception,), {}))
    module("astrbot")
    module("astrbot.api", logger=Mock(), AstrBotConfig=dict)
    module("astrbot.api.event", filter=types.SimpleNamespace(
        command=lambda name: lambda fn: fn,
        llm_tool=lambda name: lambda fn: fn,
    ), AstrMessageEvent=object, MessageEventResult=object)
    module("astrbot.api.star", Context=object, Star=object, register=lambda *args: lambda cls: cls)
    module("astrbot.core")
    module("astrbot.core.utils")
    module("astrbot.core.utils.astrbot_path", get_astrbot_data_path=lambda: str(ROOT))
    module("test_plugin")
    module("test_plugin.data_manager", MiHomeDataManager=object)
    client_module = load("test_plugin.client", "client.py")
    main_module = load("test_plugin.main", "main.py")


class ClientTestCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = client_module.DeviceClient(Mock())
        self.api = self.client.api
        self.api.auth_data = {"ssecurity": "secret"}
        self.api.api_base_url = "https://example.invalid/app"


class RouterClientTests(ClientTestCase):
    async def test_query_normalizes_did_and_filters_online_devices(self):
        self.client._router_request = Mock(return_value={
            "code": 0,
            "devices": [
                {"name": "phone", "online": 1},
                {"name": "laptop", "online": "true"},
                {"name": "tablet", "online": True},
                {"name": "offline", "online": 0},
                {"online": "false"},
                {},
                None,
            ],
        })
        for did in (" miwifi.Abc-123 ", "Abc-123", "MiWiFi.Abc-123"):
            with self.subTest(did=did):
                devices = await self.client.get_router_online_devices(did)
                self.assertEqual([item["name"] for item in devices], ["phone", "laptop", "tablet"])
                self.client._router_request.assert_called_with(
                    "/appgateway/third/miwifi/app/s/api/device_list",
                    {"routerID": "Abc-123", "v": "2", "locale": "zh_cn", "refresh": "1"},
                )
        self.api.login.assert_not_called()

    async def test_invalid_did_skips_request(self):
        for did in (None, 123, " ", "miwifi.", "miwifi.miwifi.abc", "a b"):
            with self.subTest(did=did), self.assertRaisesRegex(client_module.DeviceClientError, "DID"):
                await self.client.get_router_online_devices(did)
        self.api._refresh_token.assert_not_called()

    async def test_invalid_response_is_not_an_empty_list(self):
        self.client._router_request = Mock()
        for result in ([], {}, {"code": 0}, {"code": 0, "devices": {}},
                       {"code": False, "devices": []}, {"code": 0.1, "devices": []}):
            self.client._router_request.return_value = result
            with self.subTest(result=result), self.assertRaisesRegex(client_module.DeviceClientError, "格式异常"):
                await self.client.get_router_online_devices("abc")
        self.client._router_request.return_value = {"code": "-3", "devices": []}
        with self.assertRaisesRegex(client_module.DeviceClientError, "code=-3"):
            await self.client.get_router_online_devices("abc")

    def test_gateway_request_uses_router_payload(self):
        response = self.client.api.session.post.return_value
        response.json.return_value = {"code": 0, "devices": []}
        result = self.client._router_request("/router", {"routerID": "abc"})
        self.assertEqual(result["code"], 0)
        self.client.api._refresh_token.assert_called_once()
        response.raise_for_status.assert_called_once()
        args, kwargs = self.client.api.session.post.call_args
        self.assertEqual(args[0], "https://example.invalid/app/router")
        self.assertEqual(kwargs["timeout"], 15)
        self.assertEqual(json.loads(kwargs["data"]["data"]), {
            "method": "GET", "params": {"routerID": "abc"},
        })

    async def test_encrypted_gateway_response(self):
        response = self.api.session.post.return_value
        response.json.side_effect = ValueError
        response.text = "encrypted"
        with patch.object(client_module, "decrypt", return_value='{"code":"0","devices":[]}') as decrypt:
            self.assertEqual(await self.client.get_router_online_devices("abc"), [])
            decrypt.assert_called_once_with("secret", "nonce", "encrypted")
            decrypt.return_value = "invalid"
            with self.assertRaisesRegex(client_module.DeviceClientError, "格式异常"):
                await self.client.get_router_online_devices("abc")

    async def test_no_implicit_login(self):
        self.api.auth_data = {}
        with self.assertRaisesRegex(client_module.DeviceAuthError, "登录"):
            await self.client.get_router_online_devices("abc")
        self.api.login.assert_not_called()
        self.api._refresh_token.assert_not_called()

    async def test_device_list_merges_by_did_and_tolerates_shared_failure(self):
        self.api.get_devices_list.return_value = [{"did": "own"}]
        self.api.get_shared_devices_list.return_value = [{"did": "own"}, {"did": "shared"}]
        self.assertEqual(await self.client.get_devices(), [{"did": "own"}, {"did": "shared"}])
        for error in (RuntimeError, asyncio.TimeoutError):
            self.api.get_shared_devices_list.side_effect = error
            self.assertEqual(await self.client.get_devices(), [{"did": "own"}])

    async def test_login_in_progress_blocks_tools(self):
        self.client._login_status = client_module.LOGIN_RUNNING
        with self.assertRaisesRegex(client_module.DeviceClientError, "登录"):
            await self.client.get_router_online_devices("abc")
        self.api._refresh_token.assert_not_called()


class PluginTests(ClientTestCase):
    def setUp(self):
        super().setUp()
        self.plugin = main_module.MyPlugin.__new__(main_module.MyPlugin)
        self.plugin.config = {
            "night_light_did": " light-1 ", "speaker_did": " speaker-1 ",
            "router_did": "miwifi.router-1",
        }
        self.plugin.client = self.client

    async def test_router_tool_and_formatter(self):
        self.client._router_request = Mock(return_value={"code": 0, "devices": [
            {"online": 1, "originName": "Phone", "ip": "192.0.2.4", "connectionType": 2, "signal": -50},
            {"online": 1, "name": "PC", "connectionType": "4", "signal": 0},
            {"online": 1, "mac": "example"},
        ]})
        result = await self.plugin.router_online_devices(None)
        self.assertEqual(self.client._router_request.call_args.args[1]["routerID"], "router-1")
        self.assertIn("Phone | 192.0.2.4 | 5G | -50dBm", result)
        self.assertIn("PC | - | 有线 | -", result)
        self.assertIn("example | - | 未知 | -", result)
        self.client._router_request.return_value = {"code": 0, "devices": []}
        self.assertEqual(await self.plugin.router_online_devices(None), "当前没有在线设备。")

    async def test_missing_settings(self):
        self.plugin.config = {"speaker_did": " ", "night_light_did": 123}
        self.assertIn("填写路由器 DID", await self.plugin.router_online_devices(None))
        self.assertIn("填写音箱 DID", await self.plugin.speaker_speak(None, "你好"))
        self.assertIn("填写音箱 DID", await self.plugin.speaker_execute(None, "暂停"))
        self.assertIn("填写夜灯 DID", await self.plugin.operate_light(None, True))
        self.assertFalse(self.api.mock_calls)

    async def test_router_errors_are_safe(self):
        for error, expected in [(asyncio.TimeoutError, "超时"), (client_module.Timeout, "超时"),
                                (client_module.LoginError, "重新登录"), (RuntimeError, "失败")]:
            self.api.session.post.side_effect = error("private data")
            result = await self.plugin.router_online_devices(None)
            self.assertIn(expected, result)
            self.assertNotIn("private data", result)

    async def test_light_uses_its_own_did(self):
        self.api.set_devices_prop.return_value = {"code": 0, "did": "light-1"}
        result = await self.plugin.operate_light(None, False)
        self.assertIn("成功", result)
        self.assertNotIn("light-1", result)
        self.api.set_devices_prop.assert_called_once_with(
            {"did": "light-1", "siid": 2, "piid": 1, "value": False}
        )

    async def test_speaker_tools_use_configured_did(self):
        self.api.run_action.return_value = {"code": 1, "did": "speaker-1"}
        result = await self.plugin.speaker_speak(None, "你好")
        self.assertIn("已接收", result)
        self.assertNotIn("speaker-1", result)
        self.api.run_action.assert_called_with(
            {"did": "speaker-1", "siid": 5, "aiid": 1, "in": ["你好"]}
        )
        self.api.run_action.return_value = {"code": -1}
        self.assertIn("失败", await self.plugin.speaker_execute(None, "播放音乐"))
        self.api.run_action.assert_called_with(
            {"did": "speaker-1", "siid": 5, "aiid": 5, "in": ["播放音乐", False]}
        )

    def test_schema_has_three_did_settings(self):
        schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
        self.assertEqual(set(schema), {"night_light_did", "speaker_did", "router_did"})
        for item in schema.values():
            self.assertEqual(item["default"], "")
            self.assertEqual(item["type"], "string")
            self.assertIs(item["secret"], True)


if __name__ == "__main__":
    unittest.main()
