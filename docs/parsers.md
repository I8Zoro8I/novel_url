# 通用解析与规则

先确认站点允许抓取且自己有权保存内容。直接提交详情页、目录或章节链接。需要验证时由用户在独立窗口处理，遇到付费或明确拒绝时停止。

`Generic` 同时分析 Open Graph、JSON-LD、DOM、目录链接分布、段落和正文密度。优先级为精确域名的用户规则、旧兼容插件、`backend/crawler/rules.json` 中的路径提示、通用解析。已验证的选择器缓存在书库 `parser_hints`，按来源隔离，作为评分提示；选择器未命中时回退。目录链接去重，严格倒序的数字章节反转，混排目录保留网站顺序。未提供末章或完整页数的网站不能自动证明无缺章，请抽查首、中、末章。

`Engine(store, assistant=callback)` 可选接入辅助选择器。回调接收字段 `catalogue` 或 `body` 和候选 CSS 到链接数、文本长度的映射，只允许返回候选中的一个，仍须通过本地校验。每个解析器实例每个字段至多调用一次；默认不接模型、不上传页面。接入外部模型前需自行审查选择器是否含敏感信息。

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

host 为不含协议、端口和路径的精确域名，每域名一条。示例其余字段为可选 CSS 选择器。links 选择每章的链接元素，back 选择章节页返回完整目录的链接。next_body 只能匹配同一章的下一页，不能匹配下一章。还可配置 `"catalogue": "/info/{id}/"`，将 `/book/123/` 或其章节指向同源 `/info/123/`。保存时验证语法，业务正确性仍需测试。删除条目后恢复内置匹配。修改前先暂停任务，已保存的目录快照需取消任务后重新提交才能重建。

## Python 插件

优先使用通用解析，再考虑声明式配置。`backend/crawler/sites` 保留已有兼容插件，以下为 Adapter 的主要接口。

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

源码环境安装 `python -m pip install playwright==1.56.0` 并确保有 Microsoft Edge。识别到应用空壳或部分加载提示时尝试渲染。兼容插件也可声明 `render_selector = ".toc a, article"`，匹配加载完成的节点。该模式使用临时浏览器上下文，脚本和数据请求只接受同源 GET，并经下载器处理。依赖跨域、交互、登录或复杂资源加载的页面不一定适用。原站正文附带转码提示时保留提示并记录日志，不尝试解码受限内容。
