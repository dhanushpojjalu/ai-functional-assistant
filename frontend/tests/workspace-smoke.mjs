import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'

const origin = process.env.SMOKE_ORIGIN ?? 'http://127.0.0.1:5173'
const edge = process.env.EDGE_BINARY ?? 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
const directory = await mkdtemp(join(tmpdir(), 'afa-workspace-smoke-'))
const browser = spawn(edge, [
  '--headless=new', '--disable-gpu', '--no-first-run', '--remote-debugging-port=0',
  '--user-data-dir=' + directory, 'about:blank',
], { stdio: 'ignore', windowsHide: true })
let launchError
browser.on('error', (error) => { launchError = error })
let socket
let closeBrowser

async function until(action, label) {
  for (let attempts = 0; attempts < 250; attempts++) {
    if (launchError) throw launchError
    const result = await action()
    if (result) return result
    await delay(100)
  }
  throw new Error('Timed out waiting for ' + label)
}

function useFixture() {
  const userId = '8f3b2d83-4145-4fb8-b602-35c86d46ce25'
  const candidate = { id: 'da1b96bb-5aa6-4be5-b601-3928ad5d4bb9', name: 'Candidate One', role: 'VIEWER' }
  const project = {
    id: 'cac94e4a-4070-4733-a624-e9942760eeda', name: 'Responsive fixture', description: 'Browser smoke test',
    permissions: ['members_manage', 'project_update', 'repositories_manage', 'ai_ask', 'impact_run', 'document_export'], membership_role: 'PM',
    connected_repositories: 1, repository_count: 1,
  }
  const repository = {
    id: 'cb01e8ea-42d8-4906-9a3f-0c1388bc81f3', name: 'Public fixture', project_id: project.id, project_name: project.name,
    provider: 'GITHUB', url: 'https://github.com/example/fixture', branch: 'main', connection_status: 'CONNECTED', visibility: 'PUBLIC',
  }
  const job = {
    id: 'ca9b9a32-dcbb-412a-82ab-4931b2ba19e3', repository_id: repository.id, branch: 'main',
    status: 'queued', stage: 'queued', progress: 0, files_discovered: 0, files_processed: 0, chunks_generated: 0,
    embeddings_generated: 0, created_at: '2026-12-05T02:00:00Z',
  }
  const commit = 'bcdfbcdfbcdfbcdfbcdfbcdfbcdfbcdfbcdfbcdf'
  function jobState(state) {
    if (state === 'completed') return { ...job, status: 'completed', stage: 'completed', progress: 100,
      files_discovered: 1, files_processed: 1, chunks_generated: 2, embeddings_generated: 2,
      commit_sha: commit, finished_at: '2026-12-05T02:00:10Z' }
    if (state === 'running') return { ...job, status: 'running', stage: 'embedding', progress: 70,
      files_discovered: 1, files_processed: 1, chunks_generated: 2, embeddings_generated: 1, commit_sha: commit }
    return job
  }
  const user = { id: userId, aud: 'authenticated', role: 'authenticated', email: 'pm@example.invalid' }
  const originalFetch = window.fetch.bind(window)
  let selected
  const conversation = { id: 'f25019b1-40ad-4725-a434-2257cf8a0dad', title: 'Fixture workflow', repository_ids: null }
  window.fetch = (input, options = {}) => {
    const url = new URL(input instanceof Request ? input.url : input, location.origin)
    const path = url.pathname
    const respond = (body, status = 200) => Promise.resolve(new Response(JSON.stringify(body), {
      status, headers: { 'Content-Type': 'application/json' },
    }))
    const base = '/api/v1/projects/' + project.id
    if (path === '/api/v1/auth/config') {
      return respond({ url: 'https://workspace-fixture.supabase.co', publishable_key: 'sb_publishable_test' })
    }
    if (path === '/auth/v1/token') {
      return respond({
        access_token: 'fixture-token', refresh_token: 'fixture-refresh', token_type: 'bearer',
        expires_in: 3600, expires_at: Math.floor(Date.now() / 1000) + 3600, user,
      })
    }
    if (path === '/api/v1/users/me') {
      const saved = JSON.parse(sessionStorage.getItem('fixture-profile') || '{}')
      return respond({ id: userId, name: saved.name || 'Project Manager', role: 'PM', status: 'APPROVED', permissions: ['project_create'] })
    }
    if (path === '/api/v1/profile/me') {
      const profile = { id: userId, name: 'Project Manager', email: user.email, role: 'PM', status: 'APPROVED',
        email_confirmed: true, phone_number: null, designation: null, department: null,
        created_at: job.created_at, updated_at: job.created_at,
        ...JSON.parse(sessionStorage.getItem('fixture-profile') || '{}') }
      if (options.method === 'PATCH') {
        Object.assign(profile, JSON.parse(options.body))
        sessionStorage.setItem('fixture-profile', JSON.stringify(profile))
        return respond(profile)
      }
      return new Promise(resolve => setTimeout(() => resolve(respond(profile)), 1500))
    }
    if (path === '/api/v1/projects') return respond([project])
    if (path === '/api/v1/workspace') {
      return respond({ projects: [project], repositories: [repository], connected_repositories: 1,
        analysis_jobs: 0, analyzed_repositories: 0, active_analysis_jobs: 0, failed_analysis_jobs: 0 })
    }
    if (path === base) return respond(project)
    const savedDocument = JSON.parse(sessionStorage.getItem('fixture-document') || 'null')
    if (path === base + '/documents') {
      if (options.method !== 'POST') return respond(savedDocument ? [savedDocument] : [])
      const input = JSON.parse(options.body)
      if (!input.title || input.kind !== 'overview') return respond({}, 422)
      const doc = { id: job.id, title: input.title, kind: input.kind, format: input.format, content: {
        prepared_by: 'Project Manager', limitations: ['Partial evidence'],
        sections: [{ heading: 'Indexed overview', paragraphs: ['<img id="unsafe-document">'], bullets: [], sources: [] }] } }
      sessionStorage.setItem('fixture-document', JSON.stringify(doc))
      return respond(doc, 201)
    }
    if (path === '/api/v1/documents/' + job.id + '/download' && savedDocument) {
      if (!options.headers.Authorization || url.searchParams.has('token')) return respond({}, 401)
      sessionStorage.setItem('fixture-download', url.searchParams.get('format'))
      return Promise.resolve(new Response('%PDF-fixture', { headers: { 'Content-Type': 'application/pdf' } }))
    }
    if (path === '/api/v1/documents/' + job.id && savedDocument) {
      if (options.method === 'PATCH') {
        savedDocument.title = JSON.parse(options.body).title
        sessionStorage.setItem('fixture-document', JSON.stringify(savedDocument))
      }
      if (options.method === 'DELETE') {
        sessionStorage.removeItem('fixture-document')
        return Promise.resolve(new Response(null, { status: 204 }))
      }
      return respond(savedDocument)
    }
    const storedReport = JSON.parse(sessionStorage.getItem('fixture-impact') || 'null')
    if (path === base + '/impact-reports') return respond(storedReport ? [storedReport] : [])
    if (path === base + '/impact' && options.method === 'POST') {
      const request = JSON.parse(options.body)
      if (!request.request_id || !request.requirement || request.repository_ids !== null) return respond({}, 422)
      const names = ['Requirement summary', 'Existing functionality', 'Potentially impacted modules', 'Potentially impacted files',
        'API impact', 'Database and data models', 'Business rules', 'Dependencies and integrations', 'Implementation considerations',
        'Regression risks', 'Recommended tests', 'Assumptions and limitations']
      const source = { evidence_id: 1, repository: repository.name, provider: 'GITHUB', branch: 'main', commit_sha: commit,
        file: 'billing.py', start_line: 1, end_line: 2, excerpt: 'def billing():\n    return 17',
        url: 'https://github.com/example/fixture/blob/' + commit + '/billing.py#L1-L2' }
      const report = { id: job.id, title: 'Impact fixture', status: 'review_required', result: {
        sources: [source, { ...source, evidence_id: 2, url: 'javascript:alert(1)' }],
        sections: Object.fromEntries(names.map(name => [name, [{ kind: 'potential', text: '<img id="impact-injection">', refs: [1] }]])) } }
      sessionStorage.setItem('fixture-impact', JSON.stringify(report))
      return respond(report)
    }
    if (path === '/api/v1/impact-reports/' + job.id && storedReport) {
      if (options.method === 'PATCH') {
        storedReport.title = JSON.parse(options.body).title
        sessionStorage.setItem('fixture-impact', JSON.stringify(storedReport))
      }
      if (options.method === 'DELETE') {
        sessionStorage.removeItem('fixture-impact')
        return Promise.resolve(new Response(null, { status: 204 }))
      }
      return respond(storedReport)
    }
    if (path === base + '/chat/repositories') return respond([{
      repository_id: repository.id, repository: repository.name, provider: 'GITHUB', branch: 'main', commit_sha: commit,
    }])
    if (path === base + '/conversations') return respond(sessionStorage.getItem('fixture-chat') ? [conversation] : [])
    if (path === '/api/v1/conversations/' + conversation.id + '/messages') return respond(JSON.parse(sessionStorage.getItem('fixture-chat') || '[]'))
    if (path === base + '/chat' && options.method === 'POST') {
      const request = JSON.parse(options.body)
      if (request.repository_ids !== null || !request.request_id) return respond({}, 422)
      const attempts = JSON.parse(sessionStorage.getItem('fixture-chat-attempts') || '[]')
      attempts.push(request)
      sessionStorage.setItem('fixture-chat-attempts', JSON.stringify(attempts))
      const fail = attempts.length === 1
      const answer = {
        id: 'assistant-message', role: 'assistant', status: 'answered',
        content: '**The fixture checks eligibility.**\n\n| Input | Result |\n| --- | --- |\n| Age | Denied |\n\n' +
          '<img id="unsafe-fixture" src="x" onerror="alert(1)">\n\n[Unsafe link](javascript:alert%281%29)',
        sources: [{ repository: repository.name, provider: 'GITHUB', branch: 'main',
          commit_sha: 'a'.repeat(40), snapshot_id: job.id, file: 'src/' + 'long-file-'.repeat(9) + 'rules.py',
          start_line: 10, end_line: 11, evidence_id: 1, excerpt: 'return "DENIED"',
          url: 'https://github.com/example/fixture/blob/' + 'a'.repeat(40) + '/src/rules.py#L10-L11' }],
      }
      if (options.headers.Accept !== 'application/x-ndjson') return respond({}, 400)
      const result = { conversation_id: conversation.id, message_id: answer.id, status: answer.status,
        answer: answer.content, sources: answer.sources }
      const encoder = new TextEncoder()
      return new Response(new ReadableStream({
        start(controller) {
          controller.enqueue(encoder.encode('{"type":"progress","stage":"retrieving"}\n'))
          setTimeout(() => {
            if (!fail) sessionStorage.setItem('fixture-chat', JSON.stringify([{ id: 'fixture-question', role: 'user', content: request.question }, answer]))
            const event = fail ? { type: 'error', status: 503, message: 'Synthetic network interruption' } : { type: 'answer', answer: result }
            controller.enqueue(encoder.encode(JSON.stringify(event) + '\n'))
            controller.close()
          }, 1200)
        },
      }), { headers: { 'Content-Type': 'application/x-ndjson' } })
    }
    if (path === base + '/repositories') {
      if (options.method === 'POST') return respond({ ...repository,
        connection_status: 'VALIDATION_FAILED', validation_error: 'GitHub rate limited public validation.' }, 201)
      return respond([repository])
    }
    const repo = '/api/v1/repositories/' + repository.id
    if (path === repo) return respond(repository)
    if (path === repo + '/analyze' && options.method === 'POST') {
      sessionStorage.setItem('fixture-analysis', 'queued')
      return respond(job, 202)
    }
    if (path === repo + '/analyses') {
      const state = sessionStorage.getItem('fixture-analysis')
      return respond({ active: state && state !== 'completed' ? jobState(state) : null,
        latest_completed: state === 'completed' ? jobState(state) : null,
        items: state ? [jobState(state)] : [], next_offset: null })
    }
    if (path === '/api/v1/jobs/' + job.id) {
      const next = sessionStorage.getItem('fixture-analysis') === 'queued' ? 'running' : 'completed'
      sessionStorage.setItem('fixture-analysis', next)
      return respond(jobState(next))
    }
    if (path === base + '/members') {
      if (options.method === 'POST') {
        const assignment = JSON.parse(options.body)
        if (assignment.user_id !== candidate.id || assignment.role !== 'VIEWER') return respond({}, 422)
        selected = { user_id: candidate.id, name: candidate.name, role: assignment.role, active: true }
        return respond(selected, 201)
      }
      return respond(selected ? [selected] : [])
    }
    if (path === base + '/eligible-users/search') {
      return respond({ items: JSON.parse(options.body).query === 'Cand' ? [candidate] : [] })
    }
    if (path.startsWith('/api/v1/') || url.host === 'workspace-fixture.supabase.co') return respond({}, 404)
    return originalFetch(input, options)
  }
}

try {
  const port = await until(async () => {
    const info = await readFile(join(directory, 'DevToolsActivePort'), 'utf8').catch(() => '')
    return info.split(/\r?\n/)[0]
  }, 'Edge debugger')
  const tabs = await (await fetch('http://127.0.0.1:' + port + '/json/list')).json()
  socket = new WebSocket(tabs.find((tab) => tab.type === 'page').webSocketDebuggerUrl)
  await new Promise((resolve, reject) => {
    socket.addEventListener('open', resolve, { once: true })
    socket.addEventListener('error', reject, { once: true })
  })
  const pending = new Map()
  let commandId = 0
  socket.addEventListener('message', ({ data }) => {
    const { id, result, error } = JSON.parse(data)
    const command = pending.get(id)
    if (!command) return
    pending.delete(id)
    if (error) command.reject(new Error(error.message))
    else command.resolve(result)
  })
  function send(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = ++commandId
      pending.set(id, { resolve, reject })
      socket.send(JSON.stringify({ id, method, params }))
    })
  }
  closeBrowser = () => send('Browser.close')
  async function evaluate(expression) {
    const { result, exceptionDetails } = await send('Runtime.evaluate', { expression, returnByValue: true })
    if (exceptionDetails) throw new Error(result.description)
    return result.value
  }
  const waitFor = (expression, label) => until(() => evaluate(expression), label)
  const shot = async name => {
    if (!process.env.QA_SCREENSHOTS) return
    const { data } = await send('Page.captureScreenshot')
    await writeFile(join(process.env.QA_SCREENSHOTS, name + '.png'), Buffer.from(data, 'base64'))
  }
  await send('Page.enable')
  await send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false })
  await send('Page.addScriptToEvaluateOnNewDocument', { source: '(' + useFixture.toString() + ')()' })
  await send('Page.navigate', { url: origin })
  await waitFor('location.pathname === "/login" && document.querySelector("button[type=submit]")?.disabled === false', 'protected redirect and sign-in')
  await evaluate(`document.querySelector('[name=email]').value = 'pm@example.invalid'
    document.querySelector('[name=password]').value = 'synthetic-password'
    document.querySelector('button[type=submit]').click()`)
  await waitFor('document.body.innerText.includes("Welcome, Project Manager") && document.body.innerText.includes("Responsive fixture")', 'dashboard')
  assert.equal(await evaluate('Boolean(document.querySelector("aside [aria-label=Users]"))'), false)
  await evaluate('document.querySelector(\'[aria-label="Collapse sidebar"]\').click()')
  assert.equal(await evaluate('Boolean(document.querySelector(\'[aria-label="Expand sidebar"]\'))'), true)
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await waitFor('innerWidth === 390 && getComputedStyle(document.querySelector("aside")).display === "none"', 'mobile breakpoint')
  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true)
  await evaluate('document.querySelector(\'[aria-label="Open navigation"]\').click()')
  await waitFor('Boolean(document.querySelector("dialog[open]"))', 'mobile drawer')
  await evaluate('document.querySelector(\'dialog [aria-label="Projects"]\').click()')
  await waitFor(`location.pathname === '/projects' && !document.querySelector('dialog[open]') &&
    Boolean(document.querySelector('a[href^="/projects/cac"]'))`, 'mobile project navigation')
  await evaluate('document.querySelector(\'a[href^="/projects/cac"]\').click()')
  await waitFor('Boolean(document.querySelector("[role=combobox]"))', 'project member selector')
  await evaluate(`const field = document.querySelector('[role=combobox]')
    field.focus()
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(field, 'Cand')
    field.dispatchEvent(new Event('input', { bubbles: true }))`)
  await waitFor('Boolean(document.querySelector("[role=option]"))', 'eligible-user options')
  await evaluate(`field.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))`)
  await waitFor('Boolean(field.getAttribute("aria-activedescendant"))', 'highlighted option')
  await evaluate(`field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))`)
  await waitFor('field.value === "Candidate One"', 'keyboard selection')
  await evaluate('Array.from(document.querySelectorAll("button")).find((button) => button.textContent === "Add member").click()')
  await waitFor('document.body.innerText.includes("Member added.") && document.body.innerText.includes("Candidate One")', 'assignment and member refresh')
  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true)
  await evaluate(`document.querySelector('input[name=url]').value = 'https://github.com/example/retry'
    Array.from(document.querySelectorAll('button')).find(button => button.textContent === 'Connect and validate').click()`)
  await waitFor('document.body.innerText.includes("GitHub rate limited public validation.")', 'repository provider warning')
  assert.equal(await evaluate('document.querySelector("input[name=url]").value'), 'https://github.com/example/retry')
  await evaluate(`document.querySelector('a[href^="/repositories/cb01"]').click()`)
  await waitFor('document.body.innerText.includes("Analyze repository") && document.body.innerText.includes("No analysis jobs yet")', 'analysis page')
  await evaluate('Array.from(document.querySelectorAll("button")).find((button) => button.textContent === "Analyze repository").click()')
  await waitFor('document.body.innerText.includes("Waiting for the worker")', 'queued analysis')
  await send('Page.reload')
  await waitFor('Boolean(document.querySelector("progress")) && document.body.innerText.includes("Current analysis")', 'job restored after reload')
  await waitFor('document.body.innerText.includes("Generating embeddings")', 'running embedding progress')
  await waitFor('document.body.innerText.includes("Last successful analysis") && document.body.innerText.includes("Reanalyze repository")', 'completed analysis history')
  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true)
  await send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false })
  await waitFor('innerWidth === 1280 && document.body.innerText.includes("Last successful analysis")', 'desktop analysis history')
  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true)
  await evaluate('document.querySelector(\'aside [aria-label="AI Assistant"]\').click()')
  await waitFor('location.pathname === "/assistant" && document.body.innerText.includes("Explore your indexed code")', 'assistant workspace')
  await evaluate('Array.from(document.querySelectorAll("button")).find((button) => button.textContent === "What does this application do?").click()')
  await waitFor('!document.querySelector(\'section[aria-label="Chat"] button[type="submit"]\')?.disabled', 'enabled question composer')
  await evaluate('document.querySelector(\'section[aria-label="Chat"] button[type="submit"]\').click()')
  await waitFor('document.body.innerText.includes("Retrieving repository evidence")', 'streamed retrieval stage')
  assert.equal(await evaluate('document.querySelector("#assistant-question").value'), '')
  await evaluate(`const draft = document.querySelector('#assistant-question')
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(draft, 'Keep this follow-up')
    draft.dispatchEvent(new Event('input', { bubbles: true }))
    draft.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))`)
  await shot('phase92-assistant-retrieving')
  await waitFor('document.body.innerText.includes("Synthetic network interruption")', 'stream failure and retry')
  await evaluate('Array.from(document.querySelectorAll("button")).find(button => button.textContent.trim() === "Retry question").click()')
  await waitFor('Boolean(document.querySelector("table")) && document.body.innerText.includes("The fixture checks eligibility.")', 'assistant response')
  assert.equal(await evaluate('draft.value'), 'Keep this follow-up')
  const attempts = await evaluate('JSON.parse(sessionStorage.getItem("fixture-chat-attempts"))')
  assert.equal(attempts.length, 2)
  assert.deepEqual(attempts[0], attempts[1])
  assert.equal(await evaluate('Boolean(document.querySelector("#unsafe-fixture, a[href^=javascript]"))'), false)
  assert.equal(await evaluate('Boolean(document.querySelector(\'a[href*="/blob/"]\'))'), true)
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await waitFor('innerWidth === 390', 'mobile assistant')
  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true)
  await evaluate('Array.from(document.querySelectorAll("button")).find((button) => button.textContent.trim() === "History").click()')
  await waitFor('getComputedStyle(document.querySelector(\'aside[aria-label="Conversation history"]\')).display !== "none"', 'mobile conversation history')
  await send('Page.navigate', { url: origin + '/profile' })
  await waitFor('Boolean(document.querySelector("[data-skeleton=profile], [data-skeleton=workspace]")) && Boolean(document.querySelector("[aria-label=\\\"Open navigation\\\"]"))', 'profile skeleton inside mobile shell')
  await shot('phase92-profile-loading-mobile')
  await waitFor('document.body.innerText.includes("Personal information") && document.body.innerText.includes("Account information")', 'profile loaded')
  await shot('phase92-profile-mobile')
  await send('Emulation.setDeviceMetricsOverride', { width: 768, height: 1024, deviceScaleFactor: 1, mobile: false })
  await waitFor('innerWidth === 768', 'tablet profile')
  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true)
  await shot('phase92-profile-tablet')
  await send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false })
  await evaluate(`const nameInput = document.querySelector('input[autocomplete=name]')
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(nameInput, 'Updated Profile')
    nameInput.dispatchEvent(new Event('input', { bubbles: true }))`)
  await evaluate('Array.from(document.querySelectorAll("button")).find(button => button.textContent.trim() === "Save changes").click()')
  await waitFor('document.body.innerText.includes("Profile updated.") && document.querySelector("aside").innerText.includes("Updated Profile")', 'profile save updates account menu')
  await shot('phase92-profile-desktop')
  await send('Page.reload')
  await waitFor('Boolean(document.querySelector("[data-skeleton=profile]")) && Boolean(document.querySelector("aside"))', 'desktop profile skeleton')
  await shot('phase92-profile-loading-desktop')
  await waitFor('document.body.innerText.includes("Updated Profile") && Boolean(document.querySelector("input[autocomplete=name]"))', 'saved profile after reload')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  console.log('Workspace browser smoke passed at 1280px and 390px, including member assignment, analysis polling, and reload recovery.')
  console.log('Assistant browser smoke passed for draft preservation, retry idempotency, citations, Markdown safety, and mobile history.')
  console.log('Profile smoke passed for delayed loading, immediate account-menu update, and desktop, tablet and mobile layouts.')
  await send('Page.navigate', { url: origin + '/impact' })
  await waitFor('Boolean(document.querySelector("textarea")) && document.body.innerText.includes("All analyzed repositories")', 'mobile impact form')
  await evaluate(`const area = document.querySelector('textarea');
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(area, 'Improve billing totals');
    area.dispatchEvent(new Event('input', { bubbles: true }))`)
  async function clickButton(label) {
    const button = 'Array.from(document.querySelectorAll("button")).find(b => b.textContent.trim() === ' + JSON.stringify(label) + ' && !b.matches(":disabled") && b.getClientRects().length)'
    await waitFor('Boolean(' + button + ')', label + ' button becomes actionable')
    await evaluate(button + '.click()')
  }
  await clickButton('Analyze Impact')
  await waitFor('document.body.innerText.includes("Human review required")', 'generated impact report')
  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth && !document.querySelector("#impact-injection, a[href^=javascript]")'), true)
  assert.equal(await evaluate('Boolean(document.querySelector("#impact-source-1 a[href*=blob]")) && !document.querySelector("#impact-source-2 a")'), true)
  await send('Page.bringToFront')
  const point = await evaluate(`(() => {
    const button = Array.from(document.querySelectorAll('button')).find(b => b.textContent === 'Copy report')
    button.scrollIntoView({ block: 'center' })
    const box = button.getBoundingClientRect()
    return { x: box.left + box.width / 2, y: box.top + box.height / 2 }
  })()`)
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', button: 'left', clickCount: 1, ...point })
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', button: 'left', clickCount: 1, ...point })
  await waitFor('document.body.innerText.includes("Report copied") || document.body.innerText.includes("Copy unavailable")', 'copy action on LAN')
  assert.equal(await evaluate('document.body.innerText.includes("Report copied")'), true, 'browser denied clipboard access')
  await send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false })
  await send('Page.reload')
  await waitFor('document.body.innerText.includes("Impact fixture")', 'persisted impact history')
  await clickButton('Impact fixture')
  await waitFor('document.body.innerText.includes("Copy report")', 'desktop impact detail')
  await clickButton('Rename')
  await evaluate(`const title = document.querySelector('dialog[open] input');
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(title, 'Renamed impact');
    title.dispatchEvent(new Event('input', { bubbles: true }))`)
  await clickButton('Save title')
  await waitFor('document.body.innerText.includes("Renamed impact")', 'renamed impact')
  await clickButton('Delete')
  await waitFor('Boolean(document.querySelector("dialog[open]"))', 'impact deletion confirmation')
  await evaluate('Array.from(document.querySelectorAll("dialog[open] button")).find(b => b.textContent === "Delete").click()')
  await waitFor('document.body.innerText.includes("No accessible reports yet.")', 'deleted impact')
  console.log('Impact browser smoke passed for desktop/mobile generation, escaped text, history, rename and confirmed deletion.')
  await send('Page.navigate', { url: origin + '/documents' })
  await waitFor('Boolean(document.querySelector("form select")) && document.body.innerText.includes("Generate document")', 'document form')
  await evaluate(`(() => {
    const kind = document.querySelector('form select'); kind.value = 'overview'; kind.dispatchEvent(new Event('change',{bubbles:true}))
    const title = document.querySelector('form input'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(title,'Fixture overview')
    title.dispatchEvent(new Event('input',{bubbles:true}))
  })()`)
  await waitFor('Array.from(document.querySelectorAll("button")).some(b => b.textContent === "Generate document" && !b.disabled)', 'available repository source')
  await clickButton('Generate document')
  await waitFor('Boolean(document.querySelector("main article"))', 'desktop document preview')
  await clickButton('Download PDF')
  await waitFor('sessionStorage.getItem("fixture-download") === "pdf"', 'authorized PDF blob')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await send('Page.reload')
  await waitFor('document.body.innerText.includes("Fixture overview") && innerWidth === 390', 'mobile document history')
  await clickButton('Fixture overview')
  await waitFor('document.body.innerText.includes("Human review required")', 'mobile document preview')
  await evaluate('document.querySelector("article details").open = true')
  assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth && !document.querySelector("#unsafe-document")'), true)
  await clickButton('Rename')
  await evaluate(`(() => {
    const title = document.querySelector('dialog[open] input')
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(title,'Renamed document')
    title.dispatchEvent(new Event('input',{bubbles:true}))
  })()`)
  await clickButton('Save title')
  await waitFor('document.body.innerText.includes("Renamed document")', 'document rename')
  await clickButton('Delete')
  await evaluate('Array.from(document.querySelectorAll("dialog[open] button")).find(b => b.textContent === "Delete").click()')
  await waitFor('document.body.innerText.includes("No accessible documents yet.")', 'document deletion')
  console.log('Documents browser smoke passed for desktop and mobile preview, authenticated download, history, rename and deletion.')
} finally {
  if (socket?.readyState === WebSocket.OPEN && closeBrowser) {
    await Promise.race([closeBrowser().catch(() => {}), delay(2000, { ref: false })])
  }
  if (browser.pid && browser.exitCode === null && browser.signalCode === null) {
    const stopped = new Promise((resolve) => browser.once('exit', resolve))
    await Promise.race([stopped, delay(2000, { ref: false })])
    if (browser.exitCode === null && browser.signalCode === null) browser.kill()
  }
  socket?.close()
  await rm(directory, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }).catch(() => {})
}
