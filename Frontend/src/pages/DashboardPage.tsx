import { useState } from 'react'
import { ContactLink, LeadScore } from '../components/records'
import { Async, Badge, Button, Card, Empty, Link, Page, Status, Tile } from '../components/ui'
import { api } from '../lib/api'
import { formatDateTime, formatTotal, isPast } from '../lib/format'
import { useAction, useQuery } from '../lib/query'
import { useSession } from '../lib/session'
import type { Approval, AssistantReply, Contact, Deal, Meeting, Task } from '../lib/types'

export default function DashboardPage() {
  const { me, isAdmin } = useSession()
  const deals = useQuery<Deal[]>('/deals')
  const contacts = useQuery<Contact[]>('/contacts')
  const approvals = useQuery<Approval[]>('/approvals')
  const tasks = useQuery<Task[]>('/tasks/my')
  const meetings = useQuery<Meeting[]>('/meetings/upcoming')

  const open = deals.data?.filter((deal) => !deal.stage.is_closed) ?? []
  const attention = open.filter((deal) => deal.deal_health !== 'healthy')
  const hotLeads =
    contacts.data?.filter((contact) => contact.lead_tier === 'Hot').sort((a, b) => b.lead_score - a.lead_score) ?? []
  const isEmpty = deals.data?.length === 0 && contacts.data?.length === 0

  return (
    <Page subtitle={me.team_name} title={me.full_name ? `Welcome, ${me.full_name}` : 'Dashboard'}>
      {isEmpty && <GettingStarted canLoadSample={isAdmin} />}

      <div className="tiles">
        <Tile label="Open pipeline" to="/pipeline" value={deals.data ? formatTotal(open) : '…'} />
        <Tile label="Open deals" to="/deals" value={deals.data ? open.length : '…'} />
        <Tile
          detail={attention.length > 0 ? 'Quiet for a week or more, or past the close date' : undefined}
          label="Need attention"
          value={deals.data ? attention.length : '…'}
        />
        <Tile label="Drafts to approve" to="/approvals" value={approvals.data?.length ?? '…'} />
      </div>

      <AssistantBox />

      <div className="columns">
        <Card title="Deals that need attention">
          <Async query={deals}>
            {() =>
              attention.length === 0 ? (
                <Empty>Every open deal is on track.</Empty>
              ) : (
                <ul className="list">
                  {attention.slice(0, 5).map((deal) => (
                    <li key={deal.id}>
                      <span className="row">
                        <Link to={`/deals/${deal.id}`}>{deal.name}</Link>
                        <Status value={deal.deal_health} />
                      </span>
                      <small>{deal.deal_reason}</small>
                    </li>
                  ))}
                </ul>
              )
            }
          </Async>
        </Card>

        <Card title="My tasks">
          <Async query={tasks}>
            {(items) =>
              items.length === 0 ? (
                <Empty>You have no open tasks.</Empty>
              ) : (
                <ul className="list">
                  {items.map((task) => (
                    <li key={task.id}>
                      <span className="row">
                        <Link to="/tasks">{task.title}</Link>
                        {isPast(task.due_at) && <Badge tone="bad">Overdue</Badge>}
                      </span>
                      <small>{task.due_at ? `Due ${formatDateTime(task.due_at)}` : 'No due date'}</small>
                    </li>
                  ))}
                </ul>
              )
            }
          </Async>
        </Card>

        <Card title="Next meetings">
          <Async query={meetings}>
            {(items) =>
              items.length === 0 ? (
                <Empty>No upcoming meetings.</Empty>
              ) : (
                <ul className="list">
                  {items.map((meeting) => (
                    <li key={meeting.id}>
                      <Link to="/calendar">{meeting.title}</Link>
                      <small className="block">
                        {formatDateTime(meeting.starts_at)} <ContactLink contact={meeting.contact} />
                      </small>
                    </li>
                  ))}
                </ul>
              )
            }
          </Async>
        </Card>

        <Card title="Hot leads">
          <Async query={contacts}>
            {() =>
              hotLeads.length === 0 ? (
                <Empty>No hot leads yet.</Empty>
              ) : (
                <ul className="list">
                  {hotLeads.slice(0, 5).map((contact) => (
                    <li className="row" key={contact.id}>
                      <ContactLink contact={contact} />
                      <LeadScore contact={contact} />
                    </li>
                  ))}
                </ul>
              )
            }
          </Async>
        </Card>
      </div>
    </Page>
  )
}

function GettingStarted({ canLoadSample }: { canLoadSample: boolean }) {
  const { busy, run } = useAction()
  return (
    <Card title="Get started">
      <p>
        This workspace is empty. <Link to="/contacts">Add a contact</Link>
        {' or '}
        <Link to="/import-export">import a CSV file</Link>.
        {canLoadSample && ' You can also load sample data to look around.'}
      </p>
      {canLoadSample && (
        <Button
          disabled={busy}
          onClick={() => void run(() => api.post('/team/sample-data'), 'Sample data loaded.')}
          variant="primary"
        >
          Load sample data
        </Button>
      )}
    </Card>
  )
}

const FIRST_QUESTIONS = ['How is the pipeline?', 'Which deals are stalled?', 'Who are our hot leads?']

function AssistantBox() {
  const [message, setMessage] = useState('')
  const [turns, setTurns] = useState<{ question: string; reply: AssistantReply }[]>([])
  const { busy, run } = useAction()
  const suggestions = turns.at(-1)?.reply.suggested_actions ?? FIRST_QUESTIONS

  async function ask(question: string) {
    const text = question.trim()
    if (!text || busy) return
    const reply = await run(() => api.post<AssistantReply>('/ai/assistant', { message: text }))
    if (!reply) return
    setTurns((previous) => [...previous.slice(-4), { question: text, reply }])
    setMessage('')
  }

  return (
    <Card title="Ask your CRM">
      <div aria-live="polite" className="chat">
        {turns.map(({ question, reply }, index) => (
          <div key={index}>
            <p className="bubble outbound">{question}</p>
            <p className="bubble inbound">
              {reply.answer}
              {typeof reply.data.approval_id === 'string' && (
                <>
                  {' '}
                  <Link to="/approvals">Review the draft</Link>
                </>
              )}
            </p>
          </div>
        ))}
      </div>
      <form
        className="row"
        onSubmit={(event) => {
          event.preventDefault()
          void ask(message)
        }}
      >
        <input
          aria-label="Question"
          className="grow"
          maxLength={2000}
          onChange={(event) => setMessage(event.target.value)}
          placeholder="Ask about deals, leads, tasks, or request a draft"
          value={message}
        />
        <Button disabled={busy || !message.trim()} type="submit" variant="primary">
          {busy ? 'Thinking…' : 'Ask'}
        </Button>
      </form>
      <div className="actions">
        {suggestions.map((suggestion) => (
          <Button disabled={busy} key={suggestion} onClick={() => void ask(suggestion)} small>
            {suggestion}
          </Button>
        ))}
      </div>
    </Card>
  )
}
