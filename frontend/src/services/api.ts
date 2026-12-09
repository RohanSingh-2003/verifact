import type {
  AdjudicationTaskOut,
  AnalysisResult,
  AnalysisStage,
  AnnotationLabel,
  AppSettings,
  EvaluationDetail,
  EvaluationSummary,
  HistoryRun,
  OfflineReviewImportOut,
  OfflineReviewValidationOut,
  RunStatus,
  SystemHealth,
  AnswerModelOption,
} from '../types'
import { AnalysisStage as Stage, RunStatus as RunStatusValue, analysisStillRunning, isAnalysisFailureStatus } from '../types'
import { mapDetectResponse, mapRunSummary } from './mappers'
import type { DetectApiResponse, RunListResponse } from './mappers'

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, '') ?? ''
const POLL_INTERVAL_MS = 1200
const POLL_TIMEOUT_MS = 15 * 60 * 1000

export interface DetectRunOptions {
  answerModel?: string
  onStage?: (stage: AnalysisStage) => void
  onPartialResult?: (result: AnalysisResult) => void
}

function sleep(ms: number) {
  return new Promise((resolve) => window.setTimeout(resolve, ms))
}

function statusToStage(status: RunStatus): AnalysisStage {
  if (status === RunStatusValue.AnswerReady) return Stage.AnswerReady
  if (status === RunStatusValue.GeneratingMutations) return Stage.GeneratingMutations
  if (status === RunStatusValue.MutationsReady) return Stage.VerifyingMutations
  if (status === RunStatusValue.VerifyingMutations) return Stage.VerifyingMutations
  if (status === RunStatusValue.CalculatingScore) return Stage.CalculatingScore
  if (isAnalysisFailureStatus(status)) return Stage.AnalysisFailed
  if (status === RunStatusValue.Completed) return Stage.Complete
  return Stage.GeneratingMutations
}

async function readApiError(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json()
    if (body && typeof body === 'object' && 'detail' in body) {
      const detail = (body as { detail: unknown }).detail
      if (typeof detail === 'string') return detail
      if (Array.isArray(detail) && detail[0] && typeof detail[0] === 'object' && 'msg' in detail[0]) {
        return String((detail[0] as { msg: string }).msg)
      }
    }
  } catch {
    // Fall through to status text.
  }
  if (response.status === 404) return 'The requested record was not found.'
  if (response.status === 502 || response.status === 504) {
    return 'The language model request failed. Check the backend configuration and try again.'
  }
  return `Request failed (${response.status}).`
}

async function apiFetch(path: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
  })
  if (!response.ok) {
    throw new Error(await readApiError(response))
  }
  return response
}

export async function detectRun(
  question: string,
  options: DetectRunOptions = {},
): Promise<AnalysisResult> {
  const trimmed = question.trim()
  if (!trimmed) {
    throw new Error('Enter a factual question before running analysis.')
  }

  options.onStage?.(Stage.GeneratingAnswer)
  const started = Date.now()
  const response = await apiFetch('/api/detect', {
    method: 'POST',
    body: JSON.stringify({
      question: trimmed,
      answer_model: 'gemma',
    }),
  })
  const payload = (await response.json()) as DetectApiResponse
  let result = mapDetectResponse(payload, Date.now() - started)
  options.onPartialResult?.(result)
  options.onStage?.(statusToStage(result.status))

  if (!analysisStillRunning(result)) {
    return result
  }

  const deadline = Date.now() + POLL_TIMEOUT_MS
  while (Date.now() < deadline) {
    await sleep(POLL_INTERVAL_MS)
    const polled = await getRun(result.id)
    if (!polled) {
      throw new Error('The analysis run could not be found while waiting for MetaQA results.')
    }
    result = {
      ...polled,
      responseTimeMs: result.responseTimeMs,
    }
    options.onPartialResult?.(result)
    options.onStage?.(statusToStage(result.status))
    // Continue while either MetaQA or Web Evidence is still running.
    // MetaQA failure alone must NOT stop polling.
    if (!analysisStillRunning(result)) {
      return result
    }
  }
  throw new Error('Hallucination analysis timed out. The AI answer is still available on this run.')
}

export async function getRun(id: string): Promise<AnalysisResult | null> {
  const response = await fetch(`${API_BASE}/api/runs/${id}`, {
    headers: { 'Content-Type': 'application/json' },
  })
  if (response.status === 404) {
    return null
  }
  if (!response.ok) {
    throw new Error(await readApiError(response))
  }
  const payload = (await response.json()) as DetectApiResponse
  return mapDetectResponse(payload, 0)
}

export async function getRuns(): Promise<HistoryRun[]> {
  const response = await apiFetch('/api/runs?limit=50&offset=0')
  const payload = (await response.json()) as RunListResponse
  return payload.items.map(mapRunSummary)
}

export async function runEvaluation(
  dataset = 'hallucination_benchmark_frozen',
  threshold = 0.5,
  options?: { confirm_live_run?: boolean; max_questions?: number; generator_model?: string; verifier_model?: string },
): Promise<EvaluationDetail> {
  const settings = await getSettings()
  const response = await apiFetch('/api/evaluations/run', {
    method: 'POST',
    body: JSON.stringify({
      dataset,
      threshold,
      max_questions: options?.max_questions ?? settings.maxQuestions,
      confirm_live_run: options?.confirm_live_run ?? false,
      generator_model: options?.generator_model ?? (settings.liveReady ? settings.generatorModelA : undefined),
      verifier_model: options?.verifier_model ?? (settings.liveReady ? settings.verifierModelA : undefined),
    }),
  })
  return (await response.json()) as EvaluationDetail
}

export async function getEvaluations(): Promise<EvaluationSummary[]> {
  const response = await apiFetch('/api/evaluations')
  const payload = (await response.json()) as { items: EvaluationSummary[] }
  return payload.items
}

export async function getEvaluation(id: string): Promise<EvaluationDetail> {
  const response = await apiFetch(`/api/evaluations/${id}`)
  return (await response.json()) as EvaluationDetail
}

function resolveDownloadFilename(response: Response, fallbackFilename: string): string {
  const disposition = response.headers?.get?.('Content-Disposition') ?? ''
  const match = /filename\*?=(?:UTF-8'')?"?([^";\n]+)"?/i.exec(disposition)
  if (match && match[1]) {
    const candidate = match[1].trim().replace(/[/\\]/g, '_')
    if (candidate) return candidate
  }
  return fallbackFilename
}

async function downloadFile(
  path: string,
  fallbackFilename: string,
  init?: RequestInit,
): Promise<string> {
  const response = await apiFetch(path, init)
  const filename = resolveDownloadFilename(response, fallbackFilename)
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  try {
    link.click()
  } finally {
    link.remove()
    URL.revokeObjectURL(url)
  }
  return filename
}

export async function exportEvaluationCsv(id: string): Promise<void> {
  await downloadFile(`/api/evaluations/${encodeURIComponent(id)}/export`, `verifact-evaluation-${id.slice(0, 8)}.csv`)
}

export async function exportEvaluationJson(
  id: string,
  datasetName?: string,
  authToken?: string,
): Promise<string> {
  const safeDataset = datasetName ? `${datasetName.replace(/[^a-zA-Z0-9._-]+/g, '_')}-` : ''
  const fallbackFilename = `verifact-evaluation-${safeDataset}${id.slice(0, 8)}-archive.json`
  const token = authToken?.trim()
  const init: RequestInit | undefined = token
    ? { headers: { Authorization: `Bearer ${token}` } }
    : undefined
  return downloadFile(
    `/api/evaluations/${encodeURIComponent(id)}/export/json`,
    fallbackFilename,
    init,
  )
}

export async function exportEvaluationSweepCsv(id: string): Promise<void> {
  await downloadFile(
    `/api/evaluations/${encodeURIComponent(id)}/export/sweep`,
    `verifact-evaluation-sweep-${id.slice(0, 8)}.csv`,
  )
}

export async function exportOfflineReviewDocx(
  evaluationRunId: string,
  reviewer: 'reviewer1' | 'reviewer2',
  datasetName?: string,
): Promise<string> {
  const safeDataset = datasetName ? `${datasetName.replace(/[^a-zA-Z0-9._-]+/g, '_')}_` : ''
  const fallbackFilename = `verifact_${safeDataset}${evaluationRunId.slice(0, 8)}_${reviewer}.docx`
  return downloadFile(
    `/api/review/offline/export/${encodeURIComponent(evaluationRunId)}?reviewer=${reviewer}`,
    fallbackFilename,
  )
}

export interface OfflineDocxUploadPayload {
  evaluation_run_id: string
  expected_reviewer: 'reviewer1' | 'reviewer2'
  expected_dataset_version?: string
  filename: string
  content_base64: string
}

export async function validateOfflineReviewDocx(
  payload: OfflineDocxUploadPayload,
): Promise<OfflineReviewValidationOut> {
  const response = await apiFetch('/api/review/offline/validate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  return (await response.json()) as OfflineReviewValidationOut
}

export async function importOfflineReviewDocx(
  payload: OfflineDocxUploadPayload,
): Promise<OfflineReviewImportOut> {
  const response = await apiFetch('/api/review/offline/import', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  return (await response.json()) as OfflineReviewImportOut
}

export async function getAdjudicationTasks(
  evaluationRunId?: string,
  pendingOnly = true,
): Promise<AdjudicationTaskOut[]> {
  const params = new URLSearchParams()
  if (evaluationRunId) params.set('evaluation_run_id', evaluationRunId)
  params.set('pending_only', String(pendingOnly))
  const response = await apiFetch(`/api/review/adjudicate?${params.toString()}`)
  return (await response.json()) as AdjudicationTaskOut[]
}

export async function submitAdjudication(
  annotationId: string,
  payload: { label: AnnotationLabel; notes: string; evidence: string },
): Promise<AdjudicationTaskOut> {
  const response = await apiFetch(`/api/review/adjudicate/${encodeURIComponent(annotationId)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  return (await response.json()) as AdjudicationTaskOut
}

export async function getHealth(): Promise<SystemHealth> {
  const response = await apiFetch('/api/health')
  return (await response.json()) as SystemHealth
}

export async function getSettings(): Promise<AppSettings> {
  const response = await apiFetch('/api/settings')
  const payload = (await response.json()) as {
    live_ready: boolean
    api_key_configured: boolean
    llm_provider?: string
    generator_model: string
    verifier_model: string
    generator_model_a: string
    generator_model_b: string
    verifier_model_a: string
    verifier_model_b: string
    threshold: number
    max_questions: number
    synonym_count: number
    antonym_count: number
    frozen_experiment_id?: string
    mutation_model?: string
    effective_mutation_model?: string
    effective_verifier_model?: string
    phi_verifier_model?: string
    phi_verifier_ready?: boolean
    tavily_search_depth?: string
    web_max_claims?: number
    web_max_searches?: number
    web_results_per_claim?: number
    web_evidence_enabled?: boolean
    web_evidence_ready?: boolean
    models?: Array<{
      id: string
      name: string
      provider: string
      provider_display: string
      model_name: string
      configured: boolean
      is_default?: boolean
    }>
  }
  return {
    threshold: payload.threshold,
    generatorModel: payload.generator_model,
    verifierModel: payload.verifier_model,
    liveReady: payload.live_ready,
    apiKeyConfigured: payload.api_key_configured,
    llmProvider: payload.llm_provider ?? 'openai_compatible',
    generatorModelA: payload.generator_model_a,
    generatorModelB: payload.generator_model_b,
    verifierModelA: payload.verifier_model_a,
    verifierModelB: payload.verifier_model_b,
    maxQuestions: payload.max_questions,
    synonymCount: payload.synonym_count,
    antonymCount: payload.antonym_count,
    frozenExperimentId: payload.frozen_experiment_id ?? '58baff20-fb86-4f43-b20e-895a086ceb6b',
    mutationModel: payload.mutation_model ?? '',
    effectiveMutationModel: payload.effective_mutation_model || payload.generator_model,
    effectiveVerifierModel: payload.effective_verifier_model || payload.verifier_model,
    phiVerifierModel: payload.phi_verifier_model ?? '',
    phiVerifierReady: payload.phi_verifier_ready ?? false,
    tavilySearchDepth: payload.tavily_search_depth ?? 'basic',
    webMaxClaims: payload.web_max_claims ?? 3,
    webMaxSearches: payload.web_max_searches ?? 3,
    webResultsPerClaim: payload.web_results_per_claim ?? 2,
    webEvidenceEnabled: payload.web_evidence_enabled ?? true,
    webEvidenceReady: payload.web_evidence_ready ?? false,
    models: Array.isArray(payload.models)
      ? payload.models.map((m) => ({
          id: m.id,
          name: m.name,
          provider: m.provider,
          providerDisplay: m.provider_display,
          modelName: m.model_name,
          configured: Boolean(m.configured),
          isDefault: Boolean(m.is_default),
        }))
      : [],
  }
}

export async function getAvailableModels(): Promise<AnswerModelOption[]> {
  try {
    const response = await apiFetch('/api/models')
    const data = (await response.json()) as {
      models: Array<{
        id: string
        name: string
        provider: string
        provider_display: string
        model_name: string
        configured: boolean
        is_default?: boolean
      }>
    }
    return (data.models ?? []).map((m) => ({
      id: m.id,
      name: m.name,
      provider: m.provider,
      providerDisplay: m.provider_display,
      modelName: m.model_name,
      configured: m.configured,
      isDefault: m.is_default,
    }))
  } catch {
    return [
      { id: 'gemma', name: 'Gemma 4:26B', provider: 'ollama', providerDisplay: 'Ollama Cloud', modelName: 'gemma4:26b', configured: true, isDefault: true },
      { id: 'glm', name: 'GLM-4.7-Flash', provider: 'cloudflare', providerDisplay: 'Cloudflare Workers AI', modelName: '@cf/zai-org/glm-4.7-flash', configured: true, isDefault: false },
      { id: 'qwen', name: 'Qwen', provider: 'groq', providerDisplay: 'Alibaba / Groq', modelName: 'qwen-2.5-32b', configured: true, isDefault: false },
      { id: 'openrouter', name: 'OpenRouter', provider: 'openrouter', providerDisplay: 'Liquid (Liquid AI)', modelName: 'liquid/lfm-2.5-2.6b:free', configured: true, isDefault: false },
      { id: 'phi', name: 'Phi-4 Reasoning', provider: 'openrouter', providerDisplay: 'Microsoft', modelName: 'microsoft/phi-4-reasoning:free', configured: true, isDefault: false },
    ]
  }
}
