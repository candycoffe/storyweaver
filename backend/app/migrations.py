"""有版本、幂等的数据库迁移（方案 §9.3）。

方案原文：「数据库用 AppConfig.schema_version 执行有版本、幂等迁移；归档
记录格式版本和源 schema_version。」

为什么在当前已有 `init_db()` 的补列逻辑之外再建一层：

- `init_db()` 里的 `ALTER TABLE ... ADD COLUMN` 是「按列名探测」，只够应付
  加列。一旦出现需要搬数据、改约束、建索引或换算字段的变更，就没法用
  「列在不在」表达，也无法知道是否已经执行过。
- 3.11 的完整备份/恢复要求归档能记录「源 schema_version」并在导入后升级到
  当前版本。这需要一个**单调递增的版本号 + 一组带编号的迁移**，而不是
  一堆条件判断。

三条不变式：

1. **版本号只增不减**。迁移只往前走，不写回滚脚本。
2. **每个迁移只执行一次**。已记录在 `applied_migrations` 表里；重复调用
   `migrate()` 不会重跑。
3. **失败即停并保留现场**。某个迁移抛错时不推进版本号，下一次启动会从
   同一个版本重试；不会出现"版本号跳过去了但数据没改完"。

注意：`schema_version` 存在 `app_config` 里而不是单独的表，是因为方案明确
要求用 `AppConfig.schema_version`，且 3.11 的归档要读它；用独立表会让
「归档里怎么取版本」多一条路径。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Connection

logger = logging.getLogger(__name__)

SCHEMA_VERSION_KEY = "schema_version"
APPLIED_TABLE = "applied_migrations"

# 当前 schema 版本。新增迁移时 +1，并在 MIGRATIONS 末尾追加一条。
# 版本 1 是「引入迁移机制时的基线」：已有库和新建库都算 1，不做任何改动。
# 版本 2：AgentRun 增加 final_answer（`final` 结束方式的答复正文）。
# 版本 3：3.7 批量替换表 + 版本钉住表（评审 B1）。
# 版本 4：3.10 项目状态 + 标签（作品库筛选）。
# 版本 5：3.1 起步入口的作品类型与创作经验（可跳过，纯引导）。
# 版本 6：V2 多用户——users / user_sessions 两张表 + projects.user_id。
# 版本 7：多 worker 取消标记——ai_cancel_flags（request_id + 过期时间）。
# 版本 8：多 worker AI 并发槽位——ai_slots（固定行 + 租约）。
CURRENT_SCHEMA_VERSION = 8


@dataclass(frozen=True)
class Migration:
    """一条迁移。

    `version` 必须与在列表中的位置一致（1 开始），这样"版本号 = 已应用的
    迁移条数"，读日志时能直接对账。
    """

    version: int
    name: str
    # 接收连接而不是 Session：迁移是 DDL/DML 层面的，需要自己控制事务边界。
    apply: Callable[[Connection], None]


def _ensure_tables(connection: Connection) -> None:
    """建迁移记账表与版本键的容器（幂等）。"""
    connection.execute(
        text(
            f"CREATE TABLE IF NOT EXISTS {APPLIED_TABLE} ("
            "version INTEGER PRIMARY KEY, "
            "name TEXT NOT NULL, "
            "applied_at TEXT NOT NULL"
            ")"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE IF NOT EXISTS app_config ("
            "key TEXT PRIMARY KEY, "
            "value TEXT NOT NULL"
            ")"
        )
    )


def current_version(connection: Connection) -> int:
    """读取当前 schema 版本；未初始化时返回 0。

    0 与 1 的区别很重要：0 表示"这是一个从未跑过迁移的库"（全新库或
    v1.2.0 之前的老库），需要在首次迁移时把版本写成 1。
    """
    row = connection.execute(
        text("SELECT value FROM app_config WHERE key = :key"),
        {"key": SCHEMA_VERSION_KEY},
    ).first()
    if row is None:
        return 0
    try:
        return int(row[0])
    except (TypeError, ValueError):
        # 版本值损坏时按 0 处理：宁可重跑幂等迁移，也不要卡在无法启动。
        logger.warning("schema_version 值无法解析：%r，按 0 处理", row[0])
        return 0


def applied_versions(connection: Connection) -> set[int]:
    rows = connection.execute(text(f"SELECT version FROM {APPLIED_TABLE}")).all()
    return {int(row[0]) for row in rows}


def _set_version(connection: Connection, version: int) -> None:
    connection.execute(
        text(
            "INSERT INTO app_config (key, value) VALUES (:key, :value) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
        ),
        {"key": SCHEMA_VERSION_KEY, "value": str(version)},
    )


def _record(connection: Connection, migration: Migration, applied_at: str) -> None:
    connection.execute(
        text(
            f"INSERT INTO {APPLIED_TABLE} (version, name, applied_at) "
            "VALUES (:version, :name, :applied_at)"
        ),
        {
            "version": migration.version,
            "name": migration.name,
            "applied_at": applied_at,
        },
    )


# --- 迁移清单 --------------------------------------------------------------
#
# 版本 1 是基线，不含任何 schema 改动：已有的 v1.2.0 库由 init_db() 建好表，
# 这里只是把它登记成「版本 1」，让后续迁移有起点。
#
# 新增迁移的写法：
#   def _v2_xxx(connection: Connection) -> None:
#       connection.execute(text("ALTER TABLE ..."))
#
#   MIGRATIONS.append(Migration(version=2, name="xxx", apply=_v2_xxx))
# 并把 CURRENT_SCHEMA_VERSION 改成 2。

def _baseline(_connection: Connection) -> None:
    """版本 1：基线，不做改动。

    保留一个空迁移而不是直接跳过，是为了让 `applied_migrations` 里有一条
    v1 记录——否则"这个库到底跑过没跑过迁移"只能靠 schema_version 猜。
    """


def _v2_agent_run_final_answer(connection: Connection) -> None:
    """AgentRun 增列 final_answer：`final` 结束方式的答复正文。

    为什么需要迁移而不是只改模型：`create_all` 不会给**已存在**的表补列，
    已有库启动后 ORM 会按新模型 SELECT 这一列，直接报 no such column。
    SQLite 的 ADD COLUMN 不能带非常量默认值，但这一列可空且无默认，够用。
    """
    columns = {
        row[1]
        for row in connection.execute(
            text("PRAGMA table_info(agent_runs)")
        ).all()
    }
    if not columns:
        # 表还不存在（全新库由 create_all 建表时已含该列），无需补。
        return
    if "final_answer" in columns:
        return
    connection.execute(text("ALTER TABLE agent_runs ADD COLUMN final_answer TEXT"))


def _v3_batch_replace_and_pins(connection: Connection) -> None:
    """3.7：批量替换记录表 + 版本钉住表（评审 B1）。

    两张都是**新表**，`create_all` 会给全新库建好；这里只负责已有库。
    用 `CREATE TABLE IF NOT EXISTS` 而不是先探测，是因为表结构简单、
    没有需要搬的数据；幂等由 IF NOT EXISTS 保证。
    """
    connection.execute(
        text(
            "CREATE TABLE IF NOT EXISTS batch_replace_items ("
            "id TEXT PRIMARY KEY, "
            "batch_id TEXT NOT NULL, "
            "project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, "
            "node_id TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE, "
            "node_title TEXT NOT NULL, "
            "replaced_count INTEGER NOT NULL DEFAULT 0, "
            "before_hash TEXT NOT NULL, "
            "after_hash TEXT, "
            "before_content TEXT NOT NULL, "
            "after_content TEXT, "
            "revision_id TEXT, "
            "ledger_job_id TEXT, "
            "status TEXT NOT NULL DEFAULT 'succeeded' "
            "CHECK (status IN ('succeeded','failed','skipped')), "
            "error_code TEXT, "
            "error_message TEXT, "
            "revert_revision_id TEXT, "
            "reverted_at TEXT, "
            "created_at TEXT NOT NULL"
            ")"
        )
    )
    connection.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_batch_items_batch "
            "ON batch_replace_items(batch_id)"
        )
    )
    connection.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_batch_items_node "
            "ON batch_replace_items(node_id)"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE IF NOT EXISTS revision_pins ("
            "id TEXT PRIMARY KEY, "
            "revision_id TEXT NOT NULL "
            "REFERENCES node_revisions(id) ON DELETE CASCADE, "
            "node_id TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE, "
            "reason TEXT NOT NULL, "
            "ref_id TEXT, "
            "created_at TEXT NOT NULL"
            ")"
        )
    )
    connection.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_revision_pins_revision "
            "ON revision_pins(revision_id)"
        )
    )
    connection.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_revision_pins_ref "
            "ON revision_pins(reason, ref_id)"
        )
    )


def _v4_project_status_and_tags(connection: Connection) -> None:
    """3.10：projects 增列 status + tags_json（作品库的状态与标签）。

    为什么需要迁移而不是只改模型：`create_all` 不给已有表补列，老库启动后
    ORM 按新模型 SELECT 会直接报 no such column。

    默认值：`status='writing'`（「写作中」）。方案验收要求「原有项目可迁移
    且默认状态明确」——所有历史项目一律落到 `writing`，不猜、「不因为你
    三个月没动就自动归档」。SQLite 的 ADD COLUMN 带常量默认值是合法
    （12.15 的 aspect_ratio 同理），所以能在一步里把已有行也填上。

    tags_json 可空、不加默认：空标签与「没打过标签」语义相同，写 NULL 比
    写 '[]' 少一次全表更新；API 层读出来统一成 `[]`。
    """
    columns = {
        row[1]
        for row in connection.execute(
            text("PRAGMA table_info(projects)")
        ).all()
    }
    if not columns:
        # 表还不存在（全新库由 create_all 建表时已含两列），无需补。
        return
    if "status" not in columns:
        connection.execute(
            text(
                "ALTER TABLE projects ADD COLUMN status TEXT "
                "NOT NULL DEFAULT 'writing'"
            )
        )
    if "tags_json" not in columns:
        connection.execute(
            text("ALTER TABLE projects ADD COLUMN tags_json TEXT")
        )


def _v5_project_work_type_and_guidance(connection: Connection) -> None:
    """3.1：projects 增列 work_type + guidance（起步入口的两个分流）。

    两列都是**纯引导标记**，默认空串表示「还没选」。三条设计约束：

    - **不给默认值一个语义**（比如默认 ''long''）：方案要求「全部选项可
      跳过」，若默认填成「长篇」，没表态的用户就被悄悄归了一次类，且
      后续统计会把「默认」当成「用户选了」。
    - **空串而不是 NULL**：两列都是 NOT NULL，读的时候不必到处判 None；
      而 SQLite 的 `ADD COLUMN ... NOT NULL DEFAULT ''` 能把已有行一起填上。
    - **不参与生成逻辑**：它只影响「首次进入提示什么」，不影响 prompt、
      不改变数据模型。所以老项目补成空串完全安全。
    """
    columns = {
        row[1]
        for row in connection.execute(
            text("PRAGMA table_info(projects)")
        ).all()
    }
    if not columns:
        # 表还不存在（全新库由 create_all 建表时已含两列），无需补。
        return
    for name in ("work_type", "guidance"):
        if name not in columns:
            connection.execute(
                text(
                    f"ALTER TABLE projects ADD COLUMN {name} TEXT "
                    "NOT NULL DEFAULT ''"
                )
            )


def _v6_users_and_sessions(connection: Connection) -> None:
    """V2 多用户：账号表、会话表，以及 projects.user_id。

    三处都是「已有库需要补」的改动：新库由 create_all 直接建好，
    这里只负责老库。用 CREATE TABLE IF NOT EXISTS + PRAGMA 探测保证幂等。

    projects.user_id 可空：本地单用户模式与历史项目都是 NULL。多用户首次
    启动时由 accounts.bootstrap 把无主项目划给管理员——迁移本身不知道
    谁是管理员，不应该在这里猜。
    """
    connection.execute(
        text(
            "CREATE TABLE IF NOT EXISTS users ("
            "id TEXT PRIMARY KEY, "
            "username TEXT NOT NULL UNIQUE, "
            "display_name TEXT, "
            "password_hash TEXT NOT NULL DEFAULT '', "
            "role TEXT NOT NULL DEFAULT 'member' "
            "CHECK (role IN ('admin','member','guest')), "
            "status TEXT NOT NULL DEFAULT 'active' "
            "CHECK (status IN ('active','disabled')), "
            "created_at TEXT NOT NULL, "
            "last_login_at TEXT"
            ")"
        )
    )
    connection.execute(
        text(
            "CREATE TABLE IF NOT EXISTS user_sessions ("
            "id TEXT PRIMARY KEY, "
            "user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
            "token_hash TEXT NOT NULL UNIQUE, "
            "created_at TEXT NOT NULL, "
            "last_seen_at TEXT, "
            "expires_at TEXT NOT NULL"
            ")"
        )
    )
    connection.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_user_sessions_user "
            "ON user_sessions(user_id)"
        )
    )
    connection.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_user_sessions_expires "
            "ON user_sessions(expires_at)"
        )
    )

    columns = {
        row[1]
        for row in connection.execute(
            text("PRAGMA table_info(projects)")
        ).all()
    }
    if not columns:
        # 全新库：create_all 已按新模型建表，无需补列。
        return
    if "user_id" not in columns:
        connection.execute(
            text(
                "ALTER TABLE projects ADD COLUMN user_id TEXT "
                "REFERENCES users(id) ON DELETE SET NULL"
            )
        )
    connection.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_projects_user "
            "ON projects(user_id)"
        )
    )


def _v8_ai_slots(connection: Connection) -> None:
    """多 worker 的 AI 并发槽位：固定行 + 租约，行数由启动配置补齐。"""
    connection.execute(
        text(
            "CREATE TABLE IF NOT EXISTS ai_slots ("
            "slot INTEGER PRIMARY KEY, "
            "holder TEXT, "
            "expires_at TEXT, "
            "updated_at TEXT NOT NULL"
            ")"
        )
    )


def _v7_ai_cancel_flags(connection: Connection) -> None:
    """多 worker 的取消标记：请求 id + 过期时间。

    表很小、写入只在用户点「停止生成」时发生；过期行由 cancel() 顺带清理。
    """
    connection.execute(
        text(
            "CREATE TABLE IF NOT EXISTS ai_cancel_flags ("
            "request_id TEXT PRIMARY KEY, "
            "expires_at TEXT NOT NULL, "
            "created_at TEXT NOT NULL"
            ")"
        )
    )
    connection.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_ai_cancel_expires "
            "ON ai_cancel_flags(expires_at)"
        )
    )


MIGRATIONS: list[Migration] = [
    Migration(version=1, name="baseline", apply=_baseline),
    Migration(
        version=2,
        name="agent_run_final_answer",
        apply=_v2_agent_run_final_answer,
    ),
    Migration(
        version=3,
        name="batch_replace_and_revision_pins",
        apply=_v3_batch_replace_and_pins,
    ),
    Migration(
        version=4,
        name="project_status_and_tags",
        apply=_v4_project_status_and_tags,
    ),
    Migration(
        version=5,
        name="project_work_type_and_guidance",
        apply=_v5_project_work_type_and_guidance,
    ),
    Migration(
        version=6,
        name="users_and_sessions",
        apply=_v6_users_and_sessions,
    ),
    Migration(
        version=7,
        name="ai_cancel_flags",
        apply=_v7_ai_cancel_flags,
    ),
    Migration(
        version=8,
        name="ai_slots",
        apply=_v8_ai_slots,
    ),
]


def migrate(connection: Connection) -> int:
    """把库升级到 `CURRENT_SCHEMA_VERSION`，返回最终版本。

    幂等：已应用的迁移不重跑；版本号已达到目标的库几乎无开销（只读两次）。

    失败语义：某条迁移抛错时异常向上抛出，但**已成功的迁移不随之回滚**。
    调用方通常在外层 `engine.begin()` 里调用本函数，若整体回滚会让"已经
    改好的数据"和"记录下来的版本号"一起消失，下次启动重跑时基线又要重来。
    因此这里对每条迁移使用独立保存点（SAVEPOINT）：成功的部分释放，
    失败的那条回滚到自己的保存点后抛出。
    """
    from app.models import utc_now_iso

    _ensure_tables(connection)
    start = current_version(connection)
    done = applied_versions(connection)
    applied_now: list[int] = []
    for migration in MIGRATIONS:
        # 记账表是唯一权威：只要记录在，就绝不重跑。
        # 不能用 `version <= start` 判断——版本值损坏会被读成 0，
        # 那样所有迁移都会被当成"没跑过"而重复执行（撞主键）。
        if migration.version in done:
            continue
        if migration.version <= start:
            # 版本号越过它但没有记录：升级前的库或手工改过 version。
            # 补记一次而不重跑，避免对已迁移的数据再来一遍。
            _record(connection, migration, utc_now_iso())
            continue
        logger.info(
            "应用迁移 v%s（%s）", migration.version, migration.name
        )
        savepoint = connection.begin_nested()
        try:
            migration.apply(connection)
            _record(connection, migration, utc_now_iso())
            # 每条成功后立刻推进版本号：万一后一条失败，版本号如实停在
            # 已成功的那一条，而不是回落到 0 让人误以为整个库没迁移过。
            _set_version(connection, migration.version)
            savepoint.commit()
        except Exception:
            savepoint.rollback()
            raise
        applied_now.append(migration.version)

    target = max(
        [CURRENT_SCHEMA_VERSION] + [migration.version for migration in MIGRATIONS]
    )
    if current_version(connection) != target:
        # 只在版本确实落后时推进；库比代码新（回滚过 App）时不动它，
        # 降级会让下次升级重跑已跑过的迁移，是更危险的方向。
        if current_version(connection) <= target:
            _set_version(connection, target)
        else:
            logger.warning(
                "库的 schema_version=%s 高于本版本代码的 %s，不做降级；"
                "可能来自更新版本的 App。",
                current_version(connection),
                target,
            )
    if applied_now:
        logger.info("迁移完成，已应用：%s", applied_now)
    return target


def ensure_schema_version(connection: Connection) -> int:
    """只补版本号，不执行迁移。

    给「只读打开旧库」的场景用：例如读取归档头部时不能改动它。缺失时返回
    0，由调用方决定是否升级。
    """
    _ensure_tables(connection)
    return current_version(connection)