import { Async, Badge, Button, Card, Empty, Page } from '../components/ui'
import { api } from '../lib/api'
import { formatRelative } from '../lib/format'
import { useAction, useQuery } from '../lib/query'
import { navigate, recordPath } from '../lib/router'
import type { Notification } from '../lib/types'

export default function NotificationsPage() {
  const notifications = useQuery<Notification[]>('/notifications?limit=100')
  const { busy, run } = useAction()

  function open(item: Notification, path: string) {
    if (!item.is_read) void run(() => api.post(`/notifications/${item.id}/read`))
    navigate(path)
  }

  return (
    <Page
      actions={
        notifications.data?.some((item) => !item.is_read) && (
          <Button disabled={busy} onClick={() => void run(() => api.post('/notifications/read-all'))}>
            Mark all as read
          </Button>
        )
      }
      title="Notifications"
    >
      <Card>
        <Async query={notifications}>
          {(items) =>
            items.length === 0 ? (
              <Empty>You are all caught up.</Empty>
            ) : (
              <ul className="list">
                {items.map((item) => {
                  const path = recordPath(item.entity_type, item.entity_id)
                  return (
                    <li className="row" key={item.id}>
                      <span>
                        <strong>{item.title}</strong> {!item.is_read && <Badge tone="accent">New</Badge>}
                        <span className="block">{item.message}</span>
                        <small>{formatRelative(item.created_at)}</small>
                      </span>
                      <span className="actions">
                        {path && (
                          <Button onClick={() => open(item, path)} small>
                            Open
                          </Button>
                        )}
                        {!item.is_read && (
                          <Button
                            disabled={busy}
                            onClick={() => void run(() => api.post(`/notifications/${item.id}/read`))}
                            small
                          >
                            Mark as read
                          </Button>
                        )}
                        <Button
                          disabled={busy}
                          onClick={() => void run(() => api.delete(`/notifications/${item.id}`))}
                          small
                          variant="quiet"
                        >
                          Delete
                        </Button>
                      </span>
                    </li>
                  )
                })}
              </ul>
            )
          }
        </Async>
      </Card>
    </Page>
  )
}
