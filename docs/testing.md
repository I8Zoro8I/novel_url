# 验收与复测

## 本次验证

| 环节 | 实际结果 |
|---|---|
| Windows x64 便携运行时 | 启动本地服务，通过 Chrome 打开书架与阅读器 |
| 公开古籍 | 从古文岛《三国演义》第一回回溯目录，下载 120 回，失败 0 回，生成 TXT 和 HTML |
| Python 测试 | 启用 Edge 可选渲染后 10 项通过，覆盖认证、增量、乱序插删、坏文件、重试、暂停取消、解析、分页及同步 |
| 本地压力测试 | 模拟 3,000 章，TXT 为 18,111,793 字节。首次 3,001 次页面请求，重复更新只请求目录一次 |
| Chrome 双客户端 | 手机桥接模拟、夜间模式、TXT 显示、重复同步 0 新章、离线重载、书签回传均通过 |
| Android | 使用 JDK 17 与 Build Tools 35 直接构建，APK v3 签名校验通过。在 Android 11 x86_64 模拟器安装，连接 PC 下载 120 回，关闭服务并停止应用后冷启动可读。离线滚动后重启 PC 服务，数据库收到新进度。覆盖安装最终 APK 后再次冷启动恢复到原位置 |

未用实体手机或 Android 10 逐机验证。模拟器通过 10.0.2.2 访问主机，真实 Wi-Fi 的路由与防火墙还需在实际使用环境验证。未在独立 Windows 10 系统和 Android Studio 中测试。Gradle 发行包下载超时，本次采用 android/build-apk.ps1 构建。动态渲染使用本地合成页面验证。未将真实测试小说及设备密钥加入源码包。

## 复测方法

在仓库根目录安装 backend/requirements.txt 依赖后运行下列命令。

```powershell
python -m unittest -v
python -m tests.stress 3000
```

一般测试依赖本地回环连接，不访问真实小说站点。可选渲染测试另装 playwright==1.56.0 与 Edge，并设置环境变量 TEST_RENDER 为 1。

Chrome 端到端测试需要 Node.js、可由 require 加载的 playwright 包和 Chrome。使用独立测试书库，至少一本书有两章。先运行 `python start.py --local --data data/test`，添加一本有权下载的书。设置 TEST_HOST 为 `http://127.0.0.1:8765`，TEST_TOKEN 为窗口连接码，再运行 `node tests/browser.cjs`。该用例会写入阅读记录和书签。

Android 回归时先下载整本，完全停止 PC 服务并强行停止 App，再打开离线书籍、翻页、加书签。重启 PC 服务并保持 App 前台约 20 秒，查看 PC 阅读进度和书签。测试停服和恢复时确保服务使用同一 data 目录。
