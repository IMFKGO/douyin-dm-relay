# Webhook 接收端怎么写

`output.mode = "webhook"` 时，本工具会 POST 一个 JSON 到你的地址。

## 请求格式

```
POST {你的 webhook_url}
Content-Type: application/json
Authorization: Bearer {webhook_token}     ← 配了 token 才有

{
  "kind": "video" | "album",
  "title": "视频或图集的标题（已清洗掉 #标签）",
  "files": ["D:/绝对路径/xxx.mp4", "..."],
  "source": "douyin-dm-relay"
}
```

- `kind = "video"`：`files` 只有 1 个 mp4
- `kind = "album"`：`files` 是 1-9 个图片（jpg/png/gif），按原顺序
- `files` 是**本地绝对路径**，接收端必须和本工具在同一台机器（或能访问同一个盘）

**返回 2xx 表示成功**。非 2xx 会被记为发送失败，进 pending 队列重试（最多 `max_send_attempts` 次）。

---

## 示例 1：Python + Flask，转发到 Telegram

```python
from flask import Flask, request
import requests

app = Flask(__name__)
BOT_TOKEN = "你的 telegram bot token"
CHAT_ID = "你的 chat id"

@app.post("/relay")
def relay():
    d = request.get_json(force=True)
    kind = d.get("kind")
    title = d.get("title") or ""
    files = d.get("files") or []

    if kind == "video":
        with open(files[0], "rb") as fh:
            requests.post(
                f"https://api.telegram.org/bot{BOT_TOKEN}/sendVideo",
                data={"chat_id": CHAT_ID, "caption": title},
                files={"video": fh}, timeout=120)
    else:
        for p in files:
            with open(p, "rb") as fh:
                requests.post(
                    f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto",
                    data={"chat_id": CHAT_ID, "caption": title},
                    files={"photo": fh}, timeout=120)
    return {"ok": True}

if __name__ == "__main__":
    app.run(port=8080)
```

---

## 示例 2：Node.js + Express，转发到 OneBot（QQ）

```js
import express from "express";
import fs from "fs";
import path from "path";

const app = express();
app.use(express.json());
const ONEBOT = "http://127.0.0.1:3000";   // 你的 OneBot 实现地址
const GROUP = 123456789;

app.post("/relay", async (req, res) => {
  const { kind, title, files } = req.body;

  if (kind === "video") {
    await fetch(`${ONEBOT}/send_group_msg`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        group_id: GROUP,
        message: [
          { type: "text", data: { text: title + "\n" } },
          { type: "video", data: { file: "file://" + files[0] } },
        ],
      }),
    });
  } else {
    for (const f of files) {
      await fetch(`${ONEBOT}/send_group_msg`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          group_id: GROUP,
          message: [{ type: "image", data: { file: "file://" + f } }],
        }),
      });
    }
  }
  res.json({ ok: true });
});

app.listen(8080);
```

---

## 示例 3：企业微信群机器人

企业微信机器人只接受图片 base64 和文本，视频不支持。图片可以这样转：

```python
import base64, requests
from flask import Flask, request

app = Flask(__name__)
HOOK = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxx"

@app.post("/relay")
def relay():
    d = request.get_json(force=True)
    title = d.get("title") or ""
    if title:
        requests.post(HOOK, json={"msgtype": "text",
                                  "text": {"content": title}}, timeout=30)
    for p in (d.get("files") or []):
        if not p.lower().endswith((".jpg", ".jpeg", ".png")):
            continue
        b64 = base64.b64encode(open(p, "rb").read()).decode()
        requests.post(HOOK, json={
            "msgtype": "image",
            "image": {"base64": b64, "md5": ""}}, timeout=60)
    return {"ok": True}
```

---

## 调试建议

1. 先把 `output.mode` 设成 `none`，跑 `--once`，确认 `data/downloads/` 里有文件
2. 再把 `mode` 改成 `webhook`，用 `curl` 或 Postman 手动 POST 一次你的事件
3. 接收端通了再接真实流程

发送失败的条目会进 `data/downloads/pending.json`，可以手动看内容，或跑 `--retry-pending` 重试。
