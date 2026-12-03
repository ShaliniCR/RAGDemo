import { useRef, useState } from 'react'
import { api } from './api'
import { ACCEPT, checkFile, kindOf, LIMIT_LINES, MAX_FILES } from './validate'

const SECTIONS = [['text', 'Text'], ['pdf', 'PDF'], ['audio', 'Audio'], ['video', 'Video']]

export default function Sidebar({ items, error, onChange }) {
  const input = useRef()
  const [busy, setBusy] = useState('')
  const [results, setResults] = useState([])
  const [dragging, setDragging] = useState(false)
  const list = items || []
  const images = list.filter((i) => i.type === 'image')

  async function upload(files) {
    if (busy || !files.length) return
    const log = []
    const counts = {}
    list.forEach((i) => { counts[i.type] = (counts[i.type] || 0) + 1 })
    setResults([])
    for (const [n, file] of files.entries()) {
      setBusy(`Uploading ${n + 1} of ${files.length}: ${file.name}`)
      const kind = kindOf(file.name)
      let problem = await checkFile(file)
      if (!problem && (counts[kind] || 0) >= MAX_FILES) {
        problem = `"${file.name}" was not added. The limit is ${MAX_FILES} files per type.`
      }
      try {
        if (problem) throw new Error(problem)
        await api.upload(file)
        counts[kind] = (counts[kind] || 0) + 1
        log.push({ ok: true, text: `"${file.name}" added.` })
      } catch (e) {
        log.push({ ok: false, text: e.message })
      }
      setResults([...log])
    }
    setBusy('')
    onChange()
  }

  return (
    <aside>
      <h1>Finder</h1>
      <p className="muted">Search text, pictures, sound and video.</p>
      <button
        type="button"
        className={`drop ${dragging ? 'over' : ''}`}
        disabled={!!busy}
        onClick={() => input.current.click()}
        onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); upload([...e.dataTransfer.files]) }}
      >
        {busy || 'Drop files here or click to upload'}
      </button>
      <input
        ref={input} type="file" multiple hidden accept={ACCEPT} aria-label="Upload files"
        onChange={(e) => { const files = [...e.target.files]; e.target.value = ''; upload(files) }}
      />
      <details>
        <summary>Limits</summary>
        <ul className="limits">
          {LIMIT_LINES.map((l) => <li key={l}>{l}</li>)}
          <li>Up to {MAX_FILES} files per type</li>
        </ul>
      </details>
      <p className="notice">Files are public and deleted after 7 days. Do not upload anything private.</p>
      {results.map((r, i) => <p key={i} role={r.ok ? 'status' : 'alert'} className={r.ok ? 'ok' : 'bad'}>{r.text}</p>)}

      <h2>Indexed files</h2>
      {error && <p role="alert" className="bad">{error} <button type="button" onClick={onChange}>Retry</button></p>}
      {!error && items === null && <p className="muted">Loading…</p>}
      {items?.length === 0 && <p className="muted">Nothing here yet.</p>}
      {images.length > 0 && (
        <section>
          <h3>Images ({images.length})</h3>
          <div className="grid">
            {images.map((i) => (
              <a key={i.id} href={i.url} target="_blank" rel="noreferrer" title={i.name}>
                <img src={i.url} alt={i.name} loading="lazy" />
              </a>
            ))}
          </div>
        </section>
      )}
      {SECTIONS.map(([type, label]) => {
        const rows = list.filter((i) => i.type === type)
        return rows.length > 0 && (
          <section key={type}>
            <h3>{label} ({rows.length})</h3>
            <ul>{rows.map((i) => <li key={i.id}><a href={i.url} target="_blank" rel="noreferrer" title={i.name}>{i.name}</a></li>)}</ul>
          </section>
        )
      })}
    </aside>
  )
}
