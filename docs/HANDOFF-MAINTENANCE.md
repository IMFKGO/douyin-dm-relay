# 交接包 B：如何维护「抖音私信转发器」

> 给**接手维护的 AI/开发者**看。这份文档不教你怎么用，只讲：为什么这么设计、
> 哪里最容易坏、坏了怎么修、别踩哪些坑。

---

## 一、这个项目从哪来的

它不是一个"设计出来"的项目，是**从一条跑了几个月的生产链路里剥出来的**。

原链路在 `astrbot_plugin_dsh_bridge` 里，配合一个 1571 行的 `douyin_dm.py` 自用脚本。
剥离时做了三件事：

1. 把写死的 10 个绝对路径 / 私人会话名 / 群号全部外置成配置
2. 把「取件」和「发送」拆开（原来耦合在插件里，只能发 AstrBot）
3. 补测试（原来 0 测试）

**所以代码里那些奇怪的写法，绝大多数不是为了优雅，是为了修某个真实故障。**
注释里带日期的（如 `2026-11-12 审计`）都是真实事故的记录，**删之前先看懂它在防什么**。

---

## 二、架构

```
cli.py        命令行入口，解析参数 → 调下面
  ↓
pipeline.py   主流程：扫描 → 判定 → 下载 → 去重 → 返回可发项
  ↓
fetch.py      浏览器交互（打开会话、点气泡、读弹窗）+ 去重状态 + 下载转码
  ↓
output.py     发送（astrbot / webhook / none）+ pending 重试队列
config.py     配置加载（所有路径相对仓库根）
log.py        日志
```

**关键分层原则**：
- `pipeline` **不碰发送**，只返回 items。这样换输出端不用改流程
- `fetch` **不碰去重策略**，只提供原子操作（load/save/判断）
- `config` **不含业务逻辑**，只做读取+校验

---

## 三、五个最容易坏的地方（按发生概率排序）

### 3.1 抖音前端改版 → 选择器全失效

**症状**：`--probe` 返回「前几条点开都没拿到可发内容」，或者根本进不去会话。

**原因**：抖音改了 DOM 结构，`data-e2e` 属性变了。

**怎么修**：
1. 用 `--login` 打开浏览器（窗口在屏幕外 -2400,-2400，先改 `headless=false` 并临时把窗口位置改回屏幕内）
2. F12 找到新的消息气泡元素，看它的 `data-e2e`
3. 改 `config.json` 的 `selectors.msg_item` 等
4. **不用改代码** —— 这就是为什么选择器要外置

**注意**：`msg_item`、`video_desc`、`conversation`、`close_btn`、`ui_text_message`
这五个都要检查，改版往往是一起变的。

### 3.2 登录态过期

**症状**：`--probe` 报「打不开私信会话（登录态失效/页面慢）」

**怎么修**：重新 `--login` 扫码。这是正常现象，一般几周到几个月过期一次。

**为什么不能自动续**：抖音没有可靠的静默续期接口，硬做只会触发风控。

### 3.3 风控 / 验证码

**症状**：`open_chat` 返回 False，日志里有「遇到验证码」

**原因**：取件太频繁，或者同一 IP 多个账号。

**怎么修**：
- 检查 `--loop` 的间隔（默认 300 秒，别调太小）
- **注意**：上游调度层有 600-900 秒随机间隔，但本仓库的 `cmd_loop` 只有固定
  `time.sleep(max(30, interval))`，没有随机抖动、没有指数退避。风控严重时
  建议手动把 `--interval` 调大，别指望代码自动避让。
- 真被风控了只能人工过验证：临时把 `headless` 设 false，把窗口挪回屏幕

**代码位置**：`fetch.open_chat` 里有 `if "验证码" in page.title()` 的判断，
**这个判断依赖抖音的中文文案**。如果抖音改成英文/其他形式，这里会漏判。

### 3.4 重复发送（历史上最顽固的问题）

这个问题被修了至少四次，涉及**四个独立机制**，缺一个就会重发：

| 机制 | 代码位置 | 防什么 |
|---|---|---|
| `modal_id` 去重 | `seen.json` / `load_seen` | 同一个作品 ID 重复处理 |
| **内容哈希去重** | `sent-hash.json` / `load_hashes` | 弹窗自动连播改写 modal_id，导致同一视频拿到不同 ID |
| **`pause_autoplay`** | `fetch.pause_autoplay` | 连播改写 URL（这是哈希去重要防的上游） |
| **气泡指纹增量** | `bubble_is_increment` | 抖音对未读私信反复提醒 → 通知签名变 → 反复取件 → 24h 窗外老内容重发 |

**改动任何一处都要跑 `tests/test_core.py::TestDedupe` 和 `TestBubbleIncrement`。**

**特别注意** `dedupe_window = 0` 的语义：**0 不是"关闭去重"，是"永不重发"**。
`dup_hit()` 里 `if window <= 0: return True` —— 这个反直觉，改动前想清楚。

### 3.5 监听器泄漏

**症状**：跑多轮后内存涨、日志重复、同一个回调被调用多次。

**原因**：`page.on("response", fn)` 注册后必须用**同一个 fn 对象** `remove_listener`。
曾经写过 `page.remove_listener("response", _on_detail_factory({}))` —— 
新建了一个 factory 对象，**根本删不掉**。

**正确写法**（`pipeline.fetch_new`）：
```python
on_detail = _on_detail_factory(detail_map)
page.on("response", on_detail)
...
page.remove_listener("response", on_detail)   # 同一个对象
```

---

## 四、设计决策与理由（别轻易推翻）

### 4.1 为什么用 Playwright 而不是逆向 API

抖音的私信分享链接需要 Fresh cookies，直接请求 403。
`yt-dlp` 的 Douyin extractor 在 2026-11 已失效。

用真浏览器登录、真点开卡片，**拿到的就是页面上真实播放的内容**——
只要用户能在浏览器里看到，工具就能取到。这是用速度换稳定性。

### 4.2 为什么必须 headless=False

实测：`headless=True` 会被抖音识别并弹验证码中间页。
所以用**有窗口模式 + 窗口移到屏幕外** `(-2400, -2400)`。

**这个窗口是真的会出现的**，只是位置在屏幕外。如果用户报"屏幕闪了一下"就是这个。

### 4.3 为什么排序按 y 坐标而不是作品 ID

雪花 ID 是**发布时间**，不是**分享时间**。
用户今天转发一个 2023 年的老视频，它的 ID 很小 —— 按 ID 排序会把它当"旧内容"漏掉。

聊天里的 **y 坐标**（越大越靠下）才反映"什么时候分享的"。

**坑**：Playwright 的 `bounding_box()` 返回的键是 `y` 不是 `top`。
历史上写成 `bb.get("top")` 导致恒为 0，排序从未生效过。

### 4.4 为什么首次扫描不发存量

`pipeline.fetch_new` 里：
```python
if not cfg.chat_state_file.exists():
    save_chat_state(...)
    return {"ok": True, "skip": "首次建立气泡基线", ...}
```

否则用户第一次运行，会把聊天记录里所有历史分享一次性全刷出去。

### 4.5 为什么失败的不写 seen

```python
all_keys = {c["key"]: ... for c in fresh if str(c["key"]) not in failed}
```

下载/转码失败的**不写 seen**，这样下次通知进来还能重试。
如果写了，等于 24h 拉黑 + 通知被清 → 内容静默丢失。

---

## 五、测试

```bash
pip install -e ".[dev]"
pytest -q          # 56 个，1 秒内跑完
```

**测试不依赖浏览器和网络** —— 用假 page 对象走真实代码路径
（`tests/test_pipeline.py::FakePage`）。
`tests/test_regressions.py` 是 2026-12-12 审阅后补的 8 个回归场景，
每组都做过变异测试确认会变红。

### 5.1 改了代码怎么验证测试还有效

**做变异测试**：故意破坏一个功能，看测试会不会红。

```bash
# 例：把气泡增量判断改成恒 True
sed -i 's/return int(cur.get(str(key), 0)) > int(prev.get(str(key), 0))/return True/' \
    src/douyin_dm/fetch.py
pytest -q          # 应该看到 TestBubbleIncrement 相关测试变红
git checkout src/douyin_dm/fetch.py
```

**测试不红 = 测试没在测东西**。我做过这个检查，当前测试是有效的。

### 5.2 加新功能时

必须同时：
1. 加配置项（`config.py` + `config.example.json` + 前端交接包里的表格）
2. 加测试
3. 更新 README 的「已知的坑」（如果新功能有坑）

---

## 六、常见维护任务

### 6.1 抖音改版了（最常见）

按 3.1 的步骤改选择器。**如果选择器改完还是不行**，说明结构变化更大，
需要读 `fetch.modal_info` 里的 JS 探针逻辑（那段注释很长，解释了为什么用"最靠下的 desc"）。

### 6.2 要支持新平台（微信/Telegram）

在 `output.py` 里加一个 `_send_xxx` 函数，在 `send_item` 里加分支。
`config.output_mode` 的校验也要同步（`config.validate`）。

**不要**改 `pipeline` —— 它只负责产出 items。

### 6.3 要支持新的内容类型（比如直播回放）

改 `pipeline.fetch_new` 里的 `kind` 判定逻辑（搜 `is_album`）。
`_materialize` 也要加对应分支。

### 6.4 发送失败率变高

先看 `data/downloads/pending.json` 里的 `lastError`。
- `http 401/403` → token 错了
- `Connection refused` → 接收端没起
- `napcat_offline`（如果走 astrbot）→ QQ 掉线

`flush_pending` 每次 `--once` 都会先跑一次。

---

## 七、不要做的事

- ❌ **不要删注释里的日期记录**（`2026-11-12 审计` 那种）—— 那是故障档案
- ❌ **不要把 `dedupe_window=0` 理解成"关闭去重"** —— 是"永不重发"
- ❌ **不要在 `pipeline` 里调发送** —— 破坏分层
- ❌ **不要用 `page.remove_listener` 传新对象** —— 删不掉
- ❌ **不要为了"简洁"合并 `seen` 和 `sent-hash`** —— 它们防的是不同场景
- ❌ **不要动 `pause_autoplay`** —— 它是去重链的第一环

---

## 八、当前状态（2026-12-12）

| 项 | 状态 |
|---|---|
| 后端 | 完成，56 测试全过（48 原有 + 8 回归） |
| 配置 | 全部外置（含选择器），无硬编码路径 |
| 文档 | README / WEBHOOK / 两份交接包 / RELEASE-NOTES |
| 前端 | 完成（`webui.py` + `public/` + 启动脚本与图标） |
| 部署 | exe release 工作流（`.github/workflows/release.yml`） |
| 已知遗留 | `--loop` 的间隔是固定值，没有指数退避；风控严重时建议手动调大 |

---

## 九、上游参考

原始实现（自用脚本，1571 行）在：
`D:/DSH/DSH/ops/douyin_dm.py`（如果还在）

里面的注释比开源版更详细（因为不用考虑"给别人看"），
**遇到看不懂的逻辑可以去那里找原始上下文**。

事件驱动的调度层（不在本仓库）在：
`D:/AstrBot/data/plugins/astrbot_plugin_dsh_bridge/main.py`
搜 `_douyin_dm_fetch` —— 那是"手机收到通知 → 触发取件"的完整实现。
本仓库是"主动轮询"版本（`--loop`），**两者触发方式不同，别混淆**。


---

## 十、补充：提交历史说明（2026-12-12）

远程仓库的部分文件是**通过 GitHub Contents API 逐个提交**的（因为本机 git push
走代理持续 502）。这导致：

- `git log` 里可能有若干 `add: xxx` 的零散 commit
- 但**文件内容与本地完全一致**（逐文件 SHA1 比对验证过）

如果你要整理历史：

```bash
# 方式一：保持现状（推荐，不影响使用）
# 方式二：squash 成一条（会改写历史，需要 force push）
git reset --soft $(git rev-list --max-parents=0 HEAD)
git commit -m "feat: 抖音私信转发器 v1.0.0"
git push --force origin main
```

**force push 前确认没有别人在协作。**

---

## 十一、维护记录：2026-12-12 审阅与修复

交接审阅发现 5 个会导致**静默丢内容**的缺陷，均先补回归测试（变红）再修，
并做了 5 组变异测试确认测试有效。改动的理由写在代码注释里，别当"简洁化"删掉：

| 缺陷 | 修法 |
|---|---|
| `--probe` 推进气泡基线，吃掉下轮内容 | probe 分支只读，不写 `chat_state` |
| 积压被写进 `seen` 永久不补发 | `seen` 与 `counts` 只推进「本轮真正处理完」的 key |
| 扫描窗口从 DOM 头部取（最旧） | 改为从尾部取 `scan_limit` 个 |
| `open_chat` 写死 `MSG_SELECTOR` | 改用 `cfg.sel_msg_item` |
| pending 达上限永久堆积 | 移出队列并归档到 `abandoned.json` |

另外补的小修：下载文件名加毫秒后缀，避免同秒连续取件撞名覆盖。

**去重的分层没动**：`seen`（modal_id）/ `sent-hash`（内容哈希）/
`pause_autoplay` / 气泡指纹增量，四层各自防的场景不同，本次改动只调整了
「哪些 key 算已处理」的记账口径。**再改这块前先跑 `tests/test_regressions.py`。**

### exe release 注意事项

冻结后 `__file__` 指向临时解包目录，所以 `config._detect_root()` 用
`sys.executable` 所在目录当运行根，静态资源另由 `resource_dir()` 从 `_MEIPASS` 取。
`webui.cli_argv()` 在冻结时改用 `--cli` 分发（`-m douyin_dm` 在 exe 里不成立）。
Chromium 是外部二进制，首次运行靠 `--install-browser` 下载一次。
动了这几处，务必验证 exe 里「试跑一次 / 常驻运行」两个按钮仍能调起 CLI。

### CI 真构建结果（2026-12-12 夜）

`v1.0.1` 的 release workflow 已实机跑通：Windows runner 上依赖安装、56 测试、
PyInstaller 打包、zip 打包、上传 release 全部成功。产物
`douyin-dm-relay.exe`（51.4MB）与 `douyin-dm-relay-win64.zip`（51MB）。

**两个打包坑（都是真构建才暴露的，别再踩）**：

1. **`SPECPATH` 是 spec 所在的目录**，不是 spec 文件路径。spec 里写成
   `Path(SPECPATH).parent.parent` 会多退一级，CI 上报
   `script 'D:\a\douyin-dm-relay\scripts\freeze_entry.py' not found`。
   正确是 `.parent`。本地静态校验时把"spec 文件路径"和"SPECPATH 变量"搞混过，
   所以**静态校验过了不等于打包能过**。
2. **exe 文件名必须用 ASCII**。中文名上传 GitHub Release 后 asset 的 `name` 会变成
   `default.exe`（`label` 才是中文），单独下载 exe 的用户拿到的名字与
   `install-browser.bat` 里写死的文件名对不上。统一成 `douyin-dm-relay.exe`。

**远程同步方式**：本机 `git push` / `git fetch` 的大包传输会被代理掐（间歇 502），
`git ls-remote` 小包正常。改动通过 GitHub Git Data API 一次 commit 同步
（`POST git/trees` 不带 base_tree → `git/commits` → `PATCH git/refs/heads/main`），
不改写已有历史。验证远程与工作区一致要用 `git hash-object --no-filters`
（本机 `core.autocrlf=true`，默认的 `git hash-object` 算的是 LF 版，会误报差异）。
