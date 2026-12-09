import { describe, it, expect } from 'vitest'
import { sanitizeExternalUrl, formatProviderDisplay, formatVerifierProvider } from './format'

describe('sanitizeExternalUrl', () => {
  it('accepts valid http and https URLs', () => {
    expect(sanitizeExternalUrl('https://example.com/article')).toBe('https://example.com/article')
    expect(sanitizeExternalUrl('http://example.com/page?id=123&sort=asc')).toBe('http://example.com/page?id=123&sort=asc')
    expect(sanitizeExternalUrl('https://subdomain.domain.org/path/to/resource#section')).toBe('https://subdomain.domain.org/path/to/resource#section')
    expect(sanitizeExternalUrl('https://en.wikipedia.org/wiki/Canberra')).toBe('https://en.wikipedia.org/wiki/Canberra')
  })

  it('trims leading and trailing whitespace around valid URLs', () => {
    expect(sanitizeExternalUrl('   https://example.com/trimmed   ')).toBe('https://example.com/trimmed')
    expect(sanitizeExternalUrl('\n\thttps://example.com/spaced\t')).toBe('https://example.com/spaced')
  })

  it('rejects unsafe schemes including javascript, data, and vbscript', () => {
    expect(sanitizeExternalUrl('javascript:alert(1)')).toBeNull()
    expect(sanitizeExternalUrl('javascript:void(0)')).toBeNull()
    expect(sanitizeExternalUrl('JAVASCRIPT:alert(document.cookie)')).toBeNull()
    expect(sanitizeExternalUrl('javascript://example.com/%0Aalert(1)')).toBeNull()
    expect(sanitizeExternalUrl('data:text/html,<script>alert(1)</script>')).toBeNull()
    expect(sanitizeExternalUrl('DATA:text/plain;base64,SGVsbG8=')).toBeNull()
    expect(sanitizeExternalUrl('vbscript:msgbox("hello")')).toBeNull()
  })

  it('rejects local file and relative URLs', () => {
    expect(sanitizeExternalUrl('file:///etc/passwd')).toBeNull()
    expect(sanitizeExternalUrl('file:///C:/Windows/win.ini')).toBeNull()
    expect(sanitizeExternalUrl('/relative/path')).toBeNull()
    expect(sanitizeExternalUrl('../parent/path')).toBeNull()
    expect(sanitizeExternalUrl('relative/without/slash')).toBeNull()
  })

  it('rejects malformed, empty, and non-string inputs', () => {
    expect(sanitizeExternalUrl('')).toBeNull()
    expect(sanitizeExternalUrl('   ')).toBeNull()
    expect(sanitizeExternalUrl(null)).toBeNull()
    expect(sanitizeExternalUrl(undefined)).toBeNull()
    expect(sanitizeExternalUrl('not a url')).toBeNull()
    expect(sanitizeExternalUrl('htp://invalid-scheme')).toBeNull()
    expect(sanitizeExternalUrl('https://')).toBeNull()
    expect(sanitizeExternalUrl('http://')).toBeNull()
  })
})

describe('formatVerifierProvider & formatProviderDisplay', () => {
  it('formats Liquid verifier as OpenRouter (Liquid AI)', () => {
    expect(formatVerifierProvider('openrouter', 'OpenRouter', 'openrouter')).toBe('OpenRouter (Liquid AI)')
    expect(formatVerifierProvider('OpenRouter', 'liquid/lfm-2.5-24b-a2b', 'openrouter')).toBe('OpenRouter (Liquid AI)')
    expect(formatVerifierProvider('OpenRouter (Liquid AI)', 'OpenRouter', 'openrouter')).toBe('OpenRouter (Liquid AI)')
    expect(formatProviderDisplay('openrouter', 'liquid/lfm-2.5-24b-a2b')).toBe('OpenRouter (Liquid AI)')
  })

  it('formats Phi-4 verifier as OpenRouter (Microsoft)', () => {
    expect(formatVerifierProvider('openrouter', 'Phi-4', 'phi')).toBe('OpenRouter (Microsoft)')
    expect(formatVerifierProvider('OpenRouter', 'microsoft/phi-4', 'phi')).toBe('OpenRouter (Microsoft)')
    expect(formatVerifierProvider('OpenRouter (Microsoft)', 'Phi-4', 'phi')).toBe('OpenRouter (Microsoft)')
    expect(formatProviderDisplay('openrouter', 'microsoft/phi-4')).toBe('OpenRouter (Microsoft)')
  })

  it('formats GLM and Qwen labels under unified OpenRouter', () => {
    expect(formatVerifierProvider('OpenRouter (Z.ai)', 'GLM-4.7-Flash', 'glm')).toBe('OpenRouter (Z.ai)')
    expect(formatVerifierProvider('openrouter', 'z-ai/glm-4.7-flash', 'glm')).toBe('OpenRouter (Z.ai)')
    expect(formatVerifierProvider('OpenRouter (Qwen)', 'Qwen 3.8 27B', 'qwen')).toBe('OpenRouter (Qwen)')
    expect(formatVerifierProvider('openrouter', 'qwen/qwen3.8-27b', 'qwen')).toBe('OpenRouter (Qwen)')
  })
})
