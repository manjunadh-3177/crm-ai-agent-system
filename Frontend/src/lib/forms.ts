/** Field definitions shared by every form, and the conversion to API values. */

import { fromLocalInput, fullName, LOCAL_TIMEZONE, toLocalInput } from './format'
import type { Account, Contact, Deal, Meeting, Product, Stage, Task, User } from './types'

export interface Option {
  value: string
  label: string
}

export interface FieldSpec {
  name: string
  /** Change this to start the input over, for example when its options no longer fit. */
  key?: string
  label: string
  type?: 'text' | 'email' | 'tel' | 'number' | 'date' | 'datetime' | 'time' | 'textarea' | 'select' | 'checkbox'
  value?: string | number | boolean | null
  options?: Option[]
  required?: boolean
  hint?: string
  placeholder?: string
  min?: number
  max?: number
  step?: string
  maxLength?: number
  wide?: boolean
}

export type FormValues = Record<string, string | boolean | null>

/** What the input shows for a field's value. */
export function inputValue(field: FieldSpec): string {
  if (field.value === null || field.value === undefined || typeof field.value === 'boolean') return ''
  return field.type === 'datetime' ? toLocalInput(String(field.value)) : String(field.value)
}

/**
 * Read a submitted form. New records get every filled-in field; edits get only what changed,
 * so saving never overwrites something the user did not touch.
 */
export function readForm(fields: FieldSpec[], form: HTMLFormElement, mode: 'create' | 'edit'): FormValues {
  const data = new FormData(form)
  const values: FormValues = {}
  for (const field of fields) {
    if (field.type === 'checkbox') {
      const checked = data.has(field.name)
      if (mode === 'create' || checked !== Boolean(field.value)) values[field.name] = checked
      continue
    }
    const text = String(data.get(field.name) ?? '').trim()
    if (mode === 'create' ? text === '' : text === inputValue(field).trim()) continue
    values[field.name] = text === '' ? null : field.type === 'datetime' ? fromLocalInput(text) : text
  }
  return values
}

// --- Options ------------------------------------------------------------------

const options = (pairs: Record<string, string>): Option[] =>
  Object.entries(pairs).map(([value, label]) => ({ value, label }))

export const PRIORITIES = options({ low: 'Low', med: 'Medium', high: 'High' })
export const TASK_STATUSES = options({ open: 'Open', done: 'Done', cancelled: 'Cancelled' })
export const MEETING_TYPES = options({ call: 'Call', demo: 'Demo', followup: 'Follow-up', internal: 'Internal' })
export const STAKEHOLDER_ROLES = options({
  decision_maker: 'Decision maker',
  champion: 'Champion',
  influencer: 'Influencer',
  blocker: 'Blocker',
  end_user: 'End user',
})

/** The viewer's own timezone comes first, because some browsers leave aliases and UTC out of the list. */
export const TIMEZONES: Option[] = [
  ...new Set([LOCAL_TIMEZONE, 'UTC', ...Intl.supportedValuesOf('timeZone')]),
].map((zone) => ({ value: zone, label: zone.replaceAll('_', ' ') }))

export const contactOptions = (contacts: Contact[] = []): Option[] =>
  contacts.map((contact) => ({ value: contact.id, label: `${fullName(contact)} (${contact.email})` }))

export const nameOptions = (items: { id: string; name: string }[] = []): Option[] =>
  items.map((item) => ({ value: item.id, label: item.name }))

export const userOptions = (users: User[] = []): Option[] =>
  users.map((user) => ({ value: user.id, label: user.full_name }))

/** Keep a stored value selectable even when the list does not contain it. */
function withCurrent(choices: Option[], current: string | null | undefined): Option[] {
  return !current || choices.some((choice) => choice.value === current)
    ? choices
    : [{ value: current, label: current }, ...choices]
}

// --- Forms --------------------------------------------------------------------

export function contactFields(accounts: Account[], contact?: Contact): FieldSpec[] {
  return [
    { name: 'first_name', label: 'First name', required: true, maxLength: 100, value: contact?.first_name },
    { name: 'last_name', label: 'Last name', required: true, maxLength: 100, value: contact?.last_name },
    { name: 'email', label: 'Email', type: 'email', required: true, value: contact?.email },
    {
      name: 'phone',
      label: 'Phone',
      type: 'tel',
      value: contact?.phone,
      placeholder: '+1 415 555 0100',
      hint: 'Include the country code. A new number needs new SMS consent.',
    },
    { name: 'job_title', label: 'Job title', maxLength: 100, value: contact?.job_title },
    {
      name: 'account_id',
      label: 'Account',
      type: 'select',
      options: nameOptions(accounts),
      value: contact?.account_id,
    },
    {
      name: 'consent_email',
      label: 'Has agreed to receive email',
      type: 'checkbox',
      value: contact?.consent_email ?? false,
    },
    {
      name: 'consent_sms',
      label: 'Has agreed to receive texts',
      type: 'checkbox',
      value: contact?.consent_sms ?? false,
    },
    { name: 'description', label: 'Description', type: 'textarea', maxLength: 1000, value: contact?.description },
    {
      name: 'preferred_timezone',
      label: 'Timezone',
      type: 'select',
      options: withCurrent(TIMEZONES, contact?.preferred_timezone),
      value: contact?.preferred_timezone,
    },
    {
      name: 'working_days',
      label: 'Working days',
      maxLength: 100,
      value: contact ? contact.working_days : 'Mon-Fri',
      placeholder: 'Mon-Fri',
    },
    {
      name: 'working_hours_start',
      label: 'Workday starts',
      type: 'time',
      value: contact ? contact.working_hours_start : '09:00',
    },
    {
      name: 'working_hours_end',
      label: 'Workday ends',
      type: 'time',
      value: contact ? contact.working_hours_end : '17:00',
    },
    {
      name: 'preferred_meeting_windows',
      label: 'Preferred meeting times',
      maxLength: 255,
      value: contact?.preferred_meeting_windows,
      placeholder: '10:00-12:00, 14:00-16:00',
    },
    {
      name: 'blocked_days',
      label: 'Unavailable days',
      maxLength: 255,
      value: contact?.blocked_days,
      placeholder: 'Fri, 2026-12-25',
    },
  ]
}

export function accountFields(account?: Pick<Account, 'name' | 'domain' | 'industry'>): FieldSpec[] {
  return [
    { name: 'name', label: 'Name', required: true, maxLength: 255, value: account?.name, wide: true },
    { name: 'domain', label: 'Website', maxLength: 255, value: account?.domain, placeholder: 'example.com' },
    { name: 'industry', label: 'Industry', maxLength: 255, value: account?.industry },
  ]
}

export function productFields(product?: Product): FieldSpec[] {
  return [
    { name: 'name', label: 'Name', required: true, maxLength: 255, value: product?.name },
    { name: 'sku', label: 'SKU', required: true, maxLength: 100, value: product?.sku },
    { name: 'price', label: 'Price', type: 'number', required: true, min: 0, step: '0.01', value: product?.price },
    currencyField(product?.currency),
    { name: 'description', label: 'Description', type: 'textarea', maxLength: 2000, value: product?.description },
  ]
}

export const ROLES: Option[] = [
  { value: 'rep', label: 'Rep' },
  { value: 'manager', label: 'Manager' },
  { value: 'admin', label: 'Admin' },
]

export const PERSON_FIELDS: FieldSpec[] = [
  { name: 'full_name', label: 'Full name', required: true, maxLength: 255 },
  {
    name: 'email',
    label: 'Email',
    type: 'email',
    required: true,
    maxLength: 320,
    hint: 'They join this team when they sign in with this address.',
  },
  {
    name: 'role',
    label: 'Role',
    type: 'select',
    required: true,
    options: ROLES,
    value: 'rep',
    hint: 'Managers also see reports, agents and automations. Admins also manage settings and people.',
  },
]

function currencyField(value = 'USD'): FieldSpec {
  return { name: 'currency', label: 'Currency', required: true, maxLength: 3, value, hint: 'Three letters, like USD.' }
}

interface DealChoices {
  stages: Stage[]
  contacts: Contact[]
  accounts: Account[]
  users: User[]
}

export function dealFields(
  choices: DealChoices,
  deal?: Deal,
  defaultOwner?: string,
): FieldSpec[] {
  return [
    { name: 'name', label: 'Name', required: true, maxLength: 255, value: deal?.name, wide: true },
    {
      name: 'stage_id',
      label: 'Stage',
      type: 'select',
      required: true,
      options: nameOptions(choices.stages),
      value: deal ? deal.stage_id : choices.stages[0]?.id,
    },
    {
      name: 'owner_user_id',
      label: 'Owner',
      type: 'select',
      options: userOptions(choices.users),
      value: deal ? deal.owner_user_id : defaultOwner,
    },
    {
      name: 'amount',
      label: 'Amount',
      type: 'number',
      min: 0,
      step: '0.01',
      value: deal?.amount,
      hint: deal?.line_items.length ? 'Follows the line items when they change.' : undefined,
    },
    currencyField(deal?.currency),
    {
      name: 'contact_id',
      label: 'Contact',
      type: 'select',
      options: contactOptions(choices.contacts),
      value: deal?.contact_id,
      hint: 'Choose a contact, an account, or both.',
    },
    {
      name: 'account_id',
      label: 'Account',
      type: 'select',
      options: nameOptions(choices.accounts),
      value: deal?.account_id,
    },
    { name: 'probability', label: 'Probability (%)', type: 'number', min: 0, max: 100, value: deal?.probability },
    { name: 'expected_close_date', label: 'Expected close', type: 'date', value: deal?.expected_close_date },
  ]
}

interface LinkChoices {
  contacts: Contact[]
  deals: Deal[]
}

export function taskFields(choices: LinkChoices & { users: User[] }, task?: Task, defaultAssignee?: string): FieldSpec[] {
  return [
    { name: 'title', label: 'Title', required: true, maxLength: 255, value: task?.title, wide: true },
    { name: 'due_at', label: 'Due', type: 'datetime', value: task?.due_at },
    {
      name: 'priority',
      label: 'Priority',
      type: 'select',
      required: true,
      options: PRIORITIES,
      value: task?.priority ?? 'med',
    },
    ...(task
      ? [
          {
            name: 'status',
            label: 'Status',
            type: 'select' as const,
            required: true,
            options: TASK_STATUSES,
            value: task.status,
          },
        ]
      : []),
    {
      name: 'assigned_user_id',
      label: 'Assigned to',
      type: 'select',
      options: userOptions(choices.users),
      value: task ? task.assigned_user_id : defaultAssignee,
    },
    {
      name: 'contact_id',
      label: 'Contact',
      type: 'select',
      options: contactOptions(choices.contacts),
      value: task?.contact_id,
    },
    { name: 'deal_id', label: 'Deal', type: 'select', options: nameOptions(choices.deals), value: task?.deal_id },
    { name: 'description', label: 'Description', type: 'textarea', maxLength: 2000, value: task?.description },
  ]
}

export function meetingFields(choices: LinkChoices, meeting?: Meeting): FieldSpec[] {
  return [
    { name: 'title', label: 'Title', required: true, maxLength: 255, value: meeting?.title, wide: true },
    { name: 'starts_at', label: 'Starts', type: 'datetime', required: true, value: meeting?.starts_at },
    { name: 'ends_at', label: 'Ends', type: 'datetime', required: true, value: meeting?.ends_at },
    {
      name: 'meeting_type',
      label: 'Type',
      type: 'select',
      required: true,
      options: MEETING_TYPES,
      value: meeting?.meeting_type ?? 'call',
    },
    { name: 'location', label: 'Location or link', maxLength: 500, value: meeting?.location },
    {
      name: 'contact_id',
      label: 'Contact',
      type: 'select',
      options: contactOptions(choices.contacts),
      value: meeting?.contact_id,
    },
    { name: 'deal_id', label: 'Deal', type: 'select', options: nameOptions(choices.deals), value: meeting?.deal_id },
    { name: 'description', label: 'Description', type: 'textarea', maxLength: 2000, value: meeting?.description },
  ]
}
