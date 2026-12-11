# BOF 字片约定

## 外封

从零开始计算字节位置。首部依次是 4 字节 `42 4f 46 31`、1 字节代号（1 或 2）、2 字节大端无符号针位数量、4 字节大端无符号载荷字节数。首部之后是载荷，再跟一个 4 字节大端 CRC-32，覆盖首部与载荷。字片必须恰好结束。针位数量 1 至 16,384，针号小于针位数量，字片最多 131,072 字节。尾签只判断传输一致性。

直列（代号 1）逐输入保存 2 字节大端输出针号，输出必须出现且仅出现一次。环列（代号 2）依次保存环数，每环的长度及沿接线方向排列的针号。所有值为小端七位组无符号整数，高位标记后续组，使用最短表达。每环长度至少为 2，以最小针号开头，环之间按起点递增。针号不可出现两次，环尾连接环首，省略的针位视为直通。输入必须耗尽。单位接线的环数为零。

完全通过长度、CRC、内层及双射核验才会给出字片摘要。原件摘要是整片的 SHA-256。接线摘要是字节串 `boreline-map` 加一个零字节，再附上合法直列载荷所得的 SHA-256。字片柜按前者记录完整原件。相对环使用旧输出和新输出，方向为旧输出经原字片逆向追到输入，再由新字片到新输出。

## 交接件 BRH1

把整排夹具交给另一台工位时，每一站的**名字、顺序、所用那一代原件的身份**与确切 BOF 字节打包为一件文件，扩展名建议 `.brh`。标准路线为「大阶长环两代（环列代号 2、直列代号 1）、大阶疏环环列、大阶直通环列」依此顺序重复八次，共 32 站；四个原件块只存一份，整件固定 36,081 字节，满足 32 站整件 40 KiB（40,960 字节）上限。

所有整数大端。布局依次为：

- 首部 20 字节，`Struct(">4sBBHIII")`：4 字节标记 `42 52 48 31`（`BRH1`）、1 字节格式版本（=1）、1 字节保留标志（=0）、2 字节站数 N、4 字节站目段长度、4 字节块区段长度、4 字节整件总长（含末尾外封）。
- 站目段：N 条站记录首尾相接。每条为 2 字节名字 UTF-8 字节数（1 至 255）+ 名字字节 + `Struct(">HB32s32sH")` 的 69 字节定长体（2 字节站序，从 1 开始且必须等于交付位置；1 字节 BOF 代号 1 或 2；32 字节原件摘要；32 字节接线摘要；2 字节所引用原件块号）+ 4 字节本记录 CRC-32（覆盖该记录 CRC 字段之前的全部字节）。
- 块区段：原件块按首次被站记录引用的顺序排列并按原件摘要去重。每块为 4 字节 BOF 长度 + 32 字节整片 SHA-256 + 确切 BOF 字节 + 4 字节块 CRC-32（覆盖长度、摘要与 BOF）。同一路线重复使用同一原件的站各自保留一条站记录与站序，但共享同一块；接线相同而代号不同的两代 BOF 整片摘要不同，各自成为独立块、各有身份。
- 外封：末尾 4 字节 CRC-32，覆盖首部、站目段与块区段。

开件按「首部与总长闭合 → 逐条站记录 CRC、名字、站序与代号 → 逐块 BOF 全量核验（沿用本文件的外封、内层、双射规则）、SHA-256 与块 CRC → 站记录与块的原件摘要、代号、接线摘要交叉一致 → 整件外封 CRC」的顺序判定。任一环节失败都**整件拒收**，不返回任何站的字节：响应仍为 `ok:false`、机读 `code`、中文 `message`；有已知位置时返回 `offset`（交接件内的绝对字节位置；BOF 内层错误换算到整件位置，片内位置另存 `details.bof_offset`），`details.station` 或 `details.stations` 指出涉及的站。末站换成尾签有效但环内重复的坏片时，打包阶段即按 `duplicate_pin`（片内偏移 15、`details.station=32`）拒收；收件文件任一字节被改动时，由记录 CRC、块校验或外封检出并给出位置。打包与开件均不写字片柜，原柜已有回执不受影响。

命令行（仅标准库）：

```bash
python3 -m boreline.handover standard route.brh            # 生成 32 站标准路线件并打印报告
python3 -m boreline.handover verify route.brh              # 逐层核验，输出含每站 wire 的 JSON
python3 -m boreline.handover extract route.brh 32 s32.bof  # 按站序（从 1）取回确切 BOF
python3 -m boreline.handover pack out.brh --spec spec.json # 自定义站点；spec.stations 项可用
                                                           # name + wire(base64) / example / receipt
python3 -m boreline.handover pack out.brh --spec spec.json --cabinet .boreline/cabinet.sqlite3
```

`verify` 与 `pack` 遇到拒收时向标准输出打印 `Refusal.public()` JSON 并以退出码 2 结束；成功为 0。

## HTTP

基址 `http://127.0.0.1:18743/boreline/`。`GET api/examples` 列出样片键，`GET api/example/<key>` 给出 `wire`。`GET api/cabinet` 返回最近登记件。以下操作均 `POST api/<操作>`，请求为 UTF-8 JSON 对象，固定内容长度，请求体至多 1 MiB，`left` 和 `right` 是标准 Base64 表示的字片原件。

| 操作 | 输入 | 结果 |
|---|---|---|
| `mint` | `pins`，可选 `version`（默认 2） | 字片摘要和可重新提交的 `wire` |
| `inspect` | `left` | 可校验的字片摘要 |
| `trace` | `left`、`pin`、`side`（`in` 或 `out`） | 指定端针号在另一端的对应针号 |
| `compare` | `left`、`right` | 原件及接线的同异和相对错位环 |
| `cascade` | `left`、`right`，可选 `version`（默认 2） | 按左位后右位顺序的成品字片和原件摘要顺序 |
| `reverse` | `left`，可选 `version`（默认沿用） | 对调两端后的字片 |
| `recode` | `left`、`version` | 保持接线的另一代表示和来源摘要 |
| `shelve` | `left` | 原件回执及 `created` |
| `fetch` | `receipt`，64 位小写十六进制 | 已登记字片的确切字节 |
| `bench` | `left`、`rounds`（每轮含针号数组 `light` 和 `seen`） | 对每轮给出预期输出和缺失、额外读数 |
| `handover`（别名 `pack`） | `route:"standard"`（可选 `cycles`，默认 8）；或 `stations`：每项 `name` 加 `wire`（Base64 BOF）/`example`（内置样片键）/`receipt`（柜内回执） | `handover` 站表与块表元数据、`file`（BRH1 交接件 Base64） |
| `receive`（别名 `open`） | `file`（BRH1 Base64），可选 `shelve` 为真时把去重原件块登记入柜 | `handover` 核验报告、逐站 `stations`（含每站确切 `wire` 与摘要）、`registered` |
| `handover_station` | `file`、`order`（站序，从 1 开始） | 指定站的 `station` 元数据与该站 BOF 的 `artifact`、`wire` |

另有 `GET api/handover/standard` 返回与 `handover` 标准路线相同的 JSON，`GET api/handover/standard-file` 以 `application/octet-stream` 下载 `boreline-route-32.brh` 原始字节。

点亮集和实测集允许为空，各端单轮针号不得重复。每次 1 至 32 轮，点亮及实测合计至多 65,536 个针号。实测缺失或额外属于可解释读数，整个 HTTP 操作依然成功，`matches` 为假。

成功包含 `ok: true`。拒绝包含 `ok: false`、机读 `code`、中文 `message`，有已知字节位置时返回 `offset`。按首部、尺寸、尾签、内层的顺序判断。双份操作先核左位，随后核右位，两片阶数不同拒绝。字片与域规则拒收为 422，找不到字片柜原件为 404，柜体错误为 503。登记前拒收的字节没有回执也不会写入柜内。交接件拒收同样为 422：容器问题使用 `handover_magic`、`handover_size`、`handover_station_crc`、`handover_block_crc`、`handover_crc` 等代码，原件内层问题沿用 `duplicate_pin`、`crc` 等既有代码并在 `details.station` 指明站号；整票拒收不返回任何站字节。
