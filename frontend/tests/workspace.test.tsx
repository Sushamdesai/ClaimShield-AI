import { describe, it, expect, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ActivityChart, Overview, Register } from '../src/Dashboard'
import { App } from '../src/App'
import { Network } from '../src/Network'
import { KnowledgeGraph } from '../src/KnowledgeGraph'
import { Case, Intake } from '../src/Case'
import { request, setSession, type Session } from '../src/api'
import type { ReactNode } from 'react'
import { Routes, Route } from 'react-router-dom'
const user = {
  id: 'U1',
  email: 'judge@example.test',
  name: 'Demo Judge',
  role: 'manager',
  demo: true,
} as const
const session: Session = { user, access_token: 'token' }
const claim = {
  id: 'CS-1001',
  claimant: 'Maya Patel',
  incident_type: 'collision',
  amount: 1230,
  level: 'Low',
  score: 10,
  status: 'submitted',
  created_at: '2025-01-01T12:00:00',
  location: 'CA',
  description: 'Parked car',
  history: [],
  notes: [],
  evidence: [],
  analysis: null,
}
const dashboard = {
  activity: [{ date: '2025-01-01', submitted: 1, closed: 0 }],
  total_claims: 1,
  closed_claims: 0,
  open_claims: 1,
  fraud_alerts: 0,
  investigation_queue: 0,
  risk_levels: { Low: 1, Medium: 0, High: 0, Critical: 0 },
  unknown: 0,
}
function mount(el: ReactNode, path = '/') {
  return render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <MemoryRouter initialEntries={[path]}>{el}</MemoryRouter>
    </QueryClientProvider>,
  )
}
function respond(fn: (url: string, init?: RequestInit) => unknown) {
  const mock = vi.fn(
    async (path: string, init?: RequestInit) =>
      new Response(JSON.stringify(fn(path, init)), {
        headers: { 'Content-Type': 'application/json', 'X-Total-Count': '1' },
      }),
  )
  vi.stubGlobal('fetch', mock)
  return mock
}
describe('Claims workspace', () => {
  it('enters the demo and renders server portfolio counts', async () => {
    const fetcher = respond((url) =>
      url.endsWith('/auth/demo') ? session : url.includes('/dashboard') ? dashboard : [claim],
    )
    mount(<App />)
    await userEvent.click(screen.getByRole('button', { name: /Demo Mode/ }))
    expect(await screen.findByRole('heading', { name: 'Operations overview' })).toBeVisible()
    expect(await screen.findByRole('link', { name: 'CS-1001' })).toBeVisible()
    expect(fetcher).toHaveBeenCalledWith(
      '/api/auth/demo',
      expect.objectContaining({ method: 'POST' }),
    )
  })
  it('shows an authentication error from the API', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify({ detail: 'Demo disabled' }), { status: 403 })),
    )
    mount(<App />)
    await userEvent.click(screen.getByRole('button', { name: /Demo Mode/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Demo disabled')
  })
  it('filters the register using request query parameters', async () => {
    const fetcher = respond(() => [claim])
    mount(<Register staff />)
    await screen.findByRole('link', { name: 'CS-1001' })
    await userEvent.selectOptions(screen.getByLabelText('Risk level'), 'High')
    expect(fetcher.mock.calls.some(([url]) => url.includes('level=High'))).toBe(true)
  })
  it('uses the claim title as the registry label', async () => {
    const titledClaim = { ...claim, id: 'a1b2c3d4', claim_title: 'Kitchen water damage' }
    respond(() => [titledClaim])
    mount(<Register staff />)
    expect(await screen.findByRole('link', { name: 'Kitchen water damage' })).toBeVisible()
  })
  it('confirms and deletes a claim from the register', async () => {
    let rows = [claim]
    const fetcher = respond((_, init) => {
      if (init?.method === 'DELETE') {
        rows = []
        return null
      }
      return rows
    })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    mount(<Register staff />)
    await screen.findByRole('link', { name: 'CS-1001' })
    await userEvent.click(screen.getByRole('button', { name: 'Delete claim CS-1001' }))
    await waitFor(() =>
      expect(fetcher).toHaveBeenCalledWith(
        '/api/claims/CS-1001',
        expect.objectContaining({ method: 'DELETE' }),
      ),
    )
    expect(await screen.findByText('No matching claims.')).toBeVisible()
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('evidence, notes, analysis, and history'))
    confirm.mockRestore()
  })
  it('preserves the video MIME type when sending a binary upload', async () => {
    const fetcher = vi.fn(
      async (_input: RequestInfo | URL, _init?: RequestInit) =>
        new Response('{}', { status: 201 }),
    )
    vi.stubGlobal('fetch', fetcher)
    const video = new File(['video bytes'], 'incident.mp4', { type: 'video/mp4' })
    await request('/claims/CS-1001/video?filename=incident.mp4', {
      method: 'POST',
      headers: { 'Content-Type': video.type },
      body: video,
    })
    const init = fetcher.mock.calls[0][1]
    expect(new Headers(init?.headers).get('Content-Type')).toBe('video/mp4')
    expect(init?.body).toBe(video)
  })
  it('omits investigation information for a customer', async () => {
    respond((u) => (u.includes('dashboard') ? dashboard : [claim]))
    mount(<Overview staff={false} />)
    await screen.findByRole('link', { name: 'CS-1001' })
    expect(screen.queryByText('Risk distribution')).not.toBeInTheDocument()
    expect(screen.queryByText('Fraud alerts')).not.toBeInTheDocument()
  })
  it('changes the activity period', async () => {
    const days = Array.from({ length: 12 }, (_, i) => ({
      date: '2025-01-' + String(i + 1).padStart(2, '0'),
      submitted: i,
      closed: 1,
    }))
    mount(<ActivityChart values={days} />)
    await userEvent.selectOptions(screen.getByLabelText('Activity period'), '7')
    expect(screen.queryByText('Jan 1')).not.toBeInTheDocument()
    expect(screen.getByText('Jan 6')).toBeVisible()
  })
  it('selects connected graph entities', async () => {
    respond(() => ({
      nodes: [
        { id: '1', label: 'CS-1001', type: 'Claim' },
        { id: '2', label: 'Maya Patel', type: 'Customer' },
      ],
      edges: [{ source: '1', target: '2', label: 'CLAIMANT' }],
    }))
    mount(<Network id="CS-1001" />)
    await userEvent.click(await screen.findByRole('button', { name: 'Focus Maya Patel' }))
    expect(screen.getByRole('heading', { name: 'Maya Patel' })).toBeVisible()
  })
  it('loads a local fraud-ring graph and links claim nodes to their files', async () => {
    const ring = {
      id: 'ring-123',
      member_count: 2,
      claim_count: 2,
      total_exposure: 8000,
      avg_fraud_score: 80,
      severity: 'High',
      customers: [{ id: 'C1', name: 'Maya Patel' }],
      claims: ['CS-1001', 'CS-1002'],
      shared_indicators: [{ type: 'phone', value: '+1 202 555 0100' }],
      related_repair_shops: [],
    }
    const fetcher = respond((url) =>
      url.endsWith('/graph/rings')
        ? [ring]
        : url.endsWith('/graph/ring/ring-123')
          ? {
              engine: 'sqlite',
              stats: {
                claim_count: 2,
                displayed_claim_count: 2,
                customer_count: 2,
                node_count: 2,
                edge_count: 1,
                ring_count: 1,
              },
              nodes: [
                { id: 'CS-1001', label: 'CS-1001', type: 'Claim', metadata: { amount: 4000 } },
                { id: 'C1', label: 'Maya Patel', type: 'Customer' },
              ],
              edges: [{ source: 'C1', target: 'CS-1001', label: 'FILED_CLAIM' }],
              fraud_rings: [ring],
            }
          : [],
    )
    mount(<KnowledgeGraph />)
    expect(await screen.findByText('ring-123')).toBeVisible()
    await screen.findByRole('heading', { name: 'Ring relationship map' })
    await userEvent.click(await screen.findByRole('button', { name: 'Inspect Claim CS-1001' }))
    expect(screen.getByRole('link', { name: 'Open claim file' })).toHaveAttribute(
      'href',
      '/claims/CS-1001',
    )
    expect(fetcher.mock.calls.some(([url]) => url.endsWith('/graph/ring/ring-123'))).toBe(true)
  })
  it('preserves selected-claim graph deep links', async () => {
    setSession(session)
    respond((url) =>
      url.endsWith('/claims/CS-1001/graph')
        ? {
            nodes: [
              { id: 'CS-1001', label: 'CS-1001', type: 'Claim' },
              { id: 'C1', label: 'Maya Patel', type: 'Customer' },
            ],
            edges: [{ source: 'C1', target: 'CS-1001', label: 'FILED_CLAIM' }],
          }
        : url.includes('/claims?')
          ? [claim]
          : claim,
    )
    mount(<App />, '/network?claim=CS-1001')
    expect(await screen.findByRole('heading', { name: 'Relationship explorer' })).toBeVisible()
  })
  it('preserves the source narrative and writes a real investigation note', async () => {
    const fetcher = respond((url) => (url.endsWith('/investigators') ? [] : claim))
    mount(
      <Routes>
        <Route path="/claims/:id" element={<Case user={user} />} />
      </Routes>,
      '/claims/CS-1001',
    )
    await screen.findByText('Parked car')
    await userEvent.click(screen.getByRole('button', { name: 'Investigation' }))
    await userEvent.type(
      screen.getByRole('textbox', { name: /Investigation note/ }),
      'Checked evidence',
    )
    await userEvent.click(screen.getByRole('button', { name: 'Save note' }))
    expect(fetcher).toHaveBeenCalledWith(
      '/api/claims/CS-1001/notes',
      expect.objectContaining({ body: JSON.stringify({ body: 'Checked evidence' }) }),
    )
  })
  it('opens the immutable report associated with a specific timeline event', async () => {
    const record = {
      id: 'evt-42',
      report_id: 'evt-42',
      created_at: '2025-01-02T10:50:00',
      actor: 'Demo Manager',
      action: 'analysis_complete',
      detail: 'Review completed.',
    }
    const report = {
      score: 37,
      level: 'Medium',
      recommendation: 'Manual Review',
      summary: 'Evidence as of January 2.',
      signals: ['Estimate discrepancy'],
      agents: [
        {
          name: 'Fraud agent',
          reasoning: 'The two recorded estimates differ.',
          confidence: 0.8,
          evidence: ['Original estimate'],
          recommendation: 'Verify costs.',
        },
      ],
    }
    const fetcher = respond((url) =>
      url.endsWith('/reports/evt-42') ? report : { ...claim, history: [record] },
    )
    mount(
      <Routes>
        <Route path="/claims/:id" element={<Case user={user} />} />
      </Routes>,
      '/claims/CS-1001?tab=timeline',
    )
    await userEvent.click(await screen.findByRole('button', { name: 'View saved analysis' }))
    expect(await screen.findByText('Evidence as of January 2.')).toBeVisible()
    expect(screen.getByRole('dialog')).toHaveTextContent('37 / 100')
    await userEvent.click(screen.getByText('Fraud agent'))
    expect(screen.getByText('Original estimate')).toBeVisible()
    expect(fetcher).toHaveBeenCalledWith('/api/copilot/CS-1001/reports/evt-42', expect.anything())
    await userEvent.click(screen.getByRole('button', { name: 'Close' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })
  it('shows connected agent states and live activity until analysis returns', async () => {
    let finishAnalysis!: (response: Response) => void
    const detail = { ...claim, evidence: [], history: [], notes: [], analysis: null }
    const fetcher = vi.fn(async (url: string) => {
      if (url.endsWith('/analyze'))
        return new Promise<Response>((resolve) => {
          finishAnalysis = resolve
        })
      if (url.endsWith('/analysis-progress'))
        return new Response(
          JSON.stringify({
            status: 'running',
            current_agent: 'Evidence Analysis Agent',
            completed_agents: ['Claim Intake Agent'],
            events: [
              {
                id: 'event-1',
                created_at: '2025-01-01T12:00:00Z',
                agent: 'Claim Intake Agent',
                state: 'completed',
                message: 'Claim Intake Agent completed.',
              },
              {
                id: 'event-2',
                created_at: '2025-01-01T12:00:01Z',
                agent: 'Evidence Analysis Agent',
                state: 'started',
                message: 'Evidence Analysis Agent started.',
              },
            ],
          }),
          { headers: { 'Content-Type': 'application/json' } },
        )
      return new Response(JSON.stringify(detail), {
        headers: { 'Content-Type': 'application/json' },
      })
    })
    vi.stubGlobal('fetch', fetcher)
    mount(
      <Routes>
        <Route path="/claims/:id" element={<Case user={user} />} />
      </Routes>,
      '/claims/CS-1001',
    )
    await userEvent.click(await screen.findByRole('button', { name: 'Run analysis' }))
    expect(await screen.findByRole('heading', { name: 'Nine-agent analysis is running' })).toBeVisible()
    expect(screen.getByText('Voice Analysis')).toBeVisible()
    expect(screen.getByText('Evidence Analysis Agent is working on this claim.')).toBeVisible()
    expect(screen.getByText('Evidence Analysis Agent started.')).toBeVisible()
    expect(screen.getByText('LIVE')).toBeVisible()
    expect(fetcher).toHaveBeenCalledWith(
      '/api/claims/CS-1001/analysis-progress',
      expect.anything(),
    )
    finishAnalysis(
      new Response(JSON.stringify({ status: 'complete' }), {
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    expect(await screen.findByText('Analysis complete. The claim file has been updated.')).toBeVisible()
  })
  it('shows image thumbnails and a user-triggered audio preview in the evidence library', async () => {
    setSession(session)
    const detail = {
      ...claim,
      evidence: [
        { id: 'photo-1', name: 'damage.jpg', mime: 'image/jpeg', size: 1024 },
        { id: 'voice-1', name: 'statement.wav', mime: 'audio/wav', size: 2048 },
      ],
      history: [],
      notes: [],
      analysis: null,
    }
    const fetcher = vi.fn(async (url: string) => {
      if (url.endsWith('/evidence/photo-1/preview'))
        return new Response(new Blob(['thumbnail']), { headers: { 'Content-Type': 'image/jpeg' } })
      if (url.endsWith('/evidence/voice-1/content'))
        return new Response(new Blob(['audio']), { headers: { 'Content-Type': 'audio/wav' } })
      return new Response(JSON.stringify(detail), {
        headers: { 'Content-Type': 'application/json' },
      })
    })
    vi.stubGlobal('fetch', fetcher)
    vi.stubGlobal('URL', {
      createObjectURL: vi.fn((blob: Blob) => 'blob:' + blob.size),
      revokeObjectURL: vi.fn(),
    })
    const { container } = mount(
      <Routes>
        <Route path="/claims/:id" element={<Case user={user} />} />
      </Routes>,
      '/claims/CS-1001?tab=evidence',
    )
    await screen.findByText('damage.jpg')
    await waitFor(() =>
      expect(container.querySelector('.evidence-card-preview img')?.getAttribute('src')).toMatch(
        /^blob:/,
      ),
    )
    await userEvent.click(screen.getByRole('button', { name: 'Play recording' }))
    expect(await screen.findByLabelText('Preview statement.wav')).toBeInTheDocument()
    expect(fetcher.mock.calls.some(([url]) => url.endsWith('/evidence/photo-1/preview'))).toBe(true)
  })
  it('reviews the concierge draft, preserves staff contact fields, and posts only after confirmation', async () => {
    const draft = {
      claimant: 'Maya Patel',
      incident_type: 'Collision',
      location: 'Denver',
      amount: 1800,
      description: 'The parked car was struck.',
      injury: false,
    }
    const fetcher = respond((url, init) => {
      if (url === '/api/claims') return claim
      const body = JSON.parse(String(init?.body))
      if (!body.field)
        return {
          draft: { description: draft.description },
          question: 'Where did the incident occur?',
          field: 'location',
          ready: false,
          explanation: [
            {
              field: 'description',
              evidence: draft.description,
              reasoning: 'Driver statement',
              confidence: 0.9,
              recommendation: 'Verify at review.',
            },
          ],
        }
      return { draft, question: 'Please review your draft.', ready: true, field: null }
    })
    mount(<Intake user={user} />)
    await userEvent.type(
      screen.getByLabelText('Registered customer email (optional)'),
      'maya@example.test',
    )
    await userEvent.click(screen.getByRole('button', { name: 'Guided intake' }))
    await userEvent.type(
      screen.getByRole('textbox', { name: /Describe the incident/ }),
      draft.description,
    )
    await userEvent.click(screen.getByRole('button', { name: 'Send answer' }))
    await screen.findByText('Where did the incident occur?')
    await userEvent.click(screen.getByText('How this draft was filled'))
    expect(screen.getByText(/90% confidence/)).toBeVisible()
    await userEvent.type(screen.getByRole('textbox', { name: /Your answer/ }), 'Denver')
    await userEvent.click(screen.getByRole('button', { name: 'Send answer' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Review claim details' }))
    await userEvent.type(screen.getByRole('textbox', { name: 'Claim name' }), 'Maya collision')
    expect(screen.getByLabelText('Registered customer email (optional)')).toHaveValue(
      'maya@example.test',
    )
    expect(screen.getByRole('textbox', { name: /Incident location/ })).toHaveValue('Denver')
    expect(fetcher.mock.calls.every(([url]) => url === '/api/claims/intake/turn')).toBe(true)
    const amt = screen.getByRole('spinbutton', { name: /Claim amount/ })
    await userEvent.clear(amt)
    await userEvent.type(amt, '1750')
    await userEvent.click(screen.getByRole('button', { name: 'Confirm and create claim' }))
    const write = fetcher.mock.calls.find(([url]) => url === '/api/claims')
    expect(JSON.parse(String(write?.[1]?.body))).toMatchObject({
      ...draft,
      claim_title: 'Maya collision',
      amount: 1750,
      customer_email: 'maya@example.test',
    })
  })
  it('keeps a failed concierge answer available for retry', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(JSON.stringify({ detail: 'Service unavailable' }), { status: 503 }),
      ),
    )
    mount(<Intake user={{ ...user, role: 'customer' }} />)
    await userEvent.click(screen.getByRole('button', { name: 'Guided intake' }))
    const field = screen.getByRole('textbox', { name: /Describe the incident/ })
    await userEvent.type(field, 'My parked car has a dent.')
    await userEvent.click(screen.getByRole('button', { name: 'Send answer' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Service unavailable')
    expect(field).toHaveValue('My parked car has a dent.')
    expect(screen.getByRole('button', { name: 'Send answer' })).toBeEnabled()
  })
  it('clears expired sessions and reports the server reason', async () => {
    setSession(session)
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify({ detail: 'Expired' }), { status: 401 })),
    )
    await expect(request('/claims')).rejects.toThrow('Expired')
    expect(sessionStorage.length).toBe(0)
  })
})
