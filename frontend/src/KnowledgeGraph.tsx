import { useEffect, useMemo, useState } from 'react'
import { ArrowUpRight, GitFork, ShieldAlert } from 'lucide-react'
import { Link } from 'react-router-dom'
import { money, text, useGet, type FraudRing, type Graph, type GraphNode } from './api'
import { Empty, ErrorBox, Loading, PageTitle, PanelTitle } from './shared'

const colors: Record<string, string> = {
  claim: '#26795f',
  customer: '#497caa',
  vehicle: '#b27834',
  repairshop: '#806595',
  investigator: '#4d6992',
  phone: '#a75e66',
  address: '#538881',
}
const radii: Record<string, number> = {
  Customer: 105,
  Claim: 185,
  Phone: 275,
  Address: 290,
  Vehicle: 300,
  RepairShop: 315,
  Investigator: 365,
}
type Point = { x: number; y: number }

function nodeColor(node: GraphNode) {
  return colors[node.type.toLowerCase().replace(/[^a-z]/g, '')] || '#637575'
}

function layout(nodes: GraphNode[]) {
  const grouped = new Map<string, GraphNode[]>()
  for (const node of nodes) {
    const group = grouped.get(node.type) || []
    group.push(node)
    grouped.set(node.type, group)
  }
  const result = new Map<string, Point>()
  const center = { x: 480, y: 280 }
  const types = [...grouped.keys()].sort(
    (a, b) => (radii[a] || 335) - (radii[b] || 335) || a.localeCompare(b),
  )
  types.forEach((type, typeIndex) => {
    const group = grouped.get(type)!.sort((a, b) => a.label.localeCompare(b.label))
    const baseRadius = radii[type] || 335
    group.forEach((node, index) => {
      const band = Math.floor(index / 18)
      const inBand = index % 18
      const count = Math.min(18, group.length - band * 18)
      const angle = -Math.PI / 2 + (2 * Math.PI * inBand) / count + typeIndex * 0.11
      const radius = baseRadius + band * 33
      result.set(node.id, {
        x: center.x + Math.cos(angle) * radius,
        y: center.y + Math.sin(angle) * radius * 0.68,
      })
    })
  })
  return result
}

function metadataText(node: GraphNode, key: string) {
  const value = node.metadata?.[key]
  if (value === undefined || value === null || value === '') return ''
  return Array.isArray(value) ? value.join(', ') : String(value)
}

function severityClass(value: string) {
  return 'pill risk ' + value.toLowerCase()
}

function RelationshipCanvas({ graph }: { graph: Graph }) {
  const [selectedId, setSelectedId] = useState('')
  const points = useMemo(() => layout(graph.nodes), [graph.nodes])
  const nodeMap = useMemo(() => new Map(graph.nodes.map((node) => [node.id, node])), [graph.nodes])
  useEffect(() => {
    setSelectedId(graph.nodes.find((node) => node.type === 'Claim')?.id || graph.nodes[0]?.id || '')
  }, [graph])
  const selected = nodeMap.get(selectedId)
  const showLabels = graph.nodes.length <= 70

  if (graph.nodes.length === 0) return <Empty>No relationship data is available.</Empty>

  return (
    <div className="network-body graph-body">
      <div className="network-canvas graph-canvas">
        <svg viewBox="0 0 960 560" aria-label="Portfolio relationship graph">
          <g>
            {graph.edges.map((edge, index) => {
              const from = points.get(edge.source)
              const to = points.get(edge.target)
              if (!from || !to) return null
              const shared = edge.label.startsWith('SHARED_')
              return (
                <line
                  key={edge.source + edge.target + edge.label + index}
                  x1={from.x}
                  y1={from.y}
                  x2={to.x}
                  y2={to.y}
                  stroke={shared ? '#c95555' : '#9fb9ad'}
                  strokeWidth={shared ? 2 : 1.4}
                  strokeDasharray={shared ? '6 4' : undefined}
                >
                  <title>{text(edge.label)}</title>
                </line>
              )
            })}
          </g>
          {graph.nodes.map((node) => {
            const point = points.get(node.id)
            if (!point) return null
            const flagged = node.metadata?.flagged === true
            const selectedNode = node.id === selectedId
            return (
              <g
                key={node.id}
                role="button"
                tabIndex={0}
                aria-label={'Inspect ' + node.type + ' ' + node.label}
                onClick={() => setSelectedId(node.id)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault()
                    setSelectedId(node.id)
                  }
                }}
              >
                <title>{node.type + ' · ' + node.label}</title>
                {flagged && (
                  <circle cx={point.x} cy={point.y} r="15" fill="none" stroke="#cf4b4b" strokeWidth="2" />
                )}
                <circle
                  cx={point.x}
                  cy={point.y}
                  r={node.type === 'Claim' ? 10 : 9}
                  fill={nodeColor(node)}
                  stroke={selectedNode ? '#173e33' : '#fff'}
                  strokeWidth={selectedNode ? 3 : 1.5}
                />
                {(showLabels || selectedNode || node.type === 'Customer') && (
                  <text x={point.x} y={point.y + 23}>
                    {node.label.length > 23 ? node.label.slice(0, 22) + '…' : node.label}
                  </text>
                )}
              </g>
            )
          })}
        </svg>
        <div className="graph-legend">
          {['Claim', 'Customer', 'Phone', 'Address', 'Vehicle', 'RepairShop'].map((type) => (
            <span key={type}>
              <i style={{ background: colors[type.toLowerCase()] || '#637575' }} />
              {text(type)}
            </span>
          ))}
          <span className="graph-legend-shared">Dashed red edges indicate shared contact details</span>
        </div>
      </div>
      <aside className="network-inspector graph-inspector">
        {selected ? (
          <>
            <div className="eyebrow">SELECTED ENTITY</div>
            <h3>{selected.label}</h3>
            <small>{text(selected.type)}</small>
            {selected.type === 'Claim' && (
              <>
                <dl>
                  {metadataText(selected, 'amount') && (
                    <>
                      <dt>Claim amount</dt>
                      <dd>{money(Number(metadataText(selected, 'amount')))}</dd>
                    </>
                  )}
                  {metadataText(selected, 'level') && (
                    <>
                      <dt>Risk level</dt>
                      <dd>{metadataText(selected, 'level')}</dd>
                    </>
                  )}
                  {metadataText(selected, 'score') && (
                    <>
                      <dt>Risk score</dt>
                      <dd>{metadataText(selected, 'score')} / 100</dd>
                    </>
                  )}
                  {metadataText(selected, 'incident_type') && (
                    <>
                      <dt>Incident</dt>
                      <dd>{metadataText(selected, 'incident_type')}</dd>
                    </>
                  )}
                </dl>
                <Link to={'/claims/' + encodeURIComponent(selected.id)} className="inline-link">
                  Open claim file <ArrowUpRight size={14} />
                </Link>
              </>
            )}
            {selected.metadata?.flagged === true && (
              <p className="graph-flag">
                <ShieldAlert size={15} /> Linked to a potential shared-contact ring
              </p>
            )}
            {metadataText(selected, 'ring_ids') && (
              <small className="graph-ring-id">{metadataText(selected, 'ring_ids')}</small>
            )}
          </>
        ) : (
          <Empty>Select an entity to inspect it.</Empty>
        )}
      </aside>
    </div>
  )
}

export function KnowledgeGraph() {
  const ringsQuery = useGet<FraudRing[]>('/graph/rings')
  const [selectedRing, setSelectedRing] = useState<string | null>(null)
  useEffect(() => {
    if (ringsQuery.data && selectedRing === null) {
      setSelectedRing(ringsQuery.data[0]?.id || '')
    }
  }, [ringsQuery.data, selectedRing])
  const graphPath = selectedRing
    ? '/graph/ring/' + encodeURIComponent(selectedRing)
    : '/graph?limit=40'
  const graphQuery = useGet<Graph>(graphPath, selectedRing !== null)

  if (ringsQuery.isPending) return <Loading label="Loading knowledge graph" />
  if (ringsQuery.error) return <ErrorBox error={ringsQuery.error} />
  const rings = ringsQuery.data || []
  const graph = graphQuery.data

  return (
    <>
      <PageTitle
        title="Knowledge graph"
        detail="Explore claims and entities linked by shared contact details."
        action={
          <label className="graph-focus">
            Graph focus
            <select
              aria-label="Graph focus"
              value={selectedRing || ''}
              onChange={(event) => setSelectedRing(event.target.value)}
            >
              <option value="">Recent portfolio claims</option>
              {rings.map((ring) => (
                <option key={ring.id} value={ring.id}>
                  {ring.id} · {ring.member_count} customers
                </option>
              ))}
            </select>
          </label>
        }
      />
      <div className="graph-stats">
        <div>
          <small>Claims in portfolio</small>
          <strong>{graph?.stats?.claim_count ?? '—'}</strong>
        </div>
        <div>
          <small>Potential rings</small>
          <strong>{rings.length}</strong>
        </div>
        <div>
          <small>Entities in view</small>
          <strong>{graph?.stats?.node_count ?? '—'}</strong>
        </div>
        <div>
          <small>Graph source</small>
          <strong>Local SQLite</strong>
        </div>
      </div>
      <section className="panel graph-rings">
        <PanelTitle
          title="Potential shared-contact rings"
          detail="Groups are connected only by a normalized phone number or address; they are indicators for review, not proof of fraud."
          icon={<ShieldAlert size={18} />}
        />
        {rings.length ? (
          <div className="ring-list">
            {rings.map((ring) => (
              <button
                key={ring.id}
                className="ring-card"
                aria-pressed={selectedRing === ring.id}
                onClick={() => setSelectedRing(ring.id)}
              >
                <span className="ring-card-title">
                  <b>{ring.id}</b>
                  <span className={severityClass(ring.severity)}><i />{ring.severity}</span>
                </span>
                <span>{ring.member_count} customers · {ring.claim_count} claims</span>
                <span>{money(ring.total_exposure)} total exposure</span>
                <small>
                  Shared: {ring.shared_indicators.map((item) => text(item.type)).filter((item, index, all) => all.indexOf(item) === index).join(', ')}
                  {ring.related_repair_shops.length
                    ? ' · Shops: ' + ring.related_repair_shops.join(', ')
                    : ''}
                </small>
              </button>
            ))}
          </div>
        ) : (
          <Empty>No shared-phone or shared-address groups were found.</Empty>
        )}
      </section>
      <section className="panel graph-map">
        <PanelTitle
          title={selectedRing ? 'Ring relationship map' : 'Recent portfolio relationships'}
          detail={
            graph?.stats
              ? graph.stats.displayed_claim_count +
                ' claims · ' +
                graph.stats.node_count +
                ' entities · ' +
                graph.stats.edge_count +
                ' relationships'
              : undefined
          }
          icon={<GitFork size={18} />}
        />
        {graphQuery.error ? (
          <ErrorBox error={graphQuery.error} />
        ) : graphQuery.isPending || !graph ? (
          <Loading label="Loading graph" />
        ) : (
          <>
            {graph.truncated && (
              <p className="graph-limit">
                Showing a bounded portfolio sample. Select a ring above to inspect its complete relationship map.
              </p>
            )}
            <RelationshipCanvas graph={graph} />
          </>
        )}
      </section>
    </>
  )
}
