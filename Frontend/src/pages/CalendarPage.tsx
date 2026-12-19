import { useState } from 'react'
import { FormDialog } from '../components/EntityForm'
import { ContactLink } from '../components/records'
import { Async, Button, Card, ConfirmButton, Empty, Link, Page, Status, Tabs } from '../components/ui'
import { api } from '../lib/api'
import { formatDay, formatLabel, formatTime, isPast, LOCAL_TIMEZONE } from '../lib/format'
import { meetingFields } from '../lib/forms'
import { useAction, useQuery } from '../lib/query'
import type { Contact, Deal, Meeting } from '../lib/types'

type Filter = 'upcoming' | 'past'

export default function CalendarPage() {
  const meetings = useQuery<Meeting[]>('/meetings')
  const contacts = useQuery<Contact[]>('/contacts')
  const deals = useQuery<Deal[]>('/deals')
  const [filter, setFilter] = useState<Filter>('upcoming')
  const [editing, setEditing] = useState<Meeting | 'new' | null>(null)
  const meeting = editing === 'new' || editing === null ? undefined : editing
  const choices = contacts.data && deals.data ? { contacts: contacts.data, deals: deals.data } : null

  return (
    <Page
      actions={
        <Button disabled={!choices} onClick={() => setEditing('new')} variant="primary">
          Add meeting
        </Button>
      }
      subtitle={`Times are in ${LOCAL_TIMEZONE.replaceAll('_', ' ')}.`}
      title="Calendar"
    >
      <Tabs
        label="Show"
        onChange={setFilter}
        options={[
          { value: 'upcoming', label: 'Upcoming' },
          { value: 'past', label: 'Past and cancelled' },
        ]}
        value={filter}
      />
      <Async query={meetings}>
        {(items) => {
          const days = groupByDay(items, filter)
          return days.length === 0 ? (
            <Card>
              <Empty>{filter === 'upcoming' ? 'No upcoming meetings.' : 'No past meetings.'}</Empty>
            </Card>
          ) : (
            days.map(([day, own]) => (
              <Card key={day} title={day}>
                <ul className="list">
                  {own.map((item) => (
                    <MeetingRow key={item.id} meeting={item} onEdit={choices ? () => setEditing(item) : undefined} />
                  ))}
                </ul>
              </Card>
            ))
          )
        }}
      </Async>
      {editing && choices && (
        <FormDialog
          done="Meeting saved."
          fields={meetingFields(choices, meeting)}
          mode={meeting ? 'edit' : 'create'}
          onClose={() => setEditing(null)}
          onSubmit={(values) =>
            meeting
              ? api.patch(`/meetings/${meeting.id}`, values)
              : api.post('/meetings', { ...values, timezone: LOCAL_TIMEZONE })
          }
          submitLabel="Save"
          title={meeting ? 'Edit meeting' : 'Add meeting'}
        />
      )}
    </Page>
  )
}

/** A meeting stays under "Upcoming" until someone completes or cancels it. */
function groupByDay(meetings: Meeting[], filter: Filter): [string, Meeting[]][] {
  const direction = filter === 'upcoming' ? 1 : -1
  const days = new Map<string, Meeting[]>()
  meetings
    .filter((meeting) => (meeting.status === 'scheduled') === (filter === 'upcoming'))
    .sort((a, b) => a.starts_at.localeCompare(b.starts_at) * direction)
    .forEach((meeting) => {
      const day = formatDay(meeting.starts_at)
      days.set(day, [...(days.get(day) ?? []), meeting])
    })
  return [...days]
}

function MeetingRow({ meeting, onEdit }: { meeting: Meeting; onEdit?: () => void }) {
  const { busy, run } = useAction()
  return (
    <li className="row">
      <span>
        <strong>
          {formatTime(meeting.starts_at)}–{formatTime(meeting.ends_at)} {meeting.title}
        </strong>
        <small className="block">
          {formatLabel(meeting.meeting_type)}
          {meeting.location && ` · ${meeting.location}`}
          {meeting.contact && (
            <>
              {' · '}
              <ContactLink contact={meeting.contact} />
            </>
          )}
          {meeting.deal && (
            <>
              {' · '}
              <Link to={`/deals/${meeting.deal.id}`}>{meeting.deal.name}</Link>
            </>
          )}
        </small>
        {meeting.description && <small className="block">{meeting.description}</small>}
      </span>
      <span className="actions">
        {meeting.status === 'scheduled' ? (
          <>
            {isPast(meeting.starts_at) && (
              <Button
                disabled={busy}
                onClick={() => void run(() => api.post(`/meetings/${meeting.id}/complete`), 'Meeting completed.')}
                small
                variant="primary"
              >
                Complete
              </Button>
            )}
            <Button
              disabled={busy}
              onClick={() => void run(() => api.download(`/meetings/${meeting.id}/ics`, `${meeting.title}.ics`))}
              small
            >
              Calendar file
            </Button>
            {onEdit && (
              <Button onClick={onEdit} small>
                Edit
              </Button>
            )}
            <Button
              disabled={busy}
              onClick={() => void run(() => api.post(`/meetings/${meeting.id}/cancel`), 'Meeting cancelled.')}
              small
            >
              Cancel meeting
            </Button>
          </>
        ) : (
          <Status value={meeting.status} />
        )}
        <ConfirmButton
          action={() => api.delete(`/meetings/${meeting.id}`)}
          done="Meeting deleted."
          question={`This deletes "${meeting.title}" from the calendar.`}
          small
        >
          Delete
        </ConfirmButton>
      </span>
    </li>
  )
}
