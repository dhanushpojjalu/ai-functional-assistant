import assert from 'node:assert/strict'
import test from 'node:test'
import { changePassword } from '../src/services/profile.js'

test('password updates use only the matching Supabase user and forward the current password and challenge', async () => {
  const calls = []
  const challenge = { code: 'reauthentication_needed' }
  const client = {
    auth: {
      getUser: async () => ({ data: { user: { id: 'owner' } } }),
      updateUser: async payload => {
        calls.push(payload)
        return { error: payload.nonce ? null : challenge }
      },
    },
  }
  const fields = { currentPassword: 'synthetic-current', password: 'synthetic-new' }
  await assert.rejects(changePassword(client, 'other-user', fields), /Sign in again/)
  assert.deepEqual(calls, [])
  assert.equal(await changePassword(client, 'owner', fields), challenge)
  assert.equal(await changePassword(client, 'owner', { ...fields, nonce: '123456' }), null)
  assert.deepEqual(calls, [
    { current_password: fields.currentPassword, password: fields.password },
    { current_password: fields.currentPassword, password: fields.password, nonce: '123456' },
  ])
})
