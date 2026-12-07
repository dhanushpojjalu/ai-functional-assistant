export const inputClass = 'w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-950 focus:outline-teal-600'
export const primaryClass = 'inline-flex items-center rounded-lg bg-teal-700 px-4 py-2 text-sm font-semibold text-white hover:bg-teal-800 disabled:opacity-50'
export const secondaryClass = 'inline-flex items-center rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-800 hover:bg-slate-100 disabled:opacity-50'
export const panelClass = 'rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7'

export function Field({ label, children }) {
  return <label className="block space-y-1 text-sm font-medium text-slate-700"><span>{label}</span>{children}</label>
}

export function Feedback({ error, notice }) {
  return <>
    {error && <p role="alert" className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-900">{error}</p>}
    {notice && <p role="status" className="rounded-lg bg-teal-50 px-3 py-2 text-sm text-teal-900">{notice}</p>}
  </>
}

export function ProjectFields({ project }) {
  return <>
    <Field label="Project name">
      <input name="name" defaultValue={project?.name} className={inputClass} required maxLength={120} />
    </Field>
    <Field label="Description">
      <textarea name="description" defaultValue={project?.description} className={inputClass} rows={3} maxLength={2000} />
    </Field>
  </>
}

export function formValues(event) {
  event.preventDefault()
  return Object.fromEntries(new FormData(event.currentTarget))
}
