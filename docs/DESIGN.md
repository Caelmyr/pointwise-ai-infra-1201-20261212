# CoolantProof 设计文档

## 1. 项目定位与核心目标

- 应用领域：AI Infra 与底层算法 - 无提示统计不变量排障
- 工程定位：对液冷机柜主路与参考路回水证据做归一、配对诊断、容量策略和工单交割。
- 目标场景：液冷机房值班员在部分参考证据缺失时，决定整列等待还是按机柜范围交割降载额度。

## 2. 系统模块划分与调用入口

| 子系统模块 | 核心职责 | 对外入口 | 核心实现 | 测试套件 |
|---|---|---|---|---|
| `manifold_intake` | 单位、时区、缺失值和修订归一 | `POST /api/readings/diagnose` | `src/coolantproof/manifold_intake/normalizer.py` | `tests/test_manifold_intake.py` |
| `paired_moments` | 同记录回水热升与稳定聚合 | CLI `demo` | `src/coolantproof/paired_moments/moments.py` | `tests/test_paired_moments.py` |
| `evidence_scope` | 按机柜检查主路/参考路支持范围 | CLI `demo` | `src/coolantproof/evidence_scope/evaluator.py` | `tests/test_evidence_scope.py` |
| `cooling_diagnosis` | 热负荷、探头偏置和缺证分类 | CLI `diagnose` | `src/coolantproof/cooling_diagnosis/diagnoser.py` | `tests/test_cooling_diagnosis.py` |
| `capacity_policy` | 整列等待或局部交割容量计划 | CLI `demo --strategy` | `src/coolantproof/capacity_policy/planner.py` | `tests/test_capacity_policy.py` |
| `dispatch_ledger` | SQLite 证据代、计划和工单持久化 | HTTP 服务 | `src/coolantproof/dispatch_ledger/store.py` | `tests/test_dispatch_ledger.py` |
| `workorder_service` | 领取、回件、幂等检查和错柜拒绝 | `POST /api/orders/{id}/claim` | `src/coolantproof/workorder_service/service.py` | `tests/test_workorder_service.py` |
| `invariant_probe` | 重排、切批、增益与线性基线探测 | CLI `bench` / `fuzz` | `src/coolantproof/invariant_probe/probe.py` | `tests/test_invariant_probe.py` |

依赖方向为接入与配对计算进入证据范围，再进入诊断和容量策略；账本只持久化计划与工单，工单服务负责动作资格。`invariant_probe` 位于应用汇总层，不反向依赖 HTTP 适配器。

## 3. 关键边界条件与防错设计

| 边界场景 | 潜在风险 | 项目设计 | 代码实现 | 验证 |
|---|---|---|---|---|
| 参考路部分缺失 | 缺证机柜被当成零偏置 | 按完整参考支持计数，缺支持只能生成补采单 | `evidence_scope/evaluator.py` | `tests/test_evidence_scope.py` |
| 大共同偏移 | 相近热升被大数平方误差掩盖 | 先按同记录求差，再在差值上聚合 | `paired_moments/moments.py` | `tests/test_paired_moments.py` |
| 同修订冲突 | 后到记录静默覆盖 | 等值重送幂等，异值冲突进入问题清单 | `manifold_intake/normalizer.py` | `tests/test_manifold_intake.py` |
| 证据代回拨 | 旧计划在回拨后继续被领取 | 领取时比较活动证据代 | `dispatch_ledger/store.py` | `tests/test_dispatch_ledger.py` |
| 回执重送 | 同一回件改变现场记录 | 相同回件返回原单，不同回件报冲突 | `dispatch_ledger/store.py` | `tests/test_dispatch_ledger.py` |

## 4. 核心一致性与工程不变式

- 任意乱序、切批和等值重送得到同一规范记录集。
- 共同温度偏移不改变配对热升；正增益只按相同比例改变热升。
- 缺参考路、零方差和全无效输入都有显式状态，不传播非有限值。
- 容量计划身份由证据代、策略和动作集确定；重复计算不产生不同计划。
- 工单动作绑定活动证据代、机柜和动作类型。

## 5. 当前范围与运行边界

- 纯 Python 3.11 标准库，SQLite 使用 WAL，HTTP 使用标准线程服务器。
- 当前默认提供 `wait` 与 `scoped` 两种显式策略，由入口传入并在回执中记录。
- 非目标包括真实硬件控制、自动阀调节和跨机房调度；这些动作需要通过新工单类型接入。
