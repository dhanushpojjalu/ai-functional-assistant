import { useEffect, useId, useRef, useState } from 'react'
import { Search } from 'lucide-react'

import { inputClass, secondaryClass } from './ProjectControls.jsx'

export default function SearchableSelect({ label, placeholder, value, onChange, search, disabled }) {
  const listId = useId()
  const inputId = useId()
  const hintId = useId()
  const input = useRef(null)
  const optionNodes = useRef([])
  const [query, setQuery] = useState('')
  const [offset, setOffset] = useState(0)
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const [response, setResponse] = useState(null)
  const term = query.trim()
  const expanded = open && !value && !disabled
  const key = term + ':' + offset
  const result = response?.key === key ? response : null
  const items = result?.items ?? []

  useEffect(() => {
    if (!expanded || term.length < 2) return
    const controller = new AbortController()
    const delay = window.setTimeout(async () => {
      try {
        const page = await search(term, offset, controller.signal)
        if (!controller.signal.aborted) setResponse({ key, items: page.items, next: page.next_offset })
      } catch (failure) {
        if (!controller.signal.aborted) setResponse({ key, error: failure.message })
      }
    }, 250)
    return () => {
      window.clearTimeout(delay)
      controller.abort()
    }
  }, [expanded, term, offset, key, search])

  useEffect(() => {
    optionNodes.current[active]?.scrollIntoView({ block: 'nearest' })
  }, [active])

  function close() {
    setOpen(false)
    setActive(-1)
  }

  function choose(option) {
    setQuery('')
    setOffset(0)
    onChange(option)
    close()
  }

  function keys(event) {
    if (event.key === 'Escape' && open) {
      event.preventDefault()
      close()
    } else if ((event.key === 'ArrowDown' || event.key === 'ArrowUp') && !value) {
      event.preventDefault()
      setOpen(true)
      if (items.length) {
        setActive((index) => event.key === 'ArrowDown'
          ? (index + 1) % items.length
          : index <= 0 ? items.length - 1 : index - 1)
      }
    } else if (event.key === 'Enter' && expanded && items[active]) {
      event.preventDefault()
      choose(items[active])
    }
  }

  function page(nextOffset) {
    setOffset(nextOffset)
    setActive(-1)
    input.current.focus()
  }

  return <div className="relative min-w-0 space-y-1" onBlur={(event) => {
    if (!event.currentTarget.contains(event.relatedTarget)) close()
  }}>
    <label htmlFor={inputId} className="block text-sm font-medium text-slate-700">{label}</label>
    <div className="relative">
      <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-slate-500" aria-hidden="true" />
      <input ref={input} id={inputId} role="combobox" autoComplete="off" aria-autocomplete="list" aria-expanded={expanded}
        aria-controls={listId} aria-describedby={hintId}
        aria-activedescendant={expanded && items[active] ? listId + '-' + items[active].id : undefined}
        className={inputClass + ' pl-9'} placeholder={placeholder} disabled={disabled} maxLength={160}
        value={value?.name ?? query} onFocus={() => setOpen(true)} onKeyDown={keys}
        onChange={(event) => {
          onChange(null)
          setQuery(event.target.value)
          setOffset(0)
          setActive(-1)
          setOpen(true)
        }} />
    </div>
    <p id={hintId} className="text-xs text-slate-600">{value ? value.role : 'Type at least 2 characters.'}</p>
    <div hidden={!expanded} className="absolute inset-x-0 top-full z-10 rounded-lg border border-slate-200 bg-white p-1.5 shadow-lg">
      {term.length >= 2 && !result && <p className="p-2 text-sm text-slate-600" role="status">Searching users...</p>}
      {result?.error && <p className="p-2 text-sm text-rose-800" role="alert">{result.error}</p>}
      {term.length >= 2 && result && !result.error && items.length === 0 && (
        <p className="p-2 text-sm text-slate-600" role="status">No eligible users found.</p>
      )}
      <ul role="listbox" id={listId} aria-label={label} className="max-h-56 overflow-auto">
        {items.map((option, index) => <li key={option.id} ref={(node) => { optionNodes.current[index] = node }}
          id={listId + '-' + option.id} role="option" aria-selected={index === active}
          className={'cursor-pointer rounded px-2 py-2 text-sm ' + (index === active ? 'bg-teal-50 text-teal-900' : 'hover:bg-slate-100')}
          onMouseDown={(event) => event.preventDefault()} onClick={() => choose(option)}>
          <div className="flex items-start justify-between gap-2">
            <span className="break-all font-medium">{option.name}</span><span className="text-xs text-slate-600">{option.role}</span>
          </div>
          {option.email && <p className="break-all text-xs text-slate-600">{option.email}</p>}
        </li>)}
      </ul>
      {result && (offset > 0 || result.next != null) && <div className="flex justify-between gap-2 border-t border-slate-100 p-2">
        <button className={secondaryClass} type="button" disabled={offset === 0} onClick={() => page(Math.max(0, offset - 12))}>Previous</button>
        <button className={secondaryClass} type="button" disabled={result.next == null} onClick={() => page(result.next)}>Next results</button>
      </div>}
    </div>
  </div>
}
