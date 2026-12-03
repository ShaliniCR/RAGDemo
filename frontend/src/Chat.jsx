import { useEffect, useRef, useState } from 'react'
import { api } from './api'
import Matches from './Matches'
import { ACCEPT, checkFile } from './validate'

const WELCOME = { role: 'bot', text: 'Ask for anything in the uploaded files, for example "show me cats". Or attach a file to find similar ones.' }

export default function Chat() {
  const [messages, setMessages] = useState([WELCOME])
  const [text, setText] = useState('')
  const [file, setFile] = useState(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const picker = useRef()
  const end = useRef()

  useEffect(() => { end.current?.scrollIntoView?.({ behavior: 'smooth' }) }, [messages, busy])

  const add = (message) => setMessages((all) => [...all, message])

  async function attach(chosen) {
    if (!chosen) return
    const error = await checkFile(chosen)
    setProblem(error || '')
    setFile(error ? null : chosen)
  }

  async function run(label, call) {
    add({ role: 'user', text: label })
    try {
      const reply = await call()
      add({ role: 'bot', text: reply.answer, matches: reply.matches })
    } catch (e) {
      add({ role: 'bot', text: e.message, failed: true })
    }
  }

  async function send(event) {
    event.preventDefault()
    const question = text.trim()
    if (busy || (!question && !file)) return
    setBusy(true)
    setText('')
    setFile(null)
    setProblem('')
    // With both, the file search and the question are answered one after the other.
    if (file) await run(`Find items similar to ${file.name}`, () => api.askFile(file))
    if (question) await run(question, () => api.ask(question))
    setBusy(false)
  }

  return (
    <div className="chat">
      <div className="messages" aria-live="polite">
        {messages.map((m, i) => (
          <div key={i} className={`message ${m.role} ${m.failed ? 'failed' : ''}`}>
            <p>{m.text}</p>
            {m.matches?.length > 0 && <Matches matches={m.matches} />}
          </div>
        ))}
        {busy && <div className="message bot"><p>Searching…</p></div>}
        <div ref={end} />
      </div>
      {problem && <p role="alert" className="bad">{problem}</p>}
      {file && <p className="attached">Attached: {file.name} <button type="button" onClick={() => setFile(null)}>Remove</button></p>}
      <form onSubmit={send}>
        <button type="button" onClick={() => picker.current.click()} disabled={busy}>Attach</button>
        <input ref={picker} type="file" hidden accept={ACCEPT} aria-label="Attach a file"
          onChange={(e) => { const f = e.target.files[0]; e.target.value = ''; attach(f) }} />
        <input value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} placeholder="Ask for anything…" aria-label="Message" />
        <button className="primary" disabled={busy || (!text.trim() && !file)}>Send</button>
      </form>
    </div>
  )
}
