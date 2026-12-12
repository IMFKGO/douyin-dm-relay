# 抖音私信转发器

> 你在抖音把视频/图文分享给某个账号，这个工具自动把它下载下来、转码成通用格式，转发到你指定的 QQ 群、微信群或任意 webhook。

**不逆向抖音 API，不用 root 手机，不用装 Xposed。** 只用 Playwright 开一个浏览器，模拟人点开私信、点开分享卡片、把内容取出来。

## 与 AstrBot 的关系

这个项目**脱胎于 [AstrBot](https://github.com/AstrBotDevs/AstrBot) 生态**：最初是 `astrbot_plugin_dsh_bridge` 插件里的一条生产链路（配合一个 1571 行的自用脚本），跑了几个月之后剥离成独立工具，把写死的路径、会话名、群号全部外置成配置，并补齐了测试。

所以它**不需要先装 AstrBot 也能独立运行**——取件与发送是拆开的，输出端可插拔：

| `output.mode` | 用途 | 是否依赖 AstrBot |
|---|---|---|
| `astrbot` | 直接调 AstrBot 的 HTTP API，配合 NapCat 发到 QQ 群 | 是 |
| `webhook` | POST 到任意接收端（OneBot / 企业微信 / Telegram / 自建服务） | 否 |
| `none` | 只下载不发送，调试用 | 否 |

如果你已经在用 AstrBot + NapCat，选 `astrbot` 是最省事的一条路；如果只是想要个"抖音私信 → 任意 bot"的转发器，不装 AstrBot 完全没问题。上游的事件驱动调度层（`_douyin_dm_fetch`，手机收到通知触发取件）不在这个仓库里，本仓库是主动轮询版本（`--loop`），**两者触发方式不同**。

```
抖音私信里的分享
      ↓  Playwright 打开网页版私信，逐个气泡点开
  解析出视频 / 图集
      ↓  下载 + ffmpeg 转 720p
  去重（作品 ID + 内容哈希）
      ↓
AstrBot → QQ 群 / 微信群 / 你的 webhook
```

---

## 为什么这样做

抖音的私信分享链接没有公开接口，直接爬 `share_url` 会 403（需要 Fresh cookies）。这个项目选择**用真浏览器登录、真点开卡片**，拿到的就是页面上真实播放的内容。

代价是慢（一次取件十几秒到几十秒），好处是稳定——只要你能在浏览器里看到，它就能取到。

---

## 环境要求

| 项目 | 要求 | 说明 |
|---|---|---|
| 系统 | Windows 10/11 | 用了 `--window-position` 把浏览器挪到屏幕外；Linux/macOS 需自行改 |
| Python | 3.10+ | |
| Playwright | 自动装 | `pip install playwright && playwright install chromium` |
| ffmpeg | 可选但强烈建议 | 没有也能跑，只是不转码、直接发原文件（可能太大发不出去） |
| 抖音账号 | 一个能登录的 | 扫码一次，登录态存在本地目录 |

---

## 图形界面（不想敲命令就用这个）

带一个本地网页客户端，所有配置都在里面点。附了应用图标（`app.ico` / `icon.svg` / PNG）和桌面快捷方式脚本。

```bash
python -m douyin_dm.webui
```

Windows 上还有三种更省事的启动方式：

| 方式 | 说明 |
|---|---|
| 双击 `scripts\webui.bat` | 命令行方式，会留一个黑窗，适合看日志 |
| 双击 `scripts\launch-webui.vbs` | 静默启动，不弹黑窗，自动打开带口令的页面 |
| 桌面快捷方式 | 跑 `powershell -File scripts\make-shortcut.ps1` 生成，用 `pythonw.exe` 无窗口启动、带应用图标 |

界面地址形如 `http://127.0.0.1:8788/?t=<口令>`。**只监听 `127.0.0.1`**，不接受外部连接。口令第一次启动随机生成后存到 `data/.webui-token`，复用同一条链接（也能用环境变量 `DY_WEBUI_TOKEN` 指定）；端口被占会自动顺延。

界面能做的事：

- 环境检查（Python / Playwright / ffmpeg 缺什么一目了然）
- 扫码登录抖音、查看登录态
- 读取会话列表，勾选而不是手打
- 三种输出方式切换，带「发送测试消息」
- 选择器改坏了一键恢复默认
- 试跑一次 / 常驻运行 / 看 pending 队列、下载文件、日志
- 一键打开下载目录 / 登录态目录

界面只做三件事：读写 `config.json`、调命令行、读状态文件。**业务逻辑一行都没搬进来**，所以关掉界面之后 `python -m douyin_dm --check` 照样能用。

安全：所有 API 请求都带口令校验；`config.json` 里的 token 在界面上掩码显示。`data/.webui-token` 别发给别人。

端口被占就换一个：`python -m douyin_dm.webui --port 8790`

---

## 部署：新用户怎么上手

有三条路，按「要不要懂命令行」选。

### 方式一：exe release（推荐给不想装 Python 的人）

去 [Releases](https://github.com/IMFKGO/douyin-dm-relay/releases) 下载 `douyin-dm-relay-win64.zip`，解压到一个**固定目录**，然后：

1. 双击 `install-browser.bat` —— 下载 Playwright 的 Chromium（约 150MB，**只需一次**，需联网）
2. 双击 `douyin-dm-relay.exe` —— 自动打开配置界面
3. 界面里走：环境检查 → 扫码登录 → 勾选会话 → 选输出方式 → 试跑一次

> 登录态、去重记录、下载文件都写在 exe 所在目录的 `data/` 下。
> **别把 exe 单独挪走**，`data/browser-profile/` 删了要重新扫码。

命令行也留着（把 `--cli` 加在前面）：

```bat
douyin-dm-relay.exe --cli --check
douyin-dm-relay.exe --cli --once
douyin-dm-relay.exe --cli --loop --interval 300
```

**为什么 exe 还得下一次浏览器**：Chromium 是 Playwright 的外部二进制，PyInstaller 打不进去，硬塞进 zip 会让体积涨到 250MB+。下载一次后落在用户目录长期复用，比每次随包携带划算。

### 方式二：装到 Python 环境

```bash
pip install .
python -m playwright install chromium
douyin-dm-relay-webui     # 配置界面
douyin-dm-relay --check   # 命令行
```

这种装法配置文件落在**当前工作目录**，建议先 `cd` 到一个固定目录再启动。

### 方式三：源码运行（开发者）

就是下面的「快速开始」。

### 自己打包 exe

```bash
pip install -e . pyinstaller
pyinstaller --clean --noconfirm scripts/douyin-dm-relay.spec
# 产物 dist/douyin-dm-relay.exe
```

推一个 `v*` tag 会自动跑 [release workflow](.github/workflows/release.yml) 构建并发布。
打包时踩过的坑记在 `scripts/freeze_entry.py` 和 `scripts/douyin-dm-relay.spec` 的注释里：
冻结后 `__file__` 指向临时解包目录，运行根必须改成 exe 所在目录，静态资源另从 `_MEIPASS` 取。

---

## 快速开始

### 1. 安装

```bash
git clone https://github.com/IMFKGO/douyin-dm-relay.git
cd douyin-dm-relay

python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux/macOS
# source .venv/bin/activate

pip install -e .
playwright install chromium
```

### 2. 登录抖音（只需一次）

```bash
python -m douyin_dm --login
```

会弹出一个浏览器窗口，扫码登录。登录态保存在 `data/browser-profile/`，**别删这个目录**，删了要重新扫码。

### 3. 找到你的会话名

```bash
python -m douyin_dm --list-conversations
```

输出类似：

```
=== 可见的私信会话 ===
  我的小号
  文件传输助手
  ...
```

### 4. 配置

```bash
cp config.example.json config.json
```

编辑 `config.json`，最少改这两处：

```json
{
  "douyin": { "conversations": ["我的小号"] },
  "output": { "mode": "webhook", "webhook_url": "http://127.0.0.1:8080/relay" }
}
```

### 5. 检查

```bash
python -m douyin_dm --check
```

全部通过就可以用了。

### 6. 跑

```bash
python -m douyin_dm --probe    # 先看看能抓到什么（不下载不发送）
python -m douyin_dm --once     # 取一次并发送
python -m douyin_dm --loop     # 常驻，默认每 5 分钟一次
```

---

## 用法

| 命令 | 作用 |
|---|---|
| `--check` | 检查配置与环境，告诉你还差什么 |
| `--login` | 扫码登录抖音（只需一次） |
| `--list-conversations` | 列出私信会话名，填配置用 |
| `--probe` | 只列候选（标题/类型/图片数），不下载不发送。**排查问题的第一步** |
| `--once` | 取一次并发送。最常用 |
| `--loop [--interval 300]` | 常驻，定时取件 |
| `--retry-pending` | 重试发送失败的条目 |
| `--max N` | 本次最多发几条 |
| `--scan N` | 扫最近多少个气泡 |

---

## 三种输出方式

### `none`：只下载不发送

```json
{ "output": { "mode": "none" } }
```

调试用。文件落在 `data/downloads/`。

### `astrbot`：走 AstrBot

如果你已经在用 [AstrBot](https://github.com/AstrBotDevs/AstrBot) + NapCat 接 QQ：

```json
{
  "output": {
    "mode": "astrbot",
    "webhook_url": "http://127.0.0.1:6185/api/v1/message/send",
    "webhook_token": "你的 AstrBot API token",
    "astrbot_group_id": "123456789"
  }
}
```

### `webhook`：任意 bot 框架

```json
{
  "output": {
    "mode": "webhook",
    "webhook_url": "http://127.0.0.1:8080/relay",
    "webhook_token": "可选"
  }
}
```

你的服务会收到这样的 POST：

```json
{
  "kind": "video",
  "title": "视频标题",
  "files": ["D:/path/to/downloads/20261212-180000-1-qq.mp4"],
  "source": "douyin-dm-relay"
}
```

`files` 是**本地绝对路径**——接收端需要和本工具在同一台机器（或共享盘）。
接收端示例见 [`docs/WEBHOOK.md`](docs/WEBHOOK.md)。

---

## 已知的坑（都是踩出来的）

### 浏览器必须"有窗口"

`headless=True` 会被抖音识别并弹验证码。所以本项目用**有窗口模式 + 窗口移到屏幕外** `(-2400, -2400)`。

如果你看到验证码，需要把窗口挪回屏幕、人工过验证：

```bash
# 临时改 config.json
{ "behavior": { "headless": false } }
```

然后把浏览器窗口拖回主屏幕操作。

### 抖音会对未读私信反复提醒

同一条未读私信，抖音会反复推送通知。如果只看通知，会导致**同一条视频反复转发**。

本项目用「气泡指纹」解决：每轮记录每个作品对应的气泡出现次数，只处理**比上轮多出来的**气泡。

### 弹窗会自动连播

视频播完自动切推荐流，URL 里的作品 ID 被改写 → 去重失效 → 同一条反复发。

本项目在弹窗打开瞬间就 `pause()` + `loop=true` 掐掉连播。

### 登录态会过期

一般能撑几周到几个月。如果 `--probe` 报「打不开私信会话」，重新 `--login`。

### 一次别取太多

`max_per_fetch` 默认 3。设太大容易触发风控。连续取件之间建议至少隔 5 分钟（`--loop` 默认 300 秒）。

---

## 数据与隐私

| 路径 | 内容 | 能不能删 |
|---|---|---|
| `data/browser-profile/` | 抖音登录态（含 cookie） | **别删**，删了要重新扫码 |
| `data/downloads/` | 下载的视频/图片缓存 | 可删，超上限自动清理 |
| `data/*.json` | 去重记录、`pending.json`（待重试）、`abandoned.json`（放弃重试归档） | 可删，删了会重发已有内容 |
| `data/.webui-token` | 配置界面的访问口令 | 可删，下次启动重新生成 |
| `data/relay.log` | 运行日志 | 可删 |

**登录态等于你的抖音账号。** 别把 `data/browser-profile/` 提交到 git，也别发给别人。

---

## 开发

```bash
pip install -e ".[dev]"
pytest -q
```

56 个测试覆盖去重、气泡指纹、标题清洗、配置加载、pending 队列，
以及 probe 只读、积压补发、扫描窗口、选择器配置等**回归场景**；
**不需要浏览器和网络**，1 秒内跑完。

### 项目结构

```
src/douyin_dm/
├── config.py     配置加载（路径全部相对运行根，零配置可跑）
├── fetch.py      浏览器交互 + 去重状态 + 下载转码
├── pipeline.py   主流程：扫描 → 判定 → 下载 → 去重
├── output.py     三种发送后端 + pending 重试队列
├── webui.py      本地配置界面（仅标准库）
├── public/       前端页面与图标
├── log.py        极简日志
└── cli.py        命令行入口
scripts/          启动脚本 / 快捷方式 / exe 打包配置
docs/             交接包与 webhook 示例
```

---

## 许可

MIT。见 [LICENSE](LICENSE)。

---

## 免责

仅供个人备份自己账号收到的分享使用。请遵守抖音的服务条款和当地法律。作者不对使用后果负责。
