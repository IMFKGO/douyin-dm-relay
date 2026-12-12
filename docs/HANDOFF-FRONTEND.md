# 交接包 A：给「抖音私信转发器」做一个配置前端

> 这份文档给**另一个会话的 AI/开发者**看。目标是给项目加一个图形化配置界面，
> 让不懂命令行的用户也能配好并跑起来。

---

## 一、项目是什么

`douyin-dm-relay` —— 抖音私信转发器。用户在抖音把视频/图文分享给某个账号，
这个工具自动下载、转码、转发到 QQ 群 / 微信群 / 任意 webhook。

**仓库**：https://github.com/IMFKGO/douyin-dm-relay
**本地路径**：`D:/DSH/repo/douyin-dm-relay`
**技术栈**：Python 3.10+ / Playwright / ffmpeg

---

## 二、你要做什么

做一个**本地 Web 界面**（推荐 Flask 或 FastAPI + 单页 HTML），让用户：

1. **配置所有参数**（见第三节），保存成 `config.json`
2. **扫码登录抖音**（点一下按钮，弹出浏览器，登录态存本地）
3. **列出可用会话**（`--list-conversations` 的图形化版本，让用户点选而不是手打）
4. **一键测试**（跑 `--check`，把问题用人话显示出来）
5. **看运行状态**（最近的取件记录、成功/失败、pending 队列）

---

## 三、必须暴露给用户的配置项

配置文件是 `config.json`，格式见 `config.example.json`。**每一项都要在界面上有对应控件**。

### 3.1 抖音侧（`douyin` 段）

| 配置键 | 类型 | 默认 | 界面控件 | 说明 |
|---|---|---|---|---|
| `conversations` | string[] | `[]` | **多选/标签输入**（关键） | 要读哪个私信会话。**这是最容易配错的一项**，务必用「列出会话 → 勾选」而不是纯手打 |
| `profile_dir` | string | `data/browser-profile` | 只读展示 + 「打开目录」按钮 | 登录态目录。**别让用户随便改**，改了就要重新扫码 |
| `out_dir` | string | `data/downloads` | 路径选择 | 下载缓存目录 |

### 3.2 页面选择器（`selectors` 段）—— **这是本项目的自救开关**

抖音前端一改版，抓取就会失效。这些选择器外置就是为了让用户自己改，不用等新版本。

| 配置键 | 默认值 | 界面控件 | 什么时候要改 |
|---|---|---|---|
| `msg_item` | `[data-e2e="msg-item-content"]` | 文本框 | 抓不到消息气泡时 |
| `video_desc` | `[data-e2e="video-desc"]` | 文本框 | 标题抓不到/抓错时 |
| `conversation` | `[data-e2e="conversation-item"]` | 文本框 | 列不出会话时 |
| `close_btn` | 多个选择器逗号分隔 | 文本框 | 弹窗关不掉时 |
| `ui_text_message` | `消息` | 文本框 | 英文界面填 `Messages` |
| `fallback_click_x/y` | `640` / `450` | 数字 | 弹窗不自动播放时 |

**界面上要给一个「恢复默认值」按钮**，用户改坏了能一键还原。

**强烈建议**：加一个「选择器自检」功能——用当前配置打开抖音，逐个检查选择器能否匹配到元素，
用红绿灯显示哪个失效了。这比让用户盲猜有用得多。

### 3.3 行为（`behavior` 段）

| 配置键 | 默认 | 控件 | 说明 |
|---|---|---|---|
| `max_per_fetch` | 3 | 数字 1-10 | 每次最多转发几条，太大容易刷屏+风控 |
| `scan_limit` | 12 | 数字 5-30 | 扫最近多少个气泡 |
| `video_height` | 720 | 下拉 480/720/1080/0 | 0 = 不转码 |
| `cache_max_mb` | 500 | 数字 | 缓存上限，0=不限 |
| `dedupe_window` | 0 | 数字 | **0 = 永不重发（推荐）**，界面上要说清 |
| `headless` | false | 开关（**建议禁用**） | 开无头必弹验证码，界面上最好锁死为 false 并说明原因 |

### 3.4 外部程序

| 配置键 | 控件 | 说明 |
|---|---|---|
| `ffmpeg` | 路径选择 + 「自动检测」按钮 | 留空从 PATH 找。要显示「已找到/未找到」状态 |

### 3.5 输出（`output` 段）—— **第二容易配错的地方**

`mode` 是三选一，**切换时要动态显示对应字段**：

**mode = `none`**（只下载不发送，调试用）
- 无额外字段

**mode = `astrbot`**
| 配置键 | 控件 | 说明 |
|---|---|---|
| `astrbot_group_id` | 文本框 | 目标 QQ 群号 |
| `webhook_url` | 文本框 | AstrBot 的 API 地址，如 `http://127.0.0.1:6185/api/v1/message/send` |
| `webhook_token` | 密码框 | AstrBot API token |

**mode = `webhook`**
| 配置键 | 控件 | 说明 |
|---|---|---|
| `webhook_url` | 文本框 | 你的接收地址 |
| `webhook_token` | 密码框 | 可选 Bearer token |

界面上要给一个**「发送测试消息」**按钮，POST 一个假 payload 到目标地址，验证连通性。

### 3.6 评论学习（`learn` 段）

| 配置键 | 默认 | 控件 |
|---|---|---|
| `enabled` | false | 开关（默认关，说明依赖用户自己的语料格式） |
| `corpus_file` | `data/corpus.jsonl` | 路径 |
| `stickers_dir` | `data/stickers` | 路径 |

### 3.7 其他

| 配置键 | 控件 |
|---|---|
| `log_file` | 路径 |
| `debug` | 开关 |

---

## 四、界面流程建议

```
┌─────────────────────────────────────────┐
│ ① 环境检查                               │
│   Python ✓  Playwright ?  ffmpeg ✓      │
│   [一键安装缺失依赖]                      │
├─────────────────────────────────────────┤
│ ② 登录抖音                               │
│   状态：未登录 / 已登录（2026-12-12）      │
│   [打开浏览器扫码]                        │
├─────────────────────────────────────────┤
│ ③ 选择会话                               │
│   [读取会话列表]                          │
│   ☑ 我的小号   ☐ 文件传输助手  ...        │
├─────────────────────────────────────────┤
│ ④ 输出设置                               │
│   ○ 只下载  ● 转发到 QQ  ○ 自定义 webhook │
│   [目标群号____]  [测试发送]              │
├─────────────────────────────────────────┤
│ ⑤ 高级（折叠）                            │
│   选择器 / 行为参数 / 评论学习             │
├─────────────────────────────────────────┤
│ ⑥ 启动                                   │
│   [保存配置] [试跑一次] [常驻运行]         │
│   日志：...                              │
└─────────────────────────────────────────┘
```

---

## 五、技术约束（务必遵守）

### 5.1 不要破坏现有 CLI

所有功能必须同时能通过命令行用。前端只是 `config.json` 的图形编辑器 + 命令的包装。
**不要**把逻辑写进前端——前端只做「读写配置 + 调子进程」。

### 5.2 调用后端的方式

```python
import subprocess, sys
# 检查配置
subprocess.run([sys.executable, "-m", "douyin_dm", "--check"],
               cwd=REPO_ROOT, capture_output=True, text=True)
# 列会话
subprocess.run([sys.executable, "-m", "douyin_dm", "--list-conversations"], ...)
# 试跑
subprocess.run([sys.executable, "-m", "douyin_dm", "--once"], ...)
# 常驻（要能随时停）
proc = subprocess.Popen([sys.executable, "-m", "douyin_dm", "--loop"], ...)
```

注意 `cwd` 必须是仓库根，且要设 `PYTHONPATH=src`（如果没 `pip install -e .`）。

### 5.3 配置读写

```python
from douyin_dm import config as C
cfg = C.load()           # 读
# 写：直接改 config.json（保持 JSON 格式，注意别丢未知字段）
```

**保存时要保留用户手工加的其他字段**——不要整份覆盖成只认识的字段。

### 5.4 安全

- 配置文件里有 **AstrBot token、webhook token**，界面要**掩码显示**
- `data/browser-profile/` 是抖音登录态，**等于用户的抖音账号**
- 如果做成 Web 服务，**必须只监听 127.0.0.1**，不要 `0.0.0.0`
- 加一个简单的访问口令（哪怕只是 URL 参数），防止同局域网别人乱点

### 5.5 不要做的事

- ❌ 不要把 Playwright 逻辑搬进前端
- ❌ 不要在界面上暴露 `headless=true` 而不加警告
- ❌ 不要允许用户把 `profile_dir` 指到仓库外又不同步说明（会导致登录态丢失）
- ❌ 不要在前端里存明文 token 到 localStorage

---

## 六、验收标准

做完后必须能过这几条：

1. 全新 clone → 前端启动 → 不配任何东西点「环境检查」→ 明确告诉用户缺什么
2. 点「登录」→ 弹出浏览器 → 扫码后前端显示「已登录」
3. 点「读取会话」→ 列出真实会话名 → 勾选后写进 config.json
4. 切到 webhook 模式 → 填地址 → 「测试发送」→ 目标端收到请求
5. 点「试跑一次」→ 有真实下载结果（或明确说「没有新内容」）
6. 改坏一个选择器 → 点「选择器自检」→ 明确指出哪个失效
7. 关掉前端 → 命令行 `python -m douyin_dm --check` 仍然正常

---

## 七、可以复用的东西

- `config.example.json` —— 所有配置项的完整示例（带中文注释）
- `README.md` —— 用户视角的说明，前端文案可以照抄
- `docs/WEBHOOK.md` —— 三种接收端示例
- `python -m douyin_dm --check` —— 已经会输出人话，前端直接展示它的输出即可

---

## 八、当前状态

- 后端：**完成**，56 个测试全过（含 8 个回归场景）
- 配置：**已全部外置**（包括选择器），前端能覆盖所有可调项
- 前端：**已完成**（`webui.py` + `public/` 页面与图标 + `scripts/` 启动脚本）
- 部署：支持 exe release，见 `README.md` 的「部署」章节与 `.github/workflows/release.yml`

有任何拿不准的地方，先读 `src/douyin_dm/config.py`（配置定义，有详细注释）
和 `README.md`（用户视角）。


---

## 九、补充：当前远程状态（2026-12-12 18:20）

- 远程已包含本交接包与全部选择器配置项（18 个文件）
- 与本地逐文件哈希比对一致（README 仅换行符差异，GitHub 自动规范化）
- 48 个测试全过

**注意**：GitHub 上最新 commit 可能不是一次性的（部分文件通过 API 单独提交）。
如果你要接手并继续开发，建议：

```bash
git clone https://github.com/IMFKGO/douyin-dm-relay.git
cd douyin-dm-relay
git log --oneline        # 确认历史
pip install -e ".[dev]"
pytest -q                # 应该 48 passed
```
