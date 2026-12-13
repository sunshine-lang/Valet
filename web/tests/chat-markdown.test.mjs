import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import ts from 'typescript'

const source = await readFile(new URL('../src/lib/markdown.ts', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
})
const renderer = {}
new Function('require', 'exports', outputText)(createRequire(import.meta.url), renderer)

test('代码语言标签与代码正文都按文本显示，保留缩进', () => {
  const html = renderer.renderMarkdown('~~~<img>\n  <button>example</button>\n~~~')
  assert.doesNotMatch(html, /<img|<button>example/)
  assert.match(html, /<span>&lt;img&gt;<\/span>/)
  assert.match(html, /  &lt;button&gt;example&lt;\/button&gt;/)
  assert.equal(html.match(/data-copy-code/g)?.length, 1)
})

test('表格单独滚动，链接遵守原有协议限制', () => {
  const html = renderer.renderMarkdown('| 项目 | 链接 |\n| --- | --- |\n| 示例 | [详情](https://example.com) |\n\n[无效](javascript:alert)')
  assert.match(html, /class="md-table"[^>]*tabindex="0"><table>/)
  assert.match(html, /<\/table><\/div>/)
  assert.match(html, /target="_blank" rel="noopener noreferrer"/)
  assert.doesNotMatch(html, /href="javascript:/)
})
