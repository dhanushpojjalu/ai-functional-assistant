import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'

import { ApiError, requestApi } from '../services/api.js'
import { getAuthClient } from '../services/auth.js'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [client, setClient] = useState(null)
  const [session, setSession] = useState(undefined)
  const [startupError, setStartupError] = useState('')
  const [sessionNotice, setSessionNotice] = useState('')
  const [profileResult, setProfileResult] = useState(null)
  const [revision, setRevision] = useState(0)
  const refreshInFlight = useRef(null)
  const refreshProfile = useCallback(() => setRevision((previous) => previous + 1), [])
  const acceptProfile = useCallback(({ id, name, updated_at }) => {
    setProfileResult(previous => previous?.userId === id && previous.profile
      ? { userId: id, profile: { ...previous.profile, name, updated_at } } : previous)
    refreshProfile()
  }, [refreshProfile])

  useEffect(() => {
    let active = true
    let subscription
    getAuthClient().then((authClient) => {
      if (!active) return
      setClient(authClient)
      subscription = authClient.auth.onAuthStateChange((event, nextSession) => {
        setSession(nextSession)
        setProfileResult((previous) => previous?.userId === nextSession?.user.id ? previous : null)
        if (event === 'SIGNED_IN') setSessionNotice('')
      }).data.subscription
    }).catch((error) => {
      if (active) setStartupError(error.message)
    })
    return () => {
      active = false
      subscription?.unsubscribe()
    }
  }, [])

  const protectedRequest = useCallback(async (path, options) => {
    const { data } = await client.auth.getSession()
    const token = data.session?.access_token
    if (!token) throw new ApiError(401, 'Sign in to continue.')
    try {
      return await requestApi(path, { ...options, token })
    } catch (error) {
      if (error.status !== 401 || options?.signal?.aborted) throw error
      refreshInFlight.current ??= client.auth.refreshSession().finally(() => {
        refreshInFlight.current = null
      })
      const refreshed = await refreshInFlight.current
      const nextToken = refreshed.data.session?.access_token
      if (nextToken && refreshed.data.session.user.id === data.session.user.id) {
        try {
          return await requestApi(path, { ...options, token: nextToken })
        } catch (retryError) {
          if (retryError.status !== 401) throw retryError
        }
      }
      const { data: current } = await client.auth.getSession()
      if (!current.session || current.session.user.id === data.session.user.id) {
        setSessionNotice('Your session expired. Sign in again.')
        await client.auth.signOut({ scope: 'local' })
        setSession(null)
      }
      throw new ApiError(401, 'Your session expired. Sign in again.')
    }
  }, [client])

  const userId = session?.user.id
  useEffect(() => {
    if (!userId || !client) return
    const controller = new AbortController()
    protectedRequest('/users/me', { signal: controller.signal }).then((profile) => {
      if (!controller.signal.aborted) setProfileResult({ userId, profile })
    }).catch((error) => {
      if (!controller.signal.aborted) setProfileResult(previous =>
        previous?.profile && previous.userId === userId && ![401, 403].includes(error.status)
          ? previous : { userId, error: error.message })
    })
    return () => controller.abort()
  }, [client, userId, revision, protectedRequest])

  const current = userId && profileResult?.userId === userId ? profileResult : null
  return (
    <AuthContext.Provider value={{
      client, session, startupError, sessionNotice, profile: current?.profile, profileError: current?.error,
      refreshProfile, protectedRequest, acceptProfile,
    }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  return useContext(AuthContext)
}
