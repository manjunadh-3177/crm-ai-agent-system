import { useState } from 'react'
import { DataTable } from '../components/DataTable'
import { FormDialog } from '../components/EntityForm'
import { LeadScore } from '../components/records'
import { Async, Button, ConfirmButton, Link, Page } from '../components/ui'
import { api } from '../lib/api'
import { formatBulk, formatDate, fullName } from '../lib/format'
import { contactFields } from '../lib/forms'
import { useQuery } from '../lib/query'
import type { Account, BulkResult, Contact } from '../lib/types'

export default function ContactsPage() {
  const contacts = useQuery<Contact[]>('/contacts')
  const accounts = useQuery<Account[]>('/accounts')
  const [creating, setCreating] = useState(false)
  const accountName = (contact: Contact) =>
    accounts.data?.find((account) => account.id === contact.account_id)?.name ?? ''

  return (
    <Page
      actions={
        <Button disabled={!accounts.data} onClick={() => setCreating(true)} variant="primary">
          Add contact
        </Button>
      }
      subtitle="New contacts are scored at once. With email consent, an introduction is drafted for approval."
      title="Contacts"
    >
      <Async query={contacts}>
        {(items) => (
          <DataTable
            bulkActions={(ids, clear) => (
              <ConfirmButton
                action={() => api.post<BulkResult>('/contacts/bulk-delete', { ids })}
                done={(result) => formatBulk(result, 'deleted')}
                onDone={clear}
                question={`This deletes ${ids.length} contacts with their drafts. Contacts that are the only link of a deal are kept.`}
                small
              >
                Delete
              </ConfirmButton>
            )}
            columns={[
              {
                header: 'Name',
                render: (contact) => (
                  <>
                    <Link to={`/contacts/${contact.id}`}>{fullName(contact)}</Link>
                    {contact.job_title && <small className="block">{contact.job_title}</small>}
                  </>
                ),
                sortBy: fullName,
              },
              { header: 'Account', render: accountName, sortBy: accountName },
              { header: 'Email', render: (contact) => contact.email, sortBy: (contact) => contact.email },
              { header: 'Phone', render: (contact) => contact.phone ?? '–' },
              {
                header: 'Lead score',
                render: (contact) => <LeadScore contact={contact} />,
                sortBy: (contact) => contact.lead_score,
              },
              {
                header: 'Added',
                render: (contact) => formatDate(contact.created_at),
                sortBy: (contact) => contact.created_at,
              },
            ]}
            empty="No contacts yet."
            rows={items}
            searchText={(contact) =>
              [fullName(contact), contact.email, contact.phone, contact.job_title, accountName(contact)].join(' ')
            }
          />
        )}
      </Async>
      {creating && accounts.data && (
        <FormDialog
          done="Contact added."
          fields={contactFields(accounts.data)}
          mode="create"
          onClose={() => setCreating(false)}
          onSubmit={(values) => api.post('/contacts', values)}
          submitLabel="Add contact"
          title="Add contact"
        />
      )}
    </Page>
  )
}
