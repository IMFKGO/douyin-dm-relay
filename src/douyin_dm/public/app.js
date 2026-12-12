/* 抖音私信转发器 · 配置界面
   只做三件事：读写配置、调后端接口、渲染状态。
   所有业务逻辑在 CLI 里，这里不重写任何一条。 */

(() => {
  'use strict';

  const TOKEN = new URLSearchParams(location.search).get('t') || '';
  const q = (s, r = document) => r.querySelector(s);
  const qa = (s, r = document) => Array.from(r.querySelectorAll(s));

  let CFG = null;          // 生效配置
  let DEFAULTS = null;     // 默认值
  let selectedConvs = [];  // 已选会话

  // ── 网络 ────────────────────────────────────────────────
  async function api(path, opts = {}) {
    const url = path + (path.includes('?') ? '&' : '?') + 't=' + encodeURIComponent(TOKEN);
    const init = { headers: { 'X-Token': TOKEN } };
    if (opts.body !== undefined) {
      init.method = 'POST';
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    const r = await fetch(url, init);
    let data = {};
    try { data = await r.json(); } catch { data = { ok: false, error: 'HTTP ' + r.status }; }
    if (!r.ok && data.error === undefined) data.error = 'HTTP ' + r.status;
    return data;
  }

  // ── toast ───────────────────────────────────────────────
  let toastTimer = 0;
  function toast(msg, kind = '') {
    const el = q('#toast');
    el.textContent = msg;
    el.className = 'show ' + kind;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.className = kind; }, 3200);
  }

  // ── 按钮忙碌态 ──────────────────────────────────────────
  async function busy(btn, fn) {
    if (!btn) return fn();
    const label = btn.textContent;
    btn.disabled = true;
    btn.textContent = '处理中…';
    try { return await fn(); }
    finally { btn.disabled = false; btn.textContent = label; }
  }

  // ── 输出结果块 ──────────────────────────────────────────
  function renderOut(box, r, title) {
    if (!box) return;
    const ok = r.ok;
    const text = [r.out, r.err].filter(Boolean).join('\n').trim();
    box.innerHTML = '';
    const note = document.createElement('div');
    note.className = 'note ' + (ok ? '' : 'bad');
    note.textContent = (title ? title + ' · ' : '') + (ok ? '成功' : (r.error || '失败'));
    box.appendChild(note);
    if (text) {
      const pre = document.createElement('div');
      pre.className = 'logbox';
      pre.textContent = text;
      box.appendChild(pre);
    }
  }

  // ── 渲染：环境 ──────────────────────────────────────────
  function renderEnv(e) {
    const box = q('#envBox');
    if (!box) return;
    const rows = [
      ['Python', e.python],
      ['Playwright', e.playwright],
      ['ffmpeg', e.ffmpeg],
    ];
    box.innerHTML = '';
    rows.forEach(([name, v]) => {
      const row = document.createElement('div');
      row.className = 'env-row';
      const dot = document.createElement('span');
      dot.className = 'dot ' + (v.ok ? 'ok' : 'bad');
      const nm = document.createElement('span');
      nm.className = 'name';
      nm.textContent = name;
      const dt = document.createElement('span');
      dt.className = 'detail';
      dt.textContent = v.detail || '';
      dt.title = v.detail || '';
      row.append(dot, nm, dt);
      box.appendChild(row);
    });
    // ffmpeg 提示同步到高级区
    const hint = q('#ffmpegHint');
    if (hint) {
      hint.textContent = e.ffmpeg.ok ? '已找到：' + e.ffmpeg.detail : '未找到 —— 会跳过转码直接发原文件';
      hint.className = 'hint' + (e.ffmpeg.ok ? '' : ' warn');
    }
  }

  // ── 渲染：登录态 ────────────────────────────────────────
  function renderLogin(l) {
    const dot = q('#loginDot'), nm = q('#loginName'), dt = q('#loginDetail');
    if (!dot) return;
    dot.className = 'dot ' + (l.logged_in ? 'ok' : '');
    nm.textContent = l.logged_in ? '已登录' : '未登录';
    dt.textContent = l.detail || '';
  }

  // ── 渲染：会话标签 ──────────────────────────────────────
  function renderTags() {
    const wrap = q('#convTags');
    const input = q('#convInput');
    qa('.tag', wrap).forEach(t => t.remove());
    selectedConvs.forEach((name, i) => {
      const tag = document.createElement('span');
      tag.className = 'tag';
      const txt = document.createElement('span');
      txt.textContent = name;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.textContent = '×';
      btn.title = '移除';
      btn.onclick = () => { selectedConvs.splice(i, 1); renderTags(); syncConvChecks(); };
      tag.append(txt, btn);
      wrap.insertBefore(tag, input);
    });
    // 会话列表勾选态同步
    qa('.conv-item').forEach(el => {
      el.classList.toggle('on', selectedConvs.includes(el.dataset.name));
    });
  }

  function syncConvChecks() { renderTags(); }

  function addConv(name) {
    name = String(name || '').trim();
    if (!name || selectedConvs.includes(name)) return;
    selectedConvs.push(name);
    renderTags();
  }

  // ── 渲染：输出模式 ──────────────────────────────────────
  function setMode(mode) {
    const prev = currentMode();
    // 切走前把当前模式的 url/token 暂存，切回来不丢
    if (prev && prev !== mode) stashModeFields(prev);
    qa('.mode').forEach(el => el.classList.toggle('on', el.dataset.mode === mode));
    q('#fieldsAstrbot').hidden = mode !== 'astrbot';
    q('#fieldsWebhook').hidden = mode !== 'webhook';
    restoreModeFields(mode);
  }

  // 两种模式共用 config.output 里的 webhook_url / webhook_token 两个键，
  // 但表单上是两套输入框 —— 切换时互相搬运，避免用户切模式丢内容。
  const MODE_STASH = { astrbot: { url: '', token: '' }, webhook: { url: '', token: '' } };
  let curMode = 'none';

  function inputsFor(mode) {
    return mode === 'astrbot'
      ? { url: q('#webhookUrl'), token: q('#webhookToken') }
      : { url: q('#webhookUrlW'), token: q('#webhookTokenW') };
  }

  function stashModeFields(mode) {
    if (mode === 'none') return;
    const f = inputsFor(mode);
    if (f.url) MODE_STASH[mode].url = f.url.value;
    if (f.token) MODE_STASH[mode].token = f.token.value;
  }

  function restoreModeFields(mode) {
    curMode = mode;
    if (mode === 'none') return;
    const f = inputsFor(mode);
    if (f.url && !f.url.value) f.url.value = MODE_STASH[mode].url || '';
    if (f.token && !f.token.value) f.token.value = MODE_STASH[mode].token || '';
  }

  function currentMode() { return curMode; }

  function activeUrlToken() {
    const m = curMode;
    if (m === 'none') return { url: '', token: '' };
    const f = inputsFor(m);
    return { url: f.url ? f.url.value.trim() : '', token: f.token ? f.token.value.trim() : '' };
  }

  // ── 填表 ────────────────────────────────────────────────
  function fill(cfg) {
    CFG = cfg;
    const d = cfg.douyin || {};
    const s = cfg.selectors || {};
    const b = cfg.behavior || {};
    const o = cfg.output || {};
    const l = cfg.learn || {};

    selectedConvs = Array.isArray(d.conversations) ? d.conversations.slice() : [];
    renderTags();

    q('#profileDir').value = d.profile_dir || '';
    q('#outDir').value = d.out_dir || '';

    q('#selMsgItem').value = s.msg_item || '';
    q('#selVideoDesc').value = s.video_desc || '';
    q('#selConversation').value = s.conversation || '';
    q('#selCloseBtn').value = s.close_btn || '';
    q('#uiTextMessage').value = s.ui_text_message || '';
    q('#fbX').value = s.fallback_click_x ?? '';
    q('#fbY').value = s.fallback_click_y ?? '';

    q('#maxPerFetch').value = b.max_per_fetch ?? 3;
    q('#scanLimit').value = b.scan_limit ?? 12;
    q('#videoHeight').value = String(b.video_height ?? 720);
    q('#cacheMax').value = b.cache_max_mb ?? 500;
    q('#dedupe').value = b.dedupe_window ?? 0;
    q('#headless').checked = false;

    q('#ffmpegPath').value = cfg.ffmpeg || '';

    setMode(o.mode || 'none');
    q('#astrbotGroup').value = o.astrbot_group_id || '';
    // 两种模式各自填一份（配置里只有一组 url/token，两个框都填上）
    q('#webhookUrl').value = o.webhook_url || '';
    q('#webhookToken').value = o.webhook_token || '';
    q('#webhookUrlW').value = o.webhook_url || '';
    q('#webhookTokenW').value = o.webhook_token || '';

    q('#debug').checked = !!cfg.debug;
    q('#learnEnabled').checked = !!l.enabled;
  }

  // ── 收集表单 → 配置 patch ───────────────────────────────
  function collect() {
    const num = (sel, dflt) => {
      const v = parseInt(q(sel).value, 10);
      return Number.isFinite(v) ? v : dflt;
    };
    const ut = activeUrlToken();
    return {
      douyin: {
        conversations: selectedConvs.slice(),
        out_dir: q('#outDir').value.trim(),
      },
      selectors: {
        msg_item: q('#selMsgItem').value.trim(),
        video_desc: q('#selVideoDesc').value.trim(),
        conversation: q('#selConversation').value.trim(),
        close_btn: q('#selCloseBtn').value.trim(),
        ui_text_message: q('#uiTextMessage').value.trim(),
        fallback_click_x: num('#fbX', 640),
        fallback_click_y: num('#fbY', 450),
      },
      behavior: {
        max_per_fetch: num('#maxPerFetch', 3),
        scan_limit: num('#scanLimit', 12),
        video_height: num('#videoHeight', 720),
        cache_max_mb: num('#cacheMax', 500),
        dedupe_window: num('#dedupe', 0),
        headless: false,
      },
      ffmpeg: q('#ffmpegPath').value.trim(),
      output: {
        mode: curMode,
        astrbot_group_id: q('#astrbotGroup').value.trim(),
        webhook_url: ut.url,
        webhook_token: ut.token,
      },
      learn: { enabled: q('#learnEnabled').checked },
      debug: q('#debug').checked,
    };
  }

  // ── 渲染：配置摘要 ──────────────────────────────────────
  function renderSummary(cfg) {
    const box = q('#summaryBox');
    if (!box) return;
    const d = cfg.douyin || {};
    const b = cfg.behavior || {};
    const o = cfg.output || {};
    const convs = Array.isArray(d.conversations) ? d.conversations : [];
    const modeLabel = { none: '只下载', astrbot: '转发 QQ', webhook: 'Webhook' }[o.mode] || o.mode;

    const rows = [
      ['会话', convs.length ? convs.join('、') : '未选择'],
      ['输出', modeLabel + (o.mode === 'astrbot' && o.astrbot_group_id ? ' · 群 ' + o.astrbot_group_id : '')],
      ['每轮', (b.max_per_fetch ?? 3) + ' 条 · 扫 ' + (b.scan_limit ?? 12) + ' 个气泡'],
      ['转码', (b.video_height ? b.video_height + 'p' : '不转码')],
    ];
    box.innerHTML = '';
    rows.forEach(([k, v]) => {
      const row = document.createElement('div');
      row.className = 'sum-row';
      const kk = document.createElement('span');
      kk.className = 'sum-k';
      kk.textContent = k;
      const vv = document.createElement('span');
      vv.className = 'sum-v';
      vv.textContent = v;
      vv.title = v;
      row.append(kk, vv);
      box.appendChild(row);
    });
  }

  // ── 渲染：运行状态 ──────────────────────────────────────
  function renderStatus(st) {
    // 顶部运行指示
    const dot = q('#runDot'), txt = q('#runText');
    if (st.running) {
      dot.className = 'dot ok live';
      const m = Math.floor(st.uptime / 60);
      txt.textContent = '常驻中 · ' + (m > 0 ? m + ' 分钟' : st.uptime + ' 秒');
    } else {
      dot.className = 'dot';
      txt.textContent = '未运行';
    }
    q('#btnLoop').hidden = !!st.running;
    q('#btnStop').hidden = !st.running;

    // 待发队列
    const qb = q('#queueBox');
    if (qb) {
      qb.innerHTML = '';
      if (!st.pending || !st.pending.length) {
        qb.innerHTML = '<span class="hint">队列为空</span>';
      } else {
        st.pending.slice(0, 8).forEach(it => {
          const row = document.createElement('div');
          row.className = 'queue-item';
          const p = document.createElement('span');
          p.className = 'path mono';
          p.textContent = String(it.path || (it.paths && it.paths[0]) || it.hash || '未知');
          p.title = p.textContent;
          const t = document.createElement('span');
          t.className = 'tries';
          t.textContent = (it.tries || it.attempts || 0) + ' 次';
          row.append(p, t);
          qb.appendChild(row);
        });
        if (st.pending.length > 8) {
          const more = document.createElement('span');
          more.className = 'hint';
          more.textContent = '还有 ' + (st.pending.length - 8) + ' 条…';
          qb.appendChild(more);
        }
      }
    }

    // 下载列表
    const db = q('#dlBox');
    if (db) {
      db.innerHTML = '';
      if (!st.downloads || !st.downloads.length) {
        db.innerHTML = '<span class="hint">暂无文件</span>';
      } else {
        st.downloads.slice(0, 6).forEach(f => {
          const row = document.createElement('div');
          row.className = 'queue-item';
          const nm = document.createElement('span');
          nm.className = 'path mono';
          nm.textContent = f.name;
          nm.title = f.name;
          const sz = document.createElement('span');
          sz.className = 'tries';
          sz.style.color = 'var(--fg-3)';
          sz.textContent = (f.size / 1048576).toFixed(1) + ' MB';
          row.append(nm, sz);
          db.appendChild(row);
        });
      }
    }

    // 日志
    const lb = q('#logBox');
    if (lb) {
      const atBottom = lb.scrollHeight - lb.scrollTop - lb.clientHeight < 40;
      lb.textContent = (st.logs || []).join('\n');
      if (atBottom) lb.scrollTop = lb.scrollHeight;
    }
  }

  // ── 加载 ────────────────────────────────────────────────
  async function loadConfig() {
    const r = await api('/api/config');
    if (!r.ok) { toast(r.error || '读取配置失败', 'bad'); return; }
    DEFAULTS = r.defaults;
    fill(r.config);
    renderSummary(r.config);
  }

  async function loadEnv() {
    const r = await api('/api/env');
    if (r.ok) renderEnv(r);
  }

  async function loadLogin() {
    const r = await api('/api/login-state');
    if (r.ok) renderLogin(r);
  }

  async function loadStatus() {
    const r = await api('/api/status');
    if (r.ok) renderStatus(r);
  }

  // ── 事件绑定 ────────────────────────────────────────────
  function bind() {
    q('#btnEnv').onclick = e => busy(e.currentTarget, loadEnv);

    q('#btnCheck').onclick = e => busy(e.currentTarget, async () => {
      const r = await api('/api/check');
      renderOut(q('#checkOut'), r, '配置检查');
    });

    q('#btnLogin').onclick = e => busy(e.currentTarget, async () => {
      toast('已打开浏览器，请扫码后回来');
      const r = await api('/api/login', { body: {} });
      renderLogin(r.login || {});
      if (r.ok) toast('登录完成', 'ok');
      else toast(r.error || '登录未完成，看下方输出', 'bad');
      renderOut(q('#checkOut'), r, '登录');
    });

    q('#btnListConv').onclick = e => busy(e.currentTarget, async () => {
      const r = await api('/api/list-conversations');
      const box = q('#convList');
      box.innerHTML = '';
      const names = r.names || [];
      if (!names.length) {
        box.innerHTML = '<span class="hint">没读到会话。先确认已登录，再点一次。</span>';
        if (r.out || r.err) renderOut(q('#checkOut'), r, '读取会话');
        return;
      }
      names.forEach(nm => {
        const el = document.createElement('div');
        el.className = 'conv-item' + (selectedConvs.includes(nm) ? ' on' : '');
        el.dataset.name = nm;
        const box2 = document.createElement('span');
        box2.className = 'box';
        box2.innerHTML = '<svg width="9" height="9" viewBox="0 0 12 12" fill="none"><path d="M2 6.2 4.6 8.8 10 3.4" stroke="#17120d" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
        const label = document.createElement('span');
        label.className = 'nm';
        label.textContent = nm;
        label.title = nm;
        el.append(box2, label);
        el.onclick = () => {
          if (selectedConvs.includes(nm)) selectedConvs = selectedConvs.filter(x => x !== nm);
          else selectedConvs.push(nm);
          renderTags();
        };
        box.appendChild(el);
      });
      toast('读到 ' + names.length + ' 个会话', 'ok');
    });

    // 标签输入
    const ci = q('#convInput');
    ci.onkeydown = ev => {
      if (ev.key === 'Enter' || ev.key === ',') {
        ev.preventDefault();
        addConv(ci.value);
        ci.value = '';
      } else if (ev.key === 'Backspace' && !ci.value && selectedConvs.length) {
        selectedConvs.pop();
        renderTags();
      }
    };

    // 输出模式
    qa('.mode').forEach(el => {
      el.onclick = () => setMode(el.dataset.mode);
    });

    q('#btnTest').onclick = e => busy(e.currentTarget, async () => {
      const mode = curMode;
      const ut = activeUrlToken();
      const body = {
        mode,
        url: ut.url,
        token: ut.token,
        group_id: q('#astrbotGroup').value.trim(),
      };
      if (mode === 'none') { toast('只下载模式不发消息', 'bad'); return; }
      if (mode === 'astrbot' && !body.group_id) { toast('请先填目标群号', 'bad'); return; }
      if (!body.url) { toast('请先填接收地址', 'bad'); return; }
      const r = await api('/api/test-webhook', { body });
      renderOut(q('#testOut'), {
        ok: r.ok,
        out: r.ok ? ('HTTP ' + r.status + '\n' + (r.body || '')) : '',
        err: r.ok ? '' : (r.error || ''),
      }, '测试发送');
      toast(r.ok ? '目标端已响应' : '发送失败', r.ok ? 'ok' : 'bad');
    });

    q('#btnResetSel').onclick = e => busy(e.currentTarget, async () => {
      const r = await api('/api/reset', { body: {} });
      if (r.ok) { fill(r.config); toast('选择器已恢复默认', 'ok'); }
      else toast(r.error || '恢复失败', 'bad');
    });

    q('#btnDetectFfmpeg').onclick = e => busy(e.currentTarget, async () => {
      const r = await api('/api/env');
      if (r.ok) {
        renderEnv(r);
        if (r.ffmpeg.ok) {
          q('#ffmpegPath').value = '';
          toast('已找到：' + r.ffmpeg.detail, 'ok');
        } else toast('PATH 里没找到 ffmpeg', 'bad');
      }
    });

    q('#btnOpenProfile').onclick = e => busy(e.currentTarget, async () => {
      const r = await api('/api/open-dir', { body: { which: 'profile' } });
      toast(r.ok ? '已打开目录' : (r.error || '打开失败'), r.ok ? 'ok' : 'bad');
    });

    q('#btnOpenOut').onclick = e => busy(e.currentTarget, async () => {
      const r = await api('/api/open-dir', { body: { which: 'out' } });
      toast(r.ok ? '已打开目录' : (r.error || '打开失败'), r.ok ? 'ok' : 'bad');
    });

    q('#btnSave').onclick = e => busy(e.currentTarget, async () => {
      const r = await api('/api/config', { body: { config: collect() } });
      if (r.ok) { CFG = r.config; renderSummary(r.config); toast('配置已保存到 config.json', 'ok'); }
      else toast(r.error || '保存失败', 'bad');
    });

    q('#btnOnce').onclick = e => busy(e.currentTarget, async () => {
      const save = await api('/api/config', { body: { config: collect() } });
      if (!save.ok) { toast('先保存配置失败：' + (save.error || ''), 'bad'); return; }
      toast('正在跑一次，可能要几十秒…');
      const r = await api('/api/once', { body: {} });
      renderOut(q('#runOut'), r, '试跑');
      toast(r.ok ? '试跑完成' : '试跑失败', r.ok ? 'ok' : 'bad');
      loadStatus();
    });

    q('#btnLoop').onclick = e => busy(e.currentTarget, async () => {
      const save = await api('/api/config', { body: { config: collect() } });
      if (!save.ok) { toast('先保存配置失败：' + (save.error || ''), 'bad'); return; }
      const r = await api('/api/loop', { body: { action: 'start', interval: 300 } });
      toast(r.ok ? '常驻已启动' : (r.error || '启动失败'), r.ok ? 'ok' : 'bad');
      loadStatus();
    });

    q('#btnStop').onclick = e => busy(e.currentTarget, async () => {
      const r = await api('/api/loop', { body: { action: 'stop' } });
      toast(r.ok ? '已停止' : (r.error || '停止失败'), r.ok ? 'ok' : 'bad');
      loadStatus();
    });
  }

  // ── 启动 ────────────────────────────────────────────────
  async function boot() {
    if (!TOKEN) {
      document.body.innerHTML =
        '<div style="padding:60px 24px;font-family:system-ui;color:#ece6df;background:#12100e;min-height:100vh">' +
        '<h2 style="font-weight:600">缺少访问口令</h2>' +
        '<p style="color:#b8ada1;line-height:1.7">请从启动时终端里打印的完整链接进入（带 <code>?t=</code> 参数）。</p>' +
        '</div>';
      return;
    }
    bind();
    await Promise.all([loadConfig(), loadEnv(), loadLogin()]);
    await loadStatus();
    setInterval(loadStatus, 4000);
    setInterval(loadLogin, 15000);
  }

  boot();
})();
