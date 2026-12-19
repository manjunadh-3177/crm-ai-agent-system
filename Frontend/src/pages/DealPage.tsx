import { useState } from 'react'
import { EntityForm, FormDialog } from '../components/EntityForm'
import { ContactLink, DraftEmailButton, EmailsCard, NotesCard, ScheduleButton, SummaryButton } from '../components/records'
import { Async, Button, Card, ConfirmButton, Details, Empty, Link, Page, Status } from '../components/ui'
import { api, saveFile } from '../lib/api'
import { formatDate, formatDateTime, formatLabel, formatMoney, formatRelative, fullName } from '../lib/format'
import { contactOptions, dealFields, STAKEHOLDER_ROLES } from '../lib/forms'
import { useAction, useQuery } from '../lib/query'
import { navigate } from '../lib/router'
import type { Account, Contact, Deal, LineItem, Product, Proposal, Stage, TimelineItem, User } from '../lib/types'

const BACK = { to: '/deals', label: 'Deals' }

export default function DealPage({ id }: { id: string }) {
  const deal = useQuery<Deal>(`/deals/${id}`)
  if (deal.data) return <DealView deal={deal.data} />
  return (
    <Page back={BACK} title="Deal">
      <Async query={deal}>{() => null}</Async>
    </Page>
  )
}

function DealView({ deal }: { deal: Deal }) {
  const stages = useQuery<Stage[]>('/stages')
  const contacts = useQuery<Contact[]>('/contacts')
  const accounts = useQuery<Account[]>('/accounts')
  const users = useQuery<User[]>('/users')
  const [editing, setEditing] = useState(false)
  const { busy, run } = useAction()
  const choices =
    stages.data && contacts.data && accounts.data && users.data
      ? { stages: stages.data, contacts: contacts.data, accounts: accounts.data, users: users.data }
      : null
  const target = { deal_id: deal.id }

  return (
    <Page
      actions={
        <>
          {deal.contact?.consent_email && <DraftEmailButton target={target} />}
          <ScheduleButton target={target} />
          {deal.contact_id && <SummaryButton contactId={deal.contact_id} dealId={deal.id} />}
          <Button disabled={!choices} onClick={() => setEditing(true)}>
            Edit
          </Button>
          <ConfirmButton
            action={() => api.delete(`/deals/${deal.id}`)}
            done="Deal deleted."
            onDone={() => navigate('/deals')}
            question={`This deletes ${deal.name} with its line items and stakeholders.`}
          >
            Delete
          </ConfirmButton>
        </>
      }
      back={BACK}
      subtitle={
        <span className="actions">
          <select
            aria-label="Stage"
            disabled={busy || !stages.data}
            onChange={(event) =>
              void run(
                () => api.patch<Deal>(`/deals/${deal.id}/stage`, { stage_id: event.target.value }),
                (moved) => `Moved to ${moved.stage.name}.`,
              )
            }
            value={deal.stage_id}
          >
            {(stages.data ?? [deal.stage]).map((stage) => (
              <option key={stage.id} value={stage.id}>
                {stage.name}
              </option>
            ))}
          </select>
          {!deal.stage.is_closed && <Status value={deal.deal_health} />}
        </span>
      }
      title={deal.name}
    >
      <div className="columns">
        <Card title="Details">
          <Details
            items={[
              ['Amount', formatMoney(deal.amount, deal.currency)],
              ['Probability', deal.probability === null ? null : `${deal.probability}%`],
              deal.closed_at
                ? ['Closed', formatDate(deal.closed_at)]
                : ['Expected close', formatDate(deal.expected_close_date)],
              ['Contact', <ContactLink contact={deal.contact} />],
              ['Account', deal.account && <Link to={`/accounts/${deal.account.id}`}>{deal.account.name}</Link>],
              ['Owner', deal.owner?.full_name],
              ['Last activity', formatRelative(deal.last_activity_at)],
              ['Assessment', deal.deal_reason],
            ]}
          />
        </Card>
        <LineItems deal={deal} />
        <Proposals deal={deal} />
        {deal.account_id && <Stakeholders contacts={contacts.data ?? []} deal={deal} />}
        <EmailsCard filter={`deal_id=${deal.id}`} />
        <NotesCard entityId={deal.id} entityType="deal" />
        <Timeline dealId={deal.id} />
      </div>
      {editing && choices && (
        <FormDialog
          done="Deal saved."
          fields={dealFields(choices, deal)}
          mode="edit"
          onClose={() => setEditing(false)}
          onSubmit={(values) => api.patch(`/deals/${deal.id}`, values)}
          submitLabel="Save"
          title="Edit deal"
        />
      )}
    </Page>
  )
}

function LineItems({ deal }: { deal: Deal }) {
  const products = useQuery<Product[]>('/products')
  const [editing, setEditing] = useState<LineItem | null>(null)
  // The API only accepts products in the deal's currency.
  const available = products.data?.filter((product) => product.currency === deal.currency) ?? []
  const path = `/deals/${deal.id}/line-items`

  return (
    <Card title="Line items">
      {deal.line_items.length === 0 ? (
        <Empty>
          {deal.amount === null
            ? 'No products yet. Their total becomes the deal amount.'
            : 'No products yet. The amount you entered for the deal stays as it is.'}
        </Empty>
      ) : (
        <ul className="list">
          {deal.line_items.map((item) => (
            <li className="row" key={item.id}>
              <span>
                <strong>{item.product.name}</strong>
                <small className="block">
                  {Number(item.quantity)} × {formatMoney(item.unit_price, item.currency)} ={' '}
                  {formatMoney(item.subtotal, item.currency)}
                </small>
              </span>
              <span className="actions">
                <Button onClick={() => setEditing(item)} small>
                  Edit
                </Button>
                <ConfirmButton
                  action={() => api.delete(`${path}/${item.id}`)}
                  done="Line item removed."
                  question={`This removes ${item.product.name} and updates the deal amount.`}
                  small
                >
                  Remove
                </ConfirmButton>
              </span>
            </li>
          ))}
        </ul>
      )}
      {available.length > 0 ? (
        <EntityForm
          done="Line item added."
          fields={[
            {
              name: 'product_id',
              label: 'Product',
              type: 'select',
              required: true,
              options: available.map((product) => ({
                value: product.id,
                label: `${product.name} (${formatMoney(product.price, product.currency)})`,
              })),
            },
            { name: 'quantity', label: 'Quantity', type: 'number', required: true, min: 0.01, step: '0.01', value: 1 },
          ]}
          mode="create"
          onSubmit={(values) => api.post(path, values)}
          submitLabel="Add line item"
        />
      ) : (
        products.data && (
          <p className="hint">
            There are no products in {deal.currency}. <Link to="/products">Add one</Link> to use it here.
          </p>
        )
      )}
      {editing && (
        <FormDialog
          done="Line item saved."
          fields={[
            {
              name: 'quantity',
              label: 'Quantity',
              type: 'number',
              required: true,
              min: 0.01,
              step: '0.01',
              value: editing.quantity,
            },
            {
              name: 'unit_price',
              label: 'Unit price',
              type: 'number',
              required: true,
              min: 0,
              step: '0.01',
              value: editing.unit_price,
            },
          ]}
          mode="edit"
          onClose={() => setEditing(null)}
          onSubmit={(values) => api.patch(`${path}/${editing.id}`, values)}
          submitLabel="Save"
          title={`Edit ${editing.product.name}`}
        />
      )}
    </Card>
  )
}

function Stakeholders({ deal, contacts }: { deal: Deal; contacts: Contact[] }) {
  const { busy, run } = useAction()
  const path = `/deals/${deal.id}/stakeholders`
  const taken = new Set(deal.stakeholders.map((item) => item.contact_id))
  const available = contacts.filter((contact) => !taken.has(contact.id))

  return (
    <Card title="Stakeholders">
      {deal.stakeholders.length === 0 ? (
        <Empty>Who decides, who supports you, and who does not?</Empty>
      ) : (
        <ul className="list">
          {deal.stakeholders.map((item) => (
            <li className="row" key={item.id}>
              <ContactLink contact={item.contact} />
              <span className="actions">
                <select
                  aria-label={`Role of ${fullName(item.contact)}`}
                  disabled={busy}
                  onChange={(event) =>
                    void run(() => api.patch(`${path}/${item.id}`, { role: event.target.value }), 'Role changed.')
                  }
                  value={item.role}
                >
                  {STAKEHOLDER_ROLES.map((role) => (
                    <option key={role.value} value={role.value}>
                      {role.label}
                    </option>
                  ))}
                </select>
                <ConfirmButton
                  action={() => api.delete(`${path}/${item.id}`)}
                  done="Stakeholder removed."
                  question={`This removes ${fullName(item.contact)} from the deal. The contact stays.`}
                  small
                >
                  Remove
                </ConfirmButton>
              </span>
            </li>
          ))}
        </ul>
      )}
      {available.length > 0 && (
        <EntityForm
          done="Stakeholder added."
          fields={[
            { name: 'contact_id', label: 'Contact', type: 'select', required: true, options: contactOptions(available) },
            { name: 'role', label: 'Role', type: 'select', required: true, options: STAKEHOLDER_ROLES },
          ]}
          mode="create"
          onSubmit={(values) => api.post(path, values)}
          submitLabel="Add stakeholder"
        />
      )}
    </Card>
  )
}

function Proposals({ deal }: { deal: Deal }) {
  const proposals = useQuery<Proposal[]>(`/deals/${deal.id}/proposals`)
  const { busy, run } = useAction()
  return (
    <Card
      actions={
        <Button
          disabled={busy}
          onClick={() => void run(() => api.post(`/deals/${deal.id}/proposals`), 'Proposal created.')}
          small
        >
          {busy ? 'Writing…' : 'Write proposal'}
        </Button>
      }
      title="Proposals"
    >
      <Async query={proposals}>
        {(items) =>
          items.length === 0 ? (
            <Empty>None yet. Moving the deal to the Proposal stage also creates one.</Empty>
          ) : (
            <ul className="list">
              {items.map((proposal) => (
                <li key={proposal.id}>
                  <details>
                    <summary>
                      <strong>{proposal.title}</strong>
                      <small className="block">{formatDateTime(proposal.created_at)}</small>
                    </summary>
                    <pre className="document">{proposal.content}</pre>
                    <Button onClick={() => saveFile(`${proposal.title}.md`, new Blob([proposal.content]))} small>
                      Download
                    </Button>
                  </details>
                </li>
              ))}
            </ul>
          )
        }
      </Async>
    </Card>
  )
}

function Timeline({ dealId }: { dealId: string }) {
  const timeline = useQuery<TimelineItem[]>(`/deals/${dealId}/timeline`)
  return (
    <Card title="Timeline">
      <Async query={timeline}>
        {(items) =>
          items.length === 0 ? (
            <Empty>Nothing has happened yet.</Empty>
          ) : (
            <ul className="list timeline">
              {items.map((item) => (
                <li key={item.id}>
                  {item.description || formatLabel(item.type)}
                  <small className="block">{formatDateTime(item.time)}</small>
                </li>
              ))}
            </ul>
          )
        }
      </Async>
    </Card>
  )
}
