import { useState } from 'react'
import { DataTable } from '../components/DataTable'
import { FormDialog } from '../components/EntityForm'
import { ContactLink } from '../components/records'
import { Async, Badge, Button, ConfirmButton, Link, Page, Status, Tabs } from '../components/ui'
import { api } from '../lib/api'
import { formatDateTime, fullName, isPast } from '../lib/format'
import { PRIORITIES, taskFields } from '../lib/forms'
import { useAction, useQuery } from '../lib/query'
import { useSession } from '../lib/session'
import type { Contact, Deal, Task, User } from '../lib/types'

type Filter = 'mine' | 'open' | 'done'
const PRIORITY_ORDER = { high: 0, med: 1, low: 2 }

export default function TasksPage() {
  const { me } = useSession()
  const tasks = useQuery<Task[]>('/tasks')
  const contacts = useQuery<Contact[]>('/contacts')
  const deals = useQuery<Deal[]>('/deals')
  const users = useQuery<User[]>('/users')
  const [filter, setFilter] = useState<Filter>('mine')
  const [editing, setEditing] = useState<Task | 'new' | null>(null)
  const { busy, run } = useAction()
  const task = editing === 'new' || editing === null ? undefined : editing
  const choices =
    contacts.data && deals.data && users.data
      ? { contacts: contacts.data, deals: deals.data, users: users.data }
      : null

  const matches = (item: Task) =>
    filter === 'done'
      ? item.status !== 'open'
      : item.status === 'open' && (filter === 'open' || item.assigned_user_id === me.user_id)
  const assignee = (item: Task) =>
    users.data?.find((user) => user.id === item.assigned_user_id)?.full_name ?? 'Nobody'

  return (
    <Page
      actions={
        <Button disabled={!choices} onClick={() => setEditing('new')} variant="primary">
          Add task
        </Button>
      }
      title="Tasks"
    >
      <Async query={tasks}>
        {(items) => (
          <DataTable
            columns={[
              {
                header: 'Task',
                render: (item) => (
                  <>
                    <strong>{item.title}</strong>
                    {item.description && <small className="block">{item.description}</small>}
                  </>
                ),
                sortBy: (item) => item.title,
              },
              {
                header: 'Priority',
                render: (item) => (
                  <Badge tone={item.priority === 'high' ? 'warning' : 'neutral'}>
                    {PRIORITIES.find((option) => option.value === item.priority)?.label}
                  </Badge>
                ),
                sortBy: (item) => PRIORITY_ORDER[item.priority],
              },
              {
                header: 'Due',
                render: (item) => (
                  <>
                    {formatDateTime(item.due_at)}{' '}
                    {item.status === 'open' && isPast(item.due_at) && <Badge tone="bad">Overdue</Badge>}
                  </>
                ),
                sortBy: (item) => item.due_at ?? '9999',
              },
              {
                header: 'About',
                render: (item) =>
                  item.deal ? (
                    <Link to={`/deals/${item.deal.id}`}>{item.deal.name}</Link>
                  ) : (
                    <ContactLink contact={item.contact} />
                  ),
              },
              { header: 'Assigned to', render: assignee, sortBy: assignee },
              {
                header: '',
                render: (item) => (
                  <div className="actions">
                    {item.status === 'open' ? (
                      <Button
                        disabled={busy}
                        onClick={() => void run(() => api.post(`/tasks/${item.id}/done`), 'Task done.')}
                        small
                        variant="primary"
                      >
                        Done
                      </Button>
                    ) : (
                      <Status value={item.status} />
                    )}
                    <Button disabled={!choices} onClick={() => setEditing(item)} small>
                      Edit
                    </Button>
                    <ConfirmButton
                      action={() => api.delete(`/tasks/${item.id}`)}
                      done="Task deleted."
                      question={`This deletes "${item.title}".`}
                      small
                    >
                      Delete
                    </ConfirmButton>
                  </div>
                ),
              },
            ]}
            empty="No tasks here."
            filters={
              <Tabs
                label="Show"
                onChange={setFilter}
                options={[
                  { value: 'mine', label: 'Mine' },
                  { value: 'open', label: 'All open' },
                  { value: 'done', label: 'Finished' },
                ]}
                value={filter}
              />
            }
            rows={items.filter(matches)}
            searchText={(item) =>
              [item.title, item.description, item.deal?.name, item.contact && fullName(item.contact)].join(' ')
            }
          />
        )}
      </Async>
      {editing && choices && (
        <FormDialog
          done="Task saved."
          fields={taskFields(choices, task, me.user_id)}
          mode={task ? 'edit' : 'create'}
          onClose={() => setEditing(null)}
          onSubmit={(values) => (task ? api.patch(`/tasks/${task.id}`, values) : api.post('/tasks', values))}
          submitLabel="Save"
          title={task ? 'Edit task' : 'Add task'}
        />
      )}
    </Page>
  )
}
