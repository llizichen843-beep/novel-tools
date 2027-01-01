# novel-tools

长篇小说修订用的零依赖 Python 小工具集。只放工具代码与合成示例，
**小说正文不进这个仓库**（`.gitignore` 已挡 `manuscripts/`、`*.docx`、`*.pdf`）。

要求 Python 3.10+，无第三方依赖。所有工具的输入都是文本文件，
编码自动识别（UTF-8，可带 BOM；或 GBK/GB18030），传 `-` 表示从 stdin 读。
既不是 UTF-8 也不是 GBK 的输入（如 UTF-16）会明确报错并以退出码 2 结束，
不会抛 traceback。数值参数越界（如 `--n 0`、`--top -1`、
`--threshold 85` 误把百分比当小数）同样明确报错并以退出码 2 结束，
不会静默给出看似正常的结果。`-`（stdin）只能用作一个输入：正文与
`--patterns`/`--allow-file`/`--words` 不能同时用 `-`（stdin 只能读一次，
此前会静默扫空文本、报 0 命中），同时用会明确报错并以退出码 2 结束。
稿件本身为空（或只有空白）时
四件工具同样明确报错并以退出码 2 结束，不会报 0 命中/0 组或输出
空表冒充干净稿——指错文件或文件尚未写入时能当场发现。

## 四件工具

### 1. 编辑痕迹扫描 `traces`

扫出不该进定稿的编辑/作者视角措辞：下一章、前一章、这一章、本章、全书、
伏笔在此、作者注、待补、TODO 等。输出 `行:列  词  上下文`；
有命中时退出码为 1（`--no-fail` 可关闭），方便挂进检查流程。

```bash
python -m novel_tools.traces examples/sample.txt
python -m novel_tools.traces 稿件.txt --extra "第几卷" --extra "此处"
python -m novel_tools.traces 稿件.txt --patterns my-patterns.txt   # 一行一词，# 为注释，替换默认词表
python -m novel_tools.traces 稿件.txt --allow "全书上下"            # 白名单短语，可重复
python -m novel_tools.traces 稿件.txt --allow-file allow.txt       # 白名单文件，一行一短语
```

`--patterns` 文件若只有空行/注释、且没有 `--extra` 补词，会明确报错并以
退出码 2 结束，不会扫空词表报 0 命中冒充干净稿。词表里重复的行、
或 `--extra` 与默认词重复，只算一次，不会把同一处命中报两遍、计数翻倍
（「伏笔在此」与「伏笔」这类不同词的重叠命中仍各报各的；
同一词的重叠出现也各报各的，如「呵呵」在「呵呵呵」中报第 1、2 列两处）。
词表中的 ASCII 字母不分大小写：默认词表写的是 `TODO`/`FIXME`，
稿里写成 `todo:`/`Todo`/`fixme` 同样命中（白名单同理），
此前精确大小写匹配会静默漏掉、报 0 命中冒充干净稿；
`--extra todo` 与默认 `TODO` 只算一个词，不会重复计数。
注意：词表是子串匹配，故事内正常用法（如人物口中的「全书」）也会命中，
需要人工判断保留与否。已判断为正常用法的，把所在短语放进白名单
（`--allow` / `--allow-file`）：完全落在白名单短语内的命中不再报，
同一词在别处出现仍会报；被抑制的处数会在汇总行注明。

### 2. 重复句段检测 `duplicates`

句级与段级的完全重复（归一化掉空白标点后分组）与近重复
（difflib 相似度，默认 ≥ 0.85）。

```bash
python -m novel_tools.duplicates examples/sample.txt
python -m novel_tools.duplicates 稿件.txt --unit paragraph --exact-only
python -m novel_tools.duplicates 稿件.txt --threshold 0.9 --min-length 12
```

近重复不再做全量两两比较：先按长度分桶（长度差太大的句段相似度
不可能达标），阈值高于 2/3 时再用字符 bigram 重叠下界与稀有
bigram 前缀索引预筛候选，只有可能达标的句段对才做 difflib 精确
计算。预筛是严格的必要条件，不漏报；结果与逐对比较完全一致，
整本书句级可以直接跑。阈值调到 2/3 以下时预筛失效、退回长度
分桶枚举，句级仍会慢，那时先用 `--unit paragraph` 或
`--exact-only`，或调高 `--min-length`。

### 3. 章长与密度报告 `chapters`

按章标题切分（`第一章 …`、`第12章 …`、`卷一 …`、`上卷`/`下卷`、`第一册`、`上册`/`下册`、
楔子、引子、序章、前言、终章、大结局、尾声、番外、`Chapter 3 …`），
统计每章字数（非空白字符，不含标题本身），
给出总字数、均值、中位数、最短与最长章。标题前有正文时单列「(卷首)」。
全角数字（`第３章`）、标题内空格（`第 12 章`）、Markdown 前缀
（`## 第一章 …`）、括号标题（`【第一章 …】`）与 `CHAPTER`/`Chapter IV`
也认；此前这些写法会被静默并进上一章、字数全错且无提示。
分册标题（`第一册`/`上册`/`下册`）此前同样不认：`上册` 会变成
「(卷首)」、`下册` 并进上一章，按册分的书甚至整篇只算一节。
卷标题紧跟章标题时单列为 0 字（与 `第一卷` 原有行为一致），
看均值/中位数时注意。

```bash
python -m novel_tools.chapters examples/sample.txt
python -m novel_tools.chapters 稿件.txt --json
```

限制：标题必须独占一行；正文里以「第一章」开头的整行句子可能被误判为标题。

### 4. 高频词统计 `wordfreq`

无分词器的零依赖方案：默认统计中文字符二元组（bigram）频次，
用来发现过度重复的搭配/意象；也可用词表精确计数。

```bash
python -m novel_tools.wordfreq examples/sample.txt --top 30
python -m novel_tools.wordfreq 稿件.txt --n 3 --min-count 5
python -m novel_tools.wordfreq 稿件.txt --words words.txt   # 一行一词，精确计数
```

限制：bigram 不是词，榜单里会有跨词边界的碎片；要查具体词的次数用 `--words`。
`--words` 文件若只有空行，会明确报错并以退出码 2 结束，不会输出空榜单
冒充「所列词都没达到最低次数」。重叠出现各算一次（与 bigram 模式一致）：
「呵呵」在「呵呵呵」中计 2 次，此前词表模式用不重叠计数只报 1 次。

## 统一入口

```bash
python -m novel_tools.cli traces examples/sample.txt
python -m novel_tools.cli chapters examples/sample.txt
```

## 测试

测试夹具全部是合成文本，不含任何正文：

```bash
python -m unittest discover -s tests -v
```

## 限制一览

- 只处理纯文本：UTF-8（带 BOM 也可以，BOM 会被忽略）与 GBK/GB18030
  自动识别；UTF-16、Word/PDF 需先在本地转成 UTF-8 txt。
- 全部是启发式检查（子串、相似度、正则切分），结果需人工判断，
  不自动改稿。
- 本仓库只存工具与合成示例，正文永远留在本地。
