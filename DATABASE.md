# 数据库结构（V1.1，`data/guanlan.sqlite3`）

SQLite，WAL 模式，开启外键。时间字段一律是 UTC 秒数（REAL），界面显示为北京时间；管控名单里的日期是 `YYYY-MM-DD` 文本。结构版本记录在 `PRAGMA user_version`，当前为 2（版本 2 增加了管控名单的四张表，旧库启动时自动升级）。

## 表

| 表 | 一行代表 | 要点 |
|---|---|---|
| `sources` | 一个官网栏目 | 栏目定义来自 `config/sources.json`；检查频率、正文复查频率、邮件方式、是否暂停由用户在网页上设置，重启后保留。另记录运行状态、连续失败次数、上次成功与完整核对时间。 |
| `articles` | 一个唯一网址（文章或附件文件） | `url` 唯一。`kind` 为 `article` 或 `attachment`。`next_check` 安排正文复查。`title_ok=0` 表示列表标题损坏，等文章页核实。`rebase=1` 表示下次检查只重建基线、不算修订。 |
| `entries` | 官网列表里的一个条目 | 主键为（栏目, 官网条目标识）。不同条目可以指向同一篇文章；同一篇文章可以出现在多个栏目。`position` 记录官网列表顺序。 |
| `links` | 文章与附件的关联 | 一个附件可以被多篇文章引用。 |
| `versions` | 一次保存下来的内容 | 文章保存“标题 + 副标题 + 正文”的规范化文本；附件另记 `file_digest`。`baseline=1` 是基线（首次保存或规则调整），不产生提醒。 |
| `files` | 一个按 SHA-256 保存的文件 | 文件在 `data/files/<前两位>/<摘要>`。 |
| `events` | 一次需要读者知道的变化 | `kind`：`new` 新发布、`changed` 正文修订、`attachment_new` 新增附件、`attachment_changed` 附件更新。`article_id` 总是读者要打开的文章，附件变化另记 `attachment_id`。`route` 是产生时决定的邮件方式（instant / digest / off）。`read_at` 为空表示未读。`email_id` 指向发送它的即时邮件。 |
| `runs` | 一次栏目列表检查 | `mode` 为 quick 或 full。没有新内容的成功快速检查只保留 7 天。 |
| `emails` | 一封待发或已发的邮件 | 发件队列：`pending` / `sent` / `failed`，含尝试次数、下次重试时间和失败原因。 |
| `settings` | 一项设置（JSON） | `email` 邮件设置（授权码已加密），`digest_last` 上次汇总截止时间，`keep_awake` 防睡眠开关，`legacy_import` 旧版导入报告，`controls_seed` 管控名单初始数据的导入记录（资料截至日期），`controls_dismissed` 标记为“不需要录入”或自动忽略的文章，`controls_update` 名单更新方式（`mode`：auto 自动 / manual 手动，`email`：是否发邮件），`controls_reviewed` 留给人处理的文章（`result`：manual 手动模式下待确认，切换到自动后会自动处理；problem 自动模式下没能通过核对；held 撤销过自动更新，不再自动处理）。 |

### 管控名单

| 表 | 一行代表 | 要点 |
|---|---|---|
| `ctl_notices` | 一份依据：商务部公告、答记者问或其他 | `kind` 为 announcement / statement / other。`number` 是文号，`issued` 发布日期，`effective` 施行日期（与发布日期相同时为空）。`measures` 照录公告规定的措施。`article_id` 指向监测到的同一篇文章（按网址自动关联）。 |
| `ctl_entities` | 名单上的一个实体 | `list` 为 control（出口管制管控名单）或 watch（关注名单）。`aliases` 是 JSON 数组（常用名称、简称、正确拼写）。`notice_id` 是列入它的公告，`position` 是它在公告附件里的序号。`status`、`status_since`、`status_until`、`status_notice` 是当前状态，与 `ctl_history` 中生效日期最晚的一条一致。 |
| `ctl_history` | 一次状态变化 | `status`：active 管控中 / suspended 暂停实施 / lifted 已停止执行 / removed 已移出；`since` 生效日期，`until` 暂停截止日期（含当日），`notice_id` 依据。删除实体时一并删除。 |
| `ctl_log` | 名单的一次修改或处理 | `action`：seed、create、update、status、delete、batch_add、notice_create、notice_update、notice_delete、dismiss；按监测到的公告更新时为 import（`detail.auto` 区分自动和手动，记录新增的条目 `ids` 或新增的状态记录 `history_ids`，撤销时据此删除），以及 auto_dismiss（自动忽略）、hold（留给人确认）、undo（撤销，原记录的 `detail.undone` 写入撤销时间）、settings（更新方式）。`detail` 是 JSON，修改记录改动前后的值，删除记录删除前的整行。不设外键，实体删除后记录仍保留。 |

暂停截止日期已过、又没有新的状态记录时，查询和统计按“管控中”处理，并标明“暂停期已结束”。

## 关键约束

- **事件与数据同事务**：新文章、新版本和对应的事件在同一个事务里写入，不会出现有变化没提醒、或有提醒没数据的情况。
- **不重复**：`events` 上的唯一索引（文章、附件、类型、版本）保证重复检查不会重复提醒。
- **基线不提醒**：栏目首次检查、文章首次保存、附件首次下载、`rebase` 重建，都只写基线版本。
- **事件的邮件方式**：取文章所在各栏目中最强的方式（即时 > 汇总 > 不发）。
- **开启前不补发**：只为邮件开启之后（`email.enabled_since`）产生的事件发邮件。

## 旧数据库

旧版的 `data/observatory.sqlite3`（结构版本 5）和 `data/engine/` 只在新库首次创建时读取一次，由 `app/legacy.py` 导入，原文件不改动。导入只包含当时在用的五个栏目，旧多国归档数据不导入。
