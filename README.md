# novel_url

**拾卷** 是个人使用的本地小说书库。Windows 负责从允许访问的公开网页下载、校验、保存和导出。Android 通过同一局域网获取副本，断开电脑后也能阅读。无需注册云账户。

## 第一次使用

1. 使用 Windows 便携包时先完整解压，双击 `start.cmd`，保留控制台窗口。网页会自动打开。源码运行方式见下文。
2. 在「我的书架」点「添加小说」，粘贴目录或任一章节网址。可点「填入《三国演义》示例」，在「下载管理」看进度。
3. 下载完成后点「查看书籍」，选择章节，或导出 TXT、HTML。下次点「增量更新」会重新读取目录，复用本地有效正文。
4. 在手机安装 `Shijuan.apk`。电脑与手机连同一可信网络，在「同步设置」输入电脑窗口显示的局域网地址和连接码。
5. 进入「PC 书库」点「下载 / 更新」。当书出现在「我的书架」后即可离线阅读。重连后进度、书签、收藏和排版会自动同步。章节更新可在手机手动触发。

## 从源码启动

Windows x64 安装 Python 3.12（含 py 启动器）后运行 `start.cmd`。初次运行会创建 .venv 并从 PyPI 安装依赖。已有 Python 环境也可在项目根目录执行以下命令。

```powershell
python -m pip install -r backend/requirements.txt
python start.py
```

仅在本机阅读可运行 `python start.py --local`。默认端口 8765，使用 `--port 9000` 可更改。配置、数据库、正文、日志和导出均保存在本地 data 目录。停止服务后备份整个目录，勿提交到 Git。请勿将服务暴露到公网，局域网 HTTP 没有传输加密。连接码持有人可管理整个书库。

## 功能范围

- 已适配古文岛目录及章节页，也支持 Standard Ebooks 的书籍介绍页、目录页及章节页。可用 [三国演义目录](https://www.gushiwen.cn/guwen/book_7c943e528bd4.aspx)、[第一回](https://www.gushiwen.cn/guwen/bookv_6dacadad4420.aspx) 或 [Standard Ebooks 的《金银岛》](https://standardebooks.org/ebooks/robert-louis-stevenson/treasure-island) 测试。其他站点尝试使用通用静态规则，站点结构不同或变化时可能需要单独适配。
- 遇到可识别的人机验证时，任务会等待用户在本机打开 Edge 窗口验证，完成后续传。需要可选 Playwright 组件。不代解验证码，也不绕过登录、付费、robots.txt 或其他明确访问限制。
- 阅读器将同一份已校验正文显示为纯文本或 HTML 段落，支持目录、跳转、日夜模式、字体、行距和书签。PC 可用左右方向键切章。暂不导入外部 TXT/HTML 文件。
- 下载器分章续传，失败时保留上一完整版本。增量更新不会强制检查已下载正文是否被作者修改，需要时在「管理」中使用「重新下载」。
- 手机需先从 PC 取得书籍，关闭 PC 后可读本地副本。手机删除副本不会删除 PC 书籍。连接码为书库共享密钥，尚未提供逐台设备授权或吊销功能。

## 工程与测试

- [部署、备份与排错](docs/deployment.md)
- [架构与一致性设计](docs/architecture.md)
- [接口与同步协议](docs/api.md)
- [解析器开发](docs/parsers.md)
- [测试方法与验收记录](docs/testing.md)

使用 Python 3.12、FastAPI、SQLite、httpx 与 BeautifulSoup。前端采用浏览器原生 JavaScript 和 CSS，无 Node 构建步骤。Android 使用 Java 和系统 WebView，APK 内置同一套阅读界面，IndexedDB 存储本地书籍。这样能在两端共用阅读和冲突处理逻辑，减少安装依赖。Android Studio 打开 android 目录即可，编辑 UI 时请保留同级 pc-web 目录。

```powershell
python -m unittest -v
python -m tests.stress 3000
```
