import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { AnswerCard } from './AnswerCard'

describe('AnswerCard grounding sources', () => {
  it('displays Web-grounded badge and clickable grounding sources for TIME_SENSITIVE answers', () => {
    render(
      <AnswerCard
        answer="Spain won the 2026 FIFA World Cup on 19 July 2026."
        model="Gemma 4:26B"
        freshness="TIME_SENSITIVE"
        asOfDate="2026-12-09"
        sources={[
          {
            title: 'FIFA World Cup 2026 Final Official Report',
            url: 'https://www.fifa.com/worldcup2026/final',
            domain: 'fifa.com',
            snippet: 'Spain won the final.',
            publishedAt: '2026-07-19',
            sourceType: 'PRIMARY',
          },
        ]}
      />,
    )

    expect(screen.getByText('Web-grounded · As of 2026-12-09')).toBeTruthy()
    expect(screen.getByText('Grounding Sources (As of 2026-12-09)')).toBeTruthy()
    const link = screen.getByRole('link', { name: 'FIFA World Cup 2026 Final Official Report' })
    expect(link.getAttribute('href')).toBe('https://www.fifa.com/worldcup2026/final')
  })
})
