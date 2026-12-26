import { useState } from 'react'
import { getToken } from './api'

/** Shows how to use the same tools from Cursor, Claude Desktop or MCP Inspector. */
export function Connect() {
  const [copied, setCopied] = useState('')
  const url = `${location.origin}/mcp`
  const config = JSON.stringify(
    { mcpServers: { twiggy: { url, headers: { Authorization: `Bearer ${getToken()}` } } } }, null, 2)

  async function copy(label: string, text: string) {
    await navigator.clipboard.writeText(text)
    setCopied(label)
  }
  return (
    <div className="connect">
      <p>Order from Cursor, Claude Desktop or any other MCP client. Your diet and allergens are enforced there too.</p>
      <p className="field"><span>Server</span><code>{url}</code></p>
      <pre>{config}</pre>
      <div className="row">
        <button className="primary" onClick={() => copy('config', config)}>{copied === 'config' ? 'Copied' : 'Copy config'}</button>
        <button className="quiet" onClick={() => copy('token', getToken()!)}>{copied === 'token' ? 'Copied' : 'Copy token only'}</button>
      </div>
      <p className="note">This token is your login. Don't share it.</p>
    </div>
  )
}
