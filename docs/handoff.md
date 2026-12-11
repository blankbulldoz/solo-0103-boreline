# 反馈兼容表与现场处置卡

面向只拿得到工位响应的人（合作方值班、下一版接手工位的人）。本文件是规则；
逐条取证在 [handoff-records.md](handoff-records.md)，由
`python3 -m boreline.handoff --write` 从真实本机服务生成，不许手改。
机器可读版本在 `GET api/handoff`，随工位一起交付。

当前修订 **2**，字片字节代际 1 与 2，接单上限 128 KiB / 16,384 针。
一处实现变更随本修订交付：拒绝响应新增 `slot`（`left`/`right`），只在逐位核验
阶段出现；HTTP 状态码改由本表统一映射（见 `boreline/compat.py`）。
除 `slot` 外的既有字段与状态映射不变。

## 1. 只看响应怎么读

一条响应先分阶段，再分处置。阶段决定“能不能下结论”，处置决定“下一步做什么”。

| 阶段 | 什么时候 | 能确定的 | 不能确定的 |
|---|---|---|---|
| `request` | 接单或本机输入错误，`slot` 通常缺省 | 字片根本没进核验 | 字片本身好坏 |
| `envelope` | 首部、长度或尾签失败 | 字节没通过一致性校验 | 内层是否合法 |
| `inner` | 尾签已通过，内层或双射失败 | 字节传输完整，内容不合约定 | 是否有另一张同义片可用 |
| `joint` | 两片各自已通过核验 | 两片原件都有效 | 组合条件之外的任何事 |
| `cabinet` | 登记 / 取回 | 柜内状态 | 字片内容（登记前已核验过） |

读响应时按固定顺序用字段，**不要读中文 message**：

1. `ok`：`true` 成功，`false` 拒绝。失败绝不会以成功键表达。
2. `code`：失败原因，取值见第 4 节兼容表；本表只增不改不重用。
3. `http_status`：按 `code` 固定映射（400 / 404 / 408 / 413 / 422 / 503）。
4. `slot`：`left` 或 `right`，只在逐位核验阶段出现；单张操作也给 `left`。
5. `offset`：0 基字节位置，含义见第 3 节坐标类。

## 2. 处置卡

处置的判据是**证据是否在手**，不是“看起来像哪类故障”。

### A. 重传（`resend`）

- 需要的证据：`code` ∈ {`magic`,`frame_short`,`frame_size`,`frame_limit`(仅声明超限),
  `crc`}；`offset` 坐标类是 `header`/`received_end`/`declared_end`/`trailer`/`limit` 且自洽；
  `slot` 指出是哪一位。**失败停在尾签或之前**，从未进入内层。
- 动作：按原样重传同一原件。同一摘要两次在同一 offset 失败，才向供片方索取新介质。
- 不要做：不要请求“重做”，不要改 byte；`crc` 只说明传输一致性。

### B. 供片方重做（`remake`）

- 需要的证据：`code` 属于内层集合 {`dense_size`,`inner_short`,`inner_tail`,`integer`,
  `ring_count`,`ring_size`,`ring_order`,`duplicate_pin`,`pin_range`} 或 `width`；
  **尾签已经通过**；`offset` 落在载荷区间；`slot` 指出是哪一位。
- 动作：把 `offset` 与 `code` 转给供片方，按接线表重做该片。
- 不要做：不要重传同一字节来“再试一次”，内层不会因重传而改变。
- 特别地：只有 `crc` 失败、内层还没核验时，**不能**下“重做”结论。
  仅重算尾签后 `inspect` 仍会进入内层并给出内层 `code`（记录 R20），
  此时才按本条处置；内层通过才允许签收（记录 R31）。

### C. 查另一张片 · 右（`other_right`）

- 需要的证据：**左片单独核验成功的回执在手**（`artifact.receipt` 与 `artifact.identity`）；
  本次双片操作返回 `slot=right`。
- 动作：只查 / 只要求重做右片。左片本次已通过，不要重做左片。
- 不要做：没有左片成功回执时，不得把问题记到右片——这正是“把串接的右片问题
  记到左片上”漏掉的证据。

### D. 查另一张片 · 左（`other_left`）

- 需要的证据：本次双片操作返回 `slot=left`，说明核验停在左位；右位本次**没有结论**。
- 动作：先修左片；左片修好后重跑同一操作，才能判定右片。
- 例外：`code=joint_width` 时两片各自核验成功、只是阶数不同，双方回执都有效，
  处置是“换同阶的另一张片”（`other_pair`），不必重做任何一片。

### E. 先查柜内回执（`receipt`）

- 需要的证据：`receipt` 是 64 位小写十六进制；`code=receipt_missing` 且 HTTP 404。
- 动作：先查 `GET api/cabinet` 最近登记与交接单上的回执；未登记就补登记，
  已登记却取不回就查柜体。
- 不要做：回执形状不对（`receipt_shape`）时先改自己的抄写，**不要**当成柜里缺件。

### F. 修正请求（`request`）

- 需要的证据：`code` 属本机输入类，或 HTTP 400/413/408/422；不涉及字片内容。
- 动作：改请求 / 命令参数后重试。`input_frame` 说明请求体没还原成字节，
  核验尚未开始，不要据此判断字片好坏。

### G. 查柜体（`storage`）

- 需要的证据：`code=cabinet_integrity` 或 `cabinet`，HTTP 503。
- 动作：查柜体与服务状态。字片此前已核验，不要重做。

### 双片操作里怎么读 `slot`

`cascade` 与 `compare` 先核左位、再核右位。左位失败时右位**根本没被读**，
所以 `slot=left` 不等于“右片没问题”，只等于“本次没问到右片”。处置卡据此分派：

- `slot=right`：左片已有本次成功核验，处置是查右片，不重做左片。
- `slot=left`：先修左片并重跑同一操作，右片结论要等重跑之后。
- `joint_width`：两片各自成功，处置是换同阶的另一张片，不重做任何一片。

双片操作里 `slot` 与 `code` 同时出现时，`slot` 决定“查哪一张”，`code` 决定
“用哪种办法查”。单张操作也给 `slot=left`，但该值只表示“这一张”，不表示有另一张。

## 3. `offset` 坐标类

只给数字会误导；每个 `offset` 同时属于一个坐标类，接收端可以依赖“类”的语义。

| 坐标类 | 含义 | 典型 `code` |
|---|---|---|
| `header` | 11 字节首部内 | `magic`=0，`version`=4，`width`=5 |
| `received_end` | 已收字节之后的第一位置 | `frame_short`、`frame_size`（实收更短） |
| `declared_end` | 声明终点，仍落在实收字节内 | `frame_size`（实收更长） |
| `trailer` | 四字节尾签首字节 = 首部 + 声明载荷长 | `crc` |
| `payload` | 首部与尾签之间，可等于载荷终点 | 全部内层 `code` |
| `limit` | 固定 128 KiB 上限，不是本次请求里的字节 | `frame_limit`（7 或 131072） |
| `none` | 无单一位置，`offset` 省略 | `joint_width`、柜体与请求类 |

## 4. 兼容表

`slot` 列：`left/right` 表示随失败位给出；`both` 表示组合阶段；`none` 表示不适用。
“证据”列是该处置必须先在响应里看到的字段。

```text
python3 -m boreline.handoff           # 复演并打印摘要
python3 -m boreline.handoff --check   # 文档与实现不一致则失败
```

完整表由 `GET api/handoff` 返回（键 `codes`）。表中每一行都有固定的
`stage`/`coordinate`/`disposition`/`status`，换版时**只增行、不改既有行的含义**；
确需改含义时同时提升 `guide.revision` 并在交接单上注明。

当前未由复演记录覆盖的行是契约行（例如 `request_json`、`pulse_*`、
`cabinet_integrity`）：它们没有合成用例，但取值与状态映射同样受本表约束。

## 5. 换版后可以长期依赖的字段

完整清单由 `GET api/handoff` 的 `stable_fields` 返回。要点：

- 成功与失败只由 `ok` 区分；失败原因只由 `code` 区分，`code` 只增不改不重用。
- `http_status` 按 `code` 固定映射；新增 `code` 只会落在既有状态集合内。
- 拒绝的字节位置用 `offset` 表达，且总能归入第 3 节某一坐标类；无单一位置时省略。
- 双片操作失败时用 `slot` 表达是哪一位；单张操作给 `left`；组合阶段省略。
- `message` 是中文显示串，**不得**据文本分支；文本可随版本变化。
- `artifact.receipt` 是整片 SHA-256，登记与取回只认它；`artifact.identity` 是接线摘要，
  同一接线跨代（直列 / 环列）不变，用来判“同义不同原件”。
- `wire` 可原样重新提交；`stored.created` 区分新登记与重试命中；`stored.receipt`
  与 `artifact.receipt` 相同。
- `bench` 每轮独立解释，缺失与额外不跨轮并集；`comparison.same_bytes` 与
  `same_wiring` 必须分开解释。

## 6. 交接时必须带上的东西

1. 本文件与 `handoff-records.md`（同一修订号）。
2. `GET api/handoff` 的 JSON 快照，随工位版本一起存档。
3. 一份空柜演练记录：从空柜开始，按第 2 节顺序走完，至少包含
   “左片有效、右片异常”和“左片也异常”两分支，以及“仅尾签重做成功”分支。
