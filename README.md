# Brother DCP-T520W 微信小程序图片打印（UniApp Vue 3 + hanxi/cups-web 零后端方案）

本仓库采用「成熟开源打印网关（`hanxi/cups-web`，后端 0 行自研代码） + 极简 UniApp Vue 3 微信小程序单页」架构，专为 Brother DCP-T520W 局域网图片打印设计。

## 1. 为什么这样设计
- 微信小程序 `wx.createTCPSocket` 禁连 1024 以下端口，无法直连打印机的 IPP（631）或 LPD（515）端口。
- 直接复用开源的 `hanxi/cups-web`（CUPS 2.4 + OpenPrinting/goipp），原生提供 1180 端口与 `POST /api/print` 图片打印接口，并自动把 JPG/PNG 光栅化发送给 Brother DCP-T520W。
- 鉴权默认使用 `Authorization: Bearer <API_KEY>`，避免微信小程序不自动持久化 Cookie 的问题。

## 2. 三步在公司真机跑通

### 第一步：在局域网电脑启动开源打印服务
在仓库根目录执行：
```bash
docker compose up -d
```
浏览器打开 `http://<本机局域网IP>:1180`（默认管理员账号密码 `admin / admin`，首次登录后请按提示修改）。

### 第二步：添加 Brother DCP-T520W 并生成 API Key
- **主路径（推荐，避免 Windows Docker 桥接网络 mDNS 扫不到机器）**：在管理后台「驱动/打印机」手动添加网络打印机，填写 Brother DCP-T520W 的局域网 IPP 地址：
  `ipp://<打印机局域网IP>:631/ipp/print`
  驱动选择 `IPP Everywhere`（CUPS 自动完成 JPG/PNG 光栅化，无需额外安装专用 PPD）。
- 在 `cups-web` 后台「设置 / API 密钥」生成一个 Bearer API Key（通常以 `cw_` 开头）。

### 第三步：运行微信小程序并在手机测试
1. 进入 `uniapp-wxapp/` 目录安装依赖并编译微信小程序：
   ```bash
   cd uniapp-wxapp
   npm install
   npm run dev:mp-weixin
   ```
2. 打开「微信开发者工具」，导入编译输出目录 `uniapp-wxapp/dist/dev/mp-weixin`（也可直接用 HBuilderX 打开 `uniapp-wxapp/` 运行到微信开发者工具）。
3. 在微信开发者工具中填入测试号 AppID，点「预览」或「真机调试」，用手机微信扫码打开。
4. 手机与电脑、打印机连接同一局域网 Wi-Fi。真机预览重要提示：`urlCheck: false` 仅在开发者工具生效，手机预览时请点击小程序右上角「...」->「打开调试」（vConsole）以允许访问局域网 HTTP 地址；iOS 首次访问会弹窗请求「本地网络」权限，请点击允许。
5. 在小程序中输入 `http://<电脑局域网IP>:1180` 和 API Key，点击「连接并获取打印机列表」，选图后点击「立即打印图片」。

## 3. 本地自动化验真（含脏数据测试）
在仓库根目录运行：
```bash
python -X utf8 tests/verify_e2e.py
```
说明：该脚本启动本地模拟 `cups-web` API 服务，对前端接口契约、鉴权、图片上传与 7 类脏数据异常做端到端机检。此项通过仅代表代码与协议逻辑通过，真机出纸验收请在 Brother DCP-T520W 实体机上完成。
