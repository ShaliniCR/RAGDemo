import limits from '../../shared/limits.json'

const TYPES = Object.entries(limits.types)
export const ACCEPT = TYPES.flatMap(([, t]) => t.extensions.map((e) => `.${e}`)).join(',')
export const MAX_FILES = limits.maxFilesPerType

export function limitText([, t]) {
  const extra = t.maxPages ? `, ${t.maxPages} pages` : t.maxSeconds ? `, ${t.maxSeconds} s` : ''
  return `${t.label} (${t.extensions.join(', ')}): ${t.maxMB} MB${extra}`
}
export const LIMIT_LINES = TYPES.map(limitText)

export function kindOf(name) {
  const ext = name.includes('.') ? name.split('.').pop().toLowerCase() : ''
  return TYPES.find(([, t]) => t.extensions.includes(ext))?.[0] ?? null
}

function mediaSeconds(file, kind) {
  return new Promise((resolve) => {
    const url = URL.createObjectURL(file)
    const el = document.createElement(kind)
    const done = (value) => { clearTimeout(timer); URL.revokeObjectURL(url); resolve(value) }
    const timer = setTimeout(() => done(null), 5000)
    el.preload = 'metadata'
    el.onloadedmetadata = () => done(Number.isFinite(el.duration) ? el.duration : null)
    el.onerror = () => done(null)
    el.src = url
  })
}

async function pdfPages(file) {
  try {
    const { PDFDocument } = await import('pdf-lib')
    const doc = await PDFDocument.load(await file.arrayBuffer(), { ignoreEncryption: true, updateMetadata: false })
    return doc.getPageCount()
  } catch {
    return null
  }
}

export const readers = { mediaSeconds, pdfPages }

/** Returns an error message, or null when the file is fine.
 *  Anything the browser cannot read is left to the backend, which checks everything again. */
export async function checkFile(file) {
  const kind = kindOf(file.name)
  if (!kind) return `"${file.name}" is not a supported type.`
  const t = limits.types[kind]
  if (file.size === 0) return `"${file.name}" is empty.`
  if (file.size > t.maxMB * 1024 * 1024) return `"${file.name}" is too large. ${t.label} files can be up to ${t.maxMB} MB.`
  if (t.maxPages) {
    const pages = await readers.pdfPages(file)
    if (pages > t.maxPages) return `"${file.name}" has ${pages} pages. PDFs can have up to ${t.maxPages} pages.`
  }
  if (t.maxSeconds) {
    const seconds = await readers.mediaSeconds(file, kind)
    if (seconds > t.maxSeconds + 0.5) {
      return `"${file.name}" is ${Math.round(seconds)} seconds long. ${t.label} can be up to ${t.maxSeconds} seconds.`
    }
  }
  return null
}
