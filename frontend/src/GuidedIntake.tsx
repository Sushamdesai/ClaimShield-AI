import { useEffect, useRef, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Button, TextField } from '@mui/material'
import { ArrowRight, MessagesSquare, Send } from 'lucide-react'
import { post, type Claim } from './api'
import { ErrorBox, PanelTitle } from './shared'

export type IntakeDraft = Partial<
  Pick<
    Claim,
    | 'claimant'
    | 'phone'
    | 'address'
    | 'vehicle'
    | 'repair_shop'
    | 'incident_type'
    | 'location'
    | 'amount'
    | 'description'
    | 'injury'
  >
>
type Field = 'description' | 'claimant' | 'incident_type' | 'location' | 'amount' | 'injury' | null
type Explanation = {
  field: string
  evidence: string
  reasoning: string
  confidence: number
  recommendation: string
}
type Turn = {
  draft: IntakeDraft
  question: string
  field: Field
  ready: boolean
  explanation?: Explanation[]
}
type Message = { speaker: 'You' | 'Claims concierge'; content: string; explanation?: Explanation[] }

export function GuidedIntake({ onReview }: { onReview: (draft: IntakeDraft) => void }) {
  const [conversation, setConversation] = useState<Message[]>([])
  const [answer, setAnswer] = useState('')
  const [turn, setTurn] = useState<Turn | null>(null)
  const last = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const mutation = useMutation({
    mutationFn: (payload: { message: string; field: Field; draft: IntakeDraft }) =>
      post<Turn>('/claims/intake/turn', payload),
    onSuccess: (next, previous) => {
      const messages: Message[] = [
        { speaker: 'You', content: previous.message },
        { speaker: 'Claims concierge', content: next.question, explanation: next.explanation },
      ]
      setConversation((log) => [...log, ...messages])
      setAnswer('')
      setTurn(next)
    },
  })
  useEffect(() => {
    if (turn) {
      last.current?.scrollIntoView?.({ block: 'nearest' })
      if (!turn.ready) input.current?.focus()
    }
  }, [turn])
  function send(e: React.FormEvent) {
    e.preventDefault()
    const message = answer.trim()
    if (!message || mutation.isPending || turn?.ready) return
    mutation.mutate({ draft: turn?.draft || {}, field: turn?.field || null, message })
  }
  return (
    <section className="panel guided-intake">
      <PanelTitle
        title="Claims concierge"
        detail="Describe the loss. The concierge will ask for any missing details."
        icon={<MessagesSquare size={18} />}
      />
      <div className="chat-log" role="log" aria-label="Intake conversation" aria-live="polite">
        {conversation.map((item, index) => (
          <div
            key={index}
            className={'chat-message ' + (item.speaker === 'You' ? 'outbound' : 'inbound')}
          >
            <small>{item.speaker}</small>
            <p>{item.content}</p>
            {!!item.explanation?.length && (
              <details className="chat-source">
                <summary>How this draft was filled</summary>
                {item.explanation.map((entry, index) => (
                  <div key={entry.field + index}>
                    <b>
                      {entry.field.replaceAll('_', ' ')} · {Math.round(entry.confidence * 100)}%
                      confidence
                    </b>
                    <p>{entry.evidence}</p>
                    <small>
                      {entry.reasoning} {entry.recommendation}
                    </small>
                  </div>
                ))}
              </details>
            )}
          </div>
        ))}
        {mutation.isPending && (
          <p className="chat-pending" role="status">
            Reviewing your answer…
          </p>
        )}
        <div ref={last} />
      </div>
      <ErrorBox error={mutation.error} />
      {turn?.ready ? (
        <div className="chat-review">
          <Button
            variant="contained"
            endIcon={<ArrowRight size={16} />}
            onClick={() => onReview(turn.draft)}
          >
            Review claim details
          </Button>
        </div>
      ) : (
        <form className="chat-composer" onSubmit={send}>
          <TextField
            label={turn ? 'Your answer' : 'Describe the incident'}
            inputRef={input}
            value={answer}
            onChange={(e) => setAnswer(e.target.value)}
            multiline
            minRows={2}
            required
            inputProps={{ maxLength: 4000 }}
            disabled={mutation.isPending}
          />
          <Button
            type="submit"
            endIcon={<Send size={15} />}
            variant="contained"
            disabled={mutation.isPending || !answer.trim()}
          >
            Send answer
          </Button>
        </form>
      )}
    </section>
  )
}
