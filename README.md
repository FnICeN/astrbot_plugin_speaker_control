# 小米音箱控制插件

AstrBot 插件，使用 `mijiaapi` 连接米家设备。

## 功能

- `登录`：通过米家 App 扫码授权。
- `设备列表`：合并自有和共享设备，按 DID 去重，显示名称、型号、DID 和在线状态。
- `登出`：清除本地授权文件。
- `helloworld`：示例指令。
- LLM 工具 `speaker_control_speak`：让音箱朗读指定文本。
- LLM 工具 `speaker_control_execute_command`：向音箱发送自然语言命令。

## 配置音箱

将 `device_config.example.json` 复制为同目录下的 `device_config.json`，在 `speaker_did` 中填写目标音箱的 DID。可通过 `设备列表` 指令查询 DID。两个音箱工具都使用这个配置项，修改后下次调用即可生效。

`device_config.json` 已加入 `.gitignore`，不会随正常的 Git 提交上传。请勿把真实 DID 填入示例文件。未配置时，音箱工具会返回配置提示；登录、设备列表和登出仍可使用。

插件依赖见 `requirements.txt`。
