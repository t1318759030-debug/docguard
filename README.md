# DocGuard 文档红线质检器

给销售 / 市场 / 投标人员用的**本地**文档质检 CLI：交付前扫一遍报价函、开发函、
合同、汇报，揪出夸大承诺、证据缺失、价格交期乱承诺、敏感信息与占位符。

- **纯本地运行，不联网、不上传文档**：Python 标准库实现，零第三方依赖。
- **规则包是 JSON**：改规则不用改代码，可按行业自建规则包。
- 输入 `.txt` / `.md` / `.docx`（或 stdin），输出文本 / Markdown / JSON 报告：
  命中规则、风险等级、行列位置、原文片段、问题说明、修改建议。
- 退出码可作 CI / 提交前闸门：`0` 通过，`1` 命中达到阈值，`2` 用法或文件错误。

## 快速开始

需要 Python 3.10+，无需安装任何依赖：

```bash
cd docguard
python -m docguard check examples/bad_sample.md    # 反面示例：命中多条，退出码 1
python -m docguard check examples/good_sample.md   # 正面示例：0 命中，退出码 0
python -m docguard check 报价函.docx --format md -o report.md
python -m docguard list-rules
```

也可以 `pip install .` 后直接用 `docguard` 命令（见 `pyproject.toml`）。

## 用法

```
python -m docguard check <文件|-> [选项]
  --rules general,industry-example   规则包，逗号分隔；可填内置名或自定义 JSON 路径
                            （默认 general,industry-example）
  --format text|md|json     报告格式（默认 text）
  -o, --output <文件>       报告写入文件
  --fail-on <等级>          low|medium|high|critical|never，
                            命中达到该等级退出码为 1（默认 high）
  --rules-dir <目录>        内置规则包目录（默认包内 docguard/rules/）

python -m docguard list-rules [--rules ...]
cat 草稿.txt | python -m docguard check -         # 从 stdin 读
```

## 内置规则包（v1，共 46 条）

| 规则包 | 条数 | 内容 |
|---|---|---|
| `general` 通用 | 24 | 绝对化用语、100%/零风险、无条件保证、数据无来源、检测宣称无报告编号、价格/交期/先货后款承诺、报价无有效期、手机号/身份证/银行卡/密码外泄、占位符、模糊时间、内部用语等 |
| `industry-example` 行业示例 | 22 | 型号A 抗折写手册值 12（实测 9.9）、型号B 无报告停用、CE 已过期不宣称、型号C 无专属报告不冒充、防火/零甲醛宣称须报告、价格交期须领导文字确认、发货货款硬挂钩、微信情报≠业绩（台账唯一口径+截至日期）、对外报告脱敏（竞品称同行）、饰面板生产企业≠需求客户等 |

> 行业示例包为脱敏示例：参数与政策随企业最新检测报告变化，正式使用/发布前请逐条复核。

## 自定义规则包

复制一份 JSON 改即可，`--rules ./my_rules.json` 加载：

```json
{
  "pack": "mine",
  "version": "0.1.0",
  "rules": [
    {
      "id": "MY-001",
      "title": "禁用词示例",
      "severity": "high",
      "category": "夸大承诺",
      "pattern": "行业第一|最好",
      "message": "问题说明",
      "suggestion": "修改建议"
    },
    {
      "id": "MY-002",
      "title": "报价须写有效期",
      "severity": "medium",
      "category": "价格交期",
      "type": "absence",
      "trigger_pattern": "报价",
      "required_pattern": "有效期",
      "message": "出现报价但全文未写有效期",
      "suggestion": "补价格有效期"
    }
  ]
}
```

字段说明：`severity` 取 `low|medium|high|critical`；`pattern` 为 Python 正则
（逐行匹配）；`type: "absence"` 表示“提到 A 却通篇没提 B”；可选
`exclude_pattern` 用于同行出现“已停用/已过期”等合规语境时不误报。

## 已知边界（MVP）

- 规则匹配，不是语义理解：可能误报/漏报，报告只作交付前提醒，不能替代人工通读。
- `absence` 类规则按全文判断（如全文出现过“检测报告”即视为已引用），粒度较粗。
- docx 只抽正文段落文本（含表格内段落），不查页眉页脚、批注与图片文字；不支持 PDF。
- 手机号/身份证等为格式匹配，不校验真伪。

## 测试

```bash
python -m unittest discover -s tests -v   # 28 个用例，标准库 unittest，无需 pytest
```

覆盖：两套规则包加载与 id 唯一、行业示例红线逐条（型号A/型号B/CE/型号C/价格交期/脱敏/线索分类
及合规语境不误报）、通用规则、docx 抽取、CLI 退出码/stdin/JSON/写报告文件。

## 结构

```
docguard/
├── docguard/
│   ├── __init__.py  __main__.py
│   ├── cli.py          # 命令行：check / list-rules
│   ├── engine.py       # 规则加载、文本抽取、质检、报告渲染
│   └── rules/
│       ├── general.json   # 通用规则包 v1（24 条）
│       └── industry-example.json   # 行业示例红线规则包 v1（22 条）
├── examples/           # bad_sample.md / good_sample.md（虚构脱敏）
├── tests/test_docguard.py
├── pyproject.toml
└── README.md
```

## 路线（未做）

简单网页界面、更多行业规则包、PDF 支持、单文件打包。核心引擎 MIT 开源，
行业规则包与团队版为后续付费方向。

## License

MIT，见 `LICENSE`。

## 规则包与付费说明 / Rule packs

- 免费内置：`general` 通用包 + `industry-example` 行业示例包（占位参数，替换为本企业真实口径后使用）。
- 付费行业包：建材等专业行业规则包（含真实参数口径与持续更新）及企业定制规则，联系作者购买，交付为 JSON 文件，放入规则目录即可使用。
- Free: general pack + industry-example placeholder pack. Paid: professional industry packs (e.g. building materials) and custom enterprise rules, delivered as JSON.

## English

DocGuard is a local-first, zero-dependency CLI that scans sales/market/bid documents before delivery, flagging exaggerated claims, missing evidence, price/delivery commitments and sensitive data. Documents never leave your machine. Install: `pip install docguard`, then `docguard check file.docx`.

## 联系 / Contact

- GitHub Issues（首选）：在本仓库提 Issue
- 付费规则包与定制：邮箱 1318759030@qq.com
- 打赏支持：GitHub Sponsors / 爱发电（占位，发布时填写链接）
