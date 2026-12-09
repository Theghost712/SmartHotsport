/// <reference types="node" />
// Run with `npm test` (Node's own test runner; no extra packages).
import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { buildCredentials, credentialFields, isAzamPay, missingFields, providerName } from './merchant.ts'

describe('isAzamPay and providerName', () => {
  it('recognises AzamPay however it is typed', () => {
    assert.equal(isAzamPay('azampay'), true)
    assert.equal(isAzamPay(' AzamPay '), true)
    assert.equal(isAzamPay('fake'), false)
    assert.equal(providerName(' AzamPay '), 'azampay')
    assert.equal(providerName(' other '), 'other')
  })
})

describe('credentialFields', () => {
  it('asks AzamPay businesses for their app details', () => {
    assert.deepEqual(
      credentialFields('azampay').map((field) => field.key),
      ['app_name', 'client_id', 'client_secret', 'api_key', 'callback_password'],
    )
  })

  it('keeps the generic key and secret for other aggregators', () => {
    assert.deepEqual(credentialFields('fake').map((field) => field.key), ['api_key', 'api_secret'])
  })

  it('hides every AzamPay secret', () => {
    const secrets = credentialFields('azampay').filter((field) => field.secret).map((field) => field.key)
    assert.deepEqual(secrets, ['client_secret', 'api_key', 'callback_password'])
  })
})

describe('missingFields', () => {
  it('lists empty required AzamPay details by label', () => {
    assert.deepEqual(missingFields('azampay', { app_name: 'app', client_id: '  ' }), [
      'Client ID',
      'Client secret',
      'API key (X-API-Key)',
    ])
  })

  it('does not ask for the optional callback password', () => {
    const values = { app_name: 'a', client_id: 'b', client_secret: 'c', api_key: 'd' }
    assert.deepEqual(missingFields('azampay', values), [])
  })

  it('requires nothing for other aggregators', () => {
    assert.deepEqual(missingFields('fake', {}), [])
  })
})

describe('buildCredentials', () => {
  it('trims AzamPay details and leaves out an empty callback password', () => {
    const values = { app_name: ' app ', client_id: 'id', client_secret: 's', api_key: 'k', callback_password: ' ' }
    assert.deepEqual(buildCredentials('azampay', values), {
      app_name: 'app',
      client_id: 'id',
      client_secret: 's',
      api_key: 'k',
    })
  })

  it('sends the callback password when given', () => {
    const values = { app_name: 'a', client_id: 'b', client_secret: 'c', api_key: 'd', callback_password: 'pw' }
    assert.equal(buildCredentials('azampay', values).callback_password, 'pw')
  })

  it('sends only the fields of the chosen aggregator', () => {
    const values = { api_key: 'k', api_secret: 's', app_name: 'ignored' }
    assert.deepEqual(buildCredentials('fake', values), { api_key: 'k', api_secret: 's' })
  })

  it('keeps sending both generic fields, empty or not, as before', () => {
    assert.deepEqual(buildCredentials('fake', {}), { api_key: '', api_secret: '' })
  })
})
