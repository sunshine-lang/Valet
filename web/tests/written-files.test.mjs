import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import ts from 'typescript'

const source = await readFile(new URL('../src/lib/written.ts', import.meta.url), 'utf8')
const compiled = ts.transpileModule(source.replace(/^import .*\n/gm, ''), {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
}).outputText.replace(/^export /gm, '')
const { previewsFromCalls, mergePreviews } = new Function(`${compiled}\nreturn { previewsFromCalls, mergePreviews };`)()

test('写入成功时用文件内容做预览，失败和读取不出现', () => {
  const files = previewsFromCalls([
    { name: 'read_file', arguments: JSON.stringify({ file_path: '/notes/old.txt' }), status: 'ok', result: '旧的' },
    {
      name: 'write_file',
      arguments: JSON.stringify({ file_path: '/notes/preview.txt', content: '第一版\n' }),
      status: 'ok',
      result: 'Updated file /notes/preview.txt',
    },
    {
      name: 'write_file',
      arguments: JSON.stringify({ file_path: 'relative.txt', content: '不要' }),
      status: 'error',
      result: 'Error: relative',
    },
    {
      name: 'edit_file',
      arguments: JSON.stringify({ file_path: '/notes/preview.txt', old_string: '第一版', new_string: '第二版' }),
      status: 'running',
    },
  ])
  assert.deepEqual(files.map((file) => file.path), ['/notes/preview.txt'])
  assert.equal(files[0].content, '第一版\n')
  assert.equal(files[0].pending, false)
})

test('服务端保存的全文覆盖草稿，修改后的内容不是 diff', () => {
  const local = previewsFromCalls([
    {
      name: 'write_file',
      arguments: JSON.stringify({ file_path: '/notes/preview.txt', content: '第一版\n' }),
      status: 'ok',
      result: 'Updated file /notes/preview.txt',
    },
    {
      name: 'edit_file',
      arguments: JSON.stringify({ file_path: '/notes/preview.txt', old_string: '第一版', new_string: '第二版' }),
      status: 'ok',
      result: "Successfully replaced 1 instance(s) of the string in '/notes/preview.txt'",
    },
    {
      name: 'write_file',
      arguments: JSON.stringify({ path: '/notes/other.md', content: '另一份' }),
      status: 'ok',
      result: 'Updated file /notes/other.md',
    },
  ])
  const merged = mergePreviews(local, [
    {
      path: '/notes/preview.txt',
      name: 'preview.txt',
      content: '第二版\n',
      encoding: 'utf-8',
      truncated: false,
      binary: false,
    },
  ])
  assert.deepEqual(
    merged.map((file) => [file.path, file.content, file.pending]),
    [
      ['/notes/preview.txt', '第二版\n', false],
      ['/notes/other.md', '另一份', false],
    ],
  )
})
