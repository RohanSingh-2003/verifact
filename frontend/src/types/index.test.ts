import { describe, expect, it } from 'vitest'
import { analysisStillRunning, OverallStatus, RunStatus, WebEvidenceStatus } from './index'

describe('analysisStillRunning', () => {
  it('continues polling while independent verification is still pending even if MetaQA and Web Evidence are completed', () => {
    expect(
      analysisStillRunning({
        status: RunStatus.Completed,
        overallStatus: OverallStatus.Running,
        webEvidence: { status: WebEvidenceStatus.Completed },
        aiVerdicts: [
          { status: 'completed', verdict: 'Correct' },
          { status: 'pending', verdict: 'PENDING' },
        ],
      }),
    ).toBe(true)
  })

  it('continues polling when aiVerdicts contains pending items even without overallStatus', () => {
    expect(
      analysisStillRunning({
        status: RunStatus.Completed,
        webEvidence: { status: WebEvidenceStatus.Completed },
        aiVerdicts: [{ status: 'pending', verdict: 'PENDING' }],
      }),
    ).toBe(true)
  })

  it('stops polling only when MetaQA, Web Evidence, and all independent verdicts are terminal', () => {
    expect(
      analysisStillRunning({
        status: RunStatus.Completed,
        overallStatus: OverallStatus.Completed,
        webEvidence: { status: WebEvidenceStatus.Completed },
        aiVerdicts: [
          { status: 'completed', verdict: 'Correct' },
          { status: 'failed', verdict: 'FAILED' },
        ],
      }),
    ).toBe(false)
  })
})
