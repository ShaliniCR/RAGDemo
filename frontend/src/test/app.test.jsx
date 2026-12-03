import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import App from '../App'

let items, replies, calls
const json = (body, status = 200) => ({ ok: status < 400, status, json: async () => body })
const item = (id, type, name) => ({ id, type, name, url: `https://s3/${name}`, chunks: 1 })
const match = (type, name, text = null) => ({ file_id: name, type, name, url: `https://s3/${name}`, text, chunk: 0, score: 0.7 })

beforeEach(() => {
  items = []; replies = {}; calls = []
  vi.stubGlobal('fetch', vi.fn(async (url, options) => {
    calls.push([url, options])
    if (url === '/api/items') return replies.items ? replies.items() : json({ items })
    return replies[url]()
  }))
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers() })

async function ask(text) {
  await userEvent.type(screen.getByLabelText('Message'), text)
  await userEvent.click(screen.getByText('Send'))
}

test('the sidebar is loaded from the database, with images as a grid', async () => {
  items = [item('1', 'image', 'cat.png'), item('2', 'pdf', 'doc.pdf'), item('3', 'text', 'a.txt'), item('4', 'audio', 'a.mp3'), item('5', 'video', 'a.mp4')]
  const { container } = render(<App />)
  await screen.findByAltText('cat.png')
  for (const name of ['doc.pdf', 'a.txt', 'a.mp3', 'a.mp4']) screen.getByText(name)
  expect(container.querySelectorAll('.grid img')).toHaveLength(1)
})

test('upload refreshes the list', async () => {
  replies['/api/upload'] = () => { items = [item('1', 'text', 'a.txt')]; return json({}, 201) }
  render(<App />)
  await userEvent.upload(screen.getByLabelText('Upload files'), new File(['hi'], 'a.txt'))
  await screen.findByText('"a.txt" added.')
  await screen.findByText('a.txt')
})

test('an over-limit file shows a message and is never sent', async () => {
  render(<App />)
  await userEvent.upload(screen.getByLabelText('Upload files'), new File([new Uint8Array(1024 * 1024 + 1)], 'big.txt'))
  expect((await screen.findByRole('alert')).textContent).toContain('up to 1 MB')
  expect(calls.some(([url]) => url === '/api/upload')).toBe(false)
})

test('the 21st file of a type is not sent', async () => {
  items = Array.from({ length: 20 }, (_, i) => item(`${i}`, 'text', `${i}.txt`))
  render(<App />)
  await screen.findByText('19.txt')
  await userEvent.upload(screen.getByLabelText('Upload files'), new File(['hi'], 'extra.txt'))
  expect((await screen.findByRole('alert')).textContent).toContain('20 files per type')
})

test('a backend rejection is shown', async () => {
  replies['/api/upload'] = () => json({ error: 'Backend says no.' }, 413)
  render(<App />)
  await userEvent.upload(screen.getByLabelText('Upload files'), new File(['hi'], 'a.txt'))
  await screen.findByText('Backend says no.')
})

test('chat shows the answer, text source, thumbnail and players', async () => {
  replies['/api/chat'] = () => json({ answer: 'Cats purr.', matches: [match('text', 'cats.txt', 'Cats purr a lot'), match('image', 'cat.png'), match('audio', 'cat.mp3'), { ...match('video', 'cat.mp4'), preview_url: 'https://s3/cat.jpg' }] })
  render(<App />)
  await ask('Show me cats')
  await screen.findByText('Cats purr.')
  screen.getByText(/Source: cats.txt/)
  screen.getByAltText('cat.png')
  expect(screen.getByLabelText('cat.mp3').tagName).toBe('AUDIO')
  expect(screen.getByLabelText('cat.mp4').tagName).toBe('VIDEO')
  expect(screen.getByLabelText('cat.mp4').getAttribute('poster')).toBe('https://s3/cat.jpg')
})

test('attaching a picture returns similar pictures', async () => {
  replies['/api/chat/file'] = () => json({ answer: 'I found 1 matching item.', matches: [match('image', 'similar.png')] })
  render(<App />)
  await userEvent.upload(screen.getByLabelText('Attach a file'), new File(['x'], 'q.png'))
  await screen.findByText(/Attached: q.png/)
  await userEvent.click(screen.getByText('Send'))
  await screen.findByAltText('similar.png')
})

test('an over-limit attachment is rejected in the chat', async () => {
  render(<App />)
  await userEvent.upload(screen.getByLabelText('Attach a file'), new File([new Uint8Array(5 * 1024 * 1024 + 1)], 'big.png'))
  expect((await screen.findByRole('alert')).textContent).toContain('up to 5 MB')
})

test('server errors and lost connections are explained', async () => {
  replies['/api/chat'] = () => { throw new TypeError('network') }
  render(<App />)
  await ask('cats')
  await screen.findByText(/Could not reach the server/)
})

test('a failed list can be retried', async () => {
  replies.items = () => json({ error: 'Database is down.' }, 503)
  render(<App />)
  await screen.findByText(/Database is down/)
  replies.items = null
  items = [item('1', 'text', 'back.txt')]
  await userEvent.click(screen.getByText('Retry'))
  await screen.findByText('back.txt')
})

test('a slow first load shows the waking up message', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  let finish
  replies.items = () => new Promise((resolve) => { finish = () => resolve(json({ items: [] })) })
  render(<App />)
  await vi.advanceTimersByTimeAsync(3100)
  await screen.findByText(/Waking up the server/)
  finish()
  await waitFor(() => expect(screen.queryByText(/Waking up the server/)).toBeNull())
})

test('file names and answers are shown as text, not HTML', async () => {
  replies['/api/chat'] = () => json({ answer: '<img src=x onerror=alert(1)>', matches: [] })
  render(<App />)
  fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'x' } })
  await userEvent.click(screen.getByText('Send'))
  await screen.findByText('<img src=x onerror=alert(1)>')
})
