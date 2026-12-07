import { useEffect, useState } from 'react'
import {
  Boxes, ChartNoAxesCombined, CircuitBoard, FileText, FolderKanban, GitFork, LayoutDashboard,
  LogOut, Menu, PanelLeftClose, PanelLeftOpen, Sparkles, UsersRound, X,
} from 'lucide-react'
import { Link, NavLink, useLocation } from 'react-router-dom'

import { Modal } from './WorkspaceUI.jsx'

const navigation = [
  ['Dashboard', '/', LayoutDashboard],
  ['Projects', '/projects', FolderKanban],
  ['Repositories', '/repositories', GitFork],
  ['AI Assistant', '/assistant', Sparkles],
  ['Impact Analysis', '/impact', ChartNoAxesCombined],
  ['Documents', '/documents', FileText],
]

function Sidebar({ profile, onSignOut, busy, collapsed = false, close, toggle }) {
  const administration = profile.role === 'ADMIN'
  const initial = profile.name.trim().slice(0, 1).toUpperCase()
  function item([label, path, Icon]) {
    if (['/impact', '/documents'].includes(path) && profile.role === 'VIEWER') return null
    const content = <>
      <Icon className="size-[18px] shrink-0" aria-hidden="true" />
      {!collapsed && <span className="min-w-0 flex-1">{label}</span>}
    </>
    const base = 'flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm ' + (collapsed ? 'justify-center' : '')
    return path
      ? <NavLink key={label} to={path} end={path === '/'} onClick={close} aria-label={label} title={collapsed ? label : undefined}
          className={({ isActive }) => base + (isActive ? ' bg-slate-700/70 font-semibold text-teal-200' : ' text-slate-300 hover:bg-slate-800 hover:text-white')}>
          {content}
        </NavLink>
      : <div key={label} aria-disabled="true" aria-label={label + ', coming soon'} title={label + ' — Coming soon'} className={base + ' text-slate-500'}>
          {content}{!collapsed && <span className="shrink-0 text-[10px] text-slate-400">Coming soon</span>}
        </div>
  }
  return <div className="flex h-full flex-col bg-[#101827] px-3 text-white">
    <div className={'flex h-16 shrink-0 items-center border-b border-white/10 ' + (collapsed ? 'justify-center' : 'justify-between px-2')}>
      <Link to="/" onClick={close} className="flex items-center gap-2.5" aria-label="AFA Studio home">
        <span className="grid size-8 place-items-center rounded-lg bg-teal-400/15 text-teal-300"><CircuitBoard className="size-4" aria-hidden="true" /></span>
        {!collapsed && <span className="font-semibold tracking-tight">AFA Studio</span>}
      </Link>
      {close && <button type="button" onClick={close} aria-label="Close navigation" className="rounded p-1.5 text-slate-300 hover:bg-slate-800">
        <X className="size-5" aria-hidden="true" />
      </button>}
    </div>
    <nav className="min-h-0 flex-1 space-y-5 overflow-y-auto py-5" aria-label="Workspace navigation">
      <div className="space-y-1">
        {!collapsed && <p className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-widest text-slate-400">Workspace</p>}
        {navigation.map(item)}
      </div>
      {administration && <div className="space-y-1 border-t border-white/10 pt-4">
        {!collapsed && <p className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-widest text-slate-400">Administration</p>}
        {item(['Users', '/admin/users', UsersRound])}
      </div>}
    </nav>
    <div className="shrink-0 space-y-3 border-t border-white/10 py-4">
      {toggle && <button type="button" className="flex w-full items-center gap-2 rounded-lg p-2 text-sm text-slate-300 hover:bg-slate-800"
        aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} onClick={toggle}>
        {collapsed ? <PanelLeftOpen className="mx-auto size-4" aria-hidden="true" /> : <><PanelLeftClose className="size-4" aria-hidden="true" />Collapse sidebar</>}
      </button>}
      <details className="relative" onKeyDown={event => {
        if (event.key !== 'Escape' || !event.currentTarget.open) return
        event.preventDefault(); event.stopPropagation()
        event.currentTarget.open = false
        event.currentTarget.querySelector('summary').focus()
      }}>
        <summary aria-label="Account menu" title="Account menu"
          className={'flex list-none cursor-pointer items-center gap-2 rounded-lg p-2 hover:bg-slate-800 focus-visible:outline-teal-300 ' + (collapsed ? 'justify-center' : '')}>
          <span className="grid size-8 shrink-0 place-items-center rounded-full bg-slate-700 text-sm font-semibold text-teal-200" aria-hidden="true">{initial}</span>
          {!collapsed && <span className="min-w-0 flex-1"><span className="block truncate text-sm font-semibold">{profile.name}</span>
            <span className="block text-xs text-slate-400">{profile.role}</span></span>}
        </summary>
        <div className="absolute bottom-full left-0 z-20 mb-2 w-48 space-y-0.5 rounded-lg border border-slate-700 bg-[#101827] p-1.5 text-sm shadow-lg">
          {[['My Profile', '/profile'], ['Change Password', '/profile?security=password']].map(([label, url]) =>
            <Link key={url} to={url} onClick={event => { event.currentTarget.closest('details').open = false; close?.() }}
              className="block rounded px-3 py-2 text-slate-100 hover:bg-slate-800">{label}</Link>)}
          <button type="button" className="flex w-full items-center gap-2 rounded px-3 py-2 text-left hover:bg-slate-800 disabled:opacity-50"
            onClick={event => { event.currentTarget.closest('details').open = false; close?.(); onSignOut() }} disabled={busy}>
            <LogOut className="size-4" aria-hidden="true" />Sign out
          </button>
        </div>
      </details>
    </div>
  </div>
}

function Header({ onOpen }) {
  const { pathname } = useLocation()
  const section = pathname.startsWith('/admin/users') ? 'Users'
    : pathname.startsWith('/repositories') ? 'Repositories'
      : pathname.startsWith('/projects') ? 'Projects' : pathname === '/assistant' ? 'AI Assistant'
        : pathname === '/impact' ? 'Impact Analysis' : pathname === '/documents' ? 'Documents'
          : pathname === '/profile' ? 'My Profile' : pathname === '/status' ? 'System status' : 'Overview'
  return <header className="flex h-16 items-center gap-3 border-b border-slate-200 bg-white px-4 sm:px-8">
    <button type="button" className="rounded-lg border border-slate-200 p-2 text-slate-700 lg:hidden" aria-label="Open navigation" onClick={onOpen}>
      <Menu className="size-5" aria-hidden="true" />
    </button>
    <span className="text-sm text-slate-600">Workspace <span className="mx-1 text-slate-400" aria-hidden="true">/</span> <span className="font-medium text-slate-900">{section}</span></span>
  </header>
}

export default function AppLayout({ profile, session, error, busy, onSignOut, children }) {
  const [collapsed, setCollapsed] = useState(false)
  const [drawer, setDrawer] = useState(false)
  useEffect(() => {
    const desktop = window.matchMedia('(min-width: 64rem)')
    const closeOnDesktop = (event) => { if (event.matches) setDrawer(false) }
    desktop.addEventListener('change', closeOnDesktop)
    return () => desktop.removeEventListener('change', closeOnDesktop)
  }, [])
  const banner = error && <p className="mb-4 rounded-lg bg-rose-50 p-3 text-sm text-rose-900" role="alert">{error}</p>
  if (profile?.status !== 'APPROVED') {
    return <div className="min-h-dvh bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-4">
          <Link to="/" className="inline-flex items-center gap-2 font-semibold"><Boxes className="size-5 text-teal-700" aria-hidden="true" />AFA Studio</Link>
          {session && <button className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm" onClick={onSignOut} disabled={busy} type="button">Sign out</button>}
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-5 py-8">{banner}{children}</main>
    </div>
  }

  return <div className={'min-h-dvh bg-[#F8FAFC] text-[#0F172A] lg:grid ' + (collapsed ? 'lg:grid-cols-[4.75rem_minmax(0,1fr)]' : 'lg:grid-cols-[15rem_minmax(0,1fr)]')}>
    <a className="sr-only focus:not-sr-only focus:fixed focus:z-20 focus:rounded focus:bg-white focus:p-3" href="#workspace-main">Skip to content</a>
    <aside className="sticky top-0 hidden h-dvh self-start lg:block">
      <Sidebar profile={profile} busy={busy} onSignOut={onSignOut} collapsed={collapsed} toggle={() => setCollapsed((value) => !value)} />
    </aside>
    <Modal open={drawer} onClose={() => setDrawer(false)} title="Workspace navigation" drawer>
      <Sidebar profile={profile} busy={busy} onSignOut={onSignOut} close={() => setDrawer(false)} />
    </Modal>
    <div className="min-w-0">
      <Header onOpen={() => setDrawer(true)} />
      <main id="workspace-main" className="mx-auto max-w-7xl px-4 py-6 sm:px-8 sm:py-8">
        {banner}{children}
      </main>
    </div>
  </div>
}
