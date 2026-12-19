import { useState } from 'react'
import { NewDealDialog } from '../components/NewDealDialog'
import { Async, Button, Link, Page, Status } from '../components/ui'
import { api } from '../lib/api'
import { formatDate, formatMoney, formatTotal, fullName } from '../lib/format'
import { useAction, useQuery } from '../lib/query'
import type { Deal, Stage } from '../lib/types'

/** Closed columns would grow forever, so they show only the latest deals. */
const CLOSED_LIMIT = 10

export default function PipelinePage() {
  const stages = useQuery<Stage[]>('/stages')
  const deals = useQuery<Deal[]>('/deals')
  const [creating, setCreating] = useState(false)
  const [dragged, setDragged] = useState<string | null>(null)
  const [target, setTarget] = useState<string | null>(null)
  const { busy, run } = useAction()

  function move(dealId: string, stage: Stage) {
    const deal = deals.data?.find((item) => item.id === dealId)
    if (!deal || deal.stage_id === stage.id) return
    void run(
      () => api.patch(`/deals/${dealId}/stage`, { stage_id: stage.id }),
      `Moved ${deal.name} to ${stage.name}.`,
    )
  }

  return (
    <Page
      actions={
        <Button onClick={() => setCreating(true)} variant="primary">
          Add deal
        </Button>
      }
      subtitle="Drag a card to another stage, or use its menu."
      title="Pipeline"
    >
      <Async query={stages}>
        {(columns) => (
          <Async query={deals}>
            {(items) => (
              <div className="board">
                {columns.map((stage) => {
                  const all = items.filter((deal) => deal.stage_id === stage.id)
                  const shown = stage.is_closed
                    ? all
                        .toSorted((a, b) => (b.closed_at ?? '').localeCompare(a.closed_at ?? ''))
                        .slice(0, CLOSED_LIMIT)
                    : all
                  return (
                    <section
                      className={target === stage.id ? 'board-column target' : 'board-column'}
                      key={stage.id}
                      onDragLeave={(event) => {
                        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setTarget(null)
                      }}
                      onDragOver={(event) => {
                        event.preventDefault()
                        setTarget(stage.id)
                      }}
                      onDrop={(event) => {
                        event.preventDefault()
                        if (dragged && !busy) move(dragged, stage)
                        setTarget(null)
                        setDragged(null)
                      }}
                    >
                      <header>
                        <h2>
                          {stage.name} <span className="count">{all.length}</span>
                        </h2>
                        <small>{formatTotal(all)}</small>
                      </header>
                      {shown.map((deal) => (
                        <article
                          className="deal-card"
                          draggable
                          key={deal.id}
                          onDragEnd={() => {
                            setDragged(null)
                            setTarget(null)
                          }}
                          onDragStart={(event) => {
                            // Firefox only starts a drag that carries data.
                            event.dataTransfer.setData('text/plain', deal.id)
                            setDragged(deal.id)
                          }}
                        >
                          <Link to={`/deals/${deal.id}`}>{deal.name}</Link>
                          <small>{deal.account?.name ?? (deal.contact && fullName(deal.contact))}</small>
                          <div className="row">
                            <strong>{formatMoney(deal.amount, deal.currency)}</strong>
                            {!stage.is_closed && deal.deal_health !== 'healthy' && <Status value={deal.deal_health} />}
                          </div>
                          <div className="row">
                            <small>{formatDate(deal.closed_at ?? deal.expected_close_date)}</small>
                            <select
                              aria-label={`Move ${deal.name} to stage`}
                              disabled={busy}
                              onChange={(event) => {
                                const next = columns.find((item) => item.id === event.target.value)
                                if (next) move(deal.id, next)
                              }}
                              value={stage.id}
                            >
                              {columns.map((option) => (
                                <option key={option.id} value={option.id}>
                                  {option.name}
                                </option>
                              ))}
                            </select>
                          </div>
                        </article>
                      ))}
                      {all.length > shown.length && (
                        <Link className="hint" to="/deals">
                          {all.length - shown.length} more in Deals
                        </Link>
                      )}
                    </section>
                  )
                })}
              </div>
            )}
          </Async>
        )}
      </Async>
      {creating && <NewDealDialog onClose={() => setCreating(false)} />}
    </Page>
  )
}
