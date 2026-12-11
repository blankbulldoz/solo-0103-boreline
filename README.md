# 孔列

孔列是夹具字片收件工位。把左右输入从内置样片换成手头字片，即可核验原件、追针、对照、串接、换代、取回或复核一轮轮点亮记录。

需要 Python 3.11 或更新版本，只使用标准库。进入目录后运行：

```bash
python3 -m boreline.server
```

浏览器打开 `http://127.0.0.1:18743/boreline/`。服务绑定回环地址，默认把已核验字片保存在 `.boreline/cabinet.sqlite3`。可用 `--port`、`--cabinet` 选择单独的监听端口和字片柜。退出进程使用 Ctrl+C。

- 在左右输入位选择内置字片或上传 `.bof` 文件。右位用于对照和串接，串接先通过左位。
- 在「制片」输入以 JSON 数组表达的输出针号。第一项是输入 0 的输出。成品可装入任一输入位或保存为文件。
- 追针可以选输入端或输出端。点亮输入填写 `[0,2]|[1,3]`，每个竖线前后是一轮 JSON 数组。实测栏按轮填写读到的输出集合。
- 登记回执中的原件摘要可用于原件取回，在浏览器关窗后依然有效。最近件列表显示最近 12 件。
- 「整排夹具交接件」把每站的名字、顺序和所用那一代原件身份连同确切 BOF 打成一件 `.brh`（BRH1）文件：网页可一键生成题目规定的 32 站路线（大阶长环两代、大阶疏环环列、大阶直通环列重复八次，整件 36,081 字节 ≤ 40 KiB）并下载；另一端在同一面板打开文件即可逐层核验、逐站下载字节相同的 BOF，也可勾选登记到本柜。末站坏片或文件被改动时整件拒收并显示站号与字节位置。

构建和真实入口复演：

```bash
python3 -m compileall -q boreline
python3 -m boreline.walkthrough
```

单独复演可在命令后加 `mint`、`inspect`、`trace`、`compare`、`cascade`、`reverse`、`recode`、`shelve`、`fetch`、`bench` 或 `handover`。命令起临时本机服务，对起始和边界输入检查可观测结果。仓内不含额外依赖，正式自动化测试延后；交接件另有 `python3 -m unittest discover -s tests` 覆盖格式、逐字节篡改定位与 HTTP/CLI 场景。

整排交接件也可直接用命令行：

```bash
python3 -m boreline.handover standard route.brh           # 生成 32 站标准路线件
python3 -m boreline.handover verify route.brh              # 核验并输出逐站身份
python3 -m boreline.handover extract route.brh 1 s1.bof   # 按站序取回确切 BOF
```

字节布局与 `handover`、`receive`、`handover_station` 接口见 [字片格式及 HTTP 接口](docs/wire.md)。
