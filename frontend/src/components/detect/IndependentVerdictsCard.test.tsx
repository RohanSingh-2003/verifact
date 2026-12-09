import { render, screen, fireEvent } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { IndependentVerdictsCard } from './IndependentVerdictsCard'

describe('IndependentVerdictsCard quorum and diagnostics', () => {
  it('displays Insufficient Quorum badge instead of Consensus Incorrect when quorum is not met', () => {
    render(
      <IndependentVerdictsCard
        verdicts={[
          {
            modelId: 'glm',
            modelName: 'GLM-4.7-Flash',
            provider: 'OpenRouter (Z.ai)',
            verdict: 'FAILED',
            status: 'failed',
            error: 'API Error: OpenRouter returned an empty completion (finish_reason=length).',
            finishReason: 'length',
            failureCategory: 'token_exhaustion',
            promptTokens: 636,
            completionTokens: 800,
            rawCompletionAvailable: false,
            contributedToConsensus: false,
          },
          {
            modelId: 'phi',
            modelName: 'Phi-4',
            provider: 'OpenRouter (Microsoft)',
            verdict: 'Incorrect',
            reasoning: 'Flagged factual contradiction.',
            status: 'completed',
            finishReason: 'stop',
            promptTokens: 508,
            completionTokens: 118,
            rawCompletionAvailable: true,
            contributedToConsensus: true,
          },
        ]}
        summary={{
          totalVerifiers: 2,
          completedVerifiers: 1,
          requiredQuorum: 2,
          correctCount: 0,
          incorrectCount: 1,
          uncertainCount: 0,
          failedCount: 1,
          agreementState: 'INSUFFICIENT_QUORUM',
          summaryText: 'Insufficient quorum: only 1 verifier(s) completed successfully (2 required for consensus).',
          disagreementsDetected: false,
          contradictoryClaims: ['Claim A'],
        }}
      />,
    )

    expect(screen.getByText('Insufficient Quorum')).toBeTruthy()
    expect(screen.queryByText('Consensus Incorrect')).toBeNull()

    // Expand GLM card to inspect failure diagnostics
    fireEvent.click(screen.getByText('GLM-4.7-Flash'))
    expect(screen.getByText('Finish: length')).toBeTruthy()
    expect(screen.getByText('Category: token_exhaustion')).toBeTruthy()
    expect(screen.getByText('Tokens: 636 in / 800 out')).toBeTruthy()
    expect(screen.getByText('Consensus: No')).toBeTruthy()
  })

  it('renders pending independent verification state honestly without failing badges', () => {
    render(
      <IndependentVerdictsCard
        verdicts={[
          {
            modelId: 'glm',
            modelName: 'GLM-4.7-Flash',
            provider: 'OpenRouter (Z.ai)',
            verdict: 'PENDING',
            reasoning: '',
            status: 'pending',
          },
        ]}
        summary={{
          totalVerifiers: 4,
          completedVerifiers: 3,
          requiredQuorum: 2,
          correctCount: 3,
          incorrectCount: 0,
          uncertainCount: 0,
          failedCount: 0,
          agreementState: 'PENDING',
          summaryText: 'Multi-model verifications are in progress...',
          disagreementsDetected: false,
          contradictoryClaims: [],
        }}
      />,
    )

    expect(screen.getByText('Verifying…')).toBeTruthy()
    expect(screen.getByText('Multi-model verifications are in progress...')).toBeTruthy()
    expect(screen.getByText('Evaluating…')).toBeTruthy()
    expect(screen.queryByText('Agreement')).toBeNull()
  })
})
