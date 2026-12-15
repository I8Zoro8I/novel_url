# 安装与运行

## Windows 10 / 11 x64

1. 将 Shijuan-Windows-x64.zip 全部解压到有写入权限的目录，例如 D:\Shijuan。请勿在压缩包预览窗口里双击运行。
2. 双击 start.cmd。1.1.5 便携版内置 Python 3.12、解析依赖和 Playwright，启动阅读无需联网。动态页面和人工验证需要本机 Edge。
3. 默认浏览器会打开本机书架。若未弹出，打开 http://127.0.0.1:8765/ ，进入「设置」，输入启动窗口内的连接码。自动打开时连接码只在地址片段内传递，页面加载后会清理地址栏。
4. 保留控制台窗口。按 Ctrl+C 可正常停止。下载中终止后，下次启动会重新检查未完成任务。
5. 发布包内不含测试书籍或固定连接码。首次启动在 data 内生成随机连接码。不要公开控制台、日志或数据目录。

源码用户可安装 Python 3.12 x64 后双击 start.cmd。启动器会初始化 .venv。开发时可直接运行以下命令。

```powershell
python -m pip install -r backend/requirements.txt
python start.py --data D:\MyBooks --port 8765 --no-browser
```

运行 `start.cmd --local` 仅监听本机。服务默认监听所有 IPv4 网卡。可信家庭网络中的手机需要能访问所选端口。如果 Windows 询问防火墙权限，只对可信的专用网络开放。不要使用端口转发。HTTP 明文传输，任何得到连接码的人都有书库管理权限。

下载默认直连。如果本机浏览器通过 Windows 系统代理访问来源，运行 `start.cmd --local --system-proxy` 让拾卷使用本机的代理配置。请只使用自己信任的代理。此选项不修改系统设置，下载仍会检查公开地址与 robots.txt。

启动时可以多次传入 `--download "小说网址"`。重新打包时，准备纯净的内嵌 Python 运行时（含上述依赖），运行 `.\build-pc.ps1 -Runtime .\runtime -Output .\build\portable`。输出目录必须不存在。

## Android 10 及以上

1. 把 Shijuan.apk 复制到手机，使用文件管理器打开并按系统提示安装。只为可信安装来源临时允许安装，完成后关闭对应权限。若应用界面空白，先更新系统 WebView。
2. 电脑和手机连接同一路由器，在「同步设置」填写电脑窗口中的私有 IPv4 地址和端口，如 `http://192.168.1.20:8765`，不要填 localhost。输入连接码后点「连接并同步」。
3. 「PC 书库」可搜索和下载指定书。等待「已存到手机」后从「我的书架」进入。书名、目录、正文及阅读记录在 App 内保存。断开 PC 后仍可冷启动阅读。
4. 书籍更新需在电脑完成，再在手机点「同步本地书籍」或单本「同步到手机」。下载中断可再次点击，已校验的章节会复用。请保持应用在前台完成传输。
5. 前台每约 18 秒尝试同步阅读状态。离线变化会留在本机等待重连。换库前先同步，切换电脑书库会要求确认清空本机副本和未上传记录。清除应用数据或卸载也会移除本机副本。
6. 阅读时点「排版」选择格式、亮度、全屏、字体与背景，点「目录」可直接跳章。书签与收藏在两端通用。

### 从源码编译 APK

保留 android 与 pc-web 的相对位置，Android Studio 打开 android。使用 JDK 17、Android SDK 35，Gradle Wrapper 8.10.2，Android Gradle Plugin 8.7.3。首次构建需要下载依赖。

```powershell
cd android
.\gradlew.bat :app:assembleDebug
```

离线构建也可使用已安装的 JDK 17、Android Platform 35 与 Build Tools 35.0.0。将 JDK 的 bin 放入 PATH，设置环境变量 SHIJUAN_KEY_PASSWORD 为仅自己知道的强口令，运行如下命令。脚本会在指定位置缺少密钥时创建本地签名密钥，输出为已签名 APK。

```powershell
.\build-apk.ps1 -Tools "$env:ANDROID_HOME\build-tools\35.0.0" -Platform "$env:ANDROID_HOME\platforms\android-35" -KeyStore "D:\PrivateKeys\reader.jks" -Output "D:\Shijuan.apk"
```

升级需要原签名。保管密钥和口令，切勿提交到仓库。自行构建的调试包与本次本地签名不同，改用另一签名前先同步并备份。

## 排错与迁移

- **待人工验证**　源码环境运行 `python -m pip install playwright==1.56.0` 并安装 Microsoft Edge。打开本机 `http://127.0.0.1:8765/`，在「下载管理」点「打开验证窗口」，完成网站验证后回到下载管理点「我已验证，继续下载」。保留 Edge 窗口到下载结束。关窗或等待验证超过五分钟后可重新打开。验证会话不写入书库，不读取日常浏览器数据；已校验章节可续传。若网站不允许把会话用于下载请求，仍可能无法续传。
- **无法连接**　核对 IP、端口、连接码。跳过 VPN、虚拟网卡地址和访客 Wi-Fi，检查路由器是否隔离了无线设备。手机仅接受 HTTP 私有 IPv4 地址。电脑 DHCP 地址变化后重新填写。
- **来源站点连接被重置**　如果下载管理提示读取 `robots.txt` 或打开页面时 HTTPS 连接失败，先用同一台电脑打开原链接核对站点是否可用。收到页面之前不会运行解析器，修改 CSS 规则对此无效。读取不到抓取规则时不会跳过检查继续下载。
- **无法解析**　确认能直接访问页面，检查站点允许的访问范围，优先粘贴完整目录页。参考 parsers.md。遇到付费或禁止访问时请停止。
- **下载失败**　查看下载管理的错误及 data/novel.log。恢复网络或修复规则后重试。一次仅有一个任务运行，暂停或取消要等当前网络请求结束。
- **端口冲突**　调整 --port，同时更新手机地址。一个书库仅能启动一个服务进程。
- **备份与升级**　停止 PC 服务，复制整个 data 目录。新版本指向同一目录，启动时按 SQLite user_version 应用增量迁移。回退前恢复旧备份，别只复制数据库。重置连接码可在停服备份后从 SQLite 的 config 表删除 token 行，下次启动自动创建。所有设备需重新连接。
