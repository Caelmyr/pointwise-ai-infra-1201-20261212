# CoolantProof 接口与状态规范

## 遥测记录

`POST /api/readings/diagnose` 接收以下对象：

```json
{
  "row_id": "row-r7",
  "generation": "v1",
  "strategy": "scoped",
  "parent": null,
  "rows": []
}
```

每条 `rows` 记录必须包含 `rack_id`、`captured_at`、`supply_c`、`main_return_c`、`flow_lpm`、`source` 和 `revision`。`reference_return_c` 可为 `null`。时刻必须能解析为带时区 ISO 8601；输出统一为 UTC。

## 证据状态

| 状态 | 业务含义 | 默认动作 | 可签发容量 |
|---|---|---|---|
| `heat_load` | 主路和参考路热升一致 | `reduce_capacity` | 有，按热升和流量计算 |
| `probe_bias` | 主路与参考路差异超过配置边界 | `inspect_probe` | 有，只按参考路支持范围计算 |
| `missing_reference` | 参考路记录不完整 | `collect_reference` | 0 |
| `insufficient` | 配对样本不足 | `collect_reference` | 0 |
| `isolated` | 无效必填读数或修订冲突被隔离 | `review_evidence` | 0 |

`row_state` 为 `complete`、`partial`、`blocked` 或 `empty`。最后两种状态不应被解释为整列已验真。

## 部分证据隔离

批量输入中某一条记录无效时只隔离该记录；某台机柜出现同键同修订异值或修订跳号冲突时隔离该机柜。被隔离机柜以 `isolated` 状态进入诊断报告并记录隔离原因，其他有完整证据的机柜仍完成诊断和交割，未受影响机柜的释放范围不因坏行扩大。等值重送幂等；合法下一修订替换旧值；同修订异值不会静默覆盖，冲突取值与输入顺序无关。

诊断报告包含机柜分类、主/参考两路热升、配对数、证据代、隔离原因、容量范围（`capacity_range_kw`，下界为 0，上界为可签发额度）以及释放与留置机柜。

## 容量策略

`wait` 不释放任何机柜容量，生成一张范围为本列的行为 `row_baseline` 的工单。`scoped` 只为 `heat_load` 和 `probe_bias` 机柜签发容量，并为每台机柜生成对应动作。

`CapacityPlan.plan_id` 对相同的行、证据代、策略与动作保持不变。不同策略或动作内容得到不同计划。

## 工单状态

工单从 `pending` 进入 `claimed`，再进入 `completed`。

- 只有活动证据代的工单可以领取。
- 请求中的 `rack_id` 与 `action` 必须与工单一致。
- 同一班组重复领取返回原领取回执。
- 未领取工单不能完成。
- 回件必须携带领取时取得的回执；回执不匹配不改变容量或工单状态。
- 相同完成说明重送返回原工单；不同说明报冲突。
- 证据代回拨后，未领取的旧代工单不能再领取；已领取的旧代工单仍按原代完成。

## HTTP 响应

- `200`：读取或动作成功。
- `201`：证据发布、诊断和计划签发成功。
- `404`：工单或证据代不存在。
- `409`：过期代、错柜、重复冲突或请求业务条件不成立。

所有错误返回 `{"error": "描述"}`。

## 持久化

生产运行使用 SQLite WAL。数据库含证据代、计划与工单三组表。证据代的 payload 摘要用于同代幂等；活动代通过单一索引保证唯一。关闭并重新打开同一路径后，工单和原回执仍可读取。
