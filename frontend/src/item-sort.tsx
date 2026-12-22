import { ArrowDown, ArrowUp } from 'lucide-react'
import { useSearchParams } from 'react-router'

const fields = [
  { key: 'name', label: 'Name' }, { key: 'url', label: 'URL' },
  { key: 'added', label: 'Date added' }, { key: 'folder', label: 'Folder' },
] as const
type SortField = typeof fields[number]['key'] | 'viewed' | 'custom'
const byDate = (field: SortField) => field === 'added' || field === 'viewed'
export const compareText = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' }).compare

export function useItemSort(defaultField: 'viewed' | 'added' | 'custom', hideFolder?: boolean, library = false) {
  const [params, setParams] = useSearchParams()
  const columns = fields.filter(option => !hideFolder || option.key !== 'folder')
    .map(option => ({ key: option.key, label: library && option.key === 'url' ? 'Source' : option.label }))
  const field = columns.find(option => option.key === params.get('sort'))?.key ?? defaultField
  const descending = field !== 'custom' && (params.has('dir') ? params.get('dir') === 'desc' : byDate(field))
  const active = field !== defaultField || descending !== byDate(defaultField)
  const Direction = descending ? ArrowDown : ArrowUp
  const directionLabel = descending ? 'Sort ascending' : 'Sort descending'

  function sort(key: SortField, reverse = byDate(key)) {
    const next = new URLSearchParams(params)
    if (key === defaultField) next.delete('sort')
    else next.set('sort', key)
    if (reverse === byDate(key)) next.delete('dir')
    else next.set('dir', reverse ? 'desc' : 'asc')
    setParams(next)
  }

  const controls = <div className="bookmark-sort">
    <label>Sort by
      <select value={field} onChange={event => sort(event.target.value as SortField)}>
        {defaultField === 'custom' && <option value="custom">Custom</option>}
        {defaultField === 'viewed' && <option value="viewed">Last viewed</option>}
        {columns.map(({ key, label }) => <option value={key} key={key}>{label}</option>)}
      </select>
    </label>
    {field !== 'custom' && <button className="secondary bookmark-direction" type="button" title={directionLabel}
      aria-label={directionLabel} onClick={() => sort(field, !descending)}>
      <Direction size={17} aria-hidden="true" />
    </button>}
  </div>
  return { columns, field, descending, active, sort, controls, Direction }
}
