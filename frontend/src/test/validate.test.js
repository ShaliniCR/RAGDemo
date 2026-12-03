import { afterEach, expect, test, vi } from 'vitest'
import { PDFDocument } from 'pdf-lib'
import { checkFile, kindOf, readers } from '../validate'

const MB = 1024 * 1024
const file = (name, size) => ({ name, size })
afterEach(() => vi.restoreAllMocks())

test.each([['a.txt', 1], ['a.pdf', 10], ['a.png', 5], ['a.jpg', 5], ['a.webp', 5], ['a.mp3', 10], ['a.wav', 10], ['a.mp4', 20]])(
  '%s allows exactly %i MB and rejects one byte more', async (name, mb) => {
    vi.spyOn(readers, 'pdfPages').mockResolvedValue(1)
    vi.spyOn(readers, 'mediaSeconds').mockResolvedValue(1)
    expect(await checkFile(file(name, mb * MB))).toBeNull()
    expect(await checkFile(file(name, mb * MB + 1))).toContain(`up to ${mb} MB`)
  })

test.each([['a.mp3', 60], ['a.wav', 60], ['a.mp4', 30]])('%s is limited to %i seconds', async (name, max) => {
  const spy = vi.spyOn(readers, 'mediaSeconds').mockResolvedValue(max)
  expect(await checkFile(file(name, 10))).toBeNull()
  spy.mockResolvedValue(max + 2)
  expect(await checkFile(file(name, 10))).toContain(`up to ${max} seconds`)
})

test('a real 51-page PDF is rejected and 50 pages are fine', async () => {
  const make = async (pages) => {
    const doc = await PDFDocument.create()
    for (let i = 0; i < pages; i++) doc.addPage()
    const bytes = await doc.save()
    return { name: 'a.pdf', size: bytes.length, arrayBuffer: async () => bytes.slice().buffer }
  }
  expect(await checkFile(await make(50))).toBeNull()
  expect(await checkFile(await make(51))).toContain('has 51 pages')
})

test('unsupported and empty files are rejected', async () => {
  for (const name of ['a.exe', 'a.gif', 'noextension']) expect(await checkFile(file(name, 10))).toContain('not a supported type')
  expect(await checkFile(file('a.txt', 0))).toContain('empty')
  expect(kindOf('PHOTO.JPG')).toBe('image')
})

test('files the browser cannot read are left to the backend', async () => {
  vi.spyOn(readers, 'mediaSeconds').mockResolvedValue(null)
  expect(await checkFile(file('a.mp4', 10))).toBeNull()
})
