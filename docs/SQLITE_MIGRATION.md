# SQLite 存储与 MySQL 数据迁移

> 状态：已完成
> 更新日期：2026-08-25

FeishuARG 的默认运行数据库已经从 MySQL 切换为 SQLite。当前配置使用 `DB_PROVIDER=sqlite`，数据库文件位于 `data/feishuarg.db`；`data/` 已被 Git 忽略，数据库文件不会提交到仓库。

SQLite 连接启用 WAL、`busy_timeout=15000`、外键检查和普通同步级别。主消息入口仍按消息锁串行提交状态，后台 LLM 任务使用独立连接，因此不会跨线程共享同一个事务。

## 配置

```dotenv
DB_PROVIDER=sqlite
SQLITE_PATH=data/feishuarg.db
```

MySQL 配置暂时保留在本地环境中，只用于回滚或再次执行迁移。正常运行时不会连接 MySQL。

## 迁移方式

迁移脚本读取现有 MySQL，并写入 SQLite：

```powershell
.\.venv\Scripts\python.exe -m src.migrate_mysql_to_sqlite
```

如果目标 SQLite 文件已经存在，脚本会先创建带时间戳的 `.bak` 备份，然后逐表重建数据并校验源、目标行数。脚本不会删除或修改 MySQL 数据。

## 2026-08-25 迁移结果

| 表 | MySQL | SQLite |
|---|---:|---:|
| players | 2 | 2 |
| sessions | 3 | 3 |
| session_players | 2 | 2 |
| resources | 27 | 27 |
| world_drafts | 12 | 12 |
| llm_usage | 44 | 44 |
| incoming_messages | 80 | 80 |
| system_roles | 1 | 1 |
| dialog_memory | 2 | 2 |
| pending_interactions | 1 | 1 |
| template_presets | 5 | 5 |

全部十一张表行数一致。迁移完成后保留了原 MySQL 数据作为只读回滚来源。

## 回滚

如需临时回到 MySQL：

```dotenv
DB_PROVIDER=mysql
```

回滚只改变运行后端，不会自动把切换后产生的 SQLite 新数据反向同步到 MySQL。正式回滚前必须先比较两端更新时间并停止服务，避免双写分叉。
