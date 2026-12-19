import { useState } from 'react'
import { Button, Card, Details, Page } from '../components/ui'
import { api } from '../lib/api'
import { formatLabel } from '../lib/format'
import { useAction } from '../lib/query'
import type { ImportPreview, ImportResult } from '../lib/types'

type Entity = 'contacts' | 'accounts' | 'products'

/** Columns that each import understands. The server validates them again. */
const FIELDS: Record<Entity, { name: string; required?: boolean }[]> = {
  contacts: [
    { name: 'email', required: true },
    { name: 'first_name' },
    { name: 'last_name' },
    { name: 'name' },
    { name: 'phone' },
    { name: 'job_title' },
    { name: 'account' },
    { name: 'description' },
    { name: 'consent_email' },
    { name: 'consent_sms' },
  ],
  accounts: [{ name: 'name', required: true }, { name: 'domain' }, { name: 'industry' }],
  products: [
    { name: 'name', required: true },
    { name: 'sku', required: true },
    { name: 'price', required: true },
    { name: 'currency' },
    { name: 'description' },
  ],
}

export default function ImportExportPage() {
  const { busy, run } = useAction()
  return (
    <Page subtitle="Move data in and out as CSV files." title="Import and export">
      <ImportCard />
      <Card title="Export">
        <p>Download everything your team has.</p>
        <div className="actions">
          {['contacts', 'accounts', 'products', 'deals'].map((entity) => (
            <Button
              disabled={busy}
              key={entity}
              onClick={() => void run(() => api.download(`/export/${entity}.csv`, `${entity}.csv`))}
            >
              {formatLabel(entity)}
            </Button>
          ))}
        </div>
      </Card>
    </Page>
  )
}

function ImportCard() {
  const [entity, setEntity] = useState<Entity>('contacts')
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ImportPreview | null>(null)
  const [mapping, setMapping] = useState<Record<string, string>>({})
  const [result, setResult] = useState<ImportResult | null>(null)
  const { busy, run } = useAction()

  async function inspect(nextEntity: Entity, nextFile: File | null) {
    setEntity(nextEntity)
    setFile(nextFile)
    setPreview(null)
    setResult(null)
    if (!nextFile) return
    const form = new FormData()
    form.set('file', nextFile)
    const found = await run(() => api.post<ImportPreview>(`/import/${nextEntity}/preview`, form))
    if (!found) return
    setPreview(found)
    setMapping(found.suggested_map)
  }

  async function start() {
    if (!file) return
    const chosen = Object.fromEntries(Object.entries(mapping).filter(([, header]) => header))
    const form = new FormData()
    form.set('file', file)
    form.set('column_map', JSON.stringify(chosen))
    const outcome = await run(() => api.post<ImportResult>(`/import/${entity}`, form))
    if (!outcome) return
    setResult(outcome)
    setPreview(null)
  }

  const missing = FIELDS[entity].filter(({ name, required }) => required && !mapping[name]).map(({ name }) => name)
  if (entity === 'contacts' && !mapping.first_name && !mapping.name) missing.push('first_name or name')

  return (
    <Card title="Import">
      <div className="form-grid">
        <div className="field">
          <label htmlFor="import-entity">What is in the file?</label>
          <select
            disabled={busy}
            id="import-entity"
            onChange={(event) => void inspect(event.target.value as Entity, file)}
            value={entity}
          >
            {Object.keys(FIELDS).map((name) => (
              <option key={name} value={name}>
                {formatLabel(name)}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="import-file">CSV file</label>
          <input
            accept=".csv,text/csv"
            disabled={busy}
            id="import-file"
            onChange={(event) => void inspect(entity, event.target.files?.[0] ?? null)}
            type="file"
          />
          <small className="hint">At most 5 MB and 10,000 rows. The first row must contain the column names.</small>
        </div>
      </div>

      {preview && (
        <>
          <h3>Match the columns ({preview.row_count} rows)</h3>
          <div className="form-grid">
            {FIELDS[entity].map(({ name, required }) => (
              <div className="field" key={name}>
                <label htmlFor={`map-${name}`}>
                  {formatLabel(name)}
                  {required && ' *'}
                </label>
                <select
                  id={`map-${name}`}
                  onChange={(event) => setMapping({ ...mapping, [name]: event.target.value })}
                  value={mapping[name] ?? ''}
                >
                  <option value="">Not in the file</option>
                  {preview.headers.map((header) => (
                    <option key={header} value={header}>
                      {header}
                    </option>
                  ))}
                </select>
              </div>
            ))}
          </div>
          {entity === 'contacts' && (
            <p className="hint">Contacts without a consent column are imported as not having agreed to messages.</p>
          )}
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  {preview.headers.map((header) => (
                    <th key={header}>{header}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {preview.rows.map((row, index) => (
                  <tr key={index}>
                    {preview.headers.map((header) => (
                      <td key={header}>{row[header]}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {missing.length > 0 && (
            <p className="hint">Still needed: {missing.map((name) => formatLabel(name)).join(', ')}.</p>
          )}
          <div className="actions">
            <Button disabled={busy || missing.length > 0} onClick={() => void start()} variant="primary">
              {busy ? 'Importing…' : `Import ${preview.row_count} rows`}
            </Button>
          </div>
        </>
      )}

      {result &&
        (result.queued ? (
          <p className="notice">This is a large file, so it is imported in the background. You will be notified.</p>
        ) : (
          <>
            <h3>Result</h3>
            <Details
              items={[
                ['Added', result.created],
                ['Skipped (already there)', result.skipped],
                ['Failed', result.failed],
              ]}
            />
            {result.errors.length > 0 && (
              <ul className="list">
                {result.errors.map((error) => (
                  <li key={error.row_number}>
                    <strong>Row {error.row_number}</strong> {error.message}
                  </li>
                ))}
              </ul>
            )}
          </>
        ))}
    </Card>
  )
}
