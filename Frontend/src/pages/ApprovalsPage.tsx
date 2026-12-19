import { useState } from 'react'
import { DataTable } from '../components/DataTable'
import { FormDialog } from '../components/EntityForm'
import { Async, Badge, Button, Card, Empty, Link, Page, Status, Tabs } from '../components/ui'
import { api } from '../lib/api'
import { formatDateTime, formatLabel, formatRelative } from '../lib/format'
import { useAction, useQuery } from '../lib/query'
import type { Approval } from '../lib/types'

const RETRYABLE = new Set([null, 'failed', 'blocked', 'cancelled'])

export default function ApprovalsPage() {
  const [tab, setTab] = useState<'pending' | 'history'>('pending')
  return (
    <Page subtitle="AI writes the drafts. Nothing is sent until a person approves it." title="Approvals">
      <Tabs
        label="View"
        onChange={setTab}
        options={[
          { value: 'pending', label: 'To review' },
          { value: 'history', label: 'History' },
        ]}
        value={tab}
      />
      {tab === 'pending' ? <PendingApprovals /> : <ApprovalHistory />}
    </Page>
  )
}

function PendingApprovals() {
  const approvals = useQuery<Approval[]>('/approvals')
  return (
    <Async query={approvals}>
      {(items) =>
        items.length === 0 ? (
          <Card>
            <Empty>There is nothing to review. New drafts appear here on their own.</Empty>
          </Card>
        ) : (
          items.map((approval) => <ApprovalCard approval={approval} key={approval.id} />)
        )
      }
    </Async>
  )
}

function ApprovalCard({ approval }: { approval: Approval }) {
  const { busy, run } = useAction()
  const [dialog, setDialog] = useState<'edit' | 'reject' | null>(null)
  const approve = (channel: 'email' | 'sms') =>
    void run(() => api.post(`/approvals/${approval.id}/approve`, { channel }), 'Approved. Sending now.')

  return (
    <Card>
      <div className="row">
        <div>
          <h2>{approval.subject}</h2>
          <small>
            To <Link to={`/contacts/${approval.contact_id}`}>{approval.contact_name}</Link>
            {approval.deal_id && (
              <>
                {' · '}
                <Link to={`/deals/${approval.deal_id}`}>View deal</Link>
              </>
            )}
            {' · '}
            {formatRelative(approval.created_at)}
          </small>
        </div>
        <Badge tone="accent">{formatLabel(approval.source)}</Badge>
      </div>
      <p className="prose message">{approval.body}</p>
      {approval.sms_body && (
        <details>
          <summary>Text message version</summary>
          <p className="prose message">{approval.sms_body}</p>
        </details>
      )}
      <div className="actions">
        <Button disabled={busy} onClick={() => approve('email')} variant="primary">
          Approve and send email
        </Button>
        {approval.sms_body && (
          <Button disabled={busy} onClick={() => approve('sms')}>
            Approve and send text
          </Button>
        )}
        <Button disabled={busy} onClick={() => setDialog('edit')}>
          Edit
        </Button>
        <Button disabled={busy} onClick={() => setDialog('reject')} variant="danger">
          Reject
        </Button>
      </div>

      {dialog === 'edit' && (
        <FormDialog
          done="Draft saved."
          fields={[
            {
              name: 'subject',
              label: 'Subject',
              required: true,
              maxLength: 255,
              value: approval.subject,
              wide: true,
            },
            {
              name: 'body',
              label: 'Message',
              type: 'textarea',
              required: true,
              maxLength: 20000,
              value: approval.body,
              hint: 'Your signature, address and the unsubscribe link are added when the email is sent.',
            },
          ]}
          mode="edit"
          onClose={() => setDialog(null)}
          onSubmit={(values) =>
            api.patch(`/approvals/${approval.id}/draft`, { subject: approval.subject, body: approval.body, ...values })
          }
          submitLabel="Save draft"
          title="Edit draft"
        />
      )}
      {dialog === 'reject' && (
        <FormDialog
          done="Draft rejected."
          fields={[{ name: 'notes', label: 'Reason (optional)', type: 'textarea', maxLength: 1000 }]}
          mode="create"
          onClose={() => setDialog(null)}
          onSubmit={(values) => api.post(`/approvals/${approval.id}/reject`, values)}
          submitLabel="Reject draft"
          title="Reject draft"
        />
      )}
    </Card>
  )
}

function ApprovalHistory() {
  const history = useQuery<Approval[]>('/approvals/history')
  const { busy, run } = useAction()
  return (
    <Async query={history}>
      {(items) => (
        <DataTable
          columns={[
            {
              header: 'Message',
              render: (item) => (
                <>
                  <strong>{item.subject}</strong>
                  <br />
                  <small>
                    <Link to={`/contacts/${item.contact_id}`}>{item.contact_name}</Link> · {formatLabel(item.source)}
                  </small>
                </>
              ),
              sortBy: (item) => item.subject,
            },
            { header: 'Channel', render: (item) => (item.type === 'sms' ? 'Text' : 'Email') },
            {
              header: 'Decision',
              render: (item) => (
                <>
                  <Status value={item.status} />
                  {item.decision_notes && <small className="block">{item.decision_notes}</small>}
                </>
              ),
              sortBy: (item) => item.status,
            },
            {
              header: 'Delivery',
              render: (item) => (
                <>
                  <Status value={item.execution_status} />
                  {item.execution_detail && <small className="block">{item.execution_detail}</small>}
                </>
              ),
              sortBy: (item) => item.execution_status ?? '',
            },
            {
              header: 'Decided',
              render: (item) => formatDateTime(item.decided_at),
              sortBy: (item) => item.decided_at ?? '',
            },
            {
              header: '',
              render: (item) =>
                item.status !== 'approved' ? null : item.execution_status === 'queued' ? (
                  <Button
                    disabled={busy}
                    onClick={() => void run(() => api.post(`/approvals/${item.id}/cancel`), 'Sending cancelled.')}
                    small
                  >
                    Cancel
                  </Button>
                ) : RETRYABLE.has(item.execution_status) ? (
                  <Button
                    disabled={busy}
                    onClick={() =>
                      void run(
                        () => api.post<Pick<Approval, 'status'>>(`/approvals/${item.id}/retry`),
                        (result) =>
                          result.status === 'pending'
                            ? 'This approval has expired. Please review the draft again.'
                            : 'Sending again.',
                      )
                    }
                    small
                  >
                    Retry
                  </Button>
                ) : null,
            },
          ]}
          empty="No decisions yet."
          rows={items}
          searchText={(item) => `${item.subject} ${item.contact_name} ${item.status} ${item.execution_status ?? ''}`}
        />
      )}
    </Async>
  )
}
