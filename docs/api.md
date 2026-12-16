# HTTP API v1

默认根地址为 `http://电脑IPv4:8765/api`。每个业务请求必须附上 `Authorization: Bearer <连接码>`。请求体为 UTF-8 JSON。可从本机 /openapi.json 查看完整请求模型。业务错误返回 detail，401 表示认证失败，404 表示书籍不存在，409 表示资源已变化或任务占用，422 表示参数错误。

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | /info | 书库标识 library、地址、服务器时间与解析器 |
| GET | /books | 元数据列表，含 id、title、alias、url、original、site、author、summary、cover、category、updated、version、total、latest |
| GET | /books/{id} | 加入 description（summary）、source_url（url）、导出路径 path 和有序 chapters，每章含 id、title、url、index（从 0 起）、sha。正文通过 /bodies 获取 |
| PATCH | /books/{id} | 提交 alias 与 category 两个字符串 |
| DELETE | /books/{id} | 删除 PC 书籍 |
| GET | /books/{id}/export/{fmt} | 下载 txt 或 html。`fmt=txt` 或 `fmt=js` 时可附加 `?group=N` 生成按 N 章分组的 ZIP，JS 文件为注释与 JavaScript 代码交替结构 |
| POST | /bodies | 提交 hashes 数组，最多 12 个已发布 SHA-256，返回哈希到正文的映射 |
| GET / POST | /jobs | 获取近期任务，或以 url 和可选 fresh 布尔值创建任务，返回 id |
| POST | /jobs/{id}/{action} | pause、resume、cancel。失败重试使用 resume。本机另可用 verify、verified、defer_verification 管理人工验证 |
| GET / PUT | /rules | 查看或替换自定义站点规则数组 |
| POST | /sync | 合并阅读状态并返回 changes 和 cursor |

任务包括 state、done、total、failed、speed（正文 UTF-8 字节/秒）、error。1.1.6 对外状态改为 `pending`、`analyzing`、`downloading`、`completed`，另有 `paused`、`resuming`、`failed`、`cancelled`。动态目录的 total 可能增长。新书在首次完整发布后出现在 /books。

人工验证统一为 `waiting_verification`，`verification_phase` 细分为 verification_required、verification_queued、verification_opening、verifying。仅本机可发出 `verify` 打开窗口、`verified` 确认、`defer_verification` 稍后处理。验证未通过时保留当前窗口，成功后进入 `resuming`。API 不返回内部验证地址或会话。

## 同步示例

```json
{
  "since": 0,
  "changes": [
    {"key":"settings","value":{"theme":"night","size":22},"stamp":1790000000000,"device":"phone01"}
  ]
}
```

since 为上次 cursor，0 表示全量。changes 为空时只读。服务端按键返回最后生效的值，带 revision。相同版本重复上传没有副作用。stamp 使用 UTC Unix 毫秒。

- settings 为全局阅读设置对象。
- progress:{bookId} 为 chapter、pos、percent、time 对象，pos 为 0 至 1。
- favorite:{bookId} 为布尔值。
- mark:{bookId}:{uniqueId} 为 chapter、pos、title 对象，null 表示已删除。

手机先检查 library 防止串库，取清单后以 sha 对比本地正文，仅请求缺失或损坏的部分，校验 UTF-8 正文的 SHA-256 后写入。遇到 409 重新拉取当前清单。
