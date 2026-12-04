# cad-dwg-batch — CAD 图纸批量处理技能

一个 Agent Skill：批量处理 DWG 图纸的标准流程，从工程投标实战（33 张 DWG 逐张研读）中固化。

## 做什么

1. **收件验收** — 文件头版本码（AC10xx）、大小、md5、查重，分批对账
2. **转换提取** — LibreDWG 把 DWG 转 DXF，脚本提取图层、块、全部 TEXT/MTEXT 文字与图签块 ATTRIB 属性（按 $DWGCODEPAGE 正确解码中文，含 GBK）
3. **图签实读定名** — 图号/图名/专业/设计号以图签为准，不按文件名猜
4. **对照目录查缺图** — 按专业单列缺图清单
5. **图纸研读摘要** — 逐张表 + 纠正表 + 缺图清单，供报价与技术标使用

## 文件

- `SKILL.md` — 技能正文（流程、红线、已知短板）
- `scripts/dwg_extract.py` — 提取脚本（纯 Python 标准库，调用本地 LibreDWG 的 `dwg2dxf`）

## 依赖

- [LibreDWG](https://github.com/LibreDWG/libredwg)（`dwg2dxf` 需在 `~/workspace/tools/dwg/install/bin/`，或用环境变量 `DWG_BIN` 指定）
- Python 3

## 用法

```bash
python3 scripts/dwg_extract.py --out <项目目录>/dwg_extract --dir <DWG 所在目录>
```

每张图输出一份 JSON（图层、文字、图签属性、验收数据），另有 `intake.json` 汇总。

## 短板（明示）

- 读文字与图签，不做几何算量
- 天正 t3 代理对象与特殊 SHX 字体文字可能有个别乱码，流程要求标注「待核」而不猜测

## License

MIT
