import { useState } from 'react'
import { EntityForm, FormDialog } from '../components/EntityForm'
import { Async, Badge, Button, Card, ConfirmButton, Details, Page } from '../components/ui'
import { api } from '../lib/api'
import { formatLabel } from '../lib/format'
import { PERSON_FIELDS, ROLES, TIMEZONES } from '../lib/forms'
import { useAction, useQuery } from '../lib/query'
import { useSession } from '../lib/session'
import type { Team, User } from '../lib/types'

export default function SettingsPage() {
  const { isAdmin, me } = useSession()
  const [adding, setAdding] = useState(false)
  const team = useQuery<Team>('/team')
  const users = useQuery<User[]>('/users')

  return (
    <Page title="Settings">
      <Card title="Team">
        <Async query={team}>
          {(data) => (
            <>
              {!data.postal_address && (
                <p className="notice">
                  Emails cannot be sent yet. The law in many countries requires a postal address in business email.
                </p>
              )}
              {isAdmin ? (
                <EntityForm
                  done="Settings saved."
                  fields={[
                    { name: 'name', label: 'Team name', required: true, maxLength: 255, value: data.name },
                    {
                      name: 'timezone',
                      label: 'Timezone',
                      type: 'select',
                      required: true,
                      options: TIMEZONES.some((zone) => zone.value === data.timezone)
                        ? TIMEZONES
                        : [{ value: data.timezone, label: data.timezone }, ...TIMEZONES],
                      value: data.timezone,
                    },
                    {
                      name: 'postal_address',
                      label: 'Postal address',
                      type: 'textarea',
                      maxLength: 500,
                      value: data.postal_address,
                      hint: 'Added to the end of every email.',
                    },
                    {
                      name: 'email_signature',
                      label: 'Email signature',
                      type: 'textarea',
                      maxLength: 1000,
                      value: data.email_signature,
                    },
                  ]}
                  mode="edit"
                  onSubmit={(values) => api.patch('/team', values)}
                  submitLabel="Save"
                />
              ) : (
                <>
                  <Details
                    items={[
                      ['Team name', data.name],
                      ['Timezone', data.timezone],
                      ['Postal address', data.postal_address],
                      ['Email signature', data.email_signature],
                    ]}
                  />
                  <p className="hint">Only admins can change these.</p>
                </>
              )}
            </>
          )}
        </Async>
      </Card>
      <Card
        actions={
          isAdmin && (
            <Button onClick={() => setAdding(true)} small>
              Add person
            </Button>
          )
        }
        title="People"
      >
        <Async query={users}>
          {(items) => (
            <ul className="list">
              {items.map((user) => (
                <li className="row" key={user.id}>
                  <span>
                    <strong>{user.full_name}</strong>
                    <small className="block">{user.email}</small>
                  </span>
                  {isAdmin && user.id !== me.user_id ? <PersonControls user={user} /> : <Badge>{formatLabel(user.role)}</Badge>}
                </li>
              ))}
            </ul>
          )}
        </Async>
      </Card>
      {adding && (
        <FormDialog
          done="Person added."
          fields={PERSON_FIELDS}
          mode="create"
          onClose={() => setAdding(false)}
          onSubmit={(values) => api.post('/users', values)}
          submitLabel="Add person"
          title="Add person"
        />
      )}
    </Page>
  )
}

function PersonControls({ user }: { user: User }) {
  const { busy, run } = useAction()
  return (
    <span className="actions">
      <select
        aria-label={`Role of ${user.full_name}`}
        disabled={busy}
        onChange={(event) => {
          const role = event.target.value
          void run(() => api.patch(`/users/${user.id}`, { role }), 'Role changed.')
        }}
        value={user.role}
      >
        {ROLES.map((role) => (
          <option key={role.value} value={role.value}>
            {role.label}
          </option>
        ))}
      </select>
      <ConfirmButton
        action={() => api.delete(`/users/${user.id}`)}
        done="Person removed."
        label={`Remove ${user.full_name}`}
        question={`${user.full_name} loses access to this team. Their deals stay, without an owner.`}
        small
      >
        Remove
      </ConfirmButton>
    </span>
  )
}
