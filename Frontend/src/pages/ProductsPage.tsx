import { useState } from 'react'
import { DataTable } from '../components/DataTable'
import { FormDialog } from '../components/EntityForm'
import { Async, Button, ConfirmButton, Page } from '../components/ui'
import { api } from '../lib/api'
import { formatBulk, formatMoney } from '../lib/format'
import { productFields } from '../lib/forms'
import { useQuery } from '../lib/query'
import type { BulkResult, Product } from '../lib/types'

export default function ProductsPage() {
  const products = useQuery<Product[]>('/products')
  const [editing, setEditing] = useState<Product | 'new' | null>(null)
  const product = editing === 'new' || editing === null ? undefined : editing

  return (
    <Page
      actions={
        <Button onClick={() => setEditing('new')} variant="primary">
          Add product
        </Button>
      }
      subtitle="Products are the line items of deals and proposals."
      title="Products"
    >
      <Async query={products}>
        {(items) => (
          <DataTable
            bulkActions={(ids, clear) => (
              <ConfirmButton
                action={() => api.post<BulkResult>('/products/bulk-delete', { ids })}
                done={(result) => formatBulk(result, 'deleted')}
                onDone={clear}
                question={`This deletes ${ids.length} products. Products that are used in a deal are kept.`}
                small
              >
                Delete
              </ConfirmButton>
            )}
            columns={[
              {
                header: 'Name',
                render: (item) => (
                  <>
                    <strong>{item.name}</strong>
                    {item.description && <small className="block">{item.description}</small>}
                  </>
                ),
                sortBy: (item) => item.name,
              },
              { header: 'SKU', render: (item) => item.sku, sortBy: (item) => item.sku },
              {
                header: 'Price',
                numeric: true,
                render: (item) => formatMoney(item.price, item.currency),
                sortBy: (item) => Number(item.price),
              },
              {
                header: '',
                render: (item) => (
                  <Button label={`Edit ${item.name}`} onClick={() => setEditing(item)} small>
                    Edit
                  </Button>
                ),
              },
            ]}
            empty="No products yet."
            rows={items}
            searchText={(item) => [item.name, item.sku, item.description].join(' ')}
          />
        )}
      </Async>
      {editing && (
        <FormDialog
          done="Product saved."
          fields={productFields(product)}
          mode={product ? 'edit' : 'create'}
          onClose={() => setEditing(null)}
          onSubmit={(values) =>
            product ? api.patch(`/products/${product.id}`, values) : api.post('/products', values)
          }
          submitLabel="Save"
          title={product ? 'Edit product' : 'Add product'}
        />
      )}
    </Page>
  )
}
