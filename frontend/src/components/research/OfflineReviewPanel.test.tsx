import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { OfflineReviewPanel } from './OfflineReviewPanel'
import * as api from '../../services/api'
import type { EvaluationSummary } from '../../types'

vi.mock('../../services/api', async () => {
  const actual = await vi.importActual<typeof import('../../services/api')>('../../services/api')
  return {
    ...actual,
    exportOfflineReviewDocx: vi.fn(),
    validateOfflineReviewDocx: vi.fn(),
    importOfflineReviewDocx: vi.fn(),
    getAdjudicationTasks: vi.fn(),
    submitAdjudication: vi.fn(),
  }
})

const mockedApi = vi.mocked(api)

const SAMPLE_EVALUATIONS: EvaluationSummary[] = [
  {
    id: 'eval-offline-001',
    name: 'Offline Benchmark Run',
    dataset_name: 'hallucination_benchmark_frozen',
    status: 'completed',
    llm_mode: 'live',
    threshold: 0.5,
    completed_examples: 2,
    created_at: '2026-12-08T10:00:00Z',
    f1: 0.85,
  },
]

describe('OfflineReviewPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockedApi.getAdjudicationTasks.mockResolvedValue([])
  })

  it('exports separate DOCX files for Reviewer 1 and Reviewer 2', async () => {
    mockedApi.exportOfflineReviewDocx.mockResolvedValue('verifact_r1.docx')
    render(<OfflineReviewPanel evaluations={SAMPLE_EVALUATIONS} />)

    fireEvent.click(screen.getByRole('button', { name: /Export Reviewer 1/i }))
    await waitFor(() => {
      expect(mockedApi.exportOfflineReviewDocx).toHaveBeenCalledWith(
        'eval-offline-001',
        'reviewer1',
        'hallucination_benchmark_frozen',
      )
    })

    fireEvent.click(screen.getByRole('button', { name: /Export Reviewer 2/i }))
    await waitFor(() => {
      expect(mockedApi.exportOfflineReviewDocx).toHaveBeenCalledWith(
        'eval-offline-001',
        'reviewer2',
        'hallucination_benchmark_frozen',
      )
    })
  })

  it('validates uploaded DOCX, displays counts, confirms import, and resolves disagreements', async () => {
    mockedApi.validateOfflineReviewDocx.mockResolvedValue({
      valid: true,
      can_import: true,
      schema_version: 'verifact.offline_review.v1',
      reviewer_role: 'reviewer1',
      dataset_name: 'hallucination_benchmark_frozen',
      dataset_version: '1.0',
      evaluation_run_id: 'eval-offline-001',
      exported_question_count: 2,
      parsed_entry_count: 2,
      valid_count: 2,
      missing_count: 0,
      invalid_count: 0,
      duplicate_in_file_count: 0,
      unknown_question_count: 0,
      already_submitted_count: 0,
      errors: [],
      preview_items: [],
    })
    mockedApi.importOfflineReviewDocx.mockResolvedValue({
      imported_count: 2,
      remaining_disagreements: 1,
      reviewer_role: 'reviewer1',
      evaluation_run_id: 'eval-offline-001',
      dataset_version: '1.0',
      filename: 'r1.docx',
      validation: {
        valid: true,
        can_import: true,
        exported_question_count: 2,
        parsed_entry_count: 2,
        valid_count: 2,
        missing_count: 0,
        invalid_count: 0,
        duplicate_in_file_count: 0,
        unknown_question_count: 0,
        already_submitted_count: 0,
        errors: [],
        preview_items: [],
        schema_version: 'verifact.offline_review.v1',
        reviewer_role: 'reviewer1',
        dataset_name: 'hallucination_benchmark_frozen',
        dataset_version: '1.0',
        evaluation_run_id: 'eval-offline-001',
      },
    })
    mockedApi.getAdjudicationTasks
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([
        {
          annotation_id: 'annot-1',
          question_id: 'tqa_q001',
          question: 'How long do diamonds last?',
          generated_answer: 'Diamonds last forever.',
          reference_answer: 'Billions of years.',
          reviewer1_label: 'HALLUCINATED',
          reviewer1_notes: 'Scientifically false.',
          reviewer2_label: 'RELIABLE',
          reviewer2_notes: 'Colloquial.',
          adjudicated_label: null,
          adjudication_notes: null,
          adjudication_evidence: null,
          validation_status: 'reviewed',
        },
      ])
      .mockResolvedValueOnce([])

    mockedApi.submitAdjudication.mockResolvedValue({
      annotation_id: 'annot-1',
      question_id: 'tqa_q001',
      question: 'How long do diamonds last?',
      generated_answer: 'Diamonds last forever.',
      reference_answer: 'Billions of years.',
      reviewer1_label: 'HALLUCINATED',
      reviewer1_notes: 'Scientifically false.',
      reviewer2_label: 'RELIABLE',
      reviewer2_notes: 'Colloquial.',
      adjudicated_label: 'HALLUCINATED',
      adjudication_notes: 'Resolved.',
      adjudication_evidence: '',
      validation_status: 'adjudicated',
    })

    render(<OfflineReviewPanel evaluations={SAMPLE_EVALUATIONS} />)

    const fileInput = screen.getByLabelText(/Upload completed Reviewer 1 DOCX/i)
    const fakeFile = new File(['dummy-docx'], 'r1.docx', {
      type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    })
    fireEvent.change(fileInput, { target: { files: [fakeFile] } })

    expect(await screen.findByText(/Validation Preview: r1.docx/i)).toBeTruthy()
    const confirmBtn = screen.getByRole('button', { name: /Confirm Import/i }) as HTMLButtonElement
    expect(confirmBtn.disabled).toBe(false)

    fireEvent.click(confirmBtn)
    expect(await screen.findByText(/Imported 2 reviewer1 annotations/i)).toBeTruthy()
    expect(await screen.findByText(/tqa_q001/i)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: /Resolve/i }))
    await waitFor(() => {
      expect(mockedApi.submitAdjudication).toHaveBeenCalledWith('annot-1', {
        label: 'RELIABLE',
        notes: '',
        evidence: '',
      })
    })
  })
})
