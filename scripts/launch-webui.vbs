' 抖音私信转发器 —— 静默启动配置界面
' 双击不弹黑窗：先探测端口，没起就隐藏拉起服务，再打开带口令的链接。
'
' 兼容性要点（踩过的坑）：
'   1. 必须 CRLF 换行 —— LF 会让 VBScript 把多行当成一个字符串，
'      报"未结束的字符串常量"。
'   2. 含中文需 UTF-8 BOM —— 否则按 ANSI 读会乱码。
'   3. 不用续行符 _ —— 改用变量逐行拼接字符串，更稳。
Option Explicit

' ── 端口探测：能连上就认为服务在跑 ──
Function Probe(u)
  Dim h
  Probe = False
  On Error Resume Next
  Set h = CreateObject("MSXML2.XMLHTTP")
  h.Open "GET", u, False
  h.Send
  If Err.Number = 0 Then Probe = True
  Err.Clear
  On Error GoTo 0
End Function

Dim fso, shell, root, port, base, tokenFile, token, url, running, i, msg, pyCmd

Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

' 本脚本在 <仓库>/scripts/ 下，仓库根是上一级
root = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))
port = 8788
base = "http://127.0.0.1:" & port & "/"
tokenFile = root & "\data\.webui-token"

running = Probe(base)

If Not running Then
  shell.CurrentDirectory = root
  ' 给子进程设 PYTHONPATH=src（src 布局，没 pip install -e . 也能 -m 找到包）
  shell.Environment("PROCESS")("PYTHONPATH") = root & "\src"
  ' 0 = 隐藏窗口，False = 不等待
  pyCmd = "python -m douyin_dm.webui --port " & port
  shell.Run pyCmd, 0, False
  ' 等后端就绪，最多 10 秒
  For i = 1 To 20
    WScript.Sleep 500
    If Probe(base) Then
      running = True
      Exit For
    End If
  Next
End If

If Not running Then
  msg = "配置界面没能启动。" & vbCrLf & vbCrLf
  msg = msg & "请打开命令行，进到：" & vbCrLf & root & vbCrLf & vbCrLf
  msg = msg & "执行：python -m douyin_dm.webui" & vbCrLf
  msg = msg & "看报什么错。"
  MsgBox msg, 16, "抖音私信转发器"
  WScript.Quit 1
End If

' 读口令拼完整链接（口令持久化在 data\.webui-token）
token = ""
If fso.FileExists(tokenFile) Then
  Dim ts
  Set ts = fso.OpenTextFile(tokenFile, 1)
  If Not ts.AtEndOfStream Then token = Trim(ts.ReadAll)
  ts.Close
End If

If token <> "" Then
  url = base & "?t=" & token
Else
  url = base
End If

shell.Run url, 1, False
