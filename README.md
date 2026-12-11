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

单独复演可在命令后加 `mint`、`inspect`、`trace`、`compare`、`cascade`、`reverse`、`recode`、`shelve`、`fetch`、`bench` 或 `handoff`。命令起临时本机服务，对起始和边界输入检查可观测结果。仓内不含额外依赖，正式自动化测试延后。

[字片格式及 HTTP 接口](docs/wire.md) · [反馈兼容表与现场处置卡](docs/handoff.md)

交接复演（真实本机服务、临时字片柜、全部合成请求合计 5 秒内）：

```bash
python3 -m boreline.handoff           # 复演并打印摘要
python3 -m boreline.handoff --write   # 重写 docs/handoff-records.md
python3 -m boreline.handoff --check   # 文档与实现不一致则失败
```
