# BOF 字片约定

## 外封

从零开始计算字节位置。首部依次是 4 字节 `42 4f 46 31`、1 字节代号（1 或 2）、2 字节大端无符号针位数量、4 字节大端无符号载荷字节数。首部之后是载荷，再跟一个 4 字节大端 CRC-32，覆盖首部与载荷。字片必须恰好结束。针位数量 1 至 16,384，针号小于针位数量，字片最多 131,072 字节。尾签只判断传输一致性。

直列（代号 1）逐输入保存 2 字节大端输出针号，输出必须出现且仅出现一次。环列（代号 2）依次保存环数，每环的长度及沿接线方向排列的针号。所有值为小端七位组无符号整数，高位标记后续组，使用最短表达。每环长度至少为 2，以最小针号开头，环之间按起点递增。针号不可出现两次，环尾连接环首，省略的针位视为直通。输入必须耗尽。单位接线的环数为零。

完全通过长度、CRC、内层及双射核验才会给出字片摘要。原件摘要是整片的 SHA-256。接线摘要是字节串 `boreline-map` 加一个零字节，再附上合法直列载荷所得的 SHA-256。字片柜按前者记录完整原件。相对环使用旧输出和新输出，方向为旧输出经原字片逆向追到输入，再由新字片到新输出。

## HTTP

基址 `http://127.0.0.1:18743/boreline/`。`GET api/examples` 列出样片键，`GET api/example/<key>` 给出 `wire`。`GET api/cabinet` 返回最近登记件。以下操作均 `POST api/<操作>`，请求为 UTF-8 JSON 对象，固定内容长度，请求体至多 1 MiB，`left` 和 `right` 是标准 Base64 表示的字片原件。

| 操作 | 输入 | 结果 |
|---|---|---|
| `mint` | `pins`，可选 `version`（默认 2） | 字片摘要和可重新提交的 `wire` |
| `inspect` | `left` | 可校验的字片摘要 |
| `trace` | `left`、`pin`、`side`（`in` 或 `out`） | 指定端针号在另一端的对应针号 |
| `compare` | `left`、`right`，可选偏移范围（见下） | 原件及接线的同异和相对错位环；给范围时追加刻度对齐搜索 |
| `align` | `left`、`right`，可选偏移范围（默认 -32..+32） | 只做刻度偏移搜索，返回 `alignment` 与含对齐结论的 `comparison` |
| `cascade` | `left`、`right`，可选 `version`（默认 2） | 按左位后右位顺序的成品字片和原件摘要顺序 |
| `reverse` | `left`，可选 `version`（默认沿用） | 对调两端后的字片 |
| `recode` | `left`、`version` | 保持接线的另一代表示和来源摘要 |
| `shelve` | `left` | 原件回执及 `created` |
| `fetch` | `receipt`，64 位小写十六进制 | 已登记字片的确切字节 |
| `bench` | `left`、`rounds`（每轮含针号数组 `light` 和 `seen`） | 对每轮给出预期输出和缺失、额外读数 |

点亮集和实测集允许为空，各端单轮针号不得重复。每次 1 至 32 轮，点亮及实测合计至多 65,536 个针号。实测缺失或额外属于可解释读数，整个 HTTP 操作依然成功，`matches` 为假。

成功包含 `ok: true`。拒绝包含 `ok: false`、机读 `code`、中文 `message`，有已知字节位置时返回 `offset`。按首部、尺寸、尾签、内层的顺序判断。双份操作先核左位，随后核右位，两片阶数不同拒绝。字片与域规则拒收为 422，找不到字片柜原件为 404，柜体错误为 503。登记前拒收的字节没有回执也不会写入柜内。

## 刻度偏移对照

默认的 `compare` 仍把两片针号当作同一套刻度，响应结构与旧版完全一致。当右片夹具两端相对左片整体旋了一格刻度（针号共同偏移并按针位数回绕）时，在 `compare` 请求中附带候选范围即可启用对齐搜索：

- `offset_range` 或 `candidate_range`、`search_range`、`range`：两个整数 `[下限, 上限]`，含端点；本轮验收范围为 `[-32, 32]`。
- 也可用 `offset_min` + `offset_max`（或 `min_offset`/`max_offset`）、显式整数数组 `candidates`，或单个 `offset`；`align: true` 使用默认 `[-32, 32]`。
- 不填任何偏移字段的 `compare` 严格按原口径返回，多请求并发时互不影响（搜索为纯函数，服务为线程式）。

候选刻度 `k` 的约定是：右片某处针号等于左片同位置刻度针号加 `k`（模针位数回绕），即右片两端共同偏了 `k` 格。对齐时对右片输入、输出坐标做同一共轭旋回：`B_align(p) = (B[(p+k) mod n] - k) mod n`。每个候选的改接针数是对齐后相对置换的非固定点数，也就是仍需改接的针数。

范围模式的 `comparison` 保留原口径四字段 `same_bytes`、`same_wiring`、`rings`、`moved`（`same_bytes` 仍只比整片原件摘要，不随对齐改变），并追加：

- `alignment.range`、`alignment.candidate_count`、`alignment.candidates`：每个候选的 `offset` 与 `rewired` 评分；
- `alignment.min_rewired`：最少改接针数；`alignment.best_offsets`：达到最小值的**全部**刻度（升序，并列时不得只取一个开返工单）；`alignment.best_offset` 为首个；`alignment.best_corrections` 是各刻度实际旋回格数（取负）；
- `alignment.best`：每个最佳刻度各自的 `{offset, rewired, moved, rings}`，其中 `rings` 是对齐后仍然存在的错位环（方向与原对照一致，位于对齐后的公共刻度坐标）；`alignment.rings` 为唯一最佳时的残余环，并列时取升序首个，逐刻度结果看 `best`；
- 扁平便捷字段 `best_offsets`、`best_offset`、`min_rewired`、`aligned_rings` 与 `alignment` 同义。

8192 针、65 个候选的整轮搜索为 O(候选数 × 针位数)，本机约 0.03 秒，连同 HTTP 与编解码应在 1 秒内完成。大阶长环（8192 针单环）对整刻度旋转不变时，范围内所有刻度可能并列最佳，`best_offsets` 会列出全部 65 个。非法范围（非整数、下限大于上限、候选过多）返回 `offset_range` 结构化拒绝。`python3 -m boreline.walkthrough align` 起真实本机服务复演稀疏偏 9、300/301 互换、长环并列与并发原口径对照。
