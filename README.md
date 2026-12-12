# CoolantProof 液冷机柜证据交割台

## 本机纯 Python 一键探测

要求 Python 3.11，无第三方依赖。在本目录执行：

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
PYTHONPATH=src python3 -m coolantproof demo
PYTHONPATH=src python3 -m coolantproof bench --items 2000
PYTHONPATH=src python3 -m coolantproof fuzz --iterations 40
PYTHONPATH=src python3 -m coolantproof verify
```

`verify` 复跑公开验收：结果 A 验证乱序、切批、逐条到达、等值重送、共同偏移和正增益下的分类、证据范围与规范计划保持一致，坏行按机柜隔离；结果 B 通过真实工单入口验证代际回拨后的领取、回执回件和重启读回。`--db` 可指定一个全新的 SQLite 路径以保留结果 B 的现场。

需要持久化示例时，把 `--db var/coolant.sqlite3` 加到 `demo` 或 `serve` 命令。HTTP 服务默认监听 `127.0.0.1:24390`：

```bash
PYTHONPATH=src python3 -m coolantproof serve --db var/coolant.sqlite3 --port 24390
curl http://127.0.0.1:24390/healthz
curl http://127.0.0.1:24390/routes
```

## 业务用途

一列液冷机柜共享供液歧管。每台机柜可以在同一时刻读取主回水探头和便携参考探头，并连同流量一起上报。值班员需要从原始记录判断热升来自真实负载还是单路探头偏置，再决定签发多少降载额度、隔离哪台机柜以及生成哪张现场工单。

系统默认提供两种可执行的容量策略：

- `wait`：等待整列共同基准，所有机柜保持原容量并生成整列复测单。
- `scoped`：先交割已有完整独立参考证据的机柜，其余机柜按缺证或探头复核处理。

`demo` 使用 `scoped` 跑通证据发布、降载单领取和回件，同时输出两种策略的容量差异。

## 输入约定

一次诊断的请求体包含 `row_id`、`generation`、`strategy` 和 `rows`。每条记录字段如下：

| 字段 | 含义 | 约束 |
|---|---|---|
| `rack_id` | 机柜标识 | 非空字符串 |
| `captured_at` | 采集时刻 | 必须带时区，统一转为 UTC |
| `supply_c` | 供液温度 | 数字，可带 `C` |
| `main_return_c` | 主回水温度 | 数字，必需 |
| `reference_return_c` | 便携参考回水温度 | 数字或缺失 |
| `flow_lpm` | 支路流量 | 非负数字，可带 `L/min` |
| `source` | 采集来源 | 同一机柜时刻的幂等键之一 |
| `revision` | 修订号 | 正整数，单调递增 |

缺失参考读数使用 `null`、`-` 或空串表示，不会当成零热升。同一业务键的等值重送幂等；相同修订但数值不同会被隔离；下一修订可替换上一修订。批量输入中的无效记录按条隔离、冲突机柜按台隔离，其余机柜照常诊断和交割。

## HTTP 业务入口

| 方法 | 路径 | 动作 |
|---|---|---|
| `GET` | `/healthz` | 健康检查 |
| `GET` | `/routes` | 路由清单 |
| `GET` | `/api/state` | 当前证据代与工单 |
| `POST` | `/api/readings/diagnose` | 发布证据、诊断并签发工单 |
| `GET` | `/api/orders/{id}` | 读取工单 |
| `POST` | `/api/orders/{id}/claim` | 按证据代、机柜、动作和班组领取 |
| `POST` | `/api/orders/{id}/complete` | 携带领取回执写入可幂等回件 |
| `POST` | `/api/generations/{id}/activate` | 切换或回拨证据代 |

诊断请求示例：

```bash
curl -X POST http://127.0.0.1:24390/api/readings/diagnose \
  -H 'Content-Type: application/json' \
  --data @examples/scenario.json
```

## 业务边界

- 配对差只使用同一条记录中的供液与回水值。
- 全列温度共同平移不改变机柜分类；所有读数乘同一正增益时热升按相同比例变化。
- 缺少完整参考路时不能签发热负荷降载额度。
- 无效记录与修订冲突按机柜隔离，坏项只影响自身，不扩大其他机柜的留置范围。
- 工单仅对当前活动证据代和登记机柜可领取，领取动作必须与工单一致。
- 回件必须携带领取回执；回执不匹配不改变容量或工单状态。
- 证据代回拨后，未领取的旧代工单拒绝领取，已领取的旧代工单仍按原代完成。
- 已完成工单的原回执在同一数据库重新打开后仍可读取。

## 模块结构

八个独立子包分别承担接入归一、配对矩、证据范围、冷热诊断、容量策略、持久账本、工单交割和不变量探测。详细调用关系见 `docs/DESIGN.md`，字段与状态约定见 `docs/SPEC.md`。

## 可选容器部署

项目只使用一个 `app` 服务，不依赖外部数据库或中间件。构建后可用以下命令启动：

```bash
docker compose up --build
docker compose exec -T app env PYTHONPATH=/app/src python3 -m unittest discover -s tests -p "test_*.py" -v
docker compose down --remove-orphans
```
