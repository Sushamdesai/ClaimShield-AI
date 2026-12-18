import { useId, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Button, useMediaQuery } from '@mui/material'
import {
  ArrowRight,
  ArrowUpRight,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  FileCheck2,
  Files,
  ListFilter,
  Plus,
  Radar,
  Search,
  ShieldAlert,
  Trash2,
} from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  levels,
  money,
  number,
  shortDate,
  text,
  request,
  useClaims,
  useGet,
  type Activity,
  type Claim,
  type Dashboard as Metrics,
  type Level,
} from './api'
import { Empty, ErrorBox, Loading, NoCases, PageTitle, PanelTitle, Risk, Status } from './shared'

const riskColors: Record<Level, string> = {
  Low: '#299b7a',
  Medium: '#e4b346',
  High: '#ec8a58',
  Critical: '#ce5360',
}
function NewClaim() {
  return (
    <Button component={Link} to="/claims/new" variant="contained" startIcon={<Plus size={17} />}>
      New claim
    </Button>
  )
}
function Stats({ data, staff }: { data: Metrics; staff: boolean }) {
  const metric = [
    {
      label: 'Open claims',
      value: data.open_claims,
      icon: Files,
      tone: 'green',
      path: '/claims?status=open',
    },
    {
      label: 'Closed claims',
      value: data.closed_claims,
      icon: FileCheck2,
      tone: 'blue',
      path: '/claims?status=closed',
    },
    ...(staff
      ? [
          {
            label: 'Fraud alerts',
            value: data.fraud_alerts,
            icon: ShieldAlert,
            tone: 'orange',
            path: '/fraud',
          },
          {
            label: 'Investigation queue',
            value: data.investigation_queue,
            icon: ClipboardCheck,
            tone: 'purple',
            path: '/investigations',
          },
        ]
      : []),
  ]
  return (
    <div className={'metrics ' + (!staff ? 'two' : '')}>
      {metric.map((m) => (
        <Link to={m.path} className="metric" key={m.label}>
          <span className={'metric-icon ' + m.tone}>
            <m.icon size={19} />
          </span>
          <ArrowUpRight size={15} className="metric-arrow" />
          <span className="metric-label">{m.label}</span>
          <strong>{number(m.value)}</strong>
        </Link>
      ))}
    </div>
  )
}
export function ActivityChart({ values }: { values: Activity[] }) {
  const [days, setDays] = useState(30),
    [hover, setHover] = useState<number | null>(null)
  const uid = useId().replaceAll(':', '')
  const points = values.slice(-days)
  const maximum = Math.max(4, ...points.map((p) => Math.max(p.closed, p.submitted)))
  const step = Math.max(1, Math.ceil(maximum / 4)),
    max = step * 4
  const narrow = useMediaQuery('(max-width:650px)')
  const w = narrow ? 340 : 650,
    h = 165,
    left = 35,
    right = 14,
    top = 12,
    bottom = 24
  const x = (i: number) =>
    left + (points.length === 1 ? 0 : i / Math.max(1, points.length - 1)) * (w - left - right)
  const y = (n: number) => top + (1 - n / max) * (h - top - bottom)
  const path = (key: 'submitted' | 'closed') =>
    points.map((p, i) => (i ? 'L' : 'M') + x(i).toFixed(1) + ',' + y(p[key]).toFixed(1)).join(' ')
  const focus = hover !== null ? points[hover] : undefined
  return (
    <section className="panel chart-panel">
      <PanelTitle
        title="Claim activity"
        detail="Daily intake and closures"
        action={
          <label className="compact-select">
            <select
              aria-label="Activity period"
              value={days}
              onChange={(e) => {
                setDays(+e.target.value)
                setHover(null)
              }}
            >
              <option value={30}>Last 30 days</option>
              <option value={7}>Last 7 days</option>
            </select>
            <ChevronDown size={13} />
          </label>
        }
      />
      {points.length ? (
        <>
          <div className="chart-legend">
            <span>
              <i className="legend-line" />
              Submitted
            </span>
            <span>
              <i className="legend-line pale" />
              Closed
            </span>
            {focus && (
              <b role="status">
                {shortDate(focus.date + 'T12:00:00')} · {focus.submitted} / {focus.closed}
              </b>
            )}
          </div>
          <svg
            viewBox={'0 0 ' + w + ' ' + h}
            className="activity-chart"
            role="img"
            aria-label="Daily submitted and closed claims"
            onMouseLeave={() => setHover(null)}
          >
            <defs>
              <linearGradient id={uid} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#5fc3a4" stopOpacity=".36" />
                <stop offset="100%" stopColor="#5fc3a4" stopOpacity=".02" />
              </linearGradient>
            </defs>
            {[0, 1, 2, 3, 4].map((n) => (
              <g key={n}>
                <line
                  x1={left}
                  x2={w - right}
                  y1={y(n * step)}
                  y2={y(n * step)}
                  stroke="#e5eae7"
                  strokeDasharray="4 4"
                />
                <text x={left - 12} y={y(n * step) + 4} textAnchor="end">
                  {n * step}
                </text>
              </g>
            ))}
            <path
              d={
                path('submitted') +
                ' L' +
                x(points.length - 1) +
                ',' +
                y(0) +
                ' L' +
                x(0) +
                ',' +
                y(0) +
                ' Z'
              }
              fill={'url(#' + uid + ')'}
            />
            <path
              d={path('submitted')}
              fill="none"
              stroke="#188061"
              strokeWidth="2.6"
              strokeLinejoin="round"
            />
            <path
              d={path('closed')}
              fill="none"
              stroke="#8297b0"
              strokeWidth="2"
              strokeDasharray="5 5"
              strokeLinejoin="round"
            />
            {points.map((p, i) => (
              <g key={p.date}>
                {(i === 0 ||
                  i === points.length - 1 ||
                  (i % Math.max(1, Math.round(points.length / 4)) === 0 &&
                    i < points.length - 2)) && (
                  <text
                    x={x(i)}
                    y={h - 3}
                    textAnchor={i === 0 ? 'start' : i === points.length - 1 ? 'end' : 'middle'}
                  >
                    {shortDate(p.date + 'T12:00:00')}
                  </text>
                )}
                <rect
                  x={x(i) - 8}
                  y={top}
                  width="16"
                  height={h - top - bottom}
                  fill="transparent"
                  onMouseEnter={() => setHover(i)}
                >
                  <title>
                    {p.date}: {p.submitted} submitted, {p.closed} closed
                  </title>
                </rect>
              </g>
            ))}
            {hover !== null && points[hover] && (
              <circle
                cx={x(hover)}
                cy={y(points[hover].submitted)}
                r="4"
                fill="#187c60"
                stroke="white"
                strokeWidth="2"
              />
            )}
          </svg>
        </>
      ) : (
        <Empty>Claim activity will appear here after intake.</Empty>
      )}
    </section>
  )
}
function Distribution({ data }: { data: Metrics }) {
  const total = levels.reduce((t, l) => t + (data.risk_levels?.[l] || 0), 0)
  let offset = 0
  const slices = levels.map((l) => {
    const start = offset
    offset += total ? ((data.risk_levels[l] || 0) / total) * 100 : 0
    return riskColors[l] + ' ' + start + '% ' + offset + '%'
  })
  return (
    <section className="panel risk-panel">
      <PanelTitle title="Risk distribution" detail="Analyzed claims by risk level" />
      <div className="risk-visual">
        <div
          className="donut"
          style={{ background: total ? 'conic-gradient(' + slices.join(',') + ')' : '#e5ede9' }}
          role="img"
          aria-label={number(total) + ' scored claims'}
        >
          <div>
            <b>{number(total)}</b>
            <span>Scored claims</span>
          </div>
        </div>
        <div className="risk-legend">
          {levels.map((l) => (
            <Link to={'/claims?level=' + l} key={l}>
              <i style={{ background: riskColors[l] }} />
              {l}
              <b>{number(data.risk_levels?.[l] || 0)}</b>
            </Link>
          ))}
        </div>
      </div>
      <div className="panel-foot">
        <span className="subtle-dot" />
        {number(data.unknown || 0)} claims awaiting scoring
      </div>
    </section>
  )
}
function Table({ rows, staff }: { rows: Claim[]; staff: boolean }) {
  const queryClient = useQueryClient()
  const remove = useMutation({
    mutationFn: (id: string) => request('/claims/' + encodeURIComponent(id), { method: 'DELETE' }),
    onSuccess: () => queryClient.invalidateQueries(),
  })
  return rows.length ? (
    <>
      <ErrorBox error={remove.error} />
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Claim / claimant</th>
              <th>Incident type</th>
              <th>Claim amount</th>
              {staff && <th>Risk level</th>}
              <th>Status</th>
              <th aria-label="Claim actions" />
            </tr>
          </thead>
          <tbody>
            {rows.map((c) => (
              <tr key={c.id}>
                <td>
                  <Link className="case-ref" to={'/claims/' + encodeURIComponent(c.id)}>
                    {c.claim_title || c.id}
                  </Link>
                  <small className="cell-sub">{c.claimant}</small>
                </td>
                <td>{text(c.incident_type)}</td>
                <td className="tabular-nums">{money(c.amount)}</td>
                {staff && (
                  <td>
                    <Risk level={c.level} />
                  </td>
                )}
                <td>
                  <Status value={c.status} />
                </td>
                <td className="row-actions">
                  <Link
                    className="row-open"
                    aria-label={'Open ' + c.id}
                    to={'/claims/' + encodeURIComponent(c.id)}
                  >
                    <ChevronRight size={16} />
                  </Link>
                  <button
                    className="row-delete"
                    type="button"
                    aria-label={'Delete claim ' + c.id}
                    title="Delete claim"
                    disabled={remove.isPending}
                    onClick={() => {
                      const accepted = window.confirm(
                        `Permanently delete claim ${c.claim_title || c.id} for ${c.claimant}? Its evidence, notes, analysis, and history will also be deleted.`,
                      )
                      if (accepted) remove.mutate(c.id)
                    }}
                  >
                    <Trash2 size={15} />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  ) : (
    <NoCases />
  )
}
export function Overview({ staff, demo = false }: { staff: boolean; demo?: boolean }) {
  const metrics = useGet<Metrics>('/dashboard'),
    claims = useClaims(new URLSearchParams({ limit: '6' }))
  return (
    <>
      <PageTitle
        title="Operations overview"
        detail="Monitor the claims portfolio and track investigation priorities."
        action={<NewClaim />}
      />
      <ErrorBox error={metrics.error} />
      {metrics.isPending ? (
        <Loading />
      ) : (
        metrics.data && (
          <>
            <Stats data={metrics.data} staff={staff} />
            <div className={'visual-row ' + (!staff ? 'single' : '')}>
              <ActivityChart values={metrics.data.activity || []} />
              {staff && <Distribution data={metrics.data} />}
            </div>
          </>
        )
      )}
      <section className="panel claim-panel">
        <PanelTitle
          title="Recent claims"
          detail="Latest claim files in your workspace"
          action={
            <Link to="/claims" className="inline-link">
              View all claims <ArrowRight size={15} />
            </Link>
          }
        />
        <ErrorBox error={claims.error} />
        {claims.isPending ? (
          <Loading />
        ) : (
          claims.data && <Table rows={claims.data.rows} staff={staff} />
        )}
      </section>
      {demo && staff && (
        <section className="panel">
          <PanelTitle
            title="Demo cases"
            detail="Explore the four curated investigation scenarios"
          />
          <div className="demo-cases">
            {[
              ['CS-1001', 'Legitimate claim'],
              ['CS-1002', 'Inflated claim'],
              ['CS-1003', 'Fraud ring'],
              ['CS-1004', 'Suspicious evidence'],
            ].map(([id, label]) => (
              <Link key={id} to={'/claims/' + id}>
                <small>{id}</small>
                <b>{label}</b>
                <ArrowRight size={15} />
              </Link>
            ))}
          </div>
        </section>
      )}
    </>
  )
}
export function Register({ staff, queue = false }: { staff: boolean; queue?: boolean }) {
  const [params, setParams] = useSearchParams()
  const q = params.get('q') || '',
    level = params.get('level') || '',
    status = params.get('status') || ''
  const offset = Math.max(0, Number(params.get('offset')) || 0),
    limit = 15
  const requestParams = new URLSearchParams(params)
  requestParams.set('limit', String(limit))
  requestParams.set('offset', String(offset))
  const records = useClaims(requestParams, queue ? '/investigation/queue' : '/claims')
  function filter(key: string, value: string) {
    const n = new URLSearchParams(params)
    if (value) n.set(key, value)
    else n.delete(key)
    if (key !== 'offset') n.delete('offset')
    setParams(n, { replace: true })
  }
  return (
    <>
      <PageTitle
        title={queue ? 'Investigator workspace' : 'Claims register'}
        detail={
          queue
            ? 'Review claims routed for investigation and record your findings.'
            : 'Search claim files and review their current status. Claims with image evidence appear first.'
        }
        action={<NewClaim />}
      />
      <section className="panel">
        <div className="filter-row">
          <label className="search-field">
            <Search size={17} />
            <input
              type="search"
              aria-label="Search claims"
              placeholder="Search claims or claimants"
              value={q}
              onChange={(e) => filter('q', e.target.value)}
            />
          </label>
          {staff && (
            <label className="compact-select">
              <ListFilter size={15} />
              <select
                aria-label="Risk level"
                value={level}
                onChange={(e) => filter('level', e.target.value)}
              >
                <option value="">All risk levels</option>
                {levels.map((l) => (
                  <option key={l}>{l}</option>
                ))}
              </select>
              <ChevronDown size={13} />
            </label>
          )}
          <label className="compact-select">
            <select
              aria-label="Claim status"
              value={status}
              onChange={(e) => filter('status', e.target.value)}
            >
              <option value="">All statuses</option>
              {[
                'open',
                'submitted',
                'in_review',
                'investigating',
                'manual_review',
                'escalated',
                'closed',
              ].map((s) => (
                <option key={s} value={s}>
                  {text(s)}
                </option>
              ))}
            </select>
            <ChevronDown size={13} />
          </label>
        </div>
        <ErrorBox error={records.error} />
        {records.isPending ? (
          <Loading />
        ) : (
          records.data && (
            <>
              <Table rows={records.data.rows} staff={staff} />
              <div className="pagination">
                <span>
                  {records.data.total
                    ? number(offset + 1) +
                      '–' +
                      number(offset + records.data.rows.length) +
                      ' of ' +
                      number(records.data.total)
                    : '0'}{' '}
                  claims
                </span>
                <div>
                  <button
                    aria-label="Previous page"
                    disabled={!offset}
                    onClick={() => filter('offset', String(Math.max(0, offset - limit)))}
                  >
                    <ChevronLeft size={16} />
                  </button>
                  <button
                    aria-label="Next page"
                    disabled={offset + limit >= records.data.total}
                    onClick={() => filter('offset', String(offset + limit))}
                  >
                    <ChevronRight size={16} />
                  </button>
                </div>
              </div>
            </>
          )
        )}
      </section>
    </>
  )
}
export function FraudCenter() {
  const [offset, setOffset] = useState(0)
  const data = useGet<Metrics>('/dashboard'),
    alerts = useClaims(
      new URLSearchParams({ limit: '10', offset: String(offset) }),
      '/fraud/alerts',
    )
  return (
    <>
      <PageTitle
        title="Fraud command center"
        detail="Prioritize flagged claims and trace the evidence behind each referral."
      />
      <ErrorBox error={data.error} />
      {data.data && (
        <div className="visual-row fraud-row">
          <section className="fraud-feature">
            <span className="feature-icon">
              <Radar size={25} />
            </span>
            <h2>Flagged claims</h2>
            <strong>{number(data.data.fraud_alerts)}</strong>
            <p>Review high and critical risk files for investigation.</p>
          </section>
          <Distribution data={data.data} />
        </div>
      )}
      <section className="panel">
        <PanelTitle
          title="Fraud alerts"
          detail="Open a claim for indicators, evidence, and investigation actions."
        />
        <ErrorBox error={alerts.error} />
        {alerts.isPending ? (
          <Loading />
        ) : (
          alerts.data && (
            <>
              <Table rows={alerts.data.rows} staff />
              <div className="pagination">
                <span>
                  {alerts.data.total ? offset + 1 : 0}–{offset + alerts.data.rows.length} of{' '}
                  {number(alerts.data.total)}
                </span>
                <div>
                  <button
                    aria-label="Previous alerts"
                    disabled={!offset}
                    onClick={() => setOffset(offset - 10)}
                  >
                    <ChevronLeft size={16} />
                  </button>
                  <button
                    aria-label="Next alerts"
                    disabled={offset + 10 >= alerts.data.total}
                    onClick={() => setOffset(offset + 10)}
                  >
                    <ChevronRight size={16} />
                  </button>
                </div>
              </div>
            </>
          )
        )}
      </section>
    </>
  )
}
