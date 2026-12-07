export function profileApi(request) {
  return {
    get: signal => request('/profile/me', { signal }),
    save: (body, signal) => request('/profile/me', { method: 'PATCH', body, signal }),
  }
}

export async function changePassword(client, expectedUser, fields) {
  const { data } = await client.auth.getUser()
  if (data.user?.id !== expectedUser) throw Error('Sign in again before changing your password.')
  // Supabase validates the current password and, when required, a reauthentication code.
  const { error } = await client.auth.updateUser({
    password: fields.password, current_password: fields.currentPassword,
    ...(fields.nonce ? { nonce: fields.nonce } : {}),
  })
  return error
}
