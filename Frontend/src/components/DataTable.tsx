/** A table with search, sorting, paging and optional row selection. */

import { useState, type ReactNode } from 'react'
import { Button, Empty } from './ui'

export interface Column<T> {
  header: string
  render: (row: T) => ReactNode
  /** Makes the column sortable. */
  sortBy?: (row: T) => string | number
  numeric?: boolean
}

interface DataTableProps<T> {
  rows: T[]
  columns: Column<T>[]
  /** Text that the search box looks through. Without it there is no search box. */
  searchText?: (row: T) => string
  filters?: ReactNode
  empty: ReactNode
  /** Adds checkboxes. Receives the chosen rows and a function that clears the choice. */
  bulkActions?: (ids: string[], clear: () => void) => ReactNode
}

const PAGE_SIZE = 25

function compare(a: string | number, b: string | number): number {
  return typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b))
}

export function DataTable<T extends { id: string }>(props: DataTableProps<T>) {
  const { rows, columns, searchText, filters, empty, bulkActions } = props
  const [search, setSearch] = useState('')
  const [sort, setSort] = useState<{ header: string; descending: boolean } | null>(null)
  const [page, setPage] = useState(0)
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set())

  const term = search.trim().toLowerCase()
  const matches = term && searchText ? rows.filter((row) => searchText(row).toLowerCase().includes(term)) : rows
  const sortBy = columns.find((column) => column.header === sort?.header)?.sortBy
  const sorted = sortBy
    ? matches.toSorted((a, b) => compare(sortBy(a), sortBy(b)) * (sort?.descending ? -1 : 1))
    : matches
  const lastPage = Math.max(0, Math.ceil(sorted.length / PAGE_SIZE) - 1)
  const currentPage = Math.min(page, lastPage)
  const visible = sorted.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE)
  // Only rows that still match can be acted on, so nothing hidden is ever changed.
  const selected = matches.filter((row) => chosen.has(row.id)).map((row) => row.id)
  const allVisible = visible.length > 0 && visible.every((row) => chosen.has(row.id))

  function toggle(ids: string[], on: boolean) {
    const next = new Set(chosen)
    for (const id of ids) {
      if (on) next.add(id)
      else next.delete(id)
    }
    setChosen(next)
  }

  return (
    <div className="card table-card">
      {(searchText || filters || selected.length > 0) && (
        <div className="toolbar">
          {searchText && (
            <input
              aria-label="Search"
              onChange={(event) => {
                setSearch(event.target.value)
                setPage(0)
              }}
              placeholder="Search"
              type="search"
              value={search}
            />
          )}
          {filters}
          {bulkActions && selected.length > 0 && (
            <div className="actions">
              <span>{selected.length} selected</span>
              {bulkActions(selected, () => setChosen(new Set()))}
            </div>
          )}
        </div>
      )}

      {visible.length === 0 ? (
        <Empty>{rows.length > 0 ? 'Nothing matches your search.' : empty}</Empty>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                {bulkActions && (
                  <th className="select-cell">
                    <input
                      aria-label="Select all rows on this page"
                      checked={allVisible}
                      onChange={(event) => toggle(visible.map((row) => row.id), event.target.checked)}
                      type="checkbox"
                    />
                  </th>
                )}
                {columns.map(({ header, sortBy: sortable, numeric }) => {
                  const active = sort?.header === header
                  return (
                    <th
                      aria-sort={active ? (sort.descending ? 'descending' : 'ascending') : undefined}
                      className={numeric ? 'numeric' : undefined}
                      key={header}
                    >
                      {sortable ? (
                        <button
                          className="sort"
                          onClick={() => setSort({ header, descending: active && !sort.descending })}
                          type="button"
                        >
                          {header}
                          {active && (sort.descending ? ' ↓' : ' ↑')}
                        </button>
                      ) : (
                        header
                      )}
                    </th>
                  )
                })}
              </tr>
            </thead>
            <tbody>
              {visible.map((row) => (
                <tr key={row.id}>
                  {bulkActions && (
                    <td className="select-cell">
                      <input
                        aria-label="Select row"
                        checked={chosen.has(row.id)}
                        onChange={(event) => toggle([row.id], event.target.checked)}
                        type="checkbox"
                      />
                    </td>
                  )}
                  {columns.map((column) => (
                    <td className={column.numeric ? 'numeric' : undefined} key={column.header}>
                      {column.render(row)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {lastPage > 0 && (
        <footer className="pager">
          <span>
            {currentPage * PAGE_SIZE + 1}–{Math.min((currentPage + 1) * PAGE_SIZE, sorted.length)} of {sorted.length}
          </span>
          <Button disabled={currentPage === 0} onClick={() => setPage(currentPage - 1)} small>
            Previous
          </Button>
          <Button disabled={currentPage === lastPage} onClick={() => setPage(currentPage + 1)} small>
            Next
          </Button>
        </footer>
      )}
    </div>
  )
}
