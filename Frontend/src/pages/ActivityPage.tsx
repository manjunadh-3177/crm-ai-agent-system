import { useState } from 'react'
import { DataTable } from '../components/DataTable'
import { Async, Card, Empty, Link, Page, Tabs } from '../components/ui'
import { formatDateTime, formatLabel, formatRelative } from '../lib/format'
import { useQuery } from '../lib/query'
import { recordPath } from '../lib/router'
import { useSession } from '../lib/session'
import type { ActivityItem, AuditLog, User } from '../lib/types'

export default function ActivityPage() {
  const { isAdmin } = useSession()
  const [tab, setTab] = useState<'feed' | 'audit'>('feed')
  return (
    <Page subtitle="What people, agents and automations did." title="Activity">
      {isAdmin && (
        <Tabs
          label="View"
          onChange={setTab}
          options={[
            { value: 'feed', label: 'Feed' },
            { value: 'audit', label: 'Audit log' },
          ]}
          value={tab}
        />
      )}
      {tab === 'feed' ? <Feed /> : <AuditLogTable />}
    </Page>
  )
}

function Feed() {
  const feed = useQuery<ActivityItem[]>('/activity-feed')
  return (
    <Card>
      <Async query={feed}>
        {(items) =>
          items.length === 0 ? (
            <Empty>Nothing has happened yet.</Empty>
          ) : (
            <ul className="list timeline">
              {items.map((item) => {
                const path = recordPath(item.entity_type, item.entity_id)
                return (
                  <li key={item.id}>
                    <strong>{path ? <Link to={path}>{item.title}</Link> : item.title}</strong>
                    {item.description !== item.title && <span className="block">{item.description}</span>}
                    <small className="block">{formatRelative(item.time)}</small>
                  </li>
                )
              })}
            </ul>
          )
        }
      </Async>
    </Card>
  )
}

function AuditLogTable() {
  const logs = useQuery<AuditLog[]>('/audit-logs?limit=200')
  const users = useQuery<User[]>('/users')
  const actor = (log: AuditLog) =>
    users.data?.find((user) => user.id === log.actor_id)?.full_name ?? formatLabel(log.actor_id ?? log.actor_type)
  return (
    <Async query={logs}>
      {(items) => (
        <DataTable
          columns={[
            { header: 'Time', render: (log) => formatDateTime(log.created_at), sortBy: (log) => log.created_at },
            { header: 'Who', render: actor, sortBy: actor },
            { header: 'Action', render: (log) => formatLabel(log.action), sortBy: (log) => log.action },
            {
              header: 'Record',
              render: (log) => {
                const path = recordPath(log.entity_type, log.entity_id)
                return path && !log.action.endsWith('.deleted') ? (
                  <Link to={path}>{formatLabel(log.entity_type)}</Link>
                ) : (
                  formatLabel(log.entity_type)
                )
              },
              sortBy: (log) => log.entity_type,
            },
          ]}
          empty="No entries yet."
          rows={items}
          searchText={(log) => [actor(log), formatLabel(log.action), log.entity_type].join(' ')}
        />
      )}
    </Async>
  )
}
