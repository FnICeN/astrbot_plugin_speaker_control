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

更新并重载插件后，在 AstrBot 管理面板中打开本插件的设置，填写“音箱 DID”并保存。可通过 `设备列表` 指令查询 DID。两个音箱工具共用此设置。设置项由 `_conf_schema.json` 声明，默认留空，不含真实设备号；界面会遮罩输入内容。

旧版 `device_config.json` 不再读取。若此前使用该文件，请将其中的 `speaker_did` 填入插件设置。旧文件仍被 `.gitignore` 排除，避免误提交。AstrBot 的界面遮罩不会加密其磁盘配置文件。未配置时，音箱工具会返回设置提示；登录、设备列表和登出仍可使用。

插件依赖见 `requirements.txt`。
