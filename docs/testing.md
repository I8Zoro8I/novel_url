# 验收与复测

## 1.1.6 导出验收

2026-12-16，使用本地《三国演义》120 章书库验证分组导出。默认每 5 章生成一个 JS 文件，共 24 个文件、1056 个注释块。所有文件通过 Node.js 语法检查，每个注释块最多两行且后接一个独立代码块，代码块去重后的非空白字符数大于对应注释，按文件重建的正文与书名、作者、章节标题和正文逐字一致。TXT 分组接口和原有 TXT、HTML 导出测试同时通过。

## 1.1.5 待跟进

2026-12-15，启迪 `/book/109862/` 由用户指定暂时跳过。使用系统代理时，Edge 内的 Cloudflare 验证在用户点击后反复刷新，未获得可确认的目录。任务一直处于同一次 `verifying`，拾卷收到确认后检测到验证仍存在，保留原窗口。没有观察到确认时重复启动浏览器。尚不能确定是页面自身跳转、网络环境、浏览器设置还是应用交互导致。

后续在用户允许时对照同一网络下的普通浏览器和验证窗口，记录匿名窗口编号、主框架导航次数、状态变化及时间。不要记录验证参数、Cookie、表单或登录信息。仅在用户手动通过且站点允许下载后继续。此项未通过，不能计入成功样本。

## 1.1.5 回归

2026-12-15，在 Windows 上执行。整书验收检查章节 URL 唯一、连续索引、SHA-256、任务计数及 TXT、HTML 中每章的标题、顺序和正文。条目数按原网站目录计算，不代表作品实际章号。

- 设置 `TEST_RENDER=1` 后执行 `python -m unittest`，54 项测试全部通过。
- 9 个真实入口通过整书校验。《三国演义》分别从章节和目录进入，各 120 条。《红楼梦》120 条，《水浒传》121 条，《搜神记》20 条。英文书 The Time Machine、Dr. Jekyll and Mr. Hyde、Pride and Prejudice、Treasure Island 分别为 14、10、61、44 条。
- `https://m.1024txt.com/book/153821/`：燃文《惊悚乐园》识别 1549 条，验证了超时续传、系列标题和单字符末页。完成 1064 条后主动暂停，失败 0 条。1064 条本地缓存均通过 SHA-256 校验，保留目录和续传断点。此次未完成整书导出校验。
- `https://www.mopbook.com/book/P29P.html`：人工验证后，从首批 100 条继续发现到第 1077 条，失败 0。原版和清理版均通过本地校验。目录序号 621 至 626、633 至 634、687 至 690 的原站文本含转码提示。用户在 Edge 核对过其中一页末尾，同意保留原文，这些段落不计作乱码修复。
- Edge 本地合成页面测试覆盖 AJAX 目录和正文、人工表单、过早确认和 HttpOnly 会话复用。不自动操作真实验证码。另测 3000 章，首次 3001 次请求，重复更新 1 次，TXT 为 18,111,793 字节。
- PC 和手机桥接模拟覆盖增量缓存、离线重载、夜间模式、跨端同步和书签。未在本次更新中重签 Android 客户端。

## 历史验证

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
python -m tests.full_books --data .\build\acceptance https://www.guwendao.net/guwen/book_f18dc4b6b06d.aspx
```

一般测试依赖本地回环连接，不访问真实小说站点。安装 playwright==1.56.0 与 Edge，并设置环境变量 TEST_RENDER 为 1，可额外测试渲染和人工验证窗口。验证用例只提交本地模拟表单，不访问真实验证码站点。

`tests.full_books` 需要全新目录，支持 `--system-proxy`，保留验收书库；涉及人工验证请改用 PC 下载管理。`tests.live_books` 只检查目录及首、中、末条目的正文，不写入书库。来源站点复测可以一次传入多个自己有权访问的链接。

```powershell
python -m tests.live_books https://www.gushiwen.cn/guwen/bookv_6dacadad4420.aspx https://www.gushiwen.cn/guwen/book_a09880163008.aspx https://www.guwendao.net/guwen/book_062f613e0366.aspx https://standardebooks.org/ebooks/jane-austen/pride-and-prejudice/text/chapter-1 https://standardebooks.org/ebooks/robert-louis-stevenson/treasure-island
```

2026-12-14 在 Windows 上实测：以上五个入口均通过正文抽样。另用临时书库完整下载《搜神记》（20 卷）、《时间机器》（14 个目录条目）和《化身博士》（10 章），全部生成 TXT 和 HTML。`www.qidiy.com/book/109862/` 在同一环境中无法建立 HTTPS 连接，未能验证其目录和正文结构。

Chrome 端到端测试需要 Node.js、可由 require 加载的 playwright 包和 Chrome。使用独立测试书库，至少一本书有两章。先运行 `python start.py --local --data data/test`，添加一本有权下载的书。设置 TEST_HOST 为 `http://127.0.0.1:8765`，TEST_TOKEN 为窗口连接码，再运行 `node tests/browser.cjs`。该用例会写入阅读记录和书签。

Android 回归时先下载整本，完全停止 PC 服务并强行停止 App，再打开离线书籍、翻页、加书签。重启 PC 服务并保持 App 前台约 20 秒，查看 PC 阅读进度和书签。测试停服和恢复时确保服务使用同一 data 目录。

## 外观和安全区复测

- 在 Android 10 和 Android 15 或更新版本上，分别使用刘海、居中挖孔或侧边挖孔设备（或模拟器）。在书架和阅读器中旋转屏幕，检查系统栏可见，页面没有与状态栏或开孔重叠。切换手势导航和三键导航；在同步设置输入连接地址时，确认键盘出现后表单仍可滚动。
- 在 Android 和 PC 点顶部的「外观设置」。选择「跟随系统」后来回切换系统配色，确认当前页面立即更新。分别手动选择深色和浅色后，刷新浏览器或冷启动 App，检查偏好恢复和首次显示；Android 还需检查启动画面、系统栏图标和删除确认弹窗。
- 在两种配色下检查书架、详情和阅读器。PC 另检查下载进度、任务错误提示、添加小说及规则编辑弹窗；Android 另检查 PC 书库、连接表单，以及进入和退出手动全屏阅读后的安全区。
