# 增加网站解析器

先确认页面公开、站点允许抓取且自己有权保存内容。在浏览器用开发者工具查看目录、第一章、中间任一章、末章和多页目录。区分原始 HTML 与浏览器脚本生成的最终 DOM。验证码由用户在临时窗口中处理；遇到登录、付费或明确拒绝时停止。

## 在设置里管理规则

进入 PC 的「设置 → 网站解析器 → 编辑规则」。配置为 JSON 数组，以下使用示例域名。先用脱敏页面编写用例验证选择器，再在自己的书库启用，尤其不要直接应用未经验证的自动生成规则。

```json
[
  {
    "host": "books.example",
    "title": ".book-name",
    "author": ".author",
    "summary": "#intro",
    "cover": ".cover img",
    "links": "#list dd a[href]",
    "content": "#content",
    "back": "a.catalog",
    "next_list": ".catalog-next",
    "next_body": ".chapter-next-page"
  }
]
```

host 为不含协议、端口和路径的精确域名，每域名一条。其余字段为可选 CSS 选择器，缺省值见 backend/crawler/base.py。links 选择每章的链接元素，back 选择章节页返回完整目录的链接。next_body 只能匹配同一章的下一页，不能匹配下一章。若无分页可写一个不会命中的选择器，如 `.no-such-page`。保存时验证语法，业务正确性仍需测试。删除条目后恢复内置匹配。自定义覆盖内置规则，修改前先暂停任务。

## Python 插件

结构复杂时在 backend/crawler/sites 下建立独立模块，继承 Adapter，在 registry.py 的 BUILTIN 通用项前注册实例。以下接口可单独覆盖。

| 接口 | 说明 |
|---|---|
| identify(url) | 判断域名与路径 |
| catalogue(url, soup) | 返回所属书籍的规范目录链接，目录页返回自身 |
| parse_book(url, soup) | title、author、summary、cover、site 字典 |
| parse_chapter_list(url, soup) | 按阅读顺序生成 id、title、url |
| catalogue_end(url, soup) | 可选。初始 HTML 未列全时，给出站点标注的末章链接 |
| following_chapter(url, soup) | 可选。从章内最后一页提取公开的下一章链接 |
| chapter_id(node, url) | 首选稳定的站点 ID，否则用规范 URL |
| parse_chapter(soup) | 单页正文纯文本，保留段落，异常抛 ValueError |
| get_latest_chapter(chapters) | 返回末章标题 |

可参考 sites/guwendao.py 和 tests/test_parsers.py。不要在插件内绕开统一网络层。请求前检查 robots.txt，限制公开地址和重定向，默认至少间隔 1 秒，遵守更长 crawl-delay。单页限制 8 MB，目录和章节分别限制 500、80 页。

## 可选 JavaScript 渲染

在源码的 Python 环境中安装 `python -m pip install playwright==1.56.0`，确保有 Microsoft Edge。仅对验证过的插件声明 `render_selector = ".toc a, article"`，选择器应匹配目录或正文加载完毕的节点。该模式使用临时浏览器上下文，脚本和数据请求只接受同源 GET，并经下载器处理。依赖跨域、交互、登录或复杂资源加载的页面不一定适用。常规便携版不带该可选组件。
