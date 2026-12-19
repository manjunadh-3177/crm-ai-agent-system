import { api } from '../lib/api'
import { dealFields } from '../lib/forms'
import { useQuery } from '../lib/query'
import { navigate } from '../lib/router'
import { useSession } from '../lib/session'
import type { Account, Contact, Deal, Stage, User } from '../lib/types'
import { FormDialog } from './EntityForm'
import { Dialog, Loading } from './ui'

export function NewDealDialog({ onClose }: { onClose: () => void }) {
  const { me } = useSession()
  const stages = useQuery<Stage[]>('/stages')
  const contacts = useQuery<Contact[]>('/contacts')
  const accounts = useQuery<Account[]>('/accounts')
  const users = useQuery<User[]>('/users')

  if (!stages.data || !contacts.data || !accounts.data || !users.data) {
    return (
      <Dialog onClose={onClose} title="Add deal">
        <Loading />
      </Dialog>
    )
  }
  return (
    <FormDialog
      done="Deal added."
      fields={dealFields(
        { stages: stages.data, contacts: contacts.data, accounts: accounts.data, users: users.data },
        undefined,
        me.user_id,
      )}
      mode="create"
      onClose={onClose}
      onSubmit={async (values) => {
        const deal = await api.post<Deal>('/deals', values)
        navigate(`/deals/${deal.id}`)
      }}
      submitLabel="Add deal"
      title="Add deal"
    />
  )
}
