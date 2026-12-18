import { useEffect, useState, type FormEvent } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Button, TextField } from '@mui/material'
import {
  ArrowRight,
  BriefcaseBusiness,
  ChevronRight,
  ClipboardList,
  Fingerprint,
  GitFork,
  History,
  Layers3,
  LayoutDashboard,
  LogOut,
  Menu,
  PanelLeftClose,
  Play,
  Radar,
  ShieldCheck,
  X,
} from 'lucide-react'
import { Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { getSession, post, roleName, setSession, type Session } from './api'
import { Brand, ErrorBox } from './shared'
import { Overview, Register, FraudCenter } from './Dashboard'
import { Case, SelectedCase, Intake } from './Case'
import { KnowledgeGraph } from './KnowledgeGraph'
const baseNav = [
  { path: '/', name: 'Overview', icon: LayoutDashboard, group: 'Workspace' },
  { path: '/claims', name: 'Claims register', icon: ClipboardList, group: 'Workspace' },
  { path: '/fraud', name: 'Fraud command center', icon: Radar, group: 'Investigation' },
  {
    path: '/investigations',
    name: 'Investigator workspace',
    icon: BriefcaseBusiness,
    group: 'Investigation',
  },
  { path: '/network', name: 'Knowledge graph', icon: GitFork, group: 'Investigation' },
  { path: '/timeline', name: 'Claim timeline', icon: History, group: 'Investigation' },
]
function Login() {
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const nav = useNavigate()
  const mutation = useMutation({
    mutationFn: async ({ action, body }: { action: string; body?: Record<string, unknown> }) => {
      const response = await post<Session>('/auth/' + action, body)
      if (action === 'register' && !response.access_token)
        return post<Session>('/auth/login', { email: body?.email, password: body?.password })
      return response
    },
    onSuccess: (session) => {
      setSession(session)
      nav('/', { replace: true })
    },
  })
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    mutation.mutate({ action: mode, body: Object.fromEntries(new FormData(e.currentTarget)) })
  }
  return (
    <main className="access">
      <div className="access-content">
        <Brand />
        <div className="access-form">
          <div className="eyebrow">
            <i /> CLAIMS OPERATIONS
          </div>
          <h1>{mode === 'login' ? 'Workspace sign in' : 'Customer registration'}</h1>
          <p>
            {mode === 'login'
              ? 'Access your claims, evidence, and investigation workspace.'
              : 'Create an account to submit a claim and follow its progress.'}
          </p>
          <form onSubmit={submit} className="stack">
            {mode === 'register' && (
              <TextField label="Full name" name="name" required autoComplete="name" />
            )}
            <TextField
              label="Email address"
              name="email"
              type="email"
              required
              autoComplete="username"
            />
            <TextField
              label="Password"
              name="password"
              type="password"
              required
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              inputProps={{ minLength: mode === 'register' ? 12 : 1 }}
            />
            <ErrorBox error={mutation.error} />
            <Button
              variant="contained"
              size="large"
              disabled={mutation.isPending}
              type="submit"
              endIcon={<ArrowRight size={17} />}
            >
              {mode === 'login' ? 'Sign in' : 'Create account'}
            </Button>
          </form>
          <button
            type="button"
            className="text-link switch-mode"
            onClick={() => {
              setMode(mode === 'login' ? 'register' : 'login')
              mutation.reset()
            }}
          >
            {mode === 'login' ? 'Create a customer account' : 'Back to sign in'}
          </button>
          <div className="divider-label">
            <span />
            or explore the platform
            <span />
          </div>
          <button
            type="button"
            className="demo-button"
            disabled={mutation.isPending}
            onClick={() => mutation.mutate({ action: 'demo' })}
          >
            <span className="demo-icon">
              <Play size={16} fill="currentColor" />
            </span>
            <span>
              <strong>
                {mutation.isPending && mutation.variables?.action === 'demo'
                  ? 'Preparing demo…'
                  : 'Demo Mode'}
              </strong>
              <small>Explore a synthetic claims portfolio</small>
            </span>
            <ArrowRight size={17} />
          </button>
        </div>
        <div className="secure">
          <ShieldCheck size={15} /> Role-based workspace access
        </div>
      </div>
      <div className="access-art">
        <div className="art-top">
          <span className="art-mark">
            <Layers3 size={17} />
          </span>{' '}
          Investigation workspace
        </div>
        <div className="art-caption">
          <span className="art-line" />
          <h2>
            Claims investigation
            <br />
            and fraud intelligence.
          </h2>
        </div>
      </div>
    </main>
  )
}
export function App() {
  const [session, updateSession] = useState(getSession)
  const [mobile, setMobile] = useState(false)
  const cache = useQueryClient()
  const nav = useNavigate()
  const loc = useLocation()
  useEffect(() => {
    const sync = () => {
      cache.clear()
      updateSession(getSession())
    }
    window.addEventListener('claimshield.session', sync)
    return () => window.removeEventListener('claimshield.session', sync)
  }, [cache])
  useEffect(() => {
    if (!mobile) return
    function close(event: KeyboardEvent) {
      if (event.key === 'Escape') setMobile(false)
    }
    window.addEventListener('keydown', close)
    return () => window.removeEventListener('keydown', close)
  }, [mobile])
  useEffect(() => {
    setMobile(false)
  }, [loc.pathname])
  if (!session) return <Login />
  const user = session.user,
    staff = user.role !== 'customer'
  const available = baseNav.filter(
    (item) => staff || ['/', '/claims', '/timeline'].includes(item.path),
  )
  const active =
    available.find((item) => item.path !== '/' && loc.pathname.startsWith(item.path)) ||
    available[0]
  const detail =
    loc.pathname === '/claims/new'
      ? 'New claim'
      : loc.pathname.startsWith('/claims/')
        ? decodeURIComponent(loc.pathname.split('/')[2])
        : ''
  return (
    <div className="shell">
      <a className="skip" href="#workspace">
        Skip navigation
      </a>
      {mobile && (
        <button
          className="backdrop"
          aria-label="Close navigation"
          onClick={() => setMobile(false)}
        />
      )}
      <aside className={'side ' + (mobile ? 'open' : '')}>
        <div className="side-top">
          <Link to="/" aria-label="ClaimShield home">
            <Brand />
          </Link>
          <button className="mobile-close" onClick={() => setMobile(false)} aria-label="Close menu">
            <X size={20} />
          </button>
        </div>
        <nav aria-label="Primary navigation">
          {['Workspace', 'Investigation'].map((group) => (
            <div className="nav-group" key={group}>
              <p>{group}</p>
              {available
                .filter((i) => i.group === group)
                .map(({ icon: Icon, path, name }) => (
                  <NavLink key={path} to={path} end={path === '/'}>
                    <Icon size={18} />
                    <span>{name}</span>
                  </NavLink>
                ))}
            </div>
          ))}
        </nav>
        <div className="side-bottom">
          <div className="environment">
            <span className="status-orb" />
            <div>
              <b>{user.demo ? 'Demo environment' : 'Claims environment'}</b>
              <small>{user.demo ? 'Synthetic portfolio' : 'Authenticated workspace'}</small>
            </div>
          </div>
          <div className="profile">
            <span className="avatar">
              {(user.name || 'User')
                .split(/\s+/)
                .filter(Boolean)
                .slice(0, 2)
                .map((n) => n[0])
                .join('')
                .toUpperCase()}
            </span>
            <div>
              <b>{user.name}</b>
              <small>{roleName(user.role)}</small>
            </div>
            <button
              aria-label="Sign out"
              title="Sign out"
              onClick={() => {
                setSession(null)
                nav('/')
              }}
            >
              <LogOut size={17} />
            </button>
          </div>
        </div>
      </aside>
      <div className="main">
        <header className="topbar">
          <div className="breadcrumbs">
            <button
              className="mobile-open"
              onClick={() => setMobile(true)}
              aria-label="Open navigation"
            >
              <Menu size={21} />
            </button>
            <PanelLeftClose size={16} className="desktop-nav-symbol" />
            <span>Workspace</span>
            <ChevronRight size={14} />
            <Link to={active.path}>{active.name}</Link>
            {detail && (
              <>
                <ChevronRight size={14} />
                <b>{detail}</b>
              </>
            )}
          </div>
          <span className="session-indicator">
            <Fingerprint size={15} /> Secure session
          </span>
        </header>
        <main id="workspace" className="workspace">
          <Routes>
            <Route path="/" element={<Overview staff={staff} demo={user.demo} />} />
            <Route path="/claims" element={<Register staff={staff} />} />
            <Route path="/claims/new" element={<Intake user={user} />} />
            <Route path="/claims/:id" element={<Case user={user} />} />
            <Route path="/timeline" element={<SelectedCase mode="timeline" user={user} />} />
            {staff && (
              <>
                <Route path="/fraud" element={<FraudCenter />} />
                <Route path="/investigations" element={<Register staff queue />} />
                <Route
                  path="/network"
                  element={
                    new URLSearchParams(loc.search).has('claim') ? (
                      <SelectedCase mode="network" user={user} />
                    ) : (
                      <KnowledgeGraph />
                    )
                  }
                />
              </>
            )}
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
        <footer className="app-footer">
          <ShieldCheck size={13} /> ClaimShield AI <span> / </span> Claims operations
        </footer>
      </div>
    </div>
  )
}
