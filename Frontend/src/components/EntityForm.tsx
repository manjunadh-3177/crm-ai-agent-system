/** One form for every record type, built from field definitions. */

import { useId, useState, type FormEvent } from 'react'
import { errorMessage } from '../lib/api'
import { inputValue, readForm, type FieldSpec, type FormValues } from '../lib/forms'
import { invalidate } from '../lib/query'
import { showToast } from '../lib/toast'
import { Button, Dialog } from './ui'

interface EntityFormProps {
  fields: FieldSpec[]
  mode: 'create' | 'edit'
  submitLabel: string
  /** Message shown after saving. */
  done: string
  onSubmit: (values: FormValues) => Promise<unknown>
  /** Called after saving, and when the form is cancelled. */
  onClose?: () => void
  onFieldChange?: (name: string, value: string) => void
}

export function EntityForm({ fields, mode, submitLabel, done, onSubmit, onClose, onFieldChange }: EntityFormProps) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const values = readForm(fields, form, mode)
    if (mode === 'edit' && Object.keys(values).length === 0) {
      if (onClose) onClose()
      else showToast('There are no changes to save.')
      return
    }
    setBusy(true)
    setError(null)
    try {
      await onSubmit(values)
    } catch (reason) {
      setError(errorMessage(reason))
      setBusy(false)
      return
    }
    setBusy(false)
    showToast(done)
    invalidate()
    if (mode === 'create') form.reset()
    onClose?.()
  }

  return (
    <form onSubmit={(event) => void submit(event)}>
      <div className="form-grid">
        {fields.map((field) => (
          <Field field={field} key={field.key ?? field.name} onChange={onFieldChange} />
        ))}
      </div>
      {error && (
        <div className="notice bad" role="alert">
          {error}
        </div>
      )}
      <footer className="dialog-footer">
        {onClose && <Button onClick={onClose}>Cancel</Button>}
        <Button disabled={busy} type="submit" variant="primary">
          {busy ? 'Saving…' : submitLabel}
        </Button>
      </footer>
    </form>
  )
}

function Field({ field, onChange }: { field: FieldSpec; onChange?: (name: string, value: string) => void }) {
  const id = useId()
  const common = {
    id,
    name: field.name,
    required: field.required,
    'aria-describedby': field.hint ? `${id}-hint` : undefined,
  }
  const hint = field.hint && (
    <small className="hint" id={`${id}-hint`}>
      {field.hint}
    </small>
  )

  if (field.type === 'checkbox') {
    return (
      <div className="field checkbox">
        <input {...common} defaultChecked={Boolean(field.value)} type="checkbox" />
        <label htmlFor={id}>{field.label}</label>
        {hint}
      </div>
    )
  }

  const defaultValue = inputValue(field)
  return (
    <div className={`field${field.wide || field.type === 'textarea' ? ' wide' : ''}`}>
      <label htmlFor={id}>
        {field.label}
        {field.required && <span aria-hidden="true"> *</span>}
      </label>
      {field.type === 'select' ? (
        <select {...common} defaultValue={defaultValue} onChange={(event) => onChange?.(field.name, event.target.value)}>
          {!(field.required && defaultValue) && <option value="">{field.required ? 'Choose…' : 'None'}</option>}
          {field.options?.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      ) : field.type === 'textarea' ? (
        <textarea
          {...common}
          defaultValue={defaultValue}
          maxLength={field.maxLength}
          placeholder={field.placeholder}
          rows={4}
        />
      ) : (
        <input
          {...common}
          defaultValue={defaultValue}
          max={field.max}
          maxLength={field.maxLength}
          min={field.min}
          placeholder={field.placeholder}
          step={field.step}
          type={field.type === 'datetime' ? 'datetime-local' : (field.type ?? 'text')}
        />
      )}
      {hint}
    </div>
  )
}

/** An EntityForm in a dialog. */
export function FormDialog({ title, onClose, ...form }: EntityFormProps & { title: string; onClose: () => void }) {
  return (
    <Dialog onClose={onClose} title={title}>
      <EntityForm {...form} onClose={onClose} />
    </Dialog>
  )
}
