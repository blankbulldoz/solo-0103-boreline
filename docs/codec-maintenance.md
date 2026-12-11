# 两代编解码维护界面与验收口径

面向接手孔列（Boreline）读片规则的维护工程师。本文说明两代字片载荷表示
在哪里选择、各自的维护边界、制片后由哪一步保障复读接线，以及核验、制片、
换版、字片柜共同遵守的“原件口径 / 接线口径”。配套可运行复演：

```bash
python3 -m compileall -q boreline
python3 -m boreline.walkthrough          # 十个工位操作的真实 HTTP 复演（整理前后一致）
python3 -m boreline.maintenance all      # 兼容性矩阵 + 维护事故演练 + 四路 96 次并发压测
python3 -m boreline.walkthrough maintain # 同上维护复演的 walkthrough 入口别名
```

只跑单项：`python3 -m boreline.maintenance compatibility|drill|stress`。

## 1. 两代载荷表示总览

| 代号 | 代际 | 维护模块（单独维护这一代只改这里） | 载荷形状 | 内置样片 |
|---|---|---|---|---|
| `1` | 直列（第一代，key=`dense`） | `boreline/dense.py` | 逐输入 2 字节大端输出针号，载荷恰为 `2×width` 字节，输出全域唯一 | `alpha-flat`（折列同义片，31 字节） |
| `2` | 环列（第二代，key=`ring`，默认） | `boreline/sparse.py` ＋ `boreline/varword.py` | 七位组最短无符号整数：环数 → 每环长度与环上针号；环长≥2、最小针开头、环间起点递增、针号互斥、输入耗尽，省略针位直通 | `alpha`（折列夹具，23 字节）、`dense`（8192 针大阶长环，16274 字节）、`sparse`（大阶疏环，24 字节） |

外封、CRC 尾签、HTTP 接单、接线模型、追针、对照、串接、字片柜与台架核对
都不随代际变化；代际差异被收敛在 `boreline/editions.py` 的注册表中。

`GET /boreline/api/editions` 返回注册表的只读口径（代号、名称、载荷约定、
三个选择点、维护模块、复读闸门说明）；工位网页在操作区下方新增
“两代载荷表示 · 维护界面”面板展示同一内容。

## 2. 维护界面契约：`boreline/editions.py`

每一代是一个 `EditionCodec`，只声明两个载荷函数：

```python
EditionCodec(
    version=1, key="dense", name="直列 · 第一代",
    owner="boreline/dense.py",
    decode=read_dense,     # (payload: memoryview, width: int) -> Wiring
    encode=write_dense,    # (wiring: Wiring) -> bytes（规范载荷）
)
```

- **`decode`**：外封尺寸与 CRC 已由 `boreline/frame.open_frame` 验过，
  它只解析本代载荷并完成内层字段、最短整数、环次序与双射核验。所有拒收
  抛 `boreline/faults.py` 的 `Refusal(code, message, offset)`；`offset`
  必须是**整片从零起的字节位置**（首部 `HEADER.size = 11` 字节，
  `Cursor.offset = HEADER.size + 载荷游标`）。
- **`encode`**：把已核验 `Wiring` 写成规范载荷（最短整数、约定环序），
  不得改变接线。编码结果随后还要过第 4 节的复读闸门，所以即使写出规则
  被误改也不会流出错误字片。

分派只有两处，全部经过注册表：

- 核验：`boreline/codec.py::verify(raw)` → `open_frame` →
  `editions.decode_payload(envelope.version, ...)`。
- 制片/派生：`boreline/codec.py::make(wiring, version)` →
  `editions.encode_payload(version, wiring)` → 封帧 → 复读。

**单独维护某一代的规程**：只修改对应模块（直列改 `dense.py`；环列改
`sparse.py`/`varword.py`），保持上述函数签名、拒收码与坐标不变；然后依次
运行 `compileall`、`walkthrough` 全量与 `maintenance all`。若维护有意改变
字节向量或拒收坐标，必须同步更新 `docs/wire.md`、
`boreline/maintenance_golden.json` 与本文第 7 节的基线表，并在交接记录中
写明——这些是工位验收口径，不允许随代码漂移。

**新增第三代**（例如新的压缩表示）：在 `frame.py` 的代号校验放行新代号、
在 `editions.REGISTRY` 登记一个 `EditionCodec`、在 `examples.py` 与网页
下拉中加入选项、更新 `docs/wire.md`。此后核验、制片、串接、反向、换版、
登记、取回自动经过同一分派与同一复读闸门，无需改动操作层与柜体。

演练或测试可使用 `editions.replace_encoder(version, encoder)` 上下文临时
替换某一代的写片规则，退出时（含异常）自动还原；`maintenance.py` 的
`drill` 即用它在真实 HTTP 服务上注入维护事故。

## 3. 这一代在哪儿选中（选择点确认）

同一张字片的代际由**字节代号**唯一决定；请求侧的 `version` 只决定
**新产物**用哪一代，二者不要混淆：

1. **收片核验**：外封第 5 个字节（从零偏移 4）是代号。`open_frame`
   依次校验魔数（偏移 0）、代号∈{1,2}（坏代号 `version`@4）、
   针位数量 1..16384（`width`@5）、声明长度与实际终点、CRC 尾签
   （`crc`@`11+载荷长度`）。通过后 `verify` 按该代号分派，任何入口
   （inspect/trace/compare/cascade/reverse/recode/shelve/fetch/bench）
   都走同一条核验链。
2. **制片**：`POST api/mint` 的可选 `version`（缺省 2）经
   `operations.Workbench.mint` → `make` 选择编码器；网页
   `#version` 下拉（`web/operations.js` 的 `versioned` 集合同时给
   mint/cascade/reverse/recode 注入该字段）。
3. **换版**：`POST api/recode` 必须带目标 `version`，来源片仍先完整
   核验；`reverse` 的 `version` 缺省沿用来源代；`cascade` 的
   `version` 缺省 2。
4. **工位展示**：核验回执返回 `artifact.version`；字片柜最近件显示
   “第 N 代”；维护面板与 `api/editions` 列出每代的选择点与负责人模块。

## 4. 哪一步保障复读后的接线（制片闸门）

`codec.make` 的固定步骤是：

```text
Wiring.checked(请求针号)           # 双射：范围 + 每输出唯一
  → editions.encode(version)      # 按当前维护中的代写片规则出载荷
  → frame.seal(...)                # 加 11 字节首部与 CRC-32 尾签
  → verify(整片)                    # 外封/尾签/内层/双射完整复读
  → result.wiring == 目标 Wiring ?  # 接线身份比对
       相等 → 返回 Verified（含两重摘要）
       不等 → Refusal("wiring_roundtrip", …)  # HTTP 422 结构化拒收，无 wire
```

这是“写片规则维护改动后，复读接线是否仍正确”的唯一强制步骤，
`mint`、`cascade`、`reverse`、`recode` 四条出片路径全部经过它；
字片柜与成品接口只接收 `Verified` 结果。整理前该闸门不匹配时抛
`RuntimeError`，HTTP 处理器来不及回结构化响应，客户端表现为
`RemoteDisconnected`（证据保存在 `maintenance_golden.json` 的
`pre_reorg_mutant_gate`）；整理后统一为 `wiring_roundtrip` 拒收，
事故演练 `drill` 对该行为做了端到端断言。

注意两种“合法但不同”的区分，这是验收口径的关键：

- **来片核验**只对字节负责：一张外封、尾签、内层、针位数全合法但接线
  与某预期不同的字片，`inspect` 应当成功，并给出它自己的接线摘要
  （演练中事故片 `be59bf9b…` / 接线摘要 `8e2aa9f7…` 即如此）。
- **制片出片**还要对请求意图负责：同一条被误改的环列写规则在
  `mint` 路径上必须被第 4 节闸门拦下（`422 wiring_roundtrip`，
  响应不含 `wire`/`artifact`），直列一代在事故期间仍产出与
  `alpha-flat` 逐字节相同的正常片。

## 5. 工位现有的两套验收口径

### 5.1 原件口径（字节身份，字片柜与回执使用）

- 原件摘要是**整片 BOF 字节**的 SHA-256（含首部、载荷、尾签），即
  `Verified.receipt`；`GET api/fetch` 的 64 位小写十六进制回执就是它。
- 字片柜 `cabinet.py` 以 `receipt UNIQUE` 单事务写入精确 BLOB；
  重复登记同一原件走 `ON CONFLICT DO NOTHING`，返回同一回执且
  `created=false`。并发四路登记同一批原件时，每个回执恰好一次
  `created=true`（压测断言）。
- 取回时先核对 `sha256(柜内字节) == receipt`，再 `verify(raw)` 完整
  复验；摘要不符发 `cabinet_integrity`（503），未知回执发
  `receipt_missing`（404）。
- **同义不同代是不同原件**，可各自入柜、各自取回：折列环列片回执
  `0c243eab…68215`（23 字节）与直列同义片回执
  `b3f15c78…eeed39`（31 字节）在同一柜中并存，取回字节逐片相等。

### 5.2 接线口径（语义身份，对照/换代/串接使用）

- 接线摘要是字节串 `b"boreline-map\0"` 后接**合法直列载荷**
  （`struct.pack(f">{width}H", *destinations)` 大端全量输出）的
  SHA-256，即 `Wiring.identity`，与用哪一代表示无关。
- 同义两代的接线摘要必须相同：折列对均为
  `af5fdcc9…bef44`；8192 大阶长环（二代 `dense`）为
  `31bc50ec…63d23`，换直列（16399 字节）后不变，且
  直列→环列 `recode` 逐字节回到原 `dense` 片
  （回执 `36e44898…05e6`，16274 字节）。
- `compare` 分别报告 `same_bytes`（原件回执相等）与
  `same_wiring`（接线摘要/相对环为空），相对错位环按
  “旧输出经原字片逆向追到原输入，再由新字片到新输出”计算。

### 5.3 拒收优先级与坐标口径

判断顺序固定为**首部 → 尺寸 → 尾签 → 内层**；双份操作先核左位再核
右位，阶数不同发 `joint_width`。整理后下列向量与初始提交完全一致
（由 `maintenance_golden.json` 冻结，压测 96 项逐次比对整份拒绝体）：

| 样片 | 层 | 代码 | 坐标 offset |
|---|---|---|---|
| `magic`（魔数改坏） | 首部 | `magic` | `0` |
| `short`（短尾，22 字节） | 尺寸 | `frame_size` | `22`（`min(实际长度, 声明终点)`） |
| `checksum`（末字节翻转） | 尾签 | `crc` | `19`（=11+载荷 8，尾签起点） |
| `inner`（尾签有效，环内针 1 重复） | 内层 | `duplicate_pin` | `15` |
| `integer`（尾签有效，整数 `80` 截断） | 内层 | `inner_short` | `15` |
| `order`（尾签有效，环次 `[2,1]` 逆序） | 内层 | `ring_order` | `14` |

HTTP 层对左/右位核验失败会给中文消息加 `左位 · ` / `右位 · ` 前缀，
代码与坐标不变；`maintenance` 的 golden 比对连消息全文一并核对。

## 6. 维护演练复演内容（`boreline/maintenance.py`）

### 6.1 兼容性矩阵（`compatibility`，34 项断言）

- 同义两代折列夹具：`alpha`（环列 v2）与 `alpha-flat`（直列 v1）
  接线摘要相同、回执不同；`compare` 得
  `{same_bytes:false, same_wiring:true, rings:[], moved:0}`；
  双向 `recode` 与两代 `mint` 均逐字节复现内置片。
- 大阶长环 `dense`：8192 针单环、二代 16274 字节；换直列 16399
  字节、接线摘要不变、再换回逐字节一致；大阶疏环 `sparse`（24 字节、
  两个互换环）同样往返。
- 有效尾签下的坏片 `inner/integer/order`：先 `open_frame` 证明 CRC
  通过，再由 HTTP 核验得到第 5.3 节的代码与坐标。
- 两代同义片分别 `shelve` 后 `fetch`，取回 Base64/字节与原样一致。

### 6.2 维护事故演练（`drill`，16 项断言）

1. 构造故障环列写规则 `faulty_ring_writer`：把 alpha 目标
   `[1,2,0,4,3,5,6,7]` 中两个直通针的输出边互换，产出合法双射
   `[1,2,0,4,3,6,5,7]` 的规范环列载荷（三环 `[0,1,2]`、`[3,4]`、
   `[5,6]`），封出 26 字节事故片
   `be59bf9b836d93ddc0d433096cc17d3bf37705c826b67ec06fb3481063760b64`，
   接线摘要 `8e2aa9f7…fa2d0`，与目标 `af5fdcc9…ef44` 不同；
   `open_frame` 与 `verify` 证明外封/尾签/内层/针位数全合法。
2. 事故片作为**来片** `inspect` 返回 200 与它自己的摘要
   （核验口径不越权判意图）。
3. 用 `editions.replace_encoder(2, faulty_ring_writer)` 注入误改规则，
   经真实 HTTP `POST api/mint` 制片：返回 **422 `wiring_roundtrip`**
   结构化拒绝，无 `wire`；`recode` 到第 2 代同样被拦。
4. 同一事故窗口内 `version=1` 直列制片返回 200 且字节恰为
   `alpha-flat`（31 字节，回执 `b3f15c78…`），直列核验身份不变——
   单代维护隔离成立。
5. 退出注入后环列制片/换版立即恢复 `alpha` 原字节
   （回执 `0c243eab…`），演练柜 `recent` 为空。

### 6.3 四路 96 次并发核验登记（`stress`，396 项断言）

- 4 个线程经 `Barrier` 同时起跑，从共享队列领取 96 项；语料按
  `i % 4` 交错：`long=dense`（大阶长环）、`syn=alpha`（正常同义折列
  片）、`short=short`（短尾）、`inner=inner`（有效尾签内层坏片），
  每族 24 项；每项依次真实 HTTP `inspect` 与 `shelve`，共 192 次往返。
- 每次往返单独计时，最近秩 P95 写入报告；单次 HTTP 往返 P95 与每个
  “核验+登记”交错项的复合往返 P95 都断言 `≤ 150 ms`。
  本机（Python 3.11 标准库 `ThreadingHTTPServer` + SQLite WAL、
  回环）多次复跑实测单次 P95 约 **12–19 ms**、复合 P95 约 **20–30 ms**、
  单次最大约 47 ms、整轮约 0.3 s，相对 150 ms 上限有近一个数量级余量；
  阈值断言在每次运行中强制执行，重复 5 次压测全部通过。
- 每个记录与整理前 golden 逐项比对：成功片的
  `version/bytes/receipt/identity/width` 完全一致；两类坏片的整份
  拒绝体（`code/offset/message`）完全一致；并发登记每个回执恰好
  一次 `created=true`，重复登记回执不变。
- 运行内 `fetch` 与关闭服务后用同一临时柜重启新服务实例的
  `fetch` 都取回与 golden 相同 SHA-256 的确切原件；重启后
  `api/cabinet` 最近件恰为两个正常语料原件。

golden 文件 `boreline/maintenance_golden.json` 捕获自重构前初始提交
`4ca8468 Initial Boreline workbench` 的同一 workload（含基线 P95
13.249 ms 与整理前事故闸门的 `RemoteDisconnected` 证据），
`maintenance.py` 每次运行都加载它做“整理前后一致”的裁决。

## 7. 交接验收清单（接手人每次改动后照做）

```bash
python3 -m compileall -q boreline
python3 -m boreline.walkthrough            # 十个工作流全部 OK，向量见 README/本文
python3 -m boreline.walkthrough maintain   # 或 python3 -m boreline.maintenance all
```

- 十个 walkthrough 子命令逐行输出 JSON 且进程退出码 0；
  `maintenance all` 输出 `"ok": true`、三个套件 `failures` 均为空、
  `stress.evidence.latency.p95_ms <= 150`。
- 如只改某一代载荷表示：确认 `api/editions` 中该代 `owner` 模块与
  实际改动一致；用 `drill` 的注入方式（或自写 `replace_encoder`
  用例）验证错写规则仍被 `wiring_roundtrip` 拦下、另一代不受影响。
- 不要让任何未通过 `verify` 的字节进入 `shelve`/成品响应；不要把
  接线摘要与原件摘要混用；不要修改 golden 中的码/坐标而不更新
  `docs/wire.md` 与本文件第 5.3 节。
- 工位是纯本机标准库服务，正式自动化测试仍按项目约定延后；上述真实
  HTTP 复演就是当前的验收入口，写入只发生在临时字片柜
  （日常手跑服务默认柜为 `.boreline/cabinet.sqlite3`，可用
  `--cabinet` 隔离）。
