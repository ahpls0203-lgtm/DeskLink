# DeskLink

[下载 Apple 芯片版 DMG](https://github.com/ahpls0203-lgtm/DeskLink/releases/download/v1.1.3/DeskLink-1.1.3-macOS-arm64.dmg) · [图文安装与使用教程](docs/Install.zh-CN.md) · [更新说明](https://github.com/ahpls0203-lgtm/DeskLink/releases/tag/v1.1.3) · [SHA-256](https://github.com/ahpls0203-lgtm/DeskLink/releases/download/v1.1.3/SHA256SUMS.txt)

macOS 13+，已内置 Python、蓝牙依赖和 smartctl。请先核对硬件清单，新配置默认暂停自动控制。 本机签名，未经 Apple 公证。

DMG 使用的构建源码见 [Packaging-Source.zip](https://github.com/ahpls0203-lgtm/DeskLink/releases/download/v1.1.3/Packaging-Source.zip)。下文的源码构建步骤针对原版本。

一个把桌面散热和麦克风充电放进 macOS 菜单栏的小工具。点开菜单，可以同时看到外置 SSD 的温度、黑鲨散热器状态、DJI Mic Mini 电量和酷态科充电器各端口的功率。

<img src="assets/preview.png" width="320" alt="用模拟读数绘制的菜单预览">

*预览来自离线测试，使用模拟读数。*

## 这套联动适合什么设备

| 设备 | 规则 |
| --- | --- |
| 外置 WD_BLACK SN850X 1000GB 与黑鲨散热器 | SSD 持续高于 50°C 达 120 秒后发送风扇和制冷指令。降到 45°C 或以下、温度无效时请求关闭。 |
| DJI Mic Mini 与酷态科 AD1204U 国行版 | 麦克风接 C2。电量 ≤30% 请求供电，≥60% 请求停止，区间内维持原状。要求至少 3 个连续有效样本并跨越 20 秒，两次切换至少间隔 5 分钟。 |
| 散热器接 USB-A | 通过独立功率读数核对运行状态。端口合并时不推断独立功率，不写 USB-A。 |

这是针对特定设备组合的社区项目。黑鲨不同型号和固件的指令可能不同，必须确认与 `hardware.py` 中的服务特征和开关指令一致。蓝牙有回应不代表制冷档位已生效。仅将待控制的麦克风接在 C2，关闭已有定时，避免多个控制程序并行操作。

## 构建和离线测试

准备 macOS 13+、Xcode Command Line Tools、uv 和可在本机正常读取 NVMe 的 smartmontools。使用 uv 管理的独立 Python 3.12。请在项目根目录执行。

```sh
uv python install 3.12
uv venv --managed-python --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
git clone https://github.com/kairui1108/cuktech-ble-server.git charger
git -C charger checkout --detach 31752b29b2ef0054474748ffce121324f18ad7d4
.venv/bin/python build.py
```

如 smartctl 不在 PATH，构建时用 `SMARTCTL=/完整路径/smartctl .venv/bin/python build.py` 指定。构建脚本会在本地生成临时签名的 `.build/build/DeskLink.app`，运行策略、通信模拟、启动缓存与原生菜单测试。此步骤不扫描蓝牙、不扫码、不读取真实设备。生成的应用只供本机使用。

## 首次使用

1. 确认 SSD 直通 NVMe 温度可读，蓝牙只连接一个 DJI Mic Mini。确定目标黑鲨在**这台 Mac** 上的 CoreBluetooth UUID，可用蓝牙工具核对。找不到唯一设备时先停止。
2. 执行 `.venv/bin/python setup_devices.py "替换为已核对的黑鲨UUID"`。脚本核对硬盘和麦克风，保存绑定，已有文件不会覆盖。
3. 将生成的 app 放到应用程序目录，首次用 `open -a DeskLink --args --setup` 启动。允许蓝牙，用米家扫码确认本人账号中唯一的 AD1204U。关闭手机里的充电器详情页，等待蓝牙校验。
4. 新配置默认暂停自动控制。确认设备、接线与读数后，执行 `touch "$HOME/Library/Application Support/DeskLink/active"` 开启。首次运行请在旁观察。
5. 停用时先从菜单退出应用，核对散热器和 C2 的实际状态，再执行 `rm -f "$HOME/Library/Application Support/DeskLink/active"` 防止下次自动控制。退出时会尝试关闭已接管的散热器，C2 维持原状。断联时请手动检查设备。

## 数据与第三方组件

绑定期间访问小米服务。充电器配对材料保存在 macOS 登录钥匙串。设备标识、状态与本地日志保存在用户的 `Library/Application Support/DeskLink`，请勿上传此目录或扫码信息。

蓝牙协议客户端来自 [cuktech-ble-server](https://github.com/kairui1108/cuktech-ble-server)，构建时引用固定提交。smartctl、Python 运行时和依赖由使用者在本机准备，仓库不分发这些二进制文件。

## 许可证

Copyright © 2026 ahpls0203-lgtm。本仓库自有代码仅按 [GNU GPL 第 3 版](LICENSE) 授权（SPDX-License-Identifier: `GPL-3.0-only`），不含后续版本。软件按现状提供，不附带担保。第三方依赖及商标的权利归各自权利人。
