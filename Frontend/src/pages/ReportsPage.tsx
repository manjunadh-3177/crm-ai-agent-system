import { useState } from 'react'
import { Async, Bars, Button, Card, Empty, Page, Tile } from '../components/ui'
import { formatMoney, formatNumber } from '../lib/format'
import { useQuery } from '../lib/query'
import type { Deal, Forecast, ReportsPerformance, ReportsPipeline, ReportsSummary } from '../lib/types'

const PERIODS = [
  { value: 'today', label: 'Today' },
  { value: 'last_7_days', label: 'Last 7 days' },
  { value: 'last_30_days', label: 'Last 30 days' },
  { value: 'this_month', label: 'This month' },
  { value: 'last_quarter', label: 'Last quarter' },
  { value: 'this_year', label: 'This year' },
  { value: 'custom', label: 'Custom dates' },
]

export default function ReportsPage() {
  const [period, setPeriod] = useState('this_month')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const incomplete = period === 'custom' && !(start && end)
  const range = period === 'custom' ? `&start_date=${start}&end_date=${end}` : ''
  const report = (name: string) => (incomplete ? null : `/reports/${name}?period=${period}${range}`)

  const summary = useQuery<ReportsSummary>(report('summary'))
  const performance = useQuery<ReportsPerformance>(report('performance'))
  const pipeline = useQuery<ReportsPipeline>(report('pipeline'))
  const deals = useQuery<Deal[]>('/deals')
  const currencies = [...new Set(deals.data?.map((deal) => deal.currency))]
  const money = (value: string | number) =>
    currencies.length === 1 ? formatMoney(value, currencies[0]) : formatNumber(value)

  return (
    <Page subtitle="Days follow the team's timezone." title="Reports">
      <div className="toolbar">
        <select aria-label="Period" onChange={(event) => setPeriod(event.target.value)} value={period}>
          {PERIODS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        {period === 'custom' && (
          <>
            <input aria-label="From" max={end} onChange={(event) => setStart(event.target.value)} type="date" value={start} />
            <input aria-label="To" min={start} onChange={(event) => setEnd(event.target.value)} type="date" value={end} />
          </>
        )}
      </div>
      {currencies.length > 1 && (
        <p className="notice">
          Your deals use {currencies.join(', ')}. These totals add the amounts without converting them.
        </p>
      )}
      {incomplete ? (
        <Empty>Choose both dates.</Empty>
      ) : (
        <>
          <Async query={summary}>
            {(data) => (
              <div className="tiles">
                <Tile label="New contacts" value={data.new_contacts} />
                <Tile label="Deals won" value={data.won_deals} />
                <Tile label="Deals lost" value={data.lost_deals} />
                <Tile detail={`${data.open_deals} open deals`} label="Open pipeline now" value={money(data.pipeline_value)} />
              </div>
            )}
          </Async>
          <Async query={performance}>
            {(data) => (
              <div className="tiles">
                <Tile label="Won revenue" value={money(data.won_revenue)} />
                <Tile label="Closed deals" value={data.closed_deals} />
                <Tile label="Meetings completed" value={data.meetings_completed} />
                <Tile label="Tasks completed" value={data.tasks_completed} />
              </div>
            )}
          </Async>
          <Card title="Deal value by stage">
            <Async query={pipeline}>
              {({ stages }) => (
                <Bars
                  bars={stages.map((stage) => ({
                    label: stage.stage,
                    value: Number(stage.total_value),
                    text: `${money(stage.total_value)} · ${stage.count} ${stage.count === 1 ? 'deal' : 'deals'}`,
                  }))}
                />
              )}
            </Async>
            <p className="hint">Closed stages count only the deals closed in this period.</p>
          </Card>
        </>
      )}
      <ForecastCard money={money} />
    </Page>
  )
}

/** Loaded on request, because it can call the AI model. */
function ForecastCard({ money }: { money: (value: string | number) => string }) {
  const [requested, setRequested] = useState(false)
  const forecast = useQuery<Forecast>(requested ? '/ai/forecast' : null)
  return (
    <Card title="Forecast">
      {!requested ? (
        <>
          <p>Get a short assessment of the pipeline with risks, opportunities and next steps.</p>
          <Button onClick={() => setRequested(true)} variant="primary">
            Create forecast
          </Button>
        </>
      ) : (
        <Async query={forecast}>
          {({ metrics, summary, risks, opportunities, recommended_actions }) => (
            <>
              <div className="tiles">
                <Tile label="Weighted pipeline" value={money(metrics.weighted_pipeline_value)} />
                <Tile label="Expected this month" value={money(metrics.close_this_month_estimate)} />
                <Tile label="Average deal" value={money(metrics.avg_deal_size)} />
              </div>
              <p className="prose">{summary}</p>
              <div className="columns">
                <Points items={risks} title="Risks" />
                <Points items={opportunities} title="Opportunities" />
                <Points items={recommended_actions} title="Next steps" />
              </div>
            </>
          )}
        </Async>
      )}
    </Card>
  )
}

function Points({ title, items }: { title: string; items: string[] }) {
  return (
    <div>
      <h3>{title}</h3>
      {items.length === 0 ? (
        <Empty>None.</Empty>
      ) : (
        <ul>
          {items.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      )}
    </div>
  )
}
