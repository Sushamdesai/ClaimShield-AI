import { useState } from 'react'
import { GitFork, Search } from 'lucide-react'
import { type Graph, type GraphNode, text, useGet } from './api'
import { Empty, ErrorBox, Loading, PanelTitle } from './shared'
const colors: Record<string, string> = {
  claim: '#26795f',
  customer: '#497caa',
  vehicle: '#b27834',
  repairshop: '#806595',
  investigator: '#4d6992',
  phone: '#a75e66',
  address: '#538881',
}
function tone(node: GraphNode) {
  return colors[node.type.toLowerCase().replace(/[^a-z]/g, '')] || '#637575'
}
export function Network({ id }: { id: string }) {
  const graph = useGet<Graph>('/claims/' + encodeURIComponent(id) + '/graph')
  const [selected, select] = useState(''),
    [filter, setFilter] = useState('')
  if (graph.error) return <ErrorBox error={graph.error} />
  if (graph.isPending || !graph.data) return <Loading label="Loading relationship graph" />
  const { nodes, edges } = graph.data
  if (!nodes.length) return <Empty>No linked entities are available for this claim.</Empty>
  const nodeMap = new Map(nodes.map((n) => [n.id, n]))
  const center =
    nodeMap.get(selected) ||
    nodes.find((n) => n.type.toLowerCase() === 'claim' && (n.label === id || n.id.endsWith(id))) ||
    nodes[0]
  const connections = edges
    .filter((e) => e.source === center.id || e.target === center.id)
    .map((e) => ({
      node: nodeMap.get(e.source === center.id ? e.target : e.source),
      relation: e.label,
    }))
    .filter((c): c is { node: GraphNode; relation: string } => !!c.node)
  const visible = connections
    .filter((c, i, a) => a.findIndex((item) => item.node.id === c.node.id) === i)
    .slice(0, 8)
  const origin = { x: 300, y: 155 }
  const outline = visible.map((c, i) => {
    const angle = -Math.PI / 2 + (2 * Math.PI * i) / visible.length
    return { ...c, x: origin.x + Math.cos(angle) * 204, y: origin.y + Math.sin(angle) * 100 }
  })
  return (
    <section className="panel">
      <PanelTitle
        title="Relationship explorer"
        detail={nodes.length + ' entities · ' + edges.length + ' relationships'}
        icon={<GitFork size={18} />}
      />
      <div className="network-body">
        <div className="network-canvas">
          <svg viewBox="0 0 600 315" aria-label="Claim relationship network">
            <g>
              {outline.map((n) => (
                <line
                  key={n.node.id}
                  x1={origin.x}
                  y1={origin.y}
                  x2={n.x}
                  y2={n.y}
                  stroke="#abc5ba"
                  strokeWidth={1.8}
                  strokeDasharray="5 4"
                />
              ))}
            </g>
            {outline.map((n) => (
              <g
                key={n.node.id}
                role="button"
                tabIndex={0}
                aria-label={'Focus ' + n.node.label}
                onClick={() => select(n.node.id)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault()
                    select(n.node.id)
                  }
                }}
              >
                <title>
                  {text(n.relation)} · {n.node.label}
                </title>
                <circle
                  cx={n.x}
                  cy={n.y}
                  r="17"
                  fill="white"
                  stroke={tone(n.node)}
                  strokeWidth="2"
                />
                <circle cx={n.x} cy={n.y} r="6" fill={tone(n.node)} />
                <text x={n.x} y={n.y + 33}>
                  {n.node.label.length > 23 ? n.node.label.slice(0, 22) + '…' : n.node.label}
                </text>
              </g>
            ))}
            <circle
              cx={origin.x}
              cy={origin.y}
              r="30"
              fill="white"
              stroke={tone(center)}
              strokeWidth="2"
            />
            <circle cx={origin.x} cy={origin.y} r="23" fill={tone(center)} />
            <text x={origin.x} y={origin.y + 4} className="node-initial">
              {center.type.slice(0, 2).toUpperCase()}
            </text>
            <text x={origin.x} y={origin.y + 46}>
              {center.label.length > 28 ? center.label.slice(0, 27) + '…' : center.label}
            </text>
          </svg>
          <div className="network-foot">Select an entity to explore its connections.</div>
        </div>
        <div className="network-inspector">
          <div className="eyebrow">SELECTED ENTITY</div>
          <h3>{center.label}</h3>
          <small>
            {text(center.type)} · {connections.length} connections
          </small>
          <label className="search-field">
            <Search size={15} />
            <input
              aria-label="Find graph entity"
              placeholder="Find an entity"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
          </label>
          <div className="node-list">
            {nodes
              .filter((n) => (n.label + ' ' + n.type).toLowerCase().includes(filter.toLowerCase()))
              .map((n) => (
                <button key={n.id} aria-pressed={n.id === center.id} onClick={() => select(n.id)}>
                  <i style={{ background: tone(n) }} />
                  <span>{n.label}</span>
                  <small>{text(n.type)}</small>
                </button>
              ))}
          </div>
        </div>
      </div>
      {connections.length > 0 && (
        <div className="relationship-details">
          {connections.map((c, i) => (
            <button key={c.node.id + i} onClick={() => select(c.node.id)}>
              <span>{text(c.relation)}</span> {c.node.label}
            </button>
          ))}
        </div>
      )}
    </section>
  )
}
