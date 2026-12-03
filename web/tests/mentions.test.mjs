import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import ts from 'typescript'

const source = await readFile(new URL('../src/lib/mentions.ts', import.meta.url), 'utf8')
const compiled = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
}).outputText.replace(/^export /gm, '')
const { mentionQuery, applyMention } = new Function(`${compiled}\nreturn { mentionQuery, applyMention };`)()

test('@ 只认光标处正在输入的文件名', () => {
  const text = '看看 @READ'
  assert.equal(mentionQuery(text, text.length), 'READ')
  assert.equal(mentionQuery('邮件 a@b.com', '邮件 a@b.com'.length), null)
  assert.equal(mentionQuery('/技能', 3), null)
  const older = '先写 @old 再写'
  assert.equal(mentionQuery(older, '先写 @old '.length), null)
})

test('选中文件后去掉 @，正文留在原处', () => {
  const text = '看看 @READ 后面'
  const cursor = '看看 @READ'.length
  assert.deepEqual(applyMention(text, cursor), { text: '看看  后面', cursor: '看看 '.length })
  assert.deepEqual(applyMention('@README', 7), { text: '', cursor: 0 })
})
