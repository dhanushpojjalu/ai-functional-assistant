import { requestApi } from './api.js'

let clientPromise

export function getAuthClient() {
  clientPromise ??= Promise.all([requestApi('/auth/config'), import('@supabase/supabase-js')])
    .then(([{ url, publishable_key }, { createClient }]) => createClient(url, publishable_key, {
      auth: { flowType: 'pkce', persistSession: true, autoRefreshToken: true, detectSessionInUrl: true },
    })).catch((error) => {
    clientPromise = undefined
    throw error
  })
  return clientPromise
}

export function authMessage(error) {
  if (error.code === 'email_not_confirmed') return 'Confirm your email before signing in.'
  if (error.code === 'invalid_credentials') return 'The email or password is incorrect.'
  if (error.code === 'weak_password') return 'Choose a stronger password.'
  if (error.code === 'over_email_send_rate_limit' || error.status === 429) {
    return 'Too many requests. Wait a moment and try again.'
  }
  if (error.code === 'email_address_not_authorized') {
    return 'Email delivery is restricted for this Supabase project. Contact your administrator.'
  }
  return 'Authentication could not be completed. Check your details and try again.'
}
