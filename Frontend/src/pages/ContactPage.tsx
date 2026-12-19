import { useState } from 'react'
import { FormDialog } from '../components/EntityForm'
import {
  DraftEmailButton,
  EmailsCard,
  LeadScore,
  NotesCard,
  ResearchButton,
  ScheduleButton,
  SummaryButton,
} from '../components/records'
import { Async, Badge, Button, Card, ConfirmButton, Details, Empty, Link, Page, Status } from '../components/ui'
import { api } from '../lib/api'
import { formatMoney, formatRelative, fullName } from '../lib/format'
import { contactFields } from '../lib/forms'
import { useQuery } from '../lib/query'
import { navigate } from '../lib/router'
import type { Account, Contact, ContactMemory, Deal } from '../lib/types'

const BACK = { to: '/contacts', label: 'Contacts' }

export default function ContactPage({ id }: { id: string }) {
  const contacts = useQuery<Contact[]>('/contacts')
  const contact = contacts.data?.find((item) => item.id === id)
  if (contact) return <ContactDetail contact={contact} />
  return (
    <Page back={BACK} title="Contact">
      <Async query={contacts}>{() => <Empty>This contact does not exist. It may have been deleted.</Empty>}</Async>
    </Page>
  )
}

function ContactDetail({ contact }: { contact: Contact }) {
  const accounts = useQuery<Account[]>('/accounts')
  const deals = useQuery<Deal[]>('/deals')
  const memory = useQuery<ContactMemory>(`/contacts/${contact.id}/memory`)
  const [editing, setEditing] = useState(false)
  const account = accounts.data?.find((item) => item.id === contact.account_id)
  const target = { contact_id: contact.id }

  return (
    <Page
      actions={
        <>
          {contact.consent_email && <DraftEmailButton target={target} />}
          <ScheduleButton target={target} />
          <SummaryButton contactId={contact.id} />
          <ResearchButton id={contact.id} type="contact" />
          <Button disabled={!accounts.data} onClick={() => setEditing(true)}>
            Edit
          </Button>
          <ConfirmButton
            action={() => api.delete(`/contacts/${contact.id}`)}
            done="Contact deleted."
            onDone={() => navigate('/contacts')}
            question={`This deletes ${fullName(contact)} and any drafts for them.`}
          >
            Delete
          </ConfirmButton>
        </>
      }
      back={BACK}
      subtitle={
        <>
          {contact.job_title}
          {contact.job_title && account && ' at '}
          {account && <Link to={`/accounts/${account.id}`}>{account.name}</Link>}
        </>
      }
      title={fullName(contact)}
    >
      <div className="columns">
        <Card title="Details">
          <Details
            items={[
              ['Email', <a href={`mailto:${contact.email}`}>{contact.email}</a>],
              ['Phone', contact.phone && <a href={`tel:${contact.phone}`}>{contact.phone}</a>],
              [
                'Consent',
                <span className="actions">
                  <Badge tone={contact.consent_email ? 'good' : 'neutral'}>
                    {contact.consent_email ? 'Email allowed' : 'No email'}
                  </Badge>
                  <Badge tone={contact.consent_sms ? 'good' : 'neutral'}>
                    {contact.consent_sms ? 'Texts allowed' : 'No texts'}
                  </Badge>
                </span>,
              ],
              ['Timezone', contact.preferred_timezone],
              [
                'Working hours',
                [contact.working_days, contact.working_hours_start, contact.working_hours_end && '–', contact.working_hours_end]
                  .filter(Boolean)
                  .join(' '),
              ],
              ['Description', contact.description],
            ]}
          />
        </Card>
        <Card title="Lead and relationship">
          <Details
            items={[
              ['Lead score', <LeadScore contact={contact} />],
              ['Why', contact.lead_reason],
            ]}
          />
          <Async query={memory}>
            {(data) => (
              <Details
                items={[
                  ['Relationship', data.relationship_status],
                  ['Last contacted', formatRelative(data.last_contacted_at)],
                  ['Responsiveness', data.responsiveness],
                  ['Suggested tone', data.recommended_tone],
                  ['Topics', data.common_topics.join(', ')],
                ]}
              />
            )}
          </Async>
        </Card>
        <Card title="Deals">
          <Async query={deals}>
            {(all) => {
              const own = all.filter((deal) => deal.contact_id === contact.id)
              return own.length === 0 ? (
                <Empty>No deals with this contact.</Empty>
              ) : (
                <ul className="list">
                  {own.map((deal) => (
                    <li className="row" key={deal.id}>
                      <span>
                        <Link to={`/deals/${deal.id}`}>{deal.name}</Link>
                        <small className="block">
                          {deal.stage.name} · {formatMoney(deal.amount, deal.currency)}
                        </small>
                      </span>
                      {!deal.stage.is_closed && <Status value={deal.deal_health} />}
                    </li>
                  ))}
                </ul>
              )
            }}
          </Async>
        </Card>
        <EmailsCard filter={`contact_id=${contact.id}`} />
        <NotesCard entityId={contact.id} entityType="contact" />
      </div>
      {editing && accounts.data && (
        <FormDialog
          done="Contact saved."
          fields={contactFields(accounts.data, contact)}
          mode="edit"
          onClose={() => setEditing(false)}
          onSubmit={(values) => api.patch(`/contacts/${contact.id}`, values)}
          submitLabel="Save"
          title="Edit contact"
        />
      )}
    </Page>
  )
}
