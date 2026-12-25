# lixing-skills

> 立行的公开分享 Skill —— **人类只定逻辑与边界，脏活交给 Agent。**

本仓库按使用场景分类存放我自己在日常写作、研究与工程实践里跑通的 Agent Skills。每个 Skill 自成独立目录，遵循 [Agent Skills / OpenSkills](https://github.com/iflytek/skillhub) 规范（包含 `SKILL.md`、`version`、`updated`、`LICENSE.txt`、`NOTICE.md` 与开箱即用的参考脚本），兼容 Claude Code、Codex、Antigravity、Pi、OpenClaw 与 SkillHub 等客户端。

---

## 目录索引（按场景分类）

### 通用场景 · `skills/general/`

| Skill | 简介 | 版本 | 更新日期 | 路径 |
|---|---|---:|---|---|
| **scanned-pdf-to-book** | 将大体积、无文字层或缺少目录的扫描版 PDF 书籍，一次性转化为「带多级书签的原版 PDF + 干净 Markdown + EPUB 3」 | `1.0.0` | `2026-12-11` | [`skills/general/scanned-pdf-to-book/`](skills/general/scanned-pdf-to-book/SKILL.md) |

### 开发场景 · `skills/coding/`

- 陆续整理补充中（见 [`skills/coding/README.md`](skills/coding/README.md)）。

### 客户端 Hooks · `hooks/<agent>/`

按 Agent 客户端（`agy`、`claude-code`、`codex` 等）隔离存放轻量级生命周期 Hook，直接把对应目录链接丢给你的 Agent 即可自动配置：

| 客户端 | Hook | 简介 | 更新日期 | 路径 |
|---|---|---|---|---|
| **agy** | **first-plan-reminder** | 解决 agy CLI 收到新任务后闷头调工具不先汇报的问题：在人工新消息的第一轮调用前动态注入「开工先声」短提醒，按序号去重 | `2026-12-25` | [`hooks/agy/first-plan-reminder/`](hooks/agy/first-plan-reminder/README.md) |

---

## 安装给你的 Agent

### 方式一：使用 `skills` CLI（推荐）

```bash
# 查看仓库内全部可用 Skill
npx skills add zlxlabs/lixing-skills --list

# 安装单个 Skill（如 scanned-pdf-to-book）
npx skills add zlxlabs/lixing-skills --skill scanned-pdf-to-book
```

### 方式二：直接丢给你的 Agent

把仓库地址和目标 Skill 路径直接发给你的 Agent（如 Claude Code / Codex / OpenClaw）：

> 读取 `https://github.com/zlxlabs/lixing-skills/tree/main/skills/general/scanned-pdf-to-book`，按其中的 `SKILL.md` 流程帮我处理 `/path/to/book.pdf`。

---

## 第一个 Skill：`scanned-pdf-to-book` 核心思路

传统处理扫描书的习惯是“先找外部目录写书签”和“再 OCR 转电子书”拆开硬干：外部书目站常撞登录/滑块，原书扫描件可能还缺目录页；而普通 OCR 直接导出的 Markdown 又会混入页眉页码、脚注把跨页句子拦腰截断、公式在墨水屏或手机阅读器里全变源码。

本 Skill 把顺序倒过来，**以 MinerU 4.x 的块级结构化解析（`structured_content.json`）作为唯一底稿，同步完成三件事**：

1. **先分块做结构化解析**：按 `<= 60` 页无损分块运行 MinerU 4.x（支持本机 Apple Silicon / NVIDIA GPU 或切块调在线 API），拿到逐页标注了 `header` / `page_number` / `text` / `equation` / `table` / `chart` / `page_footnote` 的结构化底稿及裁切好的公式与图表；
2. **用正文反推目录并核对偏移**：利用全书页码块自动校验偏移量、揪出漏扫页，印刷目录残缺时直接从正文标题块与页眉反推部/章/节并渲染章首原图核验，沉淀为 `toc.json`；
3. **一份底稿，按“人”和“Agent”分流输出**：
   - **带多级书签原版 PDF**：`PyMuPDF` 增量写入尾部大纲，几百 MB 扫描图零重压缩；
   - **给 Agent / 知识库读的 Markdown**：剔除页眉页码、拼好跨页断句、脚注归位段尾、保留 LaTeX 与表格；
   - **给人读的 EPUB 3**：按章切分并嵌三级可点击目录；独立大公式贴 MinerU 原生裁切图，行内小符号转为原生 HTML 上下标，告别阅读器公式乱码。

![扫描版 PDF 转换效果对比](docs/assets/scanned-pdf-to-book-demo.png)

---

## 仓库结构约定

```text
lixing-skills/
├── README.md
├── LICENSE
├── docs/assets/
├── hooks/                         # 按客户端隔离的生命周期 Hooks（agy / claude-code / codex ...）
│   └── agy/
│       └── first-plan-reminder/
└── skills/
    ├── general/                   # 通用研究、阅读、办公自动化 Skills
    │   └── scanned-pdf-to-book/
    │       ├── SKILL.md           # Agent 执行规范（含 version / updated / 安全边界）
    │       ├── LICENSE.txt
    │       ├── NOTICE.md
    │       └── scripts/           # 通用参数化参考脚本
    └── coding/                    # 软件工程与开发流 Skills
```

## License

MIT License. See [LICENSE](LICENSE).
