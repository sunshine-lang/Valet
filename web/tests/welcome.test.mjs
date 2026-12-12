import assert from 'node:assert/strict'
import { test } from 'node:test'
import { composerState, canSuggest } from '../src/lib/composerState.ts'

test('首页只有真正空白、已就绪的输入框可以使用建议', () => {
  const empty = composerState('', 0, 0)
  assert.equal(canSuggest('', empty), true)
  assert.equal(empty.canSend, false)
  assert.equal(canSuggest('', null), false)
  // 父组件刚收到文字，输入框的派生状态还未更新。
  assert.equal(canSuggest('先只读检查', empty), false)
})

test('已有文字、仅附件或仅技能时，迟到的建议不能覆盖原稿', () => {
  for (const draft of [composerState('暂时不要改代码', 0, 0), composerState('', 1, 0), composerState('', 0, 1)]) {
    assert.equal(canSuggest('', draft), false)
    assert.equal(draft.canSend, true)
  }
  const spaces = composerState('  \n', 0, 0)
  assert.equal(canSuggest('', spaces), false)
  assert.equal(spaces.canSend, false)
})
