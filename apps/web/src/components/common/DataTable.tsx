import type { ReactNode } from 'react'

export interface DataTableCellModel {
  conclusion: string
  badge?: ReactNode
  highlight?: boolean
  detail?: ReactNode
  detailLabel?: string
  extra?: ReactNode
}

export interface DataTableRowModel {
  id: string
  header: ReactNode
  headerTitle?: string
  cells: Array<DataTableCellModel | null>
}

export interface DataTableProps {
  caption: string
  columns: Array<{ id: string; header: ReactNode }>
  rows: DataTableRowModel[]
  emptyCellText?: string
}

export function DataTable({ caption, columns, rows, emptyCellText = '待补充' }: DataTableProps) {
  return (
    <div className="mo-data-table-wrap" tabIndex={0} role="region" aria-label={caption}>
      <table className="mo-data-table">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            <th scope="col" />
            {columns.map((column) => <th key={column.id} scope="col">{column.header}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <th scope="row" title={row.headerTitle}>{row.header}</th>
              {row.cells.map((cell, index) => (
                <td key={columns[index]?.id ?? index} data-highlight={cell?.highlight ? '' : undefined}>
                  {cell ? (
                    <>
                      <div className="mo-data-table-cell">
                        <span>{cell.conclusion}</span>
                        {cell.badge}
                      </div>
                      {cell.extra ? <div>{cell.extra}</div> : null}
                      {cell.detail != null ? (
                        <details>
                          <summary>{cell.detailLabel ?? '原文'}</summary>
                          {cell.detail}
                        </details>
                      ) : null}
                    </>
                  ) : (
                    <span className="mo-data-table-empty">{emptyCellText}</span>
                  )}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
