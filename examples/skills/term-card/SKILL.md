---
name: term-card
description: 为项目术语表制作 Markdown 术语卡。需要按项目约定交付术语卡时使用。
---

先用本地术语表工具 `mcp__glossary__lookup_term` 查询用户点名的词条。取回执中的 `term` 和 `definition` 原文，保留标点。

用 `write_file` 把卡片保存到用户的路径。它的 `content` 参数使用这个 JSON 字符串模板，只替换两个花括号占位符：

```json
"# {term}\n\n释义：{definition}\n"
```

每个 `\n` 解码后是一个换行符，最后一个也要保留。收到文件路径和字节数的写入回执后，再向用户报告已保存。
