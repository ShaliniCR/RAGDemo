export default function Matches({ matches }) {
  const of = (...types) => matches.filter((m) => types.includes(m.type))
  const score = (m) => <span className="score" title="Similarity score">{m.score.toFixed(2)}</span>
  const name = (m) => <a href={m.url} target="_blank" rel="noreferrer">{m.name}</a>
  return (
    <div className="matches">
      {of('image').length > 0 && (
        <div className="thumbs">
          {of('image').map((m) => (
            <figure key={m.file_id}>
              <a href={m.url} target="_blank" rel="noreferrer"><img src={m.url} alt={m.name} /></a>
              <figcaption>{m.name} {score(m)}</figcaption>
            </figure>
          ))}
        </div>
      )}
      {of('audio').map((m) => (
        <div key={m.file_id}><p>{name(m)} {score(m)}</p><audio controls preload="metadata" src={m.url} aria-label={m.name} /></div>
      ))}
      {of('video').map((m) => (
        <div key={m.file_id}><p>{name(m)} {score(m)}</p><video controls preload="metadata" src={m.url} poster={m.preview_url || undefined} aria-label={m.name} /></div>
      ))}
      {of('text', 'pdf').map((m) => (
        <details key={`${m.file_id}-${m.chunk}`}>
          <summary>Source: {m.name}, part {(m.chunk ?? 0) + 1} {score(m)}</summary>
          <p className="excerpt">{m.text}</p>
          {name(m)}
        </details>
      ))}
    </div>
  )
}
