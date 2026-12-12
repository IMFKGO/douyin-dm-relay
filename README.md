# 抖音私信转发器

> 你在抖音把视频/图文分享给某个账号，这个工具自动把它下载下来、转码成通用格式，转发到你指定的 QQ 群、微信群或任意 webhook。

**不逆向抖音 API，不用 root 手机，不用装 Xposed。** 只用 Playwright 开一个浏览器，模拟人点开私信、点开分享卡片、把内容取出来。

```
抖音私信里的分享
      ↓  Playwright 打开网页版私信，逐个气泡点开
  解析出视频 / 图集
      ↓  下载 + ffmpeg 转 720p
  去重（作品 ID + 内容哈希）
      ↓
QQ 群 / 微信群 / 你的 webhook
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

## 快速开始

### 1. 安装

```bash
git clone https://github.com/<你的用户名>/douyin-dm-relay.git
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
| `data/*.json` | 去重记录 | 可删，删了会重发已有内容 |
| `data/relay.log` | 运行日志 | 可删 |

**登录态等于你的抖音账号。** 别把 `data/browser-profile/` 提交到 git，也别发给别人。

---

## 开发

```bash
pip install -e ".[dev]"
pytest -q
```

测试覆盖去重、气泡指纹、标题清洗、配置加载、pending 队列，**不需要浏览器和网络**。

### 项目结构

```
src/douyin_dm/
├── config.py     配置加载（路径全部相对仓库根，零配置可跑）
├── fetch.py      浏览器交互 + 去重状态 + 下载转码
├── pipeline.py   主流程：扫描 → 判定 → 下载 → 去重
├── output.py     三种发送后端 + pending 重试队列
├── log.py        极简日志
└── cli.py        命令行入口
```

---

## 许可

MIT。见 [LICENSE](LICENSE)。

---

## 免责

仅供个人备份自己账号收到的分享使用。请遵守抖音的服务条款和当地法律。作者不对使用后果负责。
