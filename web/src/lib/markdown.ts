import MarkdownIt from 'markdown-it'

const md = new MarkdownIt({
  html: false,
  linkify: true,
  breaks: true,
})

md.validateLink = (url: string) => /^(https?:|mailto:)/i.test(url)

const renderLinkOpen = md.renderer.rules.link_open
md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
  tokens[idx].attrSet('target', '_blank')
  tokens[idx].attrSet('rel', 'noopener noreferrer')
  return renderLinkOpen
    ? renderLinkOpen(tokens, idx, options, env, self)
    : self.renderToken(tokens, idx, options)
}

md.renderer.rules.table_open = () => '<div class="md-table" role="region" aria-label="表格" tabindex="0"><table>\n'
md.renderer.rules.table_close = () => '</table></div>\n'

for (const rule of ['fence', 'code_block']) {
  const renderCode = md.renderer.rules[rule]!
  md.renderer.rules[rule] = (tokens, idx, options, env, self) => {
    const language = tokens[idx].info.trim().split(/\s+/, 1)[0] || '代码'
    const code = renderCode(tokens, idx, options, env, self)
    return `<div class="md-code"><div class="md-code-header"><span>${md.utils.escapeHtml(language)}</span>` +
      `<button type="button" data-copy-code>复制代码</button></div>${code}</div>\n`
  }
}

export function renderMarkdown(source: string): string {
  return md.render(source)
}
