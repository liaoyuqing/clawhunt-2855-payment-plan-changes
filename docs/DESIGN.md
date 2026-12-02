# 设计说明

## 版本链而不是原地改

`payment_plan` 每一版是一行：`plan_version` 递增，`supersedes_id` 指向上一版，
旧行只把 `status` 从 `active` 改成 `superseded`，其余字段不动。这样任何对账、审计或
争议都能回到变更发生时的金额与到期日，不需要从日志反推。

`(contract_id, plan_version)` 唯一约束防止同一合同出现两个同号版本；变更日志写在被改版的旧计划id上，新版本id放在 after_json。并发改版时
`SELECT ... FOR UPDATE` 锁住当前 active 计划行，第二个请求会看到 `superseded` 并得到 409。

## 三类分期的判定口径

| 分期状态 | 判定 | revise 时 |
| --- | --- | --- |
| 已到账 | `received_cents > 0` | 原样迁入（含状态、已收金额、到期日） |
| 已开票未收款 | `invoiced_at` 非空 | 原样迁入（保留开票时间，财务口径不变） |
| 已逾期未收款 | `due_date < today` 且未收款未开票 | 默认原样保留；若 `new_terms` 显式列出该 seq，则按新条款重新排期 |
| 未到期未收款 | 其余 | 由 `new_terms` 重算 |

把「已逾期」默认归入保留而不是重算，是刻意的：逾期应收代表已经违约的债权，改版不应把它
悄悄挪到未来。调用方若确实要重排，必须在 `new_terms` 里显式点名该 seq，此时才允许覆盖金额
与到期日；而已到账、已开票的行无论是否点名都 422，保证已发生的资金与发票记录不可被改写。

## 提前退租的两个边界

- 退租日当天到期的分期不取消（`due_date > termination_date` 才取消），因为当天仍属租期。
- 已开票未收款的分期不取消：发票已开出，债权仍在，取消分期会让开票台账与计划不一致。
  这类分期留给押金/尾款结算流程处理。

## 事件为什么放 outbox

`deposit.release_requested` 与计划状态变更在同一事务里写入 `outbound_event`，避免「状态改了
但事件丢了」或「事件发了但事务回滚」。消费方（押金台账）按 `status = pending` 拉取，
幂等由 `(event_type, aggregate_id)` 唯一约束保证；重复 terminate 在业务层就返回 409，
根本走不到写事件那一步。

## 纯函数边界

`domain/versions.py` 只接收不可变快照与日期，返回新版本的分期草稿，不接触 session。
好处有两个：版本规则可以用 24 条无库用例覆盖（`tests/offline`），以及 revise 的
「哪些行保留、哪些行重算」可以在没有数据库的环境里被审计。

## 变更日志为什么要 diff_json

需求要求每次变更记录「变更类型、原因、操作人、前后差异 JSON」。只存 before/after 两份完整快照
虽然信息量大，但验收方与下游审计工具需要自己再算一遍差异，且容易漏掉「新增/删除的期次」。
因此 `domain/snapshots.py` 增加纯函数 `diff_states(before, after)`，输出固定的三分区结构：
`plan.changed`、`installments.added`、`installments.removed`、`installments.changed`，
未变化的键与期次不出现；三个写路径（revise / terminate / void）在写日志时都调用它并存入
`diff_json`。结构固定（空分区也保留键名），便于机器断言与前端直接渲染。

## 迁移可逆

`0001_payment_plan_change_versioning` 的 downgrade 按依赖反序删表与索引；
`0002_plan_change_diff` 只增加 `plan_change_logs.diff_json`（先带 server_default 回填存量行，再撤掉默认值），
downgrade 对应删列。`alembic downgrade base` 后库为空，再次 `upgrade head` 可完整重建；
`alembic check` 确认模型与迁移无漂移（见 `docs/checks/alembic-check.log`）。
