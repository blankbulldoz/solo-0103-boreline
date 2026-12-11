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

构建和真实入口复演：

```bash
python3 -m compileall -q boreline
python3 -m boreline.walkthrough
```

单独复演可在命令后加 `mint`、`inspect`、`trace`、`compare`、`cascade`、`reverse`、`recode`、`shelve`、`fetch` 或 `bench`。命令起临时本机服务，对起始和边界输入检查可观测结果。仓内不含额外依赖，正式自动化测试延后。

两代编解码的维护界面（代际注册表、单代载荷模块、选择点、复读接线闸门、原件/接线两套验收口径）见 [两代编解码维护手册](docs/codec-maintenance.md)。维护复演包含同义两代折列片、大阶长环、有效尾签坏片的兼容性矩阵，环列写片误改事故的拦截演练，以及四路并发交错核验登记 96 次（P95 ≤ 150 ms、拒绝码/坐标/取回原件与整理前 golden 逐项一致）：

```bash
python3 -m boreline.maintenance all        # 或 python3 -m boreline.walkthrough maintain
python3 -m boreline.maintenance drill       # 只跑“异接线出片必须被拦、直列照常”演练
python3 -m boreline.maintenance stress      # 只跑四路 96 次并发与 P95/golden 裁决
```

运行中的工位也提供 `GET /boreline/api/editions` 与网页“两代载荷表示 · 维护界面”面板。

[字片格式及 HTTP 接口](docs/wire.md) · [两代编解码维护手册](docs/codec-maintenance.md)
