import { useState } from 'react'
import { EntityForm, FormDialog } from '../components/EntityForm'
import { ContactLink } from '../components/records'
import { Async, Badge, Button, Card, Empty, Page, Status } from '../components/ui'
import { api } from '../lib/api'
import { formatDateTime, fullName } from '../lib/format'
import { contactOptions } from '../lib/forms'
import { invalidate, useAction, useQuery } from '../lib/query'
import type { Contact, SmsMessage } from '../lib/types'

interface Thread {
  id: string
  number: string
  contact: Contact | null
  /** Oldest first. */
  messages: SmsMessage[]
  unread: SmsMessage[]
}

function toThreads(messages: SmsMessage[]): Thread[] {
  const threads = new Map<string, SmsMessage[]>()
  for (const message of messages) {
    threads.set(message.thread_id, [...(threads.get(message.thread_id) ?? []), message])
  }
  // The API returns the newest message first, so threads are already in order.
  return [...threads].map(([id, own]) => ({
    id,
    number: own[0].direction === 'inbound' ? own[0].from_number : own[0].to_number,
    contact: own.find((message) => message.contact)?.contact ?? null,
    messages: own.toReversed(),
    unread: own.filter((message) => message.direction === 'inbound' && !message.is_read),
  }))
}

export default function MessagesPage() {
  const messages = useQuery<SmsMessage[]>('/sms?limit=200')
  const contacts = useQuery<Contact[]>('/contacts')
  const [openId, setOpenId] = useState<string | null>(null)
  const [composing, setComposing] = useState(false)
  const reachable = contacts.data?.filter((contact) => contact.phone && contact.consent_sms) ?? []

  return (
    <Page
      actions={
        <Button disabled={!contacts.data} onClick={() => setComposing(true)} variant="primary">
          New message
        </Button>
      }
      subtitle="Text messages with contacts who agreed to receive them."
      title="Messages"
    >
      <Async query={messages}>
        {(items) => {
          const threads = toThreads(items)
          const open = threads.find((thread) => thread.id === openId) ?? threads[0]
          if (!open) {
            return (
              <Card>
                <Empty>No messages yet.</Empty>
              </Card>
            )
          }
          return (
            <div className="split">
              <Card>
                <ul className="list threads">
                  {threads.map((thread) => (
                    <li key={thread.id}>
                      <button
                        aria-current={thread.id === open.id}
                        className="thread"
                        onClick={() => setOpenId(thread.id)}
                        type="button"
                      >
                        <span className="row">
                          <strong>{thread.contact ? fullName(thread.contact) : thread.number}</strong>
                          {thread.unread.length > 0 && <Badge tone="accent">{thread.unread.length} new</Badge>}
                        </span>
                        <small>{thread.messages.at(-1)?.body}</small>
                      </button>
                    </li>
                  ))}
                </ul>
              </Card>
              <ThreadView contacts={contacts.data ?? []} key={open.id} thread={open} />
            </div>
          )
        }}
      </Async>
      {composing && (
        <FormDialog
          done="Message sent."
          fields={[
            {
              name: 'contact_id',
              label: 'Contact',
              type: 'select',
              required: true,
              options: contactOptions(reachable),
              hint: 'Only contacts with a phone number and SMS consent are listed.',
              wide: true,
            },
            { name: 'body', label: 'Message', type: 'textarea', required: true, maxLength: 1600 },
          ]}
          mode="create"
          onClose={() => setComposing(false)}
          onSubmit={async (values) => {
            const contact = reachable.find((item) => item.id === values.contact_id)
            await sendSms({ ...values, to_number: contact?.phone })
            setOpenId(null)
          }}
          submitLabel="Send"
          title="New message"
        />
      )}
    </Page>
  )
}

/** The message is stored even when the provider refuses it, so a failure must be read from the result. */
async function sendSms(body: object): Promise<void> {
  const message = await api.post<SmsMessage>('/sms', body)
  if (message.status === 'failed') {
    invalidate()
    throw new Error(message.error_detail ?? 'The message could not be sent.')
  }
}

function ThreadView({ thread, contacts }: { thread: Thread; contacts: Contact[] }) {
  const { busy, run } = useAction()
  const latest = thread.messages.findLast((message) => message.direction === 'inbound')

  return (
    <Card
      actions={
        <>
          {thread.unread.length > 0 && (
            <Button
              disabled={busy}
              onClick={() =>
                void run(() => Promise.all(thread.unread.map((message) => api.post(`/sms/${message.id}/read`))))
              }
              small
            >
              Mark as read
            </Button>
          )}
          {latest && (
            <Button
              disabled={busy}
              onClick={() => void run(() => api.post(`/sms/${latest.id}/task`, {}), 'Task created.')}
              small
            >
              Create task
            </Button>
          )}
        </>
      }
      title={thread.contact ? fullName(thread.contact) : thread.number}
    >
      <p>
        {thread.number} <ContactLink contact={thread.contact} />
      </p>
      <div className="chat">
        {thread.messages.map((message) => (
          <div className={`bubble ${message.direction}`} key={message.id}>
            <p className="prose">{message.body}</p>
            <small>
              {formatDateTime(message.created_at)} {message.direction === 'outbound' && <Status value={message.status} />}
            </small>
            {message.error_detail && <small className="block">{message.error_detail}</small>}
          </div>
        ))}
      </div>
      {latest?.agent_suggestion && (
        <div className="notice">
          <span>
            <strong>Suggestion:</strong> {latest.agent_suggestion}
          </span>
        </div>
      )}
      {!thread.contact && latest ? (
        <EntityForm
          done="Contact linked."
          fields={[
            {
              name: 'contact_id',
              label: 'Who is this?',
              type: 'select',
              required: true,
              options: contactOptions(contacts),
              wide: true,
            },
          ]}
          mode="create"
          onSubmit={(values) => api.post(`/sms/${latest.id}/contact`, values)}
          submitLabel="Link contact"
        />
      ) : thread.contact?.consent_sms ? (
        <EntityForm
          done="Message sent."
          fields={[{ name: 'body', label: 'Reply', type: 'textarea', required: true, maxLength: 1600 }]}
          mode="create"
          onSubmit={(values) =>
            sendSms({ ...values, to_number: thread.number, contact_id: thread.contact?.id })
          }
          submitLabel="Send"
        />
      ) : (
        <p className="hint">This contact has not agreed to receive texts, so you cannot reply.</p>
      )}
    </Card>
  )
}
