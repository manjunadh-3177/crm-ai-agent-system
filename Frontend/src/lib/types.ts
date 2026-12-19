/** Shapes returned by the API. They mirror Backend/app/schemas. Decimals arrive as strings. */

export type Role = 'admin' | 'manager' | 'rep'

export interface Me {
  user_id: string
  email: string
  team_id: string
  team_name: string
  role: Role
  full_name: string | null
  auth_disabled: boolean
}

export interface Team {
  id: string
  name: string
  timezone: string
  postal_address: string | null
  email_signature: string | null
}

export interface User {
  id: string
  email: string
  full_name: string
  role: Role
}

export interface Contact {
  id: string
  first_name: string
  last_name: string
  email: string
  phone: string | null
  consent_sms: boolean
  consent_email: boolean
  job_title: string | null
  description: string | null
  account_id: string | null
  lead_score: number
  lead_tier: string | null
  lead_reason: string | null
  preferred_timezone: string | null
  working_days: string | null
  working_hours_start: string | null
  working_hours_end: string | null
  preferred_meeting_windows: string | null
  blocked_days: string | null
  created_at: string
}

export interface ContactMemory {
  relationship_status: string
  last_contacted_at: string | null
  common_topics: string[]
  responsiveness: string
  recommended_tone: string
}

export interface Account {
  id: string
  name: string
  domain: string | null
  industry: string | null
  created_at: string
}

export interface AccountDetail {
  id: string
  name: string
  website: string | null
  industry: string | null
  contacts: { id: string; first_name: string; last_name: string; email: string; phone: string | null }[]
  open_deals: {
    id: string
    name: string
    amount: string | null
    stage: string
    probability: number | null
    expected_close_date: string | null
  }[]
  closed_deals: { id: string; name: string; amount: string | null; stage: string; closed_at: string | null }[]
  stakeholders: { deal_name: string; contact_name: string; role: string }[]
  activity_summary: {
    total_contacts: number
    total_open_deals: number
    pipeline_value: string
    won_value: string
    last_activity_at: string | null
  }
}

export interface Product {
  id: string
  name: string
  sku: string
  description: string | null
  price: string
  currency: string
}

export interface Stage {
  id: string
  name: string
  position: number
  is_closed: boolean
}

export interface LineItem {
  id: string
  product_id: string
  quantity: string
  unit_price: string
  subtotal: string
  currency: string
  product: Product
}

export interface Stakeholder {
  id: string
  contact_id: string
  role: string
  contact: Contact
}

export interface Deal {
  id: string
  name: string
  amount: string | null
  currency: string
  probability: number | null
  expected_close_date: string | null
  owner_user_id: string | null
  stage_id: string
  contact_id: string | null
  account_id: string | null
  deal_health: string
  deal_reason: string | null
  last_activity_at: string
  closed_at: string | null
  created_at: string
  stage: Stage
  owner: User | null
  contact: Contact | null
  account: Account | null
  line_items: LineItem[]
  stakeholders: Stakeholder[]
}

export interface TimelineItem {
  id: string
  type: string
  time: string
  description: string
}

export interface Proposal {
  id: string
  title: string
  content: string
  status: string
  created_at: string
}

interface DealRef {
  id: string
  name: string
}

export interface Meeting {
  id: string
  title: string
  description: string | null
  starts_at: string
  ends_at: string
  timezone: string
  status: 'scheduled' | 'completed' | 'cancelled'
  location: string | null
  meeting_type: string
  reminder_minutes: number | null
  contact_id: string | null
  deal_id: string | null
  account_id: string | null
  contact: Contact | null
  deal: DealRef | null
}

export interface Task {
  id: string
  title: string
  description: string | null
  due_at: string | null
  priority: 'low' | 'med' | 'high'
  status: 'open' | 'done' | 'cancelled'
  contact_id: string | null
  deal_id: string | null
  account_id: string | null
  assigned_user_id: string | null
  contact: Contact | null
  deal: DealRef | null
}

export interface Note {
  id: string
  body: string
  entity_type: string
  entity_id: string
  created_by_user_id: string | null
  created_at: string
}

export interface EmailMessage {
  id: string
  contact_id: string | null
  deal_id: string | null
  recipient_email: string
  subject: string
  body: string
  status: string
  error_detail: string | null
  created_at: string
}

export interface SmsMessage {
  id: string
  contact_id: string | null
  direction: 'inbound' | 'outbound'
  thread_id: string
  from_number: string
  to_number: string
  body: string
  status: string
  error_detail: string | null
  is_read: boolean
  agent_suggestion: string | null
  created_at: string
  contact: Contact | null
}

export interface Approval {
  id: string
  type: 'email' | 'sms'
  source: string
  status: 'pending' | 'approved' | 'rejected'
  contact_id: string
  deal_id: string | null
  created_at: string
  decided_at: string | null
  decision_notes: string | null
  executed_at: string | null
  execution_status: string | null
  execution_detail: string | null
  contact_name: string
  subject: string
  body: string
  sms_body: string | null
}

export interface WorkflowOutcome {
  status: 'completed' | 'awaiting_approval' | 'failed'
  approval_id: string | null
  message: string
}

export interface LeadSummary {
  summary: string
  recommended_next_action: string
  priority: 'low' | 'medium' | 'high'
}

export interface Research {
  research_summary: string
  industry: string
  company_size_guess: string
  outreach_angle: string
  confidence_score: number
}

export interface SlotSuggestions {
  slots: {
    starts_at: string
    ends_at: string
    your_time_label: string
    customer_time_label: string
    duration_minutes: number
  }[]
  message: string
  your_availability: { summary: string }
  customer_availability: { summary: string }
}

export interface AssistantReply {
  intent: string
  answer: string
  data: Record<string, unknown>
  suggested_actions: string[]
}

export interface AgentRun {
  id: string
  graph_name: string
  event_name: string
  contact_id: string | null
  deal_id: string | null
  approval_id: string | null
  status: string
  result: string
  error: string | null
  steps: { time: string; agent: string; message: string }[]
  duration_ms: number
  created_at: string
}

export interface AgentConsole {
  health: {
    redis: string
    workers: string
    running_count: number
    ai: string
    provider: string | null
    model: string | null
  }
  agents: {
    name: string
    description: string
    status: 'idle' | 'running' | 'success' | 'error'
    last_run_at: string | null
    last_message: string | null
    runs_today: number
    completed_count: number
    failed_count: number
  }[]
  runs: AgentRun[]
}

export interface AutomationRule {
  id: string
  name: string
  description: string | null
  trigger_type: string
  conditions_json: { type?: string; value?: string | number | null }
  action_type: string
  action_payload_json: Record<string, string | null>
  is_enabled: boolean
  run_count: number
  last_run_at: string | null
}

export interface Notification {
  id: string
  type: string
  title: string
  message: string
  entity_type: string | null
  entity_id: string | null
  is_read: boolean
  created_at: string
}

export interface ActivityItem {
  id: string
  type: string
  time: string
  title: string
  description: string
  entity_type: string | null
  entity_id: string | null
}

export interface AuditLog {
  id: string
  actor_type: string
  actor_id: string | null
  action: string
  entity_type: string
  entity_id: string | null
  created_at: string
}

export interface ReportsSummary {
  new_contacts: number
  open_deals: number
  won_deals: number
  lost_deals: number
  tasks_pending: number
  meetings_upcoming: number
  pipeline_value: string
}

export interface ReportsPipeline {
  stages: { stage: string; count: number; total_value: string }[]
}

export interface ReportsPerformance {
  closed_deals: number
  won_revenue: string
  meetings_completed: number
  tasks_completed: number
}

export interface Forecast {
  metrics: {
    total_pipeline_value: number
    weighted_pipeline_value: number
    avg_deal_size: number
    close_this_month_estimate: number
  }
  summary: string
  risks: string[]
  opportunities: string[]
  recommended_actions: string[]
}

export interface ImportPreview {
  headers: string[]
  rows: Record<string, string>[]
  row_count: number
  suggested_map: Record<string, string>
}

export interface ImportResult {
  entity: string
  created: number
  skipped: number
  failed: number
  errors: { row_number: number; message: string }[]
  queued: boolean
}

export interface BulkResult {
  processed: number
  skipped: number
}
