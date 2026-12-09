import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { EvaluationsPage } from './EvaluationsPage'
import { HistoryPage } from './HistoryPage'

const sampleEvaluations = {
  items: [
    {
      id: '12345678-aaaa-bbbb-cccc-1234567890ab',
      name: 'Formal Benchmark Run',
      dataset_name: 'hallucination_benchmark_frozen',
      status: 'completed',
      llm_mode: 'mock',
      threshold: 0.5,
      completed_examples: 100,
      created_at: '2026-12-08T10:00:00Z',
      f1: 0.875,
    },
  ],
}

const sampleArchive = {
  schema_version: '1.0',
  experiment_metadata: {
    evaluation_run_id: '12345678-aaaa-bbbb-cccc-1234567890ab',
    dataset_name: 'hallucination_benchmark_frozen',
  },
  records: [{ question_id: 'q1', metaqa: { score: 0.1 } }],
  incremental_checkpoints: [{ question_id: 'q1', status: 'completed' }],
  stage_traces: [{ question_id: 'q1', stage: 'gemma_generation', trace_key: 'answer' }],
}

describe('EvaluationsPage JSON Archive Export', () => {
  const originalCreateObjectURL = URL.createObjectURL
  const originalRevokeObjectURL = URL.revokeObjectURL
  let clickedDownloads: Array<{ href: string; download: string }> = []
  let capturedBlobs: Blob[] = []

  beforeEach(() => {
    clickedDownloads = []
    capturedBlobs = []

    URL.createObjectURL = vi.fn((obj: Blob | MediaSource) => {
      if (obj instanceof Blob) capturedBlobs.push(obj)
      return 'blob:mock-archive-url'
    })
    URL.revokeObjectURL = vi.fn()

    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      clickedDownloads.push({ href: this.href, download: this.download })
    })
  })

  afterEach(() => {
    URL.createObjectURL = originalCreateObjectURL
    URL.revokeObjectURL = originalRevokeObjectURL
    vi.restoreAllMocks()
  })

  it('renders research evaluations and downloads exact backend JSON archive with filename', async () => {
    const archiveText = JSON.stringify(sampleArchive)
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/api/evaluations')) {
        return new Response(JSON.stringify(sampleEvaluations), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      }
      if (url.endsWith('/api/evaluations/12345678-aaaa-bbbb-cccc-1234567890ab/export/json')) {
        return new Response(archiveText, {
          status: 200,
          headers: {
            'Content-Type': 'application/json',
            'Content-Disposition':
              'attachment; filename="verifact-evaluation-hallucination_benchmark_frozen-12345678-archive.json"',
          },
        })
      }
      throw new Error(`Unexpected fetch: ${url}`)
    })
    vi.stubGlobal('fetch', fetchMock)

    render(
      <MemoryRouter>
        <EvaluationsPage />
      </MemoryRouter>,
    )

    const exportBtn = await screen.findByRole('button', { name: /export json archive/i })
    expect(exportBtn).toBeTruthy()
    expect(screen.getByText('Formal Benchmark Run')).toBeTruthy()

    fireEvent.click(exportBtn)

    await waitFor(() => {
      expect(screen.getByRole('status').textContent).toContain(
        'Downloaded verifact-evaluation-hallucination_benchmark_frozen-12345678-archive.json.',
      )
    })

    expect(clickedDownloads).toEqual([
      {
        href: 'blob:mock-archive-url',
        download: 'verifact-evaluation-hallucination_benchmark_frozen-12345678-archive.json',
      },
    ])
    expect(capturedBlobs).toHaveLength(1)
    const downloadedText = await capturedBlobs[0].text()
    expect(downloadedText).toBe(archiveText)
  })

  it('prevents duplicate clicks while export is in flight', async () => {
    let resolveExport!: (res: Response) => void
    const exportPromise = new Promise<Response>((resolve) => {
      resolveExport = resolve
    })

    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/api/evaluations')) {
        return Promise.resolve(
          new Response(JSON.stringify(sampleEvaluations), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          }),
        )
      }
      if (url.endsWith('/export/json')) {
        return exportPromise
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`))
    })
    vi.stubGlobal('fetch', fetchMock)

    render(
      <MemoryRouter>
        <EvaluationsPage />
      </MemoryRouter>,
    )

    const exportBtn = await screen.findByRole('button', { name: /export json archive/i })
    fireEvent.click(exportBtn)

    const exportingBtn = await screen.findByRole('button', { name: /exporting/i })
    expect((exportingBtn as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(exportingBtn)

    const exportCalls = fetchMock.mock.calls.filter(([u]) => String(u).endsWith('/export/json'))
    expect(exportCalls).toHaveLength(1)

    resolveExport(
      new Response(JSON.stringify(sampleArchive), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )

    await waitFor(() => {
      expect(screen.getByRole('status').textContent).toContain(
        'verifact-evaluation-hallucination_benchmark_frozen-12345678-archive.json',
      )
    })
  })

  it('handles HTTP authorization error cleanly without exposing entered token', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/api/evaluations')) {
        return new Response(JSON.stringify(sampleEvaluations), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      }
      if (url.endsWith('/export/json')) {
        return new Response(
          JSON.stringify({
            detail: 'Adjudicator authorization required to export unblinded evaluation results.',
          }),
          { status: 401, headers: { 'Content-Type': 'application/json' } },
        )
      }
      throw new Error(`Unexpected fetch: ${url}`)
    })
    vi.stubGlobal('fetch', fetchMock)

    render(
      <MemoryRouter>
        <EvaluationsPage />
      </MemoryRouter>,
    )

    const tokenToggle = await screen.findByRole('button', { name: /adjudicator token/i })
    fireEvent.click(tokenToggle)
    const tokenInput = screen.getByLabelText(/adjudicator bearer token/i)
    expect(tokenInput.getAttribute('type')).toBe('password')
    fireEvent.change(tokenInput, { target: { value: 'super-secret-adj-token' } })

    const exportBtn = screen.getByRole('button', { name: /export json archive/i })
    fireEvent.click(exportBtn)

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain(
      'Adjudicator authorization required to export unblinded evaluation results.',
    )
    expect(alert.textContent).not.toContain('super-secret-adj-token')
  })

  it('does not add research archive export controls to ordinary website HistoryPage', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.includes('/api/runs')) {
        return new Response(
          JSON.stringify({
            items: [
              {
                id: 'run-1',
                run_id: 'run-1',
                question: 'What is the boiling point of water?',
                verdict: 'RELIABLE',
                score: 0.0,
                hallucination_score: 0.0,
                created_at: '2026-12-08T10:00:00Z',
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        )
      }
      throw new Error(`Unexpected fetch: ${url}`)
    })
    vi.stubGlobal('fetch', fetchMock)

    render(
      <MemoryRouter>
        <HistoryPage />
      </MemoryRouter>,
    )

    await screen.findAllByText('What is the boiling point of water?')
    expect(screen.queryByRole('button', { name: /export json archive/i })).toBeNull()
  })
})
