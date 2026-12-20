# 词阶 · 英文书籍与字幕词汇分级

English books and subtitles → CEFR or general-corpus frequency vocabulary lists, processed locally.

在本机上传英文书籍或字幕，提取词汇、合并屈折词形，按 CEFR A1–C2 分类。默认显示 B1–C2；未知词保留在“待确认”，每个词条保留原句、位置和频次。

也可选择“语料库词频”模式：根据外部通用语料排名，每千词分档，默认排除前 5,000 个常用词。默认使用 wordfreq 的近似排名，另支持导入自己的 COCA 排名表。**语料排名与上传原文的出现次数是两个独立字段，原文重复不会改变分档。**

支持 TXT、EPUB、SRT、VTT、DOCX、文本型 PDF、ASS/SSA。可导出逐行 TXT、CSV、分工作表的 Excel 和 JSON。

支持一次选择或拖入多个文件，可以混合书籍与字幕格式。点击一次“开始分析”会合并所有成功解析文件的词汇、累计词频，并保留各自出处；CSV、Excel 和 JSON 同时记录每个词的来源文件及各文件频次。

TXT 导出遵循所选导出范围，每行一个词形原型，无标题或等级，同名单词跨词性/等级去重，保留所选结果的顺序，使用 UTF-8 编码。界面中点击“下载 TXT”；命令行分析时自动生成相应的 `.txt` 文件。

## 输入与输出

| 输入格式 | 支持范围 |
| --- | --- |
| TXT | 纯文本，优先识别 UTF-8，也支持编码检测 |
| EPUB | 按正文阅读顺序提取；需要可读取、无 DRM 的电子书 |
| SRT、VTT | 清理时间轴和格式标签，保留字幕时间 |
| ASS、SSA | 清理样式和注释，保留字幕时间 |
| DOCX | 正文段落与表格 |
| PDF | 可提取文字的 PDF；扫描件需要先做 OCR |

| 输出格式 | 内容 |
| --- | --- |
| TXT | 每行一个单词原型，无标题或等级，自动去重，UTF-8 编码 |
| CSV | CEFR 模式含等级；词频模式含语料来源、语料排名、词频分档、文中次数，均含词形、例句和出处，兼容中文 Excel |
| XLSX | 按 CEFR 等级或语料词频分档分工作表，单词后附中文释义，另有未评级/未收录、专有名词和分析摘要 |
| JSON | 结构化词条、统计、处理版本及导出范围，供其他程序使用 |

TXT 示例：

```text
investigate
mechanism
hypothesis
```

Excel 的词汇工作表在“单词”后增加“中文释义”列，自动使用已配置的本地 ECDICT 查询最终单词原型，无需开启词典筛查。释义是词典通用释义，保留多条释义及换行；查不到或没有中文释义时留空。未配置或无法读取词典时仍可导出，摘要会注明原因，可在侧边栏配置词典或执行 `word-difficulty setup-dictionary`。此列只用于 Excel，页面词表、TXT、CSV、JSON 和核对 CSV 保持原有结构；Excel 的“已排除”“词典核对”页保持现有结构。

## Windows 快速开始

当前已在 **Windows + Python 3.12 + CPU** 上验证。需要 [Git](https://git-scm.com/downloads) 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)；uv 可自动安装所需 Python 并创建独立环境。

先在 PowerShell 中获取项目：

```powershell
git clone https://github.com/Mactep1/word-difficulty.git
cd word-difficulty
```

再执行：

```powershell
# 安装锁定依赖、英文语言模型，下载 CEFR 词表
.\setup.ps1

# 启动中文界面
.\start.ps1
```

浏览器打开 http://127.0.0.1:8501。点击“使用示例文本”可以直接体验，也可上传自己的文件。关闭应用时，在启动它的终端按 Ctrl+C。

更新代码后，如果页面提示 `cannot import name ...`，请先在启动终端按 Ctrl+C 停止服务，再运行 `.\start.ps1` 并刷新页面。仅刷新浏览器可能无法清除服务进程里缓存的旧 Python 模块。

如果系统不允许直接执行本地 PowerShell 脚本，可在终端逐条执行下面的等效命令，无需修改系统执行策略：

```powershell
uv sync --frozen --python 3.12
.\.venv\Scripts\python.exe -X utf8 -m word_difficulty setup
.\.venv\Scripts\python.exe -m streamlit run src/word_difficulty/app.py
```

基础安装无需下载大分类模型，使用 CEFR 词表分级；未匹配的词保留在待确认列表。

## 界面使用步骤

1. 上传一个或多个文件（可多选、可混合格式），分别展开“文本预览”检查正文是否正常。
2. 在侧边栏选择最低等级，默认 B1，即显示 B1–C2。
3. 选择是否显示待确认词、专有名词，以及是否启用已配置的模型，点击“开始分析”。
4. 查看分级结果、频次和原句，按等级、词频或字母排序，也可以搜索单词。
5. 选择“当前筛选结果”或“完整结果”，下载需要的格式。

更改显示门槛或搜索词可以直接筛选。切换模型、运行设备或概率阈值后，需要重新点击“开始分析”。

## 个人词库与阅读准备

分析后，在“结果视图”选择“阅读准备”。此视图兼容 CEFR 和词频模式，沿用当前等级、频段和搜索条件，默认隐藏已认识词，专有名词不参与推荐；“全文词表”仍可查看原始分析及清理审计。

**个人词库**：侧边栏勾选“管理个人词库”，可在上传前或分析后管理。按最终原型词＋词性保存“认识、模糊、不认识”，未标记为默认状态；设回“未标记”即撤销。认识 `book / NOUN` 不会自动隐藏 `book / VERB`，目前暂不细分同一词性的不同词义。支持单词输入、分析结果批量标记、搜索，以及独立 UTF-8 CSV 导入导出：

```csv
word,pos,status
book,NOUN,known
book,VERB,unknown
investigate,VERB,fuzzy
```

`word` 填原型词，`pos` 填通用词性；`status` 为 `known`、`fuzzy`、`unknown` 或 `unmarked`（撤销）。导入先全部校验，再事务保存，相同原型与词性的状态会被覆盖，其他词条保留。个人状态保存在本机 `.data/learning.sqlite3`，与清理排除名单及人工核对记录独立；改变状态不删除原文词条，也不重新运行语言分析或模型。人工修正后的词条按修正后的原型和词性匹配个人状态。

**阅读单元**：EPUB 沿 spine 正文文件顺序组织，尽可能展示正文标题，封面、前言等也可能是独立单元；单元不必然对应正式章节。长正文、TXT、DOCX 和文本 PDF 沿句子边界分成约 2,000 个英文词的片段，长句可能使片段超出目标。字幕按片段起始时间归入 10 分钟窗口，跨窗口的合并句不拆开。只包含可识别英文词语的单元会列出。

多文件时先选择预习文件，各文件的单元、次数和预习范围独立。选择“已读到”并点击“保存阅读进度”后才持久保存；默认准备下一未读单元，也可选连续单元或整份文件。进度依据文件内容指纹和实际分段信息保存，同内容改名可以复用，文件内容或单元边界变化后不会套用旧进度。

**推荐清单**：选择前 20、前 50 或自定义 1–1,000 个词。相同原型和词性只占一个名额，CEFR 的不同等级会合并次数，导出展示其中最高等级。两种推荐目标：

- 当前阅读优先：范围内出现次数降序，其次为出现单元数降序、语料排名升序，最后按单词和词性排序。
- 通用积累优先：已收录词按语料排名升序，其次为次数与单元数降序；未收录词列在后面，明确显示排名未知。

词频模式沿用所选来源，COCA 空缺不会用 wordfreq 补充；CEFR 模式使用明确标注的 wordfreq 近似排名作额外参考。每词显示掌握状态、范围内次数、单元数、本文件次数和推荐理由。覆盖提升以当前范围内普通词语的出现次数估算，专名和清理排除词不计入分母；未标记、模糊、不认识暂按未掌握计算，估计不代表实际理解率。

**例句与导出范围**：默认隐藏所选范围内的未读例句，可主动勾选显示。无论显示设置如何，均不引用范围之后的例句。阅读准备视图也隐藏整书文本预览；完整预览、分析和审计仍可在全文视图查看。

预习 TXT、CSV、Excel、JSON 只包含本次推荐清单，词条次数按本次范围计算，例句遵循当前设置；不会附带整书的原始例句、核对记录或排除记录。导出列约定保持不变，中文释义仍仅用于 Excel；JSON 的 `metadata.learning` 和 Excel 摘要记录本次范围、目标与收益。全文结果另增兼容的 `metadata.reading` 单元信息及词条 `unit_stats`，供范围统计使用。旧结果缺少单元信息时，请重新分析，不从少量整书例句推算分章数据。

## 排除咒语、虚构词和口语拼写

两种分析模式都支持“作品词汇清理”，默认关闭。在侧边栏展开该设置，将“作品预设”选为“哈利波特”，再点击“开始分析”。命中的咒语、虚构词和口语拼写会全部从主词表排除，不转换成标准单词。

第一版内置 28 条原文拼写，已与本机已有哈利波特词表的原始形式核对：

| 类别 | 排除拼写 |
| --- | --- |
| 咒语 | lumos、alohomora、wingardium、leviosa、locomotor、mortis、petrificus、totalus |
| 虚构词汇 | muggle、muggles、quidditch、wizarding |
| 口语拼写 | yeh、yer、ter、fer、summat、dunno、s'pose、s'ppose、s'pposed、fattenin、bidin、staggerin、swarmin、thumpin、undred、wizardin |

这是面向该作品的初始名单，其他咒语或作品词可以继续补充；例如 `summat` 属于口语/方言类别，排除不表示它是作者生造词。普通生僻词、CEFR 待确认词和语料库未收录词仍然保留，除非明确命中排除名单。

启用“自定义排除名单”后，可以直接输入或导入 **UTF-8 编码 TXT**，每行一个英文原文拼写，不要添加标题、逗号或注释。输入与文件名单会合并，空行忽略，重复拼写去重；可单独使用，也可叠加哈利波特预设。例如：

```text
lumos
muggle
muggles
```

匹配完整原文单词，忽略大小写，并统一弯直撇号；复数等变体需要分别列出，不做子串或模糊匹配。过滤发生在 CEFR 判断和语料排名查询前，即使 `Lumos` 被错误还原为 `lumo` 也能按原文排除。对于 `fattenin’` 一类末尾撇号，分词器将末尾标点分开，因此名单填写 `fattenin`。

更改作品预设或自定义名单后，旧结果会清除，需要重新分析。结果会显示“原文总出现次数 = 排除次数 + 保留次数”，并可展开查看排除记录、类别、命中规则、原句和各文件次数。每条最多保留三个例句，次数覆盖全部出现。

TXT、CSV、Excel 分类页、JSON 的 `entries` 都遵循清理结果，“完整结果”也不包含已清理词。Excel 另有“已排除”工作表；JSON 的 `excluded_entries` 保留完整排除记录，`metadata.cleanup` 保存预设、自定义拼写、规则版本和指纹。这两处排除记录不受等级、频段或搜索筛选影响。默认关闭清理时，原有词汇结果保持不变，JSON 新增的排除记录默认为空列表。

## 本地词典筛查与人工核对

在“作品词汇清理”中勾选“启用词典筛查与人工核对”，可在两种分析模式中使用。首次点击“下载并配置词典”获取固定版本 ECDICT 并建立本地索引（约 77 万条有释义词条）；后续查词、核对和保存决定均在本机完成。这一版使用词典和人工决定，不调用语言模型或在线查词服务。

筛查会同时查询原始拼写和 spaCy 词元，集中列出以下情况：

- 两种拼写均未找到释义。
- 原始拼写有释义，但词元没有；或两者有释义，但词典未显示相应词形变化关系，可能存在还原错误。
- 释义含口语、方言或作品相关提示。
- 语言工具标为专有名词，或命中了当前排除名单，可检查是否需要恢复。

这些都是核对线索。**词典未收录和通用词频低均不会触发自动删除**；未核对词继续保留，已选择的排除名单照常生效。词典记录本身也可能有缺漏或错误，不保证找出全部虚构词。界面附带 wordfreq Zipf 值作参考，0 不证明词不存在，该值也不改变语料排名或 CEFR 等级。

分析后，在“词典筛查与人工核对”中选择词条，查看释义、原因、出现次数和最多三个原句，再选择：

| 决定 | 作用 |
| --- | --- |
| 待核对 | 撤销已有人工决定，恢复当前排除名单及默认保留策略 |
| 保留 | 保留该词条，优先于预设和自定义排除名单；显示仍遵循等级、频段、专名等筛选 |
| 排除 | 从主结果移除该词条，保留独立排除记录及备注 |
| 修正词形 | 填写正确原型和词性，按修正结果重新查询 CEFR 或语料排名，原文和例句保持原样 |

点击“保存并应用核对决定”后会自动更新结果，原文语言分析会复用缓存。取消“只看待核对词”可查看、更改或撤销已保存的决定。每项决定适用于该词条在当前分析中的全部出现，而不只是展示的三个例句。

核对决定保存在本机 `.data/review.sqlite3`，只在规范化拼写、原词元、词性、专名标记、语言处理版本和完整的不同原句集合相同时复用；增加不同语境后需重新核对，文件改名或重复相同文本不影响复用。开启人工核对时，已保存的决定优先于排除名单；关闭该功能后，恢复原有名单过滤行为。

批量处理时，点击“下载核对表 CSV”，保留 `id` 列不变，填写 `decision`：`pending`、`keep`、`exclude` 或 `correct`。修正时还需填写 `corrected_lemma` 和 `corrected_pos`，备注可写入 `note`。保存为 UTF-8 CSV 后，从侧边栏“导入核对后的 CSV”选择文件并点击“应用核对表”。表内记录先全部校验，再一起保存；出错时不部分写入。

JSON 新增 `review_entries` 并在 `metadata.review` 记录词典版本、指纹和决定版本；Excel 新增“词典核对”工作表，排除记录仍在“已排除”页。这些核对记录覆盖全部候选词，不受当前搜索和显示筛选影响。主词表四种导出格式体现已保存决定。

命令行对应操作：

```powershell
# 配置本地词典；已有有效索引时直接复用
.\.venv\Scripts\python.exe -X utf8 -m word_difficulty setup-dictionary

# 离线导入已有的 ECDICT 格式 CSV
.\.venv\Scripts\python.exe -X utf8 -m word_difficulty setup-dictionary --source "C:\Lists\ecdict.csv"

# 额外生成 .review.csv 核对表
.\.venv\Scripts\python.exe -X utf8 -m word_difficulty analyze examples/demo.txt --mode frequency --dictionary-review -o output

# 填好核对表后导入，再运行上面的分析命令应用决定
.\.venv\Scripts\python.exe -X utf8 -m word_difficulty import-review "output\demo.txt.frequency-wordfreq.review.csv"
```

词典损坏时可运行 `setup-dictionary --force` 重新下载配置。官方词典固定为提交 `39cfb9672c0906b63569e0453c2e6abfb9ab182a`，下载时验证 SHA-256，原始 CSV、本地索引和上游许可保存在 `.data/dictionary/`，不提交到 Git。可通过 `WORD_DIFFICULTY_DATA` 改变存放位置。

## 语料库词频模式

1. 侧边栏“分析模式”选择“语料库词频”，默认数据来源为“wordfreq 通用词频”。此模式无需 CEFR 词表或分类模型。
2. 上传一个或多个正文文件，点击“开始分析”。
3. 调整“排除前 N 名常用词”（默认 5,000），选择显示频段，以及是否显示未收录词和专有名词。筛选、搜索和排序可以直接应用，无需重新分析。
4. 下载 TXT、CSV、Excel 或 JSON。文件名增加 `.frequency-wordfreq` 或 `.frequency-coca`，便于与 CEFR 结果区分。

分档使用所选语料表中的排名：1K 为 1–1,000，2K 为 1,001–2,000，以此类推，20K 为 19,001–20,000；已知排名超过 20,000 的词归入 `20K+`。**“未收录”单独显示，不能推断为 20K+。** 专有名词单列，默认隐藏。

wordfreq 固定为 3.1.1，使用英语 `large` 词表的 `iter_wordlist` 原始顺序生成近似序号；同频项沿用上游顺序。该词表统计表面词形，本软件用还原后的 lemma 查询，因此这些序号不等于严格按 lemma 合并重算的词频排名，也不是 COCA 排名。通用常见程度不直接等于学习难度或 CEFR 等级。

选择“COCA（导入词表）”后，在侧边栏导入有权使用的 CSV、TSV、TXT 或 XLSX 排名表，再上传正文。表头不区分大小写，需要 `rank` 和 `word` 或 `lemma`（同时存在时优先 `lemma`），可选 `pos`/`PoS`。支持官方 TXT 表头前的说明行；XLSX 读取第一个工作表。示例结构如下，数字仅用于演示，并非真实 COCA 数据：

```csv
rank,lemma,pos
5000,example,n
5001,investigate,v
20001,hypothetical,j
```

`rank` 必须为正整数。提供词性时按 lemma + 词性匹配，支持 COCA 的 `n/v/j/r/i/p/a/d/c/m/u/t/x/e/g` 标签及常用英文、通用词性名；不支持的标签会报错。没有词性时按 lemma 匹配。相同 lemma + 词性的冲突排名会报错。导入时保留原始排名，不补号，也不使用 wordfreq 填补空缺。免费或抽样 COCA 表可能覆盖不全，最大排名不代表连续覆盖范围。

切换分析模式、词频来源或参考词表会清除旧结果，需要重新分析。导入词表的规范化副本仅保存在本机 `.data/frequency/`（或自定义数据目录），不会加入 Git。CSV、Excel、JSON 保留来源与排名；JSON 和 Excel 摘要还包含版本或参考词表指纹。TXT 仍为每行一个原型，不带排名。

只使用词频模式时，安装依赖后可直接启动，无需执行 CEFR 数据下载：

```powershell
uv sync --frozen --python 3.12
.\.venv\Scripts\python.exe -m streamlit run src/word_difficulty/app.py
```

多文件分析说明：

- 相同 lemma、词性和等级的词条跨文件合并，词频相加。最多展示三个代表例句，但“来源文件”和“各文件频次”保留全部来源统计。
- 文件之间保持分句边界，不会把前一个文件末尾与后一个文件开头拼成一句。
- 同名文件使用编号区分出处；每个上传项独立计数，重复上传同一份内容也会重复计入频次。
- 单个文件解析失败时会显示文件名和错误，其余成功文件可以继续分析；导出结果包含未纳入文件的提示。全部失败时不开始分析。
- 增加、移除文件或替换文件内容后，旧分析结果会清除，需要重新点击“开始分析”。
- 合并导出文件使用“合并词表_N个文件”命名。单文件导出名称不变，TXT 仍为每行一个单词并去重。

## 启用 Hugging Face 上下文模型

```powershell
.\setup.ps1 -WithModel
```

或者执行：

```powershell
uv sync --frozen --python 3.12 --extra model
.\.venv\Scripts\python.exe -X utf8 -m word_difficulty setup --with-model
```

模型资源约 772 MB，另需 PyTorch 等推理依赖，无需 API Key。下载中断后可重试。下载完成后，界面默认启用上下文模型，也可以关闭。CPU 默认可运行；CUDA 需要与显卡匹配的 PyTorch 安装，尚未验证 GPU 环境。

以后再次执行 `uv sync` 时，如果需要保留模型依赖，请继续带上 `--extra model`。

首次配置联网下载数据；之后解析与模型推理不访问外部服务。上传文件不保存到服务器文件目录，文本解析与分析结果会在本机进程中缓存。推理缓存位于本地 SQLite；它包含用于审计的模型概率，缓存键使用上下文哈希，不保存原句。

## 命令行分析

```powershell
# 默认 B1+，保留待确认词，导出四种格式和额外的完整 JSON
.\.venv\Scripts\python.exe -X utf8 -m word_difficulty analyze examples/demo.txt -o output

# 启用上下文模型
.\.venv\Scripts\python.exe -X utf8 -m word_difficulty analyze examples/demo.srt -o output --model

# 只显示 B2+ 已评级词
.\.venv\Scripts\python.exe -X utf8 -m word_difficulty analyze examples/demo.txt --min-level B2 --exclude-uncertain

# 通用语料排名，默认排除前 5000 名
.\.venv\Scripts\python.exe -X utf8 -m word_difficulty analyze examples/demo.txt --mode frequency -o output

# 使用自己的 COCA 排名表；只导出已匹配、排名大于 3000 的词
.\.venv\Scripts\python.exe -X utf8 -m word_difficulty analyze examples/demo.txt --mode frequency --frequency-source coca --frequency-list "C:\Lists\coca.tsv" --exclude-top 3000 --exclude-unlisted -o output

# 启用哈利波特清理预设，并叠加自己的排除名单；也适用于 CEFR 模式
.\.venv\Scripts\python.exe -X utf8 -m word_difficulty analyze "C:\Books\Harry Potter.epub" --mode frequency --cleanup-profile harry-potter --exclude-list "C:\Lists\exclude.txt" -o output
```

默认数据目录是项目下 `.data`，可以通过 `WORD_DIFFICULTY_DATA` 环境变量指定其他位置。输出保留输入扩展名，例如 `demo.txt.csv`、`demo.srt.csv`，避免不同格式同名文件互相覆盖；重复分析同一个文件仍会覆盖对应结果。

分析 `examples/demo.txt` 后，输出目录包含：

```text
output/
  demo.txt.txt
  demo.txt.csv
  demo.txt.xlsx
  demo.txt.json
  demo.txt.complete.json
```

最后一个文件始终保留全部结果，其他文件遵循命令行筛选条件。自己的文件路径含空格时，请加引号，例如 `analyze "C:\Books\My Book.epub" -o output`。

| 参数 | 默认值 | 作用 |
| --- | --- | --- |
| `--output` / `-o` | `output` | 输出目录 |
| `--mode` | `cefr` | `cefr` 分级或 `frequency` 语料库词频 |
| `--frequency-source` | `wordfreq` | 词频来源，可选 `wordfreq`、`coca` |
| `--frequency-list` | 无 | COCA 参考词表路径，COCA 模式必填 |
| `--exclude-top` | `5000` | 词频模式排除排名前 N 的词，0 表示不排除 |
| `--cleanup-profile` | 关闭 | `harry-potter`：排除预设中的咒语、虚构词和口语拼写，两种模式通用 |
| `--exclude-list` | 无 | 自定义 UTF-8 TXT 排除名单，每行一个原文单词，可单独使用或叠加预设 |
| `--dictionary-review` | 关闭 | 使用本地词典筛查及已保存的人工决定，并导出核对 CSV |
| `--min-level` | `B1` | 最低等级，可选 A1–C2 |
| `--model` | 关闭 | 启用已下载的上下文模型 |
| `--min-confidence` | `0.6` | 低于此模型概率时进入待确认 |
| `--include-proper` | 关闭 | 包含专有名词 |
| `--exclude-uncertain` / `--exclude-unlisted` | 关闭 | CEFR 模式不导出待确认词；词频模式不导出未收录词 |
| `--batch-size` | `16` | 模型推理批量大小 |
| `--device` | `cpu` | 运行设备，可选 cpu、cuda |

## macOS / Linux

对应命令如下，尚未在这两个系统完成验证：

```bash
git clone https://github.com/Mactep1/word-difficulty.git
cd word-difficulty
uv sync --frozen --python 3.12
.venv/bin/python -m word_difficulty setup
.venv/bin/python -m streamlit run src/word_difficulty/app.py
```

配置模型时，安装命令增加 `--extra model`，配置命令增加 `--with-model`。命令行分析同样把 Windows 的 Python 路径替换成 `.venv/bin/python`。

## 分级与词频规则

- 使用 spaCy 英文语言模型提取 lemma 和词性，查询 `w3nabil/english-cefr-wordlist`。
- 查询不到或出现多等级匹配时，使用 `star092304/cefr-level-deberta-v3-base`。模型输入与训练一致，是“原句 + 目标词”；长句截取保留目标词的窗口。
- 未配置模型、推理失败或概率低于阈值时，词语保留为“待确认”；不会静默删掉。
- 模型概率阈值默认 0.60，是待校准的产品设置，不能解释为真实准确率。
- 按 lemma + 词性 + 等级聚合。例如 `investigate` 和 `investigated` 可合并；不同词性或不同预测等级分开统计。每条最多展示三个代表出处，全部出现次数都计入词频。
- 词表覆盖的词直接查表，不会逐一用模型重新消歧。词表保留较高等级的构建规则可能高估简单词义；分级仍需结合原句判断。
- 专有名词默认隐藏，完整结果可以查看。语言模型可能把罕见词误标为专名，请检查专有名词列表。
- 字幕按出现顺序分析，合并相邻未完成句子；相同且连续重叠的字幕去重，较晚重复出现的同一句仍计数。复杂滚动字幕和多说话人片段可能需要预清洗。

当前重点是单词，尚未进行习语、短语动词和多词表达识别。带重音字母的借词、复杂连字符词、混合语言文本可能影响提取。扫描 PDF 需要先 OCR；DRM 书籍需要先提供可读取的正文。PDF 的分栏和页眉页脚请在预览里检查。

文件大小上限为 100 MB。服务默认仅绑定本机 `127.0.0.1`；源文件、模型、完整词表、分析结果、虚拟环境和本地缓存不包含在 Git 提交中。

## 常见问题

| 问题 | 处理方式 |
| --- | --- |
| 缺少词表 | 执行上文配置命令 `python -m word_difficulty setup`，使用虚拟环境 Python 路径 |
| 缺少英文语言模型 | 重新执行安装命令；英文模型已列入依赖 |
| 缺少分类模型或依赖 | 按“启用 Hugging Face 上下文模型”一节安装 |
| 下载超时 | 检查对 Hugging Face 的访问，重新执行配置命令；也可以先使用词表模式 |
| 页面报 `cannot import name ...` | 停止旧服务，重新启动并刷新页面 |
| 页面打不开 | 确认启动终端没有关闭，并访问 `http://127.0.0.1:8501` |
| PDF 没有正文 | 扫描件先 OCR；加密文件先移除密码 |

## 开发与验证

```powershell
uv sync --frozen --python 3.12 --extra dev --extra model
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check src tests scripts
```

服务运行时，可额外检查真实页面是否能执行，避免只有健康接口正常而页面报错：

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/check_live_app.py
```

该检查通过本机 WebSocket 建立新的应用会话；页面出现脚本异常会返回失败，不读取已有用户会话中的上传文件。

测试覆盖词形合并、等级门槛、未知词保留、专名显示、模型失败恢复、缓存版本与上下文隔离，以及多格式解析、导出和 Streamlit 示例操作。清理功能另验证完整原文匹配、错误词元、口语撇号、名单输入/导入、多文件次数、规则变更和两种模式的排除记录导出。有本地模型及推理依赖时额外运行两项真实模型测试；未配置时自动跳过。功能测试不能代替教学难度的人工评估，当前没有经过人工标注的小说/非虚构/字幕准确率基准。

## 数据与模型来源

- [CEFR 词表](https://huggingface.co/datasets/w3nabil/english-cefr-wordlist)，固定版本 `e25277c3caf04b938de7b99f191ec86ed92abbcc`。其原始来源为 Tono Laboratory 的 CEFR-J Vocabulary Profile 1.5 与 Octanove Labs 的 Vocabulary Profile C1/C2 1.0。下载时保存上游数据说明。
- [上下文 CEFR 模型](https://huggingface.co/star092304/cefr-level-deberta-v3-base)，固定版本 `895fabc45879f4ce6dd435b11e1bbc39fd9ee4b5`，模型卡声明 MIT。
- [spaCy 英文语言模型](https://spacy.io/models/en#en_core_web_sm)，固定为 `en_core_web_sm 3.8.0`，MIT。
- [wordfreq](https://github.com/rspeer/wordfreq)，固定为 `3.1.1`，作者 Robyn Speer；代码为 Apache-2.0，词频数据为 CC BY-SA 4.0。英语数据包含 Marc Brysbaert 等人的 SUBTLEX 等来源，完整署名和来源见上游 [NOTICE.md](https://github.com/rspeer/wordfreq/blob/master/NOTICE.md)。导出包含其派生排名时，应保留数据署名并遵守相应许可。
- [COCA 词频表](https://www.wordfrequency.info/)，由用户自行提供，按各自数据许可使用；项目不附带或自动下载 COCA 完整词表。
- [ECDICT](https://github.com/skywind3000/ECDICT)，本地词典筛查使用固定提交 `39cfb9672c0906b63569e0453c2e6abfb9ab182a` 的 `ecdict.csv`，770,611 条有释义记录。上游仓库声明 MIT，配置时保存其 LICENSE；词典数据按需下载，不附带于源码中。人工导入的兼容 CSV 会单独标注为用户提供的数据。

词表元数据标注 MIT，但不代表上游归属与再分发条件已经全部解决；发布包含数据的产品前需复核。软件只在首次配置时下载词表与模型，源码中不附带权重或完整词表。

[开发计划](docs/implementation-plan.md) · [模型调研](docs/huggingface-word-difficulty-research.md) · [开发状态](docs/development-status.md)
