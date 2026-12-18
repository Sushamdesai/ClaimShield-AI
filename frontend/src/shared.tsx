import { Alert, CircularProgress } from '@mui/material'
import type { ReactNode } from 'react'
import { Archive, FolderSearch, ShieldCheck } from 'lucide-react'
import { type Level, text } from './api'

export function Brand() {
  return (
    <div className="brand">
      <span className="brand-symbol">
        <ShieldCheck size={25} strokeWidth={2.1} />
      </span>
      <span>
        ClaimShield <b>AI</b>
      </span>
    </div>
  )
}
export function ErrorBox({ error }: { error: unknown }) {
  return error ? (
    <Alert severity="error" role="alert" className="notice">
      {error instanceof Error ? error.message : String(error)}
    </Alert>
  ) : null
}
export function Loading({ label = 'Loading workspace' }: { label?: string }) {
  return (
    <div className="loading" role="status">
      <CircularProgress size={20} color="inherit" />
      {label}…
    </div>
  )
}
export function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="empty">
      <FolderSearch size={27} />
      <p>{children}</p>
    </div>
  )
}
export function PageTitle({
  title,
  detail,
  action,
}: {
  title: string
  detail?: string
  action?: ReactNode
}) {
  return (
    <div className="page-title">
      <div>
        <h1>{title}</h1>
        {detail && <p>{detail}</p>}
      </div>
      {action}
    </div>
  )
}
export function Risk({ level }: { level?: Level | null }) {
  return (
    <span className={'pill risk ' + (level || 'unscored').toLowerCase()}>
      <i />
      {level || 'Unscored'}
    </span>
  )
}
export function Status({ value }: { value: string }) {
  return (
    <span className={'pill status ' + value}>
      <i />
      {text(value)}
    </span>
  )
}
export function PanelTitle({
  icon,
  title,
  detail,
  action,
}: {
  icon?: ReactNode
  title: string
  detail?: string
  action?: ReactNode
}) {
  return (
    <div className="panel-title">
      <div className="panel-heading">
        {icon && <span className="panel-icon">{icon}</span>}
        <div>
          <h2>{title}</h2>
          {detail && <p>{detail}</p>}
        </div>
      </div>
      {action}
    </div>
  )
}
export function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="fact">
      <small>{label}</small>
      <strong>{children || '—'}</strong>
    </div>
  )
}
export function NoCases() {
  return (
    <div className="empty">
      <Archive size={26} />
      <p>No matching claims.</p>
    </div>
  )
}
