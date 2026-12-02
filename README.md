# 会员空间平台 · 回款计划变更版本化（工单 2855）

回款计划的三类变更接口：补充协议改版（revise）、提前退租（terminate）、合同作废（void）。
每次变更都写一条不可变的 `plan_change_logs`，旧版本计划保留为 `superseded` 历史行，
新版本通过 `supersedes_id` 串成链；提前退租通过事务性 outbox 发出恰好一条
`deposit.release_requested` 事件。

技术栈：Python 3.11 / FastAPI / SQLAlchemy 2.0 / Alembic / PostgreSQL 16 / pytest。
金额一律整数分，日期一律 date，所有业务表带 `id`、`org_id`、`site_id`、
`created_at`、`created_by`、`updated_at`、`deleted_at`。

## 目录

```
app/
  auth.py                 签名令牌与角色依赖（X-Agent-Token / X-Org-Id）
  config.py               仅从环境变量读取配置，缺项启动失败
  db.py                   引擎与会话工厂（含 statement_timeout）
  models.py               payment_plan / payment_installment / plan_change_logs / outbound_event
  schemas.py              请求与响应模型
  domain/versions.py      纯函数：版本重算与差异摘要（不依赖 session）
  domain/snapshots.py     变更日志用的计划快照（纯函数）
  services/payment_plans.py  revise / terminate / void 三个状态迁移
  services/events.py      事务性 outbox
  api/finance.py          三个写接口 + 三个只读接口
alembic/versions/0001_payment_plan_change_versioning.py  初始迁移（可升降）
alembic/versions/0002_plan_change_diff.py                 变更日志新增 diff_json（可升降）
tests/                    真 PostgreSQL 16 用例（50 条，含 HTTP 层）
tests/offline/            无库纯函数与校验用例（24 条）
scripts/record_checks.py  逐条执行命令并把真实输出写入 docs/checks/
docs/checks/              机器可读证据（含 exit_code 与末行）
```

## 环境变量

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | 是 | 指向 PostgreSQL 16 实例；迁移、服务、数据库测试都读它 |
| `AGENT_TOKEN_SECRET` | 是 | 校验 `X-Agent-Token` 的 HMAC 密钥；缺失则进程拒绝启动 |
| `AGENT_TOKEN_TTL_SECONDS` | 否 | 令牌时钟容差，默认 300 |
| `STATEMENT_TIMEOUT_MS` | 否 | 单语句超时，默认 5000 |

仓库内不含任何连接串与口令；`DATABASE_URL` 只在运行时由环境提供。

## 安装与迁移

```
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
alembic check
```

预期：`alembic upgrade head` 依次执行 0001 与 0002（末行 `Running upgrade 0001_payment_plan -> 0002_plan_change_diff`）；
`alembic check` 末行 `No new upgrade operations detected.`。

回滚：`alembic downgrade base` 删除全部对象（四张表与七个索引），可再次 upgrade 回到 head。

## 启动

```
uvicorn app.main:create_app --factory
```

服务监听默认端口；健康检查 `GET /healthz` 返回 `{"status": "ok", "version": "0.1.0"}`。

## 测试

```
pytest tests/offline -q     # 24 passed，不需要数据库
pytest tests -q             # 74 passed，需要 DATABASE_URL 指向真实 PostgreSQL 16
```

fixture 先跑一次 `alembic upgrade head`，每个用例前 TRUNCATE 四张表，用例之间互不残留；
断言全部走真实 SQL 与真实 HTTP 客户端，不用 SQLite、不用 mock session。

## 接口

写接口都要求两个头：

- `X-Agent-Token: <agent_id>.<role>.<unix_ts>.<signature>`，签名是
  `HMAC-SHA256(AGENT_TOKEN_SECRET, "<agent_id>|<role>|<unix_ts>")` 的十六进制；
  角色来自签名，客户端无法用明文角色头提权。
- `X-Org-Id: <uuid>`，所有查询按 org_id 过滤，跨租户一律 404。

| 方法 | 路径 | 允许角色 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/finance/payment-plans/{id}/revise` | finance / ops_supervisor | 生成 version + 1 |
| POST | `/api/finance/payment-plans/{id}/terminate` | finance / ops_supervisor | 提前退租 |
| POST | `/api/finance/payment-plans/{id}/void` | finance / ops_supervisor | 合同作废 |
| GET | `/api/finance/payment-plans/{id}` | 三者（含 consultant 只读） | 计划与分期 |
| GET | `/api/finance/payment-plans/{id}/installments` | 三者 | 分期列表（含状态） |
| GET | `/api/finance/payment-plans/{id}/change-logs` | 三者 | 变更日志 |

`consultant` 调用任一写接口返回 403 `role_forbidden`。

### revise

请求体：

```
{
  "change_type": "expand",
  "reason": "补充协议 A-2026-04：扩租 40 个工位",
  "effective_date": "2026-04-01",
  "new_terms": [
    {"seq": 3, "amount_cents": 350000, "due_date": "2026-04-15"},
    {"seq": 4, "amount_cents": 350000, "due_date": "2026-05-15"}
  ]
}
```

响应是新计划的完整快照（`plan_version` 已 +1）。规则：

1. 已到账（`received_cents > 0`）或已开票（`invoiced_at` 非空）的分期原样迁入新版本，
   金额、状态、已收金额、开票时间、到期日全部不变，并记录 `carried_from_id` 指回旧行。
2. 已过到期日但仍未收款的分期默认也原样保留：它是逾期应收，不是可重算的未来条款；
   但若调用方在 `new_terms` 中**显式列出该 seq**，即视为重新排期，按新金额与新到期日写入，
   且不再记录 `carried_from_id`（旧行作为历史留在上一版本）。
3. 其余「未到期且未收款」的分期必须由 `new_terms` 重算；
   seq 命中已到账/已开票行、到期日早于今天、金额非正数都返回 422。
4. 旧计划置 `superseded`；`plan_change_logs` 记在旧计划 id 上，`after_json.new_plan_id` 指向新版本。
5. 每条日志同时写 `diff_json`（由 `domain/snapshots.py` 的 `diff_states` 计算）：`plan.changed` 只列真正变化的计划字段，`installments.added/removed/changed` 给出期次增减与逐字段变化，未变化的期次不会出现。

`diff_json` 形如：

```
{
  "plan": {"changed": {"plan_version": {"from": 1, "to": 2},
                       "total_cents": {"from": 400000, "to": 560000}}},
  "installments": {
    "added": [5],
    "removed": [],
    "changed": [{"seq": 3, "fields": {"amount_cents": {"from": 100000, "to": 120000}}}]
  }
}
```

### terminate

请求体 `{"termination_date": "2026-06-30", "reason": "..."}`：

- 到期日严格晚于退租日、且未收款未开票的分期置 `cancelled`；退租日当天到期的不动。
- 计划置 `terminated`，并写入一条 `deposit.release_requested` 事件，`payload` 含
  `plan_id`、`contract_id`、`termination_date`、`deposit_cents`、`currency`、`handled_by=deposit_ledger`。
- 事件与状态变更同一事务提交；`(event_type, aggregate_id)` 唯一约束兜底，重复调用返回 409 且不产生第二条。

### void

仅当计划内**没有任何** `received_cents > 0` 与 `invoiced_at` 记录时允许：计划与全部分期置
`voided`。存在任一收款或开票记录时返回 409 `plan_has_settlement_records`，且不写任何行。

## 错误码

| HTTP | code | 场景 |
| --- | --- | --- |
| 400 | `org_id_missing` / `org_id_invalid` | 缺 X-Org-Id 或不是 uuid |
| 401 | `token_missing` / `token_invalid` | 缺令牌、签名错、过期、角色未知 |
| 403 | `role_forbidden` | consultant 调写接口 |
| 404 | `payment_plan_not_found` | 计划不存在或不属于该 org |
| 409 | `plan_not_active` | 对 superseded / terminated / voided 计划再次变更 |
| 409 | `plan_has_settlement_records` | 有到账或开票记录仍要作废 |
| 422 | `revision_terms_invalid` | 新条款与保留分期冲突、日期越界、金额非法 |

## 验收标准对照

| AC | 落点 | 用例 |
| --- | --- | --- |
| 1. 扩租生成 v2，已到账分期金额与状态不变 | `services/payment_plans.py` revise 分支 + `domain/versions.py` | `tests/test_revise.py`（18 条） |
| 2. 有到账记录时作废返回 409 | `services/payment_plans.py` void 分支 | `tests/test_void.py`（9 条） |
| 3. 招商顾问调任一变更接口 403 | `auth.py` require_roles | `tests/test_auth.py`（11 条，含三条 consultant 节点） |
| 4. 退租后未收分期 cancelled + 1 条事件 | terminate 分支 + `services/events.py` | `tests/test_terminate.py`（9 条） |

## 证据

`docs/checks/` 下每个日志都由 `scripts/record_checks.py` 真实执行后写成 UTF-8：
命令、工作目录、开始时间、退出码、完整输出、末行。复跑：

```
python scripts/record_checks.py
```

日志会重写，因此任何一次复跑都能得到与代码当前状态一致的结果。
