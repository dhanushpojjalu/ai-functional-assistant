import { lazy, useState } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'

import { AuthProvider, useAuth } from './auth/AuthProvider.jsx'
import ApiStatus from './components/ApiStatus.jsx'
import { ApprovalPage, AuthForm, ConfirmationPage, MessageCard } from './pages/AuthPages.jsx'
import AppLayout from './components/AppLayout.jsx'
import { PageSkeleton, RouteFallback } from './components/Skeletons.jsx'

const Assistant = lazy(() => import('./pages/Assistant.jsx'))
const Impact = lazy(() => import('./pages/Impact.jsx'))
const Documents = lazy(() => import('./pages/Documents.jsx'))
const Profile = lazy(() => import('./pages/Profile.jsx'))
const Dashboard = lazy(() => import('./pages/Dashboard.jsx'))
const ProjectsPage = lazy(() => import('./pages/Dashboard.jsx').then(module => ({ default: module.ProjectsPage })))
const RepositoriesPage = lazy(() => import('./pages/Dashboard.jsx').then(module => ({ default: module.RepositoriesPage })))
const NewProject = lazy(() => import('./pages/ProjectPages.jsx').then(module => ({ default: module.NewProject })))
const ProjectDetails = lazy(() => import('./pages/ProjectPages.jsx').then(module => ({ default: module.ProjectDetails })))
const RepositoryAnalysis = lazy(() => import('./pages/RepositoryAnalysis.jsx'))
const AdminUsers = lazy(() => import('./pages/AdminUsers.jsx'))

function WorkspaceRoute({ page, admin, children }) {
  return <Protected approved admin={admin} page={page}><RouteFallback page={page}>{children}</RouteFallback></Protected>
}

function Protected({ children, approved = false, admin = false, page = 'profile' }) {
  const { session, startupError, profile, profileError, refreshProfile } = useAuth()
  if (startupError) return <MessageCard title="Authentication unavailable"><p role="alert">{startupError}</p></MessageCard>
  if (session === undefined) return <PageSkeleton page={page} />
  if (!session) return <Navigate to="/login" replace />
  if (profileError) {
    return (
      <MessageCard title="Account status unavailable">
        <p role="alert">{profileError}</p>
        <button className="font-semibold text-teal-700 underline" type="button" onClick={refreshProfile}>Try again</button>
      </MessageCard>
    )
  }
  if (!profile) return <PageSkeleton page={page} />
  if (approved && profile.status === 'PENDING') return <Navigate to="/pending" replace />
  if (approved && (profile.status !== 'APPROVED' || (admin && profile.role !== 'ADMIN'))) return <Navigate to="/denied" replace />
  return children
}

function AccountStatus({ denied = false }) {
  const { profile } = useAuth()
  if (!denied && profile.status === 'APPROVED') return <Navigate to="/" replace />
  if (!denied && profile.status === 'REJECTED') return <Navigate to="/denied" replace />
  return <ApprovalPage denied={denied} />
}

function Layout() {
  const { session, profile, client } = useAuth()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function signOut() {
    setBusy(true)
    setError('')
    try {
      const result = await client.auth.signOut({ scope: 'local' })
      if (result.error) setError('Sign-out could not be completed. Try again.')
    } catch {
      setError('Sign-out could not be completed. Try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AppLayout profile={profile} session={session} error={error} busy={busy} onSignOut={signOut}>
        <Routes>
          <Route path="/login" element={<AuthForm key="login" />} />
          <Route path="/register" element={<AuthForm key="register" register />} />
          <Route path="/auth/confirm" element={<ConfirmationPage />} />
          <Route path="/pending" element={<Protected><AccountStatus /></Protected>} />
          <Route path="/denied" element={<Protected><AccountStatus denied /></Protected>} />
          <Route path="/admin/users" element={<WorkspaceRoute page="users" admin><AdminUsers /></WorkspaceRoute>} />
          <Route path="/" element={<WorkspaceRoute page="dashboard"><Dashboard /></WorkspaceRoute>} />
          <Route path="/home" element={<Navigate to="/" replace />} />
          <Route path="/projects" element={<WorkspaceRoute page="projects"><ProjectsPage /></WorkspaceRoute>} />
          <Route path="/repositories" element={<WorkspaceRoute page="repositories"><RepositoriesPage /></WorkspaceRoute>} />
          <Route path="/repositories/:repositoryId/analyses" element={<WorkspaceRoute page="analysis"><RepositoryAnalysis /></WorkspaceRoute>} />
          <Route path="/projects/new" element={<WorkspaceRoute page="newProject"><NewProject /></WorkspaceRoute>} />
          <Route path="/projects/:projectId" element={<WorkspaceRoute page="project"><ProjectDetails /></WorkspaceRoute>} />
          <Route path="/assistant" element={<WorkspaceRoute page="assistant"><Assistant /></WorkspaceRoute>} />
          <Route path="/status" element={<ApiStatus />} />
          <Route path="/documents" element={<WorkspaceRoute page="documents"><Documents /></WorkspaceRoute>} />
          <Route path="/impact" element={<WorkspaceRoute page="impact"><Impact /></WorkspaceRoute>} />
          <Route path="/profile" element={<WorkspaceRoute page="profile"><Profile /></WorkspaceRoute>} />
          <Route path="*" element={<Navigate to="/home" replace />} />
        </Routes>
    </AppLayout>
  )
}

export default function App() {
  return <BrowserRouter><AuthProvider><Layout /></AuthProvider></BrowserRouter>
}
