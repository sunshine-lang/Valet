import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import ts from 'typescript'

const source = await readFile(new URL('../src/lib/plan.ts', import.meta.url), 'utf8')
const compiled = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
}).outputText.replace(/^export /gm, '')
const { extractPlan } = new Function(`${compiled}\nreturn { extractPlan };`)()

test('从计划标题后面取出步骤', () => {
  const text = '我先看了目录。\n计划：\n1. 读取 README\n2. 回答标题'
  assert.equal(extractPlan(text), '读取 README\n回答标题')
})

test('没有标题时保留回复里的步骤', () => {
  assert.equal(extractPlan('- 先读\n- 再改'), '先读\n再改')
})
