import { useCallback, useEffect, useState } from 'react'
import { api } from './api'
import Chat from './Chat'
import Sidebar from './Sidebar'

export default function App() {
  const [items, setItems] = useState(null) // null = still loading
  const [error, setError] = useState('')
  const [waking, setWaking] = useState(false)

  const refresh = useCallback(async () => {
    try {
      setItems(await api.items())
      setError('')
    } catch (e) {
      setError(e.message)
    }
  }, [])

  useEffect(() => {
    // The free server sleeps when idle, so explain a slow first load.
    const timer = setTimeout(() => setWaking(true), 3000)
    refresh().finally(() => { clearTimeout(timer); setWaking(false) })
    return () => clearTimeout(timer)
  }, [refresh])

  return (
    <div className="app">
      <Sidebar items={items} error={error} onChange={refresh} />
      <main>
        {waking && <p className="waking" role="status">Waking up the server. The first load can take up to a minute…</p>}
        <Chat />
      </main>
    </div>
  )
}
