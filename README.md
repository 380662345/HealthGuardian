# HealthGuardian

一款运行在 Windows 系统托盘里的健康提醒工具。休息、喝水、久坐、离屏幕太近时提醒你。全程本地运行，不联网，不做人脸识别。

当前版本：**v1.3.2**

---

## 文档导航

所有细节请看 [使用说明.md](使用说明.md)，涵盖：

- [快速开始：启动、托盘图标、退出](使用说明.md#1-快速开始)
- [托盘菜单每个按钮的作用](使用说明.md#2-托盘菜单)
- [四种提醒的触发规则、合并与冷却](使用说明.md#3-四种提醒的工作规则)
- [校准对话框怎么用、失败怎么处理](使用说明.md#4-校准)
- [设置窗口全部字段与取值范围](使用说明.md#5-设置窗口)
- [自定义托盘图标](使用说明.md#6-皮肤自定义托盘图标)
- [数据目录、config.json 常用键、恢复默认](使用说明.md#7-数据与配置)
- [隐私与安全承诺](使用说明.md#8-隐私与安全使用者视角)
- [常见问题排查表](使用说明.md#9-常见问题)

隐私与安全的技术原理见 README 底部「隐私与安全」一节，或直接看源码：[camera.py](app/camera.py)、[netaudit.py](app/netaudit.py)、[config.py](app/config.py)。

## 快速构建

```powershell
pip install -r requirements.txt
python HealthGuardian.py                     # 直接运行
python -m PyInstaller --clean --noconfirm HealthGuardian.spec   # 打包 EXE
```

| 项 | 值 |
|----|----|
| 环境 | Windows 10 / 11；Python 3.10+（构建时用 3.13） |
| 依赖 | PySide6 ≥ 6.8、opencv-python ≥ 4.10、pynput ≥ 1.7、pyinstaller ≥ 6.6 |
| 产物 | `dist\HealthGuardian.exe`（单文件，无需 Python 环境） |
| 数据目录 | `%USERPROFILE%\.health_guardian\` |
| 隐私 | 不联网、摄像头不落盘、不做人脸识别、键鼠仅看「有无操作」 |

> `HealthGuardian.spec` 中 `upx=False` 是**有意关闭**。Python 3.13 + PyInstaller 6.22 下开 UPX 会导致 EXE 启动数秒即退出且无崩溃日志。

## 项目结构

```
HealthGuardian/
├── HealthGuardian.py      # 启动入口
├── HealthGuardian.spec    # PyInstaller 打包配置
├── requirements.txt
├── README.md              # 你正在看的目录页
├── 使用说明.md            # 完整使用与配置文档
├── app/
│   ├── main.py            # 托盘、菜单、单实例、子系统装配
│   ├── ui.py              # 设置窗口 + 校准对话框
│   ├── reminders.py       # 提醒状态机：计时、冷却、合并、喝水验证
│   ├── activity.py        # 键鼠空闲检测
│   ├── camera.py          # 摄像头取帧 + 前景占比计算（MOG2）
│   ├── netaudit.py        # 本进程网络端点自审计（netstat）
│   ├── config.py          # 配置加载、范围校验、原子写
│   ├── icons.py           # 托盘图标 + 自定义皮肤
│   ├── i18n.py            # 中 / 英 / 法 文案
│   └── paths.py           # 数据目录、日志轮转、崩溃处理
├── assets/
│   └── HealthGuardian.ico
└── tools/
    └── make_icon.py
```

## 更新记录

### v1.3.2

- 修复校准完成后底部出现两个「取消」按钮：完成后按钮改为「保存」，并隐藏真正的取消按钮。
- 修复打包后的 EXE 启动数秒即退出：关闭 UPX 压缩。
- 配置加载增加类型与范围校验，非法值自动回退默认值。
- 提醒弹窗中的自定义文案统一做 HTML 转义。
- 日志不再记录完整文件路径，仅记录文件名。

## 隐私与安全（技术视角）

- **零网络请求**：程序不主动连接任何服务器。内置的 `netaudit.py` 每 30 秒用 `netstat` 检查**本进程自身**的连接数，正常恒为 0；发现异常会弹通知提醒你校验程序完整性。
- **摄像头画面不落盘**：[camera.py](app/camera.py) 只在内存中抓低分辨率帧，经过 MOG2 背景减除后算出一个「前景占比」标量，随即丢弃。不截图、不录像、不写磁盘。
- **不做人脸识别**：只用 OpenCV 内置的 MOG2 背景减除统计前景像素占比，**不加载任何人脸模型**，无法识别画面里是谁。
- **键鼠监听最小化**：[activity.py](app/activity.py) 通过 pynput 监听全局鼠标/键盘事件，仅用于判断「最后一次操作的时间戳」，**不记录按键内容、鼠标坐标或输入文本**。
- **配置原子写**：[config.py](app/config.py) 保存时先写临时文件再 `os.replace` 原子替换 + `os.fsync`，断电或强制结束不会产生损坏的半截文件。
- **弹窗 HTML 转义**：提醒文案允许用户在设置里自定义，[main.py](app/main.py) 进入 QMessageBox 的 HTML 片段前统一 `html.escape`，避免脚本注入。

## 许可

本仓库未声明开源许可证。
