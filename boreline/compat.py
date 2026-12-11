"""The versioned feedback contract: refusal codes, handling and stable fields.

This module is deliberately dependency free. `boreline.server` serves it at
`GET api/handoff`, and `boreline.handoff` replays every covered row against a
real local service. Changing a code, a coordinate class or a status mapping
here is a compatibility decision and must bump GUIDE["revision"].
"""

GUIDE = {
    "guide": "boreline-feedback/1",
    "revision": 2,
    "wire_formats": [1, 2],
    "api": "POST /boreline/api/<操作>",
    "evidence_budget_seconds": 5.0,
    "request_timeout_seconds": 5.0,
}

STAGES = {
    "request": "接单或本机操作输入，字片尚未进入核验",
    "envelope": "外封（标记、代号、尺寸、尾签），字节未完成一致性校验",
    "inner": "外封与尾签已通过，内层字节或双射不合约定",
    "joint": "两片各自已通过核验，组合条件不成立",
    "cabinet": "字片柜登记或取回",
}

# What kind of byte the `offset` points at. Receivers may rely on the class,
# not just the number.
COORDINATES = {
    "header": "11 字节首部内的字节位置",
    "received_end": "已收到字节之后的第一位置",
    "declared_end": "声明终点（仍落在已收字节内）",
    "trailer": "四字节尾签的首字节",
    "payload": "首部与尾签之间的载荷位置，可等于载荷终点",
    "limit": "固定的 128 KiB 接收上限，不是本次请求内的字节",
    "none": "本拒绝没有单一字节位置（省略 offset）",
}

DISPOSITIONS = {
    "resend": ("重传", "重传同一原件；同一摘要两次同点失败后向供片方索取新介质"),
    "remake": ("供片方重做", "请供片方按接线表重做该片；重传不会修复内层"),
    "other_right": ("查另一张片 · 右", "只查右片；左片本次已核验通过，不要重做左片"),
    "other_left": ("查另一张片 · 左", "先查左片；右片本次未核验，左片修复后重跑才能判定右片"),
    "other_pair": ("查另一张片", "换同阶的另一张片再对照；两片原件都有效，不必重做"),
    "receipt": ("先查柜内回执", "先查柜内回执与登记记录，再决定补做或补登记"),
    "request": ("修正请求", "修正本机请求或命令参数后重试；不是字片故障"),
    "storage": ("查柜体", "查柜体与服务状态；不要重做字片"),
}

# Evidence required before a receiver may take the disposition. These are the
# fields the operator must have seen, not prose to interpret.
DISPOSITION_EVIDENCE = {
    "resend": "code ∈ {magic, frame_short, frame_size, frame_limit(仅声明超限), crc}；"
              "offset 坐标类为 header/received_end/declared_end/trailer/limit 且自洽；"
              "slot 指出是哪一位。失败停在尾签或之前，从未进入内层。",
    "remake": "code 属于内层集合；尾签已通过，因此字节传输一致；offset 落在载荷区间；"
              "slot 指出是哪一位。仅有 crc 失败时不得要求重做。",
    "other_right": "左位单独核验成功的回执（receipt 与 identity）在手；本次双片操作返回 slot=right。"
                   "没有左位成功回执时不得把问题记到右片。",
    "other_left": "本次双片操作返回 slot=left，说明核验停在左位；右位本次没有结论。"
                  "若 code=joint_width，则两片各自核验成功、只是阶数不同，回执双方都有效。",
    "other_pair": "两片 inspect 均成功且 receipt 均在手；code=joint_width。",
    "receipt": "receipt 为 64 位小写十六进制；code=receipt_missing 且 HTTP 404。"
               "若形状不符，先按 receipt_shape 修正抄写，不查柜。",
    "request": "code 属于本机输入类，slot 缺省（核验未开始）或 HTTP 为 400/413/408/422；"
               "不涉及字片内容。",
    "storage": "code=cabinet_integrity 或 cabinet 且 HTTP 503；字片本身此前已核验。",
}


def entry(code, stage, slot, coordinate, disposition, evidence, status=422,
          covered=None, since=1):
    return {"code": code, "stage": stage, "slot": slot, "coordinate": coordinate,
            "disposition": disposition, "evidence": evidence, "status": status,
            "covered": covered, "since": since}


# One row per code a receiver can observe. `covered` names reviewable record
# ids in docs/handoff-records.md; None means contract-only (not exercised by
# the shipped replay).
REGISTRY = {row["code"]: row for row in [
    entry("route", "request", "none", "none", "request",
          "HTTP 404；路径不在 api/<操作> 内，未接单", 404),
    entry("input_frame", "request", "left/right", "none", "request",
          "响应码 input_frame；无字节坐标；请求体未还原为字节，核验未开始", covered="R14,R15"),
    entry("request_json", "request", "none", "none", "request",
          "响应码 request_json 与 HTTP 400；请求未形成 JSON 对象", 400),
    entry("request_length", "request", "none", "none", "request",
          "响应码 request_length 与 HTTP 400；固定长度头缺失或不一致", 400),
    entry("request_limit", "request", "none", "none", "request",
          "响应码 request_limit 与 HTTP 413；正文超过 1 MiB", 413),
    entry("request_timeout", "request", "none", "none", "request",
          "响应码 request_timeout 与 HTTP 408；内容未在时限内收齐", 408),
    entry("magic", "envelope", "left/right", "header", "resend",
          "响应码 magic、offset 0、slot；接收首字节不是 BOF1，先确认送入的是同一原件", covered="R06"),
    entry("version", "envelope", "left/right", "header", "request",
          "响应码 version、offset 4、slot；工位不支持该代号，换本版工位或要求对方按第 1/2 代交付", covered="R11"),
    entry("width", "envelope", "left/right", "header", "remake",
          "响应码 width、offset 5、slot；针位数量不在 1..16384，属制片参数错误", covered="R32"),
    entry("frame_short", "envelope", "left/right", "received_end", "resend",
          "响应码 frame_short、offset 等于已收字节数、slot；首部未收齐", covered="R10"),
    entry("frame_size", "envelope", "left/right", "received_end", "resend",
          "响应码 frame_size、offset 为实收终点或声明终点、slot；长度不符，按原样重传",
          covered="R04,R19"),
    entry("frame_limit", "envelope", "left/right", "limit", "remake",
          "响应码 frame_limit、offset 7（声明超过上限）或 131072（实收超过上限）；"
          "合法字片不可能超过 128 KiB，重传不会修复，须供片方按上限重制", covered="R12,R33"),
    entry("crc", "envelope", "left/right", "trailer", "resend",
          "响应码 crc、offset 等于首部加声明载荷长（尾签首字节）、slot；只说明传输一致性失败",
          covered="R05,R30"),
    entry("dense_size", "inner", "left/right", "payload", "remake",
          "响应码 dense_size；第 1 代载荷长度不等于 2×针位数量，尾签已通过"),
    entry("inner_short", "inner", "left/right", "payload", "remake",
          "响应码 inner_short、offset 在载荷区间内或等于载荷终点；尾签已通过；"
          "offset 等于载荷起点表示第 2 代连环数都未收齐", covered="R08,R36"),
    entry("inner_short", "inner", "left/right", "payload", "remake",
          "响应码 inner_short、offset 在载荷区间内或等于载荷终点；尾签已通过", covered="R08"),
    entry("inner_tail", "inner", "left/right", "payload", "remake",
          "响应码 inner_tail、offset 等于载荷终点；尾签已通过，声明字段未耗尽载荷"),
    entry("integer", "inner", "left/right", "payload", "remake",
          "响应码 integer、offset 为整数起点；尾签已通过，整数超界或非最短"),
    entry("ring_count", "inner", "left/right", "payload", "remake",
          "响应码 ring_count；尾签已通过，环数超过可容纳范围"),
    entry("ring_size", "inner", "left/right", "payload", "remake",
          "响应码 ring_size、offset 为环长起点；尾签已通过"),
    entry("ring_order", "inner", "left/right", "payload", "remake",
          "响应码 ring_order、offset 为违规针号字节；尾签已通过，环序不合约定", covered="R09"),
    entry("duplicate_pin", "inner", "left/right", "payload", "remake",
          "响应码 duplicate_pin、offset 为重复针号字节；尾签已通过",
          covered="R07,R16,R17,R18,R28"),
    entry("pin_range", "inner", "left/right", "payload", "remake",
          "响应码 pin_range、offset 为越界针号字节；尾签已通过"),
    entry("joint_width", "joint", "both", "none", "other_pair",
          "响应码 joint_width、无 offset；两片各自已核验、回执双方可用，只说明拿错了对照片",
          covered="R13"),
    entry("pins_shape", "request", "none", "none", "request",
          "响应码 pins_shape；制片针号未写成数组"),
    entry("pulse_shape", "request", "none", "none", "request",
          "响应码 pulse_shape；轮次或针号数组形状不合约定"),
    entry("pulse_rounds", "request", "none", "none", "request",
          "响应码 pulse_rounds；轮数不在 1..32"),
    entry("pulse_count", "request", "none", "none", "request",
          "响应码 pulse_count；单轮针数超过本片容量"),
    entry("pulse_limit", "request", "none", "none", "request",
          "响应码 pulse_limit；点亮与实测合计超过 65536"),
    entry("pulse_pin", "request", "none", "none", "request",
          "响应码 pulse_pin；读数含本片范围外针号"),
    entry("pulse_repeat", "request", "none", "none", "request",
          "响应码 pulse_repeat；同一轮同一端针号重复"),
    entry("side", "request", "none", "none", "request",
          "响应码 side；起点端不是 in 或 out"),
    entry("trace_pin", "request", "none", "none", "request",
          "响应码 trace_pin；起始针号不在本片范围"),
    entry("receipt_shape", "cabinet", "none", "none", "request",
          "响应码 receipt_shape 与 HTTP 422；回执不是 64 位小写十六进制，先查自己的抄写",
          covered="R27"),
    entry("receipt_missing", "cabinet", "none", "none", "receipt",
          "响应码 receipt_missing 与 HTTP 404；回执形状正确但柜内无此原件",
          404, covered="R25,R26"),
    entry("cabinet_integrity", "cabinet", "none", "none", "storage",
          "响应码 cabinet_integrity 与 HTTP 503；柜内字节与回执不符，属柜体问题", 503),
    entry("cabinet", "cabinet", "none", "none", "storage",
          "响应码 cabinet 与 HTTP 503；柜体不可用，字片未参与判断", 503),
    entry("example", "request", "none", "none", "request",
          "响应码 example 与 HTTP 404（GET api/example/<key>）；样片键不存在", 404),
]}

DEFAULT_STATUS = 422


def status_for(code):
    row = REGISTRY.get(code)
    return row["status"] if row else DEFAULT_STATUS


HEADER_CODES = frozenset({"magic", "version", "width"})
INNER_CODES = frozenset({"dense_size", "inner_short", "inner_tail", "integer",
                         "ring_count", "ring_size", "ring_order", "duplicate_pin",
                         "pin_range"})

# Fields a receiver may keep depending on across a representation or workbench
# version change. `since` is the feedback-guide revision that fixed the field.
STABLE_FIELDS = [
    ("ok", "success/refusal", "布尔", 1, "成功为 true，拒绝为 false；不会用其它键表示失败"),
    ("code", "refusal", "字符串枚举", 1, "拒绝原因；本表列出全部取值，只增不改不重用"),
    ("offset", "refusal", "整数或省略", 1, "自字片首字节起算的 0 基字节位置；无单一位置时省略"),
    ("slot", "refusal", "left|right 或省略", 2, "失败发生在哪个输入位；只在逐位核验阶段出现"),
    ("message", "两者", "中文显示串", 1, "仅供人读；不得据其文本分支，文本随版本变化"),
    ("http_status", "refusal", "400/404/408/413/422/503", 1, "按 code 固定映射；见兼容表"),
    ("artifact.version", "success", "1|2", 1, "字节代际；换版只改这个键与 wire，不改 identity"),
    ("artifact.bytes", "success", "整数", 1, "原件字节数，含外封与尾签"),
    ("artifact.receipt", "success", "64 位小写十六进制", 1, "整片 SHA-256；换代会变，取回与登记只认它"),
    ("artifact.width", "success", "整数", 1, "针位数量"),
    ("artifact.identity", "success", "64 位小写十六进制", 1, "接线摘要；同接线跨代相同，用于判同义"),
    ("wire", "success", "Base64", 1, "可重新提交的原件字节；mint/inspect/cascade/reverse/recode/fetch 返回"),
    ("parents", "success", "回执数组", 1, "有序来源：cascade 为 [左,右]，reverse 为 [来源]"),
    ("source", "success", "artifact 对象", 1, "recode 的来源摘要"),
    ("stored.created", "success", "布尔", 1, "true 表示本次新登记；false 表示重试命中同回执"),
    ("stored.receipt", "success", "64 位小写十六进制", 1, "与 artifact.receipt 相同，可直接用于 fetch"),
    ("trace.side/pin/opposite", "success", "枚举/整数/整数", 1, "定向追针结果；side 为请求端"),
    ("comparison.same_bytes/same_wiring", "success", "布尔", 1, "原件同异与接线同异必须分别解释"),
    ("comparison.rings/moved", "success", "数组/整数", 1, "相对错位环按起点递增，moved 为环内针数合计"),
    ("bench.matches", "success", "布尔", 1, "全部轮次均无缺失且无额外"),
    ("bench.rounds[].round", "success", "整数", 1, "从 1 开始的轮次"),
    ("bench.rounds[].expected/missing/extra", "success", "升序数组", 1, "每轮独立解释，不跨轮并集"),
    ("recent[].receipt/identity/version/width/bytes", "success", "对象数组", 1, "柜内最近 12 件，新登记在前"),
]


def document():
    return {"guide": GUIDE, "stages": STAGES, "coordinates": COORDINATES,
            "dispositions": [{"id": key, "label": value[0], "action": value[1],
                              "evidence": DISPOSITION_EVIDENCE[key]}
                             for key, value in DISPOSITIONS.items()],
            "codes": list(REGISTRY.values()),
            "stable_fields": [dict(zip(("field", "where", "type", "since", "meaning"), row))
                              for row in STABLE_FIELDS]}
