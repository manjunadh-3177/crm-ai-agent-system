import { useState } from 'react'
import { DataTable } from '../components/DataTable'
import { NewDealDialog } from '../components/NewDealDialog'
import { ContactLink } from '../components/records'
import { Async, Button, Link, Page, Status, Tabs } from '../components/ui'
import { api } from '../lib/api'
import { formatBulk, formatDate, formatMoney } from '../lib/format'
import { useAction, useQuery } from '../lib/query'
import type { BulkResult, Deal, Stage } from '../lib/types'

type Filter = 'open' | 'closed' | 'all'

export default function DealsPage() {
  const deals = useQuery<Deal[]>('/deals')
  const stages = useQuery<Stage[]>('/stages')
  const [creating, setCreating] = useState(false)
  const [filter, setFilter] = useState<Filter>('open')
  const { busy, run } = useAction()

  async function moveAll(ids: string[], stageId: string, clear: () => void) {
    const result = await run(
      () => api.post<BulkResult>('/deals/bulk-stage', { ids, stage_id: stageId }),
      (outcome) => formatBulk(outcome, 'moved'),
    )
    if (result) clear()
  }

  return (
    <Page
      actions={
        <Button onClick={() => setCreating(true)} variant="primary">
          Add deal
        </Button>
      }
      title="Deals"
    >
      <Async query={deals}>
        {(items) => (
          <DataTable
            bulkActions={(ids, clear) => (
              <select
                aria-label="Move selected deals to stage"
                disabled={busy}
                onChange={(event) => void moveAll(ids, event.target.value, clear)}
                value=""
              >
                <option value="">Move to…</option>
                {stages.data?.map((stage) => (
                  <option key={stage.id} value={stage.id}>
                    {stage.name}
                  </option>
                ))}
              </select>
            )}
            columns={[
              {
                header: 'Deal',
                render: (deal) => (
                  <>
                    <Link to={`/deals/${deal.id}`}>{deal.name}</Link>
                    <small className="block">{deal.account?.name ?? <ContactLink contact={deal.contact} />}</small>
                  </>
                ),
                sortBy: (deal) => deal.name,
              },
              { header: 'Stage', render: (deal) => deal.stage.name, sortBy: (deal) => deal.stage.position },
              {
                header: 'Amount',
                numeric: true,
                render: (deal) => formatMoney(deal.amount, deal.currency),
                sortBy: (deal) => Number(deal.amount ?? 0),
              },
              {
                header: 'Health',
                render: (deal) => !deal.stage.is_closed && <Status value={deal.deal_health} />,
                sortBy: (deal) => deal.deal_health,
              },
              {
                header: 'Owner',
                render: (deal) => deal.owner?.full_name ?? 'Nobody',
                sortBy: (deal) => deal.owner?.full_name ?? '',
              },
              {
                header: 'Closes',
                render: (deal) => formatDate(deal.closed_at ?? deal.expected_close_date),
                sortBy: (deal) => deal.closed_at ?? deal.expected_close_date ?? '9999',
              },
            ]}
            empty="No deals here yet."
            filters={
              <Tabs
                label="Show"
                onChange={setFilter}
                options={[
                  { value: 'open', label: 'Open' },
                  { value: 'closed', label: 'Closed' },
                  { value: 'all', label: 'All' },
                ]}
                value={filter}
              />
            }
            rows={items.filter((deal) => filter === 'all' || deal.stage.is_closed === (filter === 'closed'))}
            searchText={(deal) =>
              [
                deal.name,
                deal.account?.name,
                deal.contact?.first_name,
                deal.contact?.last_name,
                deal.owner?.full_name,
                deal.stage.name,
              ].join(' ')
            }
          />
        )}
      </Async>
      {creating && <NewDealDialog onClose={() => setCreating(false)} />}
    </Page>
  )
}
