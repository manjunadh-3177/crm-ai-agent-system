import { Async, Button, Card, Empty, Link, Page, Status, Tile } from '../components/ui'
import { api } from '../lib/api'
import { formatAgent, formatLabel, formatRelative, formatTime } from '../lib/format'
import { useAction, useQuery } from '../lib/query'
import type { AgentConsole, AgentRun } from '../lib/types'

export default function AgentsPage() {
  const agents = useQuery<AgentConsole>('/agents')
  const { busy, run } = useAction()
  const start = (name: string) =>
    void run(() => api.post(`/agents/${name}/run`), `${formatAgent(name)} started. Results appear below.`)

  return (
    <Page
      actions={
        <Button disabled={busy} onClick={() => start('pipeline_review')} variant="primary">
          Review pipeline now
        </Button>
      }
      subtitle="Five agents work on your CRM data. They can draft and flag, but they cannot send."
      title="Agents"
    >
      <Async query={agents}>
        {({ health, agents: items, runs }) => (
          <>
            {health.ai !== 'ok' && (
              <p className="notice">No AI provider is configured. Agents use built-in templates and rules until you add an API key.</p>
            )}
            <div className="tiles">
              <Tile
                detail={health.workers === 'online' ? undefined : 'Jobs run inside the API process'}
                label="Background worker"
                value={<Status value={health.workers} />}
              />
              <Tile label="Redis" value={<Status value={health.redis} />} />
              <Tile
                detail={health.ai === 'ok' ? health.provider : undefined}
                label="AI model"
                value={health.ai === 'ok' ? health.model : 'None'}
              />
              <Tile label="Running now" value={health.running_count} />
            </div>
            <div className="columns">
              {items.map((agent) => (
                <Card
                  actions={
                    <Button disabled={busy} onClick={() => start(agent.name)} small>
                      Run
                    </Button>
                  }
                  key={agent.name}
                  title={formatAgent(agent.name)}
                >
                  <p>{agent.description}</p>
                  <p>
                    <Status value={agent.status} /> {agent.last_message}
                  </p>
                  <small>
                    Last run {formatRelative(agent.last_run_at)} · {agent.runs_today} today · {agent.completed_count}{' '}
                    completed, {agent.failed_count} failed recently
                  </small>
                </Card>
              ))}
            </div>
            <Card title="Recent runs">
              {runs.length === 0 ? (
                <Empty>No runs yet. Add a contact, or run an agent.</Empty>
              ) : (
                <ul className="list">
                  {runs.map((item) => (
                    <RunRow key={item.id} run={item} />
                  ))}
                </ul>
              )}
            </Card>
          </>
        )}
      </Async>
    </Page>
  )
}

function RunRow({ run }: { run: AgentRun }) {
  return (
    <li>
      <details>
        <summary>
          <span className="row">
            <strong>{formatAgent(run.graph_name)}</strong>
            <Status value={run.status} />
          </span>
          <small className="block">
            {run.result} · {formatLabel(run.event_name)} · {formatRelative(run.created_at)} ·{' '}
            {(run.duration_ms / 1000).toFixed(1)} s
          </small>
        </summary>
        <ol className="steps">
          {run.steps.map((step, index) => (
            <li key={index}>
              <small>{formatTime(step.time)}</small> <strong>{formatAgent(step.agent)}</strong> {step.message}
            </li>
          ))}
        </ol>
        {run.error && <p className="notice bad">{run.error}</p>}
        <div className="actions">
          {run.contact_id && <Link to={`/contacts/${run.contact_id}`}>Contact</Link>}
          {run.deal_id && <Link to={`/deals/${run.deal_id}`}>Deal</Link>}
          {run.approval_id && <Link to="/approvals">Approval</Link>}
        </div>
      </details>
    </li>
  )
}
