# 发布说明（模板）

## 抖音私信转发器 v1.0.1

从 AstrBot 插件生态剥离的独立工具；不装 AstrBot 也能用，`astrbot` 是可选输出模式之一。

### 怎么用（Windows 10/11，免装 Python）

1. 下载 `douyin-dm-relay-win64.zip`，解压到任意**固定目录**（例如 `D:\douyin-dm-relay`）
2. 双击 `install-browser.bat`，等 Chromium 下载完（约 150MB，只需一次）
3. 双击 `douyin-dm-relay.exe`，会自动打开配置界面
4. 界面里：环境检查 → 扫码登录 → 勾选会话 → 选输出方式 → 试跑一次

> 登录态、去重记录、下载文件全都写在 exe 所在目录的 `data/` 下。
> **别把 exe 单独挪走**，也别把 `data/` 删了，删了要重新扫码且可能重发旧内容。

### 附带文件

| 文件 | 用途 |
|---|---|
| `douyin-dm-relay.exe` | 主程序（配置界面 + 命令行） |
| `install-browser.bat` | 首次下载 Chromium |
| `config.example.json` | 配置样例，可复制成 `config.json` |
| `README.md` | 完整文档 |

### 命令行（可选）

```
douyin-dm-relay.exe --cli --check
douyin-dm-relay.exe --cli --once
douyin-dm-relay.exe --cli --loop --interval 300
```

### 已知限制

- 只支持 Windows；`--window-position=-2400,-2400` 依赖 Windows 窗口管理
- 首次运行需要联网下载 Chromium；之后可离线
- ffmpeg 可选，没有也能跑（跳过转码直发原文件，大视频可能发不出去）
- 抖音改版导致选择器失效时，在配置界面改 `selectors` 或一键恢复默认

### 安全

界面只监听 `127.0.0.1`，API 带口令校验。`data/browser-profile/` 等于你的抖音账号登录态，别外传。
