# xiaole-web：小乐 / yeemo 的 H5 演示前端

手机尺寸的网页版，用来看 Agent 的真实效果。它不是交付给用户的 App：正式 App 由移动端团队按 `app/schemas.py` 的契约用原生实现。

## 运行（Windows）

需要 Node.js 20 或 22 LTS。后端照常启动（APP_ENV 不能是 prod，否则设备模拟器的 /dev 接口不会注册）。

```powershell
# 终端 1：后端（仓库根目录）
.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --reload --env-file .env --port 8000

# 终端 2：前端
cd web
npm install          # 第一次运行才需要
npm run dev          # 打开 http://localhost:5173
```

- 电脑上看手机效果：Chrome 按 F12，再按 Ctrl+Shift+M，选 iPhone 14 Pro 之类的机型。宽屏时左边是手机，右边是设备模拟器。
- 用手机看：`npm run dev:lan`，手机连同一个 Wi-Fi，打开终端里显示的 `Network: http://192.168.x.x:5173`。第一次运行时 Windows 防火墙会弹窗，选“允许”。手机上点右下角的扳手打开设备模拟器。
- 后端不在本机 8000 端口时：`$env:XIAOLE_API="http://127.0.0.1:9000"; npm run dev`。

## 目录

| 文件 | 作用 |
|---|---|
| `src/api.ts` | 调后端：聊天（POST + 读 SSE 流）、确认卡片、通知流、设备模拟器接口 |
| `src/App.tsx` | 页面状态：对话、发送、确认、通知横幅、各种弹层 |
| `src/components/Messages.tsx` | 用户气泡、助手卡片（引用、确认、跳转） |
| `src/components/DevPanel.tsx` | 设备模拟器 + 演示设置 + 演示脚本 |
| `src/i18n.ts` | 两个品牌的文案（乐橙/小乐 中文，Imou Life/yeemo 英文） |
| `src/styles.css` | 全部样式 |

助手头像是原创的示意图，正式版换成设计给的切图。
