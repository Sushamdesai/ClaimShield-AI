import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  TextField,
} from '@mui/material'
import {
  ArrowDownToLine,
  ArrowLeft,
  ArrowRight,
  AudioLines,
  BookOpenText,
  Check,
  ChevronDown,
  Clock3,
  File,
  FileImage,
  Film,
  FolderOpen,
  ListChecks,
  LoaderCircle,
  Paperclip,
  Play,
  Search,
  Upload,
  Volume2,
  Workflow,
} from 'lucide-react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import {
  api,
  money,
  post,
  request,
  stamp,
  text,
  useClaims,
  useGet,
  type Analysis,
  type AnalysisProgress,
  type Claim,
  type Detail,
  type Evidence,
  type Note,
  type User,
} from './api'
import { Empty, ErrorBox, Fact, Loading, PageTitle, PanelTitle, Risk, Status } from './shared'
import { Network } from './Network'
import { GuidedIntake, type IntakeDraft } from './GuidedIntake'

export function Intake({ user }: { user: User }) {
  const nav = useNavigate(),
    cache = useQueryClient()
  const [mode, setMode] = useState<'form' | 'guided'>('form')
  const [review, setReview] = useState<{
    draft: IntakeDraft & { customer_email?: string; claim_title?: string }
    version: number
  } | null>(null)
  const form = useRef<HTMLFormElement>(null)
  const draft = review?.draft
  function reviewDraft(collected: IntakeDraft) {
    const current = form.current ? Object.fromEntries(new FormData(form.current)) : {}
    // Preserve optional fields already entered by the filer when the conversation did not ask for them.
    setReview((previous) => ({
      draft: { ...current, ...collected },
      version: (previous?.version || 0) + 1,
    }))
    setMode('form')
  }
  const create = useMutation({
    mutationFn: (data: FormData) =>
      post<Claim>('/claims', {
        ...Object.fromEntries(data),
        amount: Number(data.get('amount')),
        injury: data.has('injury'),
      }),
    onSuccess: (claim) => {
      cache.invalidateQueries()
      nav('/claims/' + encodeURIComponent(claim.id))
    },
  })
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const submission = new FormData(e.currentTarget)
    const email = String(submission.get('customer_email') || '').trim()
    if (user.role !== 'customer' && email) submission.set('customer_email', email)
    else submission.delete('customer_email')
    create.mutate(submission)
  }
  return (
    <>
      <PageTitle
        title="New claim"
        detail="Give the claim a short name so it is easy to recognize in the register."
      />
      <div className="intake-modes" role="group" aria-label="Claim intake method">
        <button type="button" aria-pressed={mode === 'form'} onClick={() => setMode('form')}>
          Claim form
        </button>
        <button type="button" aria-pressed={mode === 'guided'} onClick={() => setMode('guided')}>
          Guided intake
        </button>
      </div>
      <div hidden={mode !== 'guided'}>
        <GuidedIntake onReview={reviewDraft} />
      </div>
      <form
        onSubmit={submit}
        ref={form}
        key={review?.version || 0}
        hidden={mode !== 'form'}
        className="panel"
      >
        <PanelTitle
          title={review ? 'Review claim details' : 'Claim intake'}
          detail={
            review ? 'Check the collected answers and edit any field before confirming.' : undefined
          }
          icon={<FolderOpen size={18} />}
        />
        <div className="form-grid">
          <TextField
            label="Claim name"
            name="claim_title"
            required
            defaultValue={draft?.claim_title ?? ''}
            placeholder="e.g. Kitchen water damage"
            helperText="A short title for this claim; separate from the claimant’s name."
            inputProps={{ maxLength: 120 }}
          />
          <TextField
            label="Claimant name"
            name="claimant"
            required
            defaultValue={draft?.claimant ?? (user.role === 'customer' ? user.name : '')}
            inputProps={{ maxLength: 120 }}
          />
          {user.role !== 'customer' && (
            <TextField
              type="email"
              label="Registered customer email (optional)"
              name="customer_email"
              defaultValue={draft?.customer_email || ''}
              inputProps={{ maxLength: 254 }}
              helperText="Link this claim to an existing customer account."
            />
          )}
          <TextField
            label="Phone number"
            name="phone"
            defaultValue={draft?.phone ?? ''}
            type="tel"
            inputProps={{ maxLength: 40 }}
          />
          <TextField
            label="Claimant address"
            name="address"
            defaultValue={draft?.address ?? ''}
            inputProps={{ maxLength: 250 }}
          />
          <TextField
            label="Incident location"
            name="location"
            defaultValue={draft?.location ?? ''}
            required
            inputProps={{ maxLength: 250 }}
          />
          <TextField
            label="Incident type"
            name="incident_type"
            defaultValue={draft?.incident_type ?? ''}
            required
            placeholder="e.g. Vehicle collision"
            inputProps={{ maxLength: 80 }}
          />
          <TextField
            label="Claim amount (USD)"
            type="number"
            name="amount"
            defaultValue={draft?.amount ?? ''}
            required
            inputProps={{ min: 0.01, max: 1e9, step: '.01' }}
          />
          <TextField
            label="Vehicle identifier"
            name="vehicle"
            defaultValue={draft?.vehicle ?? ''}
            placeholder="VIN or registration"
            inputProps={{ maxLength: 150 }}
          />
          <TextField
            label="Repair shop"
            name="repair_shop"
            defaultValue={draft?.repair_shop ?? ''}
            inputProps={{ maxLength: 150 }}
          />
          <div className="span-all">
            <TextField
              label="Loss description"
              name="description"
              defaultValue={draft?.description ?? ''}
              multiline
              minRows={4}
              required
              inputProps={{ minLength: 5, maxLength: 12000 }}
            />
          </div>
          <label className="check-label">
            <input type="checkbox" name="injury" defaultChecked={Boolean(draft?.injury)} />
            An injury was reported
          </label>
        </div>
        <div className="form-footer">
          <ErrorBox error={create.error} />
          <Button component={Link} to="/claims">
            Cancel
          </Button>
          <Button type="submit" disabled={create.isPending} variant="contained">
            {create.isPending ? 'Creating…' : review ? 'Confirm and create claim' : 'Create claim'}
          </Button>
        </div>
      </form>
    </>
  )
}
function Timeline({ claim }: { claim: Detail }) {
  const [snapshot, setSnapshot] = useState<{
    claimId: string
    reportId: string
    date: string
  } | null>(null)
  const visible = snapshot?.claimId === claim.id ? snapshot : null
  const archived = useGet<Analysis>(
    '/copilot/' +
      encodeURIComponent(claim.id) +
      '/reports/' +
      encodeURIComponent(visible?.reportId || ''),
    !!visible,
  )

  const history = [...(claim.history || [])].sort((a, b) =>
    b.created_at.localeCompare(a.created_at),
  )
  return (
    <section className="panel">
      <PanelTitle
        title="Claim timeline"
        detail="Recorded events, analysis cycles, and human decisions"
        icon={<Clock3 size={18} />}
      />
      {history.length ? (
        <ol className="timeline">
          {history.map((h) => (
            <li key={h.id}>
              <i />
              <div>
                <small>
                  {stamp(h.created_at)} · {h.actor}
                </small>
                <h3>{text(h.action)}</h3>
                <p>{h.detail}</p>
                {h.report_id && (
                  <Button
                    size="small"
                    onClick={() =>
                      setSnapshot({ claimId: claim.id, reportId: h.report_id!, date: h.created_at })
                    }
                  >
                    View saved analysis
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ol>
      ) : (
        <Empty>No history has been recorded yet.</Empty>
      )}
      <Dialog open={!!visible} onClose={() => setSnapshot(null)} fullWidth maxWidth="md">
        <DialogTitle>
          Saved analysis
          {visible && (
            <small className="snapshot-date">
              {claim.id} · {stamp(visible.date)}
            </small>
          )}
        </DialogTitle>
        <DialogContent>
          <ErrorBox error={archived.error} />
          {archived.isPending ? (
            <Loading label="Loading saved analysis" />
          ) : (
            archived.data && (
              <>
                <p className="snapshot-summary">{archived.data.summary}</p>
                <Findings analysis={archived.data} />
              </>
            )
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setSnapshot(null)}>Close</Button>
        </DialogActions>
      </Dialog>
    </section>
  )
}
function EvidenceCard({
  item,
  onOpen,
  assessment,
  disabled,
}: {
  item: Evidence
  onOpen: () => void
  assessment?: NonNullable<Analysis['artifacts']>[number]
  disabled?: boolean
}) {
  const imageOrVideo = item.mime.startsWith('image/') || item.mime.startsWith('video/')
  const thumbnail = useQuery({
    queryKey: ['evidence-preview', item.id],
    queryFn: async () => {
      const response = await request('/evidence/' + encodeURIComponent(item.id) + '/preview')
      return response.blob()
    },
    enabled: imageOrVideo,
    staleTime: 5 * 60 * 1000,
  })
  const [thumbnailUrl, setThumbnailUrl] = useState<string | null>(null)
  useEffect(() => {
    if (!thumbnail.data) {
      setThumbnailUrl(null)
      return
    }
    const url = URL.createObjectURL(thumbnail.data)
    setThumbnailUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [thumbnail.data])
  const [audioUrl, setAudioUrl] = useState<string | null>(null)
  const audio = useMutation({
    mutationFn: async () => {
      const response = await request('/evidence/' + encodeURIComponent(item.id) + '/content')
      return URL.createObjectURL(await response.blob())
    },
    onSuccess: setAudioUrl,
  })
  useEffect(
    () => () => {
      if (audioUrl) URL.revokeObjectURL(audioUrl)
    },
    [audioUrl],
  )
  const Icon = item.mime.startsWith('image/')
    ? FileImage
    : item.mime.startsWith('video/')
      ? Film
      : item.mime.startsWith('audio/')
        ? AudioLines
        : File
  return (
    <article className="evidence-card">
      <button className="evidence-card-open" type="button" onClick={onOpen} disabled={disabled}>
        <span className="evidence-card-preview">
          {thumbnailUrl ? (
            <img src={thumbnailUrl} alt="" />
          ) : (
            <span className="evidence-card-placeholder">
              <Icon size={22} />
              {item.mime.startsWith('audio/') && <small>Audio statement</small>}
            </span>
          )}
          {item.mime.startsWith('video/') && (
            <span className="evidence-play" aria-label="Open video preview">
              <Play size={16} fill="currentColor" />
            </span>
          )}
        </span>
        <span className="evidence-card-copy">
          <strong>{item.name}</strong>
          <small>
            {item.mime} · {Math.max(1, Math.ceil(item.size / 1024))} KB
          </small>
          {assessment && (
            <small className="evidence-card-status">
              {assessment.ready ? 'Analysis available' : 'Manual review recommended'}
            </small>
          )}
        </span>
        <ArrowRight size={16} />
      </button>
      {item.mime.startsWith('audio/') && (
        <div className="audio-evidence-preview">
          {audioUrl ? (
            <audio controls preload="metadata" src={audioUrl} aria-label={'Preview ' + item.name} />
          ) : (
            <Button
              size="small"
              startIcon={<Play size={14} />}
              disabled={audio.isPending}
              onClick={() => audio.mutate()}
            >
              {audio.isPending ? 'Loading audio…' : 'Play recording'}
            </Button>
          )}
          <ErrorBox error={audio.error} />
        </div>
      )}
      {thumbnail.isError && <ErrorBox error={thumbnail.error} />}
    </article>
  )
}

function EvidenceList({ claim }: { claim: Detail }) {
  const cache = useQueryClient(),
    file = useRef<HTMLInputElement>(null)
  const [preview, setPreview] = useState<{ url: string; item: Evidence; content?: string } | null>(
    null,
  )
  useEffect(
    () => () => {
      if (preview) URL.revokeObjectURL(preview.url)
    },
    [preview],
  )
  const upload = useMutation({
    mutationFn: async (f: File) => {
      if (f.type.startsWith('video/') || /\.(mp4|m4v|mov|webm|avi|mkv)$/i.test(f.name)) {
        const path =
          '/claims/' +
          encodeURIComponent(claim.id) +
          '/video?filename=' +
          encodeURIComponent(f.name)
        const response = await request(path, {
          method: 'POST',
          headers: { 'Content-Type': f.type || 'application/octet-stream' },
          body: f,
        })
        return response.json()
      }
      const data = new FormData()
      data.set('file', f)
      return post('/claims/' + encodeURIComponent(claim.id) + '/evidence', data)
    },
    onSuccess: () => cache.invalidateQueries(),
  })
  const open = useMutation({
    mutationFn: async (item: Evidence) => {
      const res = await request('/evidence/' + encodeURIComponent(item.id) + '/content')
      const blob = await res.blob()
      setPreview({
        item,
        url: URL.createObjectURL(blob),
        content: item.mime.startsWith('text/') ? await blob.text() : undefined,
      })
    },
  })
  const assessment = claim.analysis?.artifacts?.find((item) => item.id === preview?.item.id)
  return (
    <section className="panel">
      <PanelTitle
        title="Evidence library"
        detail="Photos, documents, and recorded statements"
        icon={<Paperclip size={18} />}
        action={
          <Button
            variant="outlined"
            startIcon={<Upload size={15} />}
            disabled={upload.isPending}
            onClick={() => file.current?.click()}
          >
            {upload.isPending ? 'Uploading…' : 'Upload evidence'}
          </Button>
        }
      />
      <input
        className="sr-only"
        type="file"
        aria-label="Evidence file"
        ref={file}
        accept=".jpg,.jpeg,.png,.webp,.pdf,.txt,.wav,.mp3,.flac,.mp4,.m4v,.mov,.webm,.avi,.mkv"
        onChange={(e) => {
          if (e.target.files?.[0]) upload.mutate(e.target.files[0])
          e.target.value = ''
        }}
      />
      <ErrorBox error={upload.error || open.error} />
      {claim.evidence?.length ? (
        <div className="evidence-list">
          {claim.evidence.map((item) => {
            return (
              <EvidenceCard
                key={item.id}
                item={item}
                onOpen={() => open.mutate(item)}
                disabled={open.isPending}
                assessment={claim.analysis?.artifacts?.find((artifact) => artifact.id === item.id)}
              />
            )
          })}
        </div>
      ) : (
        <Empty>Upload evidence to begin reviewing this file.</Empty>
      )}
      <div className="panel-foot">
        JPEG, PNG, WebP, PDF, text, WAV, FLAC, MP3, or video (MP4, MOV, WebM, AVI, MKV).
        Videos up to 200 MB and two hours. Running analysis sends the video and limited claim
        details to TwelveLabs. If ElevenLabs is configured, running analysis also sends audio
        evidence for transcription; otherwise audio stays local with Whisper. The model provides
        timestamped video review leads; investigators make all decisions.
      </div>
      <Dialog open={!!preview} onClose={() => setPreview(null)} fullWidth maxWidth="md">
        <DialogTitle>{preview?.item.name}</DialogTitle>
        <DialogContent>
          {preview &&
            (preview.item.mime.startsWith('image/') ? (
              <img className="preview-image" src={preview.url} alt={preview.item.name} />
            ) : preview.item.mime.startsWith('video/') ? (
              <video controls src={preview.url} />
            ) : preview.item.mime.startsWith('audio/') ? (
              <audio controls src={preview.url} />
            ) : preview.content !== undefined ? (
              <pre className="preview-text">{preview.content}</pre>
            ) : (
              <p>Download the document to inspect it in your PDF viewer.</p>
            ))}
          {assessment && (
            <section className="evidence-assessment">
              <h3>
                {assessment.kind === 'audio'
                  ? 'Statement transcript'
                  : assessment.kind === 'image'
                    ? 'Image assessment'
                    : assessment.kind === 'video'
                      ? 'Video analysis'
                      : 'Document extraction'}
              </h3>
              <p>{assessment.text || 'Manual inspection required.'}</p>
              <ul>
                {assessment.observations.map((obs, index) => (
                  <li key={index}>{obs}</li>
                ))}
              </ul>
              <small>
                {assessment.method} · {Math.round(assessment.confidence * 100)}% confidence
                {assessment.kind === 'image' ? ' · Severity: ' + assessment.severity : ''}
              </small>
            </section>
          )}
        </DialogContent>
        <DialogActions>
          {preview && (
            <Button component="a" href={preview.url} download={preview.item.name}>
              Download file
            </Button>
          )}
          <Button onClick={() => setPreview(null)}>Close</Button>
        </DialogActions>
      </Dialog>
    </section>
  )
}

const analysisAgents = [
  { id: 'intake', name: 'Claim Intake' },
  { id: 'evidence', name: 'Evidence Analysis' },
  { id: 'voice', name: 'Voice Analysis' },
  { id: 'fraud', name: 'Fraud Intelligence' },
  { id: 'network', name: 'Knowledge Graph' },
  { id: 'risk', name: 'Risk Scoring' },
  { id: 'evaluate', name: 'Loop Evaluation' },
  { id: 'continuity', name: 'Claim Continuity' },
  { id: 'decision', name: 'Decision Recommendation' },
]

function AnalysisProgress({ claimId }: { claimId: string }) {
  const progress = useQuery({
    queryKey: ['analysis-progress', claimId],
    queryFn: () =>
      api<AnalysisProgress>('/claims/' + encodeURIComponent(claimId) + '/analysis-progress'),
    refetchInterval: 1200,
    refetchIntervalInBackground: false,
  })
  const log = useRef<HTMLOListElement>(null)
  const events = progress.data?.events ?? []
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight
  }, [events.length])
  const currentAgent = progress.data?.current_agent
  const failedAgent = progress.data?.failed_agent
  return (
    <section className="analysis-progress" aria-live="polite">
      <div className="analysis-progress-heading">
        <LoaderCircle size={23} className="analysis-spinner" aria-hidden="true" />
        <div>
          <h2>Nine-agent analysis is running</h2>
          <p>
            {currentAgent
              ? `${currentAgent} is working on this claim.`
              : 'Preparing claim context for the agent workflow.'}
          </p>
        </div>
      </div>
      <div className="analysis-progress-bar" role="progressbar" aria-label="Analysis in progress">
        <span />
      </div>
      <div className="analysis-agent-flow" aria-label="Analysis agents">
        {analysisAgents.map((agent, index) => {
          const active = currentAgent === agent.name
          const failed = failedAgent === agent.name
          const completed = progress.data?.completed_agents.includes(agent.name) ?? false
          const state = active ? 'active' : failed ? 'failed' : completed ? 'completed' : 'queued'
          return (
            <div className="analysis-agent-step" key={agent.id}>
              <div
                className={`analysis-agent ${state}`}
                aria-current={active ? 'step' : undefined}
              >
                <span className="analysis-agent-indicator">
                  {failed ? (
                    '!'
                  ) : completed && !active ? (
                    <Check size={14} aria-hidden="true" />
                  ) : (
                    String(index + 1).padStart(2, '0')
                  )}
                </span>
                <b>{agent.name}</b>
                <small>
                  {active ? 'In progress' : failed ? 'Failed' : completed ? 'Complete' : 'Queued'}
                </small>
              </div>
              {index < analysisAgents.length - 1 && (
                <ArrowRight className="analysis-agent-connector" size={18} aria-hidden="true" />
              )}
            </div>
          )
        })}
      </div>
      <div className="analysis-activity">
        <div className="analysis-activity-heading">
          <h3>Live activity</h3>
          <span><i /> LIVE</span>
        </div>
        <ol className="analysis-activity-log" ref={log} aria-label="Agent activity log">
          {events.length ? (
            events.map((event) => (
              <li className={`activity-${event.state}`} key={event.id}>
                <time dateTime={event.created_at}>
                  {new Date(event.created_at).toLocaleTimeString([], {
                    hour: '2-digit',
                    minute: '2-digit',
                    second: '2-digit',
                  })}
                </time>
                <span>{event.message}</span>
              </li>
            ))
          ) : (
            <li className="analysis-activity-empty">
              {progress.isError ? 'Activity updates are temporarily unavailable.' : 'Waiting for workflow activity…'}
            </li>
          )}
        </ol>
      </div>
    </section>
  )
}
function Actions({ claim, user }: { claim: Detail; user: User }) {
  const [note, setNote] = useState(''),
    [decision, setDecision] = useState('Manual Review'),
    [reason, setReason] = useState(''),
    [assignee, setAssignee] = useState('')
  const cache = useQueryClient()
  const canAssign = user.role === 'manager' || user.role === 'adjuster'
  const staff = useGet<User[]>('/investigators', canAssign)
  const change = useMutation({
    mutationFn: ({ type, body }: { type: string; body: unknown }) =>
      post('/claims/' + encodeURIComponent(claim.id) + '/' + type, body),
    onSuccess: (_, v) => {
      if (v.type === 'notes') setNote('')
      if (v.type === 'decision') setReason('')
      cache.invalidateQueries()
    },
  })
  const notes = claim.notes || []
  return (
    <div className="case-grid">
      <section className="panel">
        <PanelTitle
          title="Investigation notes"
          detail="Preserve findings for the next file owner"
          icon={<BookOpenText size={18} />}
        />
        <div className="panel-body">
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault()
              change.mutate({ type: 'notes', body: { body: note } })
            }}
          >
            <TextField
              label="Investigation note"
              multiline
              minRows={3}
              value={note}
              required
              inputProps={{ maxLength: 6000 }}
              onChange={(e) => setNote(e.target.value)}
            />
            <Button type="submit" variant="outlined" disabled={!note.trim() || change.isPending}>
              Save note
            </Button>
          </form>
          {notes.map((n: Note) => (
            <article className="note" key={n.id}>
              <b>{n.author}</b>
              <small>{stamp(n.created_at)}</small>
              <p>{n.body}</p>
            </article>
          ))}
        </div>
      </section>
      <section className="panel">
        <PanelTitle
          title="Investigation actions"
          detail="Record an accountable human decision"
          icon={<ListChecks size={18} />}
        />
        <div className="panel-body">
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault()
              change.mutate({ type: 'decision', body: { decision, reason } })
            }}
          >
            <label className="field">
              Decision
              <select
                aria-label="Decision"
                value={decision}
                onChange={(e) => setDecision(e.target.value)}
              >
                {['Approve', 'Escalate', 'Manual Review', 'SIU Investigation']
                  .filter((d) => d !== 'Approve' || canAssign)
                  .map((d) => (
                    <option key={d}>{d}</option>
                  ))}
              </select>
            </label>
            <TextField
              label="Decision rationale"
              required
              multiline
              minRows={2}
              inputProps={{ minLength: 3, maxLength: 4000 }}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
            <Button
              variant="contained"
              type="submit"
              disabled={change.isPending || reason.trim().length < 3}
            >
              Record decision
            </Button>
          </form>
          {canAssign && (
            <form
              className="stack assign"
              onSubmit={(e) => {
                e.preventDefault()
                change.mutate({ type: 'assign', body: { investigator_id: assignee } })
              }}
            >
              <label className="field">
                Assign investigator
                <select
                  aria-label="Assign investigator"
                  value={assignee}
                  required
                  onChange={(e) => setAssignee(e.target.value)}
                >
                  <option value="">Select investigator</option>
                  {staff.data?.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </label>
              <Button type="submit" variant="outlined" disabled={!assignee || change.isPending}>
                Assign file
              </Button>
              <ErrorBox error={staff.error} />
            </form>
          )}
        </div>
      </section>
      <div className="span-all">
        <ErrorBox error={change.error} />
        {change.isSuccess && <Alert severity="success">Change saved to the claim file.</Alert>}
      </div>
    </div>
  )
}
function KnowledgeSearch({ id }: { id: string }) {
  const [q, setQ] = useState('')
  const search = useMutation({
    mutationFn: (value: string) =>
      api<{ id: string; kind: string; text: string; source_id: string; score: number }[]>(
        '/claims/' + encodeURIComponent(id) + '/search?q=' + encodeURIComponent(value),
      ),
  })
  return (
    <section className="panel">
      <PanelTitle
        title="Search this file"
        detail="Retrieve related claim records, documents, and notes"
      />
      <form
        className="inline-form"
        onSubmit={(e) => {
          e.preventDefault()
          search.mutate(q)
        }}
      >
        <label className="search-field">
          <Search size={17} />
          <input
            aria-label="Search claim knowledge"
            placeholder="Search by meaning or phrase"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            required
            maxLength={500}
          />
        </label>
        <Button type="submit" disabled={!q.trim() || search.isPending} variant="outlined">
          Search file
        </Button>
      </form>
      <ErrorBox error={search.error} />
      {search.isSuccess &&
        (search.data.length ? (
          <ul className="results">
            {search.data.map((d) => (
              <li key={d.id}>
                <b>{text(d.kind)}</b>
                <p>{d.text}</p>
              </li>
            ))}
          </ul>
        ) : (
          <Empty>No related records found.</Empty>
        ))}
    </section>
  )
}
function OverviewFile({ claim, staff }: { claim: Detail; staff: boolean }) {
  const a = claim.analysis
  const [speechUrl, setSpeechUrl] = useState<string | null>(null)
  const speech = useMutation({
    mutationFn: async () => {
      const response = await request('/claims/' + encodeURIComponent(claim.id) + '/speech', {
        method: 'POST',
      })
      return URL.createObjectURL(await response.blob())
    },
    onSuccess: setSpeechUrl,
  })
  useEffect(
    () => () => {
      if (speechUrl) URL.revokeObjectURL(speechUrl)
    },
    [speechUrl],
  )
  return (
    <>
      <div className="case-grid">
        <section className="panel">
          <PanelTitle title="Claim record" icon={<FolderOpen size={18} />} />
          <div className="facts">
            <Fact label="Claimant">{claim.claimant}</Fact>
            <Fact label="Amount claimed">{money(claim.amount)}</Fact>
            <Fact label="Location">{claim.location}</Fact>
            <Fact label="Injury reported">{claim.injury ? 'Yes' : 'No'}</Fact>
            <Fact label="Vehicle">{claim.vehicle}</Fact>
            <Fact label="Repair shop">{claim.repair_shop}</Fact>
            <Fact label="Phone">{claim.phone}</Fact>
            <Fact label="Address">{claim.address}</Fact>
          </div>
          <div className="description">
            <small>Loss description</small>
            <p>{claim.description}</p>
          </div>
        </section>
        <section className="panel">
          <PanelTitle
            title={staff ? 'Continuity summary' : 'Claim progress'}
            detail={staff ? 'Latest analysis of the claim file' : 'Latest recorded update'}
            icon={<Workflow size={18} />}
          />
          <div className="panel-body">
            {a ? (
              <>
                <p>{a.summary}</p>
                {staff && (
                  <div className="speech-controls">
                    <Button
                      size="small"
                      variant="outlined"
                      startIcon={<Volume2 size={16} />}
                      disabled={speech.isPending}
                      onClick={() => speech.mutate()}
                    >
                      {speech.isPending ? 'Generating speech…' : 'Read summary aloud'}
                    </Button>
                    <small>This sends the claim summary to ElevenLabs for speech generation.</small>
                    <ErrorBox error={speech.error} />
                    {speechUrl && <audio controls src={speechUrl} aria-label="Spoken claim summary" />}
                  </div>
                )}
                {staff && (
                  <>
                    <div className="recommendation">
                      <small>Recommended action</small>
                      <b>{a.recommendation}</b>
                    </div>
                    <div className="analysis-count">
                      {a.iterations} review {a.iterations === 1 ? 'cycle' : 'cycles'} ·{' '}
                      {a.agents?.length || 0} agent outputs
                      <Link className="inline-link" to="?tab=agent+findings">
                        View reasoning and sources <ArrowRight size={14} />
                      </Link>
                    </div>
                  </>
                )}
              </>
            ) : (
              <p className="muted">
                {staff
                  ? 'Run analysis to generate a claim summary.'
                  : text(
                      [...(claim.history || [])].sort((a, b) =>
                        b.created_at.localeCompare(a.created_at),
                      )[0]?.action || claim.status,
                    )}
              </p>
            )}
          </div>
        </section>
      </div>
      {staff && <KnowledgeSearch id={claim.id} />}
    </>
  )
}
function Findings({ analysis: a }: { analysis: Analysis | null }) {
  if (!a)
    return (
      <section className="panel">
        <Empty>Run analysis to generate an evidence-backed assessment.</Empty>
      </section>
    )
  return (
    <>
      <section className="panel">
        <PanelTitle title="Fraud indicators" detail="Signals for human investigation" />
        <div className="panel-body">
          <div className="risk-summary">
            <Risk level={a.level} />
            <strong>{a.score} / 100</strong>
            <span>{a.recommendation}</span>
          </div>
          {a.signals?.length ? (
            <ul className="signals">
              {a.signals.map((s, i) => (
                <li key={i}>
                  <b>{s}</b>
                  {a.indicators
                    ?.filter((ind) => ind.label === s)
                    .map((ind, index) => (
                      <div className="signal-source" key={index}>
                        +{ind.points} points · {ind.evidence}
                      </div>
                    ))}
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">No fraud indicators were identified in this analysis.</p>
          )}
        </div>
      </section>
      {!!a.reviews?.length && (
        <section className="panel">
          <PanelTitle
            title="Review cycles"
            detail="Evidence gaps and checks performed by the evaluation agent"
          />
          <ol className="timeline">
            {a.reviews.map((review) => (
              <li key={review.iteration}>
                <i />
                <div>
                  <small>Pass {review.iteration}</small>
                  <h3>{review.action}</h3>
                  {review.issues.map((issue, index) => (
                    <p key={index}>{issue}</p>
                  ))}
                  {review.final_audit && <p>{review.final_audit}</p>}
                </div>
              </li>
            ))}
          </ol>
        </section>
      )}
      <section className="panel">
        <PanelTitle
          title="Agent findings"
          detail="Evidence, reasoning, confidence, and recommended next steps"
        />
        {a.agents?.map((agent, i) => (
          <details className="agent" key={agent.name + i}>
            <summary>
              <span className="agent-icon">
                <Workflow size={15} />
              </span>
              <b>{text(agent.name)}</b>
              <span>
                {Math.round(agent.confidence <= 1 ? agent.confidence * 100 : agent.confidence)}%
                confidence
              </span>
              <ChevronDown size={15} />
            </summary>
            <div>
              <small>Reasoning</small>
              <p>{agent.reasoning}</p>
              <small>Evidence</small>
              {agent.evidence?.length ? (
                <ul>
                  {agent.evidence.map((item, j) => (
                    <li key={j}>{item}</li>
                  ))}
                </ul>
              ) : (
                <p>No source evidence recorded.</p>
              )}
              <small>Recommendation</small>
              <p>{agent.recommendation}</p>
            </div>
          </details>
        ))}
      </section>
    </>
  )
}
export function Case({ user }: { user: User }) {
  const { id = '' } = useParams(),
    enc = encodeURIComponent(id)
  const [params, setParams] = useSearchParams(),
    staff = user.role !== 'customer'
  const tabs = staff
    ? ['Overview', 'Evidence', 'Agent findings', 'Investigation', 'Network', 'Timeline']
    : ['Overview', 'Evidence', 'Timeline']
  const tab = tabs.find((t) => t.toLowerCase() === params.get('tab')) || 'Overview'
  const cache = useQueryClient(),
    detail = useGet<Detail>('/claims/' + enc)
  const analyze = useMutation({
    mutationFn: () => post('/claims/' + enc + '/analyze'),
    onMutate: () => cache.removeQueries({ queryKey: ['analysis-progress', id] }),
    onSuccess: () => cache.invalidateQueries(),
  })
  const report = useMutation({
    mutationFn: async () => {
      const res = await api('/claims/' + enc + '/report')
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(res, null, 2)], { type: 'application/json' }),
      )
      const a = document.createElement('a')
      a.href = url
      a.download = id + '-investigation.json'
      a.click()
      setTimeout(() => URL.revokeObjectURL(url), 5000)
    },
  })
  if (detail.isPending) return <Loading label="Loading claim" />
  if (!detail.data) return <ErrorBox error={detail.error} />
  const c = detail.data
  return (
    <>
      <Link to="/claims" className="inline-link back-link">
        <ArrowLeft size={14} />
        Claims register
      </Link>
      <PageTitle
        title={c.claim_title || id}
        detail={c.claimant + ' · ' + text(c.incident_type)}
        action={
          <div className="actions">
            {staff && (
              <Button
                variant="outlined"
                startIcon={<ArrowDownToLine size={16} />}
                disabled={report.isPending}
                onClick={() => report.mutate()}
              >
                Export report
              </Button>
            )}
            <Button
              variant="contained"
              startIcon={<Play size={15} />}
              disabled={analyze.isPending}
              onClick={() => {
                if (staff) setParams({ tab: 'agent findings' })
                analyze.mutate()
              }}
            >
              {analyze.isPending ? 'Analyzing…' : 'Run analysis'}
            </Button>
          </div>
        }
      />
      <div className="file-meta">
        <Status value={c.status} />
        {staff && (
          <>
            <Risk level={c.level} />
            {c.score != null && (
              <span>
                Risk score <b>{c.score}/100</b>
              </span>
            )}
          </>
        )}
        <span>Opened {stamp(c.created_at)}</span>
      </div>
      <ErrorBox error={analyze.error || report.error} />
      {analyze.isPending && c.evidence.some((item) => item.mime.startsWith('video/')) && (
        <Alert severity="info" role="status">
          Video analysis uploads footage and limited claim details to TwelveLabs. It can take
          several minutes; keep this page open.
        </Alert>
      )}
      {analyze.isSuccess && (
        <Alert severity="success" className="notice">
          Analysis complete. The claim file has been updated.
        </Alert>
      )}
      <nav className="tabs" aria-label="Claim sections">
        {tabs.map((t) => (
          <button
            key={t}
            aria-current={t === tab ? 'page' : undefined}
            onClick={() => setParams({ tab: t.toLowerCase() })}
          >
            {t}
          </button>
        ))}
      </nav>
      {analyze.isPending && tab !== 'Agent findings' && <AnalysisProgress claimId={c.id} />}
      {tab === 'Overview' && <OverviewFile claim={c} staff={staff} />}{' '}
      {tab === 'Evidence' && <EvidenceList claim={c} />}{' '}
      {tab === 'Agent findings' &&
        (analyze.isPending ? <AnalysisProgress claimId={c.id} /> : <Findings analysis={c.analysis} />)}{' '}
      {tab === 'Investigation' && <Actions claim={c} user={user} />}{' '}
      {tab === 'Network' && <Network key={id} id={id} />}{' '}
      {tab === 'Timeline' && <Timeline claim={c} />}
    </>
  )
}
export function SelectedCase({ mode }: { mode: 'timeline' | 'network'; user: User }) {
  const [params, setParams] = useSearchParams(),
    [q, setQ] = useState('')
  const records = useClaims(new URLSearchParams({ limit: '50', q }))
  const id = params.get('claim') || records.data?.rows[0]?.id || ''
  const detail = useGet<Detail>('/claims/' + encodeURIComponent(id), !!id && mode === 'timeline')
  return (
    <>
      <PageTitle
        title={mode === 'timeline' ? 'Claim timeline' : 'Knowledge graph'}
        detail={
          mode === 'timeline'
            ? 'Follow the handoffs, evidence changes, and decisions on a claim.'
            : 'Explore connections across claimants, vehicles, repair shops, and prior claims.'
        }
      />
      <div className="panel case-picker">
        <label className="search-field">
          <Search size={17} />
          <input
            aria-label="Find a claim"
            value={q}
            onChange={(e) => {
              setQ(e.target.value)
              setParams({})
            }}
            placeholder="Search claim files"
          />
        </label>
        <label className="compact-select">
          <select
            aria-label="Select a claim"
            value={id}
            onChange={(e) => setParams({ claim: e.target.value })}
          >
            {(records.data?.rows || []).map((c) => (
              <option key={c.id} value={c.id}>
                {c.claim_title || c.id} · {c.claimant}
              </option>
            ))}
          </select>
          <ChevronDown size={15} />
        </label>
        {id && (
          <Link to={'/claims/' + encodeURIComponent(id)} className="inline-link">
            Open file <ArrowRight size={14} />
          </Link>
        )}
      </div>
      <ErrorBox error={records.error || detail.error} />
      {records.isPending ? (
        <Loading />
      ) : id ? (
        mode === 'network' ? (
          <Network key={id} id={id} />
        ) : detail.data ? (
          <Timeline claim={detail.data} />
        ) : (
          !detail.error && <Loading />
        )
      ) : (
        <Empty>No matching claim files.</Empty>
      )}
    </>
  )
}
