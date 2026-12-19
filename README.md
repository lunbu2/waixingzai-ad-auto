# 外星仔加速器 · 自动看广告脚本

通过 **ADB 截图 + OCR 文字识别 + 模拟点击**，自动完成「外星仔加速器」（`com.etalien.booster`）里的看广告领时长流程。无需 Root，不修改 App、不调用任何私有接口。

> ⚠️ 本项目仅供学习交流（ADB 自动化、OCR 实战）。自动化操作可能违反目标 App 的用户协议，由此产生的账号风控、奖励回收等后果由使用者自行承担。

## 来源与致谢

本项目是在 GitHub 开源项目 **[cvabm/qishui](https://github.com/cvabm/qishui)**（汽水音乐自动看广告）及其二次优化版本的思路与初始代码基础上，针对「外星仔加速器」改写而成：沿用了 `ADB 截图 → OCR 识别 → 模拟点击` 的基本框架，并在此之上重写了页面状态判断，新增了多家广告 SDK 适配、30 秒超时返回、误跳转后退回广告页、加载失败自动重启 App 等逻辑。

原始思路与首版代码版权归 [cvabm/qishui](https://github.com/cvabm/qishui) 作者及相关贡献者所有。若上游作者认为本仓库的署名或内容存在不妥，欢迎联系，我会及时调整或删除。

## 功能特性

- 自动点击「看广告 领时长」入口，循环观看广告
- 识别多家广告 SDK（倍孜 / 穿山甲 / 优量汇 / Sigmob / 快手 / 章鱼 octopus 等）的倒计时与关闭按钮
- 广告结束后自动点底部「关闭广告」「残忍离开」「坚持退出」等按钮
- **广告页停留超过 30 秒自动返回主界面**（不等待奖励确认，可在配置中调整）
- 倒计时结束广告仍不关闭时，按预设坐标点击右上角 X
- 被广告跳转到应用商店 / 浏览器 / 其他 App 时，一路返回**回到广告页**，而不是直接关掉广告
- 「广告加载失败」连续重试无效时，自动重启 App 恢复入口
- 处理 App 自身的退出确认框（点「取消」）等常见弹窗
- 每次点击保存带标记的调试截图，运行日志按天写入 `logs/`

## 目录结构

```
.
├── etalien_auto.py      # 主脚本
├── 启动.bat              # Windows 双击运行（loop 模式）
├── 只看不点.bat          # 试运行：只识别和打印，不实际点击
├── requirements.txt     # Python 依赖
├── adb.exe              # ADB（Windows 版 platform-tools）
├── AdbWinApi.dll
├── AdbWinUsbApi.dll
├── 参考截图/             # 广告界面示例图
└── 使用说明.txt          # 更详细的调参 / 排错说明
```

运行后还会生成：

- `debug_clicks/`：每次点击的标注截图（已在 `.gitignore` 中忽略）
- `logs/run_YYYYMMDD.log`：运行日志（已忽略）

## 快速开始

### 1. 手机准备

1. 打开「开发者选项」，开启 **USB 调试**
2. 数据线连接电脑，弹窗中点「允许此电脑调试」
3. 确认 adb 能识别设备：

   ```bat
   adb.exe devices
   ```

   看到 `XXXXXXXX  device`（而不是 `unauthorized`）即可。

### 2. 安装 Python 依赖

需要 Python 3.10+（开发环境为 3.12）：

```bat
pip install -r requirements.txt
```

### 3. 运行

- 双击 **`启动.bat`**，或命令行执行：

  ```bat
  python etalien_auto.py loop
  ```

- 最多看 N 个广告后自动停止：

  ```bat
  python etalien_auto.py loop 20
  ```

- 只识别、不点击（校准用）：

  ```bat
  python etalien_auto.py dry 10
  ```

- 只看当前屏幕的 OCR 结果和坐标：

  ```bat
  python etalien_auto.py probe
  ```

- 对本地截图做 OCR：

  ```bat
  python etalien_auto.py ocr 截图.png
  ```

## 常用配置

所有可调参数都在 `etalien_auto.py` 开头的「配置区」：

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `AD_HARD_LIMIT` | `30` | 广告页硬性停留上限（秒），超时无条件返回主界面；想照顾 60 秒长广告可调到 `70` |
| `AD_TIMEOUT` | `95` | 无倒计时信息时的最长等待（秒） |
| `X_NO_COUNTDOWN_AFTER` | `25` | 多久看不到倒计时才允许点右上角 X |
| `CLOSE_X_POINTS` | 多组比例坐标 | 右上角 X 的候选位置（按屏幕宽高比例） |
| `RETRY_GIVEUP` | `6` | 「加载失败」连续重试多少次后重启 App |
| `RETRY_RESTARTS` | `3` | 最多自动重启 App 的次数 |
| `POLL_INTERVAL` | `1.5` | 每轮识别间隔（秒） |

按钮文字与识别区域分别在 `AD_TARGETS`、`APP_TARGETS`、`ROIS` 中配置。OCR 有噪声时可调整 `FUZZY_RATIO`（默认 `0.88`，调太低容易误点）。

## 识别不准 / 点偏了怎么办

1. 先跑 `probe` 或 `只看不点.bat`，对照 `debug_clicks/` 里的标注截图看实际识别结果。
2. 入口或按钮文案不同：在对应的 `APP_TARGETS` / `AD_TARGETS` 中按顺序加一行 `("真实文案", "区域")`。
3. 点击位置偏移：调整 `ROIS` 区域，或用 `ocr 截图.png` 量出 X 的中心像素，除以屏幕宽高后加入 `CLOSE_X_POINTS`。
4. 详细案例见 [`使用说明.txt`](使用说明.txt)。

## 工作原理

```
adb 截图 → 缩放后 OCR → 关键词/模糊匹配 + ROI 区域过滤
        → 点击前复核前台 Activity → adb input tap
        → 按当前页面类型（主界面 / 广告 / 其他 App）走不同状态机
```

脚本通过前台 Activity 类名判断当前处于哪家广告 SDK，并结合倒计时时间戳、点击冷却、无效位置拉黑、返回次数上限等机制避免卡死和误点。

## 免责声明

- 本项目仅用于 Python + ADB + OCR 的技术学习与个人自动化研究。
- 不提供任何刷量、破解、绕过付费或篡改数据的能力。
- 请遵守目标 App 的用户协议及当地法律法规；因使用本项目产生的一切后果由使用者自行承担。

## License

[MIT](LICENSE)
