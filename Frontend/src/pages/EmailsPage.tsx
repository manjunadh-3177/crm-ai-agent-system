import { useState } from 'react'
import { EmailList } from '../components/records'
import { Async, Button, Card, Page } from '../components/ui'
import { useQuery } from '../lib/query'
import type { EmailMessage } from '../lib/types'

const PAGE_SIZE = 50

export default function EmailsPage() {
  const [page, setPage] = useState(0)
  const emails = useQuery<EmailMessage[]>(`/emails?limit=${PAGE_SIZE}&offset=${page * PAGE_SIZE}`)
  return (
    <Page subtitle="Every email that was approved and handed to the email provider." title="Emails">
      <Card>
        <Async query={emails}>
          {(items) => (
            <>
              <EmailList emails={items} />
              {(page > 0 || items.length === PAGE_SIZE) && (
                <footer className="pager">
                  <Button disabled={page === 0} onClick={() => setPage(page - 1)} small>
                    Newer
                  </Button>
                  <Button disabled={items.length < PAGE_SIZE} onClick={() => setPage(page + 1)} small>
                    Older
                  </Button>
                </footer>
              )}
            </>
          )}
        </Async>
      </Card>
    </Page>
  )
}
