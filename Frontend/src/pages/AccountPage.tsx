import { useState } from 'react'
import { FormDialog } from '../components/EntityForm'
import { NotesCard, ResearchButton } from '../components/records'
import { Async, Button, Card, ConfirmButton, Empty, Link, Page, Tile } from '../components/ui'
import { api } from '../lib/api'
import { formatDate, formatLabel, formatMoney, formatRelative, formatTotal, fullName } from '../lib/format'
import { accountFields } from '../lib/forms'
import { useQuery } from '../lib/query'
import { navigate } from '../lib/router'
import type { AccountDetail, Deal } from '../lib/types'

const BACK = { to: '/accounts', label: 'Accounts' }

export default function AccountPage({ id }: { id: string }) {
  const account = useQuery<AccountDetail>(`/accounts/${id}`)
  if (account.data) return <AccountView account={account.data} />
  return (
    <Page back={BACK} title="Account">
      <Async query={account}>{() => null}</Async>
    </Page>
  )
}

function AccountView({ account }: { account: AccountDetail }) {
  const [editing, setEditing] = useState(false)
  // The detail response has no currencies, so amounts come from the deals themselves.
  const deals = useQuery<Deal[]>('/deals')
  const own = deals.data?.filter((deal) => deal.account_id === account.id) ?? []
  const open = own.filter((deal) => !deal.stage.is_closed)
  const closed = own.filter((deal) => deal.stage.is_closed)

  return (
    <Page
      actions={
        <>
          <ResearchButton id={account.id} type="account" />
          <Button onClick={() => setEditing(true)}>Edit</Button>
          <ConfirmButton
            action={() => api.delete(`/accounts/${account.id}`)}
            done="Account deleted."
            onDone={() => navigate('/accounts')}
            question={`This deletes ${account.name}. Its contacts stay.`}
          >
            Delete
          </ConfirmButton>
        </>
      }
      back={BACK}
      subtitle={[account.industry, account.website].filter(Boolean).join(' · ')}
      title={account.name}
    >
      <div className="tiles">
        <Tile label="Contacts" value={account.activity_summary.total_contacts} />
        <Tile label="Open deals" value={account.activity_summary.total_open_deals} />
        <Tile label="Open pipeline" value={formatTotal(open)} />
        <Tile label="Last activity" value={formatRelative(account.activity_summary.last_activity_at)} />
      </div>
      <div className="columns">
        <Card title="Contacts">
          {account.contacts.length === 0 ? (
            <Empty>No contacts at this account.</Empty>
          ) : (
            <ul className="list">
              {account.contacts.map((contact) => (
                <li key={contact.id}>
                  <Link to={`/contacts/${contact.id}`}>{fullName(contact)}</Link>
                  <small className="block">{contact.email}</small>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Open deals">
          <DealList deals={open} empty="No open deals." />
        </Card>
        <Card title="Closed deals">
          <DealList deals={closed} empty="No closed deals." />
        </Card>
        <Card title="Stakeholders">
          {account.stakeholders.length === 0 ? (
            <Empty>Add stakeholders on a deal to see them here.</Empty>
          ) : (
            <ul className="list">
              {account.stakeholders.map((item) => (
                <li key={`${item.deal_name}-${item.contact_name}`}>
                  <strong>{item.contact_name}</strong>
                  <small className="block">
                    {formatLabel(item.role)} · {item.deal_name}
                  </small>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <NotesCard entityId={account.id} entityType="account" />
      </div>
      {editing && (
        <FormDialog
          done="Account saved."
          fields={accountFields({ name: account.name, domain: account.website, industry: account.industry })}
          mode="edit"
          onClose={() => setEditing(false)}
          onSubmit={(values) => api.patch(`/accounts/${account.id}`, values)}
          submitLabel="Save"
          title="Edit account"
        />
      )}
    </Page>
  )
}

function DealList({ deals, empty }: { deals: Deal[]; empty: string }) {
  if (deals.length === 0) return <Empty>{empty}</Empty>
  return (
    <ul className="list">
      {deals.map((deal) => (
        <li key={deal.id}>
          <Link to={`/deals/${deal.id}`}>{deal.name}</Link>
          <small className="block">
            {deal.stage.name} · {formatMoney(deal.amount, deal.currency)}
            {deal.closed_at && ` · closed ${formatDate(deal.closed_at)}`}
          </small>
        </li>
      ))}
    </ul>
  )
}
