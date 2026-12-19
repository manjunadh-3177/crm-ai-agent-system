import { useState } from 'react'
import { DataTable } from '../components/DataTable'
import { FormDialog } from '../components/EntityForm'
import { Async, Button, Link, Page } from '../components/ui'
import { api } from '../lib/api'
import { formatDate, formatTotal } from '../lib/format'
import { accountFields } from '../lib/forms'
import { useQuery } from '../lib/query'
import type { Account, Contact, Deal } from '../lib/types'

export default function AccountsPage() {
  const accounts = useQuery<Account[]>('/accounts')
  const contacts = useQuery<Contact[]>('/contacts')
  const deals = useQuery<Deal[]>('/deals')
  const [creating, setCreating] = useState(false)
  const contactCount = (account: Account) =>
    contacts.data?.filter((contact) => contact.account_id === account.id).length ?? 0
  const openDeals = (account: Account) =>
    deals.data?.filter((deal) => deal.account_id === account.id && !deal.stage.is_closed) ?? []

  return (
    <Page
      actions={
        <Button onClick={() => setCreating(true)} variant="primary">
          Add account
        </Button>
      }
      subtitle="Companies you sell to."
      title="Accounts"
    >
      <Async query={accounts}>
        {(items) => (
          <DataTable
            columns={[
              {
                header: 'Name',
                render: (account) => (
                  <>
                    <Link to={`/accounts/${account.id}`}>{account.name}</Link>
                    {account.domain && <small className="block">{account.domain}</small>}
                  </>
                ),
                sortBy: (account) => account.name,
              },
              {
                header: 'Industry',
                render: (account) => account.industry ?? '–',
                sortBy: (account) => account.industry ?? '',
              },
              { header: 'Contacts', numeric: true, render: contactCount, sortBy: contactCount },
              {
                header: 'Open deals',
                numeric: true,
                render: (account) => openDeals(account).length,
                sortBy: (account) => openDeals(account).length,
              },
              { header: 'Pipeline', numeric: true, render: (account) => formatTotal(openDeals(account)) },
              {
                header: 'Added',
                render: (account) => formatDate(account.created_at),
                sortBy: (account) => account.created_at,
              },
            ]}
            empty="No accounts yet."
            rows={items}
            searchText={(account) => [account.name, account.domain, account.industry].join(' ')}
          />
        )}
      </Async>
      {creating && (
        <FormDialog
          done="Account added."
          fields={accountFields()}
          mode="create"
          onClose={() => setCreating(false)}
          onSubmit={(values) => api.post('/accounts', values)}
          submitLabel="Add account"
          title="Add account"
        />
      )}
    </Page>
  )
}
