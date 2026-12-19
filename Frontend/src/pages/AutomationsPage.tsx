import { useState } from 'react'
import { FormDialog } from '../components/EntityForm'
import { Async, Badge, Button, Card, ConfirmButton, Empty, Page } from '../components/ui'
import { api } from '../lib/api'
import { formatLabel, formatRelative } from '../lib/format'
import { MEETING_TYPES, nameOptions, PRIORITIES, userOptions, type FieldSpec, type FormValues, type Option } from '../lib/forms'
import { useAction, useQuery } from '../lib/query'
import { useSession } from '../lib/session'
import type { AutomationRule, Stage, User } from '../lib/types'

const TRIGGERS: Option[] = [
  { value: 'contact.created', label: 'A contact is added' },
  { value: 'lead.qualified_hot', label: 'A lead becomes hot' },
  { value: 'deal.created', label: 'A deal is added' },
  { value: 'deal.stage_changed', label: 'A deal changes stage' },
  { value: 'meeting.completed', label: 'A meeting is completed' },
  { value: 'task.completed', label: 'A task is completed' },
  { value: 'task.overdue', label: 'A task is overdue' },
  { value: 'approval.approved', label: 'A draft is approved' },
]

const ACTIONS: Option[] = [
  { value: 'create_task', label: 'Create a task' },
  { value: 'create_note', label: 'Add a note' },
  { value: 'create_meeting', label: 'Schedule a meeting' },
  { value: 'notify_user', label: 'Send a notification' },
  { value: 'draft_email', label: 'Draft an email for approval' },
  { value: 'assign_owner', label: 'Change the owner' },
  { value: 'change_status', label: 'Change the stage or status' },
]

type Subject = 'deal' | 'task' | 'other'

const subjectOf = (trigger: string): Subject =>
  trigger.startsWith('deal.') ? 'deal' : trigger.startsWith('task.') ? 'task' : 'other'

const labelOf = (options: Option[], value: string) =>
  options.find((option) => option.value === value)?.label ?? formatLabel(value)

export default function AutomationsPage() {
  const { canManage } = useSession()
  const rules = useQuery<AutomationRule[]>('/automations')
  const stages = useQuery<Stage[]>('/stages')
  const users = useQuery<User[]>('/users')
  const [editing, setEditing] = useState<AutomationRule | 'new' | null>(null)
  const ready = stages.data && users.data

  return (
    <Page
      actions={
        canManage && (
          <Button disabled={!ready} onClick={() => setEditing('new')} variant="primary">
            Add automation
          </Button>
        )
      }
      subtitle="When something happens, do one thing. Emails are only drafted; a person still approves them."
      title="Automations"
    >
      <Async query={rules}>
        {(items) =>
          items.length === 0 ? (
            <Card>
              <Empty>No automations yet.</Empty>
            </Card>
          ) : (
            <div className="columns">
              {items.map((rule) => (
                <RuleCard
                  canManage={canManage}
                  key={rule.id}
                  onEdit={ready ? () => setEditing(rule) : undefined}
                  rule={rule}
                />
              ))}
            </div>
          )
        }
      </Async>
      {editing && stages.data && users.data && (
        <RuleDialog
          onClose={() => setEditing(null)}
          rule={editing === 'new' ? undefined : editing}
          stages={stages.data}
          users={users.data}
        />
      )}
    </Page>
  )
}

function RuleCard({ rule, canManage, onEdit }: { rule: AutomationRule; canManage: boolean; onEdit?: () => void }) {
  const { busy, run } = useAction()
  const condition = rule.conditions_json.type ?? 'always'
  return (
    <Card actions={<Badge tone={rule.is_enabled ? 'good' : 'neutral'}>{rule.is_enabled ? 'On' : 'Off'}</Badge>} title={rule.name}>
      {rule.description && <p>{rule.description}</p>}
      <p>
        <strong>When</strong> {labelOf(TRIGGERS, rule.trigger_type).toLowerCase()}
        {condition !== 'always' && (
          <>
            {' '}
            <strong>and</strong> {formatLabel(condition).toLowerCase()} {rule.conditions_json.value}
          </>
        )}
        <br />
        <strong>Then</strong> {labelOf(ACTIONS, rule.action_type).toLowerCase()}
      </p>
      <small>
        Ran {rule.run_count} times, last {formatRelative(rule.last_run_at)}
      </small>
      {canManage && (
        <div className="actions">
          <Button
            disabled={busy}
            onClick={() =>
              void run(
                () => api.patch(`/automations/${rule.id}`, { is_enabled: !rule.is_enabled }),
                rule.is_enabled ? 'Automation turned off.' : 'Automation turned on.',
              )
            }
            small
          >
            {rule.is_enabled ? 'Turn off' : 'Turn on'}
          </Button>
          <Button disabled={!onEdit} onClick={onEdit} small>
            Edit
          </Button>
          <ConfirmButton
            action={() => api.delete(`/automations/${rule.id}`)}
            done="Automation deleted."
            question={`This deletes "${rule.name}".`}
            small
          >
            Delete
          </ConfirmButton>
        </div>
      )}
    </Card>
  )
}

interface RuleDialogProps {
  rule?: AutomationRule
  stages: Stage[]
  users: User[]
  onClose: () => void
}

function RuleDialog({ rule, stages, users, onClose }: RuleDialogProps) {
  const [trigger, setTrigger] = useState(rule?.trigger_type ?? '')
  const [condition, setCondition] = useState(rule?.conditions_json.type ?? 'always')
  const [action, setAction] = useState(rule?.action_type ?? '')
  const subject = subjectOf(trigger)

  const conditions: Option[] = [
    { value: 'always', label: 'Always' },
    ...(subject === 'deal'
      ? [
          { value: 'stage_equals', label: 'The stage is' },
          { value: 'deal_value_gt', label: 'The amount is more than' },
          { value: 'deal_health_equals', label: 'The health is' },
        ]
      : []),
    ...(subject === 'task' ? [{ value: 'priority_equals', label: 'The priority is' }] : []),
  ]
  // A choice that does not fit the trigger falls back to the first option.
  const activeCondition = conditions.some((option) => option.value === condition) ? condition : 'always'
  const actions = ACTIONS.filter(
    ({ value }) => subject !== 'other' || !['assign_owner', 'change_status'].includes(value),
  )
  const activeAction = actions.some((option) => option.value === action) ? action : ''

  const settings = actionFields(activeAction, subject, stages, users, rule?.action_payload_json ?? {})
  const fields: FieldSpec[] = [
    { name: 'name', label: 'Name', required: true, maxLength: 255, value: rule?.name },
    { name: 'description', label: 'Description', maxLength: 500, value: rule?.description },
    { name: 'trigger_type', label: 'When', type: 'select', required: true, options: TRIGGERS, value: trigger },
    {
      name: 'condition',
      key: `condition-${subject}`,
      label: 'Only if',
      type: 'select',
      required: true,
      options: conditions,
      value: activeCondition,
    },
    ...conditionValueField(activeCondition, stages, rule),
    {
      name: 'action_type',
      key: `action-${subject}`,
      label: 'Then',
      type: 'select',
      required: true,
      options: actions,
      value: activeAction,
    },
    ...settings,
  ]

  function save(values: FormValues) {
    const payload = {
      name: values.name,
      description: values.description ?? null,
      trigger_type: values.trigger_type,
      conditions_json: { type: activeCondition, value: values.condition_value ?? null },
      action_type: values.action_type,
      action_payload_json: Object.fromEntries(settings.map(({ name }) => [name, values[name] ?? null])),
    }
    return rule ? api.patch(`/automations/${rule.id}`, payload) : api.post('/automations', payload)
  }

  return (
    <FormDialog
      done="Automation saved."
      fields={fields}
      // The settings are saved as one object, so the form always sends every field.
      mode="create"
      onClose={onClose}
      onFieldChange={(name, value) => {
        if (name === 'trigger_type') setTrigger(value)
        if (name === 'condition') setCondition(value)
        if (name === 'action_type') setAction(value)
      }}
      onSubmit={save}
      submitLabel="Save"
      title={rule ? 'Edit automation' : 'Add automation'}
    />
  )
}

function conditionValueField(condition: string, stages: Stage[], rule?: AutomationRule): FieldSpec[] {
  const value = rule?.conditions_json.type === condition ? rule.conditions_json.value : undefined
  const field = { name: 'condition_value', key: condition, label: 'Value', required: true, value }
  switch (condition) {
    case 'deal_value_gt':
      return [{ ...field, type: 'number', min: 0, step: '0.01' }]
    case 'stage_equals':
      return [{ ...field, type: 'select', options: stageNames(stages) }]
    case 'priority_equals':
      return [{ ...field, type: 'select', options: PRIORITIES }]
    case 'deal_health_equals':
      return [
        {
          ...field,
          type: 'select',
          options: [
            { value: 'healthy', label: 'Healthy' },
            { value: 'at_risk', label: 'At risk' },
            { value: 'stalled', label: 'Stalled' },
          ],
        },
      ]
    default:
      return []
  }
}

/** Rules refer to stages by name. */
const stageNames = (stages: Stage[]) => nameOptions(stages.map(({ name }) => ({ id: name, name })))

function actionFields(
  action: string,
  subject: Subject,
  stages: Stage[],
  users: User[],
  saved: AutomationRule['action_payload_json'],
): FieldSpec[] {
  const title: FieldSpec = { name: 'title', label: 'Title', maxLength: 255, value: saved.title }
  const days: FieldSpec = {
    name: 'days_from_now',
    label: 'Days from now',
    type: 'number',
    min: 1,
    max: 365,
    required: true,
    value: saved.days_from_now ?? 1,
  }
  const person: FieldSpec = {
    name: 'assigned_user_id',
    label: 'Person',
    type: 'select',
    options: userOptions(users),
    value: saved.assigned_user_id,
  }
  switch (action) {
    case 'create_task':
      return [
        title,
        days,
        { name: 'priority', label: 'Priority', type: 'select', required: true, options: PRIORITIES, value: saved.priority ?? 'med' },
        person,
      ]
    case 'create_note':
      return [{ name: 'body', label: 'Note', type: 'textarea', required: true, maxLength: 5000, value: saved.body }]
    case 'create_meeting':
      return [
        title,
        days,
        {
          name: 'meeting_type',
          label: 'Type',
          type: 'select',
          required: true,
          options: MEETING_TYPES,
          value: saved.meeting_type ?? 'call',
        },
      ]
    case 'notify_user':
      return [
        title,
        { ...person, hint: 'Leave empty to notify the whole team.' },
        { name: 'message', label: 'Message', type: 'textarea', required: true, value: saved.message },
      ]
    case 'draft_email':
      return [
        { name: 'subject', label: 'Subject', required: true, maxLength: 255, value: saved.subject, wide: true },
        {
          name: 'body',
          label: 'Email',
          type: 'textarea',
          required: true,
          value: saved.body,
          hint: 'Use {{first_name}} and {{last_name}} for the name of the contact.',
        },
      ]
    case 'assign_owner':
      return [{ ...person, required: true }]
    case 'change_status':
      return [
        {
          name: 'status',
          key: `status-${subject}`,
          label: subject === 'task' ? 'New status' : 'New stage',
          type: 'select',
          required: true,
          options:
            subject === 'task'
              ? [
                  { value: 'open', label: 'Open' },
                  { value: 'done', label: 'Done' },
                  { value: 'cancelled', label: 'Cancelled' },
                ]
              : stageNames(stages),
          value: saved.status,
        },
      ]
    default:
      return []
  }
}
