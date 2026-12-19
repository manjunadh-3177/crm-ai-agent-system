/** Panels and dialogs that contacts, accounts and deals have in common. */

import { useState, type ReactNode } from 'react'
import { api } from '../lib/api'
import { formatDateTime, formatLabel, fullName, LOCAL_TIMEZONE } from '../lib/format'
import { useAction, useQuery } from '../lib/query'
import { navigate } from '../lib/router'
import { showToast } from '../lib/toast'
import type {
  Contact,
  EmailMessage,
  LeadSummary,
  Note,
  Research,
  SlotSuggestions,
  User,
  WorkflowOutcome,
} from '../lib/types'
import { EntityForm, FormDialog } from './EntityForm'
import { Async, Badge, Button, Card, ConfirmButton, Details, Dialog, Empty, Link, Status } from './ui'

export function NotesCard({ entityType, entityId }: { entityType: Note['entity_type']; entityId: string }) {
  const notes = useQuery<Note[]>(`/notes?entity_type=${entityType}&entity_id=${entityId}`)
  const users = useQuery<User[]>('/users')
  const [editing, setEditing] = useState<Note | null>(null)
  const author = (note: Note) =>
    users.data?.find((user) => user.id === note.created_by_user_id)?.full_name ??
    (note.created_by_user_id === 'automation' ? 'Automation' : 'Former user')

  return (
    <Card title="Notes">
      <EntityForm
        done="Note added."
        fields={[{ name: 'body', label: 'New note', type: 'textarea', required: true, maxLength: 5000 }]}
        mode="create"
        onSubmit={(values) => api.post('/notes', { ...values, entity_type: entityType, entity_id: entityId })}
        submitLabel="Add note"
      />
      <Async query={notes}>
        {(items) => (
          <ul className="list">
            {items.map((note) => (
              <li key={note.id}>
                <p className="prose">{note.body}</p>
                <div className="row">
                  <small>
                    {author(note)} · {formatDateTime(note.created_at)}
                  </small>
                  <div className="actions">
                    <Button onClick={() => setEditing(note)} small variant="quiet">
                      Edit
                    </Button>
                    <ConfirmButton
                      action={() => api.delete(`/notes/${note.id}`)}
                      done="Note deleted."
                      question="This deletes the note for everyone."
                      small
                    >
                      Delete
                    </ConfirmButton>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Async>
      {editing && (
        <FormDialog
          done="Note saved."
          fields={[
            { name: 'body', label: 'Note', type: 'textarea', required: true, maxLength: 5000, value: editing.body },
          ]}
          mode="edit"
          onClose={() => setEditing(null)}
          onSubmit={(values) => api.patch(`/notes/${editing.id}`, values)}
          submitLabel="Save"
          title="Edit note"
        />
      )}
    </Card>
  )
}

export function EmailList({ emails }: { emails: EmailMessage[] }) {
  if (emails.length === 0) return <Empty>No email has been sent yet.</Empty>
  return (
    <ul className="list">
      {emails.map((email) => (
        <li key={email.id}>
          <details>
            <summary>
              <span className="row">
                <strong>{email.subject}</strong>
                <Status value={email.status} />
              </span>
              <small>
                To {email.recipient_email} · {formatDateTime(email.created_at)}
              </small>
            </summary>
            {email.error_detail && <p className="notice bad">{email.error_detail}</p>}
            <p className="prose message">{email.body}</p>
          </details>
        </li>
      ))}
    </ul>
  )
}

export function EmailsCard({ filter }: { filter: string }) {
  const emails = useQuery<EmailMessage[]>(`/emails?${filter}`)
  return (
    <Card title="Emails">
      <Async query={emails}>{(items) => <EmailList emails={items} />}</Async>
    </Card>
  )
}

// --- AI actions ---------------------------------------------------------------

/** Ask the OutreachAgent for an email. It always goes to the approval queue. */
export function DraftEmailButton({ target }: { target: { contact_id?: string; deal_id?: string } }) {
  const { busy, run } = useAction()

  async function draft() {
    const outcome = await run(() => api.post<WorkflowOutcome>('/ai/draft-email', target))
    if (!outcome) return
    showToast(outcome.message, outcome.status === 'failed' ? 'error' : 'success')
    if (outcome.approval_id) navigate('/approvals')
  }

  return (
    <Button disabled={busy} onClick={() => void draft()} variant="primary">
      {busy ? 'Drafting…' : 'Draft email'}
    </Button>
  )
}

/** Run an AI request and show the answer in a dialog. */
function InsightButton<T>({
  label,
  request,
  children,
}: {
  label: string
  request: () => Promise<T>
  children: (result: T) => ReactNode
}) {
  const { busy, run } = useAction()
  const [result, setResult] = useState<T | null>(null)
  return (
    <>
      <Button disabled={busy} onClick={() => void run(request).then((value) => setResult(value ?? null))}>
        {busy ? 'Thinking…' : label}
      </Button>
      {result !== null && (
        <Dialog onClose={() => setResult(null)} title={label}>
          {children(result)}
          <p className="hint">Written by AI from your CRM data. Check it before you rely on it.</p>
        </Dialog>
      )}
    </>
  )
}

export function SummaryButton({ contactId, dealId }: { contactId: string; dealId?: string }) {
  return (
    <InsightButton
      label="Summarize"
      request={() => api.post<LeadSummary>('/ai/lead-summary', { contact_id: contactId, deal_id: dealId })}
    >
      {(result) => (
        <>
          <p className="prose">{result.summary}</p>
          <Details
            items={[
              ['Next step', result.recommended_next_action],
              ['Priority', <Status value={result.priority} />],
            ]}
          />
        </>
      )}
    </InsightButton>
  )
}

export function ResearchButton({ type, id }: { type: 'contact' | 'account'; id: string }) {
  return (
    <InsightButton label="Research" request={() => api.post<Research>(`/ai/research/${type}/${id}`)}>
      {(result) => (
        <>
          <p className="prose">{result.research_summary}</p>
          <Details
            items={[
              ['Industry', result.industry],
              ['Company size', formatLabel(result.company_size_guess)],
              ['Outreach angle', result.outreach_angle],
              ['Confidence', `${result.confidence_score}%`],
            ]}
          />
        </>
      )}
    </InsightButton>
  )
}

/** Find a time that suits both sides and put it on the calendar. */
export function ScheduleButton({ target }: { target: { contact_id?: string; deal_id?: string } }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button onClick={() => setOpen(true)}>Schedule meeting</Button>
      {open && <ScheduleDialog onClose={() => setOpen(false)} target={target} />}
    </>
  )
}

function ScheduleDialog({
  target,
  onClose,
}: {
  target: { contact_id?: string; deal_id?: string }
  onClose: () => void
}) {
  const [duration, setDuration] = useState(30)
  const [result, setResult] = useState<SlotSuggestions | null>(null)
  const { busy, run } = useAction()
  const request = { ...target, duration_minutes: duration, timezone: LOCAL_TIMEZONE }

  async function book(startsAt: string) {
    const meeting = await run(
      () => api.post('/meetings/book', { ...request, starts_at: startsAt }),
      'The meeting is on your calendar.',
    )
    if (meeting) onClose()
  }

  return (
    <Dialog onClose={onClose} title="Schedule a meeting">
      <p>Finds times inside both sides' working hours that do not clash with your team's calendar.</p>
      <div className="row">
        <label className="inline-field">
          Length
          <select
            onChange={(event) => {
              setDuration(Number(event.target.value))
              setResult(null)
            }}
            value={duration}
          >
            {[15, 30, 45, 60, 90].map((minutes) => (
              <option key={minutes} value={minutes}>
                {minutes} minutes
              </option>
            ))}
          </select>
        </label>
        <Button
          disabled={busy}
          onClick={() =>
            void run(() => api.post<SlotSuggestions>('/meetings/suggest', request)).then((value) =>
              setResult(value ?? null),
            )
          }
          variant="primary"
        >
          Find times
        </Button>
      </div>
      {result && (
        <>
          <p>{result.message}</p>
          <ul className="list">
            {result.slots.map((slot) => (
              <li className="row" key={slot.starts_at}>
                <span>
                  <strong>{slot.your_time_label}</strong>
                  <br />
                  <small>Their time: {slot.customer_time_label}</small>
                </span>
                <Button disabled={busy} onClick={() => void book(slot.starts_at)} small>
                  Book
                </Button>
              </li>
            ))}
          </ul>
          <p className="hint">
            Booking adds the meeting to the CRM calendar. It does not invite the customer. Use the calendar file on the
            meeting for that.
          </p>
        </>
      )}
    </Dialog>
  )
}

// --- Small pieces ---------------------------------------------------------------

export function ContactLink({ contact }: { contact: Contact | null }) {
  return contact ? <Link to={`/contacts/${contact.id}`}>{fullName(contact)}</Link> : null
}

export function LeadScore({ contact }: { contact: Contact }) {
  const tone = contact.lead_tier === 'Hot' ? 'good' : contact.lead_tier === 'Warm' ? 'warning' : 'neutral'
  return (
    <Badge tone={tone}>
      {contact.lead_tier ?? 'Not scored'} · {contact.lead_score}
    </Badge>
  )
}
